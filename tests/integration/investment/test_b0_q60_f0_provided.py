"""原真实I已提供索引的四项PG验证；不修改F0或固定原件，所有测试根始终回滚。"""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from pathlib import Path
import time

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, event
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_reference_baseline import _only_select
from tests.integration.investment.test_b0_q60_post_create_policy import _source
from utils import check_q60_install_order as order
from utils import q60_table_post_create as tables
from utils.q60_f0_provided_catalog import verify_f0_provided_index
from utils.q60_f0_provided_objects import build_f0_provided_inventory
from utils.q60_f0_provided_order import transform_f0_provided_order
from utils.q60_f0_provided_preparation import prepare_f0_provided_inputs
from utils.q60_pg16_ast import array, record
from utils.q60_provider_order_v2 import prepare_provider_inputs
from utils.run_q60_creation_slice import _catalog_bytes

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_ID = "a015:p2443"
_NAME = "dayu_platform.ix_q1_outcome_readback"
_PARENT = "dayu_platform.agent_run_outcome_commits"
_SHA = "df3d2e5cec6991ba4636b61cf4a307c619dacc4f3df93f04af0c798d8970d131"
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_QUIET_SECONDS = 30.0
_POLL_SECONDS = 0.1


@pytest.fixture(scope="module", autouse=True)
def _quiet_own_cluster(real_i: RealIState) -> None:
    """参数为独占临时原I；返回无；仅控制自身集群后台维护，超时抛异常；不修改F0目录或验证输入。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _QUIET_SECONDS
        while conn.exec_driver_sql("SELECT current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_F0_TEST_CLUSTER_NOT_QUIET")
            time.sleep(_POLL_SECONDS)


@contextmanager
def _root(state: RealIState) -> Iterator[Connection]:
    """参数为真实I；产出显式根连接；成功和失败均finally整根回滚，异常原样传播。"""
    with state.engine.connect() as conn:
        transaction = conn.begin()
        try:
            yield conn
        finally:
            if transaction.is_active:
                transaction.rollback()


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为真实I；返回原锁/严格M3下全目录、core及TOAST快照；准入或读取错误传播。"""
    with _root(state) as conn:
        witness = acquire_migration_lock(conn)
        require_human_session_schema(conn, witness)
        return tables.capture_table_catalog(conn, witness)


def _restored(state: RealIState, original: dict[str, JsonValue], anchor: bytes) -> None:
    """参数为原I及初始目录/anchor；返回无；任何约定目录、原头、历史、TOAST或anchor残留抛断言。"""
    assert _snapshot(state) == original and state.anchor.read_bytes() == anchor
    print("Q60_F0_PROVIDED_ROOT_RESTORE: full catalog/core/TOAST/history/anchor PASS", flush=True)


def _source_bytes() -> bytes:
    """参数无；返回重核完整原资产/selector及独立SHA的P1索引SQL；任何漂移抛断言。"""
    source, digest, _ = _source(_ID)
    assert digest == _SHA == sha256(source).hexdigest()
    return source


def _context(conn: Connection, witness: MigrationLockWitness) -> dict[str, JsonValue]:
    """参数为同一原根/原锁；返回路径固定后实际原I保护像；不建任何Q60对象，原准入错误传播。"""
    require_human_session_schema(conn, witness)
    conn.exec_driver_sql("SET LOCAL search_path=pg_catalog,pg_temp")
    return tables.capture_table_catalog(conn, witness)


@contextmanager
def _read_only(conn: Connection) -> Iterator[list[str]]:
    """参数为原连接；产出实际SQL记录且只准SELECT/原协议固定锁；DDL或其它语句抛断言，退出必移除监听。"""
    seen: list[str] = []
    listener = partial(_only_select, seen=seen)
    event.listen(conn, "before_cursor_execute", listener)
    try:
        yield seen
    finally:
        event.remove(conn, "before_cursor_execute", listener)


