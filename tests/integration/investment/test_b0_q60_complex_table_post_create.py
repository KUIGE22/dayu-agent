"""复合 CREATE TABLE 的真实 PG 正反例；每例比对列、默认/生成式、约束、索引、依赖并整根回滚。"""

import pytest
from psycopg import Error as PgError
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import q60_table_post_create as tables

pytestmark = pytest.mark.integration

_PARENT = """CREATE TABLE dayu_platform.q60_complex_parent (
 tenant_id uuid NOT NULL, parent_id bigint NOT NULL, PRIMARY KEY (tenant_id,parent_id)
);"""
_SOURCE = b"""CREATE TABLE dayu_platform.q60_complex_probe (
 tenant_id uuid NOT NULL,
 item_id bigint NOT NULL,
 base bigint NOT NULL CHECK (base > 0),
 mode integer NOT NULL DEFAULT 1 CHECK (mode = 1),
 code char(64) NOT NULL CHECK (code COLLATE \"C\" ~ '^[0-9a-f]{64}$'),
 doubled bigint GENERATED ALWAYS AS (base * 2) STORED,
 other text,
 PRIMARY KEY (tenant_id,item_id),
 UNIQUE (tenant_id,code),
 FOREIGN KEY (tenant_id,item_id) REFERENCES dayu_platform.q60_complex_parent (tenant_id,parent_id)
   MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT,
 CHECK (doubled >= base)
);"""
_MUTATIONS = (
    (b"base > 0", b"base > 1"),
    (b"DEFAULT 1", b"DEFAULT 2"),
    (b"base * 2", b"base * 3"),
    (b"UNIQUE (tenant_id,code)", b"UNIQUE (tenant_id,other)"),
    (b"ON DELETE RESTRICT", b"ON DELETE CASCADE"),
)


def _baseline(state: RealIState) -> dict[str, JsonValue]:
    """参数为独占真实 I；返回持锁完整目录；准入或读取失败传播。"""
    with state.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return tables.capture_table_catalog(connection, witness)


@pytest.mark.parametrize("mutation", (None, *_MUTATIONS))
def test_complex_table_semantics_and_root_rollback(real_i: RealIState,
        mutation: tuple[bytes, bytes] | None) -> None:
    """参数为真实 I 及单字段错语义；返回无；放行漂移或回滚不精确抛断言。"""
    original = _baseline(real_i)
    executed = _SOURCE if mutation is None else _SOURCE.replace(*mutation)
    try:
        with real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            connection.exec_driver_sql(_PARENT, execution_options={"no_parameters": True})
            before = tables.capture_table_catalog(connection, witness)
            connection.exec_driver_sql(executed.decode(), execution_options={"no_parameters": True})
            result = tables.verify_created_table(connection, witness, before, _SOURCE)
            assert mutation is None
            assert result["validation_status"] == "ran" and result["result"] == "pass"
            assert result["source_semantics_match"] is result["exact_object_delta"] is True
            column_semantics = result["column_semantics"]
            constraint_semantics = result["constraint_semantics"]
            index_semantics = result["index_semantics"]
            assert isinstance(column_semantics, list) and len(column_semantics) == 7
            assert isinstance(constraint_semantics, list) and len(constraint_semantics) == 7
            assert isinstance(index_semantics, list) and len(index_semantics) == 2
            witness_evidence = result["witness"]
            assert isinstance(witness_evidence, dict)
            assert witness_evidence["dropped"] is witness_evidence["catalog_restored"] is True
            connection.rollback()
    except DBAPIError as error:
        assert mutation is not None, str(error)
        assert isinstance(error.orig, PgError)
        assert error.orig.sqlstate == "55000"
        assert error.orig.diag.message_primary == "Q60_TABLE_SOURCE_SEMANTICS_MISMATCH"
    assert _baseline(real_i) == original


def test_complex_parser_rejects_unlisted_table_feature() -> None:
    """无参数；返回无；继承表被错当复合普通表时抛断言。"""
    source = _SOURCE[:-2] + b") INHERITS (dayu_platform.q60_complex_parent);"
    with pytest.raises(ValueError):
        tables.compile_table_source(source)


@pytest.mark.parametrize("tamper", (
    "CREATE TABLE dayu_platform.q60_complex_extra(id integer);",
    "ALTER TABLE dayu_platform.q60_complex_probe OWNER TO dayu_platform_app;",
    "GRANT SELECT ON dayu_platform.q60_complex_probe TO dayu_platform_app;",
    "ALTER TABLE dayu_platform.q60_complex_probe ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE dayu_platform.q60_complex_parent ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE dayu_platform.q60_complex_parent ADD COLUMN injected integer;",
))
def test_complex_table_rejects_objects_or_relation_field_outside_source(real_i: RealIState, tamper: str) -> None:
    """参数为真实 I 及额外对象/owner/ACL/RLS 漂移；返回无；未拒绝或整根未还原抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as captured:
        with real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            connection.exec_driver_sql(_PARENT, execution_options={"no_parameters": True})
            before = tables.capture_table_catalog(connection, witness)
            connection.exec_driver_sql(_SOURCE.decode(), execution_options={"no_parameters": True})
            connection.exec_driver_sql(tamper, execution_options={"no_parameters": True})
            tables.verify_created_table(connection, witness, before, _SOURCE)
    error = captured.value
    assert isinstance(error.orig, PgError)
    assert error.orig.sqlstate == "55000"
    assert error.orig.diag.message_primary in (
        "Q60_TABLE_OBJECT_SET_MISMATCH", "Q60_TABLE_SOURCE_SEMANTICS_MISMATCH",
        "Q60_TABLE_OLD_RELATION_CHANGED", "Q60_TABLE_COLUMN_CLOSURE_MISMATCH")
    assert _baseline(real_i) == original
