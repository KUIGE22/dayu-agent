"""S3 原生版本读写的有界 transport 实现。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import stat
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, IO

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    EndpointConnectionError,
    ConnectionClosedError,
    ReadTimeoutError,
    ConnectTimeoutError,
)
from botocore.response import StreamingBody

from dayu.fins.domain.file_history import (
    CopiedNativeObject,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryPolicy,
    NativePublishIntent,
    NativeReadBudget,
    NativeReadReservation,
    NativeVersionReadSpec,
    StagedNativeObject,
)

if TYPE_CHECKING:
    from .s3_file_store import S3FileStore
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import (
        CopyObjectOutputTypeDef,
        GetBucketVersioningOutputTypeDef,
        GetObjectOutputTypeDef,
        GetObjectLockConfigurationOutputTypeDef,
        GetObjectRetentionOutputTypeDef,
        PutObjectOutputTypeDef,
    )

_NATIVE_CHUNK_BYTES = 64 * 1024
_NATIVE_SPOOL_MAX_BYTES = 8 * 1024 * 1024
_NATIVE_BODY_CLOSE_NOTE = "S3 native read cleanup failed: remote Body close"
_NATIVE_SPOOL_CLOSE_NOTE = "S3 native read cleanup failed: spool close"
_NATIVE_FILE_CLOSE_NOTE = "S3 native body cleanup failed: local file close"
_NATIVE_ERROR_CAPTURE_NOTE = "S3 native body error capture interrupted by control-flow"
_NATIVE_PRIMARY_SUPERSEDED_NOTE = "S3 native read earlier failure superseded by control-flow cleanup"


_MAX_NATIVE_COUNTER = (1 << 63) - 1
_NO_RESPONSE_TYPES = (EndpointConnectionError, ConnectionClosedError, ReadTimeoutError, ConnectTimeoutError)


class _NativeReadExecution:
    """一次真实读取的资源和计量 owner，不能序列化或复用执行许可。"""

    def __init__(
        self,
        store: S3FileStore | None,
        spec: NativeVersionReadSpec,
        budget: NativeReadBudget,
        reservation: NativeReadReservation,
    ) -> None:
        """在资源出生前绑定本次读取。

        Args:
            store: 实际仓储绑定的 store；直接 S2 调用不绑定仓储。
            spec: 不可变版本读取预期。
            budget: 原发行预算。
            reservation: 原发行预留。
        Returns:
            无。
        Raises:
            无。
        """
        self.store = store
        self.spec = spec
        self.budget = budget
        self.reservation = reservation
        self.client: S3Client | None = None
        self.body: StreamingBody | None = None
        self.spool: IO[bytes] | None = None
        self.started = False
        self.exited = False
        self.failed = False
        self.metered = True
        self.actual_received_bytes = 0
        self.body_closed = False
        self.spool_closed = False
        self.no_response_transport = False
        self.control_interrupted = False
        self.content: bytes | None = None

    def _observe(self, chunk: bytes) -> None:
        """在任何长度、摘要或写入校验前登记实际返回的 bytes。

        Args:
            chunk: 本次 Body.read 真正返回的原 bytes。
        Returns:
            无。
        Raises:
            NativeHistoryError: 计数溢出或实际累计超过预算。
        """
        if len(chunk) > _MAX_NATIVE_COUNTER - self.actual_received_bytes:
            self.metered = False
            raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
        self.actual_received_bytes += len(chunk)
        self.budget.observe(self.reservation, len(chunk))

    @property
    def resources_closed(self) -> bool:
        """返回所有实际出生资源是否均正常完成关闭。

        Args:
            无。
        Returns:
            每个已出生资源的 close 都已正常返回时为真。
        Raises:
            无。
        """
        return (self.body is None or self.body_closed) and (self.spool is None or self.spool_closed)

    @property
    def recoverable_no_response(self) -> bool:
        """查询真实 GET 栈登记且已完整退出的唯一窄恢复终点。

        Args:
            无。
        Returns:
            无 response、无资源出生、无次生失败且真实退栈时为真。
        Raises:
            无。
        """
        return (
            self.exited
            and self.failed
            and self.no_response_transport
            and self.body is None
            and self.spool is None
            and self.metered
            and self.actual_received_bytes == 0
            and not self.control_interrupted
        )

    @property
    def failed_actual(self) -> int | None:
        """返回可耐久的失败计数；未知资源或计量保留 RESERVED。

        Args:
            无。
        Returns:
            真实退出且全部关闭的精确计数，不能确认时为 None。
        Raises:
            无。
        """
        if (
            self.exited
            and self.failed
            and self.metered
            and self.resources_closed
            and not self.control_interrupted
            and not self.recoverable_no_response
            and self.actual_received_bytes <= self.reservation.reserved_bytes
        ):
            return self.actual_received_bytes
        return None


def validate_native_bucket(client: S3Client, bucket: str) -> None:
    """只读确认bucket已启用版本控制和Object Lock。

    Args:
        client: 使用显式凭据构造的native S3 client。
        bucket: 已绑定策略的S3桶名。

    Returns:
        无。

    Raises:
        NativeHistoryError: 版本控制或Object Lock未启用、响应不完整或请求失败时抛出。
    """

    try:
        versioning = client.get_bucket_versioning(Bucket=bucket)
        lock = client.get_object_lock_configuration(Bucket=bucket)
    except (ClientError, BotoCoreError, EndpointConnectionError) as exc:
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE) from exc
    versioning_status = versioning.get("Status")
    lock_config = lock.get("ObjectLockConfiguration")
    if (
        _response_status(versioning) != 200
        or _response_status(lock) != 200
        or versioning_status != "Enabled"
        or not isinstance(lock_config, Mapping)
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)
    if lock_config.get("ObjectLockEnabled") != "Enabled":
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)


def put_native_staging(
    client: S3Client,
    bucket: str,
    policy: NativeHistoryPolicy,
    current_policy: NativeHistoryPolicy,
    intent: NativePublishIntent,
    body_path: Path,
) -> StagedNativeObject:
    """校验固定本地body后发行一个COMPLIANCE暂存版本。

    Args:
        client: 已通过只读准入的native S3 client。
        bucket: 与策略绑定的桶名。
        policy: 发布原策略 P1。
        current_policy: 实际当前策略 P2，用于较紧容量与 backend 绑定。
        intent: 本次发布的不可变目标快照。
        body_path: operation owner提供的固定本地body路径。

    Returns:
        S3实际返回并完成保留回读的暂存版本身份。

    Raises:
        NativeHistoryError: 输入超限、body身份不符、S3响应无效或保留不足时抛出。
        OSError: 本地body或S3 transport失败时抛出固定错误。
        BaseException: 控制流中断时在关闭本地流后传播。
    """

    _validate_publication_policies(policy, current_policy, intent)
    if intent.byte_length > current_policy.read_limits.max_object_bytes:
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    if bucket != policy.bucket:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    _validate_intent_retention(policy, intent)
    response: PutObjectOutputTypeDef | None = None
    primary: BaseException | None = None
    notes: list[str] = []
    checksum = base64.b64encode(bytes.fromhex(intent.raw_sha256)).decode("ascii")
    verified: BinaryIO | None = None
    try:
        try:
            verified = _open_and_verify_body(
                body_path, intent, min(policy.read_limits.max_object_bytes, current_policy.read_limits.max_object_bytes)
            )
        except NativeHistoryError:
            raise
        except OSError as exc:
            raise OSError("native S3 staging body unavailable") from exc
        request = {
            "Bucket": bucket,
            "Key": intent.staging_key,
            "Body": verified,
            "ContentLength": intent.byte_length,
            "Metadata": {**dict(intent.metadata), "dayu-sha256": intent.raw_sha256},
            "ChecksumAlgorithm": "SHA256",
            "ChecksumSHA256": checksum,
            "ObjectLockMode": "COMPLIANCE",
            "ObjectLockRetainUntilDate": intent.retain_until,
        }
        if intent.content_type is not None:
            request["ContentType"] = intent.content_type
        try:
            response = client.put_object(**request)
        except (ClientError, BotoCoreError, EndpointConnectionError) as exc:
            primary = NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN)
            primary.__cause__ = exc
        except BaseException as exc:
            primary = exc
    except BaseException as exc:
        primary = exc
    finally:
        if verified is not None:
            owned = verified
            verified = None
            try:
                owned.close()
            except BaseException as exc:
                primary = _prefer_native_cleanup(primary, exc, _NATIVE_FILE_CLOSE_NOTE, notes)
    if primary is not None:
        for note in notes:
            primary.add_note(note)
        raise primary
    if response is None:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    version_id = response.get("VersionId")
    if not isinstance(version_id, str) or not version_id or version_id == "null":
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if _response_status(response) != 200 or response.get("ChecksumSHA256") != checksum:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    staged = StagedNativeObject(intent.staging_key, version_id, intent.raw_sha256, intent.byte_length)
    _validate_version_retention(client, bucket, intent.staging_key, version_id, intent.retain_until)
    return staged


def copy_native_final(
    client: S3Client,
    bucket: str,
    policy: NativeHistoryPolicy,
    current_policy: NativeHistoryPolicy,
    intent: NativePublishIntent,
    staged: StagedNativeObject,
) -> CopiedNativeObject:
    """按确切staging VersionId执行一次CopyObject并验证目标保留。

    Args:
        client: 已通过只读准入的native S3 client。
        bucket: 与策略绑定的桶名。
        policy: 发布原策略 P1。
        current_policy: 实际当前策略 P2，用于较紧容量与 backend 绑定。
        intent: 本次发布的不可变目标快照。
        staged: PUT已实际返回的暂存版本身份。

    Returns:
        S3实际返回的目标与copy-source版本身份。

    Raises:
        NativeHistoryError: 输入不绑定、SDK响应不完整或保留不足时抛出。
        OSError: S3 transport失败时抛出固定错误。
    """

    _validate_publication_policies(policy, current_policy, intent)
    if bucket != policy.bucket or staged.staging_key != intent.staging_key:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if intent.byte_length > min(policy.read_limits.max_object_bytes, current_policy.read_limits.max_object_bytes):
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    if staged.raw_sha256 != intent.raw_sha256 or staged.byte_length != intent.byte_length:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    _validate_intent_retention(policy, intent)
    request = {
        "Bucket": bucket,
        "Key": intent.final_key,
        "CopySource": {"Bucket": bucket, "Key": staged.staging_key, "VersionId": staged.version_id},
        "Metadata": {**dict(intent.metadata), "dayu-sha256": intent.raw_sha256},
        "MetadataDirective": "REPLACE",
        "ObjectLockMode": "COMPLIANCE",
        "ObjectLockRetainUntilDate": intent.retain_until,
    }
    if intent.content_type is not None:
        request["ContentType"] = intent.content_type
    try:
        response = client.copy_object(**request)
    except (ClientError, BotoCoreError, EndpointConnectionError) as exc:
        raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from exc
    result = response.get("CopyObjectResult")
    version_id = response.get("VersionId")
    source_version_id = response.get("CopySourceVersionId")
    if (
        _response_status(response) != 200
        or not isinstance(result, Mapping)
        or not isinstance(version_id, str)
        or not version_id
        or version_id == "null"
        or source_version_id != staged.version_id
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    copied = CopiedNativeObject(intent.final_key, version_id, source_version_id)
    _validate_version_retention(client, bucket, intent.final_key, version_id, intent.retain_until)
    return copied


def read_native_version(
    client: S3Client,
    bucket: str,
    policy: NativeHistoryPolicy,
    expected: NativeVersionReadSpec,
    budget: NativeReadBudget,
    reservation: NativeReadReservation,
    *,
    _execution: _NativeReadExecution | None = None,
) -> bytes:
    """读取精确对象版本并核实长度、摘要、retention与EOF。

    Args:
        client: 已通过只读准入的native S3 client。
        bucket: 与策略绑定的桶名。
        policy: 已配置原生历史策略。
        expected: 精确版本、字节长度、摘要和保留截止时刻。
        budget: operation的物理读取预算。
        reservation: 调用方已持久化的一次性L+1预留。
        _execution: 仓储内部实际 owner；独立 S2 调用不提供。

    Returns:
        所有远端与临时资源关闭后返回的原始不可变bytes。

    Raises:
        NativeHistoryError: 容量、版本、响应、字节或retention不符时抛出。
        OSError: S3/body/spool transport失败时抛出固定错误。
        BaseException: 控制流中断时尽力关闭所有已取得资源后传播。
    """

    execution = _execution if _execution is not None else _NativeReadExecution(None, expected, budget, reservation)
    if bucket != policy.bucket or not isinstance(budget, NativeReadBudget):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    limits = budget.limits
    policy_limits = policy.read_limits
    if (
        limits.max_object_bytes > policy_limits.max_object_bytes
        or limits.max_native_read_reservation_bytes > policy_limits.max_native_read_reservation_bytes
        or limits.max_backend_attempts > policy_limits.max_backend_attempts
        or limits.max_read_chunk_bytes > policy_limits.max_read_chunk_bytes
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    if expected.byte_length > policy.read_limits.max_object_bytes:
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    if reservation.byte_length != expected.byte_length or reservation.reserved_bytes != expected.byte_length + 1:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    budget.start(reservation)
    response: GetObjectOutputTypeDef | None = None
    body: StreamingBody | None = None
    spool: IO[bytes] | None = None
    primary: BaseException | None = None
    notes: list[str] = []
    result: bytes | None = None
    try:
        try:
            try:
                response = client.get_object(
                    Bucket=bucket,
                    Key=expected.final_key,
                    VersionId=expected.final_version_id,
                )
            except ClientError as exc:
                if _error_code(exc) in {"NoSuchKey", "NoSuchVersion", "NotFound", "404"}:
                    raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
                raise OSError("native S3 object read failed") from exc
            except BotoCoreError as exc:
                if execution.store is not None and type(exc) in _NO_RESPONSE_TYPES:
                    execution.no_response_transport = True
                    raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from exc
                raise OSError("native S3 object read failed") from exc
            execution.body = response.get("Body")
            body = execution.body
            if body is None:
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            _validate_read_headers(response, expected)
            execution.spool = tempfile.SpooledTemporaryFile(max_size=_NATIVE_SPOOL_MAX_BYTES)
            spool = execution.spool
            remaining = expected.byte_length
            digest = hashlib.sha256()
            while remaining:
                requested = min(policy_limits.max_read_chunk_bytes, limits.max_read_chunk_bytes, remaining)
                try:
                    chunk = body.read(requested)
                except Exception as exc:
                    raise OSError("native S3 body read failed") from exc
                if not isinstance(chunk, bytes):
                    execution.metered = False
                    raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
                execution._observe(chunk)
                if not chunk:
                    raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
                if len(chunk) > requested:
                    raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
                if spool.write(chunk) != len(chunk):
                    raise OSError("native S3 spool write failed")
                digest.update(chunk)
                remaining -= len(chunk)
            try:
                probe = body.read(1)
            except Exception as exc:
                raise OSError("native S3 body read failed") from exc
            if not isinstance(probe, bytes):
                execution.metered = False
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            execution._observe(probe)
            if probe:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            if digest.hexdigest() != expected.raw_sha256:
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            spool.seek(0)
            content = spool.read()
            if not isinstance(content, bytes) or len(content) != expected.byte_length:
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            result = content
        except BaseException as exc:
            primary = exc
        finally:
            if body is None and response is not None:
                response_body = response.get("Body")
                if isinstance(response_body, StreamingBody):
                    body = response_body
                    execution.body = body
            if body is not None:
                try:
                    body.close()
                    execution.body_closed = True
                except BaseException as exc:
                    primary = _prefer_native_cleanup(primary, exc, _NATIVE_BODY_CLOSE_NOTE, notes)
                finally:
                    body = None
    except BaseException as exc:
        primary = exc
    finally:
        if spool is None:
            spool = execution.spool
        if spool is not None:
            try:
                spool.close()
                execution.spool_closed = True
            except BaseException as exc:
                try:
                    primary = _prefer_native_cleanup(primary, exc, _NATIVE_SPOOL_CLOSE_NOTE, notes)
                except BaseException as selector_exc:
                    primary = selector_exc
            finally:
                spool = None
    if primary is not None:
        for note in notes:
            primary.add_note(note)
        raise primary
    if result is None:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    return result


def _execute_native_read(
    client: S3Client,
    bucket: str,
    policy: NativeHistoryPolicy,
    execution: _NativeReadExecution,
) -> bytes:
    """执行同 owner 唯一的 GET，保存计量、资源与真实退出事实。

    Args:
        client: 当前已准入 client。
        bucket: 当前固定桶。
        policy: 当前 P2。
        execution: 原绑定且从未运行的实际 owner。
    Returns:
        所有资源正常关闭后的原始 bytes。
    Raises:
        BaseException: 参数、SDK、内容和清理错误；控制对象原样传播。
    """
    if execution.started or execution.exited:
        raise NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
    execution.started = True
    execution.client = client
    try:
        result = read_native_version(
            client, bucket, policy, execution.spec, execution.budget, execution.reservation, _execution=execution
        )
    except BaseException as exc:
        execution.failed = True
        execution.control_interrupted = isinstance(
            exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit)
        )
        raise
    else:
        execution.content = result
        return result
    finally:
        execution.exited = True


def _open_and_verify_body(path: Path, intent: NativePublishIntent, max_bytes: int) -> BinaryIO:
    """两次无链接打开body，先核原字节再确认重开文件身份。

    Args:
        path: operation owner提供的固定body路径。
        intent: 冻结的字节长度与SHA。
        max_bytes: 当前native策略的对象上限。

    Returns:
        身份与原body一致、供唯一PUT消费的已打开二进制流。

    Raises:
        NativeHistoryError: 文件类型、owner、长度或摘要不符时抛出。
        OSError: 本地文件无法打开或读取时抛出固定错误。
        BaseException: 控制流中断时传播。
    """

    first: BinaryIO | None = None
    first_stat: os.stat_result | None = None
    primary: BaseException | None = None
    notes: list[str] = []
    try:
        first = _open_body(path)
        first_stat = os.fstat(first.fileno())
        _validate_body_stat(first_stat, intent.byte_length, max_bytes)
        digest = hashlib.sha256()
        actual = 0
        while True:
            chunk = first.read(min(_NATIVE_CHUNK_BYTES, intent.byte_length - actual + 1))
            if not chunk:
                break
            actual += len(chunk)
            if actual > intent.byte_length or actual > max_bytes:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            digest.update(chunk)
        if actual != intent.byte_length or digest.hexdigest() != intent.raw_sha256:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    except BaseException as exc:
        primary = exc
    finally:
        if first is not None:
            try:
                first.close()
            except BaseException as exc:
                primary = _prefer_native_cleanup(primary, exc, _NATIVE_FILE_CLOSE_NOTE, notes)
            finally:
                first = None
    if primary is not None:
        for note in notes:
            primary.add_note(note)
        raise primary
    if first_stat is None:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)

    second: BinaryIO | None = None
    second_primary: BaseException | None = None
    second_notes: list[str] = []
    try:
        second = _open_body(path)
        second_stat = os.fstat(second.fileno())
        _validate_body_stat(second_stat, intent.byte_length, max_bytes)
        if (first_stat.st_dev, first_stat.st_ino, first_stat.st_size, first_stat.st_uid) != (
            second_stat.st_dev,
            second_stat.st_ino,
            second_stat.st_size,
            second_stat.st_uid,
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        return second
    except BaseException as exc:
        try:
            second_primary = exc
        except BaseException as capture_error:
            second_primary = _prefer_native_cleanup(exc, capture_error, _NATIVE_ERROR_CAPTURE_NOTE, second_notes)
        finally:
            if second is not None:
                try:
                    second.close()
                except BaseException as cleanup_error:
                    second_primary = _prefer_native_cleanup(
                        second_primary, cleanup_error, _NATIVE_FILE_CLOSE_NOTE, second_notes
                    )
                finally:
                    second = None
        if second_primary is not None:
            for note in second_notes:
                second_primary.add_note(note)
            raise second_primary
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _open_body(path: Path) -> BinaryIO:
    """以只读且拒绝最终符号链接的标志打开body。

    Args:
        path: 本地body路径。

    Returns:
        已打开的二进制流。

    Raises:
        OSError: 路径不可读或不是可打开文件时抛出。
    """

    descriptor: int | None = None
    stream: BinaryIO | None = None
    primary: BaseException | None = None
    notes: list[str] = []
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        stream = os.fdopen(descriptor, "rb")
        descriptor = None
        return stream
    except BaseException as exc:
        try:
            primary = exc
        except BaseException as capture_error:
            primary = _prefer_native_cleanup(exc, capture_error, _NATIVE_ERROR_CAPTURE_NOTE, notes)
        finally:
            if stream is not None:
                descriptor = None
                try:
                    stream.close()
                except BaseException as cleanup_exc:
                    primary = _prefer_native_cleanup(primary, cleanup_exc, _NATIVE_FILE_CLOSE_NOTE, notes)
                finally:
                    stream = None
            elif descriptor is not None:
                try:
                    os.close(descriptor)
                except BaseException as cleanup_exc:
                    primary = _prefer_native_cleanup(primary, cleanup_exc, _NATIVE_FILE_CLOSE_NOTE, notes)
                finally:
                    descriptor = None
        if primary is not None:
            for note in notes:
                primary.add_note(note)
            raise primary
        raise OSError("native S3 staging body unavailable")
    raise OSError("native S3 staging body unavailable")


def _validate_body_stat(file_stat: os.stat_result, expected_length: int, max_bytes: int) -> None:
    """验证body fd属于当前用户的普通文件且长度未越界。

    Args:
        file_stat: 已打开fd的fstat结果。
        expected_length: intent声明长度。
        max_bytes: 策略对象字节上限。

    Returns:
        无。

    Raises:
        NativeHistoryError: fd不是当前用户普通文件或长度越界时抛出。
    """

    if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_uid != os.getuid():
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if file_stat.st_size > max_bytes:
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    if file_stat.st_size != expected_length:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _validate_publication_policies(
    original: NativeHistoryPolicy,
    current: NativeHistoryPolicy,
    intent: NativePublishIntent,
) -> None:
    """共享 dispatch 前与实际 transport 的原 P1/当前 P2 准入。

    Args:
        original: 从 S1 读回的原 operation 策略。
        current: 实际 client 绑定的当前策略。
        intent: 原固定发布目标。
    Returns:
        无。
    Raises:
        NativeHistoryError: backend、容量或原截止不匹配。
    """
    if (original.repository_id, original.store_id, original.endpoint_url, original.region, original.bucket) != (
        current.repository_id,
        current.store_id,
        current.endpoint_url,
        current.region,
        current.bucket,
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if current.retention_seconds > original.retention_seconds:
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)
    if intent.byte_length > min(original.read_limits.max_object_bytes, current.read_limits.max_object_bytes):
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    _validate_intent_retention(original, intent)


def _validate_intent_retention(policy: NativeHistoryPolicy, intent: NativePublishIntent) -> None:
    """绑定intent的整秒retention截止时刻与配置policy。

    Args:
        policy: immutable原生历史策略。
        intent: 冻结的发布意图。

    Returns:
        无。

    Raises:
        NativeHistoryError: intent截止时刻不是策略要求的UTC整秒时抛出。
    """

    try:
        expected = intent.recorded_at.astimezone(UTC) + timedelta(seconds=policy.retention_seconds)
        if expected.microsecond:
            expected += timedelta(seconds=1)
        expected = expected.replace(microsecond=0)
    except (OverflowError, ValueError) as exc:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD) from exc
    if intent.retain_until.astimezone(UTC) != expected:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _validate_read_headers(response: GetObjectOutputTypeDef, expected: NativeVersionReadSpec) -> None:
    """验证精确GET响应身份、长度与Object Lock保留。

    Args:
        response: boto3 GetObject完整响应。
        expected: 本次精确版本读取预期。

    Returns:
        无。

    Raises:
        NativeHistoryError: HTTP、版本、ContentLength或保留字段不满足时抛出。
    """

    metadata = response.get("ResponseMetadata")
    status = metadata.get("HTTPStatusCode") if metadata is not None else None
    length = response.get("ContentLength")
    retain = response.get("ObjectLockRetainUntilDate")
    if (
        status != 200
        or response.get("VersionId") != expected.final_version_id
        or type(length) is not int
        or length != expected.byte_length
        or response.get("ContentRange") is not None
        or response.get("DeleteMarker") is True
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if (
        response.get("ObjectLockMode") != "COMPLIANCE"
        or not isinstance(retain, datetime)
        or retain.tzinfo is None
        or retain.astimezone(UTC) < expected.retain_until.astimezone(UTC)
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)


def _validate_version_retention(
    client: S3Client,
    bucket: str,
    key: str,
    version_id: str,
    expected_until: datetime,
) -> None:
    """按确切VersionId回读并验证COMPLIANCE保留期限。

    Args:
        client: 已配置native S3 client。
        bucket: bucket名称。
        key: 对象键。
        version_id: PUT/COPY实际返回版本号。
        expected_until: intent冻结的保留截止时刻。

    Returns:
        无。

    Raises:
        NativeHistoryError: SDK失败、Object Lock模式或期限不足时抛出。
    """

    try:
        response = client.get_object_retention(Bucket=bucket, Key=key, VersionId=version_id)
    except (ClientError, BotoCoreError, EndpointConnectionError) as exc:
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE) from exc
    retention = response.get("Retention")
    until = retention.get("RetainUntilDate") if isinstance(retention, Mapping) else None
    if (
        _response_status(response) != 200
        or not isinstance(retention, Mapping)
        or retention.get("Mode") != "COMPLIANCE"
        or not isinstance(until, datetime)
        or until.tzinfo is None
        or until.astimezone(UTC) < expected_until.astimezone(UTC)
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)


def _response_status(
    response: (
        PutObjectOutputTypeDef
        | CopyObjectOutputTypeDef
        | GetObjectOutputTypeDef
        | GetObjectRetentionOutputTypeDef
        | GetBucketVersioningOutputTypeDef
        | GetObjectLockConfigurationOutputTypeDef
    ),
) -> int | None:
    """提取SDK响应中的HTTP状态码。

    Args:
        response: boto3响应映射。

    Returns:
        精确整数HTTP状态码；缺失或类型不匹配返回None。

    Raises:
        无。
    """

    metadata = response.get("ResponseMetadata")
    status = metadata.get("HTTPStatusCode") if metadata is not None else None
    return status if type(status) is int else None


def _error_code(exc: ClientError) -> str:
    """提取ClientError的固定错误码，不返回响应正文。

    Args:
        exc: boto3 ClientError。

    Returns:
        错误码字符串；响应缺失或形态错误时返回空串。

    Raises:
        无。
    """

    response = exc.response
    error = response.get("Error") if isinstance(response, Mapping) else None
    code = error.get("Code") if isinstance(error, Mapping) else None
    return code if isinstance(code, str) else ""


def _prefer_native_cleanup(
    primary: BaseException | None,
    cleanup: BaseException,
    note: str,
    notes: list[str],
) -> BaseException:
    """按控制流优先级合并清理错误并记录固定说明。

    Args:
        primary: 较早操作/清理异常；无时表示清理异常成为首错。
        cleanup: 当前资源清理异常。
        note: 不含外部数据的固定资源说明。
        notes: 最终需附加到异常的安全说明列表。

    Returns:
        需要传播的异常，原普通错误遇到清理控制流时由后者优先。

    Raises:
        无。
    """

    if note not in notes:
        notes.append(note)
    if primary is None:
        return cleanup
    if isinstance(primary, Exception) and not isinstance(cleanup, Exception):
        if _NATIVE_PRIMARY_SUPERSEDED_NOTE not in notes:
            notes.append(_NATIVE_PRIMARY_SUPERSEDED_NOTE)
        return cleanup
    return primary
