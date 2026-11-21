"""首个 ADMIN 的原五表、冷投影与独立规范字节验收。"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass, replace
from hashlib import sha256
from json import loads
from pathlib import Path
from struct import pack
from time import monotonic_ns, time_ns
from typing import Literal, cast
from uuid import UUID

import pytest

from dayu.host import host_store_legacy_rebuild as rebuild
from dayu.host import host_store_v3_cutover_protocol as cutover
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_store import HostStore, _SCHEMA_SQL
from dayu.host.host_store_legacy_backup import LegacyHostStoreBackup, _load_verified_preimage
from dayu.host.host_store_legacy_content import LegacyHostStoreContentRoots
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope,
    prepare_legacy_run_cancel_normalization,
)
from dayu.host.host_store_legacy_preflight import preflight_legacy_host_store
from dayu.host.host_store_schema import (
    HostStoreSchemaError,
    LegacyHostStoreCatalog,
    identify_legacy_host_store_catalog,
    verify_host_store_v3_catalog,
    verify_host_store_v3_seed,
)
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    resolve_host_store_maintenance_scope,
)
from dayu.packaging.host_store_v3 import receipt_archive as archive
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.packaging.host_store_v3.static_activation_registry import StaticActivationRegistryV1
from dayu.state_dir_lock import StateDirSingleInstanceLock
from dayu.workspace_paths import build_host_store_default_path
from tests.application import test_host_store_legacy_rebuild as legacy_fixture
from tests.application import test_host_store_v3_cutover_protocol as outer_fixture
from tests.application import test_host_store_v3_receipt_archive as archive_fixture
from tests.application import test_host_store_v3_schema_fence as generation_fixture
from tests.packaging import test_host_store_v3_runtime_broker_handlers as admin_fixture

pytestmark = pytest.mark.unit
legacy = legacy_fixture.legacy
golden = archive_fixture.golden
native_workspace = generation_fixture.workspace
_CATALOG = bytes.fromhex("05a61872ef3d388d6a769807460587d504ada1b5062cab5e8326b56b5da4b652")
_SUCCESSOR = bytes.fromhex("b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626")
_NORMALIZED = "0f55daa20290dbd280e24fe3e75053e85d704d8d23ea85ce5dac366584a1be7c"
_NAMES = ("pending_conversation_turns", "permits", "reply_outbox", "runs", "sessions")
_EXEC = bytes(range(1, 17))
_DIGESTS = tuple(bytes((index,)) * 32 for index in range(1, 9))
_PREDECESSOR_INVALID = "^HOST_STORE_FIRST_ADMIN_PREDECESSOR_INVALID$"
_TARGET_INVALID = "^HOST_STORE_FIRST_ADMIN_TARGET_INVALID$"
_CONFLICT = "^HOST_STORE_MIGRATION_CONFLICT$"
_READ_REQUIRED = "^HOST_STORE_LEGACY_REBUILD_TRANSACTION_REQUIRED$"
_APPEND_INVALID = "^HOST_STORE_OPEN_RECEIPT_APPEND_INVALID$"
_CODEC = archive.HostStoreReceiptArchiveSerializerV1
_Legacy = tuple[HostStore, Path, LegacyMigrationReceiptScope]
_WRITER_NAMES = contract.HOST_STORE_WRITER_STATE_COLUMNS_V1
_WRITER_SELECT = "SELECT " + ",".join(_WRITER_NAMES) + " FROM main.host_store_writer_state"
_MONOTONIC_US = 1


def _start_read(connection: sqlite3.Connection) -> None:
    """开启隔离测试的只读事务。

    Args:
        connection: 测试拥有的真实 SQLite 连接。
    Returns:
        无。
    Raises:
        sqlite3.Error: 只读设置或事务开启失败。
    """
    connection.execute("PRAGMA query_only=ON")
    connection.execute("BEGIN")


def _wire_tables() -> tuple[contract.HostStoreFirstAdminTableFactV1, ...]:
    """构造覆盖 uint 最短宽度的合成五项。

    Args:
        无。
    Returns:
        按规范顺序排列的独立合成事实。
    Raises:
        ValueError: fixture 同长度列表不一致。
    """
    return tuple(
        contract.HostStoreFirstAdminTableFactV1(table, count, digest)
        for table, count, digest in zip(_NAMES, (0, 23, 24, 256, (1 << 63) - 1), _DIGESTS[:5], strict=True)
    )


def _request(action: Literal[1, 2] = 1) -> contract.HostStoreAdminInitializeRequestV1:
    """构造确定的首办请求向量。

    Args:
        action: 原先申请 INITIALIZE 或 VERIFY。
    Returns:
        合成请求。
    Raises:
        无。
    """
    return contract.HostStoreAdminInitializeRequestV1(_EXEC, action, *_DIGESTS[:3])


def _result() -> contract.HostStoreAdminInitializedResultV1:
    """构造确定的首办持久结果向量。

    Args:
        无。
    Returns:
        合成结果。
    Raises:
        无。
    """
    return contract.HostStoreAdminInitializedResultV1(_EXEC, *_DIGESTS)


def _golden_digest(domain: bytes, wire: bytes) -> bytes:
    """使用标准库独立计算正式域分隔摘要。

    Args:
        domain: 测试冻结的域字节。
        wire: 独立拼接的规范前像。
    Returns:
        原摘要字节。
    Raises:
        OverflowError: 只有超出 u64 的输入才失败。
    """
    return sha256(domain + b"\x00" + len(wire).to_bytes(8, "big") + wire).digest()


def test_admin_exact_request_result_and_pre_post_roots() -> None:
    """逐项使用独立 CBOR 字节链和同域 SHA 证明四种业务文档。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 规范宽度、字节或摘要漂移。
    """
    request_wire = bytes.fromhex("a700010150") + _EXEC + bytes.fromhex("02010301") + b"".join(
        bytes((key, 0x58, 0x20)) + digest for key, digest in enumerate(_DIGESTS[:3], 4)
    )
    assert len(request_wire) == 130
    verify_wire = request_wire[:24] + b"\x02" + request_wire[25:]
    assert len(verify_wire) == 130
    for request, raw in ((_request(), request_wire), (_request(2), verify_wire)):
        assert contract.encode_host_store_admin_initialize_request_v1(request) == raw
        assert contract.decode_host_store_admin_initialize_request_v1(raw) == request

    result_wire = (
        bytes.fromhex("ae0001016b") + b"INITIALIZED" + bytes.fromhex("0250") + _EXEC
        + bytes.fromhex("0301045820") + _DIGESTS[0] + bytes.fromhex("055820") + _DIGESTS[1]
        + bytes.fromhex("06000700") + b"".join(
            bytes((key, 0x58, 0x20)) + digest for key, digest in enumerate(_DIGESTS[2:], 8)
        )
    )
    assert len(result_wire) == 320
    assert contract.encode_host_store_admin_initialized_result_v1(_result()) == result_wire
    assert contract.decode_host_store_admin_initialized_result_v1(result_wire) == _result()

    tables = b"\x85" + b"".join(
        b"\xa3\x00" + (bytes((0x60 + len(name),)) if len(name) < 24 else bytes((0x78, len(name))))
        + name.encode("ascii") + b"\x01" + count + b"\x02\x58\x20" + digest
        for name, count, digest in zip(
            _NAMES, (b"\x00", b"\x17", b"\x18\x18", b"\x19\x01\x00", b"\x1b\x7f" + b"\xff" * 7),
            _DIGESTS[:5], strict=True,
        )
    )
    pre = contract.HostStoreFirstAdminSourceFactsV1(_CATALOG, _wire_tables())
    post = contract.HostStoreFirstAdminPostBusinessFactsV1(_SUCCESSOR, pre.tables)
    pre_wire = b"\xa5\x00\x01\x01\x6fL0-CURRENT-FIVE\x02\x58\x20" + _CATALOG + b"\x03" + tables + b"\x04\x00"
    post_wire = b"\xa5\x00\x01\x01\x58\x20" + _SUCCESSOR + b"\x02" + tables + b"\x03\x00\x04\x00"
    assert contract.encode_host_store_first_admin_source_facts_v1(pre) == pre_wire
    assert contract.encode_host_store_first_admin_post_business_facts_v1(post) == post_wire
    assert contract.decode_host_store_first_admin_source_facts_v1(pre_wire) == pre
    assert contract.decode_host_store_first_admin_post_business_facts_v1(post_wire) == post
    assert contract.host_store_first_admin_source_root_v1(pre) == _golden_digest(
        b"DAYU_HOST_STORE_ADMIN_INIT_PREDECESSOR_V1", pre_wire,
    )
    assert contract.host_store_first_admin_post_business_root_v1(post) == _golden_digest(
        b"DAYU_HOST_STORE_ADMIN_INIT_POST_BUSINESS_V1", post_wire,
    )

    semantic = (
        b"\xa7\x00\x01\x01\x50" + _EXEC + b"\x02\x01\x03\x58\x20" + _DIGESTS[6]
        + b"\x04\x58\x20" + _DIGESTS[7] + b"\x05\x78\x1dADMIN_INITIALIZE_OR_VERIFY_V3\x06\x58\x20"
        + sha256(request_wire).digest()
    )
    assert contract._host_store_admin_initialize_semantic_key_v1(_request(), _DIGESTS[6], _DIGESTS[7]) == _golden_digest(
        b"HOST_STORE_ADMIN_ONE_SHOT_V2", semantic,
    )


def test_preparation_fields_reject_coherent_wrapper_digest() -> None:
    """按同一真实规范 PREPARED 记录验证自身摘要和完整文件摘要的区别。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一业务绑定误接受完整记录文件散列。
    """
    original = outer_fixture._preparation(outer_fixture._request())
    wire = cutover.encode_host_store_cutover_outer_record_v2(original)
    readback = cutover.decode_host_store_cutover_outer_record_v2(wire)
    assert type(readback) is cutover.HostStoreCutoverOuterPreparationV2
    expected = bytes.fromhex(readback.preparation_sha256)
    wrong = sha256(wire).digest()
    assert expected != wrong
    request = replace(_request(), accepted_prepared_record_sha256=expected)
    result = replace(_result(), prepared_record_sha256=expected)
    contract._match_host_store_admin_preparation_v1(request, expected, result=result)
    forged_request = replace(request, accepted_prepared_record_sha256=wrong)
    forged_result = replace(result, prepared_record_sha256=wrong)
    assert contract.decode_host_store_admin_initialize_request_v1(
        contract.encode_host_store_admin_initialize_request_v1(forged_request),
    ) == forged_request
    assert contract.decode_host_store_admin_initialized_result_v1(
        contract.encode_host_store_admin_initialized_result_v1(forged_result),
    ) == forged_result
    for supplied_request, supplied_result, code in (
        (forged_request, result, "INVALID_REQUEST"), (request, forged_result, "SCHEMA_DRIFT"),
        (forged_request, forged_result, "INVALID_REQUEST"),
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match=code):
            contract._match_host_store_admin_preparation_v1(supplied_request, expected, result=supplied_result)


@pytest.mark.parametrize("part", ("request", "result", "pre", "post"))
def test_admin_business_wire_rejects_noncanonical_and_wrong_types(part: str) -> None:
    """拒绝公共 ADMIN 四文档的闭合形状和同宽非规范 CBOR。

    Args:
        part: 需要打破的独立业务文档。
    Returns:
        无。
    Raises:
        AssertionError: 截断、尾部、重复或错误版本未被拒绝。
    """
    match part:
        case "request":
            raw = contract.encode_host_store_admin_initialize_request_v1(_request())
            getter = contract.decode_host_store_admin_initialize_request_v1
            error = "INVALID_REQUEST"
        case "result":
            raw = contract.encode_host_store_admin_initialized_result_v1(_result())
            getter = contract.decode_host_store_admin_initialized_result_v1
            error = "SCHEMA_DRIFT"
        case "pre":
            raw = contract.encode_host_store_first_admin_source_facts_v1(
                contract.HostStoreFirstAdminSourceFactsV1(_CATALOG, _wire_tables()),
            )
            getter = contract.decode_host_store_first_admin_source_facts_v1
            error = "SCHEMA_DRIFT"
        case _:
            raw = contract.encode_host_store_first_admin_post_business_facts_v1(
                contract.HostStoreFirstAdminPostBusinessFactsV1(_SUCCESSOR, _wire_tables()),
            )
            getter = contract.decode_host_store_first_admin_post_business_facts_v1
            error = "SCHEMA_DRIFT"
    for malformed in (
        raw[:-1], raw + b"\x00", b"\xbf" + raw[1:], raw[:2] + b"\x02" + raw[3:],
        raw[:3] + b"\x00" + raw[4:], raw[:2] + b"\x18\x01" + raw[3:], raw[:2] + b"\xf5" + raw[3:],
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match=error):
            getter(malformed)


def test_admin_business_value_refuses_wrong_identity_and_nonexact_types() -> None:
    """直接类型化入口同样拒绝合成 bool、错目录及乱序事实。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一 nominal payload 的语义错误被接受。
    """
    with pytest.raises(contract.HostStoreOperationReadError, match="INVALID_REQUEST"):
        contract.encode_host_store_admin_initialize_request_v1(replace(_request(), action=cast(Literal[1, 2], True)))
    with pytest.raises(contract.HostStoreOperationReadError, match="INVALID_REQUEST"):
        contract.encode_host_store_admin_initialize_request_v1(replace(_request(), cutover_execution_id=bytes(16)))
    with pytest.raises(contract.HostStoreOperationReadError, match="SCHEMA_DRIFT"):
        contract.encode_host_store_admin_initialized_result_v1(replace(_result(), original_nonce_sha256=b"x"))
    table, *remaining = _wire_tables()
    for catalog, facts in (
        (bytes(32), _wire_tables()), (_CATALOG, tuple(reversed(_wire_tables()))),
        (_CATALOG, (replace(table, row_count=-1), *remaining)),
        (_CATALOG, (replace(table, row_count=True), *remaining)),
        (_CATALOG, (replace(table, content_sha256=b"x"), *remaining)),
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match="SCHEMA_DRIFT"):
            contract.encode_host_store_first_admin_source_facts_v1(contract.HostStoreFirstAdminSourceFactsV1(catalog, facts))


def _make_admin_receipt(
    golden: archive_fixture._Fixture, *, roots: LegacyHostStoreContentRoots,
    backup: LegacyHostStoreBackup,
) -> archive.HostStoreOperationReceiptV1:
    """生成合成首办使用的真实持久编解码形状。

    Args:
        golden: 原 A0 独立结构向量。
        roots: 真实原始 CURRENT_FIVE 的五表根。
        backup: 已由真实原备份代码确定的持久证据。
    Returns:
        实际 A0 已封好的回执。
    Raises:
        HostStoreOperationReceiptSchemaError: 原 A0 校验失败。
    """
    template = next(vector for vector in golden["vectors"] if vector["id"] == "admin-initialize-structured")
    body = list(archive_fixture._decode_golden(template).body.fields)
    facts = tuple(
        contract.HostStoreFirstAdminTableFactV1(row.table, row.row_count, row.sha256) for row in roots.tables
    )
    pre = contract.host_store_first_admin_source_root_v1(
        contract.HostStoreFirstAdminSourceFactsV1(roots.catalog_sha256, facts),
    )
    post = contract.host_store_first_admin_post_business_root_v1(
        contract.HostStoreFirstAdminPostBusinessFactsV1(_SUCCESSOR, facts),
    )
    provisional = outer_fixture._preparation(outer_fixture._request())
    raw_prepared = cutover.encode_host_store_cutover_outer_record_v2(provisional)
    prepared = cutover.decode_host_store_cutover_outer_record_v2(raw_prepared)
    assert type(prepared) is cutover.HostStoreCutoverOuterPreparationV2
    prepared_sha = bytes.fromhex(prepared.preparation_sha256)
    init = replace(_request(), original_predecessor_root=pre, accepted_prepared_record_sha256=prepared_sha)
    result = replace(
        _result(), original_predecessor_root=pre, post_business_root=post,
        post_activation_manifest_sha256=cast(bytes, body[16]),
        backup_database_sha256=bytes.fromhex(backup.database_sha256),
        backup_manifest_sha256=bytes.fromhex(backup.manifest_sha256), prepared_record_sha256=prepared_sha,
    )
    request_bytes = contract.encode_host_store_admin_initialize_request_v1(init)
    result_bytes = contract.encode_host_store_admin_initialized_result_v1(result)
    body[6:9] = (
        sha256(request_bytes).digest(), request_bytes,
        contract._host_store_admin_initialize_semantic_key_v1(
            init, result.original_capability_record_sha256, result.original_nonce_sha256,
        ),
    )
    body[11:13] = (pre, post)
    body[14:16] = (sha256(result_bytes).digest(), result_bytes)
    return _CODEC.seal(archive.HostStoreOperationReceiptBodyV1(tuple(body)))


def _writer(connection: sqlite3.Connection) -> contract.WriterRecordV1:
    """从实际 SQLite 独立读取冻结的十九项 writer 属性。

    Args:
        connection: 合成读或写真连接。
    Returns:
        同一主库实际 writer 的原 typed 状态。
    Raises:
        AssertionError: 主库并非恰有一个 writer。
    """
    (row,) = connection.execute(_WRITER_SELECT).fetchall()
    return contract._writer_record_from_sqlite(tuple(row))


def _independent_first_transaction(receipt_sha256: bytes) -> bytes:
    """按当前合成原时钟字面向量独立求初办事务根。

    Args:
        receipt_sha256: 该回执原 A0 Body SHA-256。
    Returns:
        初办 transaction digest。
    Raises:
        AssertionError: 合成样本超出该短字面向量。
    """
    assert 0 <= _MONOTONIC_US < 24 and len(receipt_sha256) == 32
    body = b"\xa3\x00\x01\x01\x58\x20" + receipt_sha256 + bytes((2, _MONOTONIC_US))
    return sha256(b"DAYU_HOST_STORE_FIRST_ADMIN_TRANSACTION_V1\0" + pack(">Q", len(body)) + body).digest()


def _physical_append_projection(
    before: contract.WriterRecordV1, receipt: archive.HostStoreOperationReceiptV1,
) -> broker._HostStoreOpenAppendProjectionV1:
    """独立从真实 snapshot 和正常 A0 物化预计 writer 十九列。

    Args:
        before: 当前实际旧 writer 投影。
        receipt: 已封好的原回执。
    Returns:
        相邻的新 writer 和完整回执的物理表达。
    Raises:
        HostStoreOperationReadError: 合成测试输入的物理形状不合。
    """
    body = receipt.body.fields
    receipt_sha = bytes.fromhex(receipt.receipt_sha256)
    after = replace(
        before, writer_epoch=1, boot_id=cast(bytes, body[100]), last_committed_utc_us=cast(int, body[101]),
        last_clock_monotonic_us=_MONOTONIC_US, last_transaction_sha256=_independent_first_transaction(receipt_sha),
        activation_manifest_sha256=cast(bytes, body[16]), defining_receipt_segment_id=1, defining_receipt_ordinal=1,
        defining_receipt_sha256=receipt_sha, active_segment_receipt_count=1,
        active_segment_canonical_byte_count=len(_CODEC.encode_receipt(receipt)),
        active_segment_archive_index_byte_count=_CODEC.measure_index_bytes(receipt), receipt_chain_head_sha256=receipt_sha,
    )
    return broker._HostStoreOpenAppendProjectionV1(before=before, after=after, receipt=receipt)


def _write_first_admin_epoch(
    connection: sqlite3.Connection, golden: archive_fixture._Fixture, roots: LegacyHostStoreContentRoots,
    backup: LegacyHostStoreBackup,
) -> archive.HostStoreOperationReceiptV1:
    """实际调用生产物理尾段写已物化的合成 ADMIN1。

    Args:
        connection: 唯一测试父持有的合成维护事务。
        golden: 原完整 A0 结构向量，仅提供封闭字段模板。
        roots: 原实际 CURRENT_FIVE 五表。
        backup: 原真实持久 C。
    Returns:
        用于独立冷读的已封回执。
    Raises:
        RuntimeError: 物理写入或实际持有事务失败。
    """
    receipt = _make_admin_receipt(golden, roots=roots, backup=backup)
    traces: list[str] = []
    projection = _physical_append_projection(_writer(connection), receipt)
    connection.set_trace_callback(traces.append)
    try:
        broker._persist_host_store_open_append_v1(connection, projection)
    finally:
        connection.set_trace_callback(None)
    assert connection.in_transaction and _writer(connection) == projection.after
    updates = [_normalized_sql(statement) for statement in traces if _is_writer_update(statement)]
    (cas,) = updates
    where = cas.split(" where ", 1)[1]
    assert tuple(re.findall(r"([a-z0-9_]+)\s+is\s+", where)) == _WRITER_NAMES
    return receipt


@pytest.fixture
def staged(
    legacy: _Legacy, golden: archive_fixture._Fixture,
) -> tuple[HostStore, Path, LegacyMigrationReceiptScope, LegacyHostStoreContentRoots, LegacyHostStoreBackup, str]:
    """用实际原前像、原备份和原 A0 构造合成持久冷读形状。

    Args:
        legacy: 本次真实原五表和独立测试 scope。
        golden: 原 A0 结构 fixture。
    Returns:
        数据库、证据、原 scope、原内容根和原回执摘要。
    Raises:
        sqlite3.Error: 合成实际 SQLite 事务失败。
    """
    store, directory, scope = legacy
    owner = store.get_connection()
    owner.execute(
        "UPDATE runs SET created_at=?, metadata_json=?",
        ("2026-11-17T08:00:00+08:00", '{ "chat_key": "合成" }'),
    )
    _start_read(owner)
    roots = rebuild._observe_first_admin_legacy_predecessor_v1(owner)
    owner.rollback()
    owner.execute("PRAGMA query_only=OFF")
    owner.execute("BEGIN IMMEDIATE")
    backup = rebuild.prepare_legacy_host_store_v3_upgrade(owner, directory, scope)
    receipt = _write_first_admin_epoch(owner, golden, roots, backup)
    owner.commit()
    return store, directory, scope, roots, backup, receipt.receipt_sha256


_Staged = tuple[HostStore, Path, LegacyMigrationReceiptScope, LegacyHostStoreContentRoots, LegacyHostStoreBackup, str]


def test_first_admin_real_legacy_and_cold_projection(staged: _Staged, tmp_path: Path) -> None:
    """从新物理 ro 连接检查原 C 身份、五根与 A0 的真实一致性。

    Args:
        staged: 已提交真实合成文件及原备份。
        tmp_path: 测试拥有的 SQLite 路径。
    Returns:
        无。
    Raises:
        AssertionError: 原数据、摘要、事务或旧 seed 入口发生漂移。
    """
    _, directory, scope, roots, backup, receipt_sha = staged
    assert roots.catalog_sha256 == _CATALOG and tuple(table.table for table in roots.tables) == _NAMES
    assert tuple(table.row_count for table in roots.tables) == (1, 1, 1, 1, 1)
    with closing(sqlite3.connect((tmp_path / "legacy.sqlite").as_uri() + "?mode=ro", uri=True)) as cold:
        traces: list[str] = []
        _start_read(cold)
        cold.set_trace_callback(traces.append)
        assert rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope) == (backup, roots)
        assert cold.in_transaction and cold.total_changes == 0
        assert "PRAGMA main.foreign_key_check" in traces and "PRAGMA main.integrity_check" in traces
        assert cold.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert cold.execute("SELECT created_at, metadata_json, owner_process_start_time FROM runs").fetchone() == (
            "2026-11-17T08:00:00+08:00", '{ "chat_key": "合成" }', 0.25,
        )
        row = cold.execute("SELECT * FROM main.host_store_operation_receipts").fetchone()
        physical = dict(zip(archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, row, strict=True))
        receipt = _CODEC.read_physical_row(
            physical, expected_post_activation_sha256=physical["post_activation_manifest_sha256"],
        )
        assert receipt.receipt_sha256 == receipt_sha
        init = contract.decode_host_store_admin_initialize_request_v1(cast(bytes, receipt.body.fields[7]))
        result = contract.decode_host_store_admin_initialized_result_v1(cast(bytes, receipt.body.fields[15]))
        prepared = outer_fixture._preparation(outer_fixture._request())
        contract._match_host_store_admin_preparation_v1(init, bytes.fromhex(prepared.preparation_sha256), result=result)
        assert result.backup_database_sha256.hex() == backup.database_sha256
        assert result.backup_manifest_sha256.hex() == backup.manifest_sha256
        with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_V3_SEED_DRIFT$"):
            rebuild.verify_legacy_host_store_v3_upgrade(cold, directory, scope)


def test_first_admin_refuses_verified_normalized_c_at_epoch1(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
) -> None:
    """真实补列证据仍能走旧 C 读回，首办专用冷验证精准拒绝该原目录。

    Args:
        legacy: 原表、真实证据目录及原 scope。
        golden: 保留的原 A0 结构向量。
        tmp_path: 合成 SQLite 物理目录。
    Returns:
        无。
    Raises:
        AssertionError: 实际 C 归类或拒绝位置不符。
    """
    store, directory, scope = legacy
    writer = store.get_connection()
    writer.execute("BEGIN")
    original_current_five = preflight_legacy_host_store(writer)
    writer.rollback()
    for column in ("cancel_requested_at", "cancel_requested_reason", "cancel_reason"):
        writer.execute(f"ALTER TABLE runs DROP COLUMN {column}")
    assert identify_legacy_host_store_catalog(writer) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    _start_read(writer)
    with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_PREDECESSOR_INVALID):
        rebuild._observe_first_admin_legacy_predecessor_v1(writer)
    writer.rollback()
    writer.execute("PRAGMA query_only=OFF")
    writer.execute("BEGIN IMMEDIATE")
    prepare_legacy_run_cancel_normalization(writer, directory, scope)
    writer.commit()
    writer.execute("BEGIN IMMEDIATE")
    backup = rebuild.prepare_legacy_host_store_v3_upgrade(writer, directory, scope)
    # 故意把真实原 CURRENT_FIVE facts 和随后产生的 normalized C 配错。
    _write_first_admin_epoch(writer, golden, original_current_five, backup)
    writer.commit()
    with closing(sqlite3.connect((tmp_path / "legacy.sqlite").as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        observed, snapshot = _load_verified_preimage(cold, directory, scope)
        assert observed == backup and snapshot.catalog_sha256 == _NORMALIZED and len(snapshot.table_roots) == 5
        assert cold.execute("PRAGMA main.foreign_key_check").fetchone() is None
        assert cold.execute("PRAGMA main.integrity_check").fetchall() == [("ok",)]
        with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_PREDECESSOR_INVALID):
            rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope)


def test_first_admin_holds_snapshot_checks_empty_current_five_and_rejects_missing_legacy(legacy: _Legacy) -> None:
    """空业务关系仍是可见旧五表，库头、目录和读事务须分别成立。

    Args:
        legacy: 测试专属的原始 CURRENT_FIVE。
    Returns:
        无。
    Raises:
        AssertionError: 错误形状进入前像或合法空关系被当缺席。
    """
    store, directory, scope = legacy
    owner = store.get_connection()
    with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_READ_REQUIRED):
        rebuild._observe_first_admin_legacy_predecessor_v1(owner)
    owner.execute("BEGIN")
    with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_READ_REQUIRED):
        rebuild._observe_first_admin_legacy_projection_v1(owner, directory, scope)
    owner.rollback()
    for table in ("pending_conversation_turns", "reply_outbox", "permits", "runs", "sessions"):
        owner.execute(f"DELETE FROM main.{table}")
    _start_read(owner)
    roots = rebuild._observe_first_admin_legacy_predecessor_v1(owner)
    assert roots.catalog_sha256 == _CATALOG and tuple(table.row_count for table in roots.tables) == (0,) * 5
    owner.rollback()
    with closing(sqlite3.connect(":memory:")) as header_only:
        _start_read(header_only)
        with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_PREDECESSOR_INVALID):
            rebuild._observe_first_admin_legacy_predecessor_v1(header_only)
    with closing(sqlite3.connect(":memory:")) as pathless_legacy:
        pathless_legacy.executescript(_SCHEMA_SQL)
        assert identify_legacy_host_store_catalog(pathless_legacy) is LegacyHostStoreCatalog.CURRENT_FIVE
        _start_read(pathless_legacy)
        with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_PREDECESSOR_INVALID):
            rebuild._observe_first_admin_legacy_predecessor_v1(pathless_legacy)
    owner.execute("PRAGMA query_only=OFF")
    owner.execute("DROP TABLE permits")
    _start_read(owner)
    with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_PREDECESSOR_INVALID):
        rebuild._observe_first_admin_legacy_predecessor_v1(owner)


@pytest.mark.parametrize(
    "variant", ("foreign-key", "index", "row", "new-seed", "epoch", "counter", "receipt", "scope-nonce", "scope-lock", "scope-id", "backup"),
)
def test_first_admin_cold_requires_independent_target_integrity_and_original_facts(
    staged: _Staged, tmp_path: Path, variant: str,
) -> None:
    """用原 relation、约束、原作用域和备份的实际漂移逐一验证失败位置。

    Args:
        staged: 首办几何合法的合成持久库及原证据。
        tmp_path: 真实合成 SQLite 路径所在目录。
        variant: 唯一要破坏的物理或身份输入。
    Returns:
        无。
    Raises:
        AssertionError: 未能证明特定约束失败，或漂移被接受。
    """
    _, directory, scope, _, backup, _ = staged
    source = tmp_path / "legacy.sqlite"
    if variant == "index":
        _stage_missing_index_entries(source)
    else:
        with closing(sqlite3.connect(source, isolation_level=None)) as writer:
            _apply_cold_drift(writer, variant)
    if variant == "scope-nonce":
        scope = replace(scope, fence_nonce=b"\xa1" * 32)
    elif variant == "scope-lock":
        scope = replace(scope, lock_inode=scope.lock_inode + 1)
    elif variant == "scope-id":
        scope = replace(scope, migration_id=UUID("86435f5c-a070-4497-b559-01cffcaf28dc"))
    elif variant == "backup":
        backup.manifest_path.unlink()

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        trace: list[str] = []
        if variant in ("foreign-key", "index"):
            assert (cold.execute("PRAGMA main.foreign_key_check").fetchone() is not None) == (variant == "foreign-key")
            issues = cold.execute("PRAGMA main.integrity_check").fetchall()
            if variant == "index":
                assert any("idx_runs_state" in detail for detail, in issues)
            else:
                assert issues == [("ok",)]
            cold.set_trace_callback(trace.append)
            with pytest.raises(HostStoreSchemaError, match=_CONFLICT):
                rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope)
            assert "PRAGMA main.foreign_key_check" in trace
            assert ("PRAGMA main.integrity_check" in trace) == (variant == "index")
            assert all("host_store_writer_state" not in query for query in trace)
        else:
            error = (
                _TARGET_INVALID if variant in ("epoch", "counter", "receipt")
                else "^HOST_STORE_LEGACY_REBUILD_COPY_MISMATCH$" if variant in ("row", "new-seed")
                else _PREDECESSOR_INVALID
            )
            with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=error):
                rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope)
        assert cold.total_changes == 0 and cold.in_transaction


def test_first_admin_cold_refuses_same_shape_at_other_source_inode(staged: _Staged, tmp_path: Path) -> None:
    """原 C 清单必须绑定同一个来源 inode，即使克隆库的逻辑状态完全相同。

    Args:
        staged: 原来源和原独立迁移身份。
        tmp_path: 测试管理的 WAL 源和副本文件。
    Returns:
        无。
    Raises:
        AssertionError: 原 scope 意外接受等内容的另一来源 inode。
    """
    _, directory, scope, _, _, _ = staged
    source, replacement = tmp_path / "legacy.sqlite", tmp_path / "different-inode.sqlite"
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original,
        closing(sqlite3.connect(replacement)) as copy,
    ):
        original.backup(copy)
    assert source.stat().st_ino != replacement.stat().st_ino
    with closing(sqlite3.connect(replacement.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        assert cold.execute("PRAGMA main.user_version").fetchone() == (3,)
        assert cold.execute("PRAGMA main.integrity_check").fetchall() == [("ok",)]
        assert cold.execute("SELECT writer_epoch FROM host_store_writer_state").fetchone() == (1,)
        with pytest.raises(rebuild.HostStoreLegacyRebuildError, match=_PREDECESSOR_INVALID):
            rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope)


def test_first_admin_cold_readback_keeps_a_single_wal_snapshot(staged: _Staged, tmp_path: Path) -> None:
    """旧读快照和新观察分别验证，禁止将两个 WAL 版本混作一个。

    Args:
        staged: 真正已提交的隔离合成前像、C 和 epoch 1。
        tmp_path: 测试管理的 SQLite 文件目录。
    Returns:
        无。
    Raises:
        AssertionError: 旧快照读到后继更新，或新快照接受错根。
    """
    _, directory, scope, roots, backup, _ = staged
    path = tmp_path / "legacy.sqlite"
    ro = path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(ro, uri=True)) as cold, closing(sqlite3.connect(path)) as writer:
        _start_read(cold)
        assert cold.execute("SELECT writer_epoch FROM main.host_store_writer_state").fetchone() == (1,)
        writer.execute("UPDATE runs SET created_at='2026-11-17T00:00:00+00:00'")
        writer.commit()
        assert rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope) == (backup, roots)
    with closing(sqlite3.connect(ro, uri=True)) as fresh:
        _start_read(fresh)
        with pytest.raises(rebuild.HostStoreLegacyRebuildError, match="^HOST_STORE_LEGACY_REBUILD_COPY_MISMATCH$"):
            rebuild._observe_first_admin_legacy_projection_v1(fresh, directory, scope)


def _apply_cold_drift(writer: sqlite3.Connection, variant: str) -> None:
    """在测试专属的 SQLite 文件引入单一物理漂移。

    Args:
        writer: 专属自动提交连接。
        variant: 需要破坏的关系或物理约束。
    Returns:
        无。
    Raises:
        sqlite3.Error: 测试夹具持久化失败。
    """
    if variant == "foreign-key":
        writer.execute("PRAGMA foreign_keys=OFF")
        writer.execute(
            """INSERT INTO run_outcome_escrows (
                run_id,tenant_id,job_run_id,correlation_id,original_invocation_attempt_id,
                send_authority_id,send_authority_fence,send_authority_expires_at_utc_us,start_dispatch_version,
                sink_key_sha256,binding_fingerprint,authority_fingerprint,state,version,created_at_utc_us,updated_at_utc_us
            ) VALUES ('missing_parent',zeroblob(16),zeroblob(16),zeroblob(16),zeroblob(16),zeroblob(16),1,2,0,
                      printf('%064d',1),printf('%064d',2),printf('%064d',3),'RUNTIME_SLOT_RESERVED_NO_IO',0,1,1)"""
        )
        writer.execute("PRAGMA foreign_keys=ON")
    elif variant == "row":
        writer.execute("UPDATE runs SET metadata_json='{ \"old\": true }'")
    elif variant == "new-seed":
        writer.execute("UPDATE sessions SET row_version=1")
    elif variant == "epoch":
        writer.execute("UPDATE host_store_writer_state SET receipt_rotation_state='ROTATING'")
    elif variant == "counter":
        writer.execute("UPDATE host_store_writer_state SET active_segment_canonical_byte_count=active_segment_canonical_byte_count+1")
    elif variant == "receipt":
        writer.execute("DELETE FROM host_store_operation_receipts")


def _stage_missing_index_entries(source: Path) -> None:
    """在合成库形成目录完全相同但缺实际索引成员的故障。

    Args:
        source: 本测试专有且销毁的合成库文件。
    Returns:
        无。原始 SQL 字节已恢复，索引故意保持不一致。
    Raises:
        sqlite3.Error: 测试设施不能构造该故障。
    """
    index = "SELECT sql FROM main.sqlite_schema WHERE type='index' AND name='idx_runs_state'"
    update = "UPDATE main.sqlite_schema SET sql=? WHERE type='index' AND name='idx_runs_state'"
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        original, = writer.execute(index).fetchone()
        generation, = writer.execute("PRAGMA main.schema_version").fetchone()
        assert original == "CREATE INDEX idx_runs_state ON runs(state)"
        writer.execute("PRAGMA writable_schema=ON")
        writer.execute(update, (original + " WHERE 0",))
        writer.execute(f"PRAGMA main.schema_version={generation + 1}")
        writer.execute("PRAGMA writable_schema=OFF")
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        assert writer.execute("SELECT count(*) FROM runs NOT INDEXED").fetchone() == (1,)
        writer.execute("REINDEX main.idx_runs_state")
        writer.execute("PRAGMA writable_schema=ON")
        writer.execute(update, (original,))
        writer.execute(f"PRAGMA main.schema_version={generation + 2}")
        writer.execute("PRAGMA writable_schema=OFF")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as witness:
        assert witness.execute(index).fetchone() == (original,)
        assert witness.execute("SELECT count(*) FROM runs NOT INDEXED").fetchone() == (1,)


def _normalized_sql(statement: str) -> str:
    """将实际 SQLite trace 的折行和标识符引号统一。

    Args:
        statement: 只来自当前合成连接的已执行语句。
    Returns:
        用于判断审计目标的 SQL 文本。
    Raises:
        无。
    """
    return " ".join(statement.replace('"', "").lower().split())


def _is_writer_update(statement: str) -> bool:
    """辨认真正 writer CAS 语句。

    Args:
        statement: 当前实例的 native trace。
    Returns:
        实际 UPDATE 目标是主库 writer 时为真。
    Raises:
        无。
    """
    return _normalized_sql(statement).startswith("update main.host_store_writer_state ")


def _is_receipt_insert(statement: str) -> bool:
    """辨认原 receipt 主表的真实 INSERT。

    Args:
        statement: 当前实例的 native trace。
    Returns:
        实际 INSERT 本表时为真。
    Raises:
        无。
    """
    return _normalized_sql(statement).startswith("insert into main.host_store_operation_receipts ")


def _begin_admin_fixture(connection: sqlite3.Connection) -> None:
    """将一次合成 SQLite 文件置于本身拥有的写事务。

    Args:
        connection: 独占合成文件新连接。
    Returns:
        无。主库处于 WAL/FULL/FK 的 BEGIN IMMEDIATE。
    Raises:
        sqlite3.Error 或 AssertionError: 实际 SQLite 配置失败。
    """
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA foreign_keys=ON")
    assert connection.execute("PRAGMA main.journal_mode").fetchone() == ("wal",)
    assert connection.execute("PRAGMA main.synchronous").fetchone() == (2,)
    assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
    connection.execute("BEGIN IMMEDIATE")


def _load_scoped_receipt(connection: sqlite3.Connection, expected_m: str) -> archive.HostStoreOperationReceiptV1:
    """在新快照从实际 106 物理列得到原唯一 A0。

    Args:
        connection: 受本测试管理的新物理读快照。
        expected_m: 原合成材料的独立预期 M，占位结构不代表安装准入。
    Returns:
        实际符合原独立 M 和 A0 派生值的回执。
    Raises:
        ValueError 或 AssertionError: 冷读物理投影不准确。
    """
    columns = archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
    (row,) = connection.execute("SELECT " + ",".join(columns) + " FROM main.host_store_operation_receipts").fetchall()
    return _CODEC.read_physical_row(dict(zip(columns, row, strict=True)), expected_post_activation_sha256=expected_m)


@dataclass(frozen=True, slots=True)
class _NativeFirstAdmin:
    """隔离真实文件和独立观测的合成原五表。"""

    inputs: broker._FirstAdminOwnerInputsV1
    roots: LegacyHostStoreContentRoots


@dataclass(frozen=True, slots=True)
class _NativeFirstAdminCall:
    """同一父一次已准入请求和 private 连接身份。"""

    state: broker._CutoverAdminOrdinal1ConnectionStateV2
    capability: broker.HostStoreAdminOneShotCapabilityV2
    identity: broker._CutoverAdminConnectionIdentityV2
    raw: bytes


def _isolated_admin_clock(self: broker.HostStoreClockV1) -> broker.HostStoreClockSampleV1:
    """在本隔离工作区的测试进程用系统时钟和合成 boot。

    Args:
        self: 私有协调器创建的原时钟读取器。
    Returns:
        当前 UTC/monotonic 真实读数及合成 boot。
    Raises:
        HostStoreWriterClockError: 合成测试运行环境的时钟非法。
    """
    return broker.HostStoreClockSampleV1(admin_fixture._BOOT, time_ns() // 1000, monotonic_ns() // 1000)


@pytest.fixture
def native_first_admin(
    legacy: _Legacy, native_workspace: Path, monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_NativeFirstAdmin]:
    """基于现有合成五表准备真实 canonical WAL 文件和两个永久锁。

    Args:
        legacy: 原合成五表及其已初始化 SQLite。
        native_workspace: 既有围栏 fixture 管理的合成规范 workspace。
        monkeypatch: 将 Linux 专用 boot 来源隔离为合成读数。
    Yields:
        本次所有测试数据均限定在合成 workspace 中。
    Raises:
        sqlite3.Error: 本次合成库初始化失败。
    """
    store, _, migration = legacy
    path = build_host_store_default_path(native_workspace)
    with closing(sqlite3.connect(path)) as target:
        store.get_connection().backup(target)
        assert target.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        _start_read(target)
        roots = rebuild._observe_first_admin_legacy_predecessor_v1(target)
    path.chmod(0o600)
    (path.parent / generation_fixture._LOCK).touch(mode=0o600)
    init_lock = StateDirSingleInstanceLock(
        state_dir=native_workspace, lock_file_name=".dayu_init.lock", lock_name="dayu workspace init",
    )
    init_lock.acquire()
    init_lock.release()
    lock_identity = (native_workspace / ".dayu_init.lock").stat()
    directory = native_workspace / "evidence"
    directory.mkdir(mode=0o700)
    maintenance = resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    request = outer_fixture._request(native_workspace, maintenance, outer=admin_fixture._EXECUTION)
    ready = cutover.HostStoreCutoverOuterReadyV2(request=request, preparation=outer_fixture._preparation(request))
    monkeypatch.setattr(broker.HostStoreClockV1, "sample", _isolated_admin_clock)
    yield _NativeFirstAdmin(broker._FirstAdminOwnerInputsV1(
        workspace=native_workspace, maintenance=maintenance, ready=ready, backup_directory=directory,
        migration=replace(migration, lock_device=lock_identity.st_dev, lock_inode=lock_identity.st_ino),
    ), roots)


def _admit_native_first_admin(
    native: _NativeFirstAdmin, association: broker._CutoverAdminOrdinal1CommitAssociationV2 | None = None,
) -> _NativeFirstAdminCall:
    """在相同原 scope 构造一次 action1 或独立新鲜 action2。

    Args:
        native: 此测试实际规范物理源，以及独立原 P。
        association: 有时为实际已读回的历史 Q/A0 关联。
    Returns:
        已准入的一次合成能力和它的真正 B1a 请求字节。
    Raises:
        broker._CutoverAdminGuardError: 原规范合成请求/能力不通过。
    """
    action: Literal[1, 2] = 1 if association is None else 2
    prepared = bytes.fromhex(native.inputs.ready.preparation.preparation_sha256)
    scope = bytes.fromhex(native.inputs.maintenance.scope_sha256)
    tables = tuple(contract.HostStoreFirstAdminTableFactV1(row.table, row.row_count, row.sha256) for row in native.roots.tables)
    pre_root = contract.host_store_first_admin_source_root_v1(
        contract.HostStoreFirstAdminSourceFactsV1(native.roots.catalog_sha256, tables),
    )
    seed = admin_fixture._case(action, prepared_sha=prepared)
    accepted = native.inputs.ready.request.accepted
    manifest = StaticActivationRegistryV1(
        bytes.fromhex(accepted.static_schema_identity_sha256), bytes.fromhex(accepted.static_handler_identity_sha256),
        bytes.fromhex(accepted.static_deployment_identity_sha256), 0,
    ).manifest_sha256
    raw = contract.encode_host_store_admin_initialize_request_v1(replace(
        seed.request, established_scope_sha256=scope, original_predecessor_root=pre_root,
    ))
    now = monotonic_ns() // 1000
    request_sha = sha256(raw).digest()
    record = admin_fixture._seal(replace(
        seed.record, canonical_request_sha256=request_sha, issued_monotonic_us=now,
        expires_monotonic_us=now + 30_000_000,
        pre_static_activation_sha256=manifest, post_static_activation_sha256=manifest,
        prior_stage_result_sha256=bytes(32) if association is None else association.canonical_result_sha256,
        prior_receipt_sha256=bytes(32) if association is None else association.defining_receipt_sha256,
    ))
    if association is not None:
        record = admin_fixture._seal(replace(
            record, connection_id=b"V" * 16, capability_id=b"I" * 16, nonce_sha256=sha256(b"fresh verify").digest(),
        ))
    expected = replace(
        seed.expected, canonical_request_sha256=request_sha, established_scope_sha256=scope, connection_id=record.connection_id,
        original_predecessor_root=pre_root, prior_stage_result_sha256=record.prior_stage_result_sha256,
        prior_receipt_sha256=record.prior_receipt_sha256,
        pre_static_activation_sha256=manifest, post_static_activation_sha256=manifest,
        original_receipt_sha256=None if association is None else association.defining_receipt_sha256,
        original_result_sha256=None if association is None else association.canonical_result_sha256,
    )
    state = broker._CutoverAdminOrdinal1ConnectionStateV2()
    state.admit_record(record, expected, expected.connection, raw, memoryview(raw).tobytes(), now)
    return _NativeFirstAdminCall(state, record, expected.connection, raw)


def test_private_first_admin_commits_actual_root_and_fresh_verify_reads_only(native_first_admin: _NativeFirstAdmin) -> None:
    """真实提交 C、A0、writer 和逻辑投影，并验证 fresh VERIFY 不重复写。

    Args:
        native_first_admin: 该测试真实合成 SQLite 及原范围。
    Returns:
        无。
    Raises:
        AssertionError: 事务或任一独立冷读与原证据不一致。
    """
    native = native_first_admin
    call = _admit_native_first_admin(native)
    raw = broker._execute_cutover_admin_ordinal1_initialize_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    assert isinstance(raw, bytes) and len(raw) == 320
    assert call.state.phase == "SETTLED"
    association = call.state.settlement
    assert isinstance(association, broker._CutoverAdminOrdinal1CommitAssociationV2)
    path = native.inputs.maintenance.canonical_db_path
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as independent:
        _start_read(independent)
        backup, roots = rebuild._observe_first_admin_legacy_projection_v1(
            independent, native.inputs.backup_directory, native.inputs.migration,
        )
        assert roots == native.roots
        receipt = _load_scoped_receipt(independent, call.capability.post_static_activation_sha256.hex())
        result = contract.decode_host_store_admin_initialized_result_v1(raw)
        assert receipt.body.fields[15] == raw
        assert receipt.body.fields[14] == sha256(raw).digest()
        assert receipt.body.fields[7] == call.raw
        assert result.backup_database_sha256.hex() == backup.database_sha256
        assert result.backup_manifest_sha256.hex() == backup.manifest_sha256
        assert result.prepared_record_sha256.hex() == native.inputs.ready.preparation.preparation_sha256
        assert result.original_capability_record_sha256 == association.capability_record_sha256
        assert result.original_nonce_sha256 == call.capability.nonce_sha256
        writer = _writer(independent)
        assert writer.writer_epoch == 1 and writer.transform_bitmap == 0
        assert writer.defining_receipt_sha256 == writer.receipt_chain_head_sha256 == bytes.fromhex(receipt.receipt_sha256)
    verify = _admit_native_first_admin(native, association)
    assert verify.capability.connection_id != call.capability.connection_id
    assert verify.capability.nonce_sha256 != call.capability.nonce_sha256
    assert broker._read_cutover_admin_ordinal1_committed_v1(
        verify.state, verify.capability, verify.identity, verify.raw, native.inputs,
    ) == raw
    assert isinstance(verify.state.settlement, broker._CutoverAdminOrdinal1AlreadyAppliedReadbackV2)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as independent:
        assert _writer(independent) == writer
        assert _load_scoped_receipt(independent, call.capability.post_static_activation_sha256.hex()) == receipt


@pytest.mark.parametrize("fault", ("cas", "commit", "commit-close"))
def test_private_first_admin_native_denial_leaves_original_db(
    native_first_admin: _NativeFirstAdmin, monkeypatch: pytest.MonkeyPatch, fault: Literal["cas", "commit", "commit-close"],
) -> None:
    """真实 INSERT 或 CAS 后拒绝下一步，再用新连接检查完整原库。

    Args:
        native_first_admin: 原合成 SQLite 与预先独立观察的前驱。
        monkeypatch: 仅为合成连接附 SQLite authorizer。
        fault: 拒绝实际 writer CAS 或单次 COMMIT，可叠加持有资源的关闭失败。
    Returns:
        无。
    Raises:
        AssertionError: 实际 CAS 未到达、旧库变化或有 V3 残留。
    """
    native = native_first_admin
    original_open = broker._open_first_admin_database_v1
    trace: list[str] = []
    denied: list[bool] = []
    modes: list[str] = []

    def authorize(code: int, name: str | None, column: str | None, database: str | None, source: str | None) -> int:
        """Python 层保持原逻辑，只让实际 SQLite 拒绝指定语句。"""
        if fault == "cas" and code == sqlite3.SQLITE_UPDATE and name == "host_store_writer_state":
            denied.append(any(_is_receipt_insert(statement) for statement in trace))
            return sqlite3.SQLITE_DENY
        if fault != "cas" and code == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
            denied.append(any(_is_writer_update(statement) for statement in trace))
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def open_fault(held: broker._FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
        """通过原 reader/writer 工厂打开真实库后安装测试故障。"""
        modes.append(mode)
        conn = original_open(held, mode=mode)
        if mode == "rw":
            conn.set_trace_callback(trace.append)
            conn.set_authorizer(authorize)
        return conn

    monkeypatch.setattr(broker, "_open_first_admin_database_v1", open_fault)
    cleanup_count = 0
    close_bindings = broker._close_bindings

    def close_fault(bindings: list[cutover._Binding]) -> None:
        """保留真正资源清理，随后报告一次原故障结算不确定。"""
        nonlocal cleanup_count
        close_bindings(bindings)
        cleanup_count += 1
        raise OSError("synthetic close uncertainty")

    if fault == "commit-close":
        monkeypatch.setattr(broker, "_close_bindings", close_fault)
    call = _admit_native_first_admin(native)
    error, match, phase = (
        (broker._HostStoreOpenAppendError, _APPEND_INVALID, "INVALIDATED") if fault == "cas"
        else (broker._FirstAdminCommitUnknownError, "^HOST_STORE_FIRST_ADMIN_COMMIT_UNKNOWN$", "UNKNOWN")
    )
    with pytest.raises(error, match=match):
        broker._execute_cutover_admin_ordinal1_initialize_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    assert denied == [True] and call.state.phase == phase
    with pytest.raises(broker._CutoverAdminGuardError):
        broker._execute_cutover_admin_ordinal1_initialize_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    with pytest.raises(broker._CutoverAdminGuardError):
        broker._read_cutover_admin_ordinal1_committed_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    assert modes == ["rw"] and cleanup_count == int(fault == "commit-close")
    path = native.inputs.maintenance.canonical_db_path
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as independent:
        _start_read(independent)
        assert independent.execute("PRAGMA main.user_version").fetchone() == (0,)
        assert rebuild._observe_first_admin_legacy_predecessor_v1(independent) == native.roots
        assert independent.execute(
            "SELECT name FROM main.sqlite_schema WHERE type='table' AND name LIKE 'host_store_%'",
        ).fetchall() == []
    assert not any(_normalized_sql(statement) == "commit" for statement in trace)


@pytest.mark.parametrize("fault", ("init-busy", "journal", "wal-link", "shm-link", "different-target"))
def test_private_first_admin_refuses_foreign_source_before_sqlite_open(
    native_first_admin: _NativeFirstAdmin, monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    """真实锁竞争、异源 PREPARED 和不合法 SQLite 附件都拒绝于连接打开前。

    Args:
        native_first_admin: 真实合成源、父目录与锁。
        monkeypatch: 首个 SQLite 打开如果被触及时失败。
        fault: 制造一种可在实际资源层独立观察的原源失配。
    Returns:
        无。
    Raises:
        AssertionError: 输入被接受、触及 SQLite 或产生备份写入。
    """
    native = native_first_admin
    path = native.inputs.maintenance.canonical_db_path
    lock = StateDirSingleInstanceLock(
        state_dir=native.inputs.workspace, lock_file_name=".dayu_init.lock", lock_name="dayu workspace init",
    )

    def unexpected_open(held: broker._FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
        """错误来源在实际 SQLite 打开前本应拒绝。"""
        pytest.fail(f"unexpected SQLite {mode} open")

    monkeypatch.setattr(broker, "_open_first_admin_database_v1", unexpected_open)
    try:
        if fault == "init-busy":
            lock.acquire()
        elif fault == "journal":
            path.with_name(path.name + "-journal").touch(mode=0o600)
        elif fault == "different-target":
            wrong_scope = replace(native.inputs.maintenance, database_observation_identity_sha256="f" * 64)
            request = outer_fixture._request(native.inputs.workspace, wrong_scope, outer=admin_fixture._EXECUTION)
            ready = cutover.HostStoreCutoverOuterReadyV2(request=request, preparation=outer_fixture._preparation(request))
            native = replace(native, inputs=replace(native.inputs, ready=ready))
        else:
            suffix = fault.removesuffix("-link")
            path.with_name(path.name + "-" + suffix).symlink_to(path)
        call = _admit_native_first_admin(native)
        with pytest.raises((BlockingIOError, broker._CutoverAdminGuardError, cutover.HostStoreCutoverOuterErrorV2)):
            broker._execute_cutover_admin_ordinal1_initialize_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
        assert call.state.phase == "INVALIDATED" and list(native.inputs.backup_directory.iterdir()) == []
    finally:
        lock.release()


def test_private_first_admin_known_commit_cold_retry_no_second_write(
    native_first_admin: _NativeFirstAdmin, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """阻断提交后结算，再以同一原连接状态回读且无 writer 重开。

    Args:
        native_first_admin: 现有合成持久文件。
        monkeypatch: 在实际 COMMIT 后且新的冷读打开前注入一次失败。
    Returns:
        无。
    Raises:
        AssertionError: 已知提交不能只读恢复或发生第二次写入。
    """
    native = native_first_admin
    call = _admit_native_first_admin(native)
    original_open = broker._open_first_admin_database_v1
    open_modes: list[str] = []

    def open_fault(held: broker._FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
        """首个 ro 入口在真正 COMMIT 结束后产生合成 IO 故障。"""
        open_modes.append(mode)
        if open_modes == ["rw", "ro"]:
            raise sqlite3.OperationalError("synthetic cold read unavailable")
        return original_open(held, mode=mode)

    monkeypatch.setattr(broker, "_open_first_admin_database_v1", open_fault)
    with pytest.raises(sqlite3.OperationalError, match="synthetic cold read unavailable"):
        broker._execute_cutover_admin_ordinal1_initialize_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    assert call.state.phase == "COMMIT_ASSOCIATED"
    assert broker._execute_cutover_admin_ordinal1_initialize_v1(
        call.state, call.capability, call.identity, call.raw, native.inputs,
    ) == "IN_FLIGHT"
    raw = broker._read_cutover_admin_ordinal1_committed_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    assert isinstance(raw, bytes) and len(raw) == 320
    assert call.state.phase == "SETTLED" and open_modes == ["rw", "ro", "ro"]


@pytest.mark.parametrize("sample_cut", (2, 3))
def test_private_first_admin_expires_before_open_or_backup(
    native_first_admin: _NativeFirstAdmin, monkeypatch: pytest.MonkeyPatch, sample_cut: int,
) -> None:
    """在取得锁后或完整预检后跨过能力截止，目标库和 C 均不可修改。

    Args:
        native_first_admin: 原合成物理 workspace。
        monkeypatch: 在确切 owner 采样点产生合成超期读数。
        sample_cut: 首次 reserve 后的实际对照采样位置。
    Returns:
        无。
    Raises:
        AssertionError: 超期之前或之后访问了不该打开的文件。
    """
    native = native_first_admin
    call = _admit_native_first_admin(native)
    sample_count = 0
    original_open = broker._open_first_admin_database_v1
    modes: list[str] = []

    def clock_sample(self: broker.HostStoreClockV1) -> broker.HostStoreClockSampleV1:
        """以真实本进程读数走前置流程，仅在指定点切到原能力截止。"""
        nonlocal sample_count
        sample_count += 1
        sample = _isolated_admin_clock(self)
        return replace(sample, monotonic_us=call.capability.expires_monotonic_us) if sample_count == sample_cut else sample

    def observe_open(held: broker._FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
        """记录该真实 SQLite 打开是否已到达。"""
        modes.append(mode)
        return original_open(held, mode=mode)

    monkeypatch.setattr(broker.HostStoreClockV1, "sample", clock_sample)
    monkeypatch.setattr(broker, "_open_first_admin_database_v1", observe_open)
    with pytest.raises(broker._CutoverAdminGuardError):
        broker._execute_cutover_admin_ordinal1_initialize_v1(call.state, call.capability, call.identity, call.raw, native.inputs)
    assert modes == ([] if sample_cut == 2 else ["rw"])
    assert call.state.phase == "INVALIDATED" and list(native.inputs.backup_directory.iterdir()) == []


def _cached_native_source(
    connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope,
    golden: archive_fixture._Fixture,
) -> tuple[LegacyHostStoreContentRoots, LegacyHostStoreBackup, archive.HostStoreOperationReceiptV1]:
    """用真实 CURRENT_FIVE、原持久 C 和实际同事务重建建立隔离前提。

    Args:
        connection: 当前实际合成 writer，尚未开始事务。
        directory: 本次独占 C/manifest 目录。
        scope: 原测试来源亲自获取的 scope。
        golden: 原 A0 结构字段。
    Returns:
        独立原根、原 C 和按真实输入编码的 typed ADMIN A0。
    Raises:
        sqlite3.Error: 实际前像、备份或事务操作失败。
    """
    _begin_admin_fixture(connection)
    roots = preflight_legacy_host_store(connection)
    assert roots.catalog is LegacyHostStoreCatalog.CURRENT_FIVE and roots.catalog_sha256 == _CATALOG
    backup = rebuild.prepare_legacy_host_store_v3_upgrade(connection, directory, scope)
    verify_host_store_v3_seed(connection)
    return roots, backup, _make_admin_receipt(golden, roots=roots, backup=backup)


def _exit_first_admin_cut(connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope, cut: str) -> None:
    """在指定且已被真实 SQLite 证实的阶段结束子进程。

    Args:
        connection: 本次进程唯一的实际合成 writer。
        directory: 原持久 C 目录。
        scope: 该子实际同一个旧锁与来源范围。
        cut: 原计划选择的有意义中断边界。
    Returns:
        无。合法 cut 不会返回。
    Raises:
        AssertionError: 没有真实达到指定阶段。
    """
    golden_doc = cast(archive_fixture._Fixture, loads(archive_fixture._FIXTURE.with_suffix(".json").read_bytes()))
    _, _, receipt = _cached_native_source(connection, directory, scope, golden_doc)
    if cut == "ddl":
        os._exit(81)

    updates_seen = False
    inserts_seen = False

    def trace(statement: str) -> None:
        """用随后到达的 SQL 证明前一条原生写已完成。

        Args:
            statement: 当前进程专属 SQLite trace。
        Returns:
            无。命中指定边界结束进程。
        Raises:
            无。
        """
        nonlocal updates_seen, inserts_seen
        if _is_receipt_insert(statement):
            inserts_seen = True
        if _is_writer_update(statement):
            if cut == "insert" and inserts_seen:
                os._exit(82)
            updates_seen = True
        if cut == "cas" and inserts_seen and updates_seen and (
            _normalized_sql(statement).startswith("select ")
            and " from main.host_store_" in _normalized_sql(statement)
        ):
            os._exit(83)

    projection = _physical_append_projection(_writer(connection), receipt)
    connection.set_trace_callback(trace)
    broker._persist_host_store_open_append_v1(connection, projection)
    connection.set_trace_callback(None)
    if cut != "commit":
        raise AssertionError("指定 SQLite 写入切点未达到")
    assert inserts_seen and updates_seen and connection.in_transaction
    assert _writer(connection) == projection.after
    connection.commit()
    os._exit(84)


def _first_admin_cut_child() -> None:
    """从独立测试进程固定原锁、scope 和根事务。

    Args:
        无。脚本参数只含测试独有的绝对路径、切点和合成原迁移标识。
    Returns:
        无。实际 worker 会在既定切点退出。
    Raises:
        OSError 或 AssertionError: 真实文件锁或切点不成立。
    """
    import fcntl

    source, evidence, lock_path, migration, nonce, cut = sys.argv[1:]
    lock = os.open(lock_path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(lock)
        scope = LegacyMigrationReceiptScope(UUID(migration), info.st_dev, info.st_ino, bytes.fromhex(nonce))
        with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as owned:
            _exit_first_admin_cut(owned, Path(evidence), scope, cut)
    finally:
        os.close(lock)


@pytest.mark.parametrize(("cut", "exit_code"), (("ddl", 81), ("insert", 82), ("cas", 83), ("commit", 84)))
@pytest.mark.skipif(os.name != "posix", reason="独立进程切点复用本地文件锁")
def test_admin_atomic_native_cut_real_commit_cold_readback(legacy: _Legacy, tmp_path: Path, cut: str, exit_code: int) -> None:
    """真实进程失去 in-flight 事务或 COMMIT 回复，用冷连接观察实际 durable facts。

    Args:
        legacy: 测试独占的原五表及旧作用域。
        tmp_path: 真合成 PostgreSQL 之外的本地 SQLite 文件目录。
        cut: 实施计划的四个 SQLite 切点之一。
        exit_code: 对应已真实进入切点的测试状态。
    Returns:
        无。
    Raises:
        AssertionError: 主库发生半提交、C 漂移或收到非预期业务回复。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    lock = tmp_path / "maintenance.lock"
    ro = source.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(ro, uri=True)) as initial:
        _start_read(initial)
        roots = rebuild._observe_first_admin_legacy_predecessor_v1(initial)
    child = subprocess.run(
        (
            sys.executable, "-B", "-c",
            "from tests.application.test_host_store_v3_first_admin_preimage import _first_admin_cut_child;"
            "_first_admin_cut_child()",
            str(source), str(directory), str(lock), str(scope.migration_id), scope.fence_nonce.hex(), cut,
        ),
        check=False, capture_output=True, timeout=15,
    )
    assert child.returncode == exit_code, child.stderr.decode()
    assert child.stdout == b"" and child.stderr == b""
    with closing(sqlite3.connect(ro, uri=True)) as cold:
        _start_read(cold)
        backup, durable = _load_verified_preimage(cold, directory, scope)
        assert durable.catalog_sha256 == roots.catalog_sha256.hex() and durable.table_roots == roots.tables
        if cut != "commit":
            assert cold.execute("PRAGMA main.user_version").fetchone() == (0,)
            assert rebuild._observe_first_admin_legacy_predecessor_v1(cold) == roots
            assert cold.execute("SELECT name FROM main.sqlite_schema WHERE name LIKE 'host_store_%'").fetchall() == []
            return
        assert cold.execute("PRAGMA main.user_version").fetchone() == (3,)
        assert rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope) == (backup, roots)
        golden_doc = cast(archive_fixture._Fixture, loads(archive_fixture._FIXTURE.with_suffix(".json").read_bytes()))
        expected_receipt = _make_admin_receipt(golden_doc, roots=roots, backup=backup)
        retained = _load_scoped_receipt(cold, _synthetic_expected_manifest())
        assert retained == expected_receipt
        assert _CODEC.encode_receipt(retained) == _CODEC.encode_receipt(expected_receipt)
        assert tuple(_writer(cold)._values()) == _physical_append_projection(
            _expected_admin_seed(), expected_receipt,
        ).after._values()
        receipt_sha256 = bytes.fromhex(retained.receipt_sha256)
        after = _writer(cold)
        assert after.last_transaction_sha256 == _independent_first_transaction(receipt_sha256)
        assert after.defining_receipt_sha256 == after.receipt_chain_head_sha256 == receipt_sha256
        assert (after.active_segment_receipt_count, after.active_segment_canonical_byte_count,
                after.active_segment_archive_index_byte_count) == (
            1, len(_CODEC.encode_receipt(retained)), _CODEC.measure_index_bytes(retained),
        )
        assert cold.total_changes == 0


