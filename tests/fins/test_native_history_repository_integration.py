"""S4b 候选 Source wrapper 的共享 owner 测试；实际 core 整链测试由作者继续追加。"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import BinaryIO, SupportsIndex
from uuid import UUID

import json
import os
import subprocess
import sys
import base64
import hashlib
import io
import stat
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import TypedDict
from uuid import uuid4

from botocore.config import Config
from botocore.exceptions import EndpointConnectionError
from botocore.response import StreamingBody

import dayu.fins.storage.s3_file_store as integration_store_module
import dayu.fins.storage._fs_native_history as native_history_module
import dayu.fins.storage.native_history_journal as integration_journal_module
from dayu.fins.domain.document_models import (
    CompanyMeta,
    FileObjectMeta,
    ProcessedCreateRequest,
    ProcessedHandle,
    RejectedFilingArtifactUpsertRequest,
    SourceDocumentUpsertRequest,
    SourceFileEntry,
)
from dayu.fins.domain.enums import SourceKind
from dayu.fins.domain.file_history import (
    NativeFileVersionReference,
    NativeHistoryOperationV1,
    NativeHistoryPolicy,
    NativeOperationState,
    NativeReadBudget,
    NativeReadLimits,
    NativeReadOutcome,
    NativeTargetState,
)
from dayu.fins.storage._fs_repository_factory import build_fs_repository_set
from dayu.fins.storage.fs_batching_repository import FsBatchingRepository
from dayu.fins.storage.fs_company_meta_repository import FsCompanyMetaRepository
from dayu.fins.storage.fs_document_blob_repository import FsDocumentBlobRepository
from dayu.fins.storage.fs_filing_maintenance_repository import FsFilingMaintenanceRepository
from dayu.fins.storage.fs_processed_document_repository import FsProcessedDocumentRepository
from dayu.fins.storage.fs_source_document_repository import FsSourceDocumentRepository
from dayu.fins.storage.native_history_source import _NativeSourceOutput
import dayu.fins.storage._native_history_private_storage as private_storage_module
from dayu.fins.storage.native_history_journal import NativeHistoryJournalStore
from dayu.fins.storage.native_history_records import NativeHistoryRecordStore
from dayu.fins.storage.s3_file_store import S3FileStore
from dayu.fins.storage.writer_lease import WriterLease, acquire_writer_lease
from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_history import decode_native_policy, encode_native_policy
from dayu.fins.storage.native_history_journal import encode_native_operation
from dayu.fins.storage.writer_lease import WriterLeaseError
from contextlib import contextmanager
import pytest

from dayu.fins.domain.document_models import BatchToken, SourceHandle
from dayu.fins.domain.file_history import NativeHistoryError, NativeHistoryErrorCode
from dayu.fins.storage._native_history_private_storage import (
    _LocalOutputLedger,
    _OutputReservation,
    _SessionOutputOwner,
)
from dayu.fins.storage.native_batch_candidate_source import (
    _NativeBatchCandidateReader,
    _NativeCandidateInfo,
)


class _CandidateWrapperFakeReader:
    """只验证 wrapper 调用协议的 typed fake；不冒充 native core 准入或远端读取证明。"""

    def __init__(self, token: BatchToken, handle: SourceHandle, owner: _SessionOutputOwner, content: bytes) -> None:
        """固定调用身份。参数：原 token、句柄、owner 与数据。返回：无。异常：无。"""

        self.token = token
        self.handle = handle
        self.owner = owner
        self.content = content
        self.info = _NativeCandidateInfo(
            "native:test/document.bin", "application/octet-stream", len(content), "test-etag"
        )
        self.active = True
        self.info_calls = 0
        self.read_calls = 0
        self.read_error: BaseException | None = None
        self.info_error: BaseException | None = None
        self.events: list[str] = []

    def _native_candidate_info(
        self, token: BatchToken, handle: SourceHandle, name: str, owner: _SessionOutputOwner
    ) -> _NativeCandidateInfo:
        """检查调用身份且不收费。参数：协议四参数。返回：固定信息。异常：失效或注入错误。"""

        self.info_calls += 1
        self.events.append("info")
        if (
            token is not self.token
            or handle is not self.handle
            or owner is not self.owner
            or name != "document.bin"
            or not self.active
            or owner.closed
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
        if self.info_error is not None:
            raise self.info_error
        return self.info

    def _read_native_candidate_bytes(
        self, token: BatchToken, handle: SourceHandle, name: str, owner: _SessionOutputOwner
    ) -> bytes:
        """在实际预留之后读取。参数：协议四参数。返回：数据。异常：失效或注入错误。"""

        assert token is self.token and handle is self.handle and owner is self.owner
        assert name == "document.bin" and self.active and not owner.closed
        assert owner.ledger.active_slots >= 1
        assert owner.ledger.reserved_bytes >= len(self.content) + 1
        self.read_calls += 1
        self.events.append("read")
        if self.read_error is not None:
            raise self.read_error
        return self.content

    @contextmanager
    def _native_candidate_operation(self, token: BatchToken, owner: _SessionOutputOwner) -> Iterator[None]:
        """适配同一 S4b 私有资源 guard。参数为原 token/owner；yield 无；错绑或关闭抛 CONFLICT。"""
        if token is not self.token or owner is not self.owner:
            raise NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
        yield


def _candidate_wrapper_fixture(
    root: Path,
    *,
    max_slots: int = 1,
    max_bytes: int = 4096,
    max_object: int = 1024,
    content: bytes = b"native",
) -> tuple[_NativeBatchCandidateReader, _CandidateWrapperFakeReader, _SessionOutputOwner, SourceHandle]:
    """建立真实共享 owner 的 wrapper fixture。参数：目录、额度及内容。返回：四个身份。异常：文件系统错误。"""

    operation = root / "operation"
    operation.mkdir(mode=0o700)
    token = BatchToken(
        "0123456789abcdef0123456789abcdef",
        "AAPL",
        root / "portfolio" / "AAPL",
        root / "batches",
        root / "batches" / "AAPL",
        root / "backup",
        root / "journal",
        root / "ticker.lock",
        "2026-10-23T00:00:00Z",
    )
    handle = SourceHandle("AAPL", "document", "issuer")
    ledger = _LocalOutputLedger(max_slots, max_bytes, max_object)
    owner = _SessionOutputOwner(operation, UUID("11111111-1111-4111-8111-111111111111"), ledger)
    reader = _CandidateWrapperFakeReader(token, handle, owner, content)
    return _NativeBatchCandidateReader(reader, token, owner), reader, owner, handle


def test_candidate_wrapper_views_zero_charge_and_fixed_properties(tmp_path: Path) -> None:
    """多次 view 发行只校验而不收费。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    first = wrapper.get_source(handle, "document.bin")
    second = wrapper.get_source(handle, "document.bin")
    assert first is not second
    assert first.uri == reader.info.uri
    assert first.media_type == reader.info.media_type
    assert first.content_length == len(reader.content)
    assert first.etag == reader.info.etag
    assert reader.info_calls == 2 and reader.read_calls == 0
    assert owner.ledger.active_slots == 0 and owner.ledger.reserved_bytes == 0
    assert not owner.directory.exists()
    owner.close()
    assert owner.clean


def test_candidate_wrapper_views_share_ledger_and_real_close_refunds(tmp_path: Path) -> None:
    """不同 view 共享同一输出槽，真实关闭后才能再读。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    first = wrapper.get_source(handle, "document.bin")
    second = wrapper.get_source(handle, "document.bin")
    stream = first.open()
    assert stream.read() == reader.content
    assert stream.seekable() and stream.seek(0) == 0
    assert owner.ledger.active_slots == 1 and owner.ledger.reserved_bytes == len(reader.content) + 1
    with pytest.raises(NativeHistoryError) as caught:
        second.open()
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    assert reader.read_calls == 1
    stream.close()
    stream.close()
    assert owner.ledger.active_slots == 0 and not owner.closed
    with second.open() as reopened:
        assert reopened.read() == reader.content
    assert reader.read_calls == 2
    assert reader.events == ["info", "info", "info", "read", "info", "info", "read"]
    owner.close()
    assert owner.clean


@pytest.mark.parametrize("max_object,max_bytes", [(5, 4096), (1024, 6)])
def test_candidate_wrapper_capacity_before_reader_and_output_birth(
    tmp_path: Path, max_object: int, max_bytes: int
) -> None:
    """object 与 L+1 容量在实际读之前拒绝。参数：目录及额度。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path, max_object=max_object, max_bytes=max_bytes)
    source = wrapper.get_source(handle, "document.bin")
    with pytest.raises(NativeHistoryError) as caught:
        source.open()
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    assert reader.read_calls == 0
    assert owner.ledger.active_slots == 0 and not owner.directory.exists()
    owner.close()


def test_candidate_wrapper_zero_length_still_costs_one_slot_and_byte(tmp_path: Path) -> None:
    """零长输出仍预留一槽一字节。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path, content=b"", max_bytes=1)
    source = wrapper.get_source(handle, "document.bin")
    stream = source.open()
    assert stream.read() == b""
    assert owner.ledger.active_slots == 1 and owner.ledger.reserved_bytes == 1
    with pytest.raises(NativeHistoryError):
        source.open()
    assert reader.read_calls == 1
    owner.close()
    assert stream.closed and owner.ledger.reserved_bytes == 0


def test_candidate_wrapper_closed_session_invalidates_all_views_before_core(tmp_path: Path) -> None:
    """session 退出使已有 view 与新发行全部失效。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    owner.close()
    for action in (source.open, source.materialize):
        with pytest.raises(NativeHistoryError) as caught:
            action()
        assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    with pytest.raises(NativeHistoryError):
        wrapper.get_source(handle, "document.bin")
    assert reader.info_calls == 1 and reader.read_calls == 0
    assert source.uri == reader.info.uri


def test_candidate_wrapper_rechecks_actual_token_on_each_open_and_materialize(tmp_path: Path) -> None:
    """已发行 view 不能越过实际 token 失效。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    reader.active = False
    with pytest.raises(NativeHistoryError):
        source.open()
    with pytest.raises(NativeHistoryError):
        source.materialize(".bin")
    assert reader.info_calls == 3 and reader.read_calls == 0
    assert owner.ledger.active_slots == 0 and not owner.directory.exists()
    owner.close()


def test_candidate_wrapper_changed_info_rejects_old_view_before_reservation(tmp_path: Path) -> None:
    """来源变化不得让固定 view 静默改指向。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    original_uri = source.uri
    reader.info = replace(reader.info, uri="native:test/other.bin")
    with pytest.raises(NativeHistoryError) as caught:
        source.open()
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    assert source.uri == original_uri
    assert reader.read_calls == 0 and owner.ledger.active_slots == 0
    owner.close()


@pytest.mark.parametrize("suffix", ["../bad", "a/b", "a\\b", "\x00", "\n", ".", "..", "x" * 65])
def test_candidate_wrapper_suffix_rejected_before_info_charge_and_read(tmp_path: Path, suffix: str) -> None:
    """非法后缀纯校验先于所有实际动作。参数：目录及后缀。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    with pytest.raises(ValueError):
        source.materialize(suffix)
    assert reader.info_calls == 1 and reader.read_calls == 0
    assert owner.ledger.active_slots == 0 and not owner.directory.exists()
    owner.close()


@pytest.mark.parametrize(
    "error_type", [OSError, RuntimeError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
@pytest.mark.parametrize("materialize", [False, True])
def test_candidate_wrapper_failed_read_returns_only_unborn_local_charge(
    tmp_path: Path,
    error_type: type[BaseException],
    materialize: bool,
) -> None:
    """读错误保留原对象并撤尚未出生本地输出费。参数：目录、错误及输出方式。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    failure = error_type()
    reader.read_error = failure
    with pytest.raises(error_type) as caught:
        if materialize:
            source.materialize(".bin")
        else:
            source.open()
    assert caught.value is failure
    assert reader.read_calls == 1
    assert owner.ledger.active_slots == 0 and owner.ledger.reserved_bytes == 0
    assert not owner.directory.exists() and not owner.closed
    reader.read_error = None
    with source.open() as stream:
        assert stream.read() == reader.content
    assert reader.read_calls == 2
    owner.close()


def test_candidate_wrapper_materializations_are_distinct_and_deleted_at_session_exit(tmp_path: Path) -> None:
    """每次物化独立收费，退出后才删除文件和退额。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path, max_slots=2, max_bytes=14)
    source = wrapper.get_source(handle, "document.bin")
    first = source.materialize(".bin")
    second = source.materialize()
    assert first != second and first.suffix == ".bin" and second.suffix == ""
    assert first.parent == owner.directory and second.parent == owner.directory
    assert first.read_bytes() == second.read_bytes() == reader.content
    assert owner.ledger.active_slots == 2 and owner.ledger.reserved_bytes == 14
    assert reader.read_calls == 2 and not owner.closed
    owner.close()
    assert not first.exists() and not second.exists() and not owner.directory.exists()
    assert owner.clean and owner.ledger.active_slots == 0 and owner.ledger.reserved_bytes == 0


def test_candidate_wrapper_info_error_has_no_output_reservation(tmp_path: Path) -> None:
    """info 校验失败不产生输出预留。参数：目录。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    reader.info_error = OSError("info failure")
    with pytest.raises(OSError) as caught:
        source.open()
    assert caught.value is reader.info_error
    assert reader.read_calls == 0 and owner.ledger.active_slots == 0
    owner.close()


