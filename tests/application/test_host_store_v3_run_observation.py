"""验证普通 RUN 读的原生排序、快照及字节合同。"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from time import monotonic_ns

import pytest

from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host import host_store_v3_quiescence as quiescence
from dayu.host.host_store_schema import initialize_host_store_v3_staging
from dayu.host.host_store_schema_fence import (
    HostStoreSchemaFenceMode,
    _bootstrap_host_store_schema_generation_fence,
    acquire_host_store_schema_generation_fence,
)
from dayu.packaging.host_store_v3 import runtime_broker_handlers as handlers
from dayu.workspace_paths import build_host_store_default_path

pytestmark = pytest.mark.unit
_STAMP = "2026-01-02T03:04:05Z"
_WAIT_NS = 5_000_000_000
_HIDDEN = "run_hidden"
_PUBLISHED = "run_published"
_EMPTY_ARRAY = b"\x80"
_EMPTY_ROOT = bytes.fromhex("242a835d8c261f630b5154c4bfd37e0fdaad9ff14367d7d73355ca762180fe39")
_HEAD_ZERO = bytes(32)
_NEGATIVE_ZERO = bytes.fromhex("8000000000000000")
_ROOT_DOMAIN = b"DAYU_HOST_STORE_RUN_PUBLIC_ROWS_V1\0"
_GOLDEN_ROW = bytes.fromhex(
    "b3006572756e5f6101f6026670726f6d707403f604676372656174656405781d323032362d30312d30325430333a30343a30352e"
    "3130302b30383a303006f607f608f609f60af60bf60c644e4f4e450df60e182a0f48800000000000000010f61178187b2022636861"
    "745f6b6579223a2022e59088e6889022207d1200",
)
_GOLDEN_ROOT = bytes.fromhex("779df2b79c1fd6b24f788ccf754778304c28b30c945f59572648804ab7545a5e")
_RUN_INSERT = (
    "INSERT INTO main.runs(run_id,session_id,service_type,state,created_at,owner_pid,owner_process_start_time,"
    "owner_boot_id,metadata_json,run_visibility) VALUES(?,?,'prompt','created',?,?,?,?,?,?)"
)
_ESCROW_INSERT = """
INSERT INTO main.run_outcome_escrows(
    run_id,tenant_id,job_run_id,correlation_id,original_invocation_attempt_id,send_authority_id,
    send_authority_fence,send_authority_expires_at_utc_us,start_dispatch_version,sink_key_sha256,
    binding_fingerprint,authority_fingerprint,state,version,created_at_utc_us,updated_at_utc_us
) VALUES(?,zeroblob(16),zeroblob(16),zeroblob(16),zeroblob(16),zeroblob(16),1,1,0,?,?,?,
         'RUNTIME_SLOT_RESERVED_NO_IO',0,1,1)