def _expected_admin_seed() -> contract.WriterRecordV1:
    """给冷读端一个独立固定的原十九列起点。

    Args:
        无。
    Returns:
        原 DDL 完整 epoch0 writer。
    Raises:
        HostStoreOperationReadError: 固定种子向量有失配时。
    """
    zero = bytes(32)
    return contract.WriterRecordV1(1, 0, bytes(16), 0, 0, zero, zero, 0, None, None, None, 1, 1, 0, 0, 0, zero, zero, "OPEN")


def _synthetic_expected_manifest() -> str:
    """从固定独立向量得到此测试结构 M。

    Args:
        无。
    Returns:
        原合成固定 M 的物理 TEXT，完全不授予安装或运行。
    Raises:
        ValueError 或 AssertionError: 原 fixture 不存在。
    """
    independent = cast(archive_fixture._Fixture, loads(archive_fixture._FIXTURE.with_suffix(".json").read_bytes()))
    vector = next(item for item in independent["vectors"] if item["id"] == "admin-initialize-structured")
    return cast(str, vector["fields"][16])


@pytest.mark.parametrize("fault", ("cas", "readback"))
def test_admin_native_savepoint_restores_even_if_test_root_commits(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, fault: str,
) -> None:
    """实际 SQLite 拒绝 CAS 或后置读取，局部保存点使原根仍可安全回滚。

    Args:
        legacy: 原物理旧库和独立合成 scope。
        golden: 已冻结的 A0 结构向量。
        tmp_path: 本次已拥有的真实文件目录。
        fault: SQLite 原生授权停止的精确阶段。
    Returns:
        无。
    Raises:
        AssertionError: 目标 SQL 未达到或失败后留下孤立回执。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as writer:
        _cached_roots, _backup, receipt = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        traces: list[str] = []
        denied: list[int] = []

        def authorizer(action: int, table: str | None, column: str | None, database: str | None, source: str | None) -> int:
            """拒绝已经越过原真实写之一的确切目标 SQL。

            Args:
                action: SQLite 正在编制的 native action。
                table: 实际表名。
                column: 实际列名。
                database: SQLite 当前编制的库。
                source: native trigger/view 名。
            Returns:
                SQLite 实际是否允许当前动作的原状态。
            Raises:
                无。
            """
            inserted = any(map(_is_receipt_insert, traces))
            cas_seen = any(map(_is_writer_update, traces))
            should_deny = database == "main" and table in ("host_store_writer_state", "host_store_operation_receipts") and (
                (fault == "cas" and inserted and action == sqlite3.SQLITE_UPDATE)
                or (fault == "readback" and inserted and cas_seen and action == sqlite3.SQLITE_READ)
            )
            if should_deny:
                denied.append(action)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        writer.set_trace_callback(traces.append)
        writer.set_authorizer(authorizer)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._persist_host_store_open_append_v1(writer, _physical_append_projection(before, receipt))
        finally:
            writer.set_authorizer(None)
            writer.set_trace_callback(None)
        assert denied == [sqlite3.SQLITE_UPDATE if fault == "cas" else sqlite3.SQLITE_READ]
        assert any(map(_is_receipt_insert, traces))
        assert any(map(_is_writer_update, traces)) == (fault == "readback")
        statements = tuple(map(_normalized_sql, traces))
        assert sum(item.startswith("savepoint ") for item in statements) == 1
        assert sum(item.startswith("rollback to ") for item in statements) == 1
        assert sum(item.startswith("release ") for item in statements) == 1
        assert writer.in_transaction and _writer(writer) == before
        assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
        # 只在此测试刻意提交真实的已重建根，证实局部失败没有留下可误提交的孤儿。
        writer.commit()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        verify_host_store_v3_seed(cold)
        assert _writer(cold) == before
        assert cold.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)


def _coherently_reseal_bad_admin(
    receipt: archive.HostStoreOperationReceiptV1, variant: str,
) -> archive.HostStoreOperationReceiptV1:
    """造外层仍合法的单项 B1a 违反，从而确切到达物理写前校验。

    Args:
        receipt: 来自当前实际 CURRENT_FIVE preimage 的真实合成 ADMIN1。
        variant: 要破坏的一个原约束。
    Returns:
        已经重封且 A0 自身合法的异常 receipt。
    Raises:
        ValueError: 未知变体或原 A0 实际不一致。
    """
    fields = list(receipt.body.fields)
    request = contract.decode_host_store_admin_initialize_request_v1(cast(bytes, fields[7]))
    result = contract.decode_host_store_admin_initialized_result_v1(cast(bytes, fields[15]))
    if variant in ("action", "execution", "prepared", "pre-root"):
        match variant:
            case "action":
                request = replace(request, action=2)
            case "execution":
                request = replace(request, cutover_execution_id=b"\xdf" * 16)
            case "prepared":
                request = replace(request, accepted_prepared_record_sha256=b"\xdf" * 32)
            case _:
                request = replace(request, original_predecessor_root=b"\xdf" * 32)
        raw_request = contract.encode_host_store_admin_initialize_request_v1(request)
        fields[6:9] = (
            sha256(raw_request).digest(), raw_request,
            contract._host_store_admin_initialize_semantic_key_v1(
                request, result.original_capability_record_sha256, result.original_nonce_sha256,
            ),
        )
    elif variant in ("post-root", "post-manifest"):
        if variant == "post-root":
            result = replace(result, post_business_root=b"\xdf" * 32)
        else:
            result = replace(result, post_activation_manifest_sha256=b"\xdf" * 32)
        raw_result = contract.encode_host_store_admin_initialized_result_v1(result)
        fields[14:16] = (sha256(raw_result).digest(), raw_result)
    elif variant == "opaque-request":
        fields[6], fields[7] = sha256(b"x").digest(), b"x"
    elif variant == "opaque-result":
        fields[14], fields[15] = sha256(b"x").digest(), b"x"
    else:
        key = {"request-sha": 6, "semantic": 8, "result-sha": 14}[variant]
        fields[key] = b"\xdf" * 32
    sealed = _CODEC.seal(archive.HostStoreOperationReceiptBodyV1(tuple(fields)))
    assert _CODEC.decode_receipt(_CODEC.encode_receipt(sealed)) == sealed
    return sealed


@pytest.mark.parametrize("variant", (
    "opaque-request", "opaque-result", "request-sha", "result-sha", "semantic", "action",
    "execution", "prepared", "pre-root", "post-root", "post-manifest", "writer-manifest", "writer-monotonic",
))
def test_admin_atomic_rejects_resealed_b1a_or_writer_drift_before_dml(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, variant: str,
) -> None:
    """在实际合成 genesis 的同一真实事务先证原载荷，再确认变造零写。

    Args:
        legacy: 确切原五表和原迁移的合成范围。
        golden: 已封原 A0 结构字节见证。
        tmp_path: 测试独占的真实 SQLite 文件目录。
        variant: 一项重封的内部载荷或后置 writer 漂移。
    Returns:
        无。
    Raises:
        AssertionError: 漂移被误接受，或门限被更早不相干条件掩盖。
    """
    _, directory, scope = legacy
    with closing(sqlite3.connect(tmp_path / "legacy.sqlite", isolation_level=None)) as writer:
        _, _, original = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        if variant.startswith("writer-"):
            projection = _physical_append_projection(before, original)
            if variant == "writer-manifest":
                projection = replace(projection, after=replace(projection.after, activation_manifest_sha256=b"\xdf" * 32))
            else:
                projection = replace(projection, after=replace(projection.after, last_clock_monotonic_us=2))
        else:
            projection = _physical_append_projection(before, _coherently_reseal_bad_admin(original, variant))
        trace: list[str] = []
        writer.set_trace_callback(trace.append)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._persist_host_store_open_append_v1(writer, projection)
        finally:
            writer.set_trace_callback(None)
        assert not any(_is_receipt_insert(sql) or _is_writer_update(sql) or
                       _normalized_sql(sql).startswith("savepoint ") for sql in trace)
        assert writer.in_transaction and _writer(writer) == before
        assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
        # 同一实际已重建 file/connection 的未改候选是正向控制。
        broker._persist_host_store_open_append_v1(writer, _physical_append_projection(before, original))
        assert _load_scoped_receipt(writer, _synthetic_expected_manifest()) == original
        writer.rollback()


@pytest.mark.parametrize("dirty", ("ghost-sealed", "nonzero-last-transaction"))
def test_admin_atomic_exact_seed_rejects_physically_valid_dirty_genesis(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, dirty: str,
) -> None:
    """原 DDL 允许的脏 seed 不能越过完整真实 genesis oracle。

    Args:
        legacy: 临时源、原五表与独立保存的迁移 scope。
        golden: 用于结构模板的原字节。
        tmp_path: 当前测试独占文件路径。
        dirty: 原子写必须拒绝的物理合法但语义非法前驱。
    Returns:
        无。
    Raises:
        AssertionError: dirty fixture 没到达实际完整 seed，或写入越权。
    """
    _, directory, scope = legacy
    with closing(sqlite3.connect(tmp_path / "legacy.sqlite", isolation_level=None)) as writer:
        _, _, receipt = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        projection = _physical_append_projection(before, receipt)
        if dirty == "ghost-sealed":
            writer.execute(
                """INSERT INTO main.host_store_receipt_segments VALUES
                   (1,1,1,1,602,146,182,?,?,?, ?,930,'SEALED',1,?)""",
                tuple(bytes((index,)).hex() * 32 for index in range(1, 6)),
            )
            assert _writer(writer) == before
            assert writer.execute("SELECT count(*) FROM main.host_store_receipt_segments").fetchone() == (1,)
        else:
            writer.execute("UPDATE main.host_store_writer_state SET last_transaction_sha256=?", ("a" * 64,))
        verify_host_store_v3_catalog(writer)
        assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
        assert writer.execute("PRAGMA main.integrity_check").fetchall() == [("ok",)]
        with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_V3_SEED_DRIFT$"):
            verify_host_store_v3_seed(writer)
        trace: list[str] = []
        writer.set_trace_callback(trace.append)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._persist_host_store_open_append_v1(writer, projection)
        finally:
            writer.set_trace_callback(None)
        assert not any(_is_receipt_insert(sql) or _is_writer_update(sql) or
                       _normalized_sql(sql).startswith("savepoint ") for sql in trace)
        assert writer.in_transaction
        assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
        writer.rollback()


def test_admin_atomic_accepts_native_count_changes_on(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
) -> None:
    """保留 SQLite count_changes=ON 的实际更新并核对完整写回，随后根回滚。

    Args:
        legacy: 合成有效旧库及 scope。
        golden: 原 A0 结构字段向量。
        tmp_path: 当前临时 SQLite 文件。
    Returns:
        无。
    Raises:
        AssertionError: SQLite 行数读法或原根原子性漂移。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        roots, _, receipt = _cached_native_source(writer, directory, scope, golden)
        writer.execute("PRAGMA count_changes=ON")
        assert writer.execute("PRAGMA count_changes").fetchone() == (1,)
        projection = _physical_append_projection(_writer(writer), receipt)
        broker._persist_host_store_open_append_v1(writer, projection)
        assert writer.in_transaction and _writer(writer) == projection.after
        assert writer.execute("PRAGMA count_changes").fetchone() == (1,)
        assert _load_scoped_receipt(writer, _synthetic_expected_manifest()) == receipt
        writer.rollback()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        assert cold.execute("PRAGMA main.user_version").fetchone() == (0,)
        assert rebuild._observe_first_admin_legacy_predecessor_v1(cold) == roots
        assert cold.execute(
            "SELECT count(*) FROM main.sqlite_schema WHERE name='host_store_operation_receipts'",
        ).fetchone() == (0,)