@pytest.mark.parametrize("control_first", [False, True])
def test_candidate_wrapper_cancellation_cleanup_preserves_control_priority(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    control_first: bool,
) -> None:
    """撤未出生预留出错时仍保留正确控制对象。参数：目录及故障顺序。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    control = KeyboardInterrupt()
    ordinary = OSError("local cancellation failure")
    reader.read_error = control if control_first else ordinary
    cleanup_error = ordinary if control_first else control

    def fail_cancel(reservation: _OutputReservation) -> None:
        """注入撤回故障。参数：原预留。返回：无。异常：固定原对象。"""

        raise cleanup_error

    monkeypatch.setattr(_OutputReservation, "cancel_unborn", fail_cancel)
    with pytest.raises(KeyboardInterrupt) as caught:
        source.open()
    assert caught.value is control
    assert owner.ledger.active_slots == 1 and owner.ledger.reserved_bytes == 7
    with pytest.raises(NativeHistoryError):
        owner.close()
    assert owner.closed and not owner.clean


def test_candidate_wrapper_output_constructor_error_is_not_guessed_unborn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """owner 输出构造错误由 owner 保全，wrapper 不猜测退款。参数：目录及替换器。返回：无。异常：无。"""

    wrapper, reader, owner, handle = _candidate_wrapper_fixture(tmp_path)
    source = wrapper.get_source(handle, "document.bin")
    failure = KeyboardInterrupt()

    def fail_output(output_owner: _SessionOutputOwner, reservation: _OutputReservation, content: bytes) -> BinaryIO:
        """注入输出构造未知。参数：原 owner、预留与数据。返回：无。异常：原控制对象。"""

        raise failure

    monkeypatch.setattr(_SessionOutputOwner, "open_bytes", fail_output)
    with pytest.raises(KeyboardInterrupt) as caught:
        source.open()
    assert caught.value is failure
    assert reader.read_calls == 1 and owner.ledger.active_slots == 1
    with pytest.raises(NativeHistoryError):
        owner.close()


# S4b 真仓储整链：只替换外部 SDK transport，不替换 journal、S1、G2 或 commit。
_INTEGRATION_ENDPOINT = "https://s4b-integration.example.invalid"
_INTEGRATION_BUCKET = "s4b-integration-bucket"
_INTEGRATION_REGION = "us-east-1"
_INTEGRATION_TICKER = "AAPL"
_INTEGRATION_DOCUMENT = "integration_doc"
_INTEGRATION_FILE = "main.txt"
_INTEGRATION_CONTENT = b"S4b real repository body"


class _IntegrationHTTP(TypedDict):
    """fake SDK HTTP 切片。"""

    HTTPStatusCode: int


class _IntegrationVersioning(TypedDict):
    """fake SDK versioning 响应。"""

    Status: str
    ResponseMetadata: _IntegrationHTTP


class _IntegrationLock(TypedDict):
    """fake SDK object-lock 响应。"""

    ObjectLockConfiguration: dict[str, str]
    ResponseMetadata: _IntegrationHTTP


class _IntegrationPut(TypedDict):
    """实际 fake PUT 版本与校验和。"""

    VersionId: str
    ChecksumSHA256: str
    ResponseMetadata: _IntegrationHTTP


class _IntegrationCopy(TypedDict):
    """实际 fake COPY 源版本与目标版本。"""

    VersionId: str
    CopySourceVersionId: str
    CopyObjectResult: dict[str, str]
    ResponseMetadata: _IntegrationHTTP


class _IntegrationRetention(TypedDict):
    """实际 fake 版本的持久保留信息。"""

    Retention: dict[str, str | datetime]
    ResponseMetadata: _IntegrationHTTP


class _IntegrationGet(TypedDict):
    """由实际版本字节建立的 StreamingBody 响应。"""

    Body: StreamingBody
    VersionId: str
    ContentLength: int
    ObjectLockMode: str
    ObjectLockRetainUntilDate: datetime
    ResponseMetadata: _IntegrationHTTP


@dataclass(frozen=True)
class _IntegrationObject:
    """SDK 层每个精确 key/version 的真实字节与保留截止。"""

    content: bytes
    retain_until: datetime


class _IntegrationEvents:
    """记录 native retry hook 准入，不执行网络。"""

    def __init__(self) -> None:
        """建立登记表。无参数、无返回；无异常。"""
        self.handlers: list[str] = []

    def register_first(self, event_name: str, handler: Callable[..., None], *, unique_id: str) -> None:
        """登记已配置 retry hook。参数为事件、handler 与 ID；无返回；断言失败抛异常。"""
        assert callable(handler) and unique_id
        self.handlers.append(event_name)


class _IntegrationMeta:
    """SDK client 的窄 meta。"""

    def __init__(self) -> None:
        """建立真实 events 登记器。无参数、无返回；无异常。"""
        self.events = _IntegrationEvents()


class _IntegrationS3Client:
    """按明确 VersionId 保存字节的有状态 SDK fake，禁止 latest/HEAD/DELETE 通道。"""

    def __init__(self) -> None:
        """建立独立 SDK 状态。无参数、无返回；无异常。"""
        self.meta = _IntegrationMeta()
        self.objects: dict[tuple[str, str], _IntegrationObject] = {}
        self.put_calls: list[tuple[str, str, datetime]] = []
        self.copy_calls: list[tuple[str, str, str, str, datetime]] = []
        self.get_calls: list[tuple[str, str]] = []
        self.retention_calls: list[tuple[str, str]] = []
        self.admission_calls: list[str] = []
        self.get_failures: dict[str, list[BaseException]] = {}
        self.get_override: dict[str, bytes] = {}
        self.bodies: list[io.BytesIO] = []
        self.close_calls = 0
        self._next_version = 1

    def _version(self) -> str:
        """发行本 fake 的下一个版本。无参数；返回唯一字符串；无异常。"""
        version = f"s4b-actual-version-{self._next_version}"
        self._next_version += 1
        return version

    def get_bucket_versioning(self, *, Bucket: str) -> _IntegrationVersioning:
        """返回固定桶准入。参数为 bucket；返回启用状态；错误绑定断言失败。"""
        assert Bucket == _INTEGRATION_BUCKET
        self.admission_calls.append("versioning")
        return {"Status": "Enabled", "ResponseMetadata": {"HTTPStatusCode": 200}}

    def get_object_lock_configuration(self, *, Bucket: str) -> _IntegrationLock:
        """返回固定桶锁准入。参数为 bucket；返回启用状态；错误绑定断言失败。"""
        assert Bucket == _INTEGRATION_BUCKET
        self.admission_calls.append("object-lock")
        return {
            "ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled"},
            "ResponseMetadata": {"HTTPStatusCode": 200},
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
    ) -> _IntegrationPut:
        """从真实本地 body fd 读取并保存一个版本。参数为实际 SDK 请求；返回版本；不符请求抛断言。"""
        del Metadata, ContentType
        assert Bucket == _INTEGRATION_BUCKET and ObjectLockMode == "COMPLIANCE" and ChecksumAlgorithm == "SHA256"
        content = Body.read()
        assert type(content) is bytes and len(content) == ContentLength
        checksum = base64.b64encode(hashlib.sha256(content).digest()).decode("ascii")
        assert checksum == ChecksumSHA256
        version = self._version()
        self.objects[Key, version] = _IntegrationObject(content, ObjectLockRetainUntilDate)
        self.put_calls.append((Key, version, ObjectLockRetainUntilDate))
        return {"VersionId": version, "ChecksumSHA256": checksum, "ResponseMetadata": {"HTTPStatusCode": 200}}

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
    ) -> _IntegrationCopy:
        """只从原 staging 版本复制实际字节。参数为实际 SDK 请求；返回版本对；错源版本抛 KeyError。"""
        del Metadata, ContentType
        assert Bucket == CopySource["Bucket"] == _INTEGRATION_BUCKET
        assert ObjectLockMode == "COMPLIANCE" and MetadataDirective == "REPLACE"
        source_key, source_version = CopySource["Key"], CopySource["VersionId"]
        original = self.objects[source_key, source_version]
        assert original.retain_until == ObjectLockRetainUntilDate
        version = self._version()
        self.objects[Key, version] = _IntegrationObject(original.content, ObjectLockRetainUntilDate)
        self.copy_calls.append((source_key, source_version, Key, version, ObjectLockRetainUntilDate))
        return {
            "VersionId": version,
            "CopySourceVersionId": source_version,
            "CopyObjectResult": {"ETag": '"s4b-copy"'},
            "ResponseMetadata": {"HTTPStatusCode": 200},
        }

    def get_object_retention(self, *, Bucket: str, Key: str, VersionId: str) -> _IntegrationRetention:
        """回读实际版本的保留截止。参数为精确版本；返回真实截止；未知版本抛 KeyError。"""
        assert Bucket == _INTEGRATION_BUCKET
        stored = self.objects[Key, VersionId]
        self.retention_calls.append((Key, VersionId))
        return {
            "Retention": {"Mode": "COMPLIANCE", "RetainUntilDate": stored.retain_until},
            "ResponseMetadata": {"HTTPStatusCode": 200},
        }

    def get_object(self, *, Bucket: str, Key: str, VersionId: str) -> _IntegrationGet:
        """从固定版本出生实际 StreamingBody。参数为精确版本；返回字节；配置的 GET 原异常传播。"""
        assert Bucket == _INTEGRATION_BUCKET
        self.get_calls.append((Key, VersionId))
        failures = self.get_failures.get(Key)
        if failures:
            raise failures.pop(0)
        stored = self.objects[Key, VersionId]
        content = self.get_override.get(Key, stored.content)
        body = io.BytesIO(content)
        self.bodies.append(body)
        return {
            "Body": StreamingBody(body, len(content)),
            "VersionId": VersionId,
            "ContentLength": len(stored.content),
            "ObjectLockMode": "COMPLIANCE",
            "ObjectLockRetainUntilDate": stored.retain_until,
            "ResponseMetadata": {"HTTPStatusCode": 200},
        }

    def close(self) -> None:
        """记录 client 正常关闭。无参数、无返回；无异常。"""
        self.close_calls += 1


class _IntegrationClientFactory:
    """为普通 constructor 与独立 native configure 交付两个 SDK client。"""

    def __init__(self, ordinary: _IntegrationS3Client, native: _IntegrationS3Client) -> None:
        """绑定两个 client。参数为普通与 native client；无返回；无异常。"""
        self.clients = [ordinary, native]
        self.calls = 0

    def __call__(
        self,
        service_name: str,
        *,
        endpoint_url: str,
        region_name: str,
        aws_access_key_id: str,
        aws_secret_access_key: str,
        config: Config,
    ) -> _IntegrationS3Client:
        """模拟显式 SDK factory。参数为真实配置；返回下一个 client；额外出生抛断言。"""
        assert service_name == "s3" and endpoint_url == _INTEGRATION_ENDPOINT and region_name == _INTEGRATION_REGION
        assert aws_access_key_id and aws_secret_access_key and isinstance(config, Config)
        assert self.calls < len(self.clients)
        client = self.clients[self.calls]
        self.calls += 1
        return client


@dataclass(frozen=True)
class _IntegrationReadonly:
    """新建只读共享 core 的公共 facade。"""

    blobs: FsDocumentBlobRepository
    sources: FsSourceDocumentRepository
    processed: FsProcessedDocumentRepository
    maintenance: FsFilingMaintenanceRepository


@dataclass(frozen=True)
class _IntegrationHarness:
    """实际 lease、S3FileStore 和共享仓储集合的测试持有者。"""

    workspace: Path
    policy: NativeHistoryPolicy
    lease: WriterLease
    store: S3FileStore
    ordinary: _IntegrationS3Client
    native: _IntegrationS3Client
    batches: FsBatchingRepository
    blobs: FsDocumentBlobRepository
    sources: FsSourceDocumentRepository
    processed: FsProcessedDocumentRepository
    maintenance: FsFilingMaintenanceRepository
    companies: FsCompanyMetaRepository

    @property
    def history_root(self) -> Path:
        """推导仅用于读证据的固定根。无参数；返回 Path；不出生资源。"""
        return self.workspace / ".dayu" / "fins_history" / "v1" / str(self.policy.repository_id)

    def operation(self, token: BatchToken) -> NativeHistoryOperationV1:
        """通过 S4a 只读 owner 读持久证据。参数为真实 token；返回 operation；验证错误传播。"""
        return NativeHistoryJournalStore(self.workspace, self.policy, create_directories=False).read_operation(
            token.token_id
        )

    def readonly(self) -> _IntegrationReadonly:
        """新建无 writer lease 的只读 core。无参数；返回公共 facade；构造错误传播。"""
        repositories = build_fs_repository_set(
            workspace_root=self.workspace,
            file_store=self.store,
            native_history_policy=self.policy,
            create_directories=False,
        )
        return _IntegrationReadonly(
            FsDocumentBlobRepository(self.workspace, repository_set=repositories),
            FsSourceDocumentRepository(self.workspace, repository_set=repositories),
            FsProcessedDocumentRepository(self.workspace, repository_set=repositories),
            FsFilingMaintenanceRepository(self.workspace, repository_set=repositories),
        )


@pytest.fixture
def native_repository_integration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_IntegrationHarness]:
    """建立真实共享仓储与排他 lease。参数为临时根和 SDK 补丁；yield harness；真实错误不吞掉。"""
    policy = NativeHistoryPolicy(
        uuid4(),
        uuid4(),
        uuid4(),
        _INTEGRATION_ENDPOINT,
        _INTEGRATION_REGION,
        _INTEGRATION_BUCKET,
        86400,
        1.0,
        2.0,
        8,
        128,
        1_000_000,
        NativeReadLimits(65536, 1_000_000, 16, 4096),
    )
    ordinary, native = _IntegrationS3Client(), _IntegrationS3Client()
    factory = _IntegrationClientFactory(ordinary, native)
    monkeypatch.setattr(integration_store_module.boto3, "client", factory)
    store = S3FileStore(
        endpoint_url=_INTEGRATION_ENDPOINT,
        region=_INTEGRATION_REGION,
        bucket=_INTEGRATION_BUCKET,
        access_key="test-ordinary",
        secret_key="test-ordinary",
    )
    store.configure_native_history(policy, access_key="test-native", secret_key="test-native")
    lease = acquire_writer_lease(tmp_path)
    try:
        repositories = build_fs_repository_set(
            workspace_root=tmp_path, file_store=store, native_history_policy=policy, native_writer_lease=lease
        )
        assert factory.calls == 2 and native.admission_calls == ["versioning", "object-lock"]
        yield _IntegrationHarness(
            tmp_path,
            policy,
            lease,
            store,
            ordinary,
            native,
            FsBatchingRepository(tmp_path, repository_set=repositories),
            FsDocumentBlobRepository(tmp_path, repository_set=repositories),
            FsSourceDocumentRepository(tmp_path, repository_set=repositories),
            FsProcessedDocumentRepository(tmp_path, repository_set=repositories),
            FsFilingMaintenanceRepository(tmp_path, repository_set=repositories),
            FsCompanyMetaRepository(tmp_path, repository_set=repositories),
        )
    finally:
        try:
            lease.release()
        finally:
            store.close()


def _integration_entry(name: str, stored: FileObjectMeta) -> SourceFileEntry:
    """将真实 store_file 结果写进 caller 业务 metadata。参数为名字与结果；返回 typed 条目；不抛异常。"""
    return SourceFileEntry(
        name=name,
        uri=stored.uri,
        etag=stored.etag,
        size=stored.size,
        last_modified=stored.last_modified,
        content_type=stored.content_type,
        sha256=stored.sha256,
        native_history=stored.native_history,
    )


def _integration_source_upsert(
    harness: _IntegrationHarness, source_kind: SourceKind, entries: list[SourceFileEntry], *, create: bool = True
) -> SourceHandle:
    """通过实际 source producer 写完整业务 metadata。参数为 harness、种类、条目及创建模式；返回句柄；仓储错误传播。"""
    request = SourceDocumentUpsertRequest(
        _INTEGRATION_TICKER,
        _INTEGRATION_DOCUMENT,
        "integration-internal",
        form_type="10-K",
        primary_document=entries[0].name,
        meta={"fiscal_year": 2026, "fiscal_period": "FY"},
        file_entries=[entry.to_dict() for entry in entries],
    )
    if create:
        harness.sources.create_source_document(request, source_kind)
    else:
        harness.sources.update_source_document(request, source_kind)
    return harness.sources.get_source_handle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, source_kind)


def _integration_stage_source(
    harness: _IntegrationHarness,
    content: bytes = _INTEGRATION_CONTENT,
    *,
    source_kind: SourceKind = SourceKind.FILING,
    create: bool = True,
) -> SourceHandle:
    """从公开 store_file 到 caller file_entries。参数为 harness、内容、种类及模式；返回句柄；真实错误传播。"""
    handle = SourceHandle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, source_kind.value)
    stored = harness.blobs.store_file(handle, _INTEGRATION_FILE, io.BytesIO(content), content_type="text/plain")
    return _integration_source_upsert(
        harness, source_kind, [_integration_entry(_INTEGRATION_FILE, stored)], create=create
    )


def _integration_reference(files: list[FileObjectMeta], name: str) -> NativeFileVersionReference:
    """从实际最终 inventory 提取非空 ref。参数为文件列表与名称；返回 ref；缺失抛断言。"""
    selected = next(item for item in files if item.uri.endswith("/" + name))
    assert selected.native_history is not None
    return selected.native_history


def _integration_assert_done(harness: _IntegrationHarness, token: BatchToken, count: int) -> NativeHistoryOperationV1:
    """核验持久 DONE、G2、所有 records 和三根实际清理。参数为 harness、token 与目标数；返回 operation；断言失败抛异常。"""
    operation = harness.operation(token)
    assert operation.state is NativeOperationState.DONE and operation.targets_frozen
    assert len(operation.targets) == len(operation.assignments) == count
    assert all(target.target_state is NativeTargetState.RECORD_DURABLE for target in operation.targets)
    records = NativeHistoryRecordStore(harness.workspace, harness.policy, create_directories=False)
    for assignment in operation.assignments:
        record = records.read_record(assignment.reference)
        assert record.final_key == next(t.final_key for t in operation.targets if t.target_id == assignment.target_id)
    assert not (harness.history_root / "operations" / token.token_id).exists()
    assert not token.staging_root_dir.exists() and not token.backup_dir.exists()
    assert token.target_ticker_dir.exists()
    return operation


@pytest.mark.parametrize("layout", ["filing", "material", "processed", "rejected"])
def test_s4b_real_repository_four_layout_commit_and_fresh_history(
    native_repository_integration: _IntegrationHarness, layout: str
) -> None:
    """四种真实布局走 PUT/COPY/GET/G2/FSswap/DONE，再 fresh 历史读。参数为 harness 与布局；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    content = _INTEGRATION_CONTENT
    handle: SourceHandle | ProcessedHandle
    name = _INTEGRATION_FILE
    if layout in {"filing", "material"}:
        kind = SourceKind.FILING if layout == "filing" else SourceKind.MATERIAL
        handle = _integration_stage_source(harness, source_kind=kind)
        assert harness.native.get_calls == []
        with harness.blobs.open_batch_candidate_reader(token) as candidates:
            source = candidates.get_source(handle, name)
            with source.open() as stream:
                assert stream.read() == content
            materialized = source.materialize(".txt")
            assert materialized.read_bytes() == content
            assert harness.native.get_calls == []
        assert not materialized.exists()
    elif layout == "processed":
        content = b"[]"
        name = "sections.json"
        harness.processed.create_processed(
            ProcessedCreateRequest(
                _INTEGRATION_TICKER,
                _INTEGRATION_DOCUMENT,
                "integration-internal",
                SourceKind.FILING.value,
                form_type="10-K",
                sections=[],
            )
        )
        handle = harness.processed.get_processed_handle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT)
    else:
        stored = harness.maintenance.store_rejected_filing_file(
            _INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, name, io.BytesIO(content), content_type="text/plain"
        )
        harness.maintenance.upsert_rejected_filing_artifact(
            RejectedFilingArtifactUpsertRequest(
                _INTEGRATION_TICKER,
                _INTEGRATION_DOCUMENT,
                "integration-internal",
                "accession",
                "company",
                "6-K",
                "2026-10-23",
                None,
                name,
                name,
                "filtered",
                "NO_MATCH",
                "integration-v1",
                "fingerprint",
                files=[_integration_entry(name, stored)],
            )
        )
        handle = SourceHandle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING.value)
    assert len(harness.native.put_calls) == 1 and harness.native.copy_calls == [] and harness.native.get_calls == []
    harness.batches.commit_batch(token)
    operation = _integration_assert_done(harness, token, 1)
    assert len(harness.native.copy_calls) == len(harness.native.get_calls) == 1
    assert all(body.closed for body in harness.native.bodies)
    harness.lease.release()
    fresh = harness.readonly()
    if layout == "rejected":
        artifact = fresh.maintenance.get_rejected_filing_artifact(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT)
        reference = artifact.files[0].native_history
        assert reference is not None
        actual = fresh.maintenance.read_historical_rejected_filing_file_bytes(
            _INTEGRATION_TICKER,
            _INTEGRATION_DOCUMENT,
            name,
            reference,
            budget=NativeReadBudget(harness.policy.read_limits),
        )
    else:
        reference = _integration_reference(fresh.blobs.list_files(handle), name)
        actual = fresh.blobs.read_historical_file_bytes(
            handle, name, reference, budget=NativeReadBudget(harness.policy.read_limits)
        )
        if isinstance(handle, SourceHandle):
            source = fresh.sources.get_source(handle.ticker, handle.document_id, SourceKind(handle.source_kind), name)
            with source.open() as stream:
                assert stream.read() == content
    assert actual == content
    target = operation.targets[0]
    assert target.final_version_id is not None and harness.native.get_calls[-1] == (
        target.final_key,
        target.final_version_id,
    )
    assert harness.ordinary.put_calls == harness.ordinary.copy_calls == harness.ordinary.get_calls == []


