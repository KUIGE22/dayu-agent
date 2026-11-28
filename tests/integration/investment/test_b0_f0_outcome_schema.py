"""在独占 PG16 中核对 F0 的 Q01 存储对象、约束和回滚。"""

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError, IntegrityError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_outcome_schema import install_f0_outcome_schema
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _seed,
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_COLUMNS = (
    ("tenant_id", "uuid"),
    ("sink_key_sha256", "character(64)"),
    ("job_run_id", "uuid"),
    ("correlation_id", "uuid"),
    ("reserved_host_run_id", "text"),
    ("original_invocation_attempt_id", "uuid"),
    ("original_invocation_attempt_fence", "bigint"),
    ("original_invocation_attempt_token_sha256", "character(64)"),
    ("completing_attempt_id", "uuid"),
    ("completing_attempt_fence", "bigint"),
    ("completing_attempt_token_sha256", "character(64)"),
    ("host_outcome", "character varying(32)"),
    ("envelope_bytes", "bytea"),
    ("envelope_sha256", "character(64)"),
    ("result_schema_name", "character varying(96)"),
    ("result_schema_version", "integer"),
    ("result_document_bytes", "bytea"),
    ("result_document_sha256", "character(64)"),
    ("committed_at", "timestamp with time zone"),
)
_READBACK_KEY = "tenant_id,job_run_id,correlation_id,reserved_host_run_id"
_ORIGINAL = (
    "original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256"
)
_ATTEMPT_KEY = "tenant_id,job_run_id,id,fence,lease_token_sha256"
_FOREIGN_KEYS = {
    ("fk_agent_run_outcome_commits_tenant_organizations", "tenant_id", "organizations", "id", "pk_organizations"),
    ("fk_generic_outcome_job", "tenant_id,job_run_id", "job_runs", "tenant_id,id", "uq_job_runs_tenant_id_id"),
    ("fk_generic_outcome_correlation", f"{_READBACK_KEY},{_ORIGINAL}", "agent_run_correlations",
     f"tenant_id,job_run_id,id,reserved_host_run_id,{_ORIGINAL}", "uq_arc_full_authority"),
    ("fk_generic_outcome_original_attempt", f"tenant_id,job_run_id,{_ORIGINAL}",
     "job_attempts", _ATTEMPT_KEY, "uq_job_attempt_exact_authority"),
    ("fk_generic_outcome_completing_attempt",
     "tenant_id,job_run_id,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256",
     "job_attempts", _ATTEMPT_KEY, "uq_job_attempt_exact_authority"),
}
_KEYS = {
    ("pk_agent_run_outcome_commits", "p", "tenant_id,sink_key_sha256"),
    ("uq_aro_one_generic_outcome", "u", _READBACK_KEY),
    ("uq_aro_sink_result", "u", "tenant_id,sink_key_sha256,envelope_sha256,result_document_sha256"),
}
_CHECKS = {
    "ck_q1_sink_key_sha256",
    "ck_q1_original_invocation_attempt_token_sha256",
    "ck_q1_completing_attempt_token_sha256",
    "ck_q1_envelope_sha256",
    "ck_q1_result_document_sha256",
    "ck_q1_inline_01",
    "ck_q1_inline_02",
    "ck_q1_inline_03",
}
_CONSTRAINTS = """
SELECT c.conname::text, c.contype::text, c.convalidated, c.condeferrable, c.condeferred,
       (SELECT string_agg(a.attname::text, ',' ORDER BY k.ord)
        FROM unnest(c.conkey) WITH ORDINALITY AS k(num, ord)
        JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.conrelid AND a.attnum=k.num),
       p.relname::text,
       (SELECT string_agg(a.attname::text, ',' ORDER BY k.ord)
        FROM unnest(c.confkey) WITH ORDINALITY AS k(num, ord)
        JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.confrelid AND a.attnum=k.num),
       target.conname::text, pn.nspname::text, c.confmatchtype::text, c.confupdtype::text, c.confdeltype::text
FROM pg_catalog.pg_constraint AS c
LEFT JOIN pg_catalog.pg_class AS p ON p.oid=c.confrelid
LEFT JOIN pg_catalog.pg_namespace AS pn ON pn.oid=p.relnamespace
LEFT JOIN pg_catalog.pg_constraint AS target
  ON c.contype='f' AND target.conrelid=c.confrelid AND target.conindid=c.conindid
  AND target.contype IN ('p', 'u')
WHERE c.conrelid='dayu_platform.agent_run_outcome_commits'::regclass
"""
_INSERT = text("""
INSERT INTO dayu_platform.agent_run_outcome_commits (
    tenant_id, sink_key_sha256, job_run_id, correlation_id, reserved_host_run_id,
    original_invocation_attempt_id, original_invocation_attempt_fence, original_invocation_attempt_token_sha256,
    completing_attempt_id, completing_attempt_fence, completing_attempt_token_sha256, host_outcome,
    envelope_bytes, envelope_sha256, result_schema_name, result_schema_version,
    result_document_bytes, result_document_sha256, committed_at
)
SELECT tenant_id, repeat('a', 64), job_run_id, coalesce(CAST(:correlation_override AS uuid), id), reserved_host_run_id,
       original_invocation_attempt_id, original_invocation_attempt_fence, original_invocation_attempt_token_sha256,
       coalesce(CAST(:attempt_override AS uuid), original_invocation_attempt_id), original_invocation_attempt_fence,
       original_invocation_attempt_token_sha256, 'RESULT_COMMITTED', decode('7b7d', 'hex'),
       '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a', 'f0.synthetic', 1,
       decode('7b7d', 'hex'), '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
       TIMESTAMPTZ '2020-01-01 00:30:00+00'
FROM dayu_platform.agent_run_correlations WHERE state='reserved'
RETURNING sink_key_sha256
""")
_GUARD = """
SELECT t.tgtype::integer, t.tgenabled::text, p.proname::text,
       pg_catalog.pg_get_userbyid(p.proowner)::text, p.prosecdef, p.proconfig,
       pg_catalog.has_function_privilege('dayu_platform_app', p.oid, 'EXECUTE'),
       pg_catalog.has_function_privilege('dayu_platform_audit', p.oid, 'EXECUTE')
FROM pg_catalog.pg_trigger AS t JOIN pg_catalog.pg_proc AS p ON p.oid=t.tgfoid
WHERE t.tgrelid='dayu_platform.agent_run_outcome_commits'::regclass AND NOT t.tgisinternal
  AND t.tgname='tr_q001_storage_v1'
"""
_COUNT = "SELECT count(*) FROM dayu_platform.agent_run_outcome_commits"


