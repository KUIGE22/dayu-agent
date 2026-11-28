"""函数 CREATE 处理器直接接入完整目录：原件正控制与错误正文拒绝，均在真实 I 上全根回滚。"""

from hashlib import sha256

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_post_create_policy import _source
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, _snapshot, real_i as real_i
from utils import q60_function_post_create as functions
from utils import q60_table_post_create as tables

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("bad_source", [False, True])
def test_function_handler_verifies_original_source_not_just_successful_create(real_i: RealIState, bad_source: bool) -> None:
    """参数为真实 I 与错源模式；返回无；原函数拒绝、错源放行或全根恢复不精确时抛断言。"""
    source, digest, bindings = _source("a000:s1611")
    assert sha256(source).hexdigest() == digest
    executed = source.replace(b"RETURN 'null'", b"RETURN 'wrong'") if bad_source else source
    assert (executed != source) is bad_source
    baseline = _snapshot(real_i.engine)
    with real_i.engine.connect() as connection:
        try:
            with connection.begin():
                witness = acquire_migration_lock(connection)
                require_human_session_schema(connection, witness)
                before = tables.capture_table_catalog(connection, witness)
                connection.exec_driver_sql(executed.decode(), execution_options={"no_parameters": True})
                result = functions.verify_created_function(connection, witness, before, source, bindings)
                assert not bad_source
                assert result["source_semantics_match"] is result["exact_object_delta"] is True
                assert result["validation_status"] == "ran" and result["result"] == "pass"
                body = result["body"]
                assert isinstance(body, dict) and body["validation_status"] == "ran" and body["result"] == "pass"
                connection.rollback()
        except DBAPIError as error:
            assert bad_source
            assert isinstance(error.orig, PgError)
            assert error.orig.sqlstate == "55000"
            assert error.orig.diag.message_primary == "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:prosrc"
    assert _snapshot(real_i.engine) == baseline