def test_s4b_real_repository_metadata_only_has_full_commit_without_rpc(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """metadata-only 仍完成三树与 FSswap，零对象 RPC。参数为 harness；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    harness.companies.upsert_company_meta(
        CompanyMeta(
            "company", "Integration company", _INTEGRATION_TICKER, "US", "integration-v1", "2026-10-23T00:00:00Z"
        )
    )
    harness.batches.commit_batch(token)
    operation = _integration_assert_done(harness, token, 0)
    assert operation.before_manifest != operation.prepared_manifest and operation.after_manifest is not None
    assert harness.companies.get_company_meta(_INTEGRATION_TICKER).company_name == "Integration company"
    assert harness.native.put_calls == harness.native.copy_calls == harness.native.get_calls == []


def test_s4b_real_repository_reset_then_same_key_replace_preserves_old_history(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """reset→same-key replace 不留下删除 intent，原 Source 仍读旧 VersionId。参数为 harness；无返回；真实错误传播。"""
    harness = native_repository_integration
    first = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness, b"old exact bytes")
    harness.batches.commit_batch(first)
    first_operation = _integration_assert_done(harness, first, 1)
    fresh = harness.readonly()
    old_reference = _integration_reference(fresh.blobs.list_files(handle), _INTEGRATION_FILE)
    old_source = fresh.sources.get_source(handle.ticker, handle.document_id, SourceKind.FILING, _INTEGRATION_FILE)
    second = harness.batches.begin_batch(_INTEGRATION_TICKER)
    harness.sources.reset_source_document(handle.ticker, handle.document_id, SourceKind.FILING)
    _integration_stage_source(harness, b"new exact bytes")
    harness.batches.commit_batch(second)
    second_operation = _integration_assert_done(harness, second, 1)
    assert second_operation.delete_targets == ()
    latest = _integration_reference(harness.blobs.list_files(handle), _INTEGRATION_FILE)
    assert latest != old_reference
    with old_source.open() as stream:
        assert stream.read() == b"old exact bytes"
    assert harness.native.get_calls[-1] == (
        first_operation.targets[0].final_key,
        first_operation.targets[0].final_version_id,
    )
    assert (
        fresh.blobs.read_historical_file_bytes(
            handle, _INTEGRATION_FILE, old_reference, budget=NativeReadBudget(harness.policy.read_limits)
        )
        == b"old exact bytes"
    )
    assert harness.blobs.read_file_bytes(handle, _INTEGRATION_FILE) == b"new exact bytes"


@pytest.mark.parametrize("mutation", ["delete", "reset"])
def test_s4b_real_repository_store_then_delete_is_zero_change_conflict(
    native_repository_integration: _IntegrationHarness,
    mutation: str,
) -> None:
    """durable target 后删除整次零变更，仍可提交原 stage。参数为 harness 与删除入口；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    before = harness.operation(token)
    snapshot = {
        str(p.relative_to(token.staging_root_dir)): p.read_bytes()
        for p in token.staging_root_dir.rglob("*")
        if p.is_file()
    }
    with pytest.raises(NativeHistoryError) as caught:
        if mutation == "delete":
            harness.blobs.delete_entry(handle, _INTEGRATION_FILE)
        else:
            harness.sources.reset_source_document(handle.ticker, handle.document_id, SourceKind.FILING)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    assert harness.operation(token) == before
    assert snapshot == {
        str(p.relative_to(token.staging_root_dir)): p.read_bytes()
        for p in token.staging_root_dir.rglob("*")
        if p.is_file()
    }
    assert harness.native.copy_calls == harness.native.get_calls == []
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)


def test_s4b_real_repository_three_public_commits_preserve_cumulative_group(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """两次真实 public commit 无响应后，第三次 K 成功并继续 Q ordinal4。参数为 harness；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = SourceHandle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING.value)
    entries: list[SourceFileEntry] = []
    for name, content in [("K.txt", b"key K"), ("Q.txt", b"key Q")]:
        stored = harness.blobs.store_file(handle, name, io.BytesIO(content), content_type="text/plain")
        entries.append(_integration_entry(name, stored))
    _integration_source_upsert(harness, SourceKind.FILING, entries)
    key = f"{_INTEGRATION_TICKER}/filings/{_INTEGRATION_DOCUMENT}/K.txt"
    harness.native.get_failures[key] = [
        EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT),
        EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT),
    ]
    for count in (1, 2):
        with pytest.raises(NativeHistoryError) as caught:
            harness.batches.commit_batch(token)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        operation = harness.operation(token)
        assert operation.state is NativeOperationState.OPEN and len(operation.read_attempts) == count
        assert all(
            read.outcome is NativeReadOutcome.RESERVED and read.actual_received_bytes is None
            for read in operation.read_attempts
        )
        assert len(harness.native.get_calls) == count and len(harness.native.copy_calls) == 1
    harness.batches.commit_batch(token)
    final = _integration_assert_done(harness, token, 2)
    assert [read.ordinal for read in final.read_attempts] == [1, 2, 3, 4]
    assert [read.outcome for read in final.read_attempts] == [
        NativeReadOutcome.RESERVED,
        NativeReadOutcome.RESERVED,
        NativeReadOutcome.COMPLETE,
        NativeReadOutcome.COMPLETE,
    ]
    assert [read.actual_received_bytes for read in final.read_attempts] == [None, None, 5, 5]
    assert sum(read.reserved_bytes for read in final.read_attempts) == 24
    assert [request[0].rsplit("/", 1)[-1] for request in harness.native.get_calls] == [
        "K.txt",
        "K.txt",
        "K.txt",
        "Q.txt",
    ]
    assert len(harness.native.put_calls) == len(harness.native.copy_calls) == 2


def test_s4b_real_repository_readonly_history_ignores_unrelated_bad_operation(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """独立只读 S1 历史不扫描无关坏 operation。参数为 harness；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)
    reference = _integration_reference(harness.blobs.list_files(handle), _INTEGRATION_FILE)
    bad = harness.history_root / "operations" / f"{uuid4().hex}.json"
    bad.write_bytes(b"unrelated invalid operation")
    bad.chmod(0o600)
    evidence = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in bad.parent.iterdir() if p.is_file()}
    harness.lease.release()
    fresh = harness.readonly()
    assert (
        fresh.blobs.read_historical_file_bytes(
            handle, _INTEGRATION_FILE, reference, budget=NativeReadBudget(harness.policy.read_limits)
        )
        == _INTEGRATION_CONTENT
    )
    with fresh.sources.get_source(
        handle.ticker, handle.document_id, SourceKind.FILING, _INTEGRATION_FILE
    ).open() as stream:
        assert stream.read() == _INTEGRATION_CONTENT
    assert evidence == {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in bad.parent.iterdir() if p.is_file()}


@pytest.mark.parametrize(
    "field", ["max_object_bytes", "max_native_read_reservation_bytes", "max_backend_attempts", "max_read_chunk_bytes"]
)
def test_s4b_real_repository_wide_caller_budget_rejects_without_get(
    native_repository_integration: _IntegrationHarness,
    field: str,
) -> None:
    """caller 四项任一过宽均在 start/GET 前拒绝。参数为 harness 与字段；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)
    fresh = harness.readonly()
    reference = _integration_reference(fresh.blobs.list_files(handle), _INTEGRATION_FILE)
    limits = harness.policy.read_limits
    wider = NativeReadLimits(
        limits.max_object_bytes + int(field == "max_object_bytes"),
        limits.max_native_read_reservation_bytes + int(field == "max_native_read_reservation_bytes"),
        limits.max_backend_attempts + int(field == "max_backend_attempts"),
        limits.max_read_chunk_bytes + int(field == "max_read_chunk_bytes"),
    )
    budget = NativeReadBudget(wider)
    count = len(harness.native.get_calls)
    with pytest.raises(NativeHistoryError) as caught:
        fresh.blobs.read_historical_file_bytes(handle, _INTEGRATION_FILE, reference, budget=budget)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    assert len(harness.native.get_calls) == count and budget.attempts == 0 and budget.reserved_bytes == 0


def test_s4b_real_repository_old_reference_session_exit_then_public_bytes_resume(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """旧 ref 从真实 session 失败，两次退栈后 public bytes 成功并读另一 selector。参数为 harness；无返回；真实错误传播。"""
    harness = native_repository_integration
    published = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = SourceHandle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING.value)
    entries: list[SourceFileEntry] = []
    for name, content in [("K.txt", b"key K"), ("Q.txt", b"key Q")]:
        stored = harness.blobs.store_file(handle, name, io.BytesIO(content), content_type="text/plain")
        entries.append(_integration_entry(name, stored))
    _integration_source_upsert(harness, SourceKind.FILING, entries)
    harness.batches.commit_batch(published)
    _integration_assert_done(harness, published, 2)
    baseline_gets = len(harness.native.get_calls)
    baseline_copies = len(harness.native.copy_calls)
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    key = f"{_INTEGRATION_TICKER}/filings/{_INTEGRATION_DOCUMENT}/K.txt"
    harness.native.get_failures[key] = [
        EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT),
        EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT),
    ]
    with harness.blobs.open_batch_candidate_reader(token) as candidates:
        source = candidates.get_source(handle, "K.txt")
        with pytest.raises(NativeHistoryError) as first:
            source.open()
        assert first.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        first_operation = harness.operation(token)
        assert len(first_operation.read_attempts) == 1
        assert first_operation.read_attempts[0].outcome is NativeReadOutcome.RESERVED
        with pytest.raises(NativeHistoryError) as blocked:
            harness.blobs.read_file_bytes(handle, "K.txt")
        assert blocked.value.code is NativeHistoryErrorCode.CONFLICT
        assert harness.operation(token) == first_operation
        assert len(harness.native.get_calls) == baseline_gets + 1
    with pytest.raises(NativeHistoryError) as stale:
        source.open()
    assert stale.value.code is NativeHistoryErrorCode.CONFLICT
    with pytest.raises(NativeHistoryError) as second:
        harness.blobs.read_file_bytes(handle, "K.txt")
    assert second.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
    assert len(harness.operation(token).read_attempts) == 2
    assert harness.blobs.read_file_bytes(handle, "K.txt") == b"key K"
    assert harness.blobs.read_file_bytes(handle, "Q.txt") == b"key Q"
    harness.batches.commit_batch(token)
    final = _integration_assert_done(harness, token, 0)
    assert [attempt.ordinal for attempt in final.read_attempts] == [1, 2, 3, 4]
    assert [attempt.outcome for attempt in final.read_attempts] == [
        NativeReadOutcome.RESERVED,
        NativeReadOutcome.RESERVED,
        NativeReadOutcome.COMPLETE,
        NativeReadOutcome.COMPLETE,
    ]
    assert all(attempt.target_id is None and attempt.file_reference is not None for attempt in final.read_attempts)
    assert [attempt.actual_received_bytes for attempt in final.read_attempts] == [None, None, 5, 5]
    assert sum(attempt.reserved_bytes for attempt in final.read_attempts) == 24
    assert len(harness.native.copy_calls) == baseline_copies
    assert [request[0].rsplit("/", 1)[-1] for request in harness.native.get_calls[baseline_gets:]] == [
        "K.txt",
        "K.txt",
        "K.txt",
        "Q.txt",
    ]


@pytest.mark.parametrize("wrong_context", ["filename", "document", "source_kind", "processed", "rejected"])
def test_s4b_real_repository_history_reference_cannot_cross_context(
    native_repository_integration: _IntegrationHarness,
    wrong_context: str,
) -> None:
    """真实 record/ref 不能跨完整 context 授权读取。参数为 harness 与错绑维度；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)
    reference = _integration_reference(harness.blobs.list_files(handle), _INTEGRATION_FILE)
    fresh = harness.readonly()
    budget = NativeReadBudget(harness.policy.read_limits)
    count = len(harness.native.get_calls)
    with pytest.raises(NativeHistoryError):
        if wrong_context == "rejected":
            fresh.maintenance.read_historical_rejected_filing_file_bytes(
                handle.ticker, handle.document_id, _INTEGRATION_FILE, reference, budget=budget
            )
        else:
            context: SourceHandle | ProcessedHandle = handle
            name = _INTEGRATION_FILE
            if wrong_context == "filename":
                name = "different.txt"
            elif wrong_context == "document":
                context = replace(handle, document_id="different_document")
            elif wrong_context == "source_kind":
                context = replace(handle, source_kind=SourceKind.MATERIAL.value)
            else:
                context = ProcessedHandle(handle.ticker, handle.document_id)
            fresh.blobs.read_historical_file_bytes(context, name, reference, budget=budget)
    assert len(harness.native.get_calls) == count and budget.attempts == 0 and budget.reserved_bytes == 0