def _install_prerequisites(connection: Connection) -> None:
    """用原 0008 的合成行和既有安装器建立 Q01 父键，再建隔离的 P 角色。"""
    _seed(connection, (_Correlation("host_succeeded", released=True), _Correlation("reserved")))
    install_f0_correlation_schema(connection)
    connection.exec_driver_sql(
        "CREATE ROLE dayu_platform_function_owner NOLOGIN NOINHERIT NOSUPERUSER "
        "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
    )
    connection.exec_driver_sql("GRANT USAGE ON SCHEMA dayu_platform TO dayu_platform_function_owner")


def _assert_physical_catalog(connection: Connection) -> None:
    """核对冻结 P1:3、91–101、2042–2046 和 2443–2451 的目录投影。"""
    columns = connection.exec_driver_sql("""
        SELECT a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull, a.atthasdef
        FROM pg_catalog.pg_attribute AS a
        WHERE a.attrelid='dayu_platform.agent_run_outcome_commits'::regclass AND a.attnum>0 AND NOT a.attisdropped
        ORDER BY a.attnum
    """).all()
    assert columns == [(name, sql_type, True, False) for name, sql_type in _COLUMNS]
    constraints = connection.exec_driver_sql(_CONSTRAINTS).all()
    assert len(constraints) == 16
    assert all(tuple(row[2:5]) == (True, False, False) for row in constraints)
    assert {(row[0], row[1], row[5]) for row in constraints if row[1] in {"p", "u"}} == _KEYS
    assert {row[0] for row in constraints if row[1] == "c"} == _CHECKS
    foreign_keys = [row for row in constraints if row[1] == "f"]
    assert {(row[0], *row[5:9]) for row in foreign_keys} == _FOREIGN_KEYS
    assert all(tuple(row[9:]) == ("dayu_platform", "f", "a", "r") for row in foreign_keys)

    assert connection.exec_driver_sql("""
        SELECT c.relname::text, am.amname::text, i.indisunique, i.indisvalid, i.indisready,
               i.indexprs IS NULL, i.indpred IS NULL,
               (SELECT string_agg(a.attname::text, ',' ORDER BY k.ord)
                FROM unnest(i.indkey) WITH ORDINALITY AS k(num, ord)
                JOIN pg_catalog.pg_attribute AS a ON a.attrelid=i.indrelid AND a.attnum=k.num)
        FROM pg_catalog.pg_index AS i
        JOIN pg_catalog.pg_class AS c ON c.oid=i.indexrelid
        JOIN pg_catalog.pg_am AS am ON am.oid=c.relam
        WHERE i.indrelid='dayu_platform.agent_run_outcome_commits'::regclass
          AND NOT EXISTS (SELECT FROM pg_catalog.pg_constraint AS k
                          WHERE k.conrelid=i.indrelid AND k.conindid=i.indexrelid)
    """).all() == [("ix_q1_outcome_readback", "btree", False, True, True, True, True, _READBACK_KEY)]