def test_admin_atomic_denied_savepoint_unwind_requires_discard(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
) -> None:
    """否决真实 CAS 后再次否决局部回滚，原写连接必须废弃才能读取稳定种子。

    Args:
        legacy: 合成旧库及独立原迁移 scope。
        golden: 原 A0 固定字段向量。
        tmp_path: 测试独占的实际 SQLite 文件目录。
    Returns:
        无。
    Raises:
        AssertionError: 原生拒绝未按顺序到达或废弃后留下孤立写。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as writer:
        _, _, receipt = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        projection = _physical_append_projection(before, receipt)
        # 仅此 synthetic 故障先持久化 seed，使独立连接可以验证“留下一条孤本”的风险。
        writer.commit()
        _begin_admin_fixture(writer)
        traces: list[str] = []
        refused: list[str] = []

        def deny(action: int, table: str | None, name: str | None, database: str | None, source: str | None) -> int:
            """依次拒绝已达的 native CAS 与原保存点的清理。

            Args:
                action: SQLite 正在编译的原生事件类型。
                table: UPDATE 目标表或 SAVEPOINT 动作。
                name: 物理列名或保存点名。
                database: 原生 schema。
                source: SQLite 触发器/视图来源。
            Returns:
                该真实 SQLite 动作的许可结果。
            Raises:
                无。
            """
            if action == sqlite3.SQLITE_UPDATE and table == "host_store_writer_state" and database == "main":
                if any(map(_is_receipt_insert, traces)):
                    refused.append("cas")
                    return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_SAVEPOINT and table == "ROLLBACK" and name == "dayu_host_store_open_receipt_append_v1":
                refused.append("unwind")
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        writer.set_trace_callback(traces.append)
        writer.set_authorizer(deny)
        with pytest.raises(
            broker._HostStoreOpenAppendConnectionUnusableError,
            match="^HOST_STORE_OPEN_RECEIPT_APPEND_CONNECTION_UNUSABLE$",
        ):
            broker._persist_host_store_open_append_v1(writer, projection)
        assert refused == ["cas", "unwind"]
        assert writer.in_transaction
        # 保持连接不可用，退出 closing 直接丢弃根，绝不尝试提交。
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        verify_host_store_v3_seed(cold)
        assert _writer(cold) == before
        assert cold.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)


_ROTATION_ID = "INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1"
_RECEIPT_SCHEMA_INVALID = "^HOST_STORE_OPERATION_RECEIPT_SCHEMA_INVALID$"
_PREPARE_BOOT = b"b" * 16
_PREPARE_UTC = 1_700_000_000_000_001
_PREPARE_KEY_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_ROTATION_PREPARE_KEY_V1"
_PREPARE_STATE_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_ROTATION_PREPARE_STATE_V1"
_A0_DOMAIN = b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1"


def _prepare_wire_head(major: int, value: int) -> bytes:
    """独立编码有界 CBOR 头，避免使用被验的产品编码。

    Args:
        major: CBOR 原类型。
        value: 该值或长度。
    Returns:
        最短合法 CBOR 头。
    Raises:
        AssertionError: 测试超出本整数域。
    """
    if value < 24:
        return bytes(((major << 5) + value,))
    for width, minor in ((1, 24), (2, 25), (4, 26), (8, 27)):
        if value < (1 << (8 * width)):
            return bytes(((major << 5) + minor,)) + value.to_bytes(width, "big")
    raise AssertionError("超出测试 CBOR 的整数域")


def _prepare_wire_map(values: tuple[archive.HostStoreReceiptScalarV1, ...]) -> bytes:
    """编码本测试持有的固定整数键和业务标量。

    Args:
        values: 从键 0 起连续排列的测试原值。
    Returns:
        CBOR map 的独立精确字节。
    Raises:
        AssertionError: 测试值超出 CBOR 范围。
    """
    fields = bytearray(_prepare_wire_head(5, len(values)))
    for index, value in enumerate(values):
        fields.extend(_prepare_wire_head(0, index))
        if value is None:
            fields.extend(b"\xf6")
        elif isinstance(value, int):
            fields.extend(_prepare_wire_head(0, value))
        else:
            raw = value.encode("ascii") if isinstance(value, str) else value
            fields.extend(_prepare_wire_head(3 if isinstance(value, str) else 2, len(raw)))
            fields.extend(raw)
    return bytes(fields)


def _independent_prepare_wire(
    before: contract.WriterRecordV1, sample: broker.HostStoreClockSampleV1, *, oi: int = 0, ti: int = 0,
) -> tuple[bytes, bytes, bytes]:
    """从具名事实独立创建冻结 request、result 和 A0 wrapper 字节。

    Args:
        before: 固定种子或测试已核 writer。
        sample: 用于预测的明确合成样本。
        oi: 原操作索引项。
        ti: 原状态索引项。
    Returns:
        两个业务 map 和完整 A0。
    Raises:
        AssertionError: 无法表达测试原值。
    """
    segment, first, epoch, count = (
        before.active_segment_id, before.active_segment_first_receipt_ordinal,
        before.writer_epoch, before.active_segment_receipt_count,
    )
    request_wire = _prepare_wire_map((
        1, segment, first, epoch, before.receipt_chain_head_sha256, before.active_segment_canonical_byte_count,
        before.active_segment_archive_index_byte_count, oi, ti, before.receipt_archive_root_sha256,
        before.activation_manifest_sha256, before.boot_id,
    ))
    request_sha = sha256(request_wire).digest()
    result_wire = _prepare_wire_map((1, request_sha, segment, first, epoch + 1, count + 1, 2))
    semantic = _golden_digest(_PREPARE_KEY_DOMAIN, _prepare_wire_map((1, segment)))
    pre_root = _golden_digest(_PREPARE_STATE_DOMAIN, _prepare_wire_map((1, request_sha, 1, epoch, count)))
    post_root = _golden_digest(_PREPARE_STATE_DOMAIN, _prepare_wire_map((1, request_sha, 2, epoch + 1, count + 1)))
    body = _prepare_wire_map((
        epoch + 1, segment, count + 1, _ROTATION_ID, 1, "INTERNAL",
        request_sha, request_wire, semantic, epoch, epoch + 1, pre_root, post_root,
        "ROTATION_PREPARED", sha256(result_wire).digest(), result_wire,
        before.activation_manifest_sha256, *((None,) * 82),
        before.boot_id, sample.boot_id, sample.utc_us, before.receipt_chain_head_sha256,
    ))
    return request_wire, result_wire, b"\xa2\x00" + body + b"\x01\x58\x20" + _golden_digest(_A0_DOMAIN, body)


def _prepare_active_prefix() -> contract.WriterRecordV1:
    """构造冻结后的 active 字节向量，没有安装或运行身份。

    Args:
        无。
    Returns:
        一个第一段已有 INIT 的纯向量。
    Raises:
        HostStoreOperationReadError: 固定或原 writer 约束漂移。
    """
    head, manifest = b"\xa1" * 32, b"\xa2" * 32
    return replace(
        _expected_admin_seed(), writer_epoch=1, boot_id=_PREPARE_BOOT,
        last_committed_utc_us=1, last_clock_monotonic_us=7, last_transaction_sha256=b"\xa3" * 32,
        activation_manifest_sha256=manifest, defining_receipt_segment_id=1, defining_receipt_ordinal=1,
        defining_receipt_sha256=head, active_segment_receipt_count=1, active_segment_canonical_byte_count=1094,
        active_segment_archive_index_byte_count=146, receipt_chain_head_sha256=head,
    )


def test_rotation_prepare_wire_golden_and_body_field_linkage() -> None:
    """比较短 canonical 业务值和整个 sealed A0，拒重封后的影子字段。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 字节、摘要、索引或业务关联漂移。
    """
    prefix = _prepare_active_prefix()
    sample = broker.HostStoreClockSampleV1(_PREPARE_BOOT, _PREPARE_UTC, prefix.last_clock_monotonic_us)
    request, result, wrapper = _independent_prepare_wire(prefix, sample)
    receipt = broker._seal_active_rotation_prepare_v1(
        prefix, operation_member_count=0, status_member_count=0, sample=sample,
        chain_boot_ids=frozenset((_PREPARE_BOOT,)),
    )
    parsed_request, parsed_result = broker._validate_rotation_prepare_receipt_v1(receipt)
    assert broker._encode_host_store_receipt_rotation_prepare_request_v1(parsed_request) == request
    assert broker._encode_host_store_receipt_rotation_prepared_result_v1(parsed_result) == result
    assert broker._decode_host_store_receipt_rotation_prepare_request_v1(request) == parsed_request
    assert broker._decode_host_store_receipt_rotation_prepared_result_v1(result) == parsed_result
    assert (len(request), len(result), len(wrapper)) == (143, 48, 858)
    assert _CODEC.encode_receipt(receipt) == wrapper
    assert sha256(request).hexdigest() == "596fcd02b432aae43530d7f3059ec984156e0ed15aa1ef310613eee615a8cde7"
    assert sha256(result).hexdigest() == "5f2861c9e164964180376459775973f515a41b225fb055320e5de00f11cc9144"
    assert receipt.body.fields[8] == bytes.fromhex("cd8de259a1dc7cc5063b6e0469780914b3108ba73e7cf66697c2499a35244e1a")
    assert receipt.receipt_sha256 == "d8ccc6f1a481e8456462562b68b31f6a6faa65e3a46acb349cddd861d749653c"
    members = _CODEC.index_members(receipt)
    assert len(members.identity) == 161 and members.operation is None and members.status is None
    for key, value in (
        (4, 2), (6, b"x" * 32), (8, b"x" * 32), (11, b"x" * 32), (12, b"x" * 32),
        (14, b"x" * 32), (16, b"x" * 32), (99, b"x" * 16), (102, b"x" * 32),
    ):
        changed = list(receipt.body.fields)
        changed[key] = value
        resealed = _CODEC.seal(archive.HostStoreOperationReceiptBodyV1(tuple(changed)))
        with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_RECEIPT_SCHEMA_INVALID):
            broker._validate_rotation_prepare_receipt_v1(resealed)


@pytest.mark.parametrize(("utc", "utc_width"), ((1, 1), (23, 1), (24, 2), (255, 2), (256, 3), (65535, 3),
                                                  (65536, 5), (2**32 - 1, 5), (2**32, 9), (253402300799999999, 9)))
def test_rotation_prepare_uses_minimal_actual_utc(utc: int, utc_width: int) -> None:
    """确保 PREPARE 原 UTC 跨过边界时，整个 A0 只改变实际的宽度。

    Args:
        utc: 可提交合成 UTC 样本。
        utc_width: 对应原 CBOR 整数宽度。
    Returns:
        无。
    Raises:
        AssertionError: UTC 被钳制、整数非最短或长度不协调。
    """
    prefix = _prepare_active_prefix()
    sample = broker.HostStoreClockSampleV1(_PREPARE_BOOT, utc, prefix.last_clock_monotonic_us)
    receipt = broker._seal_active_rotation_prepare_v1(
        prefix, operation_member_count=0, status_member_count=0, sample=sample, chain_boot_ids=frozenset((_PREPARE_BOOT,)),
    )
    wrapper = _CODEC.encode_receipt(receipt)
    assert receipt.body.fields[101] == utc
    assert wrapper == _independent_prepare_wire(prefix, sample)[2]
    assert len(wrapper) == 849 + utc_width


def test_rotation_prepare_rejects_noncanonical_or_unrealizable_payload(golden: archive_fixture._Fixture) -> None:
    """业务文法拒绝 A0 结构仍允许的旧一字节值及不合范围的语义。

    Args:
        golden: 原独立 A0 结构向量。
    Returns:
        无。
    Raises:
        AssertionError: 形状、几何或真假业务载荷产生混淆。
    """
    prefix = _prepare_active_prefix()
    sample = broker.HostStoreClockSampleV1(_PREPARE_BOOT, _PREPARE_UTC, prefix.last_clock_monotonic_us)
    request, result, _ = _independent_prepare_wire(prefix, sample)
    request_decode = broker._decode_host_store_receipt_rotation_prepare_request_v1
    result_decode = broker._decode_host_store_receipt_rotation_prepared_result_v1
    for decode, raw, last in ((request_decode, request, 11), (result_decode, result, 6)):
        for malformed in (
            b"\x00", raw + b"\x00", bytes((raw[0] - 1,)) + raw[1:], b"\xbf" + raw[1:] + b"\xff",
            raw[:2] + b"\x18\x01" + raw[3:], raw[:2] + b"\xf5" + raw[3:],
            raw[:3] + b"\x00" + raw[4:], raw[:1] + bytes((last,)) + raw[2:],
        ):
            with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_RECEIPT_SCHEMA_INVALID):
                decode(malformed)

    request_values: tuple[archive.HostStoreReceiptScalarV1, ...] = (
        1, 1, 1, 1, b"\xa1" * 32, 1094, 146, 0, 0, bytes(32), b"\xa2" * 32, _PREPARE_BOOT,
    )
    for key, value in (
        (1, 2), (2, 0), (3, 2**63 - 1), (4, b"x" * 31), (5, 601), (6, 0),
        (5, 2**30), (8, 1), (9, b"x" * 32), (10, bytes(32)), (11, bytes(16)),
    ):
        changed = request_values[:key] + (value,) + request_values[key + 1:]
        with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_RECEIPT_SCHEMA_INVALID):
            request_decode(_prepare_wire_map(changed))
    result_values: tuple[archive.HostStoreReceiptScalarV1, ...] = (1, sha256(request).digest(), 1, 1, 2, 2, 2)
    for key, value in ((1, b"x" * 31), (2, 0), (3, 3), (4, 2**63), (5, 3), (6, 1), (6, None)):
        changed = result_values[:key] + (value,) + result_values[key + 1:]
        with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_RECEIPT_SCHEMA_INVALID):
            result_decode(_prepare_wire_map(changed))

    placeholder = next(vector for vector in golden["vectors"] if vector["id"] == "internal-rotate")
    structurally_valid = archive_fixture._decode_golden(placeholder)
    assert len(_CODEC.encode_receipt(structurally_valid)) == 659
    with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_RECEIPT_SCHEMA_INVALID):
        broker._validate_rotation_prepare_receipt_v1(structurally_valid)


def test_rotation_prepare_active_clock_and_final_local_slot() -> None:
    """核合格 OPEN、跨 boot 规则和 65535→65536 的最大真实 wire 宽度。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: boot/段/epoch 边界或最大字段宽度漂移。
    """
    prefix = replace(
        _prepare_active_prefix(), active_segment_id=2**63 - 65538, active_segment_first_receipt_ordinal=2**63 - 65536,
        writer_epoch=2**63 - 2, active_segment_receipt_count=65535, active_segment_canonical_byte_count=1_000_000_000,
        active_segment_archive_index_byte_count=20_000_000, receipt_archive_root_sha256=b"r" * 32,
        last_committed_utc_us=100,
    )
    current = broker.HostStoreClockSampleV1(b"n" * 16, _PREPARE_UTC, 0)
    history = frozenset((_PREPARE_BOOT, b"h" * 16))
    receipt = broker._seal_active_rotation_prepare_v1(
        prefix, operation_member_count=65535, status_member_count=65535, sample=current, chain_boot_ids=history,
    )
    request, result, wrapper = _independent_prepare_wire(prefix, current, oi=65535, ti=65535)
    assert (len(request), len(result)) == (176, 76)
    assert _CODEC.encode_receipt(receipt) == wrapper
    assert (receipt.body.fields[0], receipt.body.fields[2]) == (2**63 - 1, 65536)
    for false_source in (
        _expected_admin_seed(), replace(prefix, receipt_rotation_state="ROTATING"),
        replace(prefix, writer_epoch=2**63 - 1, active_segment_receipt_count=65536),
    ):
        with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_RECEIPT_SCHEMA_INVALID):
            broker._seal_active_rotation_prepare_v1(
                false_source, operation_member_count=0, status_member_count=0, sample=current,
                chain_boot_ids=history if false_source.writer_epoch else frozenset(),
            )
    for wrong_sample in (
        broker.HostStoreClockSampleV1(_PREPARE_BOOT, _PREPARE_UTC, 6),
        broker.HostStoreClockSampleV1(current.boot_id, 0, 0),
        broker.HostStoreClockSampleV1(current.boot_id, 99, 0),
        broker.HostStoreClockSampleV1(b"h" * 16, _PREPARE_UTC, 0),
    ):
        with pytest.raises(broker.HostStoreWriterClockError):
            broker._seal_active_rotation_prepare_v1(
                prefix, operation_member_count=65535, status_member_count=65535, sample=wrong_sample, chain_boot_ids=history,
            )


@pytest.mark.parametrize("inject_failure", (False, True), ids=("measured-commit", "injected-no-write"))
def test_admin_atomic_requires_actual_prepare_capacity_before_savepoint(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, inject_failure: bool,
) -> None:
    """用真实 SQLite、原 C 和独立段 bytes 核强制容量路径及顺序。

    Args:
        legacy: 原 CURRENT_FIVE 合成独立库以及自有旧 scope。
        golden: 独立 A0 字段规范。
        tmp_path: 本次 isolated SQLite 文件父目录。
        monkeypatch: 只观察真实 serializer 并注入单一受控失败。
        inject_failure: 原物理紧凑 INIT 未超限，用此控制只核拒绝 wiring。
    Returns:
        无。
    Raises:
        AssertionError: A0 wire、真物理计数、预留调用顺序或事务持久性漂移。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    events: list[str] = []
    original = _CODEC.project_verified_writer_open_capacity
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        roots, backup, receipt = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        assert before == _expected_admin_seed()
        assert writer.execute("SELECT receipt_ordinal FROM main.host_store_operation_receipts").fetchall() == []
        assert writer.execute("SELECT segment_id FROM main.host_store_receipt_segments").fetchall() == []
        projection = _physical_append_projection(before, receipt)
        after = projection.after
        sample = broker.HostStoreClockSampleV1(after.boot_id, after.last_committed_utc_us, after.last_clock_monotonic_us)
        independent = (_independent_prepare_wire(before, sample), _independent_prepare_wire(after, sample))
        admin_request, admin_result = receipt.body.fields[7], receipt.body.fields[15]
        assert isinstance(admin_request, bytes) and isinstance(admin_result, bytes)
        assert (len(admin_request), len(admin_result)) == (130, 320)
        assert (len(_CODEC.encode_receipt(receipt)), _CODEC.measure_index_bytes(receipt)) == (1094, 146)
        preflight = broker._project_first_admin_open_capacity_v1(projection, sample, prior=(), open_receipts=iter(()))
        assert preflight.lineage == archive.HostStoreReceiptArchiveWriterBootLineageV1(0, bytes(32), bytes(16), 0, frozenset())
        assert preflight.capacity.actual_max_fit == 1 and preflight.capacity.projected_totals == (1198, 2441)

        def observe(
            state: archive.HostStoreReceiptArchiveOpenStateV1,
            candidates: tuple[archive.HostStoreReceiptArchiveCandidateV1, ...],
            prepare_after_prefix: tuple[archive.HostStoreOperationReceiptV1, ...], *,
            prior: tuple[archive.HostStoreReceiptArchiveSegmentV1, ...],
            open_receipts: Iterable[archive.HostStoreOperationReceiptV1], writer_last_committed_utc_us: int,
        ) -> archive.HostStoreReceiptArchiveVerifiedWriterOpenV1:
            """观察同一原 native transaction 的真实联合容量调用。

            Args:
                state: 来自当前 SQLite 的起点状态。
                candidates: 原真实 B1a 业务回执。
                prepare_after_prefix: 两个精确非写入还原的 PREPARE。
                prior: 本次实际 empty SEALED 事实。
                open_receipts: 本次实际 empty live 流。
                writer_last_committed_utc_us: 原 seed UTC。
            Returns:
                原真实联合计算结果。
            Raises:
                HostStoreReceiptArchiveError: 有意注入以测试失败前没有写。
            """
            events.append("capacity-entered")
            assert writer.in_transaction and state.receipt_count == 0 and writer_last_committed_utc_us == 0
            assert candidates == (archive.HostStoreReceiptArchiveCandidateV1(receipt),) and prior == ()
            assert tuple(_CODEC.encode_receipt(value) for value in prepare_after_prefix) == tuple(
                wire for _, _, wire in independent
            )
            first, second = prepare_after_prefix
            expected = (_CODEC.build_segment((first,)).byte_counts.archive_bytes,
                        _CODEC.build_segment((receipt, second)).byte_counts.archive_bytes)
            assert (len(independent[0][0]), len(independent[0][1])) == (140, 48)
            assert first.receipt_sha256 == "0d477bcb19adf974b3c64c62d019bb90b1c7736b91b3fdbc7887aa21021be68a"
            assert expected == (1198, 2441)
            observed = original(
                state, candidates, prepare_after_prefix, prior=prior, open_receipts=open_receipts,
                writer_last_committed_utc_us=writer_last_committed_utc_us,
            )
            assert observed == preflight and observed.capacity.projected_totals == expected
            if inject_failure:
                raise archive.HostStoreReceiptArchiveError("HOST_STORE_RECEIPT_SEGMENT_BYTE_CAPACITY_INVALID")
            events.append("capacity-finished")
            return observed

        monkeypatch.setattr(_CODEC, "project_verified_writer_open_capacity", staticmethod(observe))
        writer.set_trace_callback(events.append)
        try:
            if inject_failure:
                with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                    broker._persist_host_store_open_append_v1(writer, projection)
                assert writer.in_transaction and _writer(writer) == before
                assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
                writer.rollback()
            else:
                broker._persist_host_store_open_append_v1(writer, projection)
                assert _writer(writer) == after
                writer.commit()
        finally:
            writer.set_trace_callback(None)

    savepoints = [index for index, sql in enumerate(events) if _normalized_sql(sql).startswith("savepoint ")]
    inserts = [index for index, sql in enumerate(events) if _is_receipt_insert(sql)]
    updates = [index for index, sql in enumerate(events) if _is_writer_update(sql)]
    assert events.count("capacity-entered") == 1
    if inject_failure:
        assert not savepoints and not inserts and not updates and "capacity-finished" not in events
    else:
        assert len(savepoints) == len(inserts) == len(updates) == 1
        assert events.index("capacity-finished") < savepoints[0] < inserts[0] < updates[0]

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        if inject_failure:
            assert cold.execute("PRAGMA main.user_version").fetchone() == (0,)
            assert rebuild._observe_first_admin_legacy_predecessor_v1(cold) == roots
        else:
            assert rebuild._observe_first_admin_legacy_projection_v1(cold, directory, scope) == (backup, roots)
            assert _load_scoped_receipt(cold, _synthetic_expected_manifest()) == receipt and _writer(cold) == after
            assert cold.execute("SELECT operation_id FROM main.host_store_operation_receipts").fetchall() == [
                ("ADMIN_INITIALIZE_OR_VERIFY_V3",),
            ]
            assert cold.execute("SELECT segment_id FROM main.host_store_receipt_segments").fetchall() == []