@pytest.mark.parametrize("fresh_core", [False, True])
def test_s4b_real_repository_committed_inventory_is_metadata_only(
    native_repository_integration: _IntegrationHarness,
    fresh_core: bool,
) -> None:
    """提交后普通及 fresh 只读 list_entries 均从 metadata 盘点，零远端列表。参数为 harness 和 core 选择；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)
    blobs = harness.readonly().blobs if fresh_core else harness.blobs
    count = len(harness.native.get_calls)
    entries = blobs.list_entries(handle)
    assert len(entries) == 1 and entries[0].name == _INTEGRATION_FILE and entries[0].is_file
    assert len(harness.native.get_calls) == count


def test_s4b_real_repository_actual_session_ledger_and_lifecycle(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """真实 session 的多 views 共享额度、关闭退款及未退出不得 commit。参数为 harness；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    staged = harness.operation(token)
    with harness.blobs.open_batch_candidate_reader(token) as candidates:
        views = [candidates.get_source(handle, _INTEGRATION_FILE) for _ in range(32)]
        streams = [view.open() for view in views[: harness.policy.read_limits.max_backend_attempts]]
        assert harness.native.get_calls == []
        with pytest.raises(NativeHistoryError) as over:
            views[-1].open()
        assert over.value.code is NativeHistoryErrorCode.CAPACITY
        with pytest.raises(NativeHistoryError) as second:
            with harness.blobs.open_batch_candidate_reader(token):
                pytest.fail("同 batch 第二 session 不应被交付")
        assert second.value.code is NativeHistoryErrorCode.CONFLICT
        with pytest.raises(NativeHistoryError) as premature:
            harness.batches.commit_batch(token)
        assert premature.value.code is NativeHistoryErrorCode.CONFLICT
        assert harness.operation(token) == staged and harness.native.get_calls == harness.native.copy_calls == []
        streams[0].close()
        replacement = views[-1].open()
        assert replacement.read() == _INTEGRATION_CONTENT
    assert replacement.closed and all(stream.closed for stream in streams)
    with pytest.raises(NativeHistoryError) as stale:
        views[0].open()
    assert stale.value.code is NativeHistoryErrorCode.CONFLICT
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)


@pytest.mark.parametrize("failure", [RuntimeError("candidate calculation"), GeneratorExit(), asyncio.CancelledError()])
def test_s4b_real_repository_candidate_exception_closes_actual_outputs_before_commit(
    native_repository_integration: _IntegrationHarness,
    failure: BaseException,
) -> None:
    """计算及控制异常退出关闭流/副本并保留原对象，随后实际 commit。参数为 harness 和故障；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    stream: BinaryIO | None = None
    path: Path | None = None
    reopen: Callable[[], BinaryIO] | None = None
    with pytest.raises(type(failure)) as caught:
        with harness.blobs.open_batch_candidate_reader(token) as candidates:
            source = candidates.get_source(handle, _INTEGRATION_FILE)
            reopen = source.open
            stream = source.open()
            path = source.materialize(".txt")
            assert path.read_bytes() == _INTEGRATION_CONTENT and not stream.closed
            raise failure
    assert stream is not None and path is not None and reopen is not None
    assert caught.value is failure and stream.closed and not path.exists() and not path.parent.exists()
    assert harness.native.get_calls == []
    with pytest.raises(NativeHistoryError):
        reopen()
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 1)


@pytest.mark.parametrize("corruption", ["local_body", "remote_digest"])
def test_s4b_real_repository_known_integrity_failure_halts_without_retry(
    native_repository_integration: _IntegrationHarness,
    corruption: str,
) -> None:
    """本地 body 或真实 GET 摘要错误不进入窄恢复，持久 HALTED 且不自动重试。参数为 harness 与错误位置；无返回；真实错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    _integration_stage_source(harness)
    staged = harness.operation(token)
    target = staged.targets[0]
    wrong = b"X" * len(_INTEGRATION_CONTENT)
    if corruption == "local_body":
        path = harness.history_root / "operations" / token.token_id / f"{target.target_id}.body"
        path.write_bytes(wrong)
    else:
        harness.native.get_override[target.final_key] = wrong
    with pytest.raises(NativeHistoryError):
        harness.batches.commit_batch(token)
    halted = harness.operation(token)
    assert halted.state is NativeOperationState.HALTED
    assert not token.target_ticker_dir.exists()
    assert all(item.record_candidate is None for item in halted.targets)
    assert len(harness.native.copy_calls) == len(harness.native.get_calls) == int(corruption == "remote_digest")
    if corruption == "remote_digest":
        assert len(halted.read_attempts) == 1
        assert halted.read_attempts[0].outcome is NativeReadOutcome.FAILED
        assert halted.read_attempts[0].actual_received_bytes == len(_INTEGRATION_CONTENT)
    else:
        assert halted.read_attempts == ()
    before = list(harness.native.get_calls), list(harness.native.copy_calls), list(harness.native.put_calls)
    with pytest.raises(NativeHistoryError):
        harness.batches.commit_batch(token)
    assert before == (harness.native.get_calls, harness.native.copy_calls, harness.native.put_calls)
    assert harness.operation(token) == halted


_INTEGRATION_CHILD_EXIT = 73
_INTEGRATION_NEW_OS_SCRIPT = r'''
import base64
import importlib.util
import json
import os
import sys
from pathlib import Path
from dayu.fins.domain.file_history import NativeReadAttempt, StagedNativeObject

module_spec = importlib.util.spec_from_file_location("s4b_crashed_fixture", sys.argv[1])
assert module_spec is not None and module_spec.loader is not None
module = importlib.util.module_from_spec(module_spec)
sys.modules[module_spec.name] = module
module_spec.loader.exec_module(module)
workspace = Path(sys.argv[2])
snapshot = Path(sys.argv[3])
mode = sys.argv[4] if len(sys.argv) > 4 else "unknown"
patch = module.pytest.MonkeyPatch()
fixture = module.native_repository_integration.__wrapped__(workspace, patch)
harness = next(fixture)
token = harness.batches.begin_batch(module._INTEGRATION_TICKER)
handle = module.SourceHandle(module._INTEGRATION_TICKER, module._INTEGRATION_DOCUMENT, module.SourceKind.FILING.value)
entries = []
for name, content in [("K.txt", b"key K"), ("Q.txt", b"key Q")]:
    stored = harness.blobs.store_file(handle, name, module.io.BytesIO(content), content_type="text/plain")
    entries.append(module._integration_entry(name, stored))
module._integration_source_upsert(harness, module.SourceKind.FILING, entries)

seeded_raw_base64 = ""

def persist_and_exit():
    """只序列化实际fake远端数据，然后由OS退出；不改产品journal。"""
    payload = {
        "child_pid": os.getpid(),
        "defensive_seed_base64": seeded_raw_base64,
        "operation_id": token.token_id,
        "policy_base64": base64.b64encode(module.encode_native_policy(harness.policy)).decode("ascii"),
        "next_version": harness.native._next_version,
        "objects": [
            {"key": key, "version": version, "content_base64": base64.b64encode(value.content).decode("ascii"),
             "retain_until": value.retain_until.isoformat()}
            for (key, version), value in harness.native.objects.items()
        ],
        "copied_keys": [request[2] for request in harness.native.copy_calls],
    }
    with snapshot.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    if mode == "backlog_alive":
        print("S4B_BACKLOG_READY", flush=True)
        sys.stdin.read(1)
    # generator/lease/core保持活跃，只由真实OS退出释放锁。
    os._exit(module._INTEGRATION_CHILD_EXIT)

if mode == "read_verified":
    def terminate_at_verified(frame, event, arg):
        """只选择真实READ_VERIFIED耐久死亡窗口，不构造或恢复owner。"""
        if event == "line" and frame.f_code.co_name == "_complete_native_publications":
            operation = harness.operation(token)
            if operation.targets[0].target_state is module.NativeTargetState.READ_VERIFIED:
                assert operation.read_attempts[0].outcome is module.NativeReadOutcome.COMPLETE
                assert operation.targets[1].target_state is module.NativeTargetState.STAGED
                sys.settrace(None)
                persist_and_exit()
        return terminate_at_verified
    sys.settrace(terminate_at_verified)
    harness.batches.commit_batch(token)
    raise AssertionError("expected actual process exit at READ_VERIFIED")

key = f"{module._INTEGRATION_TICKER}/filings/{module._INTEGRATION_DOCUMENT}/K.txt"
harness.native.get_failures[key] = [module.EndpointConnectionError(endpoint_url=module._INTEGRATION_ENDPOINT)]
try:
    harness.batches.commit_batch(token)
except module.NativeHistoryError as error:
    assert error.code is module.NativeHistoryErrorCode.OUTCOME_UNKNOWN
else:
    raise AssertionError("child public commit must retain actual unknown GET")
operation = harness.operation(token)
assert operation.targets_frozen and operation.state is module.NativeOperationState.OPEN
assert len(operation.read_attempts) == 1 and operation.read_attempts[0].outcome is module.NativeReadOutcome.RESERVED
assert operation.targets[0].target_state is module.NativeTargetState.COPIED
assert operation.targets[1].target_state is module.NativeTargetState.STAGED
if mode in {"defensive_backlog", "backlog_alive"}:
    # 唯一Root批准的防御初态，不声称当前公开生产者可形成此双selector快照。
    target = operation.targets[1]
    staged = StagedNativeObject(target.staging_key, target.staging_version_id,
                                      target.raw_sha256, target.byte_length)
    actual_copy = harness.store.copy_native_final(target, staged)
    copied = module.replace(target, target_state=module.NativeTargetState.COPIED,
                            final_version_id=actual_copy.version_id)
    second = NativeReadAttempt(2, module.uuid4(), target.target_id, None,
                                      target.byte_length + 1, module.NativeReadOutcome.RESERVED, None)
    seeded = module.replace(operation, targets=(operation.targets[0], copied),
                            read_attempts=operation.read_attempts + (second,))
    raw = module.encode_native_operation(seeded, harness.policy)
    fixed = harness.history_root / "operations" / f"{token.token_id}.json"
    with fixed.open("wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    seeded_raw_base64 = base64.b64encode(raw).decode("ascii")
persist_and_exit()
'''


@dataclass(frozen=True)
class _IntegrationCrashedBackend:
    """测试 backend 跨 OS 版本快照，不含旧 token/owner/execution 伪对象。"""

    policy: NativeHistoryPolicy
    native: _IntegrationS3Client
    operation_id: str
    child_pid: int
    copied_keys: tuple[str, ...]
    defensive_seed: bytes


def _integration_snapshot_string(value: JsonValue) -> str:
    """缩窄测试快照标量。参数为 JSON 值；返回 str；类型不符抛断言。"""
    assert isinstance(value, str)
    return value


def _integration_load_crashed_backend(path: Path) -> _IntegrationCrashedBackend:
    """只重建 fake 远端对象数据，不创建或编辑产品 journal。参数为 snapshot；返回 backend；格式错误抛断言。"""
    payload: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    raw_policy = base64.b64decode(_integration_snapshot_string(payload["policy_base64"]), validate=True)
    policy = decode_native_policy(raw_policy)
    assert encode_native_policy(policy) == raw_policy
    operation_id = _integration_snapshot_string(payload["operation_id"])
    pid, next_version = payload["child_pid"], payload["next_version"]
    assert isinstance(pid, int) and not isinstance(pid, bool)
    assert isinstance(next_version, int) and not isinstance(next_version, bool)
    rows, copied = payload["objects"], payload["copied_keys"]
    assert isinstance(rows, list) and isinstance(copied, list)
    native = _IntegrationS3Client()
    for row in rows:
        assert isinstance(row, dict)
        key, version = _integration_snapshot_string(row["key"]), _integration_snapshot_string(row["version"])
        content = base64.b64decode(_integration_snapshot_string(row["content_base64"]), validate=True)
        deadline = datetime.fromisoformat(_integration_snapshot_string(row["retain_until"]))
        native.objects[key, version] = _IntegrationObject(content, deadline)
    native._next_version = next_version
    return _IntegrationCrashedBackend(
        policy,
        native,
        operation_id,
        pid,
        tuple(_integration_snapshot_string(value) for value in copied),
        base64.b64decode(_integration_snapshot_string(payload["defensive_seed_base64"]), validate=True),
    )


