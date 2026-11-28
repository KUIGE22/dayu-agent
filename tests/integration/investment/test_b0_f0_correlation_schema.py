"""在独占 PostgreSQL 中核对 F0 物理谱系扩展及事务回滚。"""

import pytest
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import IntegrityError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from tests.integration.investment.test_b0_f0_predecessor_backfill import _OLD_GUARD, _OLD_ROWS
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _seed,
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)

from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_SCHEMA = "dayu_platform"
_ATTEMPTS = "job_attempts"
_LEASES = "job_leases"
_ARC = "agent_run_correlations"
_ACTIVE_INDEX = "uq_arc_one_active_invocation_authority_per_job"
_INVALID_LINEAGE = "AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID"
_AUTHORITY_COLUMNS = (
    ("original_invocation_attempt_id", "uuid", True, None),
    ("original_invocation_attempt_fence", "bigint", True, None),
    ("original_invocation_attempt_token_sha256", "character(64)", True, None),
    ("send_authority_id", "uuid", False, None),
    ("send_authority_fence", "bigint", False, None),
    ("send_authority_issued_at", "timestamp with time zone", False, None),
    ("send_authority_expires_at", "timestamp with time zone", False, None),
    ("send_authority_request_fingerprint", "character(64)", False, None),
    ("send_authority_state", "text", True, None),
    ("send_authority_fingerprint", "character(64)", False, None),
    ("sink_key_sha256", "character(64)", False, None),
    ("start_dispatch_version", "bigint", True, None),
    ("invocation_authority_slot_active", "boolean", True, "false"),
    ("invocation_authority_slot_fingerprint", "character(64)", False, None),
)
_ORIGINAL_PARENT = (
    "tenant_id,job_run_id,id,reserved_host_run_id,original_invocation_attempt_id,"
    "original_invocation_attempt_fence,original_invocation_attempt_token_sha256"
)
_CHILD_PARENT = (
    "tenant_id,job_run_id,original_invocation_attempt_id,"
    "original_invocation_attempt_fence,original_invocation_attempt_token_sha256"
)
_ATTEMPT_KEY = "tenant_id,job_run_id,id,fence,lease_token_sha256"
_LEASE_KEY = "tenant_id,job_run_id,attempt_id,fence,token_sha256"
_UNIQUE_KEYS = {
    (_ATTEMPTS, "uq_job_attempt_exact_authority", _ATTEMPT_KEY),
    (_LEASES, "uq_job_lease_exact_authority", _LEASE_KEY),
    (_ARC, "uq_arc_full_authority", _ORIGINAL_PARENT),
    (_ARC, "uq_arc_tenant_send_authority", "tenant_id,send_authority_id"),
    (
        _ARC, "uq_arc_exact_invocation_authority",
        _ORIGINAL_PARENT + ",send_authority_id,send_authority_fence,send_authority_issued_at,"
        "send_authority_expires_at,send_authority_request_fingerprint,send_authority_fingerprint,"
        "sink_key_sha256,start_dispatch_version",
    ),
}
_FOREIGN_KEYS = {
    ("fk_arc_original_exact_attempt", _CHILD_PARENT, _SCHEMA, _ATTEMPTS, _ATTEMPT_KEY,
     "f", "a", "r", "uq_job_attempt_exact_authority"),
    ("fk_arc_original_exact_lease", _CHILD_PARENT, _SCHEMA, _LEASES, _LEASE_KEY,
     "f", "a", "r", "uq_job_lease_exact_authority"),
}
_CHECKS = frozenset({
    "ck_arc_original_matches_old_attempt",
    "ck_arc_original_fence_positive",
    "ck_arc_original_token_hex64",
    "ck_arc_authority_state_closed",
    "ck_arc_issued_all_or_none",
    "ck_arc_send_fence_positive",
    "ck_arc_send_request_hex64",
    "ck_arc_send_fingerprint_hex64",
    "ck_arc_sink_hex64",
    "ck_arc_start_permanent_zero",
    "ck_arc_authority_expiry",
    "ck_arc_slot_pair",
    "ck_arc_slot_fingerprint_hex64",
    "ck_arc_legacy_inactive",
})
_COLUMNS = """
SELECT a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,
       pg_catalog.pg_get_expr(d.adbin, d.adrelid)
FROM pg_catalog.pg_attribute AS a
LEFT JOIN pg_catalog.pg_attrdef AS d ON (d.adrelid, d.adnum) = (a.attrelid, a.attnum)
WHERE a.attrelid = 'dayu_platform.agent_run_correlations'::regclass
  AND a.attnum > 12 AND NOT a.attisdropped
ORDER BY a.attnum
"""
_CONSTRAINTS = """
SELECT t.relname::text, c.conname::text, c.contype::text, c.convalidated, c.condeferrable, c.condeferred,
       (SELECT string_agg(a.attname::text, ',' ORDER BY k.ordinality)
        FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
        JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.conrelid AND a.attnum=k.attnum),
       ns.nspname::text, p.relname::text,
       (SELECT string_agg(a.attname::text, ',' ORDER BY k.ordinality)
        FROM unnest(c.confkey) WITH ORDINALITY AS k(attnum, ordinality)
        JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.confrelid AND a.attnum=k.attnum),
       c.confmatchtype::text, c.confupdtype::text, c.confdeltype::text, referenced.relname::text, i.indnullsnotdistinct
FROM pg_catalog.pg_constraint AS c
JOIN pg_catalog.pg_class AS t ON t.oid=c.conrelid
LEFT JOIN pg_catalog.pg_class AS p ON p.oid=c.confrelid
LEFT JOIN pg_catalog.pg_namespace AS ns ON ns.oid=p.relnamespace
LEFT JOIN pg_catalog.pg_index AS i ON i.indexrelid=c.conindid AND c.contype='u'
LEFT JOIN pg_catalog.pg_class AS referenced ON referenced.oid=c.conindid AND c.contype='f'
WHERE c.conrelid IN ('dayu_platform.job_attempts'::regclass, 'dayu_platform.job_leases'::regclass,
                    'dayu_platform.agent_run_correlations'::regclass)
"""
_INDEX = f"""
SELECT i.indisunique, i.indisvalid, i.indisready, i.indnullsnotdistinct,
       pg_catalog.pg_get_expr(i.indpred, i.indrelid),
       (SELECT string_agg(a.attname::text, ',' ORDER BY k.ordinality)
        FROM unnest(i.indkey) WITH ORDINALITY AS k(attnum, ordinality)
        JOIN pg_catalog.pg_attribute AS a ON a.attrelid=i.indrelid AND a.attnum=k.attnum)
FROM pg_catalog.pg_index AS i
JOIN pg_catalog.pg_class AS t ON t.oid=i.indexrelid
WHERE i.indrelid='dayu_platform.agent_run_correlations'::regclass AND t.relname='{_ACTIVE_INDEX}'
"""
_ACL = """
SELECT c.relacl::text,
       (SELECT array_agg(a.attacl::text ORDER BY a.attnum) FROM pg_catalog.pg_attribute AS a
        WHERE a.attrelid=c.oid AND a.attnum BETWEEN 1 AND 12),
       p.polname::text, p.polroles::text,
       pg_catalog.pg_get_expr(p.polqual, p.polrelid),
       pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid)
FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_policy AS p ON p.polrelid=c.oid
WHERE c.oid='dayu_platform.agent_run_correlations'::regclass
"""