def _candidate(conn: Connection, witness: MigrationLockWitness) -> dict[str, JsonValue]:
    """参数为原强准入根；返回本根真实基线与全原件扫描唯一交集；数量/身份/来源不符抛断言。"""
    graph, policy = prepare_provider_inputs(_ROOT, conn, witness)
    inventory = build_f0_provided_inventory(_ROOT, graph, policy)
    rows = order.rows(inventory, "rows")
    assert len(rows) == 1 and rows[0]["id"] == _ID and rows[0]["kind"] == "index" and rows[0]["name"] == _NAME
    assert record(inventory["counts"])["native_creators"] == 4218
    assert record(inventory["counts"])["generated_actions"] == 39
    assert inventory["recorded_inventory_matches_recomputed"] is True
    return rows[0]


def test_real_i_index_definition_is_verified_read_only(real_i: RealIState) -> None:
    """参数为fresh原I；返回无；唯一候选目录事实/源定义/严格I不符、验真写入或根恢复不完整时抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with _root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _context(conn, witness)
            with _read_only(conn) as seen:
                candidate = _candidate(conn, witness)
                receipt = verify_f0_provided_index(conn, witness, protected, _source_bytes(), candidate)
                assert receipt["status"] == "f0_provided_verified"
                assert all(receipt[key] is True for key in ("strict_I_verified", "definition_verified", "catalog_verified", "source_provenance_verified", "descriptor_verified", "catalog_unchanged", "read_only"))
                assert receipt["expected"] == receipt["observed"]
                definition = record(record(receipt["observed"])["definition"])
                assert definition["name"] == _NAME and definition["parent"] == _PARENT
                assert definition["method"] == "btree" and definition["handler"] == "pg_catalog.bthandler"
                for key in ("unique", "nulls_not_distinct", "primary", "exclusion", "clustered", "replica_identity", "check_xmin"):
                    assert definition[key] is False
                for key in ("immediate", "valid", "ready", "live"):
                    assert definition[key] is True
                assert definition["acl"] is definition["predicate"] is definition["expressions"] is None
                keys = [record(value) for value in array(definition["keys"])]
                assert [key["column"] for key in keys] == ["tenant_id", "job_run_id", "correlation_id", "reserved_host_run_id"]
                assert [key["attnum"] for key in keys] == [1, 3, 4, 5]
                assert [key["opclass"] for key in keys] == ["pg_catalog.uuid_ops"] * 3 + ["pg_catalog.text_ops"]
                assert [key["collation"] for key in keys] == [None, None, None, "pg_catalog.default"]
                assert [key["option"] for key in keys] == [0, 0, 0, 0]
                catalog = record(record(receipt["observed"])["protected_catalog"])
                parent, index = record(catalog["parent"]), record(catalog["relation"])
                owner: JsonValue = conn.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_roles WHERE rolname=session_user").scalar_one()
                assert parent["relowner"] == index["relowner"] == definition["owner"] == owner
                assert record(candidate["baseline"])["oid"] == int(str(index["oid"]))
                assert record(catalog["index"])["indkey"] == [1, 3, 4, 5]
                assert receipt["counts_as_installation_step"] is receipt["installable"] is receipt["live_acl_verified"] is False
                assert tables.capture_table_catalog(conn, witness) == protected
                assert seen and _source_bytes().decode() not in seen
    finally:
        _restored(real_i, original, anchor)


def test_extra_p1_key_conflicts_without_catalog_or_graph_removal(real_i: RealIState) -> None:
    """参数为fresh原I；返回无；额外索引键源变异被verified、无真实conflict保留或原目录/原根变化时抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    source = _source_bytes()
    changed = source.replace(b"NULLS LAST);", b'NULLS LAST, "sink_key_sha256" "pg_catalog"."bpchar_ops" ASC NULLS LAST);')
    assert changed != source
    try:
        with _root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _context(conn, witness)
            with _read_only(conn):
                graph, policy = prepare_provider_inputs(_ROOT, conn, witness)
                inventory = build_f0_provided_inventory(_ROOT, graph, policy)
                candidate, = order.rows(inventory, "rows")
                receipt = verify_f0_provided_index(conn, witness, protected, changed, candidate)
                assert receipt["status"] == "f0_definition_conflict"
                assert receipt["catalog_verified"] is False and receipt["runtime_removed"] is False
                assert receipt["blocked_reasons"] == ["f0_definition_conflict"]
                assert tables.capture_table_catalog(conn, witness) == protected
                from_digest = sha256(_catalog_bytes(protected)).hexdigest()
                report: dict[str, JsonValue] = {"format": "DAYU_Q60_F0_PROVIDED_VERIFICATION_V1", "strict_I_verified": True,
                    "source_inventory": inventory, "rows": [receipt], "counts": {"candidates": 1, "verified": 0, "conflicts": 1},
                    "read_only": True, "catalog_unchanged": True, "baseline_catalog_sha256": from_digest,
                    "installable": False, "live_acl_verified": False}
                projected, selected = transform_f0_provided_order(graph, policy, report)
                assert _ID in {order.text_value(row["id"]) for row in order.rows(selected, "steps")}
                assert projected["excluded_f0_provided"] == []
                retained, = order.rows(projected, "retained_f0_candidates")
                assert retained["id"] == _ID and retained["removed_from_active_execution"] is False
                assert "f0_definition_conflict" in array(retained["issues"])
                assert tables.capture_table_catalog(conn, witness) == protected
    finally:
        _restored(real_i, original, anchor)


