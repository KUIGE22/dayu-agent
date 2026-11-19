"""五项 Host V3 私有观察的原生快照和确定性字节回归。"""

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic_ns
from typing import Callable, Iterator

import pytest

from dayu.host import host_store_v3_quiescence as quiescence
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_store_schema import initialize_host_store_v3_staging, verify_host_store_v3_seed
from dayu.host.host_store_schema_fence import (
    HostStoreSchemaFenceMode,
    _bootstrap_host_store_schema_generation_fence,
    acquire_host_store_schema_generation_fence,
)
from dayu.host.startup_preparation import resolve_host_config
from dayu.packaging.host_store_v3 import runtime_broker_handlers as handlers
from dayu.workspace_paths import build_host_store_default_path

pytestmark = pytest.mark.unit

_STAMP = "2026-11-19T21:10:00+08:00"
_LATER_TEXT = "2026-11-19T21:10:00.123456-05:00"
_METADATA = '{"delivery_target":"合成目标","delivery_channel":"synthetic","filtered":false}'
_PRIVATE_SOURCE = '{"artificial_private_source":1}'
_PRIVATE_LEASE = "artificial-private-lease"
_TIMEOUT_NS = 10_000_000_000
_ENCODINGS = ("UTF-8", "UTF-16le", "UTF-16be")
_SESSION_INSERT = (
    "INSERT INTO main.sessions(session_id,source,state,scene_name,created_at,last_activity_at,metadata_json)"
    " VALUES (?,?,?,?,?,?,?)"
)
_PENDING_INSERT = (
    "INSERT INTO main.pending_conversation_turns"
    "(pending_turn_id,session_id,scene_name,user_text,source_run_id,resumable,state,metadata_json,"
    "created_at,updated_at,resume_source_json,resume_lease_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
)
_TOMBSTONE = ("hidden", "__system_clear_intent__", "clear_intent_absent_tombstone", None, _STAMP, _STAMP, "{}")
_SessionSeed = tuple[str, str, str, str | None, str, str, str]
_SESSION_SEEDS: tuple[_SessionSeed, ...] = (
    ("a", "api", "active", "", _STAMP, _STAMP, _METADATA),
    ("Ā", "web", "closing", None, _LATER_TEXT, _STAMP, "{}"),
    ("一", "cli", "clearing", "场景", _STAMP, _STAMP, "{}"),
    ("😀", "internal", "closed", "场景", _STAMP, _STAMP, "{}"),
    _TOMBSTONE,
)
_PendingSeed = tuple[str, str, str, str, str, int, str, str]
_PENDING_SEEDS: tuple[_PendingSeed, ...] = (
    ("a", "a", "scene", " whitespace preserved ", "run_synthetic", 1, "resuming", _METADATA),
    ("Ā", "Ā", "scene", "", "run_synthetic", 1, "prepared_by_host", "{}"),
    ("一", "一", "scene", "正文", "run_synthetic", 0, "sent_to_llm", "{}"),
    ("😀", "😀", "scene", "正文", "run_synthetic", 1, "accepted_by_host", "{}"),
)
_SESSION_SHA = {
    "UTF-8": "7defca6368c2d1fd4c4ca671383840b9a2810d3de4594df1c4119e1f0c1b13f1",
    "UTF-16le": "59090d84e980d5f5b30a515e49e5f2b50c29be75a20ba3b2892f9301bda168b3",
    "UTF-16be": "7defca6368c2d1fd4c4ca671383840b9a2810d3de4594df1c4119e1f0c1b13f1",
}
_PENDING_SHA = {
    "UTF-8": "d62279e5617e091f03fd3caa8cddf5c33ac88c3c637025abe1c717f70e9d9d74",
    "UTF-16le": "712d77e37b0a503807deed82963d523beb12a63fcdd2154d9d3b666d7506aee0",
    "UTF-16be": "d62279e5617e091f03fd3caa8cddf5c33ac88c3c637025abe1c717f70e9d9d74",
}


def _seed_clear_shapes(connection: sqlite3.Connection) -> None:
    """在原 CHECK 下写入合法的合成 ACTIVE session 清理投影。

    Args:
        connection: 独占 staging 夹具的合成写连接。
    Returns:
        无。
    Raises:
        sqlite3.Error: 真实原 CHECK 拒绝任何物理字段。
    """
    sql = (
        "UPDATE main.sessions SET clear_request_id=?, clear_status_token_id=?, clear_status_token_sha256=?,"
        "clear_generation=1, clear_authority_mode=?, clear_purpose=?, clear_peer_class=?, clear_capability=?,"
        "clear_precondition_sha256=?,clear_authority_sha256=?,clear_original_caller_instance_id=?,"
        "clear_original_connection_generation=1,clear_original_connection_state='LIVE',clear_recovery_enqueue_generation=0,"
        "clear_active_run_member_count=?,clear_active_run_members_bytes=?,clear_active_run_members_root_sha256=?,"
        "clear_session_close_stage=?,clear_run_drain_stage=?,clear_archive_stage='NOT_REQUIRED',"
        "clear_sweep_stage='PENDING',clear_replay_stage=?,clear_intent_state='ACTIVE' WHERE session_id=?"
    )
    base = ("a" * 64, "b" * 64)
    connection.execute(sql, (
        "hidden-clear", b"h" * 32, "c" * 64, "REPLACEMENT_PRESENT_OR_ABSENT",
        "INTERACTIVE_NEW_SESSION", "CLI", "SESSION_REBIND_PURGE", *base, b"h" * 16,
        None, None, None, "NOT_REQUIRED", "NOT_REQUIRED", "NOT_REQUIRED", "hidden",
    ))
    connection.execute(sql, (
        "closing-clear", b"c" * 32, "d" * 64, "ONLINE_PRESENT",
        "SESSION_CANCEL", "HOST_RUNTIME", "SESSION_CLOSE_AND_PURGE", *base, b"c" * 16,
        0, b"\x80", sha256(b"\x80").hexdigest(), "PENDING", "PENDING", "PENDING", "Ā",
    ))


