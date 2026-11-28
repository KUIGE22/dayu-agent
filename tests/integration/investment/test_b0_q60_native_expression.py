"""固定计划原 CASE、时间提取、类型修饰符和 DISTINCT 真实正反例，证明不是仅有语法覆盖。"""

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_post_create_policy import _inventory, _source
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import check_q60_install_order as order
from utils import q60_constraint_post_create as constraints
from utils import q60_table_post_create as tables

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(("identity", "old", "new"), [
    ("a015:p0223", b"'DRAFT'", b"'WRONG'"),
    ("a015:p0649", b"BETWEEN 1 AND 256", b"BETWEEN 1 AND 255"),
    ("a015:p1200", b"EPOCH", b"DAY"),
    ("a015:p1201", b"numeric(38,0)", b"numeric(38,1)"),
    ("a015:p1487", b"IS NOT DISTINCT FROM", b"IS DISTINCT FROM"),
])
@pytest.mark.parametrize("bad_source", [False, True])
def test_plan_native_expression_is_bound_and_wrong_source_is_rejected(real_i: RealIState, identity: str,
        old: bytes, new: bytes, bad_source: bool) -> None:
    """参数为真实 I、原步骤、错源替换和模式；返回无；正确原件误拒、错源放过或根恢复不精确抛断言。"""
    source, _, _ = _source(identity)
    declaration = constraints.compile_constraint_source(source)
    base, _ = _inventory()
    table_step = next(step for step in order.rows(base, "steps") if step["object"] == "table:" + declaration.relation
        and order.tokens(_source(order.text_value(step["id"]))[0])[:2] == ("create", "table"))
    table_source, _, _ = _source(order.text_value(table_step["id"]))
    assert source.count(old) > 0
    executed = source.replace(old, new) if bad_source else source
    if bad_source:
        assert executed != source and new in executed
    else:
        assert executed == source
    baseline = _snapshot(real_i.engine)
    with real_i.engine.connect() as connection:
        try:
            with connection.begin():
                witness = acquire_migration_lock(connection)
                require_human_session_schema(connection, witness)
                connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog, pg_temp',true)")
                protected = tables.capture_table_catalog(connection, witness)
                connection.exec_driver_sql(table_source.decode(), execution_options={"no_parameters": True})
                before = tables.capture_table_catalog(connection, witness)
                connection.exec_driver_sql(executed.decode(), execution_options={"no_parameters": True})
                result = constraints.verify_created_constraint(connection, witness, before, source, protected=protected)
                assert not bad_source
                assert result["validation_status"] == "ran" and result["source_semantics_match"] is True
                expression: JsonValue = result["check_expression"]
                assert isinstance(expression, dict) and expression["source_structure"] == expression["actual_structure"]
                if identity == "a015:p0649":
                    print("Q60_749_SOURCE " + str(declaration.check), flush=True)
                    print("Q60_749_ACTUAL " + str(expression["constraint_definition"]), flush=True)
                connection.rollback()
        except DBAPIError as error:
            assert bad_source, str(error)
            assert isinstance(error.orig, PgError)
            assert error.orig.sqlstate == "55000"
            assert error.orig.diag.message_primary == "Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:" + declaration.name
    assert _snapshot(real_i.engine) == baseline