def test_admin_capacity_rejects_candidate_clock_and_source_drift(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
) -> None:
    """拒绝假的 INIT after、sample、live/SEALED，不改变原 SQLite 根。

    Args:
        legacy: 本次实际 CURRENT_FIVE 和合成 scope。
        golden: 原 A0 结构模板。
        tmp_path: 隔离合成 SQLite 父目录。
    Returns:
        无。
    Raises:
        AssertionError: 丢失物理源、候选、时钟的核对。
    """
    _, directory, scope = legacy
    with closing(sqlite3.connect(tmp_path / "legacy.sqlite", isolation_level=None)) as writer:
        _, _, receipt = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        projection = _physical_append_projection(before, receipt)
        after = projection.after
        sample = broker.HostStoreClockSampleV1(after.boot_id, after.last_committed_utc_us, after.last_clock_monotonic_us)
        mismatched = replace(projection, after=replace(
            after, active_segment_canonical_byte_count=after.active_segment_canonical_byte_count + 1,
        ))
        project = broker._project_first_admin_open_capacity_v1
        with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
            project(mismatched, sample, prior=(), open_receipts=())
        with pytest.raises(broker.HostStoreWriterClockError):
            project(projection, replace(sample, monotonic_us=sample.monotonic_us + 1), prior=(), open_receipts=())
        with pytest.raises(archive.HostStoreReceiptArchiveError):
            project(projection, sample, prior=(), open_receipts=iter((receipt,)))
        # 这种纯构建段拥有字节而没有实际 SEALED checkpoint，不能作为历史。
        with pytest.raises(archive.HostStoreReceiptArchiveError):
            project(projection, sample, prior=(_CODEC.build_segment((receipt,)),), open_receipts=())
        assert writer.in_transaction and _writer(writer) == before
        assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
        writer.rollback()


