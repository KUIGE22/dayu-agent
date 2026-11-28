"""真实 PG16 SQL 正文 AST 分类、原文 CREATE 后拒绝与缺依赖诊断。"""

from pathlib import Path

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_cross_migration import _quiesce_own_cluster as _quiesce_own_cluster
from tests.integration.investment.test_b0_q60_post_create_policy import _source
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import q60_post_create as guard
from utils import q60_function_post_create as functions
from utils import q60_table_post_create as tables

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_DDL = "CREATE FUNCTION dayu_platform.q60_ast_test() RETURNS integer LANGUAGE sql AS $body$%s$body$;"


@pytest.mark.parametrize("body", [
    "SELECT 1 WHERE (true)",
    "SELECT 1 WHERE ROW(1,2)=ROW(1,2)",
    "WITH x AS (SELECT 1 AS n) SELECT n FROM x",
    "SELECT EXTRACT(year FROM DATE '2020-01-01')::integer",
    "SELECT x.n FROM (VALUES (1)) x(n) JOIN (VALUES (1)) y(n) USING (n)",
])
def test_ast_structure_words_never_become_type_names(real_i: RealIState, body: str) -> None:
    """参数为独占真实 I 和结构正文；返回无；结构词误探测、意外放行或回滚漂移抛断言。"""
    baseline = _snapshot(real_i.engine)
    source = (_DDL % body).encode()
    specification = guard.compile_function_source(source)
    kinds = {kind for kind, _ in guard.sql_body_nodes(specification.body)}
    assert "SelectStmt" in kinds
    # 原样 CREATE 成功后才调用验后，拒绝必须来自完整语义门禁而非 42601。
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        functions.verify_created_function(connection, witness, before, source, {})
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary in (
        "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED", "Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED")
    assert _snapshot(real_i.engine) == baseline


def test_a068_same_pinned_text_creates_then_explicitly_refuses_binding(real_i: RealIState) -> None:
    """参数为真实 I；返回无；原 selector 漂移、CREATE 失败、错误拒绝码或根回滚漂移抛断言。"""
    source, _, bindings = _source("a068:s0031")
    baseline = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("""CREATE TABLE dayu_platform.common_outcome_snapshots (
            tenant_id uuid, experiment_id uuid, experiment_version bigint, experiment_config_sha256 char(64),
            outcome_snapshot_id uuid, outcome_snapshot_version bigint, outcome_snapshot_sha256 char(64),
            snapshot_state text)""")
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        assert connection.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_proc WHERE proname="
            "'_common_forward_parent_is_sealed_v1'").scalar_one() == 1
        functions.verify_created_function(connection, witness, before, source, bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED"
    assert _snapshot(real_i.engine) == baseline


@pytest.mark.parametrize(("body", "bindings", "state", "message"), [
    ("SELECT dayu_platform.q60_missing_fn()", {"dayu_platform.q60_missing_fn": ("dayu_platform.q60_missing_fn()",)},
     "42883", "Q60_BODY_DEPENDENCY_MISSING:dayu_platform.q60_missing_fn()"),
    ("SELECT pg_catalog.q60_missing_fn()", {}, "42883", "Q60_BODY_CATALOG_ROUTINE_MISSING:pg_catalog.q60_missing_fn"),
    ("SELECT 1::dayu_platform.q60_missing_type", {}, "42704", 'Q60_BODY_CAST_TYPE_MISSING:"dayu_platform"."q60_missing_type"'),
])
def test_real_missing_ast_dependencies(real_i: RealIState, body: str, bindings: dict[str, tuple[str, ...]],
                                       state: str, message: str) -> None:
    """参数为真实 I、正文、签名图和精确诊断；返回无；真实缺项未拒绝或诊断不符抛断言。"""
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        # SQL CREATE 的原生检查本身可能拒绝缺项；这里直接检验验后器的独立目录诊断。
        guard.verify_body_dependencies(connection, guard.compile_function_source((_DDL % body).encode()), bindings)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == state
    assert refused.value.orig.diag.message_primary == message


def test_closed_sql_scalar_has_exact_catalog_delta(real_i: RealIState) -> None:
    """参数为真实 I；返回无；闭合 SQL 标量未真正验后或目录/回滚失配时抛断言。"""
    source = (_DDL % "SELECT 1").encode()
    baseline = _snapshot(real_i.engine)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode())
        result = functions.verify_created_function(connection, witness, before, source, {})
        assert result["result"] == "pass" and result["exact_object_delta"] is True
        assert result["body"] == {"validation_status": "ran", "result": "pass", "dependency_count": 0}
        connection.rollback()
    assert _snapshot(real_i.engine) == baseline
