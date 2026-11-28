"""四类表约束独立实跑与错误原文拒绝：每次均还原真实 I 根目录，不以创建成功替代验收。"""

import pytest
from psycopg import Error as PgError
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import q60_table_post_create as tables
from utils import q60_constraint_post_create as constraints

pytestmark = pytest.mark.integration
_SETUP = "CREATE TABLE dayu_platform.q60_constraint_parent(id integer PRIMARY KEY); CREATE TABLE dayu_platform.q60_constraint_probe(id integer NOT NULL, parent_id integer, content char(64))"


@pytest.mark.parametrize(("definition", "wrong"), [
    ("PRIMARY KEY(id) NOT DEFERRABLE", "PRIMARY KEY(parent_id) NOT DEFERRABLE"),
    ("UNIQUE(id) NOT DEFERRABLE", "UNIQUE(parent_id) NOT DEFERRABLE"),
    ("CHECK(content ~ '^[0-9a-f]{64}$')", "CHECK(content ~ '^[0-9a-f]{63}$')"),
    ('CHECK(content COLLATE "C" ~ \'^[A-Z]{3}$\')', 'CHECK(content COLLATE "POSIX" ~ \'^[A-Z]{3}$\')'),
    ("FOREIGN KEY(parent_id) REFERENCES dayu_platform.q60_constraint_parent(id) MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE", "FOREIGN KEY(id) REFERENCES dayu_platform.q60_constraint_parent(id) MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE"),
])
@pytest.mark.parametrize("bad_source", [False, True])
def test_each_constraint_kind_checks_real_source_and_implicit_objects(real_i: RealIState, definition: str,
        wrong: str, bad_source: bool) -> None:
    """参数为真实 I、原/错 DDL 和模式；返回无；真实核验、拒绝诊断或完整回滚不符时抛断言。"""
    source = ("ALTER TABLE dayu_platform.q60_constraint_probe ADD CONSTRAINT q60_probe " + definition + ";").encode()
    executed = "ALTER TABLE dayu_platform.q60_constraint_probe ADD CONSTRAINT q60_probe " + (wrong if bad_source else definition) + ";"
    baseline = _snapshot(real_i.engine)
    with real_i.engine.connect() as connection:
        try:
            with connection.begin():
                witness = acquire_migration_lock(connection)
                require_human_session_schema(connection, witness)
                connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog, pg_temp',true)")
                protected = tables.capture_table_catalog(connection, witness)
                connection.exec_driver_sql(_SETUP, execution_options={"no_parameters": True})
                before = tables.capture_table_catalog(connection, witness)
                connection.exec_driver_sql(executed, execution_options={"no_parameters": True})
                checked = constraints.verify_created_constraint(connection, witness, before, source, protected=protected)
                assert not bad_source
                assert checked["source_semantics_match"] is checked["exact_object_delta"] is True
                assert checked["validation_status"] == "ran" and checked["result"] == "pass"
                assert type(checked["oid"]) is int and checked["oid"] > 0
                connection.rollback()
        except DBAPIError as error:
            assert bad_source, str(error)
            assert isinstance(error.orig, PgError)
            assert error.orig.sqlstate == "55000"
            assert error.orig.diag.message_primary is not None
            assert error.orig.diag.message_primary.startswith(("Q60_TABLE_SOURCE_MISMATCH:", "Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:"))
    assert _snapshot(real_i.engine) == baseline