class _UnexpectedWriterComparison:
    """错误型 before 值的反射比较，一旦执行就暴露边界错误。"""


def _deny_writer_comparison(sentinel: _UnexpectedWriterComparison, compared: contract.WriterRecordV1) -> bool:
    """在受保护原 writer 到达错误类型时立即使测试失败。

    Args:
        sentinel: 仅用于注入的错误型 before 值。
        compared: 仅本故障注入中的原 writer 实例。
    Returns:
        无比较结果。
    Raises:
        AssertionError: 错误值跨越了名义类型校验。
    """
    raise AssertionError(f"{type(sentinel).__name__} 反射比较读取真实 writer epoch {compared.writer_epoch}")


def test_admin_append_rejects_wrong_before_type_before_sql_or_comparison(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """保证错误型 before 对象不触发反射比较或任何 SQLite 原语。

    Args:
        legacy: 合成原五表和真实旧 scope。
        golden: 原 A0 字段向量。
        tmp_path: 隔离 SQLite 根目录。
        monkeypatch: 将受控反射比较限制在此测试。
    Returns:
        无。
    Raises:
        AssertionError: 比较、SQL 或原状态发生非预期变化。
    """
    monkeypatch.setattr(_UnexpectedWriterComparison, "__eq__", _deny_writer_comparison)
    _, directory, scope = legacy
    with closing(sqlite3.connect(tmp_path / "legacy.sqlite", isolation_level=None)) as writer:
        _, _, receipt = _cached_native_source(writer, directory, scope, golden)
        before = _writer(writer)
        valid = _physical_append_projection(before, receipt)
        sentinel = cast(contract.WriterRecordV1, _UnexpectedWriterComparison())
        with pytest.raises(AssertionError, match="反射比较读取真实 writer epoch 0"):
            _ = before != sentinel
        wrong = replace(valid, before=sentinel)
        trace: list[str] = []
        writer.set_trace_callback(trace.append)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._persist_host_store_open_append_v1(writer, wrong)
        finally:
            writer.set_trace_callback(None)
        assert trace == []
        assert writer.in_transaction and _writer(writer) == before
        assert writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)
        writer.rollback()


