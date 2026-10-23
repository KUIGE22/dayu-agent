"""原生S3版本、保留、预算与资源所有权测试。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import linecache
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from types import CodeType, FrameType
from typing import TYPE_CHECKING, BinaryIO, Callable, IO, TypedDict
from uuid import UUID
from urllib.parse import parse_qs, urlsplit

import botocore.exceptions as s4b_sdk_errors
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

if TYPE_CHECKING:
    from _typeshed import TraceFunction

import dayu.fins.storage.s3_file_store as store_module
import dayu.fins.storage.s3_native_versions as native_module
from dayu.fins.domain.file_history import (
    NativeFileLocationKind,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryPolicy,
    NativePublishIntent,
    NativeReadBudget,
    NativeReadLimits,
    NativeVersionReadSpec,
    StagedNativeObject,
)
from dayu.fins.storage.s3_file_store import NativeVersionedFileStoreProtocol, S3FileStore

_ENDPOINT = "https://native-s3.example.test"
_REGION = "us-east-1"
_BUCKET = "native-history-test"
_OPERATION_ID = "0123456789abcdef0123456789abcdef"
_TARGET_ID = "44444444-4444-4444-8444-444444444444"
_REPOSITORY_ID = "11111111-1111-4111-8111-111111111111"
_STORE_ID = "22222222-2222-4222-8222-222222222222"
_POLICY_ID = "33333333-3333-4333-8333-333333333333"
_RETAIN_UNTIL = datetime(2026, 10, 21, 2, 0, 1, tzinfo=UTC)
_SAFE_BODY_CLOSE_NOTE = "S3 native read cleanup failed: remote Body close"


class _ResponseMetadata(TypedDict):
    """typed fake使用的SDK响应metadata切片，记录HTTP状态码。"""

    HTTPStatusCode: int


class _AdmissionVersioningResponse(TypedDict):
    """Bucket版本控制准入响应切片，含状态和HTTP元数据。"""

    Status: str
    ResponseMetadata: _ResponseMetadata


class _AdmissionLockResponse(TypedDict):
    """Bucket Object Lock准入响应切片，含配置和HTTP元数据。"""

    ObjectLockConfiguration: dict[str, str]
    ResponseMetadata: _ResponseMetadata


class _RetentionResponse(TypedDict):
    """精确对象版本的保留模式、截止时间和HTTP元数据。"""

    Retention: dict[str, str | datetime]
    ResponseMetadata: _ResponseMetadata


class _PutResponse(TypedDict):
    """PutObject typed fake响应，记录实际VersionId与checksum。"""

    VersionId: str
    ChecksumSHA256: str
    ResponseMetadata: _ResponseMetadata


class _CopyResponse(TypedDict):
    """CopyObject typed fake响应，记录目标及copy-source版本身份。"""

    CopyObjectResult: dict[str, str]
    VersionId: str
    CopySourceVersionId: str
    ResponseMetadata: _ResponseMetadata


class _GetResponse(TypedDict, total=False):
    """GetObject typed fake响应切片，可省略或注入无效版本、长度及保留字段。"""

    Body: StreamingBody
    ContentLength: int
    ContentRange: str
    DeleteMarker: bool
    VersionId: str
    ObjectLockMode: str
    ObjectLockRetainUntilDate: datetime
    ResponseMetadata: _ResponseMetadata


class _TrackedBytesIO(BytesIO):
    """追踪StreamingBody底层读取与实际close。"""

    def __init__(self, content: bytes) -> None:
        """构造跟踪流。

        Args:
            content: 流中原始字节。

        Returns:
            无。

        Raises:
            无。
        """

        super().__init__(content)
        self.close_attempted = False
        self.read_sizes: list[int | None] = []
        self.read_failure: BaseException | None = None
        self.close_failure: BaseException | None = None

    def read(self, size: int | None = -1) -> bytes:
        """读取字节，并可注入一次故障。

        Args:
            size: 最多读取的字节数。

        Returns:
            本次读取的字节。

        Raises:
            BaseException: 配置了读取故障时抛出原异常。
        """

        self.read_sizes.append(size)
        if self.read_failure is not None:
            failure = self.read_failure
            self.read_failure = None
            raise failure
        return super().read(size)

    def close(self) -> None:
        """关闭真实内存流并可注入一次关闭故障。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 配置了关闭故障时释放后抛出原异常。
        """

        self.close_attempted = True
        super().close()
        if self.close_failure is not None:
            failure = self.close_failure
            self.close_failure = None
            raise failure


class _ObservedFileStream(io.FileIO):
    """真实文件fd流，记录关闭后可选报告一次普通错误。"""

    def __init__(self, path: Path, close_failure: OSError | None) -> None:
        """打开真实文件并配置一次close结果。

        Args:
            path: 待打开的真实本地文件路径。
            close_failure: 关闭fd后可选抛出的普通错误。

        Returns:
            无。

        Raises:
            OSError: 文件无法打开时抛出。
        """

        super().__init__(path, "rb")
        self.close_failure = close_failure

    def close(self) -> None:
        """关闭真实fd并可在关闭完成后抛出配置错误。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 配置了close故障时关闭后抛出。
        """

        super().close()
        if self.close_failure is not None:
            failure = self.close_failure
            self.close_failure = None
            raise failure


class _FakeClientEvents:
    """记录native client注册的botocore公开event handler。"""

    def __init__(self) -> None:
        """初始化注册观测。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.registrations: list[tuple[str, str]] = []

    def register_first(self, event_name: str, handler: Callable[..., None], *, unique_id: str) -> None:
        """记录最先执行的handler并确认其可调用。

        Args:
            event_name: botocore事件名。
            handler: 测试中的事件回调。
            unique_id: 注册项标识。

        Returns:
            无。

        Raises:
            无。
        """

        del handler
        self.registrations.append((event_name, unique_id))


class _FakeClientMeta:
    """提供S3 client的events metadata测试切片。"""

    def __init__(self) -> None:
        """创建event注册表。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.events = _FakeClientEvents()


class _FakeNativeS3Client:
    """覆盖S2 native client调用表面的显式typed fake。"""

    def __init__(self) -> None:
        """初始化可配置的远端响应与调用观测。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.versioning_status = "Enabled"
        self.admission_status = 200
        self.fail_admission_code: str | None = None
        self.admission_control_failure: BaseException | None = None
        self.lock_enabled = "Enabled"
        self.retention_mode = "COMPLIANCE"
        self.retention_until = _RETAIN_UNTIL
        self.retention_status = 200
        self.put_version_id = "stage-version-1"
        self.put_status = 200
        self.put_checksum: str | None = None
        self.put_content: bytes | None = None
        self.copy_version_id = "final-version-1"
        self.copy_source_version_id: str | None = None
        self.copy_status = 200
        self.get_version_id: str | None = "final-version-1"
        self.include_get_version_id = True
        self.get_content_length: int | None = None
        self.get_content_range: str | None = None
        self.get_delete_marker: bool | None = None
        self.get_lock_mode: str | None = "COMPLIANCE"
        self.get_retain_until: datetime | None = _RETAIN_UNTIL
        self.include_get_retain_until = True
        self.get_status = 200
        self.include_get_body = True
        self.get_content = b""
        self.get_read_failure: BaseException | None = None
        self.get_body_close_failure: BaseException | None = None
        self.fail_put_code: str | None = None
        self.put_control_failure: BaseException | None = None
        self.fail_copy_code: str | None = None
        self.fail_get_code: str | None = None
        self.raw_body: _TrackedBytesIO | None = None
        self.put_calls: list[tuple[str, int, str, str, datetime, str | None]] = []
        self.copy_calls: list[tuple[str, str, str, str, datetime]] = []
        self.get_calls: list[tuple[str, str, str]] = []
        self.retention_calls: list[tuple[str, str, str]] = []
        self.admission_calls: list[str] = []
        self.close_attempts = 0
        self.close_failure: BaseException | None = None
        self.meta = _FakeClientMeta()

    def get_bucket_versioning(self, *, Bucket: str) -> _AdmissionVersioningResponse:
        """返回bucket versioning状态并记录只读准入调用。

        Args:
            Bucket: 待核验bucket。

        Returns:
            状态与HTTP元数据。

        Raises:
            无。
        """

        self.admission_calls.append(f"versioning:{Bucket}")
        if self.admission_control_failure is not None:
            failure = self.admission_control_failure
            self.admission_control_failure = None
            raise failure
        if self.fail_admission_code is not None:
            raise _client_error(self.fail_admission_code)
        return {"Status": self.versioning_status, "ResponseMetadata": {"HTTPStatusCode": self.admission_status}}

    def get_object_lock_configuration(self, *, Bucket: str) -> _AdmissionLockResponse:
        """返回Object Lock配置切片。

        Args:
            Bucket: 待核验bucket。

        Returns:
            Object Lock状态与HTTP元数据。

        Raises:
            无。
        """

        self.admission_calls.append(f"lock:{Bucket}")
        if self.fail_admission_code is not None:
            raise _client_error(self.fail_admission_code)
        return {
            "ObjectLockConfiguration": {"ObjectLockEnabled": self.lock_enabled},
            "ResponseMetadata": {"HTTPStatusCode": self.admission_status},
        }

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: BinaryIO,
        ContentLength: int,
        Metadata: dict[str, str],
        ChecksumAlgorithm: str,
        ChecksumSHA256: str,
        ObjectLockMode: str,
        ObjectLockRetainUntilDate: datetime,
        ContentType: str | None = None,
    ) -> _PutResponse:
        """保存唯一PutObject请求观测并返回actual version response。

        Args:
            Bucket: 目标桶。
            Key: staging key。
            Body: 已验证后重开的owned文件流。
            ContentLength: intent声明长度。
            Metadata: 扩展metadata及原始SHA。
            ChecksumAlgorithm: 请求算法。
            ChecksumSHA256: Base64原始摘要。
            ObjectLockMode: 请求保留模式。
            ObjectLockRetainUntilDate: 冻结的保留截止时刻。
            ContentType: 可选MIME。

        Returns:
            PutObject response typed slice。

        Raises:
            无。
        """

        del Bucket, Metadata, ChecksumAlgorithm
        self.put_content = Body.read()
        self.put_calls.append(
            (Key, ContentLength, ChecksumSHA256, ObjectLockMode, ObjectLockRetainUntilDate, ContentType)
        )
        checksum = self.put_checksum if self.put_checksum is not None else ChecksumSHA256
        if self.fail_put_code is not None:
            raise _client_error(self.fail_put_code)
        if self.put_control_failure is not None:
            failure = self.put_control_failure
            self.put_control_failure = None
            raise failure
        return {
            "VersionId": self.put_version_id,
            "ChecksumSHA256": checksum,
            "ResponseMetadata": {"HTTPStatusCode": self.put_status},
        }

    def copy_object(
        self,
        *,
        Bucket: str,
        Key: str,
        CopySource: dict[str, str],
        Metadata: dict[str, str],
        MetadataDirective: str,
        ObjectLockMode: str,
        ObjectLockRetainUntilDate: datetime,
        ContentType: str | None = None,
    ) -> _CopyResponse:
        """记录source VersionId与metadata replacement请求。

        Args:
            Bucket: 目标bucket。
            Key: final key。
            CopySource: 明确包含源版本的对象身份。
            Metadata: 最终对象metadata。
            MetadataDirective: metadata替换行为。
            ObjectLockMode: 请求保留模式。
            ObjectLockRetainUntilDate: 冻结截止时间。
            ContentType: 可选MIME。

        Returns:
            CopyObject response typed slice。

        Raises:
            无。
        """

        del Bucket, Metadata, MetadataDirective, ContentType
        source_version = CopySource["VersionId"]
        self.copy_calls.append((CopySource["Key"], source_version, Key, ObjectLockMode, ObjectLockRetainUntilDate))
        if self.fail_copy_code is not None:
            raise _client_error(self.fail_copy_code)
        returned_source = self.copy_source_version_id or source_version
        return {
            "CopyObjectResult": {"ETag": '"etag"'},
            "VersionId": self.copy_version_id,
            "CopySourceVersionId": returned_source,
            "ResponseMetadata": {"HTTPStatusCode": self.copy_status},
        }

    def get_object_retention(self, *, Bucket: str, Key: str, VersionId: str) -> _RetentionResponse:
        """返回明确VersionId的Object Lock保留身份。

        Args:
            Bucket: 对象bucket。
            Key: 对象key。
            VersionId: 实际PUT或COPY返回版本。

        Returns:
            Object Lock retention response typed slice。

        Raises:
            无。
        """

        self.retention_calls.append((Bucket, Key, VersionId))
        return {
            "Retention": {"Mode": self.retention_mode, "RetainUntilDate": self.retention_until},
            "ResponseMetadata": {"HTTPStatusCode": self.retention_status},
        }

    def get_object(self, *, Bucket: str, Key: str, VersionId: str) -> _GetResponse:
        """返回指定版本的真实StreamingBody和可变响应字段。

        Args:
            Bucket: 对象bucket。
            Key: final对象key。
            VersionId: 唯一允许读取的实际版本号。

        Returns:
            带底层真实BytesIO的GetObject响应。

        Raises:
            BaseException: 配置了ClientError时抛出。
        """

        if self.fail_get_code is not None:
            raise _client_error(self.fail_get_code)
        self.get_calls.append((Bucket, Key, VersionId))
        self.raw_body = _TrackedBytesIO(self.get_content)
        self.raw_body.read_failure = self.get_read_failure
        self.raw_body.close_failure = self.get_body_close_failure
        body = StreamingBody(self.raw_body, len(self.get_content))
        response: _GetResponse = {
            "ContentLength": len(self.get_content) if self.get_content_length is None else self.get_content_length,
            "ObjectLockMode": self.get_lock_mode or "",
            "ResponseMetadata": {"HTTPStatusCode": self.get_status},
        }
        if self.include_get_body:
            response["Body"] = body
        if self.include_get_version_id:
            response["VersionId"] = VersionId if self.get_version_id is None else self.get_version_id
        if self.include_get_retain_until:
            response["ObjectLockRetainUntilDate"] = self.get_retain_until or _RETAIN_UNTIL
        if self.get_content_range is not None:
            response["ContentRange"] = self.get_content_range
        if self.get_delete_marker is not None:
            response["DeleteMarker"] = self.get_delete_marker
        return response

    def close(self) -> None:
        """记录client释放并可注入一次关闭故障。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 配置了关闭异常时抛出。
        """

        self.close_attempts += 1
        if self.close_failure is not None:
            failure = self.close_failure
            self.close_failure = None
            raise failure


