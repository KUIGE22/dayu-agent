"""Q60 函数返回 ABI：TABLE 输出目录与返回 typmod 的 PostgreSQL 16.14 实库语义。"""

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import q60_function_post_create as functions
from utils import q60_table_post_create as tables

pytestmark = pytest.mark.integration

_TABLE = b"""CREATE FUNCTION dayu_platform.q60_table_return_abi(p_value text)
RETURNS TABLE(output_hash character(64),output_alias char(17))
LANGUAGE sql STABLE ROWS 7
AS $$SELECT p_value,p_value$$;
"""
_CHARACTER = b"""CREATE FUNCTION dayu_platform.q60_character_return_abi()
RETURNS character(64) LANGUAGE sql IMMUTABLE AS $$SELECT 'x'$$;
"""
_CHAR = b"""CREATE FUNCTION dayu_platform.q60_char_return_abi()
RETURNS char(64) LANGUAGE sql IMMUTABLE AS $$SELECT 'x'$$;
"""


def _verify_and_rollback(real_i: RealIState, expected: bytes, executed: bytes) -> None:
    """参数为真实 I、期望原件与实执原件；验证函数并整根回滚；目录不符抛 PG 异常。"""
    with real_i.engine.connect() as connection, connection.begin():
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(executed.decode(), execution_options={"no_parameters": True})
        result = functions.verify_created_function(connection, witness, before, expected, {})
        assert result["source_semantics_match"] is result["exact_object_delta"] is True
        connection.rollback()


@pytest.mark.parametrize("source", (_CHARACTER, _CHAR))
def test_scalar_character_typmod_uses_pg_base_type_semantics_and_rolls_back(
        real_i: RealIState, source: bytes) -> None:
    """参数为真实 I 与 char 别名原件；返回无；非 bpchar 语义或整根残留抛断言。"""
    baseline = _snapshot(real_i.engine)
    specification = functions.functions.compile_function_source(source)
    assert specification.result == "pg_catalog.bpchar"
    assert specification.table_columns == () and specification.returns_set is False
    _verify_and_rollback(real_i, source, source)
    assert _snapshot(real_i.engine) == baseline


def test_returns_table_verifies_all_output_abi_fields_and_rolls_back(real_i: RealIState) -> None:
    """参数为真实 I；返回无；TABLE 的 record/模式/名称/类型/rows 或整根回滚不精确抛断言。"""
    baseline = _snapshot(real_i.engine)
    specification = functions.functions.compile_function_source(_TABLE)
    assert specification.result == "pg_catalog.record" and specification.returns_set is True
    assert specification.table_columns == (("output_hash", "pg_catalog.bpchar"),
        ("output_alias", "pg_catalog.bpchar"))
    _verify_and_rollback(real_i, _TABLE, _TABLE)
    assert _snapshot(real_i.engine) == baseline


@pytest.mark.parametrize(("executed", "field"), (
    (_TABLE.replace(b"output_hash", b"wrong_hash"), "proargnames"),
    (_TABLE.replace(b"output_alias char(17)", b"output_alias text"), "proallargtypes"),
    (_TABLE.replace(b"ROWS 7", b"ROWS 9"), "prorows"),
))
def test_returns_table_rejects_wrong_catalog_fields_with_root_rollback(
        real_i: RealIState, executed: bytes, field: str) -> None:
    """参数为真实 I、错实建原件与字段；返回无；未由指定目录字段拒绝或有残留抛断言。"""
    baseline = _snapshot(real_i.engine)
    with pytest.raises(DBAPIError) as captured:
        _verify_and_rollback(real_i, _TABLE, executed)
    assert isinstance(captured.value.orig, PgError)
    assert captured.value.orig.sqlstate == "55000"
    assert captured.value.orig.diag.message_primary == "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:" + field
    assert _snapshot(real_i.engine) == baseline


def test_pg16_return_typmod_is_erased_but_wrong_base_type_is_rejected(real_i: RealIState) -> None:
    """参数为真实 I；返回无；未证明 typmod 不入 pg_proc、错基类型未拒绝或回滚不精确抛断言。"""
    baseline = _snapshot(real_i.engine)
    with real_i.engine.connect() as connection, connection.begin():
        connection.exec_driver_sql(_CHARACTER.decode(), execution_options={"no_parameters": True})
        connection.exec_driver_sql(_CHAR.replace(b"char(64)", b"char(17)").decode(),
            execution_options={"no_parameters": True})
        rows = connection.exec_driver_sql("""
            SELECT p.prorettype::regtype::text,p.proretset,p.proallargtypes,p.proargmodes,
                   pg_catalog.pg_get_function_result(p.oid)
            FROM pg_catalog.pg_proc p
            WHERE p.oid IN (pg_catalog.to_regprocedure('dayu_platform.q60_character_return_abi()'),
                            pg_catalog.to_regprocedure('dayu_platform.q60_char_return_abi()'))
            ORDER BY p.proname
        """, execution_options={"no_parameters": True}).all()
        assert rows == [("character", False, None, None, "character"),
                        ("character", False, None, None, "character")]
        connection.rollback()
    wrong = _CHARACTER.replace(b"character(64)", b"text")
    with pytest.raises(DBAPIError) as captured:
        _verify_and_rollback(real_i, _CHARACTER, wrong)
    assert isinstance(captured.value.orig, PgError)
    assert captured.value.orig.diag.message_primary == "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:prorettype"
    assert _snapshot(real_i.engine) == baseline