_ROTATION_T_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_ROTATION_PREPARE_TRANSACTION_V1"
_ROTATION_RECEIPT_COLUMN_SQL = ", ".join(archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1)


def _native_rotation_init(
    source: Path, directory: Path, scope: LegacyMigrationReceiptScope, golden_doc: archive_fixture._Fixture,
) -> tuple[LegacyHostStoreContentRoots, archive.HostStoreOperationReceiptV1, contract.WriterRecordV1]:
    """在真实当前五表上提交原 INIT，返回独立原证据和实际 prior W19。

    Args:
        source: 当前测试独占的真实 SQLite 文件。
        directory: 原 C 所属证据目录。
        scope: 已绑定的原测试文件锁。
        golden_doc: 原 A0 模板。
    Returns:
        真五表根、原 A0、提交后的完整十九列。
    Raises:
        sqlite3.Error: 原迁移或实际提交失败。
    """
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        roots, _, initialization = _cached_native_source(writer, directory, scope, golden_doc)
        projection = _physical_append_projection(_writer(writer), initialization)
        broker._persist_host_store_open_append_v1(writer, projection)
        assert _writer(writer) == projection.after
        writer.commit()
    return roots, initialization, projection.after


def _independent_rotation_t(receipt_sha256: bytes, monotonic_us: int) -> bytes:
    """从独立 CBOR 计算 PREPARE 的物理 writer T。

    Args:
        receipt_sha256: 原 PREPARE sealed Body SHA。
        monotonic_us: 原同次单调微秒。
    Returns:
        独立域分隔摘要。
    Raises:
        AssertionError: 合成输入超原 CBOR 整数范围。
    """
    return _golden_digest(_ROTATION_T_DOMAIN, _prepare_wire_map((1, receipt_sha256, monotonic_us)))