class _FakeClientFactory:
    """为同一store依次提供ordinary与native实际client。"""

    def __init__(self, clients: list[_FakeNativeS3Client]) -> None:
        """保存实际client顺序。

        Args:
            clients: 按构造顺序分配的实际fake clients。

        Returns:
            无。

        Raises:
            无。
        """

        self._clients = clients
        self.configs: list[Config] = []
        self.endpoints: list[str] = []

    def __call__(
        self,
        service_name: str,
        *,
        endpoint_url: str,
        region_name: str,
        aws_access_key_id: str,
        aws_secret_access_key: str,
        config: Config,
    ) -> _FakeNativeS3Client:
        """按创建次序返回client并记录非secret配置。

        Args:
            service_name: boto3服务名。
            endpoint_url: S3 endpoint。
            region_name: 区域。
            aws_access_key_id: 本次显式access key。
            aws_secret_access_key: 本次显式secret key。
            config: boto3 client transport配置。

        Returns:
            当前次序的typed fake client。

        Raises:
            AssertionError: 调用数超出预设client时抛出。
        """

        del region_name, aws_access_key_id, aws_secret_access_key
        assert service_name == "s3"
        self.configs.append(config)
        self.endpoints.append(endpoint_url)
        if not self._clients:
            raise AssertionError("unexpected additional S3 client")
        return self._clients.pop(0)


def _client_error(code: str) -> ClientError:
    """创建不含敏感信息的本地ClientError。

    Args:
        code: 测试错误码。

    Returns:
        botocore ClientError。

    Raises:
        无。
    """

    return ClientError(
        {
            "Error": {"Code": code, "Message": code},
            "ResponseMetadata": {
                "HTTPStatusCode": 500,
                "RequestId": "test-request",
                "HostId": "test-host",
                "HTTPHeaders": {},
                "RetryAttempts": 0,
            },
        },
        "native-test",
    )


def _policy(max_object_bytes: int = 1024) -> NativeHistoryPolicy:
    """创建与隔离fake S3位置绑定的原生策略。

    Args:
        max_object_bytes: 当前native policy单对象上限。

    Returns:
        合法native history policy。

    Raises:
        NativeHistoryError: 测试构造参数违反策略限制时抛出。
    """

    return NativeHistoryPolicy(
        repository_id=UUID(_REPOSITORY_ID),
        store_id=UUID(_STORE_ID),
        policy_id=UUID(_POLICY_ID),
        endpoint_url=_ENDPOINT,
        region=_REGION,
        bucket=_BUCKET,
        retention_seconds=3600,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=2.0,
        max_operation_targets=1,
        max_metadata_files=2,
        max_metadata_bytes=1024,
        read_limits=NativeReadLimits(max_object_bytes, 4096, 4, 3),
    )


def _intent(content: bytes = b"native payload") -> NativePublishIntent:
    """创建字节身份、key与保留期限相互绑定的发布意图。

    Args:
        content: 被意图承诺的原始body。

    Returns:
        可由native S3方法消费的PREPARED intent。

    Raises:
        NativeHistoryError: body或测试key不符合模型约束时抛出。
    """

    recorded_at = datetime(2026, 10, 21, 1, 0, 0, 123456, tzinfo=UTC)
    return NativePublishIntent(
        target_id=UUID(_TARGET_ID),
        file_version_id=UUID(_TARGET_ID),
        final_key="AAPL/filings/doc-1/report.pdf",
        staging_key=f".dayu-staging/native/{_OPERATION_ID}/{_TARGET_ID}/{hashlib.sha256(content).hexdigest()}",
        raw_sha256=hashlib.sha256(content).hexdigest(),
        byte_length=len(content),
        content_type="application/pdf",
        metadata={"source": "sec"},
        recorded_at=recorded_at,
        retain_until=_RETAIN_UNTIL,
        location_kind=NativeFileLocationKind.SOURCE,
    )


def _install_clients(
    monkeypatch: pytest.MonkeyPatch,
    ordinary: _FakeNativeS3Client,
    native: _FakeNativeS3Client,
) -> tuple[S3FileStore, _FakeClientFactory]:
    """安装two-client工厂并构造原S3FileStore。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        ordinary: 旧普通模式client。
        native: 独立native模式client。

    Returns:
        普通S3FileStore及client工厂。

    Raises:
        ValueError: S3FileStore构造参数无效时抛出。
    """

    factory = _FakeClientFactory([ordinary, native])
    monkeypatch.setattr(store_module.boto3, "client", factory)
    store = S3FileStore(
        endpoint_url=_ENDPOINT,
        region=_REGION,
        bucket=_BUCKET,
        access_key="ordinary-access",
        secret_key="ordinary-secret",
    )
    return store, factory


def _configure(
    store: S3FileStore,
    policy: NativeHistoryPolicy | None = None,
) -> None:
    """使用测试专用显式凭据完成native bucket准入。

    Args:
        store: 已构造的S3FileStore。
        policy: 可选测试策略；缺省时按默认限制构造。

    Returns:
        无。

    Raises:
        NativeHistoryError: native bucket准入不满足时抛出。
        ValueError: policy位置或显式测试凭据无效时抛出。
    """

    store.configure_native_history(
        _policy() if policy is None else policy,
        access_key="native-access",
        secret_key="native-secret",
    )


def _expected(intent: NativePublishIntent, version_id: str = "final-version-1") -> NativeVersionReadSpec:
    """从intent生成物理精确GET spec。

    Args:
        intent: frozen publish target。
        version_id: 后端实际final版本号。

    Returns:
        与intent字节承诺一致的精确读取spec。

    Raises:
        NativeHistoryError: spec字段不合法时抛出。
    """

    return NativeVersionReadSpec(
        final_key=intent.final_key,
        final_version_id=version_id,
        raw_sha256=intent.raw_sha256,
        byte_length=intent.byte_length,
        retain_until=intent.retain_until,
    )


def test_native_client_is_separate_explicit_and_read_only_admitted(monkeypatch: pytest.MonkeyPatch) -> None:
    """native client凭证独立、总尝试一次且只读取版本与锁配置。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: client隔离或准入约束回归时抛出。
    """

    ordinary = _FakeNativeS3Client()
    native = _FakeNativeS3Client()
    store, factory = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    assert isinstance(store, NativeVersionedFileStoreProtocol)
    assert len(factory.configs) == 2
    assert factory.configs[0] is not factory.configs[1]
    assert factory.endpoints == [_ENDPOINT, _ENDPOINT]
    assert native.admission_calls == [f"versioning:{_BUCKET}", f"lock:{_BUCKET}"]
    assert ordinary.admission_calls == []
    assert native.meta.events.registrations == [("needs-retry.s3", "dayu.native.s3.single-attempt")]
    assert ordinary.meta.events.registrations == []


def test_native_policy_cap_and_mismatch_fail_before_second_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """后端超5GiB或policy位置不符时不创建native client或远端请求。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 预检查未在client创建前拒绝时抛出。
    """

    ordinary = _FakeNativeS3Client()
    native = _FakeNativeS3Client()
    store, factory = _install_clients(monkeypatch, ordinary, native)
    with pytest.raises(NativeHistoryError) as capacity:
        _configure(store, _policy((5 * 1024 * 1024 * 1024) + 1))
    assert capacity.value.code is NativeHistoryErrorCode.CAPACITY
    assert len(factory.configs) == 1
    assert native.admission_calls == []

    mismatched = _policy()
    mismatched = NativeHistoryPolicy(
        repository_id=mismatched.repository_id,
        store_id=mismatched.store_id,
        policy_id=mismatched.policy_id,
        endpoint_url="https://other.example.test",
        region=mismatched.region,
        bucket=mismatched.bucket,
        retention_seconds=mismatched.retention_seconds,
        connect_timeout_seconds=mismatched.connect_timeout_seconds,
        read_timeout_seconds=mismatched.read_timeout_seconds,
        max_operation_targets=mismatched.max_operation_targets,
        max_metadata_files=mismatched.max_metadata_files,
        max_metadata_bytes=mismatched.max_metadata_bytes,
        read_limits=mismatched.read_limits,
    )
    with pytest.raises(ValueError, match="位置不匹配"):
        _configure(store, mismatched)
    assert len(factory.configs) == 1


def test_native_admission_rejects_disabled_versioning_or_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """bucket未启用versioning或Object Lock时固定准入失败且client仍归store所有。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 设置错误未固定或资源owner丢失时抛出。
    """

    ordinary = _FakeNativeS3Client()
    native = _FakeNativeS3Client()
    native.versioning_status = "Suspended"
    store, _ = _install_clients(monkeypatch, ordinary, native)
    with pytest.raises(NativeHistoryError) as raised:
        _configure(store)
    assert raised.value.code is NativeHistoryErrorCode.RETENTION_UNAVAILABLE
    store.close()
    assert ordinary.close_attempts == 1
    assert native.close_attempts == 1

    for field, value, error_code in (
        ("lock_enabled", "Disabled", NativeHistoryErrorCode.RETENTION_UNAVAILABLE),
        ("admission_status", 503, NativeHistoryErrorCode.RETENTION_UNAVAILABLE),
        ("fail_admission_code", "AccessDenied", NativeHistoryErrorCode.RETENTION_UNAVAILABLE),
    ):
        next_ordinary, next_native = _FakeNativeS3Client(), _FakeNativeS3Client()
        setattr(next_native, field, value)
        next_store = _install_clients_for_test(monkeypatch, next_ordinary, next_native)
        with pytest.raises(NativeHistoryError) as next_failure:
            _configure(next_store)
        assert next_failure.value.code is error_code
        next_store.close()
        assert next_ordinary.close_attempts == 1
        assert next_native.close_attempts == 1


@pytest.mark.parametrize(
    "ordinary_error,native_error",
    [
        (OSError("ordinary"), OSError("native")),
        (None, KeyboardInterrupt()),
        (KeyboardInterrupt(), OSError("native")),
    ],
)
def test_native_close_attempts_both_clients_and_preserves_priority(
    monkeypatch: pytest.MonkeyPatch,
    ordinary_error: BaseException | None,
    native_error: BaseException,
) -> None:
    """两个真实client均尝试关闭，并遵循首个普通或控制流错误优先级。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        ordinary_error: 可选普通client关闭错误。
        native_error: native client关闭错误。

    Returns:
        无。

    Raises:
        AssertionError: 任一client漏关或异常优先级不符时抛出。
    """

    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    ordinary.close_failure = ordinary_error
    native.close_failure = native_error
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    expected_error = ordinary_error if ordinary_error is not None else native_error
    with pytest.raises(BaseException) as raised:
        store.close()
    assert raised.value is expected_error
    assert ordinary.close_attempts == 1
    assert native.close_attempts == 1
    if ordinary_error is not None:
        if isinstance(ordinary_error, Exception):
            assert "S3FileStore.close cleanup failed: native client" in raised.value.__notes__


def test_native_client_birth_is_owned_during_admission_interruption(monkeypatch: pytest.MonkeyPatch) -> None:
    """准入RPC中断后store仍持有并关闭刚出生的native client。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: client所有权或原控制流异常身份不符时抛出。
    """

    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    cancellation = asyncio.CancelledError()
    native.admission_control_failure = cancellation
    store, _ = _install_clients(monkeypatch, ordinary, native)
    with pytest.raises(asyncio.CancelledError) as raised:
        _configure(store)
    assert raised.value is cancellation
    store.close()
    assert ordinary.close_attempts == 1
    assert native.close_attempts == 1
    assert native.meta.events.registrations == [("needs-retry.s3", "dayu.native.s3.single-attempt")]