def _integration_open_new_os_writer(
    workspace: Path,
    backend: _IntegrationCrashedBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> _IntegrationHarness:
    """真实新 acquire 与正常 factory 交付 stable set。参数为工作区、远端数据及补丁器；返回 harness；真实错误传播。"""
    ordinary = _IntegrationS3Client()
    factory = _IntegrationClientFactory(ordinary, backend.native)
    monkeypatch.setattr(integration_store_module.boto3, "client", factory)
    store = S3FileStore(
        endpoint_url=_INTEGRATION_ENDPOINT,
        region=_INTEGRATION_REGION,
        bucket=_INTEGRATION_BUCKET,
        access_key="new-os-ordinary",
        secret_key="new-os-ordinary",
    )
    store.configure_native_history(backend.policy, access_key="new-os-native", secret_key="new-os-native")
    lease = acquire_writer_lease(workspace)
    try:
        repositories = build_fs_repository_set(
            workspace_root=workspace, file_store=store, native_history_policy=backend.policy, native_writer_lease=lease
        )
        assert backend.native.get_calls == [] and backend.native.copy_calls == []
        return _IntegrationHarness(
            workspace,
            backend.policy,
            lease,
            store,
            ordinary,
            backend.native,
            FsBatchingRepository(workspace, repository_set=repositories),
            FsDocumentBlobRepository(workspace, repository_set=repositories),
            FsSourceDocumentRepository(workspace, repository_set=repositories),
            FsProcessedDocumentRepository(workspace, repository_set=repositories),
            FsFilingMaintenanceRepository(workspace, repository_set=repositories),
            FsCompanyMetaRepository(workspace, repository_set=repositories),
        )
    except BaseException:
        lease.release()
        store.close()
        raise


def test_s4b_real_repository_new_os_exit_then_three_public_recovery_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真子进程死亡后新 lease，同 stable set 三次公开 recover 双 unknown 后 DONE/READY。参数为根和补丁器；无返回；真实错误传播。"""
    workspace = tmp_path / "crashed-workspace"
    snapshot = tmp_path / "test-backend.json"
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    argv = [
        sys.executable,
        "-c",
        _INTEGRATION_NEW_OS_SCRIPT,
        str(Path(__file__).resolve()),
        str(workspace),
        str(snapshot),
    ]
    process = subprocess.Popen(
        argv,
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout, stderr = process.communicate(timeout=30)
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (stdout, stderr)
    assert snapshot.is_file()
    backend = _integration_load_crashed_backend(snapshot)
    assert backend.child_pid == process.pid and backend.child_pid != os.getpid()
    key = f"{_INTEGRATION_TICKER}/filings/{_INTEGRATION_DOCUMENT}/K.txt"
    assert backend.copied_keys == (key,)
    backend.native.get_failures[key] = [
        EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT),
        EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT),
    ]
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    journal = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False)
    try:
        assert len(journal.read_operation(backend.operation_id).read_attempts) == 1
        assert harness.native.get_calls == []
        for count in (1, 2):
            with pytest.raises(NativeHistoryError) as caught:
                harness.batches.recover_orphan_batches()
            assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
            operation = journal.read_operation(backend.operation_id)
            assert operation.state is NativeOperationState.OPEN and len(operation.read_attempts) == count + 1
            assert all(
                attempt.outcome is NativeReadOutcome.RESERVED and attempt.actual_received_bytes is None
                for attempt in operation.read_attempts
            )
            assert len(harness.native.get_calls) == count and harness.native.copy_calls == []
        actions = harness.batches.recover_orphan_batches()
        assert f"native:{backend.operation_id}:DONE" in actions
        operation = journal.read_operation(backend.operation_id)
        assert operation.state is NativeOperationState.DONE
        assert [attempt.ordinal for attempt in operation.read_attempts] == [1, 2, 3, 4, 5]
        assert [attempt.outcome for attempt in operation.read_attempts] == [
            NativeReadOutcome.RESERVED,
            NativeReadOutcome.RESERVED,
            NativeReadOutcome.RESERVED,
            NativeReadOutcome.COMPLETE,
            NativeReadOutcome.COMPLETE,
        ]
        assert [attempt.actual_received_bytes for attempt in operation.read_attempts] == [None, None, None, 5, 5]
        assert sum(attempt.reserved_bytes for attempt in operation.read_attempts) == 30
        assert [request[0].rsplit("/", 1)[-1] for request in harness.native.get_calls] == [
            "K.txt",
            "K.txt",
            "K.txt",
            "Q.txt",
        ]
        assert len(harness.native.copy_calls) == 1 and harness.native.copy_calls[0][2].endswith("/Q.txt")
        assert harness.native.put_calls == []
        assert not (harness.history_root / "operations" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_batches" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_backups" / f"AAPL.bak.{backend.operation_id}").exists()
        handle = harness.sources.get_source_handle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING)
        assert len(harness.blobs.list_files(handle)) == 2
        fresh = harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert fresh.token_id != backend.operation_id
        assert len(harness.native.get_calls) == 4
        harness.batches.rollback_batch(fresh)
    finally:
        try:
            harness.lease.release()
        finally:
            harness.store.close()


def test_s4b_real_repository_new_os_read_verified_checkpoint_does_not_repeat_get(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实 READ_VERIFIED 后进程死亡，恢复不重 GET/COPY 已验证 K，继续 Q 完整提交。参数为根和补丁器；无返回；真实错误传播。"""
    workspace = tmp_path / "verified-workspace"
    snapshot = tmp_path / "verified-test-backend.json"
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    argv = [
        sys.executable,
        "-c",
        _INTEGRATION_NEW_OS_SCRIPT,
        str(Path(__file__).resolve()),
        str(workspace),
        str(snapshot),
        "read_verified",
    ]
    process = subprocess.Popen(
        argv,
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout, stderr = process.communicate(timeout=30)
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (stdout, stderr)
    backend = _integration_load_crashed_backend(snapshot)
    assert backend.child_pid == process.pid and backend.child_pid != os.getpid()
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    journal = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False)
    try:
        before = journal.read_operation(backend.operation_id)
        assert before.targets[0].target_state is NativeTargetState.READ_VERIFIED
        assert before.targets[1].target_state is NativeTargetState.STAGED
        assert len(before.read_attempts) == 1 and before.read_attempts[0].outcome is NativeReadOutcome.COMPLETE
        original_candidate = before.targets[0].record_candidate
        assert original_candidate is not None and harness.native.get_calls == []
        actions = harness.batches.recover_orphan_batches()
        assert f"native:{backend.operation_id}:DONE" in actions
        operation = journal.read_operation(backend.operation_id)
        assert operation.state is NativeOperationState.DONE
        assert operation.targets[0].record_candidate == original_candidate
        assert [attempt.outcome for attempt in operation.read_attempts] == [
            NativeReadOutcome.COMPLETE,
            NativeReadOutcome.COMPLETE,
        ]
        assert [attempt.actual_received_bytes for attempt in operation.read_attempts] == [5, 5]
        assert sum(attempt.reserved_bytes for attempt in operation.read_attempts) == 12
        assert len(harness.native.get_calls) == 1 and harness.native.get_calls[0][0].endswith("/Q.txt")
        assert len(harness.native.copy_calls) == 1 and harness.native.copy_calls[0][2].endswith("/Q.txt")
        assert harness.native.put_calls == []
        records = NativeHistoryRecordStore(workspace, backend.policy, create_directories=False)
        assignment = next(item for item in operation.assignments if item.target_id == operation.targets[0].target_id)
        assert records.read_record(assignment.reference) == original_candidate
        assert not (harness.history_root / "operations" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_batches" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_backups" / f"AAPL.bak.{backend.operation_id}").exists()
        fresh = harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert fresh.token_id != backend.operation_id and len(harness.native.get_calls) == 1
        harness.batches.rollback_batch(fresh)
    finally:
        try:
            harness.lease.release()
        finally:
            harness.store.close()


def _integration_run_defensive_backlog_child(tmp_path: Path) -> tuple[Path, _IntegrationCrashedBackend]:
    """仅Root补充scope允许的双RESERVED防御初态，并让真实锁进程退出。参数为根；返回workspace/backend；真实错误传播。

    此初态不是当前公开生产者轨迹。只合成第二 target 的 COPIED wire 状态与其
    第二个 RESERVED/null；版本字节来自真实 S2 COPY，第一 RESERVED、FS、P1 都来自
    真实 public commit。最终 COMPLETE、continuation、MC、DONE 均不合成。
    """
    workspace = tmp_path / "defensive-backlog-workspace"
    snapshot = tmp_path / "defensive-backlog-backend.json"
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    argv = [
        sys.executable,
        "-c",
        _INTEGRATION_NEW_OS_SCRIPT,
        str(Path(__file__).resolve()),
        str(workspace),
        str(snapshot),
        "defensive_backlog",
    ]
    process = subprocess.Popen(
        argv,
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout, stderr = process.communicate(timeout=30)
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (stdout, stderr)
    backend = _integration_load_crashed_backend(snapshot)
    assert backend.child_pid == process.pid and backend.child_pid != os.getpid() and backend.defensive_seed
    fixed = (
        workspace
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(backend.policy.repository_id)
        / "operations"
        / f"{backend.operation_id}.json"
    )
    assert fixed.read_bytes() == backend.defensive_seed
    return workspace, backend


def test_s4b_real_repository_defensive_initial_backlog_recovers_one_selector_per_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Root批准的防御初态：真实OS来源、逐组公开恢复，未排空不swap/新业务。参数为根和补丁器；无返回；真实错误传播。"""
    workspace, backend = _integration_run_defensive_backlog_child(tmp_path)
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    journal = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False)
    try:
        initial = journal.read_operation(backend.operation_id)
        assert len(initial.read_attempts) == 2 and all(
            a.outcome is NativeReadOutcome.RESERVED for a in initial.read_attempts
        )
        assert all(t.target_state is NativeTargetState.COPIED for t in initial.targets)
        actions = harness.batches.recover_orphan_batches()
        assert f"native:{backend.operation_id}:OPEN" in actions
        middle = journal.read_operation(backend.operation_id)
        assert middle.state is NativeOperationState.OPEN and middle.after_manifest is None
        assert len(middle.read_attempts) == 3 and middle.read_attempts[2].outcome is NativeReadOutcome.COMPLETE
        assert middle.targets[0].target_state is NativeTargetState.READ_VERIFIED
        assert middle.targets[1].target_state is NativeTargetState.COPIED
        assert len(harness.native.get_calls) == 1 and harness.native.get_calls[0][0].endswith("/K.txt")
        assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
        handle = SourceHandle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING.value)
        with pytest.raises(RuntimeError, match="s3_write_requires_batch"):
            harness.blobs.store_file(handle, "new-business.txt", io.BytesIO(b"forbidden"))
        assert len(harness.native.get_calls) == 1 and harness.native.put_calls == []
        key = middle.targets[1].final_key
        harness.native.get_failures[key] = [EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT)]
        operation_ids = {p.name for p in (harness.history_root / "operations").glob("*.json")}
        with pytest.raises(NativeHistoryError) as pending:
            harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert pending.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert operation_ids == {p.name for p in (harness.history_root / "operations").glob("*.json")}
        assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
        actions = harness.batches.recover_orphan_batches()
        assert f"native:{backend.operation_id}:DONE" in actions
        final = journal.read_operation(backend.operation_id)
        assert final.state is NativeOperationState.DONE
        assert [attempt.ordinal for attempt in final.read_attempts] == [1, 2, 3, 4, 5]
        assert [attempt.outcome for attempt in final.read_attempts] == [
            NativeReadOutcome.RESERVED,
            NativeReadOutcome.RESERVED,
            NativeReadOutcome.COMPLETE,
            NativeReadOutcome.RESERVED,
            NativeReadOutcome.COMPLETE,
        ]
        assert [attempt.actual_received_bytes for attempt in final.read_attempts] == [None, None, 5, None, 5]
        assert sum(attempt.reserved_bytes for attempt in final.read_attempts) == 30
        assert [request[0].rsplit("/", 1)[-1] for request in harness.native.get_calls] == ["K.txt", "Q.txt", "Q.txt"]
        assert harness.native.copy_calls == harness.native.put_calls == []
        assert not (harness.history_root / "operations" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_batches" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_backups" / f"AAPL.bak.{backend.operation_id}").exists()
        fresh = harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert fresh.token_id != backend.operation_id
        harness.batches.rollback_batch(fresh)
    finally:
        try:
            harness.lease.release()
        finally:
            harness.store.close()


@pytest.mark.parametrize(
    "missing", ["s1_policy", "selector", "context", "fs_journal", "failed", "halted", "unknown_local"]
)
def test_s4b_real_repository_defensive_backlog_rejects_incomplete_or_forbidden_initial_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    """防御初态反例仍由真实退出/新acquire支持，缺依赖或禁态必须拒绝。参数为根、补丁器与反例；无返回；真实错误传播。"""
    workspace, backend = _integration_run_defensive_backlog_child(tmp_path)
    original_policy = backend.policy
    root = workspace / ".dayu" / "fins_history" / "v1" / str(original_policy.repository_id)
    path = root / "operations" / f"{backend.operation_id}.json"
    operation = NativeHistoryJournalStore(workspace, original_policy, create_directories=False).read_operation(
        backend.operation_id
    )
    if missing == "s1_policy":
        (root / "policies" / f"{original_policy.policy_id}.json").unlink()
        # 新配置 P2 不能凭相同 policy_id 在初始化时重新发行所缺原 P1。
        backend = replace(backend, policy=replace(original_policy, policy_id=uuid4()))
    elif missing == "fs_journal":
        (workspace / ".dayu" / "repo_batches" / backend.operation_id / "transaction.json").unlink()
    elif missing == "unknown_local":
        sessions = root / "operations" / backend.operation_id / "sessions"
        sessions.mkdir(mode=0o700)
        unknown = sessions / "not-a-session-uuid"
        unknown.mkdir(mode=0o700)
    elif missing == "selector":
        payload: JsonValue = json.loads(path.read_bytes())
        assert isinstance(payload, dict)
        attempts = payload["read_attempts"]
        assert isinstance(attempts, list) and isinstance(attempts[1], dict)
        attempts[1]["target_id"] = str(uuid4())
        path.write_bytes(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    else:
        if missing == "failed":
            failed = replace(operation.read_attempts[0], outcome=NativeReadOutcome.FAILED, actual_received_bytes=0)
            operation = replace(operation, read_attempts=(failed, operation.read_attempts[1]))
        elif missing == "halted":
            operation = replace(operation, state=NativeOperationState.HALTED)
        else:
            wrong = replace(operation.targets[1], final_key=f"AAPL/filings/{_INTEGRATION_DOCUMENT}/wrong-context.txt")
            operation = replace(operation, targets=(operation.targets[0], wrong))
        path.write_bytes(encode_native_operation(operation, original_policy))
    if missing in {"s1_policy", "selector"}:
        # 新 factory 的只读预分类已能确定的坏依赖，可在交付 core 前更早拒绝。
        with pytest.raises(NativeHistoryError):
            _integration_open_new_os_writer(workspace, backend, monkeypatch)
        assert backend.native.get_calls == backend.native.copy_calls == backend.native.put_calls == []
        assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
        return
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    try:
        with pytest.raises((NativeHistoryError, OSError)):
            harness.batches.recover_orphan_batches()
        assert harness.native.get_calls == harness.native.copy_calls == harness.native.put_calls == []
        assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
        assert (root / "operations" / backend.operation_id).exists()
        assert (workspace / ".dayu" / "repo_batches" / backend.operation_id).exists()
        if missing == "unknown_local":
            assert (root / "operations" / backend.operation_id / "sessions" / "not-a-session-uuid").is_dir()
        with pytest.raises(NativeHistoryError):
            harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert harness.native.get_calls == []
    finally:
        try:
            harness.lease.release()
        finally:
            harness.store.close()


def test_s4b_real_repository_defensive_backlog_live_os_holder_cannot_be_replaced(
    tmp_path: Path,
) -> None:
    """同防御初态但真实旧 OS 持锁未退出时，新acquire没有恢复授权。参数为根；无返回；真实错误传播。"""
    workspace = tmp_path / "live-backlog-workspace"
    snapshot = tmp_path / "live-backlog-backend.json"
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    argv = [
        sys.executable,
        "-c",
        _INTEGRATION_NEW_OS_SCRIPT,
        str(Path(__file__).resolve()),
        str(workspace),
        str(snapshot),
        "backlog_alive",
    ]
    process = subprocess.Popen(
        argv,
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # stdout 是实际子进程完成 snapshot/持锁后的握手，只用于测试同步。
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "S4B_BACKLOG_READY"
        assert process.poll() is None
        backend = _integration_load_crashed_backend(snapshot)
        assert backend.child_pid == process.pid and backend.defensive_seed
        with pytest.raises(WriterLeaseError):
            acquire_writer_lease(workspace)
        assert backend.native.get_calls == []
    finally:
        stdout, stderr = process.communicate(input="release", timeout=30)
        assert process.returncode == _INTEGRATION_CHILD_EXIT, (stdout, stderr)


def test_s4b_real_repository_defensive_backlog_wrong_core_same_acquisition_rejects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实新 acquisition 仅绑定一个 core，第二 core 不获得旧backlog许可。参数为根与补丁器；无返回；真实错误传播。"""
    workspace, backend = _integration_run_defensive_backlog_child(tmp_path)
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    try:
        before = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
            backend.operation_id
        )
        with pytest.raises((NativeHistoryError, WriterLeaseError)):
            build_fs_repository_set(
                workspace_root=workspace,
                file_store=harness.store,
                native_history_policy=backend.policy,
                native_writer_lease=harness.lease,
            )
        assert harness.native.get_calls == harness.native.copy_calls == harness.native.put_calls == []
        assert (
            NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
                backend.operation_id
            )
            == before
        )
        assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
    finally:
        try:
            harness.lease.release()
        finally:
            harness.store.close()


