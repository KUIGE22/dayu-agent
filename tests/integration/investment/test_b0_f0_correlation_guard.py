"""在独占 PG16 验证 F0 关联记录守卫及事务回滚。"""

import pytest
from psycopg.errors import RaiseException
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.migrations._f0_correlation_guard import install_f0_correlation_guard
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_backfill import _OLD_GUARD, _OLD_ROWS
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _seed,
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_TABLE = "dayu_platform.agent_run_correlations"
_ORIGINAL = "immutable column update rejected on agent_run_correlations"
_LINEAGE = "immutable invocation lineage update rejected on agent_run_correlations"
_AUTHORITY = "immutable send authority update rejected on agent_run_correlations"
_ISSUE = """
send_authority_state = 'ISSUED',
send_authority_id = 'a3f30764-1c75-4c4d-bca6-46f5a479ac40',
send_authority_fence = 1,
send_authority_issued_at = TIMESTAMPTZ '2020-01-01 00:00:10+00',
send_authority_expires_at = TIMESTAMPTZ '2020-01-01 00:00:50+00',
send_authority_request_fingerprint = repeat('a', 64),
send_authority_fingerprint = repeat('b', 64),
sink_key_sha256 = repeat('c', 64)
"""
_ISSUED_FIELDS = """
send_authority_id, send_authority_fence, send_authority_issued_at, send_authority_expires_at,
send_authority_request_fingerprint, send_authority_fingerprint, sink_key_sha256
"""
_CATALOG_IDENTITY = """
SELECT t.oid, p.oid, t.tgrelid, t.tgenabled::text, t.tgtype, t.tgisinternal,
       p.proowner, p.proacl::text, p.prosecdef, p.proconfig::text, p.prolang, p.prorettype,
       pg_catalog.pg_get_triggerdef(t.oid)
FROM pg_catalog.pg_trigger AS t
JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
WHERE t.tgrelid = 'dayu_platform.agent_run_correlations'::regclass AND NOT t.tgisinternal
"""


def _assert_guard_rejects(connection: Connection, assignments: str, state: str, message: str) -> None:
    """尝试修改指定合成行，并核对守卫 SQLSTATE 和主错误。"""
    with pytest.raises(DBAPIError) as caught, connection.begin_nested():
        connection.exec_driver_sql(
            f"UPDATE {_TABLE} SET {assignments} WHERE send_authority_state = '{state}'"
        )
    cause = caught.value.orig
    assert isinstance(cause, RaiseException)
    assert cause.sqlstate == "P0001"
    assert cause.diag.message_primary == message


