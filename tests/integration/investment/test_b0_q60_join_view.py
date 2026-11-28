"""真实 I 独占库上核验 Q60 security-barrier 行等值 JOIN 视图及错语语义拒绝。"""

from time import monotonic, sleep
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_type_view import (
    _ROLLBACK,
    _Rollback,
    _assert_restored,
    _assert_result,
    _snapshot,
)
from utils import q60_table_post_create as tableguard
from utils.build_q60_formal_inputs import read_source
from utils.q60_alter_post_create import execute_verified_alter
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_type_view import verify_created_view

pytestmark = pytest.mark.integration
_JOIN_VIEW_SOURCE = b"""CREATE VIEW dayu_platform.q60_verified_join_view WITH (security_barrier=true) AS
SELECT c.id,c.slug FROM dayu_platform.organizations AS c
JOIN dayu_platform.organizations AS p ON (c.id,c.slug)=(p.id,p.slug)
WHERE p.status='active';"""
_QUIESCE_SECONDS = 10.0
_POLL_SECONDS = 0.05
_ROOT = Path(__file__).resolve().parents[3]
_POLICY = _ROOT / "docs/plans/q60-formal-20261125/creation-policy-v1.json"
_BASE_TABLES = (
    "common_outcome_snapshots",
    "shadow_portfolio_snapshots",
    "portfolio_outcomes",
    "unit_outcomes",
    "assessment_correctness_labels",
    "pair_deltas",
    "assessment_calibration_metrics",
)


@pytest.fixture(scope="module", autouse=True)
def _quiesce_own_cluster(real_i: RealIState) -> None:
    """参数为本模块独占且结束销毁的真实I；返回无；暂停自动维护或等待失败抛异常。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _QUIESCE_SECONDS
        while True:
            disabled = connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off"
            workers = connection.exec_driver_sql(
                "SELECT count(*) FROM pg_stat_activity WHERE backend_type='autovacuum worker'"
            ).scalar_one()
            if disabled and workers == 0:
                break
            assert monotonic() < deadline
            sleep(_POLL_SECONDS)


def test_real_security_barrier_row_equality_join_and_dependencies(real_i: RealIState) -> None:
    """参数为真实I；返回无；行等值JOIN解析、双别名列依赖或整根回滚不符抛断言。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(_JOIN_VIEW_SOURCE.decode(), execution_options={"no_parameters": True})
        result = verify_created_view(connection, witness, before, _JOIN_VIEW_SOURCE)
        _assert_result(result, "pg_catalog.pg_class", _JOIN_VIEW_SOURCE)
        body = result["body"]
        assert isinstance(body, dict)
        organization = connection.exec_driver_sql(
            "SELECT 'dayu_platform.organizations'::regclass::oid::bigint"
        ).scalar_one()
        assert body["parent_oids"] == {"c": organization, "p": organization}
        assert body["column_numbers"] == {"c": [1, 2], "p": [1, 2, 4]}
        raise _Rollback(_ROLLBACK)
    _assert_restored(real_i, original, anchor)