def _seed_observation_rows(connection: sqlite3.Connection) -> None:
    """写入彼此可区分的合成观察事实和禁止观察的私有列。

    Args:
        connection: 当前合成暂存库写连接。
    Returns:
        无。
    Raises:
        sqlite3.Error: 原暂存 DDL 拒绝数据。
    """
    connection.executemany(_SESSION_INSERT, _SESSION_SEEDS)
    _seed_clear_shapes(connection)
    connection.executemany(
        _PENDING_INSERT, (row + (_STAMP, _STAMP, _PRIVATE_SOURCE, _PRIVATE_LEASE) for row in _PENDING_SEEDS),
    )
    connection.executemany(
        "INSERT INTO main.permits(permit_id,lane,owner_pid,acquired_at) VALUES (?,?,1,?)",
        ((str(i), lane, _STAMP) for i, lane in enumerate(("shared", "shared", "unconfigured-permit-only"))),
    )


def _inventory(workspace: Path) -> handlers.HostStoreConcurrencyLaneInventoryV1:
    """通过真实 resolver 得到四层生效配置。

    Args:
        workspace: 独立合成目录。
    Returns:
        冻结的真实解析结果。
    Raises:
        OSError 或 ValueError: 合成 run.json 无法创建或解析。
    """
    run_json = workspace / "run.json"
    run_json.write_text('{"host_config":{"lane":{"shared":3,"workspace":2}}}', encoding="utf-8")
    resolved = resolve_host_config(
        workspace_root=workspace, run_config=json.loads(run_json.read_text(encoding="utf-8")),
        service_lane_defaults={"shared": 2, "service": 1}, explicit_lane_config={"shared": 1, "cli-only": 1},
    )
    return handlers.HostStoreConcurrencyLaneInventoryV1(tuple(resolved.lane_config.items()))


def _confirm_qualification(db: Path) -> tuple[str, tuple[str, ...]]:
    """用独立合成只读连接量物理页和完整持久内容。

    Args:
        db: 真实原 V3 暂存库。
    Returns:
        原文件 SHA-256 和目录、writer、receipt、业务 data。
    Raises:
        sqlite3.Error: 连接或读回失败。
    """
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        verify_host_store_v3_seed(connection)
        sql = tuple(connection.iterdump())
        connection.rollback()
    return sha256(db.read_bytes()).hexdigest(), sql