class _LateSchemaFailure(Exception):
    """在真实最后一个物理对象创建后注入的测试故障。"""


def _fail_after_active_index(
    connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
    context: ExecutionContext, executemany: bool,
) -> None:
    """参数为执行完成后的 SQLAlchemy 事件。命中活动槽索引 DDL 时抛固定测试故障。"""
    del connection, cursor, parameters, context, executemany
    if "CREATE UNIQUE INDEX" in statement.upper() and _ACTIVE_INDEX in statement:
        raise _LateSchemaFailure()


def _assert_extension_absent(connection: Connection) -> None:
    """参数为隔离连接。确认扩展未留下对象，无返回值，发生漂移时抛断言异常。"""
    assert connection.exec_driver_sql(_COLUMNS).all() == []
    assert connection.exec_driver_sql(_INDEX).all() == []
    names = {row.conname for row in connection.exec_driver_sql(_CONSTRAINTS)}
    assert names.isdisjoint(_CHECKS)
    assert names.isdisjoint(name for _, name, _ in _UNIQUE_KEYS)
    assert names.isdisjoint(name for name, *_ in _FOREIGN_KEYS)
    assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
        "0008_candidate_intake"
    )


def test_f0_installs_exact_authority_shape_without_activating_revision(original_pg: Engine) -> None:
    """参数为独占 0008 引擎。核对安装目录及历史数据，失配时抛断言异常。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        _seed(connection, (_Correlation("host_succeeded", released=True), _Correlation("reserved")))
        old_rows = connection.exec_driver_sql(_OLD_ROWS).all()
        old_guard = connection.exec_driver_sql(_OLD_GUARD).one()
        old_acl = connection.exec_driver_sql(_ACL).one()
        old_constraints = set(connection.exec_driver_sql(_CONSTRAINTS))

        install_f0_correlation_schema(connection)

        assert tuple(map(tuple, connection.exec_driver_sql(_COLUMNS))) == _AUTHORITY_COLUMNS
        constraints = set(connection.exec_driver_sql(_CONSTRAINTS))
        assert old_constraints <= constraints
        added = constraints - old_constraints
        assert len(added) == 21
        assert all(tuple(row[3:6]) == (True, False, False) for row in added)
        assert {(row[0], row[1], row[6]) for row in added if row[2] == "u" and row[14] is False} == _UNIQUE_KEYS
        assert {(row[1], *row[6:14]) for row in added if row[2] == "f" and row[0] == _ARC} == _FOREIGN_KEYS
        assert {row[1] for row in added if row[2] == "c" and row[0] == _ARC} == _CHECKS
        assert tuple(connection.exec_driver_sql(_INDEX).one()) == (
            True, True, True, False, "invocation_authority_slot_active", "tenant_id,job_run_id",
        )
        _assert_new_checks_reject_invalid_projection(connection)
        assert connection.exec_driver_sql(_OLD_ROWS).all() == old_rows
        assert connection.exec_driver_sql(_OLD_GUARD).one() == old_guard
        assert connection.exec_driver_sql(_ACL).one() == old_acl
        assert connection.exec_driver_sql("""
            SELECT state, send_authority_state, invocation_authority_slot_active,
                   invocation_authority_slot_fingerprint IS NOT NULL
            FROM dayu_platform.agent_run_correlations ORDER BY state
        """).all() == [
            ("host_succeeded", "LEGACY_READBACK_ONLY", False, False),
            ("reserved", "UNISSUED", True, True),
        ]
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
            "0008_candidate_intake"
        )
        transaction.rollback()
    with original_pg.connect() as connection:
        _assert_extension_absent(connection)


def _assert_new_checks_reject_invalid_projection(connection: Connection) -> None:
    """在合成活动行上实际验证约束拒绝，失败的语句由保存点回滚。

    Args:
        connection: 当前隔离测试事务。

    Returns:
        无。

    Raises:
        AssertionError: 无法由相应约束拒绝错误投影。
    """

    cases = (
        ("start_dispatch_version = 1", "ck_arc_start_permanent_zero"),
        ("send_authority_id = gen_random_uuid()", "ck_arc_issued_all_or_none"),
        ("invocation_authority_slot_fingerprint = NULL", "ck_arc_slot_pair"),
    )
    for assignment, constraint in cases:
        with pytest.raises(IntegrityError) as exc, connection.begin_nested():
            connection.exec_driver_sql(
                "UPDATE dayu_platform.agent_run_correlations "
                f"SET {assignment} WHERE send_authority_state = 'UNISSUED'"
            )
        assert constraint in str(exc.value)


def test_f0_bad_lineage_fails_before_installing_schema(original_pg: Engine) -> None:
    """参数为独占 0008 引擎。核对历史租约缺失时拒绝，发生目录变化时抛断言异常。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        _seed(connection, (_Correlation("host_succeeded", missing_lease=True),))
        old_rows = connection.exec_driver_sql(_OLD_ROWS).all()
        old_constraints = set(connection.exec_driver_sql(_CONSTRAINTS))
        with pytest.raises(PlatformMigrationAdmissionError, match=_INVALID_LINEAGE):
            install_f0_correlation_schema(connection)
        _assert_extension_absent(connection)
        assert set(connection.exec_driver_sql(_CONSTRAINTS)) == old_constraints
        assert connection.exec_driver_sql(_OLD_ROWS).all() == old_rows
        transaction.rollback()