def test_f0_successor_guard_preserves_catalog_and_original_immutable_fields(original_pg: Engine) -> None:
    """核对原七列、新谱系字段和函数及触发器身份。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("reserved"),))
        previous_identity = connection.exec_driver_sql(_CATALOG_IDENTITY).one()
        previous_guard = connection.exec_driver_sql(_OLD_GUARD).one()
        previous_rows = connection.exec_driver_sql(_OLD_ROWS).all()
        install_f0_correlation_schema(connection)
        install_f0_correlation_guard(connection, lock)

        assert connection.exec_driver_sql(_CATALOG_IDENTITY).one() == previous_identity
        assert connection.exec_driver_sql(_OLD_GUARD).one() != previous_guard
        assert connection.exec_driver_sql(_OLD_ROWS).all() == previous_rows
        for assignment in (
            "id = gen_random_uuid()",
            "tenant_id = gen_random_uuid()",
            "job_run_id = gen_random_uuid()",
            "attempt_id = gen_random_uuid()",
            "idempotency_key = 'synthetic_changed'",
            "reserved_host_run_id = 'run_' || repeat('f', 32)",
            "created_at = created_at + interval '1 second'",
        ):
            _assert_guard_rejects(connection, assignment, "UNISSUED", _ORIGINAL)
        for assignment in (
            "original_invocation_attempt_id = gen_random_uuid()",
            "original_invocation_attempt_fence = original_invocation_attempt_fence + 1",
            "original_invocation_attempt_token_sha256 = repeat('b', 64)",
            "invocation_authority_slot_active = false, invocation_authority_slot_fingerprint = NULL",
            "invocation_authority_slot_fingerprint = repeat('b', 64)",
            "start_dispatch_version = 1",
        ):
            _assert_guard_rejects(connection, assignment, "UNISSUED", _LINEAGE)
        assert connection.exec_driver_sql(_OLD_ROWS).all() == previous_rows
        transaction.rollback()


def test_f0_successor_guard_allows_first_issue_and_freezes_issued_tuple(original_pg: Engine) -> None:
    """核对首次完整签发、普通观察更新与签发字段冻结。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("reserved"),))
        install_f0_correlation_schema(connection)
        install_f0_correlation_guard(connection, lock)

        _assert_guard_rejects(connection, "send_authority_state = 'ISSUED'", "UNISSUED", _AUTHORITY)
        _assert_guard_rejects(
            connection, _ISSUE.replace("send_authority_fence = 1", "send_authority_fence = 2"), "UNISSUED", _AUTHORITY,
        )
        issued = connection.exec_driver_sql(
            f"UPDATE {_TABLE} SET {_ISSUE} WHERE send_authority_state = 'UNISSUED' RETURNING {_ISSUED_FIELDS}"
        ).one()
        assert all(value is not None for value in issued)
        assert issued[1] == 1
        assert tuple(issued[-3:]) == ("a" * 64, "b" * 64, "c" * 64)
        for assignment in (
            "send_authority_id = gen_random_uuid()",
            "send_authority_fence = send_authority_fence + 1",
            "send_authority_issued_at = send_authority_issued_at + interval '1 second'",
            "send_authority_expires_at = send_authority_expires_at + interval '1 second'",
            "send_authority_request_fingerprint = repeat('d', 64)",
            "send_authority_fingerprint = repeat('d', 64)",
            "sink_key_sha256 = repeat('d', 64)",
        ):
            _assert_guard_rejects(connection, assignment, "ISSUED", _AUTHORITY)
        assert connection.exec_driver_sql(f"""
            UPDATE {_TABLE}
            SET state = 'host_created', observed_at = TIMESTAMPTZ '2020-01-01 00:00:20+00',
                last_observation_sha256 = repeat('e', 64), updated_at = updated_at + interval '1 second',
                version = version + 1
            WHERE send_authority_state = 'ISSUED'
            RETURNING state, observed_at IS NOT NULL, last_observation_sha256, version, start_dispatch_version
        """).one() == ("host_created", True, "e" * 64, 2, 0)
        assert connection.exec_driver_sql(f"""
            UPDATE {_TABLE} SET send_authority_state = 'CONSUMED'
            WHERE send_authority_state = 'ISSUED' RETURNING {_ISSUED_FIELDS}
        """).one() == issued
        for target in ("ISSUED", "REVOKED", "NO_SEND_CLOSED"):
            _assert_guard_rejects(connection, f"send_authority_state = '{target}'", "CONSUMED", _AUTHORITY)
        transaction.rollback()