def _assert_security_catalog(connection: Connection) -> None:
    """核对表 owner、RLS、表及列权限、guard 和 O01 缺席。"""
    assert connection.exec_driver_sql("""
        SELECT c.relowner=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user),
               c.relrowsecurity, c.relforcerowsecurity, p.polname::text, p.polpermissive, p.polcmd::text,
               ARRAY(SELECT r.rolname::text FROM pg_catalog.pg_roles AS r WHERE r.oid=ANY(p.polroles) ORDER BY r.rolname),
               pg_catalog.pg_get_expr(p.polqual, p.polrelid), pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid)
        FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_policy AS p ON p.polrelid=c.oid
        WHERE c.oid='dayu_platform.agent_run_outcome_commits'::regclass
    """).all() == [(
        True, True, True, "tenant_isolation", True, "*", ["dayu_platform_app", "dayu_platform_function_owner"],
        "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = tenant_id)",
        "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = tenant_id)",
    )]
    assert connection.exec_driver_sql("""
        SELECT pg_catalog.pg_get_userbyid(g.grantee)::text, g.privilege_type, g.is_grantable
        FROM pg_catalog.pg_class AS c CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) AS g
        WHERE c.oid='dayu_platform.agent_run_outcome_commits'::regclass AND g.grantee<>c.relowner
    """).all() == [("dayu_platform_audit", "SELECT", False)]
    assert connection.exec_driver_sql("""
        SELECT a.attname FROM pg_catalog.pg_attribute AS a
        WHERE a.attrelid='dayu_platform.agent_run_outcome_commits'::regclass AND a.attacl IS NOT NULL
    """).all() == []
    assert connection.exec_driver_sql(_GUARD).all() == [(
        27, "O", "guard_q001_storage_v1", "dayu_platform_function_owner", True,
        ["search_path=pg_catalog, dayu_platform", "row_security=on"], False, False,
    )]
    assert connection.exec_driver_sql("""
        SELECT p.proname FROM pg_catalog.pg_proc AS p JOIN pg_catalog.pg_namespace AS n ON n.oid=p.pronamespace
        WHERE n.nspname='dayu_platform' AND p.proname IN ('commit_agent_run_outcome_v1', 'read_agent_run_outcome_v1')
    """).all() == []
    assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
        "0008_candidate_intake"
    )