def test_f0_late_install_failure_rolls_back_ddl_and_backfill(committed_case_pg: Engine) -> None:
    """参数为独占 0008 引擎。验证最后索引创建后失败仍整体回滚，失配时抛断言异常。"""
    with committed_case_pg.connect() as connection:
        with connection.begin():
            _seed(connection, (_Correlation("host_succeeded", released=True), _Correlation("reserved")))
            old_rows = connection.exec_driver_sql(_OLD_ROWS).all()
            old_constraints = set(connection.exec_driver_sql(_CONSTRAINTS))
            old_guard = connection.exec_driver_sql(_OLD_GUARD).one()
        with connection.begin() as transaction:
            event.listen(connection, "after_cursor_execute", _fail_after_active_index)
            try:
                with pytest.raises(_LateSchemaFailure):
                    install_f0_correlation_schema(connection)
            finally:
                event.remove(connection, "after_cursor_execute", _fail_after_active_index)
            assert connection.exec_driver_sql(_INDEX).one().indisunique is True
            assert connection.exec_driver_sql("""
                SELECT count(*) FROM dayu_platform.agent_run_correlations
                WHERE original_invocation_attempt_id IS NOT NULL
            """).scalar_one() == len(old_rows)
            transaction.rollback()
        with connection.begin():
            _assert_extension_absent(connection)
            assert set(connection.exec_driver_sql(_CONSTRAINTS)) == old_constraints
            assert connection.exec_driver_sql(_OLD_GUARD).one() == old_guard
            assert connection.exec_driver_sql(_OLD_ROWS).all() == old_rows