def test_f0_successor_guard_allows_revocation_and_close_without_reopening(original_pg: Engine) -> None:
    """核对撤销后可关闭，关闭后保留原签发字段及状态。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("reserved"),))
        install_f0_correlation_schema(connection)
        install_f0_correlation_guard(connection, lock)
        issued = connection.exec_driver_sql(
            f"UPDATE {_TABLE} SET {_ISSUE} WHERE send_authority_state = 'UNISSUED' RETURNING {_ISSUED_FIELDS}"
        ).one()
        for source, target in (("ISSUED", "REVOKED"), ("REVOKED", "NO_SEND_CLOSED")):
            assert connection.exec_driver_sql(f"""
                UPDATE {_TABLE} SET send_authority_state = '{target}'
                WHERE send_authority_state = '{source}' RETURNING {_ISSUED_FIELDS}
            """).one() == issued
            _assert_guard_rejects(connection, "send_authority_state = 'ISSUED'", target, _AUTHORITY)
            _assert_guard_rejects(connection, "send_authority_state = 'CONSUMED'", target, _AUTHORITY)
        transaction.rollback()


def test_f0_successor_guard_denies_issue_from_legacy_and_closed_unissued(original_pg: Engine) -> None:
    """确认历史终态及关闭的未签发行均不能写入一套新签发字段。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("host_succeeded", released=True), _Correlation("reserved")))
        install_f0_correlation_schema(connection)
        install_f0_correlation_guard(connection, lock)

        _assert_guard_rejects(connection, _ISSUE, "LEGACY_READBACK_ONLY", _AUTHORITY)
        _assert_guard_rejects(connection, "send_authority_state = 'UNISSUED'", "LEGACY_READBACK_ONLY", _AUTHORITY)
        assert connection.exec_driver_sql(f"""
            UPDATE {_TABLE} SET send_authority_state = 'NO_SEND_CLOSED_UNISSUED'
            WHERE send_authority_state = 'UNISSUED' RETURNING send_authority_state
        """).scalar_one() == "NO_SEND_CLOSED_UNISSUED"
        _assert_guard_rejects(connection, _ISSUE, "NO_SEND_CLOSED_UNISSUED", _AUTHORITY)
        assert connection.exec_driver_sql(f"""
            SELECT send_authority_state, ROW({_ISSUED_FIELDS}) IS NULL
            FROM {_TABLE} ORDER BY send_authority_state
        """).all() == [("LEGACY_READBACK_ONLY", True), ("NO_SEND_CLOSED_UNISSUED", True)]
        transaction.rollback()


class _GuardReplacementFailure(Exception):
    """在真实守卫替换完成后抛出的测试故障。"""


def _fail_after_guard_replacement(
    connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
    context: ExecutionContext, executemany: bool,
) -> None:
    """实际执行完函数替换语句后注入故障。"""
    del connection, cursor, parameters, context, executemany
    if (
        statement.lstrip().upper().startswith("CREATE OR REPLACE FUNCTION")
        and "guard_agent_run_correlations_immutable_columns" in statement
    ):
        raise _GuardReplacementFailure()


def test_f0_successor_guard_replacement_rolls_back_with_predecessor(committed_case_pg: Engine) -> None:
    """在真实替换后注入故障并核对回滚恢复原函数、触发器、列与行。"""
    with committed_case_pg.connect() as connection:
        with connection.begin():
            _seed(connection, (_Correlation("reserved"),))
            original_identity = connection.exec_driver_sql(_CATALOG_IDENTITY).one()
            original_guard = connection.exec_driver_sql(_OLD_GUARD).one()
            original_rows = connection.exec_driver_sql(_OLD_ROWS).all()
        with connection.begin() as transaction:
            lock = acquire_migration_lock(connection)
            install_f0_correlation_schema(connection)
            event.listen(connection, "after_cursor_execute", _fail_after_guard_replacement)
            try:
                with pytest.raises(_GuardReplacementFailure):
                    install_f0_correlation_guard(connection, lock)
            finally:
                event.remove(connection, "after_cursor_execute", _fail_after_guard_replacement)
            assert connection.exec_driver_sql(_OLD_GUARD).one() != original_guard
            assert connection.exec_driver_sql(_CATALOG_IDENTITY).one() == original_identity
            transaction.rollback()
        with connection.begin():
            assert connection.exec_driver_sql(_OLD_GUARD).one() == original_guard
            assert connection.exec_driver_sql(_CATALOG_IDENTITY).one() == original_identity
            assert connection.exec_driver_sql(_OLD_ROWS).all() == original_rows
            assert connection.exec_driver_sql(f"""
                SELECT count(*) FROM pg_catalog.pg_attribute
                WHERE attrelid = '{_TABLE}'::regclass AND attnum > 12
            """).scalar_one() == 0
            assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                "0008_candidate_intake"
            )