def _expected_rotation_after(
    before: contract.WriterRecordV1, prepared: archive.HostStoreOperationReceiptV1, sample: broker.HostStoreClockSampleV1,
) -> contract.WriterRecordV1:
    """根据合成前驱和原实际回执独立重建转换后的完整 W19。

    Args:
        before: 原真实物理已提交 OPEN。
        prepared: 原确定性 PREPARE。
        sample: 本次模拟的同一实际业务时间坐标。
    Returns:
        由 before 保留不涉及字段后的 exact ROTATING 投影。
    Raises:
        HostStoreOperationReadError: 测试原 after 超 schema。
    """
    digest = bytes.fromhex(prepared.receipt_sha256)
    return replace(
        before, writer_epoch=before.writer_epoch + 1, boot_id=sample.boot_id, last_committed_utc_us=sample.utc_us,
        last_clock_monotonic_us=sample.monotonic_us, last_transaction_sha256=_independent_rotation_t(digest, sample.monotonic_us),
        active_segment_receipt_count=before.active_segment_receipt_count + 1,
        active_segment_canonical_byte_count=before.active_segment_canonical_byte_count + len(_CODEC.encode_receipt(prepared)),
        active_segment_archive_index_byte_count=before.active_segment_archive_index_byte_count + _CODEC.measure_index_bytes(prepared),
        receipt_chain_head_sha256=digest, receipt_rotation_state="ROTATING",
    )


def _rotation_sample(before: contract.WriterRecordV1, *, reboot: bool = False) -> broker.HostStoreClockSampleV1:
    """构造严格 typed 的同 boot／真实新 boot 合成测试坐标。

    Args:
        before: 持久原前驱。
        reboot: 是否模拟新 boot 且允许更低 mono。
    Returns:
        宿主原 guard 使用的结构样本。
    Raises:
        HostStoreWriterClockError: 测试原时钟非法。
    """
    return broker.HostStoreClockSampleV1(
        b"r" * 16 if reboot else before.boot_id, before.last_committed_utc_us + 1,
        0 if reboot else before.last_clock_monotonic_us + 1,
    )


def _load_rotation_rows(
    connection: sqlite3.Connection, expected_m: bytes,
) -> tuple[archive.HostStoreOperationReceiptV1, ...]:
    """在新真实读连接独立还原当前窗口的所有短物理回执。

    Args:
        connection: 真实冷读连接。
        expected_m: 独立合成 M。
    Returns:
        排序后的完整原 106 映射。
    Raises:
        sqlite3.Error 或 HostStoreOperationReceiptSchemaError: 原物理目录或值失配。
    """
    columns = archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
    return tuple(
        _CODEC.read_physical_row(dict(zip(columns, row, strict=True)), expected_post_activation_sha256=expected_m.hex())
        for row in connection.execute(
            "SELECT " + _ROTATION_RECEIPT_COLUMN_SQL + " FROM main.host_store_operation_receipts ORDER BY receipt_ordinal",
        )
    )