"""


def _root(n: int, array: bytes) -> bytes:
    """用独立 framing 计算完整 rows array 的原根。

    Args:
        n: 测试见证的实际条数。
        array: 已给定的规范 array 字节。
    Returns:
        独立 SHA-256 摘要。
    Raises:
        OverflowError: 测试宽度超界。
    """
    return sha256(_ROOT_DOMAIN + n.to_bytes(8, "big") + len(array).to_bytes(8, "big") + array).digest()


def _response(array: bytes, count: int, *, epoch: int = 0, head: bytes = _HEAD_ZERO) -> bytes:
    """装配小计数公开响应的独立定长预期。

    Args:
        array: 原整组公开 rows array。
        count: 独立计数 0..23。
        epoch: 合成小整数 epoch。
        head: 一次快照的原头。
    Returns:
        canonical response，使用独立固定 bytes。
    Raises:
        AssertionError: 合成输入超小整数范围。
    """
    assert 0 <= count < 24 and 0 <= epoch < 24
    return b"\xa6\x00\x01\x01" + bytes((count,)) + b"\x02" + array + b"\x03\x58\x20" + _root(count, array) + b"\x04" + bytes((epoch,)) + b"\x05\x58\x20" + head


@pytest.mark.parametrize(("run_request", "raw"), (
    (contract.HostStoreRunReadRequestV1("run_a"), "a30001016845584143545f4944026572756e5f61"),
    (contract.HostStoreRunListActiveRequestV1(), "a200010166414354495645"),
    (contract.HostStoreRunListFilteredRequestV1(), "a50001016846494c544552454402f603f604f6"),
    (contract.HostStoreRunListActiveForOwnerRequestV1(42), "a5000101704143544956455f464f525f4f574e455202182a03f604f6"),
))
def test_independent_run_request_goldens(run_request: contract.HostStoreRunReadRequestV1 | contract.HostStoreRunListRequestV1, raw: str) -> None:
    """对照独立固定四分支字节，也拒跨操作与畸形请求。

    Args:
        run_request: 一项精确合成 typed request。
        raw: 独立原规范 CBOR 十六进制。
    Returns:
        无。
    Raises:
        AssertionError: 规范形状或拒绝分类漂移。
    """
    expected = bytes.fromhex(raw)
    if isinstance(run_request, contract.HostStoreRunReadRequestV1):
        assert contract.encode_host_store_run_read_request_v1(run_request) == expected
        decode = contract.decode_host_store_run_read_request_v1
        other = contract.decode_host_store_run_list_request_v1
    else:
        assert contract.encode_host_store_run_list_request_v1(run_request) == expected
        decode = contract.decode_host_store_run_list_request_v1
        other = contract.decode_host_store_run_read_request_v1
    assert decode(expected) == run_request
    for malformed in (expected[:-1], expected + b"\x00", expected[:1] + b"\x18\x00" + expected[2:]):
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            decode(malformed)
    with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
        other(expected)


def test_independent_run_responses_preserve_metadata_and_negative_zero_bits() -> None:
    """单行和空 array 守住独立根、六键及字面文本。

    Returns:
        无。
    Raises:
        AssertionError: 规范 bytes、源值或不允许字段漂移。
    """
    empty = _response(_EMPTY_ARRAY, 0)
    raw = _response(b"\x81" + _GOLDEN_ROW, 1, epoch=1, head=b"\xab" * 32)
    assert len(_GOLDEN_ROW) == 125 and len(raw) == 204
    assert sha256(raw).hexdigest() == "5a7ae11866e699e47cd94901c96fe9d1b150d31854c6bb7268c020808a2c7825"
    answer = contract.decode_host_store_run_read_response_v1(raw)
    assert answer.row_root_sha256 == _GOLDEN_ROOT and answer.count == 1
    assert answer.rows[0].metadata_json == '{ "chat_key": "合成" }'
    assert answer.rows[0].owner_process_start_time == _NEGATIVE_ZERO
    assert answer.rows[0].created_at == "2026-01-02T03:04:05.100+08:00"
    assert contract.encode_host_store_run_read_response_v1(answer) == raw
    listed = contract.decode_host_store_run_list_response_v1(raw)
    assert contract.encode_host_store_run_list_response_v1(listed) == raw
    assert contract.decode_host_store_run_read_response_v1(empty).row_root_sha256 == _EMPTY_ROOT
    for malformed in (raw[:-1], raw + b"\x00", raw.replace(_GOLDEN_ROOT, _EMPTY_ROOT)):
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            contract.decode_host_store_run_list_response_v1(malformed)
    for bad_json in ('{"chat_key":"合成","chat_key":"合成"}', '{"filtered":null}', '[[[]]]', '{"chat_key":"\\ud800"}'):
        bad_row = replace(answer.rows[0], metadata_json=bad_json)
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            contract.encode_host_store_run_read_response_v1(replace(answer, rows=(bad_row,)))
    with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
        contract.encode_host_store_run_read_response_v1(replace(answer, row_root_sha256=_EMPTY_ROOT))


def _create_stage(db: Path, *, encoding: str = "UTF-8", wal: bool = True) -> sqlite3.Connection:
    """建立实际 c07 DDL，不触及应用工作区源文件。

    Args:
        db: 测试专有合成数据库路径。
        encoding: SQLite 三种受理 encoding 之一。
        wal: 是否启用 WAL，原页向量使用 delete。
    Returns:
        已实际提交初始目录的独立写连接。
    Raises:
        sqlite3.Error: 原生建库失败。
    """
    connection = sqlite3.connect(db, isolation_level=None)
    connection.execute(f"PRAGMA main.encoding='{encoding}'")
    if wal:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(connection)
    connection.commit()
    return connection


def _reader(db: Path) -> sqlite3.Connection:
    """打开真正 SQLite 只读事务供测试 owner 使用。

    Args:
        db: 已建立的隔离 SQLite。
    Returns:
        已设 query_only、无写权限的独立连接。
    Raises:
        sqlite3.Error: 读事务建立失败。
    """
    connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, cached_statements=0)
    connection.execute("PRAGMA query_only=ON")
    connection.execute("BEGIN")
    return connection


def _insert_run(
    connection: sqlite3.Connection, run_id: str, *, session_id: str | None = None, stamp: str = _STAMP,
    pid: int = 42, start: float | None = None, boot: str | None = None, metadata: str = "{}",
    visibility: str = "ORDINARY",
) -> None:
    """向唯一合成关系写入固定 CREATED/v0 形状。

    Args:
        connection: 测试专有写连接。
        run_id: 完整合成 ID。
        session_id: 可空原 session。
        stamp: 原时区文本。
        pid: 合成 owner pid。
        start: 原 REAL 或 NULL。
        boot: 原 boot 或 NULL。
        metadata: 原业务 JSON 文本。
        visibility: 原物理可见性。
    Returns:
        无。
    Raises:
        sqlite3.Error: 原物理 CHECK 或写入失败。
    """
    connection.execute(_RUN_INSERT, (run_id, session_id, stamp, pid, start, boot, metadata, visibility))


def _insert_slot(connection: sqlite3.Connection, run_id: str) -> None:
    """用确切原 FK 为合成预留父写原 escrow。

    Args:
        connection: 独占测试写连接。
        run_id: 当前合成 prepared 父 ID。
    Returns:
        无。
    Raises:
        sqlite3.Error: 原 slot 或父约束失配。
    """
    digest = sha256(run_id.encode()).hexdigest()
    connection.execute(_ESCROW_INSERT, (run_id, digest, digest, digest))


@pytest.fixture
def fenced_stage() -> Iterator[tuple[Path, Path, quiescence.HostStoreMaintenanceScopeV1]]:
    """提供实际空原 c07 文件和真实共享 fence 所需的 scope。

    Yields:
        独占合成 workspace、数据库位置和统一 scope。
    Raises:
        OSError 或 sqlite3.Error: 测试独占资源构造失败。
    """
    authority = quiescence.establish_host_store_private_creation_umask_authority_v1()
    try:
        with TemporaryDirectory(prefix=".dayu-run-observe-", dir=Path.home().resolve()) as directory:
            workspace = Path(directory)
            db = build_host_store_default_path(workspace)
            db.parent.mkdir(parents=True, mode=0o700)
            absent = quiescence.resolve_host_store_maintenance_scope(
                str(db), filesystem_limits=quiescence.HOST_STORE_FILESYSTEM_LIMITS_V1,
            )
            with _bootstrap_host_store_schema_generation_fence(
                str(workspace), scope=absent, deadline_monotonic_ns=monotonic_ns() + _WAIT_NS,
                private_creation_umask_authority=authority,
            ):
                _create_stage(db).close()
            scope = quiescence.resolve_host_store_maintenance_scope(
                str(db), filesystem_limits=quiescence.HOST_STORE_FILESYSTEM_LIMITS_V1,
            )
            yield workspace, db, scope
    finally:
        os.umask(authority.old_umask_audit)
        quiescence._HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1 = None


def _exact(reader: sqlite3.Connection, run_id: str) -> bytes:
    """从实际私有桥执行一个 RUN_READ。

    Args:
        reader: 当前真实只读事务。
        run_id: 有效的完整 ID。
    Returns:
        原 CBOR 结果。
    Raises:
        HostStoreOperationReadError: 请求或物理结果漂移。
    """
    return handlers._read_run_v1(reader, contract.HostStoreRunReadRequestV1(run_id))


def _list(reader: sqlite3.Connection, request: contract.HostStoreRunListRequestV1) -> contract.HostStoreRunListResponseV1:
    """从真实私有桥解码完整 RUN_LIST。

    Args:
        reader: 当前真实只读事务。
        request: 原精确 typed request。
    Returns:
        已复原的全部原记录及 observation。
    Raises:
        HostStoreOperationReadError: 请求、原 SQLite 或 wire 漂移。
    """
    return contract.decode_host_store_run_list_response_v1(handlers._list_runs_v1(reader, request))


def _record_native_read(
    reads: set[tuple[str | None, str | None, str | None]], action: int, name: str | None, column: str | None,
    schema: str | None, origin: str | None,
) -> int:
    """记录 SQLite C authorizer 实见原表字段并拒绝测试请求内的写。

    Args:
        reads: 本次实际查询的原生读集合。
        action: SQLite 的授权动作。
        name: 原表名或 pragma 名。
        column: 列名或 pragma 写入值。
        schema: 原 SQLite 库名。
        origin: view 或 trigger 的原调用位置。
    Returns:
        SQLite 原授权返回值。
    Raises:
        AssertionError: 普通实际读取进入了额外 view/trigger。
    """
    assert origin is None
    if action == sqlite3.SQLITE_READ:
        reads.add((schema, name, column))
    if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_ALTER_TABLE):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def test_native_visibility_all_variants_with_real_generation_fence(
    fenced_stage: tuple[Path, Path, quiescence.HostStoreMaintenanceScopeV1],
) -> None:
    """真实 c07、共享 fence 和只读快照保留原值并隐藏三种父阶段。

    Args:
        fenced_stage: 受控实际 SQLite 文件及围栏 scope。
    Returns:
        无。
    Raises:
        AssertionError: 原可见性、SQL 读集或文件发生漂移。
    """
    workspace, db, scope = fenced_stage
    with closing(sqlite3.connect(db, isolation_level=None)) as setup:
        setup.execute("PRAGMA foreign_keys=ON")
        setup.execute("BEGIN IMMEDIATE")
        _insert_run(setup, "run_aaaaaaaaaaaa", session_id="合成", metadata='{ "filtered": false }')
        _insert_run(setup, "run_" + "b" * 32, start=1.5, boot="actual")
        _insert_run(setup, " 历史" + "x" * 249)
        _insert_run(setup, _HIDDEN, visibility="PREPARATION")
        _insert_slot(setup, _HIDDEN)
        _insert_run(setup, _PUBLISHED, visibility="PREPARATION")
        _insert_slot(setup, _PUBLISHED)
        setup.execute("UPDATE main.run_outcome_escrows SET state='COLLECTING' WHERE run_id=?", (_PUBLISHED,))
        setup.execute(
            "UPDATE runs SET run_visibility='OUTCOME_VISIBLE',state='running',row_version=1,started_at=? WHERE run_id=?",
            (_STAMP, _PUBLISHED),
        )
        setup.execute("UPDATE runs SET state='outcome_pending_commit',row_version=2 WHERE run_id=?", (_PUBLISHED,))
        setup.execute(
            "UPDATE runs SET cancel_request_lineage='V1',cancel_requested_at=?,cancel_requested_reason='timeout',"
            "first_cancel_request_id='first' WHERE run_id='run_aaaaaaaaaaaa'",
            (_STAMP,),
        )
        _insert_run(setup, "run_terminal")
        setup.execute("UPDATE runs SET state='cancelled',completed_at=? WHERE run_id='run_terminal'", (_STAMP,))
        _insert_run(setup, "run_legacy_term")
        setup.execute(
            "UPDATE runs SET state='cancelled',completed_at=?,cancel_requested_at=?,cancel_requested_reason='timeout',"
            "cancel_reason='timeout',cancel_request_lineage='LEGACY_TERMINAL' WHERE run_id='run_legacy_term'",
            (_STAMP, _STAMP),
        )
        setup.commit()
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=HostStoreSchemaFenceMode.SHARED, deadline_monotonic_ns=monotonic_ns() + _WAIT_NS,
    ) as fence:
        phases = ("RUNTIME_SLOT_RESERVED_NO_IO", "INTEGRITY_QUARANTINED", "PURGED")
        for phase in phases:
            with closing(sqlite3.connect(db, isolation_level=None)) as terminal:
                if phase == "INTEGRITY_QUARANTINED":
                    terminal.execute("UPDATE run_outcome_escrows SET state=? WHERE run_id=?", (phase, _HIDDEN))
                elif phase == "PURGED":
                    terminal.execute("DELETE FROM run_outcome_escrows WHERE run_id=?", (_HIDDEN,))
            before = db.read_bytes()
            with closing(_reader(db)) as reader:
                trace: list[str] = []
                reader.set_trace_callback(trace.append)
                reads: set[tuple[str | None, str | None, str | None]] = set()
                reader.set_authorizer(partial(_record_native_read, reads))
                absent = _exact(reader, _HIDDEN)
                assert absent == _exact(reader, "missing") == _response(_EMPTY_ARRAY, 0)
                trace.clear()
                observed = _list(reader, contract.HostStoreRunListFilteredRequestV1())
                assert len([sql for sql in trace if "FROM main.host_store_writer_state" in sql]) == 1
                assert not any("escrows" in sql or "SELECT *" in sql for sql in trace)
                assert any("INDEXED BY sqlite_autoindex_runs_1" in sql for sql in trace)
                by_id = {row.run_id: row for row in observed.rows}
                assert observed.count == 6 and _HIDDEN not in by_id
                assert by_id["run_aaaaaaaaaaaa"].metadata_json == '{ "filtered": false }'
                assert by_id["run_aaaaaaaaaaaa"].first_cancel_request_id == "first"
                assert by_id["run_legacy_term"].first_cancel_request_id is None
                assert by_id["run_terminal"].cancel_reason is None
                assert by_id[_PUBLISHED].state == "outcome_pending_commit"
                assert [row.run_id for row in _list(reader, contract.HostStoreRunListFilteredRequestV1("合成")).rows] == [
                    "run_aaaaaaaaaaaa",
                ]
                assert [row.run_id for row in _list(reader, contract.HostStoreRunListFilteredRequestV1(state="outcome_pending_commit")).rows] == [
                    _PUBLISHED,
                ]
                active = _list(reader, contract.HostStoreRunListActiveRequestV1())
                owner = _list(reader, contract.HostStoreRunListActiveForOwnerRequestV1(42, pack(">d", 1.5), "actual"))
                assert owner.rows == active.rows and active.count == 3
                assert _PUBLISHED not in {row.run_id for row in active.rows}
                assert {schema for schema, _, _ in reads} == {"main"}
                assert {table for _, table, _ in reads} == {"host_store_writer_state", "runs"}
                assert {_column for _, table, _column in reads if table == "runs"} == {
                    "run_id", "session_id", "service_type", "scene_name", "state", "created_at", "started_at", "completed_at",
                    "error_summary", "cancel_requested_at", "cancel_requested_reason", "first_cancel_request_id",
                    "cancel_request_lineage", "cancel_reason", "owner_pid", "owner_process_start_time", "owner_boot_id",
                    "metadata_json", "row_version", "run_visibility",
                }
            assert db.read_bytes() == before
        fence.recheck()


@pytest.mark.parametrize("encoding", ("UTF-8", "UTF-16le", "UTF-16be"))
def test_native_sort_is_narrow_and_owner_promises_exact_nulls(tmp_path: Path, encoding: str) -> None:
    """量测实际生产 SQL sorter 策略、编码 tie 及 owner 匹配结果。

    Args:
        tmp_path: 合成数据库目录。
        encoding: 使用原生 BINARY 的实际库编码。
    Returns:
        无。
    Raises:
        AssertionError: native SQL 键、索引、排序或 NULL 行不合。
    """
    db = tmp_path / "order.sqlite"
    with closing(_create_stage(db, encoding=encoding)) as writer:
        _insert_run(writer, "ÿ", start=-0.0, boot="owner")
        _insert_run(writer, "Ā", start=None, boot="owner")
        _insert_run(writer, "boot-mismatch", start=0.0, boot="other")
        _insert_run(writer, "pid-mismatch", pid=99, boot="owner")
        _insert_run(writer, "start-mismatch", start=5e-324, boot=None)
        _insert_run(writer, "null-boot", start=0.0)
    with closing(_reader(db)) as reader:
        statements: list[str] = []
        reader.set_trace_callback(statements.append)
        result = _list(reader, contract.HostStoreRunListFilteredRequestV1())
        native_keys = [row.run_id for row in result.rows if row.run_id in ("ÿ", "Ā")]
        assert native_keys == (["Ā", "ÿ"] if encoding == "UTF-16le" else ["ÿ", "Ā"])
        order_sql = next(sql for sql in statements if "ORDER BY CASE WHEN" in sql)
        lookup_sql = next(sql for sql in statements if "INDEXED BY sqlite_autoindex_runs_1" in sql)
        ops = reader.execute("EXPLAIN " + order_sql).fetchall()
        sqlite_version = sqlite3.sqlite_version
        key_rows = reader.execute(order_sql)
        assert key_rows.description is not None and len(key_rows.description) == 2
        key_rows.close()
        assert "metadata_json" not in order_sql and "error_summary" not in order_sql
        if sqlite_version == "3.50.4":
            sorter = next(row for row in ops if row[1] == "SorterOpen")
            record = next(row for row in ops if row[1] == "MakeRecord")
            sorter_load = next(row for row in ops if row[1] == "SorterInsert")
            assert (sorter[3], sorter[5], record[3], sorter_load[5]) == (5, "k(2,-B,B)", 4, "4")
            assert {row[3] for row in ops if row[1] == "Column" and row[2] == 0} == {0, 5, 19}
        assert [row[3] for row in reader.execute("EXPLAIN QUERY PLAN " + lookup_sql)] == [
            "SEARCH r USING INDEX sqlite_autoindex_runs_1 (run_id=?)",
        ]
        owner = _list(reader, contract.HostStoreRunListActiveForOwnerRequestV1(42, _NEGATIVE_ZERO, "owner"))
        assert set(row.run_id for row in owner.rows) == {"ÿ", "Ā", "null-boot"}
        assert next(row for row in owner.rows if row.run_id == "ÿ").owner_process_start_time == pack(">d", 0.0)
        pid_only = _list(reader, contract.HostStoreRunListActiveForOwnerRequestV1(42))
        assert len(pid_only.rows) == 5
        assert next(row for row in pid_only.rows if row.run_id == "start-mismatch").owner_process_start_time == pack(">d", 5e-324)


def test_persisted_negative_zero_is_read_through_actual_real_storage(tmp_path: Path) -> None:
    """用独立合成页面确认读取真实 REAL 的带符号零位型。

    插入语句会把负零变正。仅此测试在关闭文件后以原 REAL(7) 的同宽字节替换，
    再由 SQLite integrity_check 和实际 native 连接验证，没有改变格式或业务库。

    Args:
        tmp_path: 全新隔离文件目录。
    Returns:
        无。
    Raises:
        AssertionError: REAL 页格式、原生读取或 wire 位型不一致。
    """
    db = tmp_path / "signed-zero.sqlite"
    specimen = 0.773_144_559_381_007
    with closing(_create_stage(db, wal=False)) as writer:
        _insert_run(writer, "signed-zero", start=specimen)
        assert writer.execute("SELECT typeof(owner_process_start_time) FROM runs").fetchone() == ("real",)
    raw = db.read_bytes()
    marker = pack(">d", specimen)
    assert raw.count(marker) == 1
    db.write_bytes(raw.replace(marker, _NEGATIVE_ZERO, 1))
    with closing(_reader(db)) as reader:
        assert reader.execute("PRAGMA quick_check").fetchone() == ("ok",)
        kind, value = reader.execute("SELECT typeof(owner_process_start_time),owner_process_start_time FROM runs").fetchone()
        assert kind == "real" and type(value) is float and pack(">d", value) == _NEGATIVE_ZERO
        row = contract.decode_host_store_run_read_response_v1(_exact(reader, "signed-zero")).rows[0]
        assert row.owner_process_start_time == _NEGATIVE_ZERO
        assert _list(reader, contract.HostStoreRunListActiveForOwnerRequestV1(42, pack(">d", 0.0))).rows == (row,)


def _set_writer_fixture(connection: sqlite3.Connection, epoch: int, head: str) -> None:
    """以实际 c07 CHECK 可验证的合成 writer 形状建立同快照边界。

    Args:
        connection: 合成专有写事务。
        epoch: 本测试已知的 1 或 2。
        head: 固定对应的真实物理 head 字段值。
    Returns:
        无。
    Raises:
        sqlite3.Error: 原 schema 不接受 writer fixture。
    """
    connection.execute(
        """
        UPDATE host_store_writer_state SET
            writer_epoch=?,boot_id=?,last_committed_utc_us=?,last_clock_monotonic_us=?,
            last_transaction_sha256=?,activation_manifest_sha256=?,defining_receipt_segment_id=1,
            defining_receipt_ordinal=1,defining_receipt_sha256=?,active_segment_receipt_count=?,
            active_segment_canonical_byte_count=?,active_segment_archive_index_byte_count=?,receipt_chain_head_sha256=?
        WHERE singleton_id=1
        """,
        (epoch, b"a" * 16, epoch, epoch, "3" * 64, "4" * 64, "5" * 64, epoch, 625 * epoch, 130 * epoch, head),
    )


def _after_actual_writer(
    read: sqlite3.Connection, request: contract.HostStoreWriterStateReadRequestV1, *, writer: sqlite3.Connection,
) -> contract.HostStoreWriterStateReadResponseV1:
    """读取真实 writer 以后，用第二连接完整提交合成新快照。

    Args:
        read: 原受测只读连接。
        request: 原 writer 请求。
        writer: 测试拥有的独立同库 WAL 写连接。
    Returns:
        未改写的旧 writer 读回。
    Raises:
        AssertionError: 测试切点未经过旧实际物理行。
    """
    result = _REAL_WRITER_READ(read, request)
    assert result.writer.writer_epoch == 1
    writer.execute("BEGIN IMMEDIATE")
    _insert_run(writer, "new-after-commit")
    _set_writer_fixture(writer, 2, "22" * 32)
    writer.commit()
    return result


_REAL_WRITER_READ = handlers._read_writer_state_v1


def test_actual_wal_snapshot_cannot_mix_old_writer_and_new_business(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """物理旧快照固定后并行提交，最终只可见完整旧或完整新对。

    Args:
        tmp_path: 测试独有 SQLite 路径。
        monkeypatch: 只在实际 reader-return 后触发第二连接提交。
    Returns:
        无。
    Raises:
        AssertionError: writer epoch/root 或业务观察发生混搭。
    """
    db = tmp_path / "wal-observe.sqlite"
    with closing(_create_stage(db)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        _insert_run(writer, "old")
        _set_writer_fixture(writer, 1, "11" * 32)
        writer.commit()
        with closing(_reader(db)) as old:
            with monkeypatch.context() as cut:
                cut.setattr(handlers, "_read_writer_state_v1", partial(_after_actual_writer, writer=writer))
                old_result = _list(old, contract.HostStoreRunListActiveRequestV1())
            assert (old_result.observed_writer_epoch, old_result.observed_writer_root_sha256) == (1, b"\x11" * 32)
            assert tuple(row.run_id for row in old_result.rows) == ("old",)
            with closing(_reader(db)) as fresh:
                new_result = _list(fresh, contract.HostStoreRunListActiveRequestV1())
            assert (new_result.observed_writer_epoch, new_result.observed_writer_root_sha256) == (2, b"\x22" * 32)
            assert tuple(row.run_id for row in new_result.rows) == ("new-after-commit", "old")
            assert new_result.row_root_sha256 != old_result.row_root_sha256
            assert _list(old, contract.HostStoreRunListActiveRequestV1()) == old_result


def test_owner_limits_exact_selected_set_and_never_returns_coarse_prefix(tmp_path: Path) -> None:
    """4097 粗匹配中只返回两个实际 owner，普通 list 不截断。

    Args:
        tmp_path: 原 DDL 的隔离文件路径。
    Returns:
        无。
    Raises:
        AssertionError: count cap 先于原 owner 匹配或静默截断。
    """
    db = tmp_path / "count.sqlite"
    with closing(_create_stage(db)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.executemany(
            _RUN_INSERT,
            ((f"a-{n:04}", None, _STAMP, 42, 1.0, "different", "{}", "ORDINARY") for n in range(4095)),
        )
        _insert_run(writer, "z-original-null")
        _insert_run(writer, "z-original-exact", start=0.0, boot="match")
        writer.commit()
        with closing(_reader(db)) as reader:
            actual = _list(reader, contract.HostStoreRunListActiveForOwnerRequestV1(42, _NEGATIVE_ZERO, "match"))
            assert [row.run_id for row in actual.rows] == ["z-original-exact", "z-original-null"]
            tracing: list[str] = []
            reader.set_trace_callback(tracing.append)
            with pytest.raises(contract.HostStoreOperationReadError, match="^INTERNAL_INTEGRITY$"):
                _list(reader, contract.HostStoreRunListActiveRequestV1())
            assert any("LIMIT 4097" in sql for sql in tracing)
            assert not any("ORDER BY" in sql or "metadata_json" in sql for sql in tracing)
        writer.execute("DELETE FROM runs WHERE run_id='a-0000'")
    with closing(_reader(db)) as reader:
        actual = _list(reader, contract.HostStoreRunListActiveRequestV1())
        assert actual.count == 4096 and actual.rows[0].run_id == "a-0001" and actual.rows[-1].run_id == "z-original-null"


@pytest.mark.parametrize("encoding", ("UTF-8", "UTF-16le", "UTF-16be"))
def test_first_cancel_id_intersects_native_and_public_width_caps(tmp_path: Path, encoding: str) -> None:
    """验证真实原 SQLite 128 与公共 UTF-8 128 是交集。

    Args:
        tmp_path: 测试专有 SQLite。
        encoding: 原生 SQLite encoding。
    Returns:
        无。
    Raises:
        AssertionError: SQLite CHECK、原生守卫或 wire 上界错误。
    """
    db = tmp_path / "cancel.sqlite"
    with closing(_create_stage(db, encoding=encoding)) as writer:
        _insert_run(writer, "cancel")
        update = (
            "UPDATE main.runs SET cancel_request_lineage='V1',cancel_requested_at=?,"
            "cancel_requested_reason='timeout',first_cancel_request_id=?"
        )
        first = "a" * (128 if encoding == "UTF-8" else 64)
        writer.execute(update, (_STAMP, first))
        assert writer.execute("SELECT length(CAST(first_cancel_request_id AS BLOB)) FROM runs").fetchone() == (128,)
        with closing(_reader(db)) as reader:
            row = contract.decode_host_store_run_read_response_v1(_exact(reader, "cancel")).rows[0]
            assert row.first_cancel_request_id == first
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            writer.execute(update, (_STAMP, "a" * (129 if encoding == "UTF-8" else 128)))
        if encoding != "UTF-8":
            # 精确 native128 仍可能在 strict UTF-8 表示时超过公共 128。
            writer.execute(update, (_STAMP, "一" * 64))
            assert writer.execute("SELECT length(CAST(first_cancel_request_id AS BLOB)) FROM runs").fetchone() == (128,)
            with closing(_reader(db)) as reader:
                with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
                    _exact(reader, "cancel")
        writer.execute("PRAGMA ignore_check_constraints=ON")
        writer.execute(update, (_STAMP, "a" * (129 if encoding == "UTF-8" else 65)))
    with closing(_reader(db)) as reader:
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            _exact(reader, "cancel")


@pytest.mark.parametrize("mutation", ("sort-id", "sort-time", "invalid-native", "visibility", "unknown-state"))
def test_native_bad_selected_row_fails_without_partial_results(tmp_path: Path, mutation: str) -> None:
    """直接触发错误物理形状，sort sentinel 和完整逐列读取均拒绝。

    Args:
        tmp_path: 测试拥有的隔离库。
        mutation: 精确坏值故障分支。
    Returns:
        无。
    Raises:
        AssertionError: 坏值被当成缺行或返回部分结果。
    """
    db = tmp_path / "corrupt.sqlite"
    with closing(_create_stage(db)) as writer:
        _insert_run(writer, "valid-first")
        _insert_run(writer, "selected-corrupt")
        writer.execute("PRAGMA ignore_check_constraints=ON")
        sql = {
            "sort-id": "run_id=?", "sort-time": "created_at=?", "invalid-native": "metadata_json=CAST(? AS TEXT)",
            "visibility": "run_visibility=?", "unknown-state": "state=?",
        }[mutation]
        value = {
            "sort-id": "x" * 257, "sort-time": "x" * 33, "invalid-native": b"\x80", "visibility": "UNKNOWN",
            "unknown-state": "not-an-original-state",
        }[mutation]
        if mutation == "visibility":
            writer.execute("DELETE FROM runs WHERE run_id='selected-corrupt'")
            _insert_run(writer, "selected-corrupt", visibility="UNKNOWN")
        else:
            writer.execute(f"UPDATE runs SET {sql} WHERE run_id='selected-corrupt'", (value,))
    with closing(_reader(db)) as reader:
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            _list(reader, contract.HostStoreRunListFilteredRequestV1())


def _metadata_with_width(size: int) -> str:
    """生成独立精确长度的合法合成交付 JSON。

    Args:
        size: 所需 ASCII JSON 实际字节数。
    Returns:
        始终不含秘密且有固定语义的 JSON 文本。
    Raises:
        AssertionError: 宽度不足以容纳固定对象。
    """
    prefix, suffix = '{"chat_key":"', '"}'
    width = size - len(prefix) - len(suffix)
    assert width > 0
    return prefix + "m" * width + suffix


def test_native_single_metadata_cap_and_pre_driver_oversize(tmp_path: Path) -> None:
    """真实 SQLite 原 TEXT 在 16MiB 边界读回，上限+1 由 native guard 拦截。

    Args:
        tmp_path: 隔离 SQLite 文件路径。
    Returns:
        无。
    Raises:
        AssertionError: 真实物理 BLOB 宏观边界改变。
    """
    db = tmp_path / "large.sqlite"
    limit = 16_777_216
    metadata = _metadata_with_width(limit)
    with closing(_create_stage(db)) as writer:
        _insert_run(writer, "max-doc", metadata=metadata)
        with closing(_reader(db)) as reader:
            actual = contract.decode_host_store_run_read_response_v1(_exact(reader, "max-doc"))
            assert actual.rows[0].metadata_json == metadata
        writer.execute("UPDATE runs SET metadata_json=?", (_metadata_with_width(limit + 1),))
    with closing(_reader(db)) as reader:
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            _exact(reader, "max-doc")


@pytest.mark.parametrize("difference", (-1, 0, 1))
def test_complete_run_response_real_byte_cap(difference: int) -> None:
    """用实际 canonical 64MiB-1、正好和超一字节测完整 cap。

    Args:
        difference: 实际总量相对 64MiB 的小偏移。
    Returns:
        无。
    Raises:
        AssertionError: 尺寸基线或完整响应提交边界错误。
    """
    row = contract.decode_host_store_run_read_response_v1(
        _response(b"\x81" + _GOLDEN_ROW, 1, epoch=1, head=b"\xab" * 32),
    ).rows[0]
    total_cap, metadata_cap = 67_108_864, 16_777_216
    # 独立 anchor row 125 含 24B metadata + 2B 头。大型原字符串头一律 5B。
    row_fixed = len(_GOLDEN_ROW) - 24 - 2 + 5
    # 前缀和 array 头合计7，两个 32B 摘要字段各35，加 1B epoch 与其键。
    fixed_bytes = 4 * row_fixed + 7 + 35 + 35 + 2
    remaining = total_cap + difference - 3 * metadata_cap - fixed_bytes
    big = _metadata_with_width(metadata_cap)
    rows = tuple(
        replace(row, run_id=f"run_{suffix}", metadata_json=big if suffix < "d" else _metadata_with_width(remaining))
        for suffix in ("a", "b", "c", "d")
    )
    if difference > 0:
        with pytest.raises(contract.HostStoreOperationReadError, match="^INTERNAL_INTEGRITY$"):
            contract._pack_run_observation_v1(rows, 4, 0, _HEAD_ZERO, maximum=4096)
    else:
        response = contract._pack_run_observation_v1(rows, 4, 0, _HEAD_ZERO, maximum=4096)
        assert len(response) == total_cap + difference


def test_rejects_cross_operation_before_sql_and_before_invalid_snapshot() -> None:
    """命名请求的精确形状必须在接触连接前校验。

    Returns:
        无。
    Raises:
        AssertionError: 畸形请求触发了本来不应发生的 SQLite 读。
    """
    con = sqlite3.connect(":memory:")
    con.close()
    for request in (contract.HostStoreRunReadRequestV1(""), contract.HostStoreRunReadRequestV1("x" * 257)):
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            handlers._read_run_v1(con, request)
    for owner in (
        contract.HostStoreRunListActiveForOwnerRequestV1(True),
        contract.HostStoreRunListActiveForOwnerRequestV1(42, b"short"),
        contract.HostStoreRunListActiveForOwnerRequestV1(42, pack(">d", float("inf"))),
        contract.HostStoreRunListActiveForOwnerRequestV1(42, pack(">d", -1.0)),
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            handlers._list_runs_v1(con, owner)
    with closing(sqlite3.connect(":memory:")) as rw:
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._list_runs_v1(rw, contract.HostStoreRunListActiveRequestV1())


@pytest.mark.parametrize(("field", "bad"), (
    ("run_id", "x\x00"), ("session_id", ""), ("service_type", ""), ("scene_name", "x" * 257),
    ("state", "READY"), ("created_at", "2026-02-30T00:00:00Z"), ("started_at", _STAMP),
    ("completed_at", _STAMP), ("error_summary", "x" * 65_537), ("cancel_requested_at", _STAMP),
    ("cancel_requested_reason", "TIMEOUT"), ("first_cancel_request_id", "x" * 129), ("cancel_request_lineage", "UNKNOWN"),
    ("cancel_reason", "timeout"), ("owner_pid", True), ("owner_process_start_time", b"short"), ("owner_boot_id", ""),
    ("metadata_json", '{"chat_key":" 合成 "}'), ("row_version", -1),
))
def test_each_public_field_rejects_semantically_invalid_payload(field: str, bad: int | str | bytes | None) -> None:
    """二次根核对不能掩盖十九个原子字段本身的错误。

    Args:
        field: 唯一要变异的公开原列。
        bad: 语义非法的合成值。
    Returns:
        无。
    Raises:
        AssertionError: 单独的生产 row encoder 未拒绝错误字段。
    """
    golden = contract.decode_host_store_run_read_response_v1(
        _response(b"\x81" + _GOLDEN_ROW, 1, epoch=1, head=b"\xab" * 32),
    )
    altered = replace(golden.rows[0], **{field: bad})
    with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
        contract._encode_run_row(altered)


def test_response_decode_rejects_freshly_rehashed_bad_metadata_and_structure() -> None:
    """重算外层真根仍无法穿透独立 row parser。

    Returns:
        无。
    Raises:
        AssertionError: 原行非法但新生成 root 通过了响应解析。
    """
    original = '{ "chat_key": "合成" }'.encode()
    marker = b"\x11\x78\x18" + original
    assert _GOLDEN_ROW.count(marker) == 1
    for metadata in (b'{"filtered":null}', b'{"chat_key":"\\ud800"}', b'{"filtered":3}', b'{"chat_key":{}}'):
        assert len(metadata) < 24
        row = _GOLDEN_ROW.replace(marker, b"\x11" + bytes((0x60 + len(metadata),)) + metadata)
        raw = _response(b"\x81" + row, 1, epoch=1, head=b"a" * 32)
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            contract.decode_host_store_run_read_response_v1(raw)
    for row in (b"\xb4" + _GOLDEN_ROW[1:] + b"\x13\xf6", _GOLDEN_ROW.replace(b"\x0e\x18\x2a", b"\x0e\xf5")):
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            contract.decode_host_store_run_read_response_v1(_response(b"\x81" + row, 1))
    with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
        contract.decode_host_store_run_list_response_v1(_response(b"\x82" + _GOLDEN_ROW * 2, 2))
