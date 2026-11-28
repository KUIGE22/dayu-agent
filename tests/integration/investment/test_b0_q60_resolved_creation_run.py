"""真实 0010/I 上运行 F0 投影后的创建子图，逐对象读回并验证全根回滚。"""

from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_f0_provided import (
    _candidate as _f0_candidate,
    _context as _f0_context,
    _restored as _f0_restored,
    _root as _f0_root,
    _snapshot as _f0_snapshot,
    _source_bytes as _f0_source_bytes,
)
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import check_q60_install_order as order
from utils import q60_table_post_create as table_guard
from utils.build_q60_formal_inputs import read_source
from utils.q60_f0_provided_catalog import verify_f0_provided_index
from utils.q60_f0_provided_preparation import prepare_f0_provided_inputs
from utils.q60_pg16_ast import array, record
from utils.run_q60_dependency_closed import run_dependency_closed_subgraph

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_MAINTENANCE_QUIESCE_SECONDS = 10.0
_MAINTENANCE_POLL_SECONDS = 0.05


@pytest.fixture(scope="module", autouse=True)
def _quiesce_physical_catalog_maintenance(real_i: RealIState) -> None:
    """参数为本模块独占且最终销毁的真实 I 集群；返回无；维护未静止或配置失败抛断言/原异常。

    仍逐字节比较完整目录，包括系统 TOAST 的全部字段。先暂停该测试集群的自动维护，
    防止它独立提交 pg_proc TOAST 的统计/冻结年龄，使测试把后台维护误判为 DDL 泄漏。
    不修改任何迁移准入、数据库 ACL 或被测源 DDL；不用于生产配置或共享数据库。
    """
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum = 'off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _MAINTENANCE_QUIESCE_SECONDS
        while True:
            disabled = connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off"
            workers = connection.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one()
            if disabled and workers == 0:
                break
            assert monotonic() < deadline, "Q60_TEST_CATALOG_MAINTENANCE_NOT_QUIESCENT"
            sleep(_MAINTENANCE_POLL_SECONDS)
    print("Q60_TEST_CATALOG_MAINTENANCE: isolated cluster autovacuum=off; workers=0; full catalog assertion unchanged")


def test_resolved_creates_are_actually_checked_and_fully_rolled_back(real_i: RealIState) -> None:
    """参数为独占原协议 I 库；返回无；F0 验真投影、真实执行或全根恢复不符时抛断言。"""
    anchor = real_i.anchor.read_bytes()
    outcome = run_dependency_closed_subgraph(
        real_i.engine,
        _ROOT,
        prepare_inputs=prepare_f0_provided_inputs,
    )
    report, graph = outcome.report, outcome.graph
    verification = record(graph["f0_provided_verification"])
    exclusions = order.rows(graph, "excluded_f0_provided")
    assert report["execution_kind"] == "dependency_closed_subgraph"
    assert report["root_rollback_exact"] is True and report["retained_objects"] == 0
    assert real_i.anchor.read_bytes() == anchor
    assert report["baseline_catalog_sha256"] == report["restored_catalog_sha256"]
    assert verification["baseline_catalog_sha256"] == report["baseline_catalog_sha256"]
    assert verification["catalog_unchanged"] is verification["strict_I_verified"] is True
    assert verification["counts"] == {"candidates": 1, "verified": 1, "conflicts": 0}
    assert {order.text_value(row["id"]) for row in exclusions} == {"a015:p2443"}
    entries = order.rows(report, "entries")
    assert all(entry["id"] != "a015:p2443" for entry in entries)
    source_steps = report["source_steps"]
    assert type(source_steps) is int
    assert len(array(outcome.policy["source_steps"])) == source_steps + len(exclusions)
    ordinals: list[int] = []
    for entry in entries:
        ordinal = entry["execution_ordinal"]
        assert type(ordinal) is int
        ordinals.append(ordinal)
    assert ordinals == sorted(set(ordinals))
    for entry in entries:
        if entry.get("create_status") == "ran" and entry["result"] == "pass":
            catalog = record(entry["catalog"])
            assert catalog["validation_status"] == "ran" and catalog["result"] == "pass"
            assert catalog["source_semantics_match"] is catalog["exact_object_delta"] is True
            assert type(catalog["oid"]) is int and catalog["oid"] > 0
            assert isinstance(catalog["catalog_row"], dict)
    failure = report["failure"]
    if failure is None:
        assert report["failed"] == 0 and report["executed"] == report["eligible_units"]
    else:
        rejected = record(failure)
        assert rejected["sqlstate"] != "42P07"
        assert entries[-1]["id"] == rejected["id"] and report["failed"] == 1
    print(
        "Q60_RESOLVED_F0_RUN "
        + json.dumps(
            {
                "executed": report["executed"],
                "passed": report["passed"],
                "failed": report["failed"],
                "f0_excluded": len(exclusions),
                "root_rollback_exact": report["root_rollback_exact"],
            },
            sort_keys=True,
        ),
        flush=True,
    )