def test_original_raw_create_still_fails_with_42p07(real_i: RealIState) -> None:
    """参数为fresh原I；返回无；原CREATE重复错误被吞掉/改写或根恢复不完整时抛断言；这是唯一刻意发送DDL的负控制。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with pytest.raises(DBAPIError) as refused, _root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            _context(conn, witness)
            conn.exec_driver_sql(_source_bytes().decode(), execution_options={"no_parameters": True})
        assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42P07"
        assert refused.value.orig.diag.message_primary == 'relation "ix_q1_outcome_readback" already exists'
    finally:
        _restored(real_i, original, anchor)


def test_main_preparation_projects_only_verified_index_and_restores_root(real_i: RealIState) -> None:
    """参数为fresh原I；返回无；主prep非只读、错误移步/重定向、伪计执行、路径或全根未恢复时抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with _root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _context(conn, witness)
            conn.exec_driver_sql("SET LOCAL search_path=public,pg_catalog")
            path: JsonValue = conn.exec_driver_sql("SELECT current_setting('search_path')").scalar_one()
            with _read_only(conn):
                graph, policy = prepare_f0_provided_inputs(_ROOT, conn, witness)
                assert conn.exec_driver_sql("SELECT current_setting('search_path')").scalar_one() == path
                assert tables.capture_table_catalog(conn, witness) == protected
            counts = record(graph["f0_provided_counts"])
            assert counts["source_steps"] == 6901 and counts["active_steps"] == 6900 and counts["excluded_steps"] == 1
            report = record(graph["f0_provided_verification"])
            assert report["baseline_catalog_sha256"] == sha256(_catalog_bytes(protected)).hexdigest()
            assert report["counts"] == {"candidates": 1, "verified": 1, "conflicts": 0}
            assert report["catalog_unchanged"] is report["strict_I_verified"] is True
            exclusions = order.rows(graph, "excluded_f0_provided")
            assert len(exclusions) == 1 and exclusions[0]["id"] == _ID
            assert exclusions[0]["counts_as_p1_execution"] is exclusions[0]["source_bytes_rewritten"] is False
            active = {order.text_value(row["id"]): row for row in order.rows(graph, "steps")}
            assert _ID not in active and _ID not in {order.text_value(row["id"]) for row in order.rows(policy, "steps")}
            for row in order.rows(graph, "source_raw_steps"):
                if _ID in array(row["requires"]):
                    assert _FRONTIER in array(active[order.text_value(row["id"])]["requires"])
            assert all(_ID not in array(row["requires"]) for row in active.values())
            assert graph["installable"] is policy["installable"] is graph["live_acl_verified"] is False
    finally:
        _restored(real_i, original, anchor)