_INTEGRATION_FS_EXIT_SCRIPT = r"""
import importlib.util, sys, json, os, base64
from pathlib import Path
spec = importlib.util.spec_from_file_location("s4b_fs_exit_fixture", sys.argv[1])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
workspace, snapshot, window = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
patch = module.pytest.MonkeyPatch()
fixture = module.native_repository_integration.__wrapped__(workspace, patch)
harness = next(fixture)
first = harness.batches.begin_batch(module._INTEGRATION_TICKER)
handle = module._integration_stage_source(harness, b"durable before")
harness.batches.commit_batch(first)
old = module._integration_reference(harness.blobs.list_files(handle), module._INTEGRATION_FILE)
token = harness.batches.begin_batch(module._INTEGRATION_TICKER)
module._integration_stage_source(harness, b"durable after", create=False)

def die():
    payload = {
        "child_pid": os.getpid(), "defensive_seed_base64": "", "operation_id": token.token_id,
        "policy_base64": base64.b64encode(module.encode_native_policy(harness.policy)).decode("ascii"),
        "next_version": harness.native._next_version,
        "objects": [{"key": key, "version": version,
            "content_base64": base64.b64encode(value.content).decode("ascii"),
            "retain_until": value.retain_until.isoformat()} for (key, version), value in harness.native.objects.items()],
        "copied_keys": [request[2] for request in harness.native.copy_calls],
        "old_reference": {"repository_id": str(old.repository_id), "file_version_id": str(old.file_version_id),
            "record_sha256": old.record_sha256}, "window": window,
    }
    with snapshot.open("w", encoding="utf-8") as output:
        json.dump(payload, output, sort_keys=True)
        output.flush(); os.fsync(output.fileno())
    os._exit(module._INTEGRATION_CHILD_EXIT)

original_rename = os.rename
def rename(source, destination, **kwargs):
    selected = ("backup" if str(destination) == token.backup_dir.name else
        "install" if str(source) == token.ticker and str(destination) == token.ticker else "other")
    if window == "before_" + selected: die()
    result = original_rename(source, destination, **kwargs)
    if window == "after_" + selected: die()
    return result
os.rename = rename

original_phase = type(harness.batches._repository_set.core)._write_batch_journal
def phase(core, actual_token, current_phase):
    if current_phase == "swapped_target" and window == "before_phase": die()
    result = original_phase(core, actual_token, current_phase)
    if current_phase == "swapped_target" and window == "after_phase": die()
    return result
type(harness.batches._repository_set.core)._write_batch_journal = phase

original_mc = module.NativeHistoryJournalStore._mark_native_metadata_committed
def mc(journal, operation):
    if window == "before_mc": die()
    result = original_mc(journal, operation)
    if window == "after_mc": die()
    return result
module.NativeHistoryJournalStore._mark_native_metadata_committed = mc

original_unlink = os.unlink
def unlink(path, **kwargs):
    result = original_unlink(path, **kwargs)
    if window == "partial_cleanup" and str(path).endswith(".body") and harness.operation(token).state is module.NativeOperationState.METADATA_COMMITTED:
        die()
    return result
os.unlink = unlink
harness.batches.commit_batch(token)
if window == "after_done": die()
raise AssertionError("actual fault window was not reached")
"""


