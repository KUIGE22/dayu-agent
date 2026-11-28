"""用独立线格式和实际暂存库验证两条宿主只读投影。"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns
from typing import Literal, cast

import pytest

from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host import host_store_v3_quiescence as quiescence
from dayu.host.host_store import LegacyHostStoreAdmissionError, create_host_store_connection
from dayu.host.host_store_schema import initialize_host_store_v3_staging, verify_host_store_v3_seed
from dayu.host.host_store_schema_fence import (
    HostStoreSchemaFenceMode,
    _bootstrap_host_store_schema_generation_fence,
    acquire_host_store_schema_generation_fence,
)
from dayu.packaging.host_store_v3 import runtime_broker_handlers as handlers
from dayu.workspace_paths import build_host_store_default_path

pytestmark = pytest.mark.unit

_COLUMNS = (
    "singleton_id", "writer_epoch", "boot_id", "last_committed_utc_us", "last_clock_monotonic_us",
    "last_transaction_sha256", "activation_manifest_sha256", "transform_bitmap", "defining_receipt_segment_id",
    "defining_receipt_ordinal", "defining_receipt_sha256", "active_segment_id", "active_segment_first_receipt_ordinal",
    "active_segment_receipt_count", "active_segment_canonical_byte_count", "active_segment_archive_index_byte_count",
    "receipt_chain_head_sha256", "receipt_archive_root_sha256", "receipt_rotation_state",
)
_OPERATIONS = tuple("""
SCHEMA_VERIFY_V3
WRITER_STATE_READ_V1
RUN_READ_V1
RUN_LIST_V1
SESSION_READ_V1
SESSION_LIST_V1
SESSION_CLEAR_INTENT_READ_V1
SESSION_CLEAR_RECOVERY_CANDIDATES_V1
CONCURRENCY_READ_V1
PENDING_TURN_READ_V1
PENDING_TURN_LIST_V1
REPLY_OUTBOX_READ_V1
REPLY_OUTBOX_LIST_V1
OUTCOME_ESCROW_READ_V1
OUTCOME_RECOVERY_CANDIDATES_V1
RUN_CREATE_V1
RUN_TRANSITION_V1
RUN_CANCEL_REQUEST_V1
SESSION_UPSERT_V1
SESSION_DELETE_V1
SESSION_CLEAR_INTENT_BEGIN_V1
SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1
SESSION_CLEAR_INTENT_ADVANCE_V1
SESSION_CLEAR_INTENT_RECOVER_V1
SESSION_CLEAR_FAIL_RECOVERABLE_V1
SESSION_CLEAR_REPAIR_RESUME_V1
SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1
SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1
CONCURRENCY_ACQUIRE_V1
CONCURRENCY_RELEASE_V1
PENDING_TURN_UPSERT_V1
PENDING_TURN_DELETE_V1
REPLY_OUTBOX_APPEND_V1
REPLY_OUTBOX_TRANSITION_V1
OUTCOME_RUNTIME_SLOT_RESERVE_V1
OUTCOME_PROVIDER_RECEIPT_APPEND_V1
OUTCOME_ESCROW_TRANSITION_V1
OUTCOME_RECOVERY_LEASE_ACQUIRE_V1
OUTCOME_RETENTION_PURGE_V1
ADMIN_INITIALIZE_OR_VERIFY_V3
ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1
ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1
INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1
INTERNAL_FINALIZE_RECEIPT_SEGMENT_ROTATION_V1
""".split())
_SQLITE_CATALOG_SHA256 = bytes.fromhex("b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626")
_REQUEST_ERROR = "^INVALID_REQUEST$"
_DRIFT_ERROR = "^SCHEMA_DRIFT$"
_SCHEMA_REQUEST = b"\xa1\x00\x03"
_WRITER_REQUEST = b"\xa1\x00\x01"
_SCHEMA_RESPONSE = b"\xa3\x00\x03\x01\x03\x02\x58\x20" + _SQLITE_CATALOG_SHA256
_I64_MAX = (1 << 63) - 1
_UTC_MAX = 253_402_300_799_999_999
_ARCHIVE_BYTES_MAX = 1 << 30
_ZERO_HASH = bytes(32)
_ZERO_BOOT = bytes(16)
_TEN_SECONDS_NS = 10_000_000_000
_SQLITE_CHANGING_ACTIONS = (
    sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_CREATE_TABLE,
    sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH,
)

_WireScalar = int | str | bytes | None
_NativeScalar = _WireScalar | float


class _BytesSubclass(bytes):
    """提供合法字节内容但非精确 bytes 类型的负例。"""


class _IntSubclass(int):
    """提供合法数值但非精确 int 类型的负例。"""


_SEED: tuple[_WireScalar, ...] = (
    1, 0, _ZERO_BOOT, 0, 0, _ZERO_HASH, _ZERO_HASH, 0,
    None, None, None, 1, 1, 0, 0, 0, _ZERO_HASH, _ZERO_HASH, "OPEN",
)
_NONEMPTY: tuple[_WireScalar, ...] = (
    1, _I64_MAX, b"b" * 16, _UTC_MAX, _I64_MAX, b"t" * 32, b"m" * 32, 3,
    2, _I64_MAX, b"d" * 32, 2, _I64_MAX - 65_536 + 1, 65_536,
    _ARCHIVE_BYTES_MAX, _ARCHIVE_BYTES_MAX, b"h" * 32, b"r" * 32, "ROTATING",
)


def _head(major: int, n: int) -> bytes:
    """独立编码确定性 CBOR 的 major 和最短参数。

    Args:
        major: 原线格式的 CBOR 类型。
        n: 原整数或字段长度。
    Returns:
        独立规范头。
    Raises:
        AssertionError: 测试构造超过 uint64。
    """
    for marker, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if n < 24:
            return bytes((major * 32 + n,))
        if n < 256 ** width:
            return bytes((major * 32 + marker,)) + n.to_bytes(width, "big")
    raise AssertionError("fixture uint overflow")


def _scalar(value: _WireScalar) -> bytes:
    """由测试写入的普适证据编码有限线标量。

    Args:
        value: 完整 writer fixture 的单字段。
    Returns:
        原 unsigned、bytes、text 或 null 线表示。
    Raises:
        AssertionError: 夹具传入不可表示的整数。
    """
    if value is None:
        return b"\xf6"
    if isinstance(value, int):
        return _head(0, value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _head(3, len(raw)) + raw
    return _head(2, len(value)) + value


def _writer_wire(values: tuple[_WireScalar, ...]) -> bytes:
    """独立装配静态 WriterRecordV1 顺序和响应外框。

    Args:
        values: 精确的 19 个独立字段。
    Returns:
        规范 writer response CBOR。
    Raises:
        AssertionError: 字段数改变。
    """
    assert len(values) == 19 == len(_COLUMNS)
    return b"\xa2\x00\x01\x01\xb3" + b"".join(bytes((i,)) + _scalar(value) for i, value in enumerate(values))


def _replace_column(
    values: tuple[_WireScalar, ...], index: int, replacement: _WireScalar,
) -> tuple[_WireScalar, ...]:
    """独立变异原字段所在位置而保持所有其他字段。

    Args:
        values: 原回执或物理行的按序测试标量。
        index: 变异列对应的精确 wire 键。
        replacement: 替换输入。
    Returns:
        含合成故障的候选标量。
    Raises:
        AssertionError: 变异列未落在明确范围。
    """
    assert 0 <= index < len(values)
    return (*values[:index], replacement, *values[index + 1:])


def test_operation_ids_are_closed_and_eleven_reads_are_compiled() -> None:
    """独立核对固定全目录、已编译成员和剩余操作的准确顺序。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一目录成员缺失、重复、额外或重排。
    """
    compiled = (
        "SCHEMA_VERIFY_V3", "WRITER_STATE_READ_V1", "RUN_READ_V1", "RUN_LIST_V1",
        "SESSION_READ_V1", "SESSION_LIST_V1", "CONCURRENCY_READ_V1", "PENDING_TURN_READ_V1",
        "PENDING_TURN_LIST_V1", "REPLY_OUTBOX_READ_V1", "REPLY_OUTBOX_LIST_V1",
    )
    wanted = contract.HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1
    assert type(wanted) is tuple and len(wanted) == len(set(wanted)) == 44
    assert wanted == _OPERATIONS
    assert contract._COMPILED_READ_IDS == compiled
    assert tuple(name for name in _OPERATIONS if name in compiled) == compiled
    missing = contract.missing_host_store_v3_operation_ids_v1()
    assert len(missing) == 33
    assert missing == tuple(name for name in _OPERATIONS if name not in compiled)
    assert tuple(filter(lambda symbol: symbol.startswith("RUN_"), wanted[:15])) == _OPERATIONS[2:4]


def test_read_request_and_schema_response_canonical_bytes() -> None:
    """独立固定两种三字节请求与实际 schema 响应。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: wire 稳定值、类型或目录摘要漂移。
    """
    schema = contract.HostStoreSchemaVerifyRequestV3()
    writer = contract.HostStoreWriterStateReadRequestV1()
    assert contract.encode_host_store_schema_verify_request_v3(schema) == _SCHEMA_REQUEST
    assert contract.encode_host_store_writer_state_read_request_v1(writer) == _WRITER_REQUEST
    assert contract.decode_host_store_schema_verify_request_v3(_SCHEMA_REQUEST) == schema
    assert contract.decode_host_store_writer_state_read_request_v1(_WRITER_REQUEST) == writer
    response = contract.HostStoreSchemaVerifyResponseV3(sqlite_user_version=3, catalog_sha256=_SQLITE_CATALOG_SHA256)
    assert contract.encode_host_store_schema_verify_response_v3(response) == _SCHEMA_RESPONSE
    assert contract.decode_host_store_schema_verify_response_v3(_SCHEMA_RESPONSE) == response


@pytest.mark.parametrize("raw", (
    b"", b"\xa1\x00", b"\xa1\x00\x03\x00", b"\xa1\x00\x18\x03", b"\xa1\x18\x00\x03",
    b"\xb8\x01\x00\x03", b"\xbf\x00\x03\xff", b"\xa2\x00\x03\x00\x03", b"\xa1\x01\x03",
    b"\xa1\x00\x02", b"\xa1\x00\xf5", b"\xa1\x00\xf9\x42\x00", b"\xa1\x00\x61\x33",
    _BytesSubclass(_SCHEMA_REQUEST), _BytesSubclass(_WRITER_REQUEST),
))
def test_request_rejects_noncanonical_or_wrong_discriminator(raw: bytes) -> None:
    """错误格式与非 bytes 输入在 SQLite 之前按固定分类拒绝。

    Args:
        raw: 独立最短编码变体或类型负例。
    Returns:
        无。
    Raises:
        AssertionError: 其中任一请求 decoder 接纳错误。
    """
    for decode in (contract.decode_host_store_schema_verify_request_v3, contract.decode_host_store_writer_state_read_request_v1):
        with pytest.raises(contract.HostStoreOperationReadError, match=_REQUEST_ERROR):
            decode(raw)


def test_read_requests_cannot_cross_op_in_code_or_wire() -> None:
    """同宽线长度不能混作另一项操作，typed encode 同样拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 跨操作请求被接收。
    """
    for decode, other in (
        (contract.decode_host_store_schema_verify_request_v3, _WRITER_REQUEST),
        (contract.decode_host_store_writer_state_read_request_v1, _SCHEMA_REQUEST),
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match=_REQUEST_ERROR):
            decode(other)
    with pytest.raises(contract.HostStoreOperationReadError, match=_REQUEST_ERROR):
        contract.encode_host_store_schema_verify_request_v3(cast(
            contract.HostStoreSchemaVerifyRequestV3, contract.HostStoreWriterStateReadRequestV1(),
        ))
    with pytest.raises(contract.HostStoreOperationReadError, match=_REQUEST_ERROR):
        contract.encode_host_store_writer_state_read_request_v1(cast(
            contract.HostStoreWriterStateReadRequestV1, contract.HostStoreSchemaVerifyRequestV3(),
        ))


def test_writer_wire_retains_all_19_fields_and_large_native_limits() -> None:
    """对照独立记录逐一核验零种子及带定义回执的非零边界值。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: writer payload 任一物理字段或规范字节不同。
    """
    for values in (_SEED, _NONEMPTY):
        independent = _writer_wire(values)
        observed = contract.decode_host_store_writer_state_read_response_v1(independent)
        record = observed.writer
        assert (
            record.singleton_id, record.writer_epoch, record.boot_id, record.last_committed_utc_us,
            record.last_clock_monotonic_us, record.last_transaction_sha256, record.activation_manifest_sha256,
            record.transform_bitmap, record.defining_receipt_segment_id, record.defining_receipt_ordinal,
            record.defining_receipt_sha256, record.active_segment_id, record.active_segment_first_receipt_ordinal,
            record.active_segment_receipt_count, record.active_segment_canonical_byte_count,
            record.active_segment_archive_index_byte_count, record.receipt_chain_head_sha256,
            record.receipt_archive_root_sha256, record.receipt_rotation_state,
        ) == values
        assert contract.encode_host_store_writer_state_read_response_v1(observed) == independent


@pytest.mark.parametrize(("index", "bad"), (
    (0, 2), (1, "1"), (2, b"b" * 15), (3, _UTC_MAX + 1), (4, _I64_MAX + 1), (5, b"t" * 31),
    (6, _ZERO_HASH), (7, 4), (8, None), (9, _I64_MAX + 1), (10, "digest"),
    (11, 0), (12, _I64_MAX - 65_536), (13, 65_537), (14, _ARCHIVE_BYTES_MAX + 1),
    (15, 1), (16, b"h" * 33), (17, "archive"), (18, "open"),
))
def test_each_writer_wire_field_is_strict(index: int, bad: _WireScalar) -> None:
    """每个物理字段的第一个非法值都必须拒绝。

    Args:
        index: WriterRecordV1 的准确 wire 键。
        bad: 该字段超界、类型错或与行其它证据不合的值。
    Returns:
        无。
    Raises:
        AssertionError: 非法字段通过。
    """
    with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
        contract.decode_host_store_writer_state_read_response_v1(_writer_wire(_replace_column(_NONEMPTY, index, bad)))


@pytest.mark.parametrize(("index", "bad"), (
    (2, b"z" * 16), (3, 1), (4, 1), (5, b"z" * 32), (6, b"z" * 32), (7, 1),
    (8, 1), (9, 1), (10, b"z" * 32), (11, 2), (12, 2), (13, 1), (14, 1), (15, 1),
    (16, b"z" * 32), (17, b"z" * 32), (18, "ROTATING"),
))
def test_epoch_zero_is_exact_old_seed(index: int, bad: _WireScalar) -> None:
    """任何 epoch0 历史字段只能与完整冻结 seed 相同。

    Args:
        index: 独立选择的物理键。
        bad: 形状相容却不是种子的单字段变化。
    Returns:
        无。
    Raises:
        AssertionError: 允许接收部分或新定义的 seed。
    """
    with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
        contract.decode_host_store_writer_state_read_response_v1(_writer_wire(_replace_column(_SEED, index, bad)))


def test_response_rejects_cross_op_and_noncanonical_maps_without_coercing() -> None:
    """严格核对响应不同外框、缺重乱键、类型和长度上界。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 与精确 map 合同不一致的响应仍可读。
    """
    writer_wire = _writer_wire(_SEED)
    schema_invalid = (
        writer_wire, _SCHEMA_RESPONSE[:-1], _SCHEMA_RESPONSE + b"\x00", _SCHEMA_RESPONSE[1:],
        _SCHEMA_RESPONSE[:1] + b"\x18\x00" + _SCHEMA_RESPONSE[2:],
        b"\xa3\x00\x03\x01\x01" + _SCHEMA_RESPONSE[5:],
        b"\xa3\x00\x03\x01\x03\x02\x58\x1f" + _SQLITE_CATALOG_SHA256[:-1],
        _BytesSubclass(_SCHEMA_RESPONSE), bytes(513),
    )
    for invalid in schema_invalid:
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            contract.decode_host_store_schema_verify_response_v3(invalid)
    assert writer_wire[:9] == b"\xa2\x00\x01\x01\xb3\x00\x01\x01\x00"
    writer_invalid = (
        _SCHEMA_RESPONSE, writer_wire + b"\x00", writer_wire[:-1], writer_wire[:4] + b"\xb2" + writer_wire[5:],
        writer_wire[:5] + b"\x01\x00\x00\x01" + writer_wire[9:], writer_wire[:7] + b"\x00" + writer_wire[8:],
        writer_wire[:6] + b"\xf5" + writer_wire[7:], writer_wire[:6] + b"\xf9\x3c\x00" + writer_wire[7:],
        writer_wire[:5] + b"\x18\x00" + writer_wire[6:], writer_wire[:6] + b"\x18\x01" + writer_wire[7:],
        writer_wire[:4] + b"\xbf" + writer_wire[5:] + b"\xff",
        writer_wire[:-1] + b"\xff", writer_wire[:-5] + b"\x78\x04OPEN",
        _BytesSubclass(writer_wire), bytes(513),
    )
    for invalid in writer_invalid:
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            contract.decode_host_store_writer_state_read_response_v1(invalid)


def test_response_encode_rejects_nonexact_values_and_unsafe_nominal_types() -> None:
    """用确实同值的子类、bool 和坏 native 摘要检验编码反方向。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 编码阶段隐式化简非法标量。
    """
    for version, digest in (
        (True, _SQLITE_CATALOG_SHA256), (_IntSubclass(3), _SQLITE_CATALOG_SHA256),
        (3, _BytesSubclass(_SQLITE_CATALOG_SHA256)), (3, b"x" * 31),
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            contract.encode_host_store_schema_verify_response_v3(
                contract.HostStoreSchemaVerifyResponseV3(sqlite_user_version=cast(Literal[3], version), catalog_sha256=digest),
            )
    with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
        contract.encode_host_store_writer_state_read_response_v1(cast(
            contract.HostStoreWriterStateReadResponseV1, contract.HostStoreSchemaVerifyResponseV3(sqlite_user_version=3, catalog_sha256=_SQLITE_CATALOG_SHA256),
        ))


@dataclass(slots=True)
class _SQLiteAuthorization:
    """SQLite C authorizer 记录和拒绝有限的实际连接访问。"""

    reads: set[tuple[str | None, str | None, str | None]] = field(default_factory=set)
    pragmas: set[str | None] = field(default_factory=set)
    changed: set[int] = field(default_factory=set)
    deny_reads: bool = False

    def __call__(
        self, action: int, arg1: str | None, arg2: str | None, schema: str | None, source: str | None,
    ) -> int:
        """从实际 statement 编译收集表/列和读写方向。

        Args:
            action: SQLite C authorizer 的字面动作码。
            arg1: 表名或 pragma 名。
            arg2: 列或选项。
            schema: 原 SQLite schema 名。
            source: 触发器来源，正常两条投影无。
        Returns:
            实际引擎执行的 SQLITE_OK 或 SQLITE_DENY。
        Raises:
            AssertionError: 查询进入了附加触发器/视图。
        """
        assert source is None
        if action in _SQLITE_CHANGING_ACTIONS:
            self.changed.add(action)
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_PRAGMA:
            self.pragmas.add(arg1)
            if arg2 is not None:
                self.changed.add(action)
                return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            self.reads.add((schema, arg1, arg2))
            if self.deny_reads:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK


@pytest.fixture(scope="module")
def staged_scope() -> Iterator[tuple[Path, Path, quiescence.HostStoreMaintenanceScopeV1]]:
    """建立完全独立的 F0 目录、已发布围栏和原 V3 空暂存文件。

    Args:
        无。
    Yields:
        workspace、实际数据库位置和建立后的原维护范围。
    Raises:
        OSError 或 sqlite3.Error: 原生暂存布局创建失败。
    """
    authority = quiescence.establish_host_store_private_creation_umask_authority_v1()
    try:
        with TemporaryDirectory(prefix=".dayu-operation-reads-", dir=Path.home().resolve()) as directory:
            workspace = Path(directory)
            db = build_host_store_default_path(workspace)
            db.parent.mkdir(parents=True, mode=0o700)
            absent = quiescence.resolve_host_store_maintenance_scope(
                str(db), filesystem_limits=quiescence.HOST_STORE_FILESYSTEM_LIMITS_V1,
            )
            with _bootstrap_host_store_schema_generation_fence(
                str(workspace), scope=absent, deadline_monotonic_ns=monotonic_ns() + _TEN_SECONDS_NS,
                private_creation_umask_authority=authority,
            ):
                with closing(sqlite3.connect(db)) as connection:
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute("BEGIN IMMEDIATE")
                    initialize_host_store_v3_staging(connection)
                    connection.commit()
            yield workspace, db, quiescence.resolve_host_store_maintenance_scope(
                str(db), filesystem_limits=quiescence.HOST_STORE_FILESYSTEM_LIMITS_V1,
            )
    finally:
        os.umask(authority.old_umask_audit)
        quiescence._HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1 = None


def _snapshot(db: Path) -> tuple[tuple[str, ...], str]:
    """用独立只读连接比对整个合成结构、现有行及数据库页。

    Args:
        db: 夹具独占且完整提交的真实暂存 SQLite 文件。
    Returns:
        快照里的全部 SQL 内容与文件 SHA-256。
    Raises:
        sqlite3.Error: SQLite 未能开启只读事务。
    """
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        verify_host_store_v3_seed(connection)
        sql = tuple(connection.iterdump())
        connection.rollback()
    return sql, sha256(db.read_bytes()).hexdigest()


def test_native_empty_stage_reads_preserve_catalog_rows_receipts_and_pages(
    staged_scope: tuple[Path, Path, quiescence.HostStoreMaintenanceScopeV1],
) -> None:
    """在真共享围栏、真 mode=ro 和同一 SQLite 快照验证两个读集。

    Args:
        staged_scope: 真实原暂存文件及当前代际证明。
    Returns:
        无。
    Raises:
        AssertionError: 读集、目录响应、writer 投影或任一持久值改变。
    """
    workspace, db, scope = staged_scope
    before = _snapshot(db)
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=HostStoreSchemaFenceMode.SHARED, deadline_monotonic_ns=monotonic_ns() + _TEN_SECONDS_NS,
    ) as fence:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, cached_statements=0)) as connection:
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            schema_reads = _SQLiteAuthorization()
            connection.set_authorizer(schema_reads)
            schema = handlers._verify_schema_v3(connection, contract.decode_host_store_schema_verify_request_v3(_SCHEMA_REQUEST))
            assert contract.encode_host_store_schema_verify_response_v3(schema) == _SCHEMA_RESPONSE
            assert schema_reads.pragmas == {"query_only", "user_version"}
            assert {(table, column) for namespace, table, column in schema_reads.reads if namespace == "main"} == {
                ("sqlite_master", "type"), ("sqlite_master", "name"), ("sqlite_master", "tbl_name"),
                ("sqlite_master", "sql"),
            }
            assert not schema_reads.changed
            assert {item[0] for item in schema_reads.reads} == {"main"}

            writer_reads = _SQLiteAuthorization()
            connection.set_authorizer(writer_reads)
            writer = handlers._read_writer_state_v1(connection, contract.decode_host_store_writer_state_read_request_v1(_WRITER_REQUEST))
            assert contract.encode_host_store_writer_state_read_response_v1(writer) == _writer_wire(_SEED)
            assert writer_reads.pragmas == {"query_only"}
            assert writer_reads.reads == {("main", "host_store_writer_state", column) for column in _COLUMNS}
            assert not writer_reads.changed and connection.in_transaction
            connection.set_authorizer(None)
            assert connection.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
            assert connection.execute("SELECT count(*) FROM main.host_store_receipt_segments").fetchone() == (0,)
            connection.rollback()
            fence.recheck()
    assert _snapshot(db) == before


@pytest.mark.parametrize("change", ("version", "catalog"))
def test_native_schema_rejects_actual_catalog_or_header_drift(tmp_path: Path, change: str) -> None:
    """实际结构须由原校验器读取，任一 header 或目录漂移拒绝。

    Args:
        tmp_path: 合成测试专用的空目录。
        change: 仅变更原 SQLite user_version 或添加目录对象。
    Returns:
        无。
    Raises:
        AssertionError: 真实 SQLite 目录错误未映射为 SCHEMA_DRIFT。
    """
    db = tmp_path / "synthetic-host.sqlite"
    with closing(sqlite3.connect(db)) as writer:
        writer.execute("PRAGMA foreign_keys = ON")
        writer.execute("BEGIN IMMEDIATE")
        initialize_host_store_v3_staging(writer)
        writer.commit()
        if change == "version":
            writer.execute("PRAGMA main.user_version = 4")
        else:
            writer.execute("CREATE TABLE main.synthetic_unexpected_catalog_table (id INTEGER PRIMARY KEY)")
        writer.commit()
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR) as rejected:
            handlers._verify_schema_v3(reader, contract.HostStoreSchemaVerifyRequestV3())
        assert rejected.value.code == "SCHEMA_DRIFT"
        reader.rollback()


def test_read_projections_do_not_open_handoff_or_take_a_writable_snapshot() -> None:
    """错误请求先拒绝，正确请求只能消费已建立只读事务。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 无事务或可写事务进入原投影。
    """
    schema = contract.HostStoreSchemaVerifyRequestV3()
    writer = contract.HostStoreWriterStateReadRequestV1()
    no_connection = sqlite3.connect(":memory:")
    no_connection.close()
    with pytest.raises(contract.HostStoreOperationReadError, match=_REQUEST_ERROR) as schema_rejected:
        handlers._verify_schema_v3(no_connection, cast(contract.HostStoreSchemaVerifyRequestV3, writer))
    with pytest.raises(contract.HostStoreOperationReadError, match=_REQUEST_ERROR) as writer_rejected:
        handlers._read_writer_state_v1(no_connection, cast(contract.HostStoreWriterStateReadRequestV1, schema))
    assert schema_rejected.value.code == writer_rejected.value.code == "INVALID_REQUEST"
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA query_only = ON")
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            handlers._verify_schema_v3(connection, schema)
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            handlers._read_writer_state_v1(connection, writer)
        connection.execute("PRAGMA query_only = OFF")
        connection.execute("BEGIN")
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            handlers._verify_schema_v3(connection, schema)
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            handlers._read_writer_state_v1(connection, writer)
        connection.rollback()


def test_native_legacy_entry_still_refuses_real_staged_v3(
    staged_scope: tuple[Path, Path, quiescence.HostStoreMaintenanceScopeV1],
) -> None:
    """原 HostStore 仍在真正空 V3 文件上拒绝旧入口。

    Args:
        staged_scope: 原 V3 暂存 SQLite 和围栏夹具。
    Returns:
        无。
    Raises:
        AssertionError: 旧入口意外准入或改变原数据库。
    """
    _, db, _ = staged_scope
    old = _snapshot(db)
    with pytest.raises(LegacyHostStoreAdmissionError, match="^HOST_STORE_WORKSPACE_OWNER_RUNTIME_BOUNDARY_INVALID$"):
        create_host_store_connection(db)
    assert _snapshot(db) == old


def _native_writer(values: tuple[_WireScalar, ...]) -> tuple[_NativeScalar, ...]:
    """恢复独立逻辑向量的 native SQLite 摘要 TEXT。

    Args:
        values: 独立定义的 wire 字段。
    Returns:
        对应原枚举、NULL 和逻辑时钟的 native 行。
    Raises:
        AssertionError: 日志摘要字段不再是独立 bstr。
    """
    digests = (5, 6, 10, 16, 17)
    return tuple(value.hex() if index in digests and isinstance(value, bytes) else value
                 for index, value in enumerate(values))


def _prepare_projection_probe(connection: sqlite3.Connection, rows: tuple[tuple[_NativeScalar, ...], ...]) -> None:
    """创建 deliberately off-catalog 的无 affinity 合成行并读冻结投影。

    Args:
        connection: 当前测试独占的内存 SQLite。
        rows: 行个数、字段类型与值均可独立注入。
    Returns:
        无。
    Raises:
        sqlite3.Error: 夹具构造或事务意外失败。
    """
    names = ", ".join(_COLUMNS)
    values = ", ".join("?" for _ in _COLUMNS)
    connection.execute("CREATE TABLE main.host_store_writer_state (" + names + ")")
    connection.executemany("INSERT INTO main.host_store_writer_state VALUES (" + values + ")", rows)
    connection.commit()
    connection.execute("PRAGMA query_only = ON")
    connection.execute("BEGIN")


def test_native_writer_reads_nonzero_shape_and_exact_selected_singleton() -> None:
    """完整非零观察值经 SQL 读回，原单例查询不读取无关 ID。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 原 SQLite 摘要字节或 exact WHERE 形状改变。
    """
    with closing(sqlite3.connect(":memory:")) as probe:
        physical = _native_writer(_NONEMPTY)
        _prepare_projection_probe(probe, (physical, (2, *physical[1:])))
        result = handlers._read_writer_state_v1(probe, contract.HostStoreWriterStateReadRequestV1())
        assert contract.encode_host_store_writer_state_read_response_v1(result) == _writer_wire(_NONEMPTY)
        probe.rollback()


@pytest.mark.parametrize("count", (0, 2, 3))
def test_native_writer_refuses_missing_or_duplicate_selected_rows(count: int) -> None:
    """即便假目录允许坏主键，缺行或多个 selected row 均失败。

    Args:
        count: 实际存在的 singleton_id=1 行数。
    Returns:
        无。
    Raises:
        AssertionError: 空行或重复行被错误用作独立 writer 状态。
    """
    with closing(sqlite3.connect(":memory:")) as probe:
        _prepare_projection_probe(probe, (_native_writer(_NONEMPTY),) * count)
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            handlers._read_writer_state_v1(probe, contract.HostStoreWriterStateReadRequestV1())
        probe.rollback()


@pytest.mark.parametrize(("index", "bad"), (
    (0, 1.0), (1, "1"), (2, "not a blob"), (3, -1), (4, 100.0), (5, b"b" * 32),
    (6, "A" * 64), (7, "3"), (8, 0), (9, None), (10, "x" * 64), (11, 0), (12, "1"),
    (13, 65_537), (14, 0), (15, 0), (16, "a" * 63), (17, "g" * 64), (18, b"ROTATING"),
))
def test_native_writer_refuses_each_drifted_physical_column(index: int, bad: _NativeScalar) -> None:
    """真正 SQLite storage class 转换前先拒绝十九列各自的篡改。

    Args:
        index: 被替换的实际 SQLite 列序。
        bad: 原生数据库可储存但业务合同不许可的值。
    Returns:
        无。
    Raises:
        AssertionError: 被更改的 SQLite 原始值绕过 strict projection。
    """
    with closing(sqlite3.connect(":memory:")) as probe:
        row = _native_writer(_NONEMPTY)
        _prepare_projection_probe(probe, ((*row[:index], bad, *row[index + 1:]),))
        with pytest.raises(contract.HostStoreOperationReadError, match=_DRIFT_ERROR):
            handlers._read_writer_state_v1(probe, contract.HostStoreWriterStateReadRequestV1())
        probe.rollback()


def test_native_sqlite_error_stays_at_private_handler_boundary(
    staged_scope: tuple[Path, Path, quiescence.HostStoreMaintenanceScopeV1],
) -> None:
    """真实 SQLite C authorizer 拒绝读取时，私有层保留 native 基码。

    Args:
        staged_scope: 合成空暂存数据库与真实 scope。
    Returns:
        无。
    Raises:
        AssertionError: 原 SQLite 错误被错映成 schema drift 或泄露为 public payload。
    """
    _, db, _ = staged_scope
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, cached_statements=0)) as reader:
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        deny = _SQLiteAuthorization(deny_reads=True)
        reader.set_authorizer(deny)
        with pytest.raises(sqlite3.DatabaseError) as schema:
            handlers._verify_schema_v3(reader, contract.HostStoreSchemaVerifyRequestV3())
        with pytest.raises(sqlite3.DatabaseError) as writer:
            handlers._read_writer_state_v1(reader, contract.HostStoreWriterStateReadRequestV1())
        assert schema.value.sqlite_errorcode == writer.value.sqlite_errorcode == sqlite3.SQLITE_AUTH
        assert {table for _, table, _ in deny.reads} == {"sqlite_master", "host_store_writer_state"}
        reader.set_authorizer(None)
        reader.rollback()