class _ReadWitness:
    """用实际 SQLite authorizer 记录读取足迹和检测写企图。"""

    def __init__(self) -> None:
        """创建空原生证据集合。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.reads: set[tuple[str | None, str | None, str | None]] = set()
        self.pragmas: list[str | None] = []

    def __call__(
        self, action: int, arg1: str | None, arg2: str | None, schema: str | None, source: str | None,
    ) -> int:
        """只允许真正的读投影，不允许触发器、写或附加连接。

        Args:
            action: SQLite authorizer 动作。
            arg1: 表、函数或 pragma。
            arg2: 列或设置值。
            schema: SQLite schema 名。
            source: 视图或触发器来源。
        Returns:
            实际 SQLite 接受/拒绝代码。
        Raises:
            AssertionError: 意外的来源。
        """
        assert source is None
        if action == sqlite3.SQLITE_READ:
            self.reads.add((schema, arg1, arg2))
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_PRAGMA and arg2 is None:
            self.pragmas.append(arg1)
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_OK if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION) else sqlite3.SQLITE_DENY


def _verify_witness(witness: _ReadWitness) -> None:
    """独立核对三张表的读列和一次快照编码采样。

    Args:
        witness: 仅记录五项实际业务读的原生 SQLite authorizer。
    Returns:
        无。
    Raises:
        AssertionError: 意外读取任意列、表或权限设置。
    """
    expected = {
        "sessions": {"session_id", "source", "state", "scene_name", "created_at", "last_activity_at", "metadata_json"},
        "permits": {"lane"},
        "pending_conversation_turns": {
            "pending_turn_id", "session_id", "scene_name", "user_text", "source_run_id", "resumable",
            "state", "metadata_json", "updated_at",
        },
    }
    assert {table for namespace, table, _ in witness.reads} == set(expected)
    for namespace, table, column in witness.reads:
        assert namespace == "main" and table is not None
        # SQLite 表级 COUNT(*) 的可选空 column 不表示读了任一实体字段。
        assert column in expected[table] or column == ""
    assert witness.pragmas.count("encoding") == 6
    assert witness.pragmas.count("query_only") == 9


def _session_vectors(connection: sqlite3.Connection, encoding: str) -> None:
    """核对原生 Session 值、隐藏和 created_at 先序。

    Args:
        connection: 同一私有只读事务。
        encoding: 合成库的真实原生编码，期望向量按其分支。
    Returns:
        无。
    Raises:
        AssertionError: 与独立 CBOR 金样或原生顺序结果不一致。
    """
    for request_hex, expected in (
        (
            "a30001017045584143545f53455353494f4e5f4944026161",
            "77a223d3bd5c1800bfac2280c2ce85243e0241b8e786cda66a3b2db00edae8af",
        ), (
            "a30001017045584143545f53455353494f4e5f4944026668696464656e",
            "da7bfecae9c5731f3989e8a218f74cf243f17b26c649bcf82ed13097f94a4160",
        ),
    ):
        request = bytes.fromhex(request_hex)
        decoded = contract.decode_host_store_session_read_request_v1(request)
        assert contract.encode_host_store_session_read_request_v1(decoded) == request
        raw = handlers._read_session_v1(connection, decoded)
        assert sha256(raw).hexdigest() == expected
        assert contract.encode_host_store_session_read_response_v1(contract.decode_host_store_session_read_response_v1(raw)) == raw
    request = bytes.fromhex("a50001017146494c54455245445f53455353494f4e5302f603f604f6")
    decoded_list = contract.decode_host_store_session_list_request_v1(request)
    assert contract.encode_host_store_session_list_request_v1(decoded_list) == request
    wire = handlers._list_sessions_v1(connection, decoded_list)
    # 依据 SessionRegistry 对 created_at 的原排序生成该金样，保留 native BINARY 并列。
    assert sha256(wire).hexdigest() == _SESSION_SHA[encoding]
    response = contract.decode_host_store_session_list_response_v1(wire)
    order = ("Ā", "一", "😀", "a") if encoding == "UTF-16le" else ("Ā", "a", "一", "😀")
    assert tuple(row.session_id for row in response.records) == order
    assert response.records[0].state == "closing" and response.records[0].scene_name is None
    assert contract.encode_host_store_session_list_response_v1(response) == wire


def _lane_vectors(connection: sqlite3.Connection, inventory: handlers.HostStoreConcurrencyLaneInventoryV1) -> None:
    """核对真实生效配置、未知 permit lane 和零持有配置。

    Args:
        connection: 同一个已建立只读事务。
        inventory: 原 resolver 已得到的配置。
    Returns:
        无。
    Raises:
        AssertionError: lane 请求或原生响应偏离独立金样。
    """
    for request_hex, expected in (
        (
            "a3000101684f4e455f4c414e450266736861726564",
            "8ce3d7d32f185c2f1c47b9daa45512980a0b832cc76e05765a9d85eaee873eaf",
        ),
        (
            "a3000101684f4e455f4c414e45027818756e636f6e666967757265642d7065726d69742d6f6e6c79",
            "3ca0debadad7ea3059e952268a6330793d88e0862431f0d507cbaa5663921cce",
        ),
        (
            "a200010169414c4c5f4c414e4553",
            "ce6e9830f3ebada33f09557cd526a2ef0876e13fe15b6eaff88fd57f3f0a0776",
        ),
    ):
        request = bytes.fromhex(request_hex)
        decoded = contract.decode_host_store_concurrency_read_request_v1(request)
        assert contract.encode_host_store_concurrency_read_request_v1(decoded) == request
        wire = handlers._read_concurrency_v1(connection, decoded, inventory)
        assert sha256(wire).hexdigest() == expected
        assert contract.encode_host_store_concurrency_read_response_v1(contract.decode_host_store_concurrency_read_response_v1(wire)) == wire


def _pending_vectors(connection: sqlite3.Connection, encoding: str) -> None:
    """验证两种原查询都保真，并排除持有者权限和恢复源。

    Args:
        connection: 同一真实私有只读事务。
        encoding: 合成库的真实编码。
    Returns:
        无。
    Raises:
        AssertionError: 原字段/顺序/过滤或规范字节不符。
    """
    for request_hex, expected in (
        (
            "a30001017045584143545f50454e44494e475f4944026161",
            "2c02e2bbdf2572550f5b5f01adce5d70e22ecda8ee51d257c832a08996ac6a27",
        ),
        (
            "a40001017550454e44494e475f53455353494f4e5f5343454e450262c48003657363656e65",
            "74ca2cae2211bfaef48d4879c1a39e3750d52206fd71a003a9c4328dfb02b8b6",
        ),
    ):
        request = bytes.fromhex(request_hex)
        decoded = contract.decode_host_store_pending_turn_read_request_v1(request)
        assert contract.encode_host_store_pending_turn_read_request_v1(decoded) == request
        raw = handlers._read_pending_turn_v1(connection, decoded)
        assert sha256(raw).hexdigest() == expected
        assert _PRIVATE_LEASE.encode() not in raw and _PRIVATE_SOURCE.encode() not in raw
        assert contract.encode_host_store_pending_turn_read_response_v1(contract.decode_host_store_pending_turn_read_response_v1(raw)) == raw
    wire = bytes.fromhex("a60001017046494c54455245445f50454e44494e4702f603f604f605f5")
    filters = contract.decode_host_store_pending_turn_list_request_v1(wire)
    assert contract.encode_host_store_pending_turn_list_request_v1(filters) == wire
    raw_list = handlers._list_pending_turns_v1(connection, filters)
    assert sha256(raw_list).hexdigest() == _PENDING_SHA[encoding]
    assert _PRIVATE_LEASE.encode() not in raw_list and _PRIVATE_SOURCE.encode() not in raw_list
    response = contract.decode_host_store_pending_turn_list_response_v1(raw_list)
    order = ("Ā", "😀", "a") if encoding == "UTF-16le" else ("a", "Ā", "😀")
    assert tuple(row.pending_turn_id for row in response.records) == order
    assert contract.encode_host_store_pending_turn_list_response_v1(response) == raw_list


@pytest.mark.parametrize("encoding", _ENCODINGS)
def test_native_observation_vectors_under_shared_fence(encoding: str) -> None:
    """核对三种库编码下的27个原生字节向量和无写快照。

    Args:
        encoding: SQLite 真实原生编码。
    Returns:
        无。
    Raises:
        AssertionError: 日期、并列顺序、观察列、金样或完整持久状态变化。
    """
    authority = quiescence.establish_host_store_private_creation_umask_authority_v1()
    try:
        with TemporaryDirectory(prefix=".dayu-v3-observations-", dir=Path.home().resolve()) as directory:
            workspace = Path(directory)
            db = build_host_store_default_path(workspace)
            db.parent.mkdir(parents=True, mode=0o700)
            absent = quiescence.resolve_host_store_maintenance_scope(
                str(db), filesystem_limits=quiescence.HOST_STORE_FILESYSTEM_LIMITS_V1,
            )
            with _bootstrap_host_store_schema_generation_fence(
                str(workspace), scope=absent, deadline_monotonic_ns=monotonic_ns() + _TIMEOUT_NS,
                private_creation_umask_authority=authority,
            ):
                with closing(sqlite3.connect(db)) as connection:
                    # 只使用本测试三项固定 SQLite 编码。
                    connection.execute(f"PRAGMA encoding='{encoding}'")
                    connection.execute("PRAGMA foreign_keys=ON")
                    connection.execute("BEGIN IMMEDIATE")
                    initialize_host_store_v3_staging(connection)
                    _seed_observation_rows(connection)
                    connection.commit()
            before = _confirm_qualification(db)
            scope = quiescence.resolve_host_store_maintenance_scope(
                str(db), filesystem_limits=quiescence.HOST_STORE_FILESYSTEM_LIMITS_V1,
            )
            inventory = _inventory(workspace)
            with acquire_host_store_schema_generation_fence(
                str(workspace), scope=scope, mode=HostStoreSchemaFenceMode.SHARED,
                deadline_monotonic_ns=monotonic_ns() + _TIMEOUT_NS,
            ) as fence:
                with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, cached_statements=0)) as connection:
                    connection.execute("PRAGMA query_only=ON")
                    connection.execute("BEGIN")
                    verify_host_store_v3_seed(connection)
                    assert connection.execute("PRAGMA main.encoding").fetchone() == (encoding,)
                    witness = _ReadWitness()
                    connection.set_authorizer(witness)
                    _session_vectors(connection, encoding)
                    _lane_vectors(connection, inventory)
                    _pending_vectors(connection, encoding)
                    _verify_witness(witness)
                    assert connection.in_transaction
                    connection.set_authorizer(None)
                    connection.rollback()
                    fence.recheck()
            assert _confirm_qualification(db) == before
    finally:
        os.umask(authority.old_umask_audit)
        quiescence._HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1 = None


@contextmanager
def _synthetic_stage(encoding: str = "UTF-8") -> Iterator[sqlite3.Connection]:
    """打开完全合成的真实 V3 内存库，供物理异常注入。

    Args:
        encoding: 固定三种原生 encoding 之一。
    Yields:
        原 DDL 初始化且当前没有事务的连接。
    Raises:
        sqlite3.Error: 原生开库或初始化失败。
    """
    assert encoding in _ENCODINGS
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute(f"PRAGMA encoding='{encoding}'")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN IMMEDIATE")
        initialize_host_store_v3_staging(connection)
        connection.commit()
        yield connection


@contextmanager
def _take_read_snapshot(connection: sqlite3.Connection) -> Iterator[None]:
    """用真实 query_only 和 BEGIN 限定合成读事务。

    Args:
        connection: 当前的隔离原生 SQLite。
    Yields:
        一致的只读模式。
    Raises:
        sqlite3.Error: 原生切换或回滚失败。
    """
    connection.commit()
    connection.execute("PRAGMA query_only=ON")
    connection.execute("BEGIN")
    try:
        yield
    finally:
        connection.set_authorizer(None)
        connection.rollback()
        connection.execute("PRAGMA query_only=OFF")


@pytest.mark.parametrize("bad_value", ("", " ", "id ", "\u2003id", " \ta\n", "a\x00b", "界" * 86, "\ud800"))
def test_noncanonical_pending_lookup_is_rejected_before_sql(bad_value: str) -> None:
    """旧 ingress 要求已 trim 的请求，非法 DTO 不访问数据库。

    Args:
        bad_value: 暴露一个精确规范化或 UTF-8 错误。
    Returns:
        无。
    Raises:
        AssertionError: 非法请求被接受，或尝试了任何 SQLite statement。
    """
    with _synthetic_stage() as connection:
        executed: list[str] = []
        connection.set_trace_callback(executed.append)
        for request in (
            contract.HostStorePendingTurnIdRequestV1(bad_value),
            contract.HostStorePendingSessionSceneRequestV1("session", bad_value),
            contract.HostStorePendingSessionSceneRequestV1(bad_value, "scene"),
        ):
            with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
                handlers._read_pending_turn_v1(connection, request)
        for filters in (
            contract.HostStorePendingTurnListRequestV1(session_id=bad_value),
            contract.HostStorePendingTurnListRequestV1(scene_name=bad_value),
        ):
            with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
                handlers._list_pending_turns_v1(connection, filters)
        assert not executed


_DecodeRequest = Callable[[bytes], (
    contract.HostStoreSessionReadRequestV1 | contract.HostStoreSessionListRequestV1
    | contract.HostStoreConcurrencyReadRequestV1 | contract.HostStorePendingTurnReadRequestV1
    | contract.HostStorePendingTurnListRequestV1
)]
_REQUEST_CORPUS: tuple[tuple[_DecodeRequest, str], ...] = (
    (contract.decode_host_store_session_read_request_v1, "a30001017045584143545f53455353494f4e5f4944026161"),
    (contract.decode_host_store_session_list_request_v1, "a50001017146494c54455245445f53455353494f4e5302f603f604f6"),
    (contract.decode_host_store_concurrency_read_request_v1, "a200010169414c4c5f4c414e4553"),
    (contract.decode_host_store_pending_turn_read_request_v1, "a30001017045584143545f50454e44494e475f4944026161"),
    (contract.decode_host_store_pending_turn_list_request_v1, "a60001017046494c54455245445f50454e44494e4702f603f604f605f5"),
)


@pytest.mark.parametrize(("decoder", "golden_hex"), _REQUEST_CORPUS)
def test_observation_request_disallows_noncanonical_envelopes(decoder: _DecodeRequest, golden_hex: str) -> None:
    """五种请求拒绝不定长、重键、错版本、尾随和非法字节。

    Args:
        decoder: 精确操作的请求解码器。
        golden_hex: 独立肯定请求，不依赖被测 encoder。
    Returns:
        无。
    Raises:
        AssertionError: 任何错结构没有得到相同稳定分类。
    """
    raw = bytes.fromhex(golden_hex)
    first_key, version = raw[1:2], raw[2:3]
    assert (first_key, version) == (b"\x00", b"\x01")
    for bad in (
        b"", raw[:-1], raw + b"\x00", b"\xbf" + raw[1:] + b"\xff",
        raw[:2] + b"\x18\x01" + raw[3:], raw[:2] + b"\xf5" + raw[3:],
        raw[:3] + b"\x00" + raw[4:], raw[:3] + b"\x06" + raw[4:],
        raw[:5] + b"\x80" + raw[6:], b"\x00" * 2_049,
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            decoder(bad)


def test_filter_sets_and_legacy_pending_text_are_preserved() -> None:
    """实际筛选三类状态、场景、来源和渐进迁移的原待办正文。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一筛选或保真规则错误。
    """
    with _synthetic_stage() as connection:
        _seed_observation_rows(connection)
        connection.executemany(
            _PENDING_INSERT,
            [(" legacy ", "a", "other", " \n末尾 \n", "run_synthetic", 0, "sent_to_llm", "{}",
              _STAMP, _STAMP, _PRIVATE_SOURCE, _PRIVATE_LEASE)],
        )
        with _take_read_snapshot(connection):
            assert contract.decode_host_store_session_list_response_v1(
                handlers._list_sessions_v1(connection, contract.HostStoreSessionListRequestV1("active", "api", "")),
            ).records[0].session_id == "a"
            for filters in (
                contract.HostStoreSessionListRequestV1("closed", "api", ""),
                contract.HostStoreSessionListRequestV1("active", "web", ""),
                contract.HostStoreSessionListRequestV1("active", "api", "场景"),
            ):
                assert contract.decode_host_store_session_list_response_v1(handlers._list_sessions_v1(connection, filters)).records == ()
            filters = contract.HostStorePendingTurnListRequestV1("a", "other", "sent_to_llm", False)
            records = contract.decode_host_store_pending_turn_list_response_v1(handlers._list_pending_turns_v1(connection, filters)).records
            assert len(records) == 1
            assert (records[0].pending_turn_id, records[0].user_text) == (" legacy ", " \n末尾 \n")
            for pending_filters in (
                contract.HostStorePendingTurnListRequestV1("a", "other", "sent_to_llm", True),
                contract.HostStorePendingTurnListRequestV1("Ā", "other", "sent_to_llm"),
                contract.HostStorePendingTurnListRequestV1("a", "scene", "sent_to_llm"),
            ):
                assert contract.decode_host_store_pending_turn_list_response_v1(
                    handlers._list_pending_turns_v1(connection, pending_filters),
                ).records == ()
            assert contract.decode_host_store_pending_turn_read_response_v1(
                handlers._read_pending_turn_v1(connection, contract.HostStorePendingTurnIdRequestV1("missing")),
            ).record is None
            assert contract.decode_host_store_session_read_response_v1(
                handlers._read_session_v1(connection, contract.HostStoreSessionReadRequestV1("missing")),
            ).record is None


@pytest.mark.parametrize("encoding,bad_blob", (("UTF-8", "80"), ("UTF-16le", "00D8"), ("UTF-16be", "D800")))
def test_native_invalid_text_bytes_are_projection_drift(encoding: str, bad_blob: str) -> None:
    """真正的 malformed TEXT 到 typed projection 后固定分类。

    Args:
        encoding: 原库实际编码。
        bad_blob: 原生编码中的不完整序列，使用固定 SQL 字面量。
    Returns:
        无。
    Raises:
        AssertionError: sqlite3 提前 decode 或 malformed TEXT 漏检。
    """
    assert bad_blob in ("80", "00D8", "D800")
    with _synthetic_stage(encoding) as connection:
        connection.execute(_SESSION_INSERT, _SESSION_SEEDS[0])
        connection.execute(f"UPDATE main.sessions SET scene_name=CAST(X'{bad_blob}' AS TEXT) WHERE session_id='a'")
        assert connection.execute("SELECT typeof(scene_name) FROM main.sessions").fetchone() == ("text",)
        with _take_read_snapshot(connection), pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._read_session_v1(connection, contract.HostStoreSessionReadRequestV1("a"))


@pytest.mark.parametrize("encoding", ("UTF-16le", "UTF-16be"))
def test_native_utf16_fits_prelimit_but_exceeds_utf8_cap(encoding: str) -> None:
    """本地宽度合格也要复核严格 UTF-8 的256字节约束。

    Args:
        encoding: 原真正 UTF-16 存储编码。
    Returns:
        无。
    Raises:
        AssertionError: 纯 native 宽度被误判为合格。
    """
    with _synthetic_stage(encoding) as connection:
        connection.execute(_SESSION_INSERT, _SESSION_SEEDS[0])
        connection.execute("UPDATE main.sessions SET scene_name=? WHERE session_id='a'", ("场" * 86,))
        assert connection.execute("SELECT length(CAST(scene_name AS BLOB)) FROM main.sessions").fetchone() == (172,)
        with _take_read_snapshot(connection), pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._list_sessions_v1(connection, contract.HostStoreSessionListRequestV1())


@pytest.mark.parametrize("patch,params", (
    ("scene_name=zeroblob(1)", ()),
    ("scene_name=?", ("a" * 257,)),
    ("source='__system_clear_intent__'", ()),
    ("state='clear_intent_absent_tombstone'", ()),
    ("last_activity_at=?", ("2026-02-29T23:59:00Z",)),
    ("last_activity_at=?", ("2026-11-19T23:59:00+24:00",)),
    ("last_activity_at=?", ("2026-11-19T23:59:00+06:60",)),
    ("last_activity_at=?", ("2026-11-19T23:59:00.1234567+01:00",)),
))
def test_selected_session_native_shape_failure(patch: str, params: tuple[str, ...]) -> None:
    """物理非文本、超宽、半墓碑和时间均按固定漂移错误分类。

    Args:
        patch: 合成用例中固定的数据变异语句，不改原 DDL。
        params: 本测试合成业务值。
    Returns:
        无。
    Raises:
        AssertionError: 选中行损坏被隐藏或传播了内容。
    """
    with _synthetic_stage() as connection:
        connection.execute(_SESSION_INSERT, _SESSION_SEEDS[0])
        connection.execute("PRAGMA ignore_check_constraints=ON")
        connection.execute("UPDATE main.sessions SET " + patch + " WHERE session_id='a'", params)
        with _take_read_snapshot(connection), pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._read_session_v1(connection, contract.HostStoreSessionReadRequestV1("a"))


@pytest.mark.parametrize("bad_json", (
    '{"filtered":false,"filte\\u0072ed":true}',
    '{"chat_key":"\\ud800"}', '{"filtered":0}', '{"filtered":null}', '{"filtered":"false"}',
    '{"delivery_target":" untrimmed "}', '{"delivery_target":""}', '{"delivery_target":null}',
    '{"resume_lease_id":"synthetic-private"}', '{"delivery_group_id":NaN}',
    '{"delivery_channel":1.5}', '{"delivery_thread_id":' + ("[" * 2_000) + "null" + ("]" * 2_000) + "}",
    '{"chat_key":' + ("{" * 2_000) + "null" + ("}" * 2_000) + "}",
    '{"filtered":false,}', '{"chat_key":"unterminated}', '[]',
    '{' + ','.join('"filtered":false' for _ in range(9)) + '}',
))
def test_pending_metadata_refuses_ambiguous_or_unbounded_json(bad_json: str) -> None:
    """从真实 SQLite 的 TEXT 进入 JSON 字段漂移审查。

    Args:
        bad_json: 合成畸形 JSON 或不属于本投影的值。
    Returns:
        无。
    Raises:
        AssertionError: metadata 被降级为空或错误内容泄漏。
    """
    with _synthetic_stage() as connection:
        connection.execute(_PENDING_INSERT, _PENDING_SEEDS[0] + (_STAMP, _STAMP, _PRIVATE_SOURCE, _PRIVATE_LEASE))
        connection.execute("UPDATE main.pending_conversation_turns SET metadata_json=?", (bad_json,))
        with _take_read_snapshot(connection), pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._read_pending_turn_v1(connection, contract.HostStorePendingTurnIdRequestV1("a"))


def test_selected_pending_auxiliary_order_time_is_checked_but_not_on_wire() -> None:
    """列表检验 updated_at，而 GET 仍准确保持原八个字段。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 辅助排序列泄漏或未在实际列表验证。
    """
    with _synthetic_stage() as connection:
        connection.execute(_PENDING_INSERT, _PENDING_SEEDS[0] + (_STAMP, "broken", _PRIVATE_SOURCE, _PRIVATE_LEASE))
        context = '{"chat_key":"[{},] \\"quoted\\"", "filtered":true}'
        connection.execute("UPDATE main.pending_conversation_turns SET metadata_json=?", (context,))
        with _take_read_snapshot(connection):
            wire = handlers._read_pending_turn_v1(connection, contract.HostStorePendingTurnIdRequestV1("a"))
            record = contract.decode_host_store_pending_turn_read_response_v1(wire).record
            assert record is not None and record.delivery == contract.DeliveryContextV1(chat_key='[{},] "quoted"', filtered=True)
            assert b"broken" not in wire
            with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
                handlers._list_pending_turns_v1(connection, contract.HostStorePendingTurnListRequestV1())


def test_snapshot_gate_and_original_sqlite_error_remain_distinct() -> None:
    """真实只读前置漂移与 SQLite native failure 不共用错误码。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非只读事务被允许，或原生 SQLITE_AUTH 被错误包装。
    """
    request = contract.HostStoreSessionReadRequestV1("a")
    with _synthetic_stage() as connection:
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._read_session_v1(connection, request)
        connection.execute("BEGIN")
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            handlers._read_session_v1(connection, request)
        connection.rollback()
        with _take_read_snapshot(connection):
            connection.set_authorizer(_reject_sqlite_reads)
            with pytest.raises(sqlite3.DatabaseError) as captured:
                handlers._read_session_v1(connection, request)
            assert captured.value.sqlite_errorcode == sqlite3.SQLITE_AUTH


def _reject_sqlite_reads(action: int, _arg1: str | None, _arg2: str | None, _name: str | None, _source: str | None) -> int:
    """用真实 authorizer 生成 SQLite 带基码的只读失败。

    Args:
        action: 原生 SQLite 客户端触发类型。
        _arg1: 未使用的实体名。
        _arg2: 未使用的列名。
        _name: 未使用的 schema。
        _source: 未使用的来源。
    Returns:
        原生授权返回值。
    Raises:
        无。
    """
    return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ else sqlite3.SQLITE_OK


def test_native_observation_row_limit_is_total_not_pagination() -> None:
    """恰好4096条全量编码，4097条无任何部分结果。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: DB 结果被静默截断，或边界内顺序/数量错误。
    """
    with _synthetic_stage() as connection:
        connection.execute(
            "WITH RECURSIVE seq(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM seq WHERE i<4096)"
            " INSERT INTO main.sessions(session_id,source,state,created_at,last_activity_at)"
            " SELECT printf('s%04d',i),'api','active',?,? FROM seq", (_STAMP, _STAMP),
        )
        filters = contract.HostStoreSessionListRequestV1()
        with _take_read_snapshot(connection):
            actual = handlers._list_sessions_v1(connection, filters)
            records = contract.decode_host_store_session_list_response_v1(actual).records
            assert len(records) == 4_096
            assert (records[0].session_id, records[-1].session_id) == ("s0001", "s4096")
        connection.execute(_SESSION_INSERT, _SESSION_SEEDS[0])
        with _take_read_snapshot(connection), pytest.raises(contract.HostStoreOperationReadError, match="^INTERNAL_INTEGRITY$"):
            handlers._list_sessions_v1(connection, filters)


def test_native_observation_response_exact_byte_boundaries() -> None:
    """实际合成行验证完整 CBOR 的 64MiB−1、恰上限及上限+1。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 包含所有规范包装头的最终边界错误。
    """
    cap = 67_108_864
    physical_text_cap = 16_777_216
    # 独立数定头：外层 26B；单行 1B map + 8B keys + 50B 非正文、含正文5B头。
    framing = 26 + 4 * 59
    with _synthetic_stage() as connection:
        connection.executemany(
            _PENDING_INSERT, (
                (f"p{i}", f"s{i}", "x", "", "r", 0, "accepted_by_host", "{}", _STAMP, _STAMP, "", None)
                for i in range(4)
            ),
        )
        connection.execute(
            "UPDATE main.pending_conversation_turns SET user_text=printf('%.*c',?, 'x') WHERE pending_turn_id<>'p3'",
            (physical_text_cap,),
        )
        request = contract.HostStorePendingTurnListRequestV1()
        for delta in (-1, 0, 1):
            connection.execute(
                "UPDATE main.pending_conversation_turns SET user_text=printf('%.*c',?, 'x') WHERE pending_turn_id='p3'",
                (physical_text_cap - framing + delta,),
            )
            with _take_read_snapshot(connection):
                if delta > 0:
                    with pytest.raises(contract.HostStoreOperationReadError, match="^INTERNAL_INTEGRITY$"):
                        handlers._list_pending_turns_v1(connection, request)
                else:
                    wire = handlers._list_pending_turns_v1(connection, request)
                    assert len(wire) == cap + delta
                    assert wire.endswith(b"\x03\x04")
                    del wire


def test_response_list_codec_validates_count_identity_and_lane_sort() -> None:
    """纯 codec 校验唯一身份和真实 count，保持 SQL 已定列表顺序。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 合法排序被重写或非法集合被接纳。
    """
    row = contract.SessionReadRowV1("z", "api", "active", "", _STAMP, _STAMP, contract.DeliveryContextV1())
    later = contract.SessionReadRowV1("a", "api", "active", "", _STAMP, _STAMP, contract.DeliveryContextV1())
    expected = contract.HostStoreSessionListResponseV1((row, later))
    raw = contract.encode_host_store_session_list_response_v1(expected)
    assert contract.decode_host_store_session_list_response_v1(raw) == expected
    for bad in (raw[:-1], raw + b"\x00", raw[:-1] + b"\x03", raw[:-1] + b"\xf5"):
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            contract.decode_host_store_session_list_response_v1(bad)
    with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
        contract.encode_host_store_session_list_response_v1(contract.HostStoreSessionListResponseV1((row, row)))
    last = contract.LaneReadRowV1("一", 1, 0)
    first = contract.LaneReadRowV1("a", 1, 2)
    for bad_lanes in (
        contract.HostStoreConcurrencyReadResponseV1("ONE_LANE", ()),
        contract.HostStoreConcurrencyReadResponseV1("ONE_LANE", (first, last)),
        contract.HostStoreConcurrencyReadResponseV1("ALL_LANES", (first, first)),
        contract.HostStoreConcurrencyReadResponseV1("ALL_LANES", (last, first)),
    ):
        with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            contract.encode_host_store_concurrency_read_response_v1(bad_lanes)


@pytest.mark.parametrize("lanes", ((), (("duplicate", 1), ("duplicate", 2)), (("missing", 0),), (("bad", True),)))
def test_lane_inventory_enforces_exact_owner_configuration(lanes: tuple[tuple[str, int], ...]) -> None:
    """只允许有效、独立且不可变的 owner lane 配置。

    Args:
        lanes: 实际类型错误、空集、重复或非法 cap。
    Returns:
        无。
    Raises:
        AssertionError: 不合法配置落到 SQLite 查询。
    """
    with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
        handlers.HostStoreConcurrencyLaneInventoryV1(lanes)


def test_invalid_session_and_lane_dtos_precede_sql() -> None:
    """普通 Session 和并发输入也在实际 SQLite 前拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非法 DTO 触发原生查询。
    """
    with _synthetic_stage() as connection:
        queries: list[str] = []
        connection.set_trace_callback(queries.append)
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            handlers._read_session_v1(connection, contract.HostStoreSessionReadRequestV1(""))
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            handlers._list_sessions_v1(connection, contract.HostStoreSessionListRequestV1(source="__system_clear_intent__"))
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            handlers._read_concurrency_v1(
                connection, contract.HostStoreOneLaneRequestV1("bad\x00lane"),
                handlers.HostStoreConcurrencyLaneInventoryV1((("synthetic", 1),)),
            )
        encoded = bytes.fromhex("a60001017046494c54455245445f50454e44494e4702f603f604f60501")
        with pytest.raises(contract.HostStoreOperationReadError, match="^INVALID_REQUEST$"):
            contract.decode_host_store_pending_turn_list_request_v1(encoded)
        assert not queries


def test_native_sorter_materializes_only_guarded_key_witnesses() -> None:
    """从实际 handler 执行的查询复核 SQLite sorter 只接受有界原主键。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 排序读取了正文、窗口扩大或行查找绕开原主键索引。
    """
    with _synthetic_stage() as connection:
        _seed_observation_rows(connection)
        with _take_read_snapshot(connection):
            queries: list[str] = []
            connection.set_trace_callback(queries.append)
            handlers._list_sessions_v1(connection, contract.HostStoreSessionListRequestV1())
            handlers._list_pending_turns_v1(connection, contract.HostStorePendingTurnListRequestV1())
            connection.set_trace_callback(None)
            sorted_keys = [sql for sql in queries if " ORDER BY " in sql]
            exact_lookups = [sql for sql in queries if sql.endswith(" LIMIT 2")]
            assert len(sorted_keys) == 2 and len(exact_lookups) == 8
            for sql, table, key, time_column, filters in (
                (sorted_keys[0], "sessions", "session_id", "created_at", {"source", "state", "scene_name"}),
                (sorted_keys[1], "pending_conversation_turns", "pending_turn_id", "updated_at",
                 {"session_id", "state", "scene_name", "resumable"}),
            ):
                assert sql.endswith(" LIMIT 4097")
                assert f"length(CAST({key} AS BLOB))<=256" in sql
                assert f"length(CAST({time_column} AS BLOB))<=32" in sql
                witness = _ReadWitness()
                connection.set_authorizer(witness)
                plan = connection.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
                sorter = connection.execute("EXPLAIN " + sql).fetchall()
                connection.set_authorizer(None)
                assert witness.reads == {("main", table, field) for field in filters | {key, time_column}}
                assert any("USE TEMP B-TREE FOR ORDER BY" in row[3] for row in plan)
                # 仅主键三元组、两个受限排序字段及排序序号可被临时表复制。
                inserts = [row[3] for row in sorter if row[1] == "MakeRecord"]
                assert inserts and max(inserts) <= 6
            for sql in exact_lookups:
                lookups = connection.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
                assert len(lookups) == 1 and "USING INDEX sqlite_autoindex_" in lookups[0][3]
                assert "metadata_json" in sql and " ORDER BY " not in sql


def test_invalid_sort_key_or_primary_key_is_never_hidden() -> None:
    """过宽排序键和 malformed 主键各自在真实列表中保持漂移。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 受限排序改变了选中集合或产生部分响应。
    """
    with _synthetic_stage() as connection:
        _seed_observation_rows(connection)
        connection.execute("UPDATE main.sessions SET created_at=? WHERE session_id='a'", ("x" * 100_000,))
        connection.execute("UPDATE main.pending_conversation_turns SET pending_turn_id=CAST(X'80' AS TEXT) WHERE pending_turn_id='a'")
        with _take_read_snapshot(connection):
            with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
                handlers._list_sessions_v1(connection, contract.HostStoreSessionListRequestV1())
            with pytest.raises(contract.HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
                handlers._list_pending_turns_v1(connection, contract.HostStorePendingTurnListRequestV1())