@pytest.mark.parametrize(
    "window",
    [
        "before_backup",
        "after_backup",
        "before_install",
        "after_install",
        "before_phase",
        "after_phase",
        "before_mc",
        "after_mc",
        "partial_cleanup",
        "after_done",
    ],
)
def test_s4b_real_repository_os_exit_at_each_fs_commit_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: str
) -> None:
    """实际进程在完整发布后FS边界退出。参数为隔离根/patch/窗口；验证public恢复及旧版本；真实错误传播。"""
    workspace = tmp_path / "workspace"
    snapshot = tmp_path / "crashed-backend.json"
    process = subprocess.run(
        [sys.executable, "-c", _INTEGRATION_FS_EXIT_SCRIPT, __file__, str(workspace), str(snapshot), window],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (process.stdout, process.stderr)
    backend = _integration_load_crashed_backend(snapshot)
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    try:
        before_objects = dict(backend.native.objects)
        actions = harness.batches.recover_orphan_batches()
        assert any(backend.operation_id in action for action in actions)
        operation = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
            backend.operation_id
        )
        assert operation.state is NativeOperationState.DONE
        assert not backend.native.copy_calls and not backend.native.put_calls and not backend.native.get_calls
        assert backend.native.objects == before_objects
        handle = SourceHandle(_INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING.value)
        assert harness.blobs.read_file_bytes(handle, _INTEGRATION_FILE) == b"durable after"
        data: JsonValue = json.loads(snapshot.read_text())
        assert isinstance(data, dict) and isinstance(data["old_reference"], dict)
        old = data["old_reference"]
        reference = NativeFileVersionReference(
            UUID(_integration_snapshot_string(old["repository_id"])),
            UUID(_integration_snapshot_string(old["file_version_id"])),
            _integration_snapshot_string(old["record_sha256"]),
        )
        assert (
            harness.blobs.read_historical_file_bytes(
                handle, _INTEGRATION_FILE, reference, budget=NativeReadBudget(backend.policy.read_limits)
            )
            == b"durable before"
        )
        assert not (harness.history_root / "operations" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_batches" / backend.operation_id).exists()
        assert not (workspace / ".dayu" / "repo_backups" / f"{_INTEGRATION_TICKER}.bak.{backend.operation_id}").exists()
    finally:
        harness.lease.release()
        harness.store.close()


_INTEGRATION_SOURCE_OWNER_SCRIPT = r"""
import importlib.util, sys, os, asyncio, inspect
from pathlib import Path
spec = importlib.util.spec_from_file_location("s4b_source_owner_fixture", sys.argv[1])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
import dayu.fins.storage.native_history_source as source_module
workspace, mode, kind = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
patch = module.pytest.MonkeyPatch()
fixture = module.native_repository_integration.__wrapped__(workspace, patch)
harness = next(fixture)
try:
    token = harness.batches.begin_batch(module._INTEGRATION_TICKER)
    handle = module._integration_stage_source(harness)
    harness.batches.commit_batch(token)
    source = harness.sources.get_source(module._INTEGRATION_TICKER, module._INTEGRATION_DOCUMENT, module.SourceKind.FILING, module._INTEGRATION_FILE)
    core = harness.batches._repository_set.core
    failure = {"ordinary": OSError("source output boundary"), "keyboard": KeyboardInterrupt(),
        "system": SystemExit(19), "generator": GeneratorExit(), "cancel": asyncio.CancelledError()}[kind]
    born, closes = [], []
    original_create, original_close = source_module.tempfile.mkstemp, os.close
    def create(*args, **kwargs):
        assert len(core._native_source_outputs) == 1
        owner = core._native_source_outputs[0]
        assert not owner.retired and not owner.blocked
        result = original_create(*args, dir=workspace, **kwargs)
        born.append(result)
        return result
    source_module.tempfile.mkstemp = create
    def close(fd):
        if born and fd == born[0][0]:
            closes.append(fd)
            original_close(fd)
            if mode == "close": raise failure
            return None
        return original_close(fd)
    os.close = close
    if mode == "release":
        function = type(core)._release_native_source_output
        lines, start = inspect.getsourcelines(function)
        selected = start + next(i for i, line in enumerate(lines) if "self._native_source_retiring = None" in line)
        def trace(frame, event, arg):
            if frame.f_code is function.__code__ and event == "line" and frame.f_lineno == selected:
                assert core._native_source_retiring is not None and core._native_source_outputs == []
                sys.settrace(None)
                raise failure
            return trace
        sys.settrace(trace)
    try:
        source.materialize(".tmp")
    except BaseException as caught:
        assert caught is failure
    else:
        raise AssertionError("actual output failure must propagate")
    finally:
        sys.settrace(None)
        os.close = original_close
        source_module.tempfile.mkstemp = original_create
    assert len(born) == len(closes) == 1
    fd, path = born[0]
    assert not Path(path).exists()
    try: os.fstat(fd)
    except OSError: pass
    else: raise AssertionError("probe actual descriptor must be closed")
    owner = core._native_source_retiring if mode == "release" else core._native_source_outputs[0]
    assert owner is not None and owner.blocked and not owner.retired
    count = len(harness.native.get_calls)
    for attempt in (source.open, lambda: source.materialize(".tmp"),
        lambda: harness.batches.begin_batch(module._INTEGRATION_TICKER)):
        try: attempt()
        except module.NativeHistoryError: pass
        else: raise AssertionError("core must retain blocking ownership")
    assert len(harness.native.get_calls) == count and len(closes) == 1
    print("S4B_SOURCE_CORE_OWNER_VERIFIED", flush=True)
finally:
    try: next(fixture)
    except StopIteration: pass
    patch.undo()
"""


@pytest.mark.parametrize("mode", ["close", "release"])
@pytest.mark.parametrize("kind", ["ordinary", "keyboard", "system", "generator", "cancel"])
def test_s4b_real_repository_source_local_unknown_retains_core_owner(tmp_path: Path, mode: str, kind: str) -> None:
    """实际S1/GET/Source输出出生后注入close或退槽窗口。参数为根/模式/错误种类；验证强owner阻断；真实错误传播。"""
    process = subprocess.run(
        [sys.executable, "-c", _INTEGRATION_SOURCE_OWNER_SCRIPT, __file__, str(tmp_path), mode, kind],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    assert "S4B_SOURCE_CORE_OWNER_VERIFIED" in process.stdout


_INTEGRATION_FAILED_READ_SCRIPT = r"""
import importlib.util, sys, os, asyncio, io
from pathlib import Path
spec = importlib.util.spec_from_file_location("s4b_failed_read_fixture", sys.argv[1])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
workspace, mode, kind = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
patch = module.pytest.MonkeyPatch()
fixture = module.native_repository_integration.__wrapped__(workspace, patch)
harness = next(fixture)
try:
    token = harness.batches.begin_batch(module._INTEGRATION_TICKER)
    module._integration_stage_source(harness)
    core = harness.batches._repository_set.core
    failure = {"ordinary": OSError("actual read boundary"), "keyboard": KeyboardInterrupt(),
        "system": SystemExit(29), "generator": GeneratorExit(), "cancel": asyncio.CancelledError()}[kind]
    body_closes = []
    class ActualBody(io.BytesIO):
        def __init__(self, content):
            super().__init__(content)
            self.read_calls = 0
        def read(self, size=-1):
            self.read_calls += 1
            if mode == "body":
                if self.read_calls == 1: return super().read(1)
                raise failure
            return super().read(size)
        def close(self):
            body_closes.append(self)
            super().close()
            if mode == "close": raise failure
    original_get = harness.native.get_object
    def get(**kwargs):
        response = original_get(**kwargs)
        response["Body"].close()
        response["Body"] = module.StreamingBody(ActualBody(module._INTEGRATION_CONTENT), len(module._INTEGRATION_CONTENT))
        return response
    harness.native.get_object = get
    if mode == "completion":
        original_complete = module.NativeHistoryJournalStore._complete_publication_read
        def complete(journal, *args, **kwargs):
            result = original_complete(journal, *args, **kwargs)
            raise failure
        module.NativeHistoryJournalStore._complete_publication_read = complete
    try:
        harness.batches.commit_batch(token)
    except BaseException as caught:
        if kind != "ordinary" or mode != "body": assert caught is failure
        else: assert caught.__cause__ is failure
    else: raise AssertionError("actual failure must propagate")
    operation = harness.operation(token)
    assert operation.state is module.NativeOperationState.HALTED
    assert len(operation.read_attempts) == len(harness.native.get_calls) == len(harness.native.copy_calls) == 1
    attempt = operation.read_attempts[0]
    if mode == "completion":
        assert attempt.outcome is module.NativeReadOutcome.COMPLETE
        assert attempt.actual_received_bytes == len(module._INTEGRATION_CONTENT)
        assert operation.targets[0].target_state is module.NativeTargetState.READ_VERIFIED
    elif mode == "body" and kind == "ordinary":
        assert attempt.outcome is module.NativeReadOutcome.FAILED and attempt.actual_received_bytes == 1
    else:
        assert attempt.outcome is module.NativeReadOutcome.RESERVED and attempt.actual_received_bytes is None
    assert attempt.reserved_bytes == len(module._INTEGRATION_CONTENT) + 1
    assert len(body_closes) == 1 and body_closes[0].closed
    state = core._native_states[token.token_id]
    assert core._native_poisoned and state.blocked and state.active is not None and state.group is None
    execution = state.active.execution
    assert execution.exited and execution.actual_received_bytes == (1 if mode == "body" else len(module._INTEGRATION_CONTENT))
    assert execution.budget.reserved_bytes == len(module._INTEGRATION_CONTENT) + 1
    assert execution.resources_closed is (mode != "close")
    for call in (lambda: harness.batches.commit_batch(token), lambda: harness.batches.recover_orphan_batches()):
        try: call()
        except module.NativeHistoryError: pass
        else: raise AssertionError("failed or unknown execution cannot retry")
    assert len(harness.native.get_calls) == 1 and harness.operation(token) == operation
    print("S4B_ACTUAL_FAILED_READ_VERIFIED", flush=True)
finally:
    try: next(fixture)
    except StopIteration: pass
    patch.undo()
"""


@pytest.mark.parametrize("mode", ["body", "close", "completion"])
@pytest.mark.parametrize("kind", ["ordinary", "keyboard", "system", "generator", "cancel"])
def test_s4b_real_repository_read_failure_atomically_halts_and_preserves_actual_owner(
    tmp_path: Path, mode: str, kind: str
) -> None:
    """真实GET部分读取/close未知/成功耐久后异常终结。参数为根/窗口/异常种类；核FAILED或RESERVED与强owner；错误传播。"""
    process = subprocess.run(
        [sys.executable, "-c", _INTEGRATION_FAILED_READ_SCRIPT, __file__, str(tmp_path), mode, kind],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    assert "S4B_ACTUAL_FAILED_READ_VERIFIED" in process.stdout


_INTEGRATION_CANDIDATE_RELEASE_SCRIPT = r"""
import importlib.util, sys, threading
from pathlib import Path
spec = importlib.util.spec_from_file_location("s4b_candidate_release_fixture", sys.argv[1])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
import dayu.fins.storage.writer_lease as lease_module
import dayu.fins.storage._native_history_private_storage as private_module
patch = module.pytest.MonkeyPatch()
fixture = module.native_repository_integration.__wrapped__(Path(sys.argv[2]), patch)
harness = next(fixture)
try:
    token = harness.batches.begin_batch(module._INTEGRATION_TICKER)
    handle = module._integration_stage_source(harness)
    core = harness.batches._repository_set.core
    seen, released = threading.Event(), threading.Event()
    errors, streams = [], []
    acquisition = harness.lease._creator_owner()
    def release():
        try: harness.lease.release()
        except BaseException as error: errors.append(error)
        finally: released.set()
    worker = threading.Thread(target=release)
    original_ident = lease_module.get_ident
    def ident():
        value = original_ident()
        if threading.current_thread() is worker: seen.set()
        return value
    lease_module.get_ident = ident
    original_open = private_module._SessionOutputOwner.open_bytes
    def open_bytes(owner, reservation, content):
        worker.start()
        assert seen.wait(5)
        with acquisition.state_lock:
            assert acquisition.release_started and acquisition.guard_depth > 0
        assert not released.is_set()
        stream = original_open(owner, reservation, content)
        assert stream in owner._streams and not stream.closed and not released.is_set()
        streams.append(stream)
        return stream
    private_module._SessionOutputOwner.open_bytes = open_bytes
    try:
        with harness.blobs.open_batch_candidate_reader(token) as candidates:
            source = candidates.get_source(handle, module._INTEGRATION_FILE)
            stream = source.open()
            worker.join(5)
            assert released.is_set() and not errors and stream.read() == module._INTEGRATION_CONTENT
            assert not stream.closed and harness.native.get_calls == []
            try: source.open()
            except module.WriterLeaseError: pass
            else: raise AssertionError("no new output after release")
    except module.WriterLeaseError:
        pass
    else:
        raise AssertionError("new guard after release is rejected while own cleanup still executes")
    assert len(streams) == 1 and streams[0].closed
    assert token.token_id not in core._native_sessions
    assert harness.native.get_calls == [] and len(harness.native.put_calls) == 1
    assert core._active_batches[token.ticker] is token
    print("S4B_CANDIDATE_CONTINUOUS_GUARD_VERIFIED", flush=True)
finally:
    lease_module.get_ident = original_ident
    private_module._SessionOutputOwner.open_bytes = original_open
    if worker.ident is not None: worker.join(5)
    core._native_release_ticker(token.ticker)
    core._native_release_fence(core._active_batch_fence_handles[token.token_id])
    try: next(fixture)
    except StopIteration: pass
    patch.undo()
"""


def test_s4b_real_repository_release_waits_through_candidate_output_birth_and_exit_cleans(
    tmp_path: Path,
) -> None:
    """真实release线程等待候选输出出生及outer退出。参数为根；验证后续准入拒绝且已生资源仍关闭；错误传播。"""
    process = subprocess.run(
        [sys.executable, "-c", _INTEGRATION_CANDIDATE_RELEASE_SCRIPT, __file__, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    assert "S4B_CANDIDATE_CONTINUOUS_GUARD_VERIFIED" in process.stdout


def test_s4b_real_repository_live_outer_guard_cannot_retire_its_own_pending_get(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """同实际outer尚在栈时公开commit不发行新ordinal。参数为真实仓储；退出outer后成功；错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    _integration_stage_source(harness)
    key = f"{_INTEGRATION_TICKER}/filings/{_INTEGRATION_DOCUMENT}/{_INTEGRATION_FILE}"
    harness.native.get_failures[key] = [EndpointConnectionError(endpoint_url=_INTEGRATION_ENDPOINT)]
    with harness.lease.native_operation():
        with pytest.raises(NativeHistoryError) as first:
            harness.batches.commit_batch(token)
        assert first.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        reserved = harness.operation(token)
        with pytest.raises(NativeHistoryError):
            harness.batches.commit_batch(token)
        assert harness.operation(token) == reserved and len(harness.native.get_calls) == 1
    harness.batches.commit_batch(token)
    done = harness.operation(token)
    assert done.state is NativeOperationState.DONE and len(done.read_attempts) == 2
    assert done.read_attempts[0].outcome is NativeReadOutcome.RESERVED
    assert done.read_attempts[1].outcome is NativeReadOutcome.COMPLETE
    assert len(harness.native.copy_calls) == 1 and len(harness.native.get_calls) == 2


class _IntegrationFailingOutputList(list[_NativeSourceOutput]):
    """实际退槽后抛错的容器故障；不提供任何资源终结证明。"""

    def __init__(self, error: BaseException) -> None:
        """建立空登记容器。参数为固定故障；无返回；不出生输出。"""
        super().__init__()
        self.error = error
        self.deletions = 0

    def __delitem__(self, index: SupportsIndex | slice) -> None:
        """执行真实列表移除再抛错。参数为原索引；无返回；故障原对象传播。"""
        super().__delitem__(index)
        self.deletions += 1
        raise self.error


def test_s4b_real_repository_materialize_retirement_failure_keeps_actual_core_strong_slot(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实Source/FD全close后退槽失败仍强持owner。参数为仓储/注入器；验证未交付Path删除且后读拒绝；错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    _integration_stage_source(harness)
    harness.batches.commit_batch(token)
    source = harness.sources.get_source(
        _INTEGRATION_TICKER, _INTEGRATION_DOCUMENT, SourceKind.FILING, _INTEGRATION_FILE
    )
    core = harness.batches._repository_set.core
    failure = OSError("actual source retirement boundary")
    outputs = _IntegrationFailingOutputList(failure)
    monkeypatch.setattr(core, "_native_source_outputs", outputs)
    with pytest.raises(OSError) as caught:
        source.materialize(".tmp")
    assert caught.value is failure and outputs.deletions == 1 and not outputs
    owner = core._native_source_retiring
    assert owner is not None and owner.blocked and not owner.retired and owner._created is not None
    assert owner._closed and owner._unlinked and not Path(owner._created[1]).exists()
    assert core._native_poisoned
    calls = len(harness.native.get_calls)
    with pytest.raises(NativeHistoryError):
        source.open()
    with pytest.raises(NativeHistoryError):
        harness.batches.begin_batch(_INTEGRATION_TICKER)
    assert len(harness.native.get_calls) == calls


def test_s4b_real_repository_cleanup_failure_keeps_registered_owner_even_when_fds_clean(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际MC后scanner一次真实close返回再抛错。参数为仓储/注入器；核CP与强slot且禁止clean布尔放行；错误传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    _integration_stage_source(harness)
    core = harness.batches._repository_set.core
    original = private_storage_module._PrivateFD.close
    failure = OSError("actual private scan return boundary")
    selected: list[private_storage_module._PrivateFD] = []

    def close(slot: private_storage_module._PrivateFD) -> None:
        """仅真实清理owner首FD正常关闭后注入。参数为原slot；无返回；固定异常原对象传播。"""
        actual = core._native_private_cleanup_owner
        if actual is not None and not selected and slot.descriptor is not None and not slot.close_attempted:
            selected.append(slot)
            original(slot)
            raise failure
        original(slot)

    monkeypatch.setattr(private_storage_module._PrivateFD, "close", close)
    try:
        with pytest.raises(OSError) as caught:
            harness.batches.commit_batch(token)
        assert caught.value is failure and len(selected) == 1 and selected[0].closed
        operation = harness.operation(token)
        assert operation.state is NativeOperationState.CLEANUP_PENDING
        assert token.target_ticker_dir.exists()
        assert core._native_private_cleanup_owner is not None and core._native_private_cleanup_owner.clean
        assert core._native_poisoned
        before = list(harness.native.get_calls), list(harness.native.copy_calls)
        with pytest.raises(NativeHistoryError):
            harness.batches.commit_batch(token)
        assert before == (harness.native.get_calls, harness.native.copy_calls)
    finally:
        core._native_release_ticker(token.ticker)
        core._native_release_fence(core._active_batch_fence_handles[token.token_id])


@pytest.mark.parametrize("seconds_after_deadline", [-1, 0, 1])
def test_s4b_public_commit_checks_original_deadline_before_copy_dispatch(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
    seconds_after_deadline: int,
) -> None:
    """公开提交按原截止作新dispatch准入。参数为仓储/时钟/偏移；正常或原拒绝；无额外异常。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    _integration_stage_source(harness)
    staged = harness.operation(token).targets[0]
    fixed_now = staged.retain_until + timedelta(seconds=seconds_after_deadline)

    class FixedClock(datetime):
        """同一 UTC 时钟供真实 P1 prepare 与后续 journal 发行读取。"""

        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            """返回固定时刻。参数为可选时区；返回时刻；时区错误传播。"""
            return fixed_now.astimezone(tz)

    monkeypatch.setattr(native_history_module, "datetime", FixedClock)
    monkeypatch.setattr(integration_journal_module, "datetime", FixedClock)
    if seconds_after_deadline < 0:
        harness.batches.commit_batch(token)
        _integration_assert_done(harness, token, 1)
        assert len(harness.native.copy_calls) == len(harness.native.get_calls) == 1
    else:
        with pytest.raises(NativeHistoryError) as caught:
            harness.batches.commit_batch(token)
        assert caught.value.code is NativeHistoryErrorCode.RETENTION_UNAVAILABLE
        operation = harness.operation(token)
        assert operation.state is NativeOperationState.OPEN and operation.targets_frozen
        assert operation.targets[0].target_state is NativeTargetState.STAGED
        assert operation.read_attempts == ()
        assert harness.native.copy_calls == harness.native.get_calls == []
        assert token.staging_root_dir.exists() and not token.backup_dir.exists()


def test_s4b_fresh_recovery_preserves_typed_deadline_rejection_before_new_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真 OS 留第二个 STAGED，过期后公开恢复保留 typed 拒绝且不新发 COPY/GET。"""
    workspace = tmp_path / "expired-recovery-workspace"
    snapshot = tmp_path / "expired-recovery-backend.json"
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            _INTEGRATION_NEW_OS_SCRIPT,
            str(Path(__file__).resolve()),
            str(workspace),
            str(snapshot),
            "read_verified",
        ],
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (process.stdout, process.stderr)
    backend = _integration_load_crashed_backend(snapshot)
    assert backend.child_pid != os.getpid()
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    journal = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False)
    before = journal.read_operation(backend.operation_id)
    assert before.targets[0].target_state is NativeTargetState.READ_VERIFIED
    assert before.targets[1].target_state is NativeTargetState.STAGED
    fixed_now = before.targets[1].retain_until

    class FixedClock(datetime):
        """固定到原 STAGED 目标的精确截止。"""

        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            """返回截止时刻。参数为时区；返回对应时刻。"""
            return fixed_now.astimezone(tz)

    monkeypatch.setattr(native_history_module, "datetime", FixedClock)
    monkeypatch.setattr(integration_journal_module, "datetime", FixedClock)
    try:
        with pytest.raises(NativeHistoryError) as caught:
            harness.batches.recover_orphan_batches()
        assert caught.value.code is NativeHistoryErrorCode.RETENTION_UNAVAILABLE
        after = journal.read_operation(backend.operation_id)
        assert after == before
        assert harness.native.copy_calls == harness.native.get_calls == []
        assert not (workspace / ".dayu" / "repo_backups" / f"AAPL.bak.{backend.operation_id}").exists()
        assert harness.batches._repository_set.core._native_poisoned
    finally:
        try:
            harness.lease.release()
        finally:
            harness.store.close()


def test_s4b_recovery_claim_precedes_lease_check_and_blocks_competing_begin(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实两线程公开恢复停在lease核验；第二恢复/新begin纯竞争拒绝且可随后提交。"""
    harness = native_repository_integration
    harness.batches.recover_orphan_batches()
    core = harness.batches._repository_set.core
    reached, proceed = threading.Event(), threading.Event()
    failures: list[BaseException] = []
    completed: list[tuple[str, ...]] = []
    original = WriterLease._require_native_acquisition

    def delayed_acquisition(lease: WriterLease, workspace: Path) -> None:
        """只延迟目标线程的实际 lease 方法，随后仍调用原函数。参数为 lease/根；无返回；错误传播。"""
        if threading.current_thread().name == "S4b-delayed-recovery":
            reached.set()
            assert proceed.wait(10)
        original(lease, workspace)

    def recover() -> None:
        """调用公开恢复并记录原始结果。无参数和返回；异常供主线程核对。"""
        try:
            completed.append(harness.batches.recover_orphan_batches())
        except BaseException as error:
            failures.append(error)

    monkeypatch.setattr(WriterLease, "_require_native_acquisition", delayed_acquisition)
    worker = threading.Thread(target=recover, name="S4b-delayed-recovery")
    worker.start()
    try:
        assert reached.wait(10) and core._native_recovery_running
        with pytest.raises(NativeHistoryError) as second:
            harness.batches.recover_orphan_batches()
        assert second.value.code is NativeHistoryErrorCode.CONFLICT
        with pytest.raises(NativeHistoryError) as begin:
            harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert begin.value.code is NativeHistoryErrorCode.CONFLICT
        assert not core._native_poisoned and core._active_batches == {}
    finally:
        proceed.set()
        worker.join(10)
    assert not worker.is_alive() and failures == [] and completed == [()]
    assert not core._native_recovery_running and not core._native_poisoned
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    harness.companies.upsert_company_meta(
        CompanyMeta(
            "company", "Integration company", _INTEGRATION_TICKER, "US", "integration-v1", "2026-10-23T00:00:00Z"
        )
    )
    harness.batches.commit_batch(token)
    _integration_assert_done(harness, token, 0)


@pytest.mark.parametrize("close_after_effect", [False, True])
@pytest.mark.parametrize("failure_kind", ["ordinary", "keyboard", "system", "generator", "cancel"])
def test_s4b_candidate_actual_input_close_unknown_blocks_commit(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
    close_after_effect: bool,
    failure_kind: str,
) -> None:
    """第二次真实本地 body FD 的关闭未知强持 core。参数为仓储/故障模式/控制类型；原异常传播。"""
    harness = native_repository_integration
    token = harness.batches.begin_batch(_INTEGRATION_TICKER)
    handle = _integration_stage_source(harness)
    target = harness.operation(token).targets[0]
    body = harness.history_root / "operations" / token.token_id / f"{target.target_id}.body"
    identity = (body.stat().st_dev, body.stat().st_ino)
    core = harness.batches._repository_set.core
    original_close = os.close
    failure: BaseException = {
        "ordinary": OSError("candidate actual input close uncertainty"),
        "keyboard": KeyboardInterrupt(),
        "system": SystemExit(19),
        "generator": GeneratorExit(),
        "cancel": asyncio.CancelledError(),
    }[failure_kind]
    attempted: list[int] = []

    def close(descriptor: int) -> None:
        """只在第二次真实 body FD 关闭点注入。参数为 FD；无返回；原异常传播。"""
        info = os.fstat(descriptor)
        if core._native_fs_owner is not None and (info.st_dev, info.st_ino) == identity and not attempted:
            attempted.append(descriptor)
            if close_after_effect:
                original_close(descriptor)
            raise failure
        original_close(descriptor)

    with monkeypatch.context() as local:
        local.setattr(os, "close", close)
        with pytest.raises(type(failure)) as caught:
            with harness.blobs.open_batch_candidate_reader(token) as candidates:
                candidates.get_source(handle, _INTEGRATION_FILE).open()
    try:
        assert caught.value is failure and len(attempted) == 1
        owner = core._native_fs_owner
        assert owner is not None and owner.blocked and core._native_poisoned
        assert any(slot.descriptor == attempted[0] and slot.attempted and not slot.closed for slot in owner._slots)
        if close_after_effect:
            with pytest.raises(OSError):
                os.fstat(attempted[0])
        else:
            info = os.fstat(attempted[0])
            assert (info.st_dev, info.st_ino) == identity
        before = len(harness.native.copy_calls), len(harness.native.get_calls)
        with pytest.raises(NativeHistoryError):
            harness.batches.commit_batch(token)
        assert before == (len(harness.native.copy_calls), len(harness.native.get_calls)) == (0, 0)
        assert harness.operation(token).targets[0].target_state is NativeTargetState.STAGED
    finally:
        if attempted and not close_after_effect:
            original_close(attempted[0])


@pytest.mark.parametrize("fail_portfolio_sync", [False, True])
def test_s4b_fresh_recovery_durably_syncs_both_installed_rename_parents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail_portfolio_sync: bool,
) -> None:
    """真实子进程安装 rename 后退出，新 OS 恢复同步两侧 parent 才准 MC。"""
    workspace = tmp_path / "crashed-workspace"
    snapshot = tmp_path / "crashed-backend.json"
    process = subprocess.run(
        [sys.executable, "-c", _INTEGRATION_FS_EXIT_SCRIPT, __file__, str(workspace), str(snapshot), "after_install"],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (process.stdout, process.stderr)
    backend = _integration_load_crashed_backend(snapshot)
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    parent_paths = {
        "batch": workspace / ".dayu" / "repo_batches" / backend.operation_id,
        "portfolio": workspace / "portfolio",
    }
    parents = {name: (path.stat().st_dev, path.stat().st_ino) for name, path in parent_paths.items()}
    seen: list[str] = []
    original_sync = os.fsync
    failure = OSError("installed target parent fsync before effect")

    def sync(descriptor: int) -> None:
        """按真实目录 FD 身份观测及注入。参数为实际 FD；无返回；原异常传播。"""
        info = os.fstat(descriptor)
        if stat.S_ISDIR(info.st_mode):
            for name, identity in parents.items():
                if (info.st_dev, info.st_ino) == identity:
                    seen.append(name)
                    if name == "portfolio" and fail_portfolio_sync:
                        raise failure
        original_sync(descriptor)

    try:
        with monkeypatch.context() as local:
            local.setattr(os, "fsync", sync)
            if fail_portfolio_sync:
                with pytest.raises(OSError) as caught:
                    harness.batches.recover_orphan_batches()
                assert caught.value is failure
            else:
                actions = harness.batches.recover_orphan_batches()
                assert any(backend.operation_id in action for action in actions)
        operation = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
            backend.operation_id
        )
        assert seen.count("batch") >= 1 and seen.count("portfolio") >= 1
        if fail_portfolio_sync:
            assert operation.state is NativeOperationState.OPEN
            backup = workspace / ".dayu" / "repo_backups" / f"{_INTEGRATION_TICKER}.bak.{backend.operation_id}"
            assert parent_paths["batch"].exists() and backup.exists()
            assert harness.batches._repository_set.core._native_poisoned
        else:
            assert operation.state is NativeOperationState.DONE
    finally:
        harness.lease.release()
        harness.store.close()


def _integration_backup_rename_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: str
) -> tuple[_IntegrationHarness, _IntegrationCrashedBackend]:
    """备份 rename 后真实退出并交付新 OS writer。参数为根/补丁/退出窗；返回仓储和 backend；失败抛断言。"""
    workspace = tmp_path / "crashed-workspace"
    snapshot = tmp_path / "crashed-backend.json"
    process = subprocess.run(
        [sys.executable, "-c", _INTEGRATION_FS_EXIT_SCRIPT, __file__, str(workspace), str(snapshot), window],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert process.returncode == _INTEGRATION_CHILD_EXIT, (process.stdout, process.stderr)
    backend = _integration_load_crashed_backend(snapshot)
    harness = _integration_open_new_os_writer(workspace, backend, monkeypatch)
    assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
    return harness, backend


@pytest.mark.parametrize("window", ["after_backup", "before_install"])
def test_s4b_fresh_recovery_confirms_both_backup_rename_parents_before_install_and_mc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: str
) -> None:
    """真实退出后按目录 inode 证明两侧同步及关闭先于安装/MC。参数为根/补丁/退出窗；无返回；错误传播。"""
    harness, backend = _integration_backup_rename_exit(tmp_path, monkeypatch, window)
    workspace = harness.workspace
    parents = {
        name: (path.stat().st_dev, path.stat().st_ino)
        for name, path in {
            "portfolio": workspace / "portfolio",
            "backups": workspace / ".dayu" / "repo_backups",
        }.items()
    }
    events: list[str] = []
    synchronized: dict[int, str] = {}
    backup_owners: list[native_history_module._NativeFsOwner] = []
    original_sync, original_close, original_rename = os.fsync, os.close, os.rename
    original_mc = NativeHistoryJournalStore._mark_recovered_metadata_committed

    def sync(descriptor: int) -> None:
        """记录真实目录成功同步。参数为 FD；无返回；真实错误传播。"""
        info = os.fstat(descriptor)
        original_sync(descriptor)
        for name, identity in parents.items():
            if stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == identity:
                synchronized[descriptor] = name
                events.append(f"sync:{name}")
                if "install" not in events:
                    owner = harness.batches._repository_set.core._native_fs_owner
                    assert owner is not None
                    if all(prior is not owner for prior in backup_owners):
                        backup_owners.append(owner)

    def close(descriptor: int) -> None:
        """仅记录已同步 FD 的成功关闭。参数为 FD；无返回；真实错误传播。"""
        original_close(descriptor)
        name = synchronized.pop(descriptor, None)
        if name is not None:
            events.append(f"close:{name}")

    def rename(
        source: str | Path,
        destination: str | Path,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
    ) -> None:
        """真实安装前核原备份 rename 的两个 parent。参数为路径和锚 FD；无返回；错误传播。"""
        assert str(destination) != f"{_INTEGRATION_TICKER}.bak.{backend.operation_id}"
        if str(source) == str(destination) == _INTEGRATION_TICKER:
            assert len(backup_owners) == 1 and backup_owners[0].clean
            assert all(slot.closed for slot in backup_owners[0]._slots)
            assert all(f"close:{name}" in events for name in parents)
            assert events.index("sync:portfolio") < events.index("close:portfolio")
            assert events.index("sync:backups") < events.index("close:backups")
            assert src_dir_fd is not None and dst_dir_fd is not None
            info = os.fstat(dst_dir_fd)
            assert (info.st_dev, info.st_ino) == parents["portfolio"]
            assert harness.batches._repository_set.core._native_fs_owner is not None
            events.append("install")
        original_rename(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    def mc(journal: NativeHistoryJournalStore, operation: NativeHistoryOperationV1) -> NativeHistoryOperationV1:
        """保持真实 MC 验证入口并记录顺序。参数为 journal/op；返回真实结果；错误传播。"""
        assert "install" in events
        assert events.index("close:portfolio") < events.index("install")
        assert events.index("close:backups") < events.index("install")
        events.append("mc")
        return original_mc(journal, operation)

    try:
        with monkeypatch.context() as local:
            local.setattr(os, "fsync", sync)
            local.setattr(os, "close", close)
            local.setattr(os, "rename", rename)
            local.setattr(NativeHistoryJournalStore, "_mark_recovered_metadata_committed", mc)
            actions = harness.batches.recover_orphan_batches()
        assert any(backend.operation_id in action for action in actions)
        operation = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
            backend.operation_id
        )
        assert operation.state is NativeOperationState.DONE
        assert events.count("install") == events.count("mc") == 1
        assert not backend.native.copy_calls and not backend.native.get_calls and not backend.native.put_calls
    finally:
        harness.lease.release()
        harness.store.close()


@pytest.mark.parametrize("window", ["after_backup", "before_install"])
@pytest.mark.parametrize("parent", ["portfolio", "backups"])
@pytest.mark.parametrize("action", ["sync", "close"])
@pytest.mark.parametrize("after_effect", [False, True])
@pytest.mark.parametrize("kind", ["ordinary", "cancel", "keyboard", "system", "generator"])
def test_s4b_backup_rename_parent_sync_or_close_unknown_retains_evidence_and_blocks_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    window: str,
    parent: str,
    action: str,
    after_effect: bool,
    kind: str,
) -> None:
    """两侧 parent 同步/关闭前后故障阻安装与 MC。参数为根/补丁/退出窗/父目录/动作/效果/异常；无返回；原错误传播。"""
    harness, backend = _integration_backup_rename_exit(tmp_path, monkeypatch, window)
    workspace = harness.workspace
    parent_path = workspace / "portfolio" if parent == "portfolio" else workspace / ".dayu" / "repo_backups"
    info = parent_path.stat()
    parent_identity = info.st_dev, info.st_ino
    operation_root = harness.history_root / "operations" / backend.operation_id
    batch_root = workspace / ".dayu" / "repo_batches" / backend.operation_id
    backup = workspace / ".dayu" / "repo_backups" / f"{_INTEGRATION_TICKER}.bak.{backend.operation_id}"
    fs_journal = batch_root / "transaction.json"
    operation = NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
        backend.operation_id
    )
    assert operation.state is NativeOperationState.OPEN and operation.after_manifest is not None
    saved_evidence = {
        path: path.read_bytes()
        for root in (operation_root, batch_root, backup)
        for path in root.rglob("*")
        if path.is_file()
    }
    assert fs_journal in saved_evidence
    phase: JsonValue = json.loads(saved_evidence[fs_journal])
    assert isinstance(phase, dict)
    assert phase["phase"] == ("started" if window == "after_backup" else "backed_up_target")
    failure = {
        "ordinary": OSError("backup rename parent uncertainty"),
        "cancel": asyncio.CancelledError(),
        "keyboard": KeyboardInterrupt(),
        "system": SystemExit(),
        "generator": GeneratorExit(),
    }[kind]
    synchronized: set[int] = set()
    attempted: list[int] = []
    installed: list[str] = []
    committed: list[str] = []
    original_sync, original_close, original_rename = os.fsync, os.close, os.rename
    original_mc = NativeHistoryJournalStore._mark_recovered_metadata_committed

    def sync(descriptor: int) -> None:
        """按 inode 精确选择原 rename parent。参数为 FD；无返回；在指定效果窗抛原错误。"""
        actual = os.fstat(descriptor)
        selected = stat.S_ISDIR(actual.st_mode) and (actual.st_dev, actual.st_ino) == parent_identity
        if selected and action == "sync" and not attempted:
            attempted.append(descriptor)
            if after_effect:
                original_sync(descriptor)
            raise failure
        original_sync(descriptor)
        if selected:
            synchronized.add(descriptor)

    def close(descriptor: int) -> None:
        """仅注入本次已同步的 parent FD 关闭。参数为 FD；无返回；前后效果均保留未知。"""
        if descriptor in synchronized:
            synchronized.remove(descriptor)
            if action == "close" and not attempted:
                attempted.append(descriptor)
                if after_effect:
                    original_close(descriptor)
                raise failure
        original_close(descriptor)

    def rename(
        source: str | Path,
        destination: str | Path,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
    ) -> None:
        """观测实际安装而不替代 rename。参数为路径和锚 FD；无返回；真实错误传播。"""
        if str(source) == str(destination) == _INTEGRATION_TICKER:
            installed.append(backend.operation_id)
        original_rename(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    def mc(journal: NativeHistoryJournalStore, current: NativeHistoryOperationV1) -> NativeHistoryOperationV1:
        """观测实际 MC 而不替代验证。参数为 journal/op；返回真实结果；错误传播。"""
        committed.append(current.operation_id)
        return original_mc(journal, current)

    try:
        with monkeypatch.context() as local:
            local.setattr(os, "fsync", sync)
            local.setattr(os, "close", close)
            local.setattr(os, "rename", rename)
            local.setattr(NativeHistoryJournalStore, "_mark_recovered_metadata_committed", mc)
            with pytest.raises(type(failure)) as caught:
                harness.batches.recover_orphan_batches()
            assert caught.value is failure
        assert len(attempted) == 1 and not installed and not committed
        assert not (workspace / "portfolio" / _INTEGRATION_TICKER).exists()
        assert operation_root.is_dir() and batch_root.is_dir() and backup.is_dir()
        assert all(path.read_bytes() == raw for path, raw in saved_evidence.items())
        assert (
            NativeHistoryJournalStore(workspace, backend.policy, create_directories=False).read_operation(
                backend.operation_id
            )
            == operation
        )
        core = harness.batches._repository_set.core
        assert (
            core._native_poisoned and core._native_admission is native_history_module._NativeRecoveryAdmission.BLOCKED
        )
        owner = core._native_fs_owner
        assert owner is not None and owner.blocked and not owner.clean
        assert core._native_recovery_owner is not None and not core._batch_recovery_completed
        if action == "close":
            assert any(slot.descriptor == attempted[0] and slot.attempted and not slot.closed for slot in owner._slots)
            if after_effect:
                with pytest.raises(OSError):
                    os.fstat(attempted[0])
            else:
                actual = os.fstat(attempted[0])
                assert (actual.st_dev, actual.st_ino) == parent_identity
        assert not backend.native.copy_calls and not backend.native.get_calls and not backend.native.put_calls
        with pytest.raises(NativeHistoryError):
            harness.batches.recover_orphan_batches()
        with pytest.raises(NativeHistoryError):
            harness.batches.begin_batch(_INTEGRATION_TICKER)
        assert all(path.read_bytes() == raw for path, raw in saved_evidence.items())
    finally:
        if action == "close" and attempted and not after_effect:
            original_close(attempted[0])
        harness.lease.release()
        harness.store.close()