def test_unverified_raw_f0_duplicate_still_fails_closed(real_i: RealIState) -> None:
    """参数为独占真实 I；返回无；未经验真的原重复 CREATE 未保留真实 42P07 时抛断言。"""
    original, anchor = _f0_snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with pytest.raises(DBAPIError) as refused, _f0_root(real_i) as connection:
            witness = acquire_migration_lock(connection)
            _f0_context(connection, witness)
            connection.exec_driver_sql(
                _f0_source_bytes().decode(),
                execution_options={"no_parameters": True},
            )
        assert isinstance(refused.value.orig, PgError)
        assert refused.value.orig.sqlstate == "42P07"
    finally:
        _f0_restored(real_i, original, anchor)


def test_definition_different_f0_duplicate_is_not_swallowed(real_i: RealIState) -> None:
    """参数为独占真实 I；返回无；内存定义漂移被投影、吞错或改动固定 SQL 时抛断言。"""
    original, anchor = _f0_snapshot(real_i), real_i.anchor.read_bytes()
    source = _f0_source_bytes()
    changed = source.replace(
        b"NULLS LAST);",
        b'NULLS LAST, "sink_key_sha256" "pg_catalog"."bpchar_ops" ASC NULLS LAST);',
    )
    assert changed != source
    try:
        with _f0_root(real_i) as connection:
            witness = acquire_migration_lock(connection)
            protected = _f0_context(connection, witness)
            receipt = verify_f0_provided_index(
                connection,
                witness,
                protected,
                changed,
                _f0_candidate(connection, witness),
            )
            assert receipt["status"] == "f0_definition_conflict"
            assert receipt["catalog_verified"] is False
            assert receipt["runtime_removed"] is False
            assert receipt["blocked_reasons"] == ["f0_definition_conflict"]
            assert table_guard.capture_table_catalog(connection, witness) == protected
        assert _f0_source_bytes() == source
    finally:
        _f0_restored(real_i, original, anchor)


def _original_table() -> bytes:
    """参数无；返回第72步固定原表 DDL；清单、原资产或 selector 任意漂移抛断言/读取异常。"""
    raw = (_ROOT / order._ORDER).read_bytes()
    assert sha256(raw).hexdigest() == _BASE_SHA
    document: JsonValue = json.loads(raw)
    assert isinstance(document, dict)
    step = order.rows(document, "steps")[71]
    assert step["id"] == "a015:p0004"
    source = read_source(_ROOT, _ROOT.parent, order.text_value(step["source"]))
    asset = next(asset for asset in order.rows(document, "assets") if asset["path"] == step["source"])
    assert len(source) == asset["bytes"] and sha256(source).hexdigest() == asset["sha256"]
    selector = step["selector"]
    assert isinstance(selector, list)
    start, end = selector
    assert type(start) is int and type(end) is int
    result = source[start:end]
    assert sha256(result).hexdigest() == step["sha256"]
    return result


@pytest.mark.parametrize(("mutation", "message"), [
    ("CREATE TABLE dayu_platform.q60_extra_table(id integer)", "Q60_TABLE_OBJECT_SET_MISMATCH"),
    ("ALTER TABLE dayu_platform.quant_artifacts ADD COLUMN extra integer", "Q60_TABLE_COLUMN_COUNT_MISMATCH"),
    ("ALTER TABLE dayu_platform.quant_artifacts ALTER COLUMN artifact_content_sha256 TYPE char(63)", "Q60_TABLE_SOURCE_MISMATCH:artifact_content_sha256:atttypmod"),
    ("ALTER TABLE dayu_platform.quant_artifacts ALTER COLUMN tenant_id DROP NOT NULL", "Q60_TABLE_SOURCE_MISMATCH:tenant_id:attnotnull"),
    ("ALTER TABLE dayu_platform.quant_artifacts OWNER TO dayu_platform_app", "Q60_TABLE_SOURCE_MISMATCH:dayu_platform.quant_artifacts:relowner"),
    ("CREATE TYPE dayu_platform.q60_extra_type AS ENUM ('unexpected')", "Q60_TABLE_ROW_TYPE_SET_MISMATCH"),
    ("CREATE FUNCTION dayu_platform.q60_extra_function() RETURNS integer LANGUAGE sql AS 'SELECT 1'", "Q60_TABLE_UNEXPECTED_CATALOG_MUTATION:routines"),
])
def test_table_postcheck_rejects_semantic_or_object_set_drift(real_i: RealIState, mutation: str, message: str) -> None:
    """参数为独占 I 与故障 SQL/稳定消息；返回无；多对象、列或属主漂移未拒绝或未全根恢复时抛断言。"""
    source = _original_table()
    before = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        catalog = table_guard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        connection.exec_driver_sql(mutation, execution_options={"no_parameters": True})
        table_guard.verify_created_table(connection, witness, catalog, source)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000" and refused.value.orig.diag.message_primary == message
    assert _snapshot(real_i.engine) == before
    with real_i.engine.begin() as connection:
        require_human_session_schema(connection, acquire_migration_lock(connection))