def test_native_client_slot_is_owned_at_first_line_after_factory_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """factory实际返回后第一行中断时native client已属于store。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: native client未由store接管或原中断对象被替换时抛出。
    """

    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _factory = _install_clients(monkeypatch, ordinary, native)
    cancellation = KeyboardInterrupt()
    armed = False
    target_code = S3FileStore.configure_native_history.__code__
    factory_code = _FakeClientFactory.__call__.__code__
    previous_trace = sys.gettrace()

    def interrupt_after_factory(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在native SDK factory返回后的首个配置语句注入中断。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 到达factory返回后的边界时抛出原对象。
        """

        nonlocal armed
        if frame.f_code is factory_code and event == "return":
            armed = True
        elif armed and frame.f_code is target_code and event == "line":
            armed = False
            raise cancellation
        return interrupt_after_factory

    sys.settrace(interrupt_after_factory)
    try:
        with pytest.raises(KeyboardInterrupt) as raised:
            _configure(store)
    finally:
        sys.settrace(previous_trace)
    assert raised.value is cancellation
    store.close()
    assert ordinary.close_attempts == 1
    assert native.close_attempts == 1


def test_native_client_cleanup_survives_control_flow_in_ordinary_close_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """普通client失败处理阶段被取消时仍释放native并保留安全说明。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 控制流身份、清理次数或固定note不符时抛出。
    """

    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    ordinary.close_failure = OSError("ordinary client close")
    native.close_failure = OSError("native client close")
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    cancellation = asyncio.CancelledError()
    injected = False
    close_code = S3FileStore.close.__code__
    previous_trace = sys.gettrace()

    def interrupt_close_error_handler(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在首个普通关闭错误已记录后、处理器继续前注入取消。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            asyncio.CancelledError: 命中普通关闭错误处理边界时抛出。
        """

        nonlocal injected
        if frame.f_code is close_code and event == "line":
            source_line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if source_line == "ordinary_failed = True":
                injected = True
                raise cancellation
        return interrupt_close_error_handler

    sys.settrace(interrupt_close_error_handler)
    try:
        with pytest.raises(asyncio.CancelledError) as raised:
            store.close()
    finally:
        sys.settrace(previous_trace)
    assert injected
    assert raised.value is cancellation
    assert store_module._S3_CLOSE_ORDINARY_NOTE in raised.value.__notes__
    assert store_module._S3_CLOSE_NATIVE_NOTE in raised.value.__notes__
    assert ordinary.close_attempts == 1
    assert native.close_attempts == 1


def test_native_staging_verifies_body_and_single_put_request(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """staging先核原字节与fd身份，单PUT携带checksum和COMPLIANCE。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: Put请求参数、原始字节验证或资源关闭违反合同。
    """

    content = b"native payload"
    intent = _intent(content)
    path = tmp_path / "body.bin"
    path.write_bytes(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    staged = store.put_native_staging(intent, path)
    assert staged.version_id == native.put_version_id
    assert native.put_calls == [
        (
            intent.staging_key,
            len(content),
            base64.b64encode(bytes.fromhex(intent.raw_sha256)).decode("ascii"),
            "COMPLIANCE",
            intent.retain_until,
            intent.content_type,
        )
    ]
    assert native.retention_calls == [(_BUCKET, intent.staging_key, native.put_version_id)]
    assert native.put_calls[0][2] != intent.raw_sha256
    assert native.put_content == content


def test_native_staging_rejects_bad_local_bytes_without_put(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """本地body摘要或长度不符时在任何PUT前拒绝。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 错误原始字节被上传时抛出。
    """

    intent = _intent(b"declared")
    path = tmp_path / "body.bin"
    path.write_bytes(b"tampered")
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    with pytest.raises(NativeHistoryError) as raised:
        store.put_native_staging(intent, path)
    assert raised.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert native.put_calls == []


def test_native_staging_fails_closed_on_missing_body_retention_mismatch_and_control_flow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """缺失本地body或retention合同不匹配时不PUT，控制流保留原对象。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 准入前验证失效仍请求PUT或控制流被改写时抛出。
    """

    intent = _intent()
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    with pytest.raises(OSError, match="native S3 staging body unavailable"):
        store.put_native_staging(intent, tmp_path / "missing.bin")
    invalid_retention = replace(intent, retain_until=datetime(2026, 10, 21, 2, 0, 2, tzinfo=UTC))
    with pytest.raises(NativeHistoryError) as mismatch:
        store.put_native_staging(invalid_retention, tmp_path / "missing.bin")
    assert mismatch.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert native.put_calls == []

    body = _TrackedBytesIO(b"native payload")
    monkeypatch.setattr(native_module, "_open_and_verify_body", lambda path, item, cap: body)
    path = tmp_path / "unused.bin"
    native.put_control_failure = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt) as interrupted:
        store.put_native_staging(intent, path)
    assert body.close_attempted and body.closed
    assert len(native.put_calls) == 1
    assert interrupted.value.__class__ is KeyboardInterrupt


def test_native_staging_propagates_body_close_failure_after_put(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """唯一PUT成功后，owned本地stream的close失败也使方法不返回版本事实。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 未尝试stream释放或清理失败仍返回staged记录时抛出。
    """

    intent = _intent()
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    body = _TrackedBytesIO(b"native payload")
    body.close_failure = OSError("safe body close")
    monkeypatch.setattr(native_module, "_open_and_verify_body", lambda path, item, cap: body)
    with pytest.raises(OSError):
        store.put_native_staging(intent, tmp_path / "body.bin")
    assert body.close_attempted and body.closed
    assert len(native.put_calls) == 1


@pytest.mark.parametrize("failure_at_fstat", [1, 2])
def test_native_staging_closes_each_acquired_local_stream_on_control_flow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failure_at_fstat: int,
) -> None:
    """首次或重开fd首次身份检查中断时关闭每个实际取得的流。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离的本地body目录。
        failure_at_fstat: 注入控制流中断的fstat调用序号。

    Returns:
        无。

    Raises:
        AssertionError: 任一已取得流未关闭或中断身份被改写时抛出。
    """

    content = b"fd lifecycle"
    intent = _intent(content)
    path = tmp_path / "fd-lifecycle.bin"
    path.write_bytes(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    original_open = native_module._open_body
    original_fstat = native_module.os.fstat
    opened: list[BinaryIO] = []
    calls = 0
    cancellation = asyncio.CancelledError()

    def track_open(body_path: Path) -> BinaryIO:
        """保留由生产open helper实际创建的文件流。

        Args:
            body_path: 本地body路径。

        Returns:
            生产helper打开的真实文件流。

        Raises:
            OSError: 真实文件打开失败时传播。
        """

        stream = original_open(body_path)
        opened.append(stream)
        return stream

    def interrupt_fstat(fd: int) -> os.stat_result:
        """在指定已取得fd的首个身份检查处中断。

        Args:
            fd: 待检查文件描述符。

        Returns:
            原生fstat返回的文件身份。

        Raises:
            asyncio.CancelledError: 到达指定注入点时抛出固定控制流对象。
        """

        nonlocal calls
        calls += 1
        if calls == failure_at_fstat:
            raise cancellation
        return original_fstat(fd)

    monkeypatch.setattr(native_module, "_open_body", track_open)
    monkeypatch.setattr(native_module.os, "fstat", interrupt_fstat)
    with pytest.raises(asyncio.CancelledError) as raised:
        store.put_native_staging(intent, path)
    assert raised.value is cancellation
    assert len(opened) == failure_at_fstat
    assert all(stream.closed for stream in opened)
    assert native.put_calls == []


def test_native_first_fd_is_closed_if_control_flow_follows_open_return(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """first fd在open helper返回后的首个可执行点中断仍由owner关闭。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离的本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 文件流未关闭、原中断丢失或错误PUT时抛出。
    """

    content = b"first fd edge"
    intent = _intent(content)
    path = tmp_path / "first-fd-edge.bin"
    path.write_bytes(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    original_open = native_module._open_body
    opened: list[BinaryIO] = []
    cancellation = asyncio.CancelledError()

    def tracked_open(body_path: Path) -> BinaryIO:
        """保留实际opened stream供测试核查关闭状态。

        Args:
            body_path: 本地body路径。

        Returns:
            生产helper返回的真实文件流。

        Raises:
            OSError: 路径无法打开时传播。
        """

        stream = original_open(body_path)
        opened.append(stream)
        return stream

    monkeypatch.setattr(native_module, "_open_body", tracked_open)
    target_code = native_module._open_and_verify_body.__code__
    opener_code = tracked_open.__code__
    armed = False
    previous_trace = sys.gettrace()

    def interrupt_after_open_return(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在caller恢复执行的第一行注入固定取消对象。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            asyncio.CancelledError: 在文件流返回的边界注入。
        """

        nonlocal armed
        if frame.f_code is opener_code and event == "return":
            armed = True
        elif armed and frame.f_code is target_code and event == "line":
            armed = False
            raise cancellation
        return interrupt_after_open_return

    sys.settrace(interrupt_after_open_return)
    try:
        with pytest.raises(asyncio.CancelledError) as raised:
            store.put_native_staging(intent, path)
    finally:
        sys.settrace(previous_trace)
    assert raised.value is cancellation
    assert len(opened) == 1 and opened[0].closed
    assert native.put_calls == []


@pytest.mark.parametrize("control_flow", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
def test_native_first_verified_stream_is_closed_before_next_phase(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control_flow: type[BaseException],
) -> None:
    """验证阶段finally完成后在下一阶段控制点中断时first已关闭。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。
        control_flow: 本case注入的控制流异常类型。

    Returns:
        无。

    Raises:
        AssertionError: first未关闭、原控制流身份变化或意外PUT时抛出。
    """

    content = b"first verification phase"
    intent = _intent(content)
    path = tmp_path / "first-verification-phase.bin"
    path.write_bytes(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    original_open = native_module._open_body
    opened: list[BinaryIO] = []
    cancellation = control_flow()
    injected = False
    target_code = native_module._open_and_verify_body.__code__
    previous_trace = sys.gettrace()

    def tracked_open(body_path: Path) -> BinaryIO:
        """保留first真实流以验证阶段finally已关闭。

        Args:
            body_path: 待打开的固定本地body路径。

        Returns:
            生产open helper返回的二进制流。

        Raises:
            OSError: 本地打开失败时传播。
        """

        stream = original_open(body_path)
        opened.append(stream)
        return stream

    monkeypatch.setattr(native_module, "_open_body", tracked_open)

    def interrupt_after_first_phase(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在first成功清理后的真实阶段检查行注入控制流。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: 未使用的trace事件载荷。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 当前控制流类型为KeyboardInterrupt时抛出。
            SystemExit: 当前控制流类型为SystemExit时抛出。
            asyncio.CancelledError: 当前控制流类型为取消时抛出。
        """

        nonlocal injected
        if frame.f_code is target_code and event == "line":
            source_line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if source_line == "if first_stat is None:":
                injected = True
                raise cancellation
        return interrupt_after_first_phase

    sys.settrace(interrupt_after_first_phase)
    try:
        with pytest.raises(control_flow) as raised:
            store.put_native_staging(intent, path)
    finally:
        sys.settrace(previous_trace)
    assert injected
    assert raised.value is cancellation
    assert len(opened) == 1 and opened[0].closed
    assert native.put_calls == []


def test_native_second_fd_is_closed_when_successful_return_is_interrupted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """成功移交return执行前中断时第二个文件流仍留在清理guard内。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离的本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 原控制流丢失、流未关闭或意外PUT时抛出。
    """

    content = b"second fd edge"
    intent = _intent(content)
    path = tmp_path / "second-fd-edge.bin"
    path.write_bytes(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    original_open = native_module._open_body
    opened: list[BinaryIO] = []
    cancellation = KeyboardInterrupt()

    def tracked_open(body_path: Path) -> BinaryIO:
        """保留两次真实open产生的stream。

        Args:
            body_path: 本地body路径。

        Returns:
            生产helper返回的真实文件流。

        Raises:
            OSError: 路径无法打开时传播。
        """

        stream = original_open(body_path)
        opened.append(stream)
        return stream

    monkeypatch.setattr(native_module, "_open_body", tracked_open)
    target_code = native_module._open_and_verify_body.__code__
    previous_trace = sys.gettrace()

    def interrupt_before_return(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在source语句return前注入，验证仍owned的第二个stream清理。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 在返回语句前注入原控制流对象。
        """

        if (
            frame.f_code is target_code
            and event == "line"
            and len(opened) == 2
            and linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip().startswith("return ")
        ):
            raise cancellation
        return interrupt_before_return

    sys.settrace(interrupt_before_return)
    try:
        with pytest.raises(KeyboardInterrupt) as raised:
            store.put_native_staging(intent, path)
    finally:
        sys.settrace(previous_trace)
    assert raised.value is cancellation
    assert len(opened) == 2
    assert all(stream.closed for stream in opened)
    assert native.put_calls == []


@pytest.mark.parametrize("control_flow", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
def test_native_second_fd_remains_owned_through_every_success_return_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control_flow: type[BaseException],
) -> None:
    """逐一中断第二真实fd取得后至成功返回间的每条实际执行行。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。
        control_flow: 本case注入的控制流异常类型。

    Returns:
        无。

    Raises:
        AssertionError: 任一执行边界未触发或first/second流未关闭时抛出。
    """

    content = b"second handoff lines"
    intent = _intent(content)
    path = tmp_path / "second-handoff-lines.bin"
    path.write_bytes(content)
    original_open = native_module._open_body
    target_code = native_module._open_and_verify_body.__code__
    opener_code: CodeType | None = None
    collected_streams: list[BinaryIO] = []
    success_lines: set[int] = set()
    armed = False
    previous_trace = sys.gettrace()

    def tracked_open(body_path: Path) -> BinaryIO:
        """保留真实first与second流供所有边界断言使用。

        Args:
            body_path: 待打开的固定本地body路径。

        Returns:
            生产open helper返回的二进制流。

        Raises:
            OSError: 本地打开失败时传播。
        """

        stream = original_open(body_path)
        collected_streams.append(stream)
        return stream

    monkeypatch.setattr(native_module, "_open_body", tracked_open)
    opener_code = tracked_open.__code__

    def collect_second_success_lines(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """采集第二流出生后的实际成功路径行号。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: 未使用的trace事件载荷。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            无。
        """

        nonlocal armed
        if frame.f_code is opener_code and event == "return" and len(collected_streams) == 2:
            armed = True
        elif armed and frame.f_code is target_code:
            if event == "line":
                success_lines.add(frame.f_lineno)
            elif event == "return":
                armed = False
        return collect_second_success_lines

    sys.settrace(collect_second_success_lines)
    try:
        returned = native_module._open_and_verify_body(path, intent, 4096)
    finally:
        sys.settrace(previous_trace)
    returned.close()
    assert len(collected_streams) == 2
    assert all(stream.closed for stream in collected_streams)
    assert success_lines

    for target_line in sorted(success_lines):
        collected_streams.clear()
        cancellation = control_flow()
        armed = False
        injected = False
        previous_trace = sys.gettrace()

        def interrupt_second_success_line(
            frame: FrameType,
            event: str,
            arg: None,
        ) -> TraceFunction | None:
            """在选定second所有权边界注入本case控制流对象。

            Args:
                frame: 当前Python执行帧。
                event: trace事件名称。
                arg: 未使用的trace事件载荷。

            Returns:
                继续接收事件的当前trace callback。

            Raises:
                KeyboardInterrupt: 当前控制流类型为KeyboardInterrupt时抛出。
                SystemExit: 当前控制流类型为SystemExit时抛出。
                asyncio.CancelledError: 当前控制流类型为取消时抛出。
            """

            nonlocal armed, injected
            if frame.f_code is opener_code and event == "return" and len(collected_streams) == 2:
                armed = True
            elif armed and frame.f_code is target_code and event == "line" and frame.f_lineno == target_line:
                armed = False
                injected = True
                raise cancellation
            return interrupt_second_success_line

        sys.settrace(interrupt_second_success_line)
        try:
            with pytest.raises(control_flow) as raised:
                native_module._open_and_verify_body(path, intent, 4096)
        finally:
            sys.settrace(previous_trace)
        assert injected
        assert raised.value is cancellation
        assert len(collected_streams) == 2
        assert all(stream.closed for stream in collected_streams)


@pytest.mark.parametrize("control_flow", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
def test_native_raw_stream_remains_owned_through_every_open_return_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control_flow: type[BaseException],
) -> None:
    """逐一中断raw fdopen真实流取得后至成功返回间的每条执行行。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。
        control_flow: 本case注入的控制流异常类型。

    Returns:
        无。

    Raises:
        AssertionError: 任一执行边界未触发或真实流未关闭时抛出。
    """

    path = tmp_path / "raw-return-lines.bin"
    path.write_bytes(b"raw stream")
    original_fdopen = os.fdopen
    opened: list[IO[bytes]] = []
    success_lines: set[int] = set()
    target_code = native_module._open_body.__code__
    fdopen_code: CodeType | None = None
    armed = False
    previous_trace = sys.gettrace()

    def tracked_fdopen(file_descriptor: int, mode: str) -> IO[bytes]:
        """保留os.fdopen创建的实际raw文件流。

        Args:
            file_descriptor: 已取得的原始文件描述符。
            mode: 二进制打开模式。

        Returns:
            原生fdopen创建的文件流。

        Raises:
            OSError: 原生fdopen失败时传播。
        """

        stream = original_fdopen(file_descriptor, mode)
        opened.append(stream)
        return stream

    monkeypatch.setattr(native_module.os, "fdopen", tracked_fdopen)
    fdopen_code = tracked_fdopen.__code__

    def collect_raw_success_lines(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """采集fdopen流出生后的实际成功路径行号。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: 未使用的trace事件载荷。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            无。
        """

        nonlocal armed
        if frame.f_code is fdopen_code and event == "return":
            armed = True
        elif armed and frame.f_code is target_code:
            if event == "line":
                success_lines.add(frame.f_lineno)
            elif event == "return":
                armed = False
        return collect_raw_success_lines

    sys.settrace(collect_raw_success_lines)
    try:
        returned = native_module._open_body(path)
    finally:
        sys.settrace(previous_trace)
    returned.close()
    assert len(opened) == 1 and opened[0].closed
    assert success_lines

    for target_line in sorted(success_lines):
        opened.clear()
        cancellation = control_flow()
        armed = False
        injected = False
        previous_trace = sys.gettrace()

        def interrupt_raw_success_line(
            frame: FrameType,
            event: str,
            arg: None,
        ) -> TraceFunction | None:
            """在选定raw流所有权边界注入本case控制流对象。

            Args:
                frame: 当前Python执行帧。
                event: trace事件名称。
                arg: 未使用的trace事件载荷。

            Returns:
                继续接收事件的当前trace callback。

            Raises:
                KeyboardInterrupt: 当前控制流类型为KeyboardInterrupt时抛出。
                SystemExit: 当前控制流类型为SystemExit时抛出。
                asyncio.CancelledError: 当前控制流类型为取消时抛出。
            """

            nonlocal armed, injected
            if frame.f_code is fdopen_code and event == "return":
                armed = True
            elif armed and frame.f_code is target_code and event == "line" and frame.f_lineno == target_line:
                armed = False
                injected = True
                raise cancellation
            return interrupt_raw_success_line

        sys.settrace(interrupt_raw_success_line)
        try:
            with pytest.raises(control_flow) as raised:
                native_module._open_body(path)
        finally:
            sys.settrace(previous_trace)
        assert injected
        assert raised.value is cancellation
        assert len(opened) == 1 and opened[0].closed


@pytest.mark.parametrize("control_flow", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
@pytest.mark.parametrize("close_failure", [False, True])
def test_native_fdopen_error_capture_interrupt_closes_raw_descriptor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control_flow: type[BaseException],
    close_failure: bool,
) -> None:
    """fdopen普通错误后捕获异常时中断仍关闭真实fd并保留控制流。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。
        control_flow: 本case注入的控制流异常类型。
        close_failure: 是否在真实fd关闭后报告一次普通错误。

    Returns:
        无。

    Raises:
        AssertionError: 控制流身份、fd释放或安全note不符时抛出。
    """

    path = tmp_path / "fdopen-error-capture.bin"
    path.write_bytes(b"fd bytes")
    original_open = os.open
    original_close = os.close
    descriptors: list[int] = []
    close_attempts: list[int] = []
    cancellation = control_flow()
    injected = False
    target_code = native_module._open_body.__code__
    previous_trace = sys.gettrace()

    def tracked_open(file_path: str | bytes | os.PathLike[str], flags: int, mode: int = 0o777) -> int:
        """保存生产open helper分配的真实fd。

        Args:
            file_path: 待打开文件路径。
            flags: open标志位。
            mode: 可选创建权限。

        Returns:
            原生open返回的真实文件描述符。

        Raises:
            OSError: 原生open失败时传播。
        """

        descriptor = original_open(file_path, flags, mode)
        descriptors.append(descriptor)
        return descriptor

    def failing_fdopen(file_descriptor: int, mode: str) -> BinaryIO:
        """在真实fd已取得时注入普通转换错误。

        Args:
            file_descriptor: 已分配的真实文件描述符。
            mode: 二进制文件模式。

        Returns:
            不返回流。

        Raises:
            OSError: 模拟fdopen转换失败。
        """

        del file_descriptor, mode
        raise OSError("fdopen ordinary failure")

    def tracked_close(file_descriptor: int) -> None:
        """执行真实close后可报告一次普通清理错误。

        Args:
            file_descriptor: 已取得的文件描述符。

        Returns:
            无。

        Raises:
            OSError: close完成后按参数注入普通故障。
        """

        close_attempts.append(file_descriptor)
        original_close(file_descriptor)
        if close_failure:
            raise OSError("fd close ordinary failure")

    monkeypatch.setattr(native_module.os, "open", tracked_open)
    monkeypatch.setattr(native_module.os, "fdopen", failing_fdopen)
    monkeypatch.setattr(native_module.os, "close", tracked_close)

    def interrupt_primary_capture(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在普通fdopen异常捕获赋值点注入本case控制流异常。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: 未使用的trace事件载荷。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 当前控制流类型为KeyboardInterrupt时抛出。
            SystemExit: 当前控制流类型为SystemExit时抛出。
            asyncio.CancelledError: 当前控制流类型为取消时抛出。
        """

        nonlocal injected
        if frame.f_code is target_code and event == "line":
            source_line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if source_line == "primary = exc":
                injected = True
                raise cancellation
        return interrupt_primary_capture

    sys.settrace(interrupt_primary_capture)
    try:
        with pytest.raises(control_flow) as raised:
            native_module._open_body(path)
    finally:
        sys.settrace(previous_trace)
    assert injected
    assert raised.value is cancellation
    assert len(descriptors) == 1
    assert close_attempts == descriptors
    with pytest.raises(OSError):
        os.fstat(descriptors[0])
    if close_failure:
        assert native_module._NATIVE_FILE_CLOSE_NOTE in raised.value.__notes__


@pytest.mark.parametrize("control_flow", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
@pytest.mark.parametrize("close_failure", [False, True])
def test_native_second_fstat_error_capture_interrupt_closes_owned_stream(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control_flow: type[BaseException],
    close_failure: bool,
) -> None:
    """第二fd真实fstat普通错误后捕获异常时中断仍关闭owned流。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。
        control_flow: 本case注入的控制流异常类型。
        close_failure: 是否在真实流关闭后报告一次普通错误。

    Returns:
        无。

    Raises:
        AssertionError: 原控制流身份、两条真实流关闭状态或安全note错误时抛出。
    """

    content = b"second fstat error capture"
    intent = _intent(content)
    path = tmp_path / "second-fstat-error-capture.bin"
    path.write_bytes(content)
    original_open = native_module._open_body
    original_fstat = os.fstat
    opened: list[BinaryIO] = []
    fstat_calls = 0
    cancellation = control_flow()
    injected = False
    target_code = native_module._open_and_verify_body.__code__
    previous_trace = sys.gettrace()

    def tracked_open(body_path: Path) -> BinaryIO:
        """返回first普通流与second可报告close错的真实fd流。

        Args:
            body_path: 待打开的固定本地body路径。

        Returns:
            对应phase新开真实文件的二进制流。

        Raises:
            OSError: 本地打开失败时传播。
        """

        if opened:
            stream: BinaryIO = _ObservedFileStream(
                body_path,
                OSError("second stream close ordinary failure") if close_failure else None,
            )
        else:
            stream = original_open(body_path)
        opened.append(stream)
        return stream

    def failing_second_fstat(file_descriptor: int) -> os.stat_result:
        """让真实first fstat成功并使owned second fstat普通失败。

        Args:
            file_descriptor: 被检查的真实文件描述符。

        Returns:
            first文件描述符对应的实际stat结果。

        Raises:
            OSError: 第二次fstat注入普通错误。
        """

        nonlocal fstat_calls
        fstat_calls += 1
        if fstat_calls == 2:
            raise OSError("second fstat ordinary failure")
        return original_fstat(file_descriptor)

    monkeypatch.setattr(native_module, "_open_body", tracked_open)
    monkeypatch.setattr(native_module.os, "fstat", failing_second_fstat)

    def interrupt_second_primary_capture(
        frame: FrameType,
        event: str,
        arg: None,
    ) -> TraceFunction | None:
        """在第二流普通fstat异常捕获赋值点注入原控制流对象。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: 未使用的trace事件载荷。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 当前控制流类型为KeyboardInterrupt时抛出。
            SystemExit: 当前控制流类型为SystemExit时抛出。
            asyncio.CancelledError: 当前控制流类型为取消时抛出。
        """

        nonlocal injected
        if frame.f_code is target_code and event == "line":
            source_line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if source_line == "second_primary = exc":
                injected = True
                raise cancellation
        return interrupt_second_primary_capture

    sys.settrace(interrupt_second_primary_capture)
    try:
        with pytest.raises(control_flow) as raised:
            native_module._open_and_verify_body(path, intent, 4096)
    finally:
        sys.settrace(previous_trace)
    assert injected
    assert raised.value is cancellation
    assert fstat_calls == 2
    assert len(opened) == 2
    assert all(stream.closed for stream in opened)
    if close_failure:
        assert native_module._NATIVE_FILE_CLOSE_NOTE in raised.value.__notes__


@pytest.mark.parametrize("close_failure", [None, OSError("safe fd close")])
def test_native_fdopen_control_flow_preserves_identity_and_closes_raw_descriptor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    close_failure: OSError | None,
) -> None:
    """fdopen控制流与os.close普通错组合时保留原异常并关闭真实fd。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离的本地body目录。
        close_failure: 可选注入的os.close普通错误。

    Returns:
        无。

    Raises:
        AssertionError: descriptor泄漏、重复close或异常身份错误时抛出。
    """

    path = tmp_path / "fdopen-interrupt.bin"
    path.write_bytes(b"fd bytes")
    original_open = os.open
    original_close = os.close
    descriptors: list[int] = []
    close_attempts: list[int] = []
    cancellation = asyncio.CancelledError()

    def tracked_open(file_path: str | bytes | os.PathLike[str], flags: int, mode: int = 0o777) -> int:
        """保存生产open helper分配的真实fd。

        Args:
            file_path: 待打开文件路径。
            flags: open标志位。
            mode: 可选创建权限。

        Returns:
            原生open返回的真实文件描述符。

        Raises:
            OSError: 原生open失败时传播。
        """

        descriptor = original_open(file_path, flags, mode)
        descriptors.append(descriptor)
        return descriptor

    def failing_fdopen(file_descriptor: int, mode: str) -> BinaryIO:
        """在descriptor已取得后注入原控制流对象。

        Args:
            file_descriptor: 已分配的文件描述符。
            mode: 二进制打开模式。

        Returns:
            不返回流；固定控制流异常会中断调用。

        Raises:
            asyncio.CancelledError: 注入的原异常实例。
        """

        del file_descriptor, mode
        raise cancellation

    def tracked_close(file_descriptor: int) -> None:
        """执行真实fd close后可附加一次普通清理错误。

        Args:
            file_descriptor: 已取得的文件描述符。

        Returns:
            无。

        Raises:
            OSError: 参数指定的清理故障。
        """

        close_attempts.append(file_descriptor)
        original_close(file_descriptor)
        if close_failure is not None:
            raise close_failure

    monkeypatch.setattr(native_module.os, "open", tracked_open)
    monkeypatch.setattr(native_module.os, "fdopen", failing_fdopen)
    monkeypatch.setattr(native_module.os, "close", tracked_close)
    with pytest.raises(asyncio.CancelledError) as raised:
        native_module._open_body(path)
    assert raised.value is cancellation
    assert len(descriptors) == 1
    assert close_attempts == descriptors
    with pytest.raises(OSError):
        os.fstat(descriptors[0])
    if close_failure is not None:
        assert native_module._NATIVE_FILE_CLOSE_NOTE in raised.value.__notes__


def test_native_stream_is_owned_at_first_line_after_fdopen_returns(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """fdopen成功返回后的首行中断时关闭实际stream并释放fd。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离的本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: stream未关闭、trace边界未命中或控制流身份错误时抛出。
    """

    path = tmp_path / "fdopen-return-edge.bin"
    path.write_bytes(b"stream bytes")
    original_fdopen = os.fdopen
    streams: list[IO[bytes]] = []
    cancellation = KeyboardInterrupt()
    armed = False
    injected = False
    open_body_code = native_module._open_body.__code__
    previous_trace = sys.gettrace()

    def tracked_fdopen(file_descriptor: int, mode: str) -> IO[bytes]:
        """记录实际fdopen创建的流对象。

        Args:
            file_descriptor: 已取得的文件描述符。
            mode: 二进制文件模式。

        Returns:
            原生fdopen创建的文件流。

        Raises:
            OSError: 原生fdopen失败时传播。
        """

        stream = original_fdopen(file_descriptor, mode)
        streams.append(stream)
        return stream

    monkeypatch.setattr(native_module.os, "fdopen", tracked_fdopen)

    def interrupt_after_fdopen(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在stream已赋给owner后首个下一语句前中断。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 到达实际fdopen移交边界时抛出。
        """

        nonlocal armed, injected
        if frame.f_code is tracked_fdopen.__code__ and event == "return":
            armed = True
        elif armed and frame.f_code is open_body_code and event == "line":
            source_line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if source_line == "descriptor = None":
                armed = False
                injected = True
                raise cancellation
        return interrupt_after_fdopen

    sys.settrace(interrupt_after_fdopen)
    try:
        with pytest.raises(KeyboardInterrupt) as raised:
            native_module._open_body(path)
    finally:
        sys.settrace(previous_trace)
    assert injected
    assert raised.value is cancellation
    assert len(streams) == 1 and streams[0].closed


def test_native_staging_rejects_symlink_and_policy_oversize_before_put(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """最终符号链接与超policy长度在PUT前拒绝。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地文件目录。

    Returns:
        无。

    Raises:
        AssertionError: 不可信path或超限内容到达PUT时抛出。
    """

    content = b"larger"
    intent = _intent(content)
    source = tmp_path / "source.bin"
    source.write_bytes(content)
    link = tmp_path / "link.bin"
    link.symlink_to(source)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store, _policy())
    with pytest.raises(OSError):
        store.put_native_staging(intent, link)
    assert native.put_calls == []
    capped_ordinary, capped_native = _FakeNativeS3Client(), _FakeNativeS3Client()
    capped_store = _install_clients_for_test(monkeypatch, capped_ordinary, capped_native)
    _configure(capped_store, _policy(max_object_bytes=3))
    with pytest.raises(NativeHistoryError) as capacity:
        capped_store.put_native_staging(intent, source)
    assert capacity.value.code is NativeHistoryErrorCode.CAPACITY
    assert capped_native.put_calls == []


def test_native_fifo_body_is_rejected_in_bounded_child_process(tmp_path: Path) -> None:
    """FIFO body在独立有界进程内快速拒绝，不等待writer连接。

    Args:
        tmp_path: 隔离的本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 子进程超时或未拒绝FIFO时抛出。
    """

    fifo_path = tmp_path / "body.fifo"
    os.mkfifo(fifo_path)
    child_source = (
        "from pathlib import Path; "
        "from tests.fins.test_native_file_history_s3 import _intent; "
        "from dayu.fins.storage.s3_native_versions import _open_and_verify_body; "
        "import sys; "
        "_open_and_verify_body(Path(sys.argv[1]), _intent(b'x'), 1024)"
    )
    completed = subprocess.run(
        [sys.executable, "-c", child_source, str(fifo_path)],
        capture_output=True,
        text=True,
        timeout=2.0,
        check=False,
    )
    assert completed.returncode != 0
    assert "NativeHistoryError" in completed.stderr


def test_native_put_requires_actual_version_checksum_and_retention(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """PUT缺失版本、错误checksum或回读retention不足都不返回staged事实。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: 不完整实际版本响应被接受时抛出。
    """

    content = b"native payload"
    intent = _intent(content)
    path = tmp_path / "body.bin"
    path.write_bytes(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    for version, checksum in (("null", None), ("v2", "wrong-checksum")):
        native.put_version_id = version
        native.put_checksum = checksum
        with pytest.raises(NativeHistoryError):
            store.put_native_staging(intent, path)
    native.put_version_id = "v3"
    native.put_checksum = None
    native.retention_until = datetime(2026, 10, 21, 2, 0, 0, tzinfo=UTC)
    with pytest.raises(NativeHistoryError) as raised:
        store.put_native_staging(intent, path)
    assert raised.value.code is NativeHistoryErrorCode.RETENTION_UNAVAILABLE
    assert len(native.put_calls) == 3


def test_native_put_and_copy_transport_errors_are_fixed_and_have_no_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """PUT或COPY返回不完整结果及SDK错误均失败关闭并不发行版本事实。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        tmp_path: 隔离本地body目录。

    Returns:
        无。

    Raises:
        AssertionError: SDK失败被吞掉或产生staged/copied结果时抛出。
    """

    intent = _intent()
    path = tmp_path / "body.bin"
    path.write_bytes(b"native payload")
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    native.put_status = 503
    with pytest.raises(NativeHistoryError) as bad_put:
        store.put_native_staging(intent, path)
    assert bad_put.value.code is NativeHistoryErrorCode.INVALID_RECORD
    native.put_status = 200
    native.fail_put_code = "InternalError"
    with pytest.raises(NativeHistoryError) as failed_put:
        store.put_native_staging(intent, path)
    assert failed_put.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN

    native.fail_put_code = None
    staged = StagedNativeObject(intent.staging_key, "stage-version-1", intent.raw_sha256, intent.byte_length)
    native.fail_copy_code = "InternalError"
    with pytest.raises(NativeHistoryError) as failed_copy:
        store.copy_native_final(intent, staged)
    assert failed_copy.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN


def test_native_copy_pins_source_version_and_checks_full_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """COPY绑定source VersionId并要求完整目标响应及相同source版本。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: source版本、metadata replacement或response核验回归时抛出。
    """

    intent = _intent()
    staged = StagedNativeObject(intent.staging_key, "stage-version-1", intent.raw_sha256, intent.byte_length)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    copied = store.copy_native_final(intent, staged)
    assert copied.final_key == intent.final_key
    assert copied.version_id == native.copy_version_id
    assert copied.copy_source_version_id == staged.version_id
    assert native.copy_calls == [
        (intent.staging_key, staged.version_id, intent.final_key, "COMPLIANCE", intent.retain_until)
    ]
    assert native.retention_calls == [(_BUCKET, intent.final_key, native.copy_version_id)]

    native.copy_source_version_id = "wrong-source"
    with pytest.raises(NativeHistoryError) as mismatch:
        store.copy_native_final(intent, staged)
    assert mismatch.value.code is NativeHistoryErrorCode.INVALID_RECORD
    native.copy_source_version_id = None
    native.copy_version_id = "null"
    with pytest.raises(NativeHistoryError):
        store.copy_native_final(intent, staged)


def test_native_copy_rejects_staged_identity_mismatch_before_rpc(monkeypatch: pytest.MonkeyPatch) -> None:
    """COPY不接受与intent长度或staging key不匹配的staged结果。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 非绑定staged结果触发远端COPY时抛出。
    """

    intent = _intent()
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    wrong = StagedNativeObject(intent.staging_key, "v1", intent.raw_sha256, intent.byte_length + 1)
    with pytest.raises(NativeHistoryError):
        store.copy_native_final(intent, wrong)
    assert native.copy_calls == []

    capped_ordinary, capped_native = _FakeNativeS3Client(), _FakeNativeS3Client()
    capped_store = _install_clients_for_test(monkeypatch, capped_ordinary, capped_native)
    _configure(capped_store, _policy(max_object_bytes=intent.byte_length - 1))
    with pytest.raises(NativeHistoryError) as capacity:
        capped_store.copy_native_final(
            intent, StagedNativeObject(intent.staging_key, "v1", intent.raw_sha256, intent.byte_length)
        )
    assert capacity.value.code is NativeHistoryErrorCode.CAPACITY
    assert capped_native.copy_calls == []


def test_native_candidate_read_counts_l_plus_one_once_and_closes_body(monkeypatch: pytest.MonkeyPatch) -> None:
    """精确GET遵守chunk上限、一次start及不可退款L+1预留。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 字节、确切VersionId、预算次数或Body关闭回归时抛出。
    """

    content = b"0123456789"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(len(content))
    actual = store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    assert actual == content
    assert native.get_calls == [(_BUCKET, intent.final_key, "final-version-1")]
    assert budget.attempts == 1
    assert budget.reserved_bytes == len(content) + 1
    assert native.raw_body is not None and native.raw_body.close_attempted and native.raw_body.closed


@pytest.mark.parametrize(
    "field", ["max_object_bytes", "max_native_read_reservation_bytes", "max_backend_attempts", "max_read_chunk_bytes"]
)
def test_native_candidate_read_rejects_budget_looser_than_policy_before_start_or_io(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
) -> None:
    """任何预算维度宽于配置policy时都在start、GET和spool之前拒绝。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        field: 超出policy的单一预算维度。

    Returns:
        无。

    Raises:
        AssertionError: 预算拒绝前已消耗reservation或创建后端资源时抛出。
    """

    policy = _policy()
    expected = _expected(_intent(b"x"))
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store, policy)
    policy_values = {
        "max_object_bytes": policy.read_limits.max_object_bytes,
        "max_native_read_reservation_bytes": policy.read_limits.max_native_read_reservation_bytes,
        "max_backend_attempts": policy.read_limits.max_backend_attempts,
        "max_read_chunk_bytes": policy.read_limits.max_read_chunk_bytes,
    }
    policy_values[field] += 1
    loose_limits = NativeReadLimits(**policy_values)
    budget = NativeReadBudget(loose_limits)
    reservation = budget.reserve(1)

    def forbidden_spool(*, max_size: int) -> _TrackedBytesIO:
        """验证拒绝路径不创建spool。

        Args:
            max_size: 生产代码请求的spool内存阈值。

        Returns:
            不返回spool；调用此函数表示测试失败。

        Raises:
            AssertionError: 非法预算已进入spool创建阶段时抛出。
        """

        del max_size
        raise AssertionError("spool must not be allocated")

    monkeypatch.setattr(native_module.tempfile, "SpooledTemporaryFile", forbidden_spool)
    with pytest.raises(NativeHistoryError) as failure:
        store.read_publication_candidate(expected, budget=budget, reservation=reservation)
    assert failure.value.code is NativeHistoryErrorCode.CAPACITY
    assert budget.attempts == 1
    with pytest.raises(NativeHistoryError):
        budget.observe(reservation, 0)
    assert native.get_calls == []


def test_native_candidate_read_uses_tighter_budget_chunk_without_second_reservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """较紧operation预算限制每次read chunk且只保留一次L+1。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: read chunk大于预算或预留语义变化时抛出。
    """

    content = b"abcdef"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    policy = _policy()
    _configure(store, policy)
    budget = NativeReadBudget(NativeReadLimits(1024, 4096, 4, 1))
    reservation = budget.reserve(len(content))
    assert store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation) == content
    assert native.raw_body is not None
    assert native.raw_body.read_sizes == [1] * (len(content) + 1)
    assert budget.attempts == 1
    assert budget.reserved_bytes == len(content) + 1


@pytest.mark.parametrize(
    "bad_field,bad_value",
    [
        ("get_version_id", "other-version"),
        ("include_get_version_id", False),
        ("get_content_length", 99),
        ("get_content_range", "bytes 0-1/2"),
        ("get_delete_marker", True),
        ("get_lock_mode", "GOVERNANCE"),
        ("get_retain_until", datetime(2026, 10, 21, 2, 0, 0, tzinfo=UTC)),
        ("include_get_retain_until", False),
        ("get_status", 206),
    ],
)
def test_native_candidate_read_rejects_untrusted_response_fields(
    monkeypatch: pytest.MonkeyPatch,
    bad_field: str,
    bad_value: str | int | bool | datetime,
) -> None:
    """GET版本、长度、状态与保留header任一冲突均关闭Body并拒绝。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        bad_field: 被破坏的typed响应字段名。
        bad_value: 与合法header冲突的值。

    Returns:
        无。

    Raises:
        AssertionError: 错误响应被接受或Body未关闭时抛出。
    """

    content = b"native payload"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    setattr(native, bad_field, bad_value)
    store, _ = _install_clients(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(len(content))
    with pytest.raises(NativeHistoryError):
        store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    assert native.raw_body is not None and native.raw_body.close_attempted and native.raw_body.closed


def test_native_candidate_read_rejects_short_long_and_bad_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET提前EOF、EOF探针发现多余字节或摘要错误均失败且预算不退款。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 非精确原始bytes返回或预算退款时抛出。
    """

    for content, expected_content, expected_code in (
        (b"short", b"declared longer", NativeHistoryErrorCode.INVALID_RECORD),
        (b"declared longer-extra", b"declared longer", NativeHistoryErrorCode.CAPACITY),
        (b"tampered-byte", b"intended-byte", NativeHistoryErrorCode.INVALID_RECORD),
    ):
        intent = _intent(expected_content)
        ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
        native.get_content = content
        native.get_content_length = len(expected_content)
        store = _install_clients_for_test(monkeypatch, ordinary, native)
        _configure(store)
        budget = NativeReadBudget(_policy().read_limits)
        reservation = budget.reserve(len(expected_content))
        with pytest.raises(NativeHistoryError) as raised:
            store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
        assert raised.value.code is expected_code
        assert budget.reserved_bytes == len(expected_content) + 1
        assert native.raw_body is not None and native.raw_body.closed


def test_native_candidate_read_handles_zero_length_and_missing_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """零长度物理版本可按EOF读取，缺失版本使用固定NOT_FOUND。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: EOF probe或missing错误ABI回归时抛出。
    """

    intent = _intent(b"")
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(0)
    assert store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation) == b""
    assert budget.reserved_bytes == 1

    missing_ordinary, missing_native = _FakeNativeS3Client(), _FakeNativeS3Client()
    missing_native.fail_get_code = "NoSuchVersion"
    missing_store = _install_clients_for_test(monkeypatch, missing_ordinary, missing_native)
    _configure(missing_store)
    missing_budget = NativeReadBudget(_policy().read_limits)
    missing_reservation = missing_budget.reserve(0)
    with pytest.raises(NativeHistoryError) as missing:
        missing_store.read_publication_candidate(
            _expected(intent), budget=missing_budget, reservation=missing_reservation
        )
    assert missing.value.code is NativeHistoryErrorCode.NOT_FOUND


def test_native_candidate_read_rejects_missing_body_and_transport_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """缺少GetObject Body或非missing SDK错误失败且预算已消耗一次。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 无Body被接受或远端错误映射/预算语义变化时抛出。
    """

    intent = _intent()
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = b"native payload"
    native.include_get_body = False
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(intent.byte_length)
    with pytest.raises(NativeHistoryError) as missing_body:
        store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    assert missing_body.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert native.raw_body is not None and not native.raw_body.close_attempted
    assert budget.attempts == 1

    failed_ordinary, failed_native = _FakeNativeS3Client(), _FakeNativeS3Client()
    failed_native.fail_get_code = "AccessDenied"
    failed_store = _install_clients_for_test(monkeypatch, failed_ordinary, failed_native)
    _configure(failed_store)
    failed_budget = NativeReadBudget(_policy().read_limits)
    failed_reservation = failed_budget.reserve(intent.byte_length)
    with pytest.raises(OSError, match="native S3 object read failed"):
        failed_store.read_publication_candidate(_expected(intent), budget=failed_budget, reservation=failed_reservation)
    assert failed_budget.attempts == 1


def test_native_candidate_read_preserves_control_flow_and_closes_all_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Body取消与spool关闭故障时保留原控制流对象并完成两侧清理。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 原取消被清理异常覆盖或资源未尝试关闭时抛出。
    """

    content = b"native payload"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    cancellation = asyncio.CancelledError()
    native_body_failure = cancellation
    native.get_read_failure = cancellation
    native.get_body_close_failure = OSError("safe body failure")
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(len(content))

    original_factory = native_module.tempfile.SpooledTemporaryFile
    spool = _TrackedBytesIO(b"")
    spool.close_failure = OSError("safe spool failure")

    def spool_factory(*, max_size: int) -> _TrackedBytesIO:
        """返回真实可观察spool并记录生产阈值。

        Args:
            max_size: native读取spool的配置上限。

        Returns:
            供生产代码写入的真实内存流。

        Raises:
            AssertionError: 意外spool阈值时抛出。
        """

        assert max_size > len(content)
        return spool

    monkeypatch.setattr(native_module.tempfile, "SpooledTemporaryFile", spool_factory)
    with pytest.raises(asyncio.CancelledError) as raised:
        store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    assert raised.value is native_body_failure
    assert _SAFE_BODY_CLOSE_NOTE in raised.value.__notes__
    assert native_module._NATIVE_SPOOL_CLOSE_NOTE in raised.value.__notes__
    assert native.raw_body is not None and native.raw_body.close_attempted and native.raw_body.closed
    assert spool.close_attempted and spool.closed
    monkeypatch.setattr(native_module.tempfile, "SpooledTemporaryFile", original_factory)


def test_native_read_closes_spool_when_cleanup_selector_is_interrupted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Body清理异常选择器被中断时，独立outer guard仍关闭spool。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: Body/spool清理或原中断异常身份错误时抛出。
    """

    content = b"selector payload"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    native.get_body_close_failure = OSError("safe body close")
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(len(content))
    spool = _TrackedBytesIO(b"")
    monkeypatch.setattr(native_module.tempfile, "SpooledTemporaryFile", lambda *, max_size: spool)
    cancellation = asyncio.CancelledError()

    def interrupt_selector(
        primary: BaseException | None,
        cleanup: BaseException,
        note: str,
        notes: list[str],
    ) -> BaseException:
        """在Body已关闭而spool仍owned时中断异常选择。

        Args:
            primary: 原操作异常。
            cleanup: Body.close异常。
            note: 固定资源说明。
            notes: 待附加的安全说明列表。

        Returns:
            不返回异常；测试注入的控制流会中断调用。

        Raises:
            asyncio.CancelledError: 注入的原控制流对象。
        """

        del primary, cleanup, note, notes
        raise cancellation

    monkeypatch.setattr(native_module, "_prefer_native_cleanup", interrupt_selector)
    with pytest.raises(asyncio.CancelledError) as raised:
        store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    assert raised.value is cancellation
    assert native.raw_body is not None and native.raw_body.close_attempted and native.raw_body.closed
    assert spool.close_attempted and spool.closed


def test_native_read_owns_body_at_first_line_after_get_object_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GetObject返回后的首行中断仍从response回收真实Body。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: Body未关闭或原控制流对象身份改变时抛出。
    """

    content = b"get return edge"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(len(content))
    cancellation = asyncio.CancelledError()
    armed = False
    get_code = _FakeNativeS3Client.get_object.__code__
    read_code = native_module.read_native_version.__code__
    previous_trace = sys.gettrace()

    def interrupt_after_get(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在真实typed fake返回后、response后续处理前中断。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            asyncio.CancelledError: 在Body返回边界注入。
        """

        nonlocal armed
        if frame.f_code is get_code and event == "return":
            armed = True
        elif armed and frame.f_code is read_code and event == "line":
            armed = False
            raise cancellation
        return interrupt_after_get

    sys.settrace(interrupt_after_get)
    try:
        with pytest.raises(asyncio.CancelledError) as raised:
            store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    finally:
        sys.settrace(previous_trace)
    assert raised.value is cancellation
    assert native.raw_body is not None and native.raw_body.close_attempted and native.raw_body.closed


def test_native_read_cleans_body_and_spool_when_operation_to_finally_is_interrupted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """操作异常已发生而清理刚开始时被中断，嵌套finally仍释放Body与spool。

    Args:
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 资源状态、原控制流身份或无返回字节合同不符时抛出。
    """

    content = b"operation cleanup edge"
    intent = _intent(content)
    ordinary, native = _FakeNativeS3Client(), _FakeNativeS3Client()
    native.get_content = content
    native.get_read_failure = OSError("safe read failure")
    store = _install_clients_for_test(monkeypatch, ordinary, native)
    _configure(store)
    budget = NativeReadBudget(_policy().read_limits)
    reservation = budget.reserve(len(content))
    spool = _TrackedBytesIO(b"")
    monkeypatch.setattr(native_module.tempfile, "SpooledTemporaryFile", lambda *, max_size: spool)
    cancellation = KeyboardInterrupt()
    read_code = native_module.read_native_version.__code__
    armed = False
    previous_trace = sys.gettrace()

    def interrupt_before_cleanup(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在primary记录语句执行前中断，并要求其try的finally负责清理。

        Args:
            frame: 当前Python执行帧。
            event: trace事件名称。
            arg: trace事件关联值。

        Returns:
            继续接收事件的当前trace callback。

        Raises:
            KeyboardInterrupt: 在处理与资源清理交界处注入。
        """

        nonlocal armed
        if frame.f_code is read_code and event == "line":
            source_line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if (
                source_line == "primary = exc"
                and frame.f_locals.get("body") is not None
                and frame.f_locals.get("spool") is spool
            ):
                armed = True
                raise cancellation
        return interrupt_before_cleanup

    sys.settrace(interrupt_before_cleanup)
    try:
        with pytest.raises(KeyboardInterrupt) as raised:
            store.read_publication_candidate(_expected(intent), budget=budget, reservation=reservation)
    finally:
        sys.settrace(previous_trace)
    assert armed
    assert raised.value is cancellation
    assert native.raw_body is not None and native.raw_body.close_attempted and native.raw_body.closed
    assert spool.close_attempted and spool.closed


def _install_clients_for_test(
    monkeypatch: pytest.MonkeyPatch,
    ordinary: _FakeNativeS3Client,
    native: _FakeNativeS3Client,
) -> S3FileStore:
    """为一个case安装新store，避免复用已消费client工厂。

    Args:
        monkeypatch: pytest monkeypatch fixture。
        ordinary: 普通client。
        native: native client。

    Returns:
        新构造的S3FileStore。

    Raises:
        ValueError: S3FileStore参数无效时抛出。
    """

    store, _ = _install_clients(monkeypatch, ordinary, native)
    return store


class _LoopbackS3Handler(BaseHTTPRequestHandler):
    """为真实botocore client提供只绑定loopback的故障S3响应。"""

    requests: list[str] = []
    put_requests: list[tuple[str, dict[str, str], bytes]] = []
    wire_requests: list[tuple[str, str, str]] = []
    region_fault: str | None = None
    region_fault_scope: str | None = None

    def _record_wire_request(self) -> None:
        """记录HTTP方法、路径与签名头以检查SDK是否隐式重试。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        authorization = self.headers.get("Authorization", "")
        self.__class__.wire_requests.append((self.command, self.path, authorization))

    def _send_region_fault(self) -> bool:
        """按当前测试范围返回区域错误并报告是否已完成响应。

        Args:
            无。

        Returns:
            当前请求是否已收到注入的区域错误响应。

        Raises:
            OSError: loopback连接写入失败时传播。
        """

        if self.__class__.region_fault is None:
            return False
        if self.__class__.region_fault_scope == "retention" and "retention" not in self.path:
            return False
        if self.__class__.region_fault_scope == "object" and "versionId=" not in self.path:
            return False
        if self.__class__.region_fault in {"redirect", "redirect-no-region"}:
            self.send_response(301)
            if self.__class__.region_fault == "redirect":
                self.send_header("x-amz-bucket-region", "us-west-2")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        body = (
            b"<Error><Code>AuthorizationHeaderMalformed</Code><Message>region mismatch</Message>"
            b"<Region>us-west-2</Region></Error>"
        )
        self.send_response(400)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def do_GET(self) -> None:
        """回送bucket准入XML或精确版本GET故障。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: loopback连接写入失败时由HTTPServer处理。
        """

        self._record_wire_request()
        if self._send_region_fault():
            return
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        if "retention" in query:
            status = 200
            body = (
                b"<Retention><Mode>COMPLIANCE</Mode><RetainUntilDate>2026-10-21T02:00:01Z</RetainUntilDate></Retention>"
            )
        elif "versioning" in query:
            status = 200
            body = b"<VersioningConfiguration><Status>Enabled</Status></VersioningConfiguration>"
        elif "object-lock" in query:
            status = 200
            body = b"<ObjectLockConfiguration><ObjectLockEnabled>Enabled</ObjectLockEnabled></ObjectLockConfiguration>"
        else:
            self.__class__.requests.append(self.path)
            version_ids = query.get("versionId", [])
            version_id = version_ids[0] if version_ids else ""
            if version_id == "embedded-error":
                status = 200
                body = b"<Error><Code>InternalError</Code><Message>embedded</Message></Error>"
            elif version_id == "read-timeout":
                time.sleep(0.35)
                status = 503
                body = b"<Error><Code>SlowDown</Code><Message>temporary</Message></Error>"
            elif version_id == "service-unavailable":
                status = 503
                body = b"<Error><Code>SlowDown</Code><Message>temporary</Message></Error>"
            else:
                status = 500
                body = b"<Error><Code>InternalError</Code><Message>temporary</Message></Error>"
        self.send_response(status)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_PUT(self) -> None:
        """回送CopyObject内嵌错误或503并记录原始版本头。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: loopback连接写入失败时由HTTPServer处理。
        """

        self._record_wire_request()
        if self._send_region_fault():
            return
        copy_source = self.headers.get("x-amz-copy-source", "")
        if not copy_source:
            content_length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(content_length)
            normalized_headers = {key.lower(): value for key, value in self.headers.items()}
            self.__class__.put_requests.append((self.path, normalized_headers, body))
            self.send_response(200)
            self.send_header("x-amz-version-id", "loopback-staging-version")
            checksum = self.headers.get("x-amz-checksum-sha256")
            if checksum is not None:
                self.send_header("x-amz-checksum-sha256", checksum)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.__class__.requests.append(f"PUT {self.path} {copy_source}")
        if "embedded-source" in copy_source:
            status = 200
            body = b"<Error><Code>InternalError</Code><Message>embedded</Message></Error>"
        else:
            status = 503
            body = b"<Error><Code>SlowDown</Code><Message>temporary</Message></Error>"
        self.send_response(status)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self) -> None:
        """记录并回答SDK可能发起的隐式HEAD探测。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: loopback连接写入失败时传播。
        """

        self._record_wire_request()
        self.send_response(301)
        self.send_header("x-amz-bucket-region", "us-west-2")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: str) -> None:
        """屏蔽本地测试server的访问日志。

        Args:
            format: HTTP server日志格式。
            args: 格式化参数。

        Returns:
            无。

        Raises:
            无。
        """

        del format, args


@pytest.mark.parametrize("version_id", ["embedded-error", "service-unavailable", "read-timeout"])
def test_native_client_makes_one_attempt_against_loopback_fault_server(version_id: str) -> None:
    """真实botocore client遇内嵌错误或503时只向loopback请求一次。

    Args:
        version_id: 故障对象版本，用于选择loopback响应。

    Returns:
        无。

    Raises:
        AssertionError: SDK隐式重试或发生非loopback请求时抛出。
    """

    _LoopbackS3Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackS3Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    endpoint = f"http://127.0.0.1:{server.server_port}"
    policy = NativeHistoryPolicy(
        repository_id=UUID(_REPOSITORY_ID),
        store_id=UUID(_STORE_ID),
        policy_id=UUID(_POLICY_ID),
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        retention_seconds=3600,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=0.1 if version_id == "read-timeout" else 2.0,
        max_operation_targets=1,
        max_metadata_files=2,
        max_metadata_bytes=1024,
        read_limits=NativeReadLimits(100, 4096, 4, 16),
    )
    store = S3FileStore(
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        access_key="loopback-access",
        secret_key="loopback-secret",
    )
    try:
        store.configure_native_history(policy, access_key="loopback-native", secret_key="loopback-native-secret")
        expected = NativeVersionReadSpec(
            final_key="AAPL/filings/doc-1/report.pdf",
            final_version_id=version_id,
            raw_sha256=hashlib.sha256(b"x").hexdigest(),
            byte_length=1,
            retain_until=_RETAIN_UNTIL,
        )
        budget = NativeReadBudget(policy.read_limits)
        reservation = budget.reserve(1)
        if version_id == "embedded-error":
            with pytest.raises(NativeHistoryError) as raised:
                store.read_publication_candidate(expected, budget=budget, reservation=reservation)
            assert raised.value.code is NativeHistoryErrorCode.INVALID_RECORD
        else:
            with pytest.raises(OSError, match="native S3 object read failed"):
                store.read_publication_candidate(expected, budget=budget, reservation=reservation)
        assert len(_LoopbackS3Handler.requests) == 1
        assert f"versionId={version_id}" in _LoopbackS3Handler.requests[0]
    finally:
        store.close()
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("source_version", ["embedded-source", "unavailable-source"])
def test_native_copy_makes_one_attempt_for_embedded_error_and_503(source_version: str) -> None:
    """真实botocore CopyObject遇HTTP200 Error或503不重试并固定失败。

    Args:
        source_version: 用于选择loopback错误响应的源版本值。

    Returns:
        无。

    Raises:
        AssertionError: COPY产生返回结果、丢失源版本头或SDK重复请求时抛出。
    """

    _LoopbackS3Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackS3Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    endpoint = f"http://127.0.0.1:{server.server_port}"
    policy = NativeHistoryPolicy(
        repository_id=UUID(_REPOSITORY_ID),
        store_id=UUID(_STORE_ID),
        policy_id=UUID(_POLICY_ID),
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        retention_seconds=3600,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=2.0,
        max_operation_targets=1,
        max_metadata_files=2,
        max_metadata_bytes=1024,
        read_limits=NativeReadLimits(100, 4096, 4, 16),
    )
    store = S3FileStore(
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        access_key="loopback-access",
        secret_key="loopback-secret",
    )
    try:
        store.configure_native_history(policy, access_key="loopback-native", secret_key="loopback-native-secret")
        intent = _intent()
        staged = StagedNativeObject(intent.staging_key, source_version, intent.raw_sha256, intent.byte_length)
        with pytest.raises(NativeHistoryError) as failure:
            store.copy_native_final(intent, staged)
        assert failure.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert len(_LoopbackS3Handler.requests) == 1
        request = _LoopbackS3Handler.requests[0]
        assert request.startswith("PUT ")
        assert f"versionId={source_version}" in request
    finally:
        store.close()
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("region_error", ["redirect", "redirect-no-region", "authorization"])
@pytest.mark.parametrize("operation", ["admission", "read", "put", "copy", "retention"])
def test_native_region_redirect_is_suppressed_without_hidden_head_or_resign(
    tmp_path: Path,
    operation: str,
    region_error: str,
) -> None:
    """native SDK面对区域提示只发预期请求，不隐式HEAD或改签名区域。

    Args:
        tmp_path: 隔离本地body目录。
        operation: 覆盖准入、读取、PUT、COPY或保留回读的调用阶段。
        region_error: HTTP 301桶区域头或AuthorizationHeaderMalformed错误。

    Returns:
        无。

    Raises:
        AssertionError: SDK产生隐式探测/重试或区域签名漂移时抛出。
    """

    _LoopbackS3Handler.requests = []
    _LoopbackS3Handler.put_requests = []
    _LoopbackS3Handler.wire_requests = []
    _LoopbackS3Handler.region_fault = None
    _LoopbackS3Handler.region_fault_scope = None
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackS3Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    endpoint = f"http://127.0.0.1:{server.server_port}"
    policy = NativeHistoryPolicy(
        repository_id=UUID(_REPOSITORY_ID),
        store_id=UUID(_STORE_ID),
        policy_id=UUID(_POLICY_ID),
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        retention_seconds=3600,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=2.0,
        max_operation_targets=1,
        max_metadata_files=2,
        max_metadata_bytes=1024,
        read_limits=NativeReadLimits(1024, 4096, 4, 16),
    )
    store = S3FileStore(
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        access_key="loopback-access",
        secret_key="loopback-secret",
    )
    try:
        if operation == "admission":
            _LoopbackS3Handler.region_fault = region_error
            _LoopbackS3Handler.region_fault_scope = "all"
            with pytest.raises(NativeHistoryError):
                store.configure_native_history(
                    policy, access_key="loopback-native", secret_key="loopback-native-secret"
                )
            expected_methods = ["GET"]
        else:
            store.configure_native_history(policy, access_key="loopback-native", secret_key="loopback-native-secret")
            _LoopbackS3Handler.wire_requests = []
            _LoopbackS3Handler.region_fault = region_error
            _LoopbackS3Handler.region_fault_scope = (
                "retention" if operation == "retention" else ("object" if operation == "read" else "all")
            )
            if operation == "read":
                expected = NativeVersionReadSpec(
                    final_key="AAPL/filings/doc-1/report.pdf",
                    final_version_id="redirect-version",
                    raw_sha256=hashlib.sha256(b"x").hexdigest(),
                    byte_length=1,
                    retain_until=_RETAIN_UNTIL,
                )
                budget = NativeReadBudget(policy.read_limits)
                with pytest.raises((NativeHistoryError, OSError)):
                    store.read_publication_candidate(expected, budget=budget, reservation=budget.reserve(1))
                expected_methods = ["GET"]
            elif operation == "put":
                body = b"redirect body"
                intent = _intent(body)
                path = tmp_path / "redirect-put.bin"
                path.write_bytes(body)
                with pytest.raises(NativeHistoryError):
                    store.put_native_staging(intent, path)
                expected_methods = ["PUT"]
            elif operation == "copy":
                intent = _intent()
                staged = StagedNativeObject(intent.staging_key, "source-v1", intent.raw_sha256, intent.byte_length)
                with pytest.raises(NativeHistoryError):
                    store.copy_native_final(intent, staged)
                expected_methods = ["PUT"]
            else:
                body = b"retention body"
                intent = _intent(body)
                path = tmp_path / "redirect-retention.bin"
                path.write_bytes(body)
                with pytest.raises(NativeHistoryError):
                    store.put_native_staging(intent, path)
                expected_methods = ["PUT", "GET"]
        requests = _LoopbackS3Handler.wire_requests
        assert [method for method, _path, _authorization in requests] == expected_methods
        assert all(method != "HEAD" for method, _path, _authorization in requests)
        assert all("/us-east-1/s3/aws4_request" in auth for _method, _path, auth in requests)
    finally:
        store.close()
        server.shutdown()
        server.server_close()
        server_thread.join()
        _LoopbackS3Handler.region_fault = None
        _LoopbackS3Handler.region_fault_scope = None


def test_native_put_transmits_checksum_and_retention_headers_to_loopback(tmp_path: Path) -> None:
    """真实botocore PUT序列化原SHA checksum、COMPLIANCE与UTC保留头。

    Args:
        tmp_path: 隔离的本地body路径。

    Returns:
        无。

    Raises:
        AssertionError: SDK未实际发送约定字节、checksum或retention header时抛出。
    """

    _LoopbackS3Handler.requests = []
    _LoopbackS3Handler.put_requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackS3Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    endpoint = f"http://127.0.0.1:{server.server_port}"
    policy = NativeHistoryPolicy(
        repository_id=UUID(_REPOSITORY_ID),
        store_id=UUID(_STORE_ID),
        policy_id=UUID(_POLICY_ID),
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        retention_seconds=3600,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=2.0,
        max_operation_targets=1,
        max_metadata_files=2,
        max_metadata_bytes=1024,
        read_limits=NativeReadLimits(1024, 4096, 4, 16),
    )
    store = S3FileStore(
        endpoint_url=endpoint,
        region=_REGION,
        bucket=_BUCKET,
        access_key="loopback-access",
        secret_key="loopback-secret",
    )
    content = b"wire payload"
    intent = _intent(content)
    body_path = tmp_path / "wire-body.bin"
    body_path.write_bytes(content)
    try:
        store.configure_native_history(policy, access_key="loopback-native", secret_key="loopback-native-secret")
        staged = store.put_native_staging(intent, body_path)
        assert staged.version_id == "loopback-staging-version"
        assert len(_LoopbackS3Handler.put_requests) == 1
        path, headers, received_body = _LoopbackS3Handler.put_requests[0]
        assert path == f"/{_BUCKET}/{intent.staging_key}"
        assert received_body == content
        assert headers["x-amz-sdk-checksum-algorithm"] == "SHA256"
        assert headers["x-amz-checksum-sha256"] == base64.b64encode(bytes.fromhex(intent.raw_sha256)).decode("ascii")
        assert headers["x-amz-object-lock-mode"] == "COMPLIANCE"
        assert headers["x-amz-object-lock-retain-until-date"].startswith("2026-10-21T02:00:01")
    finally:
        store.close()
        server.shutdown()
        server.server_close()
        server_thread.join()


# S4b 新增测试：原 S4a 测试及其辅助定义保持逐字不变。
class _S4bScriptedBody(StreamingBody):
    """仅在 fake SDK Body 边界返回指定真实 bytes 或原异常。"""

    def __init__(self, raw: _TrackedBytesIO, steps: list[bytes | BaseException]) -> None:
        """绑定真实可关闭 raw。参数为 raw 与读取步骤；无返回；不抛异常。"""
        super().__init__(raw, len(raw.getvalue()))
        self.steps = list(steps)
        self.requested: list[int | None] = []

    def read(self, amt: int | None = None) -> bytes:
        """返回下一个 fake SDK chunk。参数为请求长度；返回 bytes；原步骤异常直接传播。"""
        self.requested.append(amt)
        step = self.steps.pop(0) if self.steps else b""
        if isinstance(step, BaseException):
            raise step
        return step


class _S4bExecutionClient(_FakeNativeS3Client):
    """在唯一 get_object 边界注入故障，保留已有真实 Body/close fake。"""

    def __init__(self) -> None:
        """建立 SDK fake。无参数、无返回；不抛异常。"""
        super().__init__()
        self.get_failure: BaseException | None = None
        self.steps: list[bytes | BaseException] | None = None
        self.scripted_body: _S4bScriptedBody | None = None

    def get_object(self, *, Bucket: str, Key: str, VersionId: str) -> _GetResponse:
        """模拟一次真实 SDK 调用。参数为精确版本；返回 response；配置故障原样传播。"""
        if self.get_failure is not None:
            self.get_calls.append((Bucket, Key, VersionId))
            raise self.get_failure
        response = super().get_object(Bucket=Bucket, Key=Key, VersionId=VersionId)
        if self.steps is not None:
            assert self.raw_body is not None
            self.scripted_body = _S4bScriptedBody(self.raw_body, self.steps)
            response["Body"] = self.scripted_body
        return response


class _S4bEndpointSubclass(s4b_sdk_errors.EndpointConnectionError):
    """精确异常类型白名单的子类反例。"""


def _s4b_execution(store: S3FileStore | None, content: bytes) -> native_module._NativeReadExecution:
    """发行一次真实 budget/token owner。参数为 store 和内容；返回 owner；预算错误传播。"""
    budget = NativeReadBudget(_policy().read_limits)
    return native_module._NativeReadExecution(store, _expected(_intent(content)), budget, budget.reserve(len(content)))


def _s4b_store(
    monkeypatch: pytest.MonkeyPatch, native: _S4bExecutionClient, policy: NativeHistoryPolicy | None = None
) -> S3FileStore:
    """复用已有 two-client 安装。参数为补丁器、fake 和 P2；返回 store；准入异常传播。"""
    store, _ = _install_clients(monkeypatch, _FakeNativeS3Client(), native)
    _configure(store, policy)
    return store


@pytest.mark.parametrize("content", [b"", b"abcdefg"])
def test_s4b_execution_success_is_actual_bytes_and_once(monkeypatch: pytest.MonkeyPatch, content: bytes) -> None:
    """成功 owner 保存原 bytes 且不能再次执行。参数为补丁器和内容；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_content = content
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, content)
    assert not execution.exited and not execution.started and execution.content is None
    result = store._execute_native_read(execution)
    assert type(result) is bytes and result == content and execution.content is result
    assert execution.exited and not execution.failed and execution.resources_closed
    assert execution.actual_received_bytes == len(content) and execution.failed_actual is None
    assert not execution.recoverable_no_response
    assert execution.body is not None and execution.spool is not None
    assert execution.budget.attempts == 1 and execution.budget.reserved_bytes == len(content) + 1
    assert native.raw_body is not None and native.raw_body.closed
    with pytest.raises(NativeHistoryError) as caught:
        store._execute_native_read(execution)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT and len(native.get_calls) == 1


@pytest.mark.parametrize(
    "failure",
    [
        s4b_sdk_errors.EndpointConnectionError(endpoint_url=_ENDPOINT),
        s4b_sdk_errors.ConnectionClosedError(endpoint_url=_ENDPOINT),
        s4b_sdk_errors.ReadTimeoutError(endpoint_url=_ENDPOINT),
        s4b_sdk_errors.ConnectTimeoutError(endpoint_url=_ENDPOINT),
    ],
)
def test_s4b_execution_exact_get_no_response_unknown(monkeypatch: pytest.MonkeyPatch, failure: BaseException) -> None:
    """仅四种精确未响应 GET 进入 pending。参数为补丁器和故障；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_failure = failure
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, b"abc")
    with pytest.raises(NativeHistoryError) as caught:
        store._execute_native_read(execution)
    assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is failure
    assert execution.exited and execution.failed and execution.recoverable_no_response
    assert execution.actual_received_bytes == 0 and execution.failed_actual is None
    assert execution.resources_closed and execution.body is None and execution.spool is None
    assert execution.budget.attempts == 1 and execution.budget.reserved_bytes == 4
    assert len(native.get_calls) == 1
    with pytest.raises(NativeHistoryError):
        store._execute_native_read(execution)
    assert len(native.get_calls) == 1


@pytest.mark.parametrize(
    "failure",
    [
        _S4bEndpointSubclass(endpoint_url=_ENDPOINT),
        s4b_sdk_errors.SSLError(endpoint_url=_ENDPOINT, error=OSError("controlled")),
        s4b_sdk_errors.BotoCoreError(),
        OSError("controlled"),
        _client_error("AccessDenied"),
    ],
)
def test_s4b_execution_other_get_errors_do_not_qualify(monkeypatch: pytest.MonkeyPatch, failure: BaseException) -> None:
    """子类、SSL、普通及 SDK 认证错误不升级窄 pending。参数为补丁器和故障；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_failure = failure
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, b"abc")
    with pytest.raises(OSError):
        store._execute_native_read(execution)
    assert execution.exited and execution.failed and not execution.recoverable_no_response
    assert execution.failed_actual == 0 and execution.actual_received_bytes == 0 and execution.resources_closed
    assert execution.budget.reserved_bytes == 4 and len(native.get_calls) == 1


def test_s4b_ordinary_public_read_keeps_oserror_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """旧公开 S2 读取不因异常类型新增 pending 合同。参数为补丁器；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_failure = s4b_sdk_errors.EndpointConnectionError(endpoint_url=_ENDPOINT)
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, b"abc")
    with pytest.raises(OSError) as caught:
        store.read_publication_candidate(execution.spec, budget=execution.budget, reservation=execution.reservation)
    assert type(caught.value) is OSError and len(native.get_calls) == 1
    assert execution.budget.reserved_bytes == 4


@pytest.mark.parametrize("bound", [False, True])
def test_s4b_execution_wrong_store_rejects_before_start(monkeypatch: pytest.MonkeyPatch, bound: bool) -> None:
    """错 store 或无绑定 owner 均不调用 SDK。参数为补丁器及绑定选项；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    store = _s4b_store(monkeypatch, native)
    other = _s4b_store(monkeypatch, _S4bExecutionClient()) if bound else None
    execution = _s4b_execution(other, b"abc")
    with pytest.raises(NativeHistoryError) as caught:
        store._execute_native_read(execution)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    assert not execution.started and not execution.exited and native.get_calls == []
    assert execution.budget.reserved_bytes == 4


@pytest.mark.parametrize("partial", [False, True])
def test_s4b_body_transport_never_qualifies_as_no_response(monkeypatch: pytest.MonkeyPatch, partial: bool) -> None:
    """Body 内同类 transport 只记录实际已返回字节。参数为补丁器及部分读取选项；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_content = b"abcdef"
    failure = s4b_sdk_errors.ReadTimeoutError(endpoint_url=_ENDPOINT)
    native.steps = [b"abc", failure] if partial else [failure]
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, native.get_content)
    with pytest.raises(OSError):
        store._execute_native_read(execution)
    assert not execution.recoverable_no_response and execution.exited and execution.failed
    assert execution.actual_received_bytes == (3 if partial else 0)
    assert execution.failed_actual == execution.actual_received_bytes and execution.resources_closed
    assert execution.budget.reserved_bytes == 7 and native.raw_body is not None and native.raw_body.closed


@pytest.mark.parametrize(
    "content,steps,actual,failed_actual",
    [
        (b"abcdef", [b"abcd"], 4, 4),
        (b"abc", [b"abc", b"x"], 4, 4),
        (b"abc", [b"abcdef"], 6, None),
        (b"abc", [b"ab", b""], 2, 2),
        (b"abc", [b"xyz", b""], 3, 3),
    ],
)
def test_s4b_execution_counts_before_oversize_eof_and_hash_checks(
    monkeypatch: pytest.MonkeyPatch, content: bytes, steps: list[bytes], actual: int, failed_actual: int | None
) -> None:
    """先精确计量再校验，超过 L+1 不能构造 FAILED 数。参数为故障矩阵；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_content = content
    native.steps = list(steps)
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, content)
    with pytest.raises(NativeHistoryError):
        store._execute_native_read(execution)
    assert execution.actual_received_bytes == actual and execution.failed_actual == failed_actual
    assert (
        execution.exited and execution.failed and execution.resources_closed and not execution.recoverable_no_response
    )
    assert execution.budget.attempts == 1 and execution.budget.reserved_bytes == len(content) + 1


def test_s4b_nonbytes_body_marks_meter_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """非 bytes 返回不猜计量。参数为补丁器；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_content = b"abc"
    native.steps = []
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, b"abc")
    monkeypatch.setattr(_S4bScriptedBody, "read", lambda self, amt: bytearray(b"abc"))
    with pytest.raises(NativeHistoryError) as caught:
        store._execute_native_read(execution)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert not execution.metered and execution.actual_received_bytes == 0 and execution.failed_actual is None
    assert execution.resources_closed and not execution.recoverable_no_response


@pytest.mark.parametrize("failure", [OSError("body close"), asyncio.CancelledError(), GeneratorExit()])
def test_s4b_close_failure_retains_actual_owner_without_failed_receipt(
    monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    """关闭失败即使 closed 真也不能发 FAILED。参数为补丁器及故障；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_content = b"abc"
    native.get_body_close_failure = failure
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, native.get_content)
    with pytest.raises(type(failure)) as caught:
        store._execute_native_read(execution)
    assert caught.value is failure and execution.body is not None and execution.spool is not None
    assert native.raw_body is not None and native.raw_body.closed
    assert execution.failed_actual is None and not execution.resources_closed and not execution.recoverable_no_response
    assert execution.actual_received_bytes == 3 and execution.budget.reserved_bytes == 4
    assert execution.exited and execution.failed and execution.content is None


@pytest.mark.parametrize("seconds", [1800, 3600])
def test_s4b_bound_publication_uses_original_deadline_and_stage_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, seconds: int
) -> None:
    """P2 较短或相等仍保留 P1 截止及原 staging 版本。参数为补丁器、根和保留秒；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    original = _policy()
    current = replace(original, retention_seconds=seconds)
    store = _s4b_store(monkeypatch, native, current)
    intent = _intent(b"abc")
    body = tmp_path / "body"
    body.write_bytes(b"abc")
    staged = store._put_native_staging_bound(intent, body, original_policy=original)
    copied = store._copy_native_final_bound(intent, staged, original_policy=original)
    assert len(native.put_calls) == 1 and native.put_calls[0][4] == intent.retain_until
    assert native.copy_calls == [
        (intent.staging_key, staged.version_id, intent.final_key, "COMPLIANCE", intent.retain_until)
    ]
    assert copied.copy_source_version_id == staged.version_id
    assert store._native_policy is current and current.retention_seconds == seconds


@pytest.mark.parametrize("operation", ["put", "copy"])
@pytest.mark.parametrize("invalid", ["longer", "backend", "cap"])
def test_s4b_bound_publication_rejects_before_sdk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, operation: str, invalid: str
) -> None:
    """P2 更长、原 backend 错绑及较紧 cap 在任何 RPC 前拒。参数为故障矩阵；无返回；断言失败抛异常。"""
    original = _policy()
    current = original
    if invalid == "longer":
        current = replace(current, retention_seconds=7200)
    elif invalid == "backend":
        original = replace(original, bucket="another-bucket")
    else:
        current = replace(current, read_limits=replace(current.read_limits, max_object_bytes=2))
    native = _S4bExecutionClient()
    store = _s4b_store(monkeypatch, native, current)
    intent = _intent(b"abc")
    body = tmp_path / "body"
    body.write_bytes(b"abc")
    staged = StagedNativeObject(intent.staging_key, "original-stage", intent.raw_sha256, intent.byte_length)
    with pytest.raises(NativeHistoryError) as caught:
        if operation == "put":
            store._put_native_staging_bound(intent, body, original_policy=original)
        else:
            store._copy_native_final_bound(intent, staged, original_policy=original)
    expected = {
        "longer": NativeHistoryErrorCode.RETENTION_UNAVAILABLE,
        "backend": NativeHistoryErrorCode.INVALID_RECORD,
        "cap": NativeHistoryErrorCode.CAPACITY,
    }[invalid]
    assert caught.value.code is expected
    assert native.put_calls == [] and native.copy_calls == [] and native.retention_calls == []


class _S4bDiskSpool(io.FileIO):
    """真实磁盘 spool，在实际 close 返回后注入关闭报告失败。"""

    def __init__(self, path: Path, failure: BaseException) -> None:
        """打开实际 fd。参数为固定临时路径及关闭故障；无返回；OS 错误传播。"""
        super().__init__(path, "w+b")
        self.failure: BaseException | None = failure

    def close(self) -> None:
        """关闭实际 fd 后抛原故障。无参数、无返回；配置故障仅抛一次。"""
        super().close()
        failure = self.failure
        self.failure = None
        if failure is not None:
            raise failure


class _S4bDiskSpoolFactory:
    """以真实磁盘资源替代 spool factory，核验实际 owner 的关闭事实。"""

    def __init__(self, path: Path, failure: BaseException) -> None:
        """配置工厂。参数为实际路径和故障；无返回；不出生文件。"""
        self.path = path
        self.failure = failure
        self.spool: _S4bDiskSpool | None = None

    def __call__(self, *, max_size: int) -> IO[bytes]:
        """在真实调用时出生磁盘流。参数为 spool 上限；返回实际流；OS 错误传播。"""
        assert max_size > 0
        self.spool = _S4bDiskSpool(self.path, self.failure)
        return self.spool


@pytest.mark.parametrize("body_failed", [False, True])
def test_s4b_real_disk_spool_close_failure_blocks_failed_actual(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body_failed: bool
) -> None:
    """真实 spool close 未正常返回时保留 owner 与控制身份。参数为补丁器、根和读取故障；无返回；断言失败抛异常。"""
    native = _S4bExecutionClient()
    native.get_content = b"abc"
    if body_failed:
        native.get_read_failure = OSError("controlled body read")
    store = _s4b_store(monkeypatch, native)
    execution = _s4b_execution(store, b"abc")
    marker = GeneratorExit()
    factory = _S4bDiskSpoolFactory(tmp_path / "actual-spool", marker)
    monkeypatch.setattr(native_module.tempfile, "SpooledTemporaryFile", factory)
    with pytest.raises(GeneratorExit) as caught:
        store._execute_native_read(execution)
    assert caught.value is marker and execution.spool is factory.spool
    assert factory.spool is not None and factory.spool.closed and factory.path.is_file()
    assert execution.body_closed and not execution.spool_closed and not execution.resources_closed
    assert execution.failed_actual is None and not execution.recoverable_no_response
    assert execution.actual_received_bytes == (0 if body_failed else 3)
    assert execution.budget.reserved_bytes == 4 and execution.exited and execution.failed