def test_q01_catalog_constraints_and_storage_guard(original_pg: Engine) -> None:
    """用隔离 0008 测试安装 Q01、两条外键拒绝、行不可变和基础权限。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        _install_prerequisites(connection)
        install_f0_outcome_schema(connection)
        _assert_physical_catalog(connection)
        _assert_security_catalog(connection)

        nonexistent_id = "00000000-0000-0000-0000-000000000001"
        for correlation_override, attempt_override, expected_fk in (
            (nonexistent_id, None, "fk_generic_outcome_correlation"),
            (None, nonexistent_id, "fk_generic_outcome_completing_attempt"),
        ):
            with pytest.raises(IntegrityError) as caught, connection.begin_nested():
                connection.execute(_INSERT, {"correlation_override": correlation_override,
                                             "attempt_override": attempt_override})
            assert isinstance(caught.value.orig, ForeignKeyViolation)
            assert caught.value.orig.diag.constraint_name == expected_fk
        assert connection.execute(_INSERT, {"correlation_override": None, "attempt_override": None}).scalar_one() == (
            "a" * 64
        )
        for mutation in (
            "UPDATE dayu_platform.agent_run_outcome_commits SET host_outcome='HOST_FAILED'",
            "DELETE FROM dayu_platform.agent_run_outcome_commits",
        ):
            with pytest.raises(IntegrityError) as caught, connection.begin_nested():
                connection.exec_driver_sql(mutation)
            assert isinstance(caught.value.orig, CheckViolation)
            assert caught.value.orig.diag.message_primary == "QUANT_STORAGE_PROFILE_VIOLATION"
        assert connection.exec_driver_sql("SELECT host_outcome FROM dayu_platform.agent_run_outcome_commits").all() == [
            ("RESULT_COMMITTED",),
        ]

        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
            connection.exec_driver_sql(_COUNT)
        assert isinstance(denied.value.orig, InsufficientPrivilege)
        connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_audit")
        assert connection.exec_driver_sql(_COUNT).scalar_one() == 1
        transaction.rollback()


class _LateOutcomeSchemaFailure(Exception):
    """在实际触发器 DDL 成功后注入故障。"""


def _fail_after_trigger(
    connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
    context: ExecutionContext, executemany: bool,
) -> None:
    """命中 Q01 存储触发器的执行后事件时抛出固定测试故障。"""
    del connection, cursor, parameters, context, executemany
    if "CREATE TRIGGER" in statement.upper() and "tr_q001_storage_v1" in statement:
        raise _LateOutcomeSchemaFailure()


def test_q01_late_failure_rolls_back_outcome_objects(committed_case_pg: Engine) -> None:
    """Q01 晚期故障整体回滚，同时保留先前提交的关联父键。"""
    with committed_case_pg.connect() as connection:
        with connection.begin():
            _install_prerequisites(connection)
        with connection.begin() as transaction:
            assert_f0_predecessor_lineage(connection)
            event.listen(connection, "after_cursor_execute", _fail_after_trigger)
            try:
                with pytest.raises(_LateOutcomeSchemaFailure):
                    install_f0_outcome_schema(connection)
            finally:
                event.remove(connection, "after_cursor_execute", _fail_after_trigger)
            assert connection.exec_driver_sql(_GUARD).one()[0] == 27
            transaction.rollback()
        with connection.begin():
            assert connection.exec_driver_sql("""
                SELECT to_regclass('dayu_platform.agent_run_outcome_commits'),
                       to_regclass('dayu_platform.ix_q1_outcome_readback'),
                       to_regprocedure('dayu_platform.guard_q001_storage_v1()'),
                       to_regclass('dayu_platform.uq_arc_full_authority') IS NOT NULL,
                       (SELECT count(*) FROM dayu_platform.agent_run_correlations),
                       (SELECT version_num FROM public.alembic_version)
            """).one() == (None, None, None, True, 2, "0008_candidate_intake")

@pytest.mark.parametrize(
    "default_acl",
    (
        "ALTER DEFAULT PRIVILEGES GRANT INSERT ON TABLES TO dayu_platform_function_owner",
        "ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO dayu_platform_q01_extra",
    ),
    ids=("table-insert", "function-execute"),
)
def test_q01_rejects_additional_default_grants(original_pg: Engine, default_acl: str) -> None:
    """额外默认授权会拒绝安装，并由根事务回滚完整 F0 组件。

    Args:
        original_pg: 独占的原 0008 引擎。
        default_acl: 夹具事务中的默认权限偏离。

    Returns:
        无。

    Raises:
        AssertionError: 偏离未拒绝，或回滚留下了任何本次安装对象。
    """

    with original_pg.connect() as connection, connection.begin() as transaction:
        _install_prerequisites(connection)
        connection.exec_driver_sql("CREATE ROLE dayu_platform_q01_extra NOLOGIN")
        connection.exec_driver_sql(default_acl)
        with pytest.raises(PlatformMigrationAdmissionError, match="Q01 F0 table or guard grants drift"):
            install_f0_outcome_schema(connection)
        transaction.rollback()
    with original_pg.connect() as connection:
        assert connection.exec_driver_sql("""
            SELECT to_regclass('dayu_platform.agent_run_outcome_commits'),
                   to_regprocedure('dayu_platform.guard_q001_storage_v1()'),
                   to_regclass('dayu_platform.uq_arc_full_authority')
        """).one() == (None, None, None)
