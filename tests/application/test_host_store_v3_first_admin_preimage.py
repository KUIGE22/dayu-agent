"""首个 ADMIN 的原五表、冷投影与独立规范字节验收。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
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
from dayu.host.host_store_schema import HostStoreSchemaError, LegacyHostStoreCatalog, identify_legacy_host_store_catalog
from dayu.packaging.host_store_v3 import receipt_archive as archive
from tests.application import test_host_store_legacy_rebuild as legacy_fixture
from tests.application import test_host_store_v3_cutover_protocol as outer_fixture
from tests.application import test_host_store_v3_receipt_archive as archive_fixture

pytestmark = pytest.mark.unit
legacy = legacy_fixture.legacy
golden = archive_fixture.golden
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
_CODEC = archive.HostStoreReceiptArchiveSerializerV1
_Legacy = tuple[HostStore, Path, LegacyMigrationReceiptScope]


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


def _stage_epoch1(
    connection: sqlite3.Connection, golden: archive_fixture._Fixture, *, roots: LegacyHostStoreContentRoots | None,
    backup: LegacyHostStoreBackup,
) -> archive.HostStoreOperationReceiptV1:
    """在合成夹具的外层事务中写固定结构回执和首个 epoch。

    Args:
        connection: 仅测试控制的写事务连接。
        golden: 原 A0 独立结构向量。
        roots: 当前 scope 的真实原根。normalized 负例不产生受支持根。
        backup: 已由真实原备份代码确定的持久证据。
    Returns:
        实际 A0 生成、落盘的结构回执。
    Raises:
        sqlite3.Error: 结构夹具不满足实际物理约束。
        HostStoreOperationReceiptSchemaError: 原 A0 校验失败。
    """
    template = next(vector for vector in golden["vectors"] if vector["id"] == "admin-initialize-structured")
    body = list(archive_fixture._decode_golden(template).body.fields)
    if roots is not None:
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
        prepared_sha = bytes.fromhex(provisional.preparation_sha256)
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
    stored = _CODEC.seal(archive.HostStoreOperationReceiptBodyV1(tuple(body)))
    width = len(_CODEC.encode_receipt(stored))
    index_width = _CODEC.measure_index_bytes(stored)
    columns = archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
    physical: dict[str, archive.HostStoreReceiptScalarV1] = {}
    for spec, item in zip(archive._FIELDS, body, strict=True):
        physical[spec.column] = item.hex() if spec.kind is archive._Kind.DIGEST and isinstance(item, bytes) else item
    physical.update(
        canonical_receipt_byte_count=width, canonical_archive_index_byte_count=index_width, receipt_sha256=stored.receipt_sha256,
    )
    connection.execute(
        f"INSERT INTO main.host_store_operation_receipts ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
        tuple(physical[column] for column in columns),
    )
    connection.execute(
        """UPDATE main.host_store_writer_state
        SET writer_epoch=1, boot_id=?, last_committed_utc_us=?, last_clock_monotonic_us=1,
            last_transaction_sha256=?, activation_manifest_sha256=?, defining_receipt_segment_id=1,
            defining_receipt_ordinal=1, defining_receipt_sha256=?, active_segment_receipt_count=1,
            active_segment_canonical_byte_count=?, active_segment_archive_index_byte_count=?, receipt_chain_head_sha256=?
        WHERE singleton_id=1 AND writer_epoch=0""",
        (body[100], body[101], stored.receipt_sha256, cast(bytes, body[16]).hex(), stored.receipt_sha256,
         width, index_width, stored.receipt_sha256),
    )
    return stored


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
    receipt = _stage_epoch1(owner, golden, roots=roots, backup=backup)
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
    _stage_epoch1(writer, golden, roots=None, backup=backup)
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