@pytest.mark.parametrize("actual", [
    _JOIN_VIEW_SOURCE.replace(b"(c.id,c.slug)=(p.id,p.slug)", b"(c.id,c.slug)=(p.id,p.display_name)"),
    _JOIN_VIEW_SOURCE.replace(b"p.status='active'", b"c.status='active'"),
    _JOIN_VIEW_SOURCE.replace(b"SELECT c.id,c.slug", b"SELECT p.id,c.slug"),
    _JOIN_VIEW_SOURCE.replace(b"security_barrier=true", b"security_barrier=false"),
])
def test_wrong_join_view_semantics_are_rejected(real_i: RealIState, actual: bytes) -> None:
    """参数为真实I和错误JOIN视图；返回无；连接列/别名/投影/屏障漂移未55000拒绝或整根未回滚抛断言。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(actual.decode(), execution_options={"no_parameters": True})
        verify_created_view(connection, witness, before, _JOIN_VIEW_SOURCE)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_restored(real_i, original, anchor)


def _pinned_source(cache: dict[str, bytes], reference: dict[str, JsonValue]) -> bytes:
    """参数为资产缓存和固定 source_reference；返回 selector 原字节；资产/selector/SHA漂移抛断言。"""
    path = reference["source"]
    assert isinstance(path, str)
    if path not in cache:
        cache[path] = read_source(_ROOT, _ROOT.parent, path)
    raw = cache[path]
    assert len(raw) == reference["asset_bytes"] and sha256(raw).hexdigest() == reference["asset_sha256"]
    selector = reference["selector"]
    assert isinstance(selector, list) and len(selector) == 2
    start, end = selector
    assert type(start) is int and type(end) is int and 0 <= start < end <= len(raw)
    source = raw[start:end]
    assert sha256(source).hexdigest() == reference["sha256"]
    return source


@lru_cache(maxsize=1)
def _frozen_view_units() -> tuple[tuple[bytes, ...], tuple[tuple[bytes, bytes], ...]]:
    """参数无；返回7个固定前驱CREATE TABLE及6对CREATE/ALTER VIEW原字节；清单或pin不符抛断言。"""
    document = json.loads(_POLICY.read_bytes())
    assert isinstance(document, dict)
    steps = record(document)["steps"]
    cache: dict[str, bytes] = {}
    prerequisites: dict[str, bytes] = {}
    creates: dict[str, bytes] = {}
    alters: dict[str, bytes] = {}
    for value in array(steps):
        step = record(value)
        object_name = step["object"]
        identity = step["id"]
        if not isinstance(object_name, str) or not isinstance(identity, str):
            continue
        reference = record(step["source_reference"])
        if reference.get("source") is None or reference.get("selector") is None:
            continue
        if object_name in {f"table:dayu_platform.{name}" for name in _BASE_TABLES} and identity.startswith("a015:"):
            candidate = _pinned_source(cache, reference)
            if "CreateStmt" in parse_statement(candidate):
                prerequisites[object_name] = candidate
        elif object_name.startswith("view:dayu_platform.sealed_") and identity.startswith("a152:"):
            creates[object_name] = _pinned_source(cache, reference)
        elif object_name.startswith("view:dayu_platform.sealed_") and identity.startswith("a151:"):
            alters[object_name] = _pinned_source(cache, reference)
    expected_tables = {f"table:dayu_platform.{name}" for name in _BASE_TABLES}
    assert prerequisites.keys() == expected_tables
    assert creates.keys() == alters.keys() and len(creates) == 6
    ordered_tables = tuple(prerequisites[f"table:dayu_platform.{name}"] for name in _BASE_TABLES)
    ordered_views = tuple((creates[name], alters[name]) for name in sorted(creates))
    return ordered_tables, ordered_views


def test_each_frozen_view_and_owner_selector_runs_with_full_verification(real_i: RealIState) -> None:
    """参数为真实I；返回无；6份固定CREATE/ALTER VIEW任一未实跑、验后不全或整根未回滚抛断言。"""
    prerequisites, units = _frozen_view_units()
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        protected = tableguard.capture_table_catalog(connection, witness)
        for source in prerequisites:
            connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        owner = connection.exec_driver_sql(
            "SELECT 'dayu_platform_function_owner'::regrole::oid::text"
        ).scalar_one()
        for create_source, alter_source in units:
            before_create = tableguard.capture_table_catalog(connection, witness)
            connection.exec_driver_sql(create_source.decode(), execution_options={"no_parameters": True})
            created = verify_created_view(connection, witness, before_create, create_source)
            assert created["result"] == "pass" and created["source_sha256"] == sha256(create_source).hexdigest()
            before_alter = tableguard.capture_table_catalog(connection, witness)
            altered = execute_verified_alter(connection, witness, before_alter, alter_source, protected)
            assert altered["result"] == "pass" and altered["owner"] == owner
            assert altered["source_sha256"] == sha256(alter_source).hexdigest()
            assert altered["catalog"] == tableguard.capture_table_catalog(connection, witness)
        raise _Rollback(_ROLLBACK)
    _assert_restored(real_i, original, anchor)