def _first_rotation_cut_child() -> None:
    """从真实新进程在 REPOSITORY 物理切点断开，不产生业务 ACK。

    Args:
        无。argv 持有独立合成文件目录、scope 和切点。
    Returns:
        无。
    Raises:
        AssertionError: 没有实际达到切点，必须以错误终止。
    """
    import fcntl

    source, evidence, lock_path, migration, nonce, cut = sys.argv[1:]
    lock = os.open(lock_path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(lock)
        scope = LegacyMigrationReceiptScope(UUID(migration), info.st_dev, info.st_ino, bytes.fromhex(nonce))
        with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as writer:
            _begin_admin_fixture(writer)
            backup, prior = _load_verified_preimage(writer, Path(evidence), scope)
            assert prior.catalog_sha256 == _CATALOG.hex()
            roots = LegacyHostStoreContentRoots(LegacyHostStoreCatalog.CURRENT_FIVE, _CATALOG, prior.table_roots)
            golden_doc = cast(archive_fixture._Fixture, loads(archive_fixture._FIXTURE.with_suffix(".json").read_bytes()))
            original = _make_admin_receipt(golden_doc, roots=roots, backup=backup)
            sample = _rotation_sample(_writer(writer))
            writes: list[str] = []

            def trace(statement: str) -> None:
                """在后继语句到达后确认实际前条写入，再执行子进程切点。

                Args:
                    statement: 实际 SQLite trace。
                Returns:
                    无。
                Raises:
                    无。
                """
                if _is_receipt_insert(statement):
                    writes.append("insert")
                if _is_writer_update(statement) and writes == ["insert"]:
                    if cut == "insert":
                        os._exit(92)
                    writes.append("cas")
                if cut == "cas" and writes == ["insert", "cas"] and (
                    _normalized_sql(statement).startswith("select ") and " from main.host_store_" in _normalized_sql(statement)
                ):
                    os._exit(93)

            writer.set_trace_callback(trace)
            prepared = broker._persist_host_store_first_segment_rotation_prepare_v1(
                writer, sample, expected_initialization=original,
            )
            writer.set_trace_callback(None)
            assert cut == "commit" and writes == ["insert", "cas"] and writer.in_transaction
            assert prepared.body.fields[3] == _ROTATION_ID and _writer(writer).receipt_rotation_state == "ROTATING"
            writer.commit()
            os._exit(94)
    finally:
        os.close(lock)


@pytest.mark.parametrize(("cut", "exit_code"), (("insert", 92), ("cas", 93), ("commit", 94)))
@pytest.mark.skipif(os.name != "posix", reason="独立进程切点复用真实本地文件锁")
def test_rotation_prepare_native_cut_and_no_ack_cold_readback(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, cut: str, exit_code: int,
) -> None:
    """真实断连切点只留下原 OPEN 或已提交的唯一 ROTATING。

    Args:
        legacy: 独占真实合成旧五表及迁移 scope。
        golden: 原 A0 fixture。
        tmp_path: 当前真实 SQLite 和原锁父目录。
        cut: 实际进程退出点。
        exit_code: 只有到达指定实际阶段才记录的原状态码。
    Returns:
        无。
    Raises:
        AssertionError: 原子断连、回放或物理冷读失配。
    """
    _, directory, scope = legacy
    source, lock = tmp_path / "legacy.sqlite", tmp_path / "maintenance.lock"
    ro = source.as_uri() + "?mode=ro"
    roots, initialization, before = _native_rotation_init(source, directory, scope, golden)
    sample = _rotation_sample(before)
    expected = _CODEC.decode_receipt(_independent_prepare_wire(before, sample)[2])
    child = subprocess.run(
        (
            sys.executable, "-B", "-c",
            "from tests.application.test_host_store_v3_first_admin_preimage import _first_rotation_cut_child;"
            "_first_rotation_cut_child()",
            str(source), str(directory), str(lock), str(scope.migration_id), scope.fence_nonce.hex(), cut,
        ),
        check=False, capture_output=True, timeout=15,
    )
    assert child.returncode == exit_code, child.stderr.decode()
    assert child.stdout == child.stderr == b""

    if cut != "commit":
        with closing(sqlite3.connect(ro, uri=True)) as cold:
            _start_read(cold)
            assert broker._read_host_store_first_segment_rotation_prepare_v1(cold, expected_initialization=initialization) is None
            assert (_writer(cold), _load_rotation_rows(cold, before.activation_manifest_sha256)) == (before, (initialization,))
        with closing(sqlite3.connect(source, isolation_level=None)) as retry:
            _begin_admin_fixture(retry)
            assert broker._persist_host_store_first_segment_rotation_prepare_v1(
                retry, sample, expected_initialization=initialization,
            ) == expected
            retry.commit()

    for _ in range(2):
        with closing(sqlite3.connect(ro, uri=True)) as cold:
            _start_read(cold)
            recovered = broker._read_host_store_first_segment_rotation_prepare_v1(cold, expected_initialization=initialization)
            assert recovered == expected
            assert _load_rotation_rows(cold, before.activation_manifest_sha256) == (initialization, expected)
            assert _writer(cold) == _expected_rotation_after(before, expected, sample)
            _, durable = _load_verified_preimage(cold, directory, scope)
            assert durable.catalog_sha256 == roots.catalog_sha256.hex() and durable.table_roots == roots.tables
            assert cold.execute("SELECT segment_id FROM main.host_store_receipt_segments").fetchall() == []
            assert cold.total_changes == 0
    with closing(sqlite3.connect(source, isolation_level=None)) as duplicate:
        _begin_admin_fixture(duplicate)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
            broker._persist_host_store_first_segment_rotation_prepare_v1(
                duplicate, _rotation_sample(before, reboot=True), expected_initialization=initialization,
            )
        assert duplicate.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (2,)
        duplicate.rollback()


def _stage_rotation_history_row(
    writer: sqlite3.Connection, before: contract.WriterRecordV1, receipt: archive.HostStoreOperationReceiptV1,
) -> contract.WriterRecordV1:
    """只用于前缀拒绝的合成原生数据植入，保留其确实满足实际 DDL 的形状。

    Args:
        writer: 当前测试独占的真实写连接。
        before: 植入前的实际原 OPEN。
        receipt: 本次实际 BLOB 的 independently sealed A0。
    Returns:
        满足目录与通用几何的植入后 W19。
    Raises:
        sqlite3.Error: 物理测试行不满足真实表。
    """
    physical = _CODEC.project_physical_row(receipt)
    writer.execute(
        f"INSERT INTO main.host_store_operation_receipts ({_ROTATION_RECEIPT_COLUMN_SQL}) VALUES ("
        + ",".join("?" for _ in physical) + ")",
        physical,
    )
    observed_sample = _rotation_sample(before)
    mutated = replace(_expected_rotation_after(before, receipt, observed_sample), receipt_rotation_state="OPEN")
    writer.execute(
        """UPDATE main.host_store_writer_state SET writer_epoch=?,last_committed_utc_us=?,last_clock_monotonic_us=?,
                last_transaction_sha256=?,active_segment_receipt_count=?,active_segment_canonical_byte_count=?,
                active_segment_archive_index_byte_count=?,receipt_chain_head_sha256=? WHERE singleton_id=1""",
        (
            mutated.writer_epoch, mutated.last_committed_utc_us, mutated.last_clock_monotonic_us,
            mutated.last_transaction_sha256.hex(), mutated.active_segment_receipt_count,
            mutated.active_segment_canonical_byte_count, mutated.active_segment_archive_index_byte_count,
            mutated.receipt_chain_head_sha256.hex(),
        ),
    )
    assert _writer(writer) == mutated
    return mutated


@pytest.mark.parametrize(
    ("operation", "version"), (
        ("RUN_CREATE_V1", 1), ("UNKNOWN_MUTATION_ID", 1), ("SCHEMA_VERIFY_V3", 1),
        ("ADMIN_INITIALIZE_OR_VERIFY_V3", 1), (_ROTATION_ID, 1), ("RUN_CREATE_V1", 2),
        ("RUN_CANCEL_REQUEST_V1", 1), ("SESSION_CLEAR_INTENT_BEGIN_V1", 1),
    ),
)
def test_rotation_prepare_reads_actual_mutation_roles_in_prefix(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, operation: str, version: int,
) -> None:
    """精确的原 ID/版本/成员类型验证在实际全物理前缀先于任何写。

    Args:
        legacy: 独占的真实旧库和迁移证据目录。
        golden: 原 A0 fixture。
        tmp_path: 当前实际文件。
        operation: 植入的完整 B0 语义 ID。
        version: 植入的该 op 版本。
    Returns:
        无。
    Raises:
        AssertionError: 实际历史根、拒绝时序或前缀资格漂移。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    _, initialization, before = _native_rotation_init(source, directory, scope, golden)
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        _begin_admin_fixture(writer)
        previous = _rotation_sample(before)
        if operation == _ROTATION_ID:
            fake = _CODEC.decode_receipt(_independent_prepare_wire(before, previous)[2])
            _code_fields = list(fake.body.fields)
            _code_fields[8] = b"q" * 32
        else:
            template_id = {
                "RUN_CANCEL_REQUEST_V1": "run-cancel-applied", "SESSION_CLEAR_INTENT_BEGIN_V1": "clear-begin-history",
            }.get(operation, "run-create")
            template = archive_fixture._decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == template_id))
            _code_fields = list(template.body.fields)
            _code_fields[:10] = (
                2, 1, 2, operation, version, "MUTATION", sha256(b"Q").digest(), b"Q", b"q" * 32, 1,
            )
            _code_fields[10] = 2
            _code_fields[14:17] = (sha256(b"Z").digest(), b"Z", before.activation_manifest_sha256)
            _code_fields[99:103] = (before.boot_id, previous.boot_id, previous.utc_us, before.receipt_chain_head_sha256)
        intermediate = _CODEC.seal(archive.HostStoreOperationReceiptBodyV1(tuple(_code_fields)))
        inserted = _stage_rotation_history_row(writer, before, intermediate)
        verify_host_store_v3_catalog(writer)
        identity = _CODEC.index_members(intermediate)
        assert (identity.operation is not None) == (operation in ("RUN_CANCEL_REQUEST_V1", "SESSION_CLEAR_INTENT_BEGIN_V1"))
        assert (identity.status is not None) == (operation == "SESSION_CLEAR_INTENT_BEGIN_V1")
        assert _load_rotation_rows(writer, before.activation_manifest_sha256) == (initialization, intermediate)
        if operation == "RUN_CREATE_V1" and version == 1:
            sample = _rotation_sample(inserted, reboot=True)
            prepared = broker._persist_host_store_first_segment_rotation_prepare_v1(
                writer, sample, expected_initialization=initialization,
            )
            assert _CODEC.encode_receipt(prepared) == _independent_prepare_wire(inserted, sample)[2]
            assert _writer(writer) == _expected_rotation_after(inserted, prepared, sample)
            writer.rollback()
            return

        trace: list[str] = []
        writer.set_trace_callback(trace.append)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._persist_host_store_first_segment_rotation_prepare_v1(
                    writer, _rotation_sample(inserted), expected_initialization=initialization,
                )
        finally:
            writer.set_trace_callback(None)
        assert any("order by receipt_ordinal" in _normalized_sql(sql) for sql in trace)
        assert not any(_is_receipt_insert(sql) or _is_writer_update(sql) or
                       _normalized_sql(sql).startswith("savepoint ") for sql in trace)
        assert _writer(writer) == inserted and writer.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (2,)
        writer.rollback()


@pytest.mark.parametrize("read_only", (True, False), ids=("cold", "writer"))
def test_rotation_prepare_native_overlimit_restores_prior_sqlite_limit(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, read_only: bool,
) -> None:
    """以实际 b7f5 超长坏行检验读取前 native 上限、封闭错误和原参数恢复。

    Args:
        legacy: 本测试的真实合成旧库和明确 scope。
        golden: 原合法 INIT 模板。
        tmp_path: 测试独占真实数据库。
        monkeypatch: 只记录哪条实际物理投影跨过 SQLite。
        read_only: 冷读或持有写事务。
    Returns:
        无。
    Raises:
        AssertionError: 大值进入 Python 或连接限制、读时间和保护状态漂移。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    _, initialization, before = _native_rotation_init(source, directory, scope, golden)
    with closing(sqlite3.connect(source, isolation_level=None)) as corruptor:
        _begin_admin_fixture(corruptor)
        corruptor.execute("PRAGMA ignore_check_constraints=ON")
        corruptor.execute("UPDATE main.host_store_operation_receipts SET canonical_request_bytes=zeroblob(1048576)")
        corruptor.execute("PRAGMA ignore_check_constraints=OFF")
        verify_host_store_v3_catalog(corruptor)
        assert corruptor.execute("SELECT length(canonical_request_bytes) FROM main.host_store_operation_receipts").fetchone() == (1048576,)
        corruptor.commit()

    for_path = source.as_uri() + ("?mode=ro" if read_only else "?mode=rw")
    with closing(sqlite3.connect(for_path, uri=True, isolation_level=None)) as current:
        if read_only:
            _start_read(current)
        else:
            _begin_admin_fixture(current)
        assert _writer(current) == before
        key = sqlite3.SQLITE_LIMIT_LENGTH
        original_limit = current.getlimit(key)
        trace: list[str] = []
        cap_at_select: list[int] = []
        decoded_count: list[int] = []

        def observe_sql(statement: str) -> None:
            """在真实 native SELECT 时记录连接原生限值。

            Args:
                statement: SQLite 真 trace。
            Returns:
                无。
            Raises:
                无。
            """
            normalized = _normalized_sql(statement)
            trace.append(normalized)
            if "from main.host_store_operation_receipts" in normalized and "order by receipt_ordinal" in normalized:
                cap_at_select.append(current.getlimit(key))

        original_decode = _CODEC.read_physical_row

        def observe_decode(
            row: dict[str, archive.HostStoreReceiptScalarV1], *,
            begin: archive.HostStoreOperationReceiptV1 | None = None, expected_post_activation_sha256: str | None = None,
        ) -> archive.HostStoreOperationReceiptV1:
            """见证坏行是否已离开 native engine。

            Args:
                row: 真 native 物理映射。
                begin: 原可选关联。
                expected_post_activation_sha256: 确切期望 M。
            Returns:
                原归档 decoder 的实际值。
            Raises:
                HostStoreOperationReceiptSchemaError: 原物理列不一致。
            """
            decoded_count.append(1)
            return original_decode(row, begin=begin, expected_post_activation_sha256=expected_post_activation_sha256)

        monkeypatch.setattr(_CODEC, "read_physical_row", staticmethod(observe_decode))
        current.set_trace_callback(observe_sql)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                if read_only:
                    broker._read_host_store_first_segment_rotation_prepare_v1(current, expected_initialization=initialization)
                else:
                    broker._persist_host_store_first_segment_rotation_prepare_v1(
                        current, _rotation_sample(before), expected_initialization=initialization,
                    )
        finally:
            current.set_trace_callback(None)
        assert cap_at_select == [min(original_limit, 266240)]
        assert decoded_count == []
        assert current.getlimit(key) == original_limit and current.in_transaction
        assert _writer(current) == before and current.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (1,)
        assert not any(_is_receipt_insert(sql) or _is_writer_update(sql) or sql.startswith("savepoint ") for sql in trace)
        current.setlimit(key, min(original_limit, 266240))
        try:
            with pytest.raises(sqlite3.DataError) as caught:
                current.execute("SELECT canonical_request_bytes FROM main.host_store_operation_receipts").fetchone()
            assert caught.value.sqlite_errorcode == sqlite3.SQLITE_TOOBIG
        finally:
            current.setlimit(key, original_limit)
        assert current.getlimit(key) == original_limit


@pytest.mark.parametrize("stage", ("measured", "cap", "cas", "readback"))
def test_rotation_prepare_native_strict_gate_before_shared_savepoint(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, stage: str,
) -> None:
    """以实际联合容量和 authorizer 检查真实 PREPARE 使用原保存点。

    Args:
        legacy: 当前合成原五表及独立迁移 scope。
        golden: 旧 A0 fixture。
        tmp_path: 实际 SQLite 父目录。
        monkeypatch: 观察真实容量并注入单一 no-fit 回复。
        stage: 正常或指定故障点。
    Returns:
        无。
    Raises:
        AssertionError: 严格容量、事务排序或保存点回滚失败。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    _, initialization, before = _native_rotation_init(source, directory, scope, golden)
    sample = _rotation_sample(before)
    expected = _CODEC.decode_receipt(_independent_prepare_wire(before, sample)[2])
    events: list[str] = []
    reached: list[str] = []
    original = _CODEC.project_verified_writer_open_capacity

    def measure(
        state: archive.HostStoreReceiptArchiveOpenStateV1,
        candidates: tuple[archive.HostStoreReceiptArchiveCandidateV1, ...],
        prepare_after_prefix: tuple[archive.HostStoreOperationReceiptV1, ...], *,
        prior: tuple[archive.HostStoreReceiptArchiveSegmentV1, ...],
        open_receipts: Iterable[archive.HostStoreOperationReceiptV1], writer_last_committed_utc_us: int,
    ) -> archive.HostStoreReceiptArchiveVerifiedWriterOpenV1:
        """记录实际容量 oracle 完成和唯一记账的真正 PREPARE。

        Args:
            state: 当前 SQLite 的原 OPEN 起点。
            candidates: 必须无额外业务候选。
            prepare_after_prefix: 唯一 exact PREPARE。
            prior: 原真实 empty SEALED。
            open_receipts: 当前一个真实 INIT 源。
            writer_last_committed_utc_us: 写前实际 UTC。
        Returns:
            原量测，或在测试故障点模拟无可用空间。
        Raises:
            AssertionError: 原实际容量计算或原前缀不符。
        """
        assert candidates == prior == () and prepare_after_prefix == (expected,)
        assert state.receipt_count == 1 and writer_last_committed_utc_us == before.last_committed_utc_us
        measured = original(
            state, candidates, prepare_after_prefix, prior=prior, open_receipts=open_receipts,
            writer_last_committed_utc_us=writer_last_committed_utc_us,
        )
        total = _CODEC.build_segment((initialization, expected)).byte_counts.archive_bytes
        assert measured.capacity.actual_max_fit == 0 and measured.capacity.projected_totals == (total,)
        events.append("measured")
        if stage == "cap":
            return replace(measured, capacity=replace(measured.capacity, actual_max_fit=None))
        return measured

    def authorize(action: int, name: str | None, column: str | None, database: str | None, source: str | None) -> int:
        """只在真实 INSERT/CAS 已到达后拒绝指定后继动作。

        Args:
            action: SQLite 原编译动作。
            name: 真实受保护的表。
            column: 原 SQLite 列。
            database: SQLite 数据库名称。
            source: 视图/触发器来源。
        Returns:
            SQLite authorizer 标志。
        Raises:
            无。
        """
        if database != "main":
            return sqlite3.SQLITE_OK
        if (stage == "cas" and action == sqlite3.SQLITE_UPDATE and name == "host_store_writer_state"
                and any(map(_is_receipt_insert, events))):
            reached.append(stage)
            return sqlite3.SQLITE_DENY
        if (stage == "readback" and action == sqlite3.SQLITE_READ and name == "host_store_operation_receipts"
                and any(map(_is_writer_update, events))):
            reached.append(stage)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    monkeypatch.setattr(_CODEC, "project_verified_writer_open_capacity", staticmethod(measure))
    with closing(sqlite3.connect(source, isolation_level=None, cached_statements=0)) as writer:
        _begin_admin_fixture(writer)
        writer.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 122880)
        original_limit = writer.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
        assert original_limit == 122880
        writer.set_trace_callback(events.append)
        writer.set_authorizer(authorize)
        try:
            if stage == "measured":
                assert broker._persist_host_store_first_segment_rotation_prepare_v1(
                    writer, sample, expected_initialization=initialization,
                ) == expected
            else:
                with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                    broker._persist_host_store_first_segment_rotation_prepare_v1(
                        writer, sample, expected_initialization=initialization,
                    )
        finally:
            writer.set_authorizer(None)
            writer.set_trace_callback(None)
        assert writer.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == original_limit
        assert events.count("measured") == 1 and writer.in_transaction
        cursor_saves = [i for i, sql in enumerate(events) if _normalized_sql(sql).startswith("savepoint ")]
        if stage == "cap":
            assert not cursor_saves and not any(map(_is_receipt_insert, events))
        else:
            assert len(cursor_saves) == 1 and events.index("measured") < cursor_saves[0]
        assert reached == ([stage] if stage in ("cas", "readback") else [])
        if stage != "measured":
            assert _writer(writer) == before and _load_rotation_rows(writer, before.activation_manifest_sha256) == (initialization,)
        # 故障测试明确提交已经局部复原的根，以证明不会留下孤立回执。
        writer.commit()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        retained = broker._read_host_store_first_segment_rotation_prepare_v1(cold, expected_initialization=initialization)
        assert retained == (expected if stage == "measured" else None)
        assert _writer(cold) == (_expected_rotation_after(before, expected, sample) if stage == "measured" else before)


@pytest.mark.parametrize("fault", ("coherent-prior-count", "transaction-t"))
def test_rotation_prepare_cold_refuses_actual_rotating_provenance_drift(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path, fault: str,
) -> None:
    """拒绝同一 native ROTATING 目录内已重封但不符原物理前缀的结果。

    Args:
        legacy: 当前隔离真实旧库和原证据作用域。
        golden: 原 A0 fixture。
        tmp_path: 当前独占 SQLite 文件父目录。
        fault: 尾条请求隐含前驱篡改或 writer T 篡改。
    Returns:
        无。
    Raises:
        AssertionError: 未到达实际冷验证或错误地接纳重封数据。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    _, initialization, before = _native_rotation_init(source, directory, scope, golden)
    sample = _rotation_sample(before)
    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        _begin_admin_fixture(writer)
        if fault == "coherent-prior-count":
            claimed = replace(before, active_segment_canonical_byte_count=before.active_segment_canonical_byte_count + 1)
            forged = _CODEC.decode_receipt(_independent_prepare_wire(claimed, sample)[2])
            assert broker._validate_rotation_prepare_receipt_v1(forged)[0].prior_canonical_receipt_byte_count == (
                claimed.active_segment_canonical_byte_count
            )
            _stage_rotation_history_row(writer, before, forged)
            writer.execute("UPDATE main.host_store_writer_state SET receipt_rotation_state='ROTATING'")
        else:
            forged = broker._persist_host_store_first_segment_rotation_prepare_v1(
                writer, sample, expected_initialization=initialization,
            )
            writer.execute("UPDATE main.host_store_writer_state SET last_transaction_sha256=?", ("a" * 64,))
        verify_host_store_v3_catalog(writer)
        assert _load_rotation_rows(writer, before.activation_manifest_sha256) == (initialization, forged)
        writer.commit()

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as readback:
        _start_read(readback)
        trace: list[str] = []
        readback.set_trace_callback(trace.append)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._read_host_store_first_segment_rotation_prepare_v1(readback, expected_initialization=initialization)
        finally:
            readback.set_trace_callback(None)
        assert any("order by receipt_ordinal" in _normalized_sql(sql) for sql in trace)
        assert readback.total_changes == 0


def test_rotation_prepare_rejects_extra_physical_writer_before_savepoint(
    legacy: _Legacy, golden: archive_fixture._Fixture, tmp_path: Path,
) -> None:
    """目录仍精确时，真实额外 writer 行让冷读与写入均关闭。

    Args:
        legacy: 实际合成原五表及原锁作用域。
        golden: 原合法 INIT A0 模板。
        tmp_path: 独占真实 SQLite 文件目录。
    Returns:
        无。
    Raises:
        AssertionError: 额外主库单例被忽略或开始变更。
    """
    _, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    _, initialization, before = _native_rotation_init(source, directory, scope, golden)
    selector = "SELECT singleton_id FROM main.host_store_writer_state ORDER BY singleton_id"
    expected_ids = [(1,), (2,)]
    with closing(sqlite3.connect(source, isolation_level=None)) as corruptor:
        _begin_admin_fixture(corruptor)
        other_columns = ", ".join(_WRITER_NAMES[1:])
        corruptor.execute("PRAGMA ignore_check_constraints=ON")
        corruptor.execute(
            f"INSERT INTO main.host_store_writer_state (singleton_id, {other_columns}) "
            f"SELECT 2, {other_columns} FROM main.host_store_writer_state WHERE singleton_id=1",
        )
        corruptor.execute("PRAGMA ignore_check_constraints=OFF")
        verify_host_store_v3_catalog(corruptor)
        assert corruptor.execute(selector).fetchall() == expected_ids
        corruptor.commit()

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as cold:
        _start_read(cold)
        verify_host_store_v3_catalog(cold)
        with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
            broker._read_host_store_first_segment_rotation_prepare_v1(cold, expected_initialization=initialization)
        assert cold.total_changes == 0 and cold.execute(selector).fetchall() == expected_ids

    with closing(sqlite3.connect(source, isolation_level=None)) as writer:
        _begin_admin_fixture(writer)
        trace: list[str] = []
        writer.set_trace_callback(trace.append)
        try:
            with pytest.raises(broker._HostStoreOpenAppendError, match=_APPEND_INVALID):
                broker._persist_host_store_first_segment_rotation_prepare_v1(
                    writer, _rotation_sample(before), expected_initialization=initialization,
                )
        finally:
            writer.set_trace_callback(None)
        assert not any(_is_receipt_insert(sql) or _is_writer_update(sql) or
                       _normalized_sql(sql).startswith("savepoint ") for sql in trace)
        assert writer.in_transaction and writer.total_changes == 0
        assert writer.execute(selector).fetchall() == expected_ids
        assert _load_rotation_rows(writer, before.activation_manifest_sha256) == (initialization,)
        writer.rollback()
