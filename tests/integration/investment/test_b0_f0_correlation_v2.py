"""在独占 PG16 验证原 0008 接上 B1 四个关联函数后的实际角色行为。"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps
from uuid import UUID, uuid4

import pytest
from psycopg.errors import InsufficientPrivilege, RaiseException
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobCompletion
from dayu.investment.storage.db import PlatformMigrationAdmissionError, create_platform_session_factory
from dayu.investment.storage.migrations._f0_correlation_guard import install_f0_correlation_guard
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_correlation_v2 import install_f0_correlation_v2
from dayu.investment.storage.migrations._f0_parent_security import install_f0_parent_security
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment.conftest import (
    PlatformCluster,
    _cleanup_cluster,
    _start_cluster,
    create_temporary_login,
    drop_temporary_login,
    run_alembic_upgrade,
)
from tests.integration.investment.test_b0_f0_authority_roles import _create_roles
from tests.integration.investment.test_b0_f0_predecessor_backfill import _slot_fingerprint
from tests.integration.investment.test_b0_f0_predecessor_lineage import original_pg as original_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar
from tests.integration.investment.test_postgres_jobs import _descriptor, _make_request, _result

pytestmark = pytest.mark.integration

_SCHEMA = "dayu_platform"
_TABLE = f"{_SCHEMA}.agent_run_correlations"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_OWNER = "dayu_platform_function_owner"
_EXECUTOR = "dayu_platform_system_executor"
_TOKEN = "a" * 64
_PAYLOAD = b"{}"
_PAYLOAD_SHA = sha256(_PAYLOAD).hexdigest()
_COLUMNS = (
    "id", "tenant_id", "job_run_id", "attempt_id", "idempotency_key", "reserved_host_run_id",
    "state", "observed_at", "last_observation_sha256", "created_at", "updated_at", "version",
    "original_invocation_attempt_id", "original_invocation_attempt_fence",
    "original_invocation_attempt_token_sha256", "send_authority_id", "send_authority_fence",
    "send_authority_issued_at", "send_authority_expires_at", "send_authority_request_fingerprint",
    "send_authority_state", "send_authority_fingerprint", "sink_key_sha256", "start_dispatch_version",
    "invocation_authority_slot_active", "invocation_authority_slot_fingerprint",
)
_CORRELATION_COLUMNS = ", ".join(f"(r.correlation).{name} AS {name}" for name in _COLUMNS)
_READ_COLUMNS = ", ".join(f"c.{name}" for name in _COLUMNS)
_RESERVE = f"""
SELECT {_CORRELATION_COLUMNS}, r.result_kind, r.transaction_now, r.database_now
FROM {_SCHEMA}.reserve_agent_run_correlation_v2(
    CAST(:tenant AS uuid), CAST(:job AS uuid), CAST(:attempt AS uuid),
    CAST(:fence AS bigint), CAST(:token AS text)
) AS r
"""
_READ = f"""
SELECT {_READ_COLUMNS}
FROM {_SCHEMA}.read_agent_run_correlation_v2(
    CAST(:tenant AS uuid), CAST(:job AS uuid), CAST(:attempt AS uuid), CAST(:correlation AS uuid)
) AS c
"""
_RECONCILE = f"""
SELECT {_READ_COLUMNS}
FROM {_SCHEMA}.reconcile_agent_run_correlation_v2(CAST(:tenant AS uuid), CAST(:job AS uuid)) AS c
"""
_APPEND = f"""
SELECT {_CORRELATION_COLUMNS}, r.result_kind
FROM {_SCHEMA}.append_agent_run_observation_v2(
    CAST(:tenant AS uuid), CAST(:job AS uuid), CAST(:correlation AS uuid), CAST(:version AS integer),
    CAST(:host AS text), CAST(:state AS text), CAST(:completed AS timestamptz), CAST(:digest AS text)
) AS r
"""


@dataclass(frozen=True, slots=True)
class _Parents:
    """隔离测试的租户、Job 与原始 attempt 身份。"""

    tenant: UUID
    other_tenant: UUID
    job: UUID
    attempt: UUID
    job_key: str


@pytest.fixture
def v2_cluster() -> Iterator[PlatformCluster]:
    """创建原 0008 的独占 PG16，完成后删除本测试拥有的容器和网络。"""
    cluster = _start_cluster()
    try:
        run_alembic_upgrade(cluster.bootstrap_dsn)
        yield cluster
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _seed_pristine_parents(connection: Connection) -> _Parents:
    """建立 B1 所需的原始父行，并保留尚无 correlation 的初始状态。"""
    tenant, other_tenant, definition, job, attempt, lease = (uuid4() for _ in range(6))
    job_key = f"b1:{job.hex}"
    for tenant_id, slug in ((tenant, "b1-fixture-main"), (other_tenant, "b1-fixture-other")):
        connection.execute(text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:tenant, :slug, 'B1 v2 fixture', 'active')
        """), {"tenant": tenant_id, "slug": slug})
    connection.execute(text("""
        INSERT INTO dayu_platform.job_definitions
            (id, tenant_id, job_type, payload_schema_name, payload_schema_version,
             max_attempts, retry_base_seconds, retry_max_seconds, lease_duration_seconds, status)
        VALUES (:definition, :tenant, 'B1_SYNTHETIC_ONLY', 'b1.synthetic.payload', 1, 3, 1, 1, 300, 'active')
    """), {"definition": definition, "tenant": tenant})
    connection.execute(text("""
        INSERT INTO dayu_platform.job_runs
            (id, tenant_id, definition_id, idempotency_key, request_fingerprint, payload_bytes,
             payload_sha256, state, available_at, deadline_at, current_attempt_number,
             original_available_at, request_payload_schema_name, request_payload_schema_version)
        VALUES (:job, :tenant, :definition, :key, :digest, :payload, :digest,
                'leased', transaction_timestamp() - interval '15 minutes',
                transaction_timestamp() + interval '2 hours', 1,
                transaction_timestamp() - interval '15 minutes', 'b1.synthetic.payload', 1)
    """), {
        "job": job, "tenant": tenant, "definition": definition, "key": job_key, "digest": _PAYLOAD_SHA,
        "payload": _PAYLOAD,
    })
    connection.execute(text("""
        INSERT INTO dayu_platform.job_attempts
            (id, tenant_id, job_run_id, attempt_number, worker_id, state, fence,
             lease_token_sha256, claimed_at, lease_expires_at)
        VALUES (:attempt, :tenant, :job, 1, 'b1-fixture-worker', 'leased', 1, :token,
                transaction_timestamp() - interval '10 minutes', transaction_timestamp() + interval '1 hour')
    """), {"attempt": attempt, "tenant": tenant, "job": job, "token": _TOKEN})
    connection.execute(text("""
        INSERT INTO dayu_platform.job_leases
            (id, tenant_id, job_run_id, attempt_id, fence, token_sha256, acquired_at, expires_at)
        VALUES (:lease, :tenant, :job, :attempt, 1, :token, transaction_timestamp() - interval '10 minutes',
                transaction_timestamp() - interval '5 minutes')
    """), {"lease": lease, "tenant": tenant, "job": job, "attempt": attempt, "token": _TOKEN})
    return _Parents(tenant, other_tenant, job, attempt, job_key)


def _install_test_candidate(bootstrap: Engine) -> _Parents:
    """在已锁定的原 0008 测试事务中安装候选并提交合成父行。"""
    with bootstrap.begin() as connection:
        lock = acquire_migration_lock(connection)
        assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
        _create_roles(connection)
        connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {_OWNER}")
        owner_oid, executor_oid = connection.exec_driver_sql(f"""
            SELECT '{_OWNER}'::regrole::oid, '{_EXECUTOR}'::regrole::oid
        """).one()
        assert type(owner_oid) is int and type(executor_oid) is int
        install_f0_correlation_schema(connection)
        install_f0_correlation_guard(connection, lock)
        install_f0_parent_security(connection)
        install_f0_correlation_v2(connection, lock, function_owner_oid=owner_oid, executor_oid=executor_oid)
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
            "0008_candidate_intake"
        )
        return _seed_pristine_parents(connection)


def _set_tenant(connection: Connection, tenant: UUID) -> None:
    """设置本事务租户，并读回精确的 UUID 文本。"""
    assert connection.execute(
        text("SELECT pg_catalog.set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant)},
    ).scalar_one() == str(tenant)


def _assert_denied(
    connection: Connection, query: str, parameters: Mapping[str, SqlScalar], *, tenant_mismatch: bool = False,
) -> None:
    """用保存点隔离错误并区分 PostgreSQL 权限拒绝与函数租户拒绝。"""
    with pytest.raises(DBAPIError) as error, connection.begin_nested():
        connection.execute(text(query), parameters)
    cause = error.value.orig
    if tenant_mismatch:
        assert isinstance(cause, RaiseException)
        assert cause.sqlstate == "P0001"
        assert cause.diag.message_primary == "AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH"
    else:
        assert isinstance(cause, InsufficientPrivilege)
        assert cause.sqlstate == "42501"


def _expected_reserved(parents: _Parents, correlation: UUID, timestamp: datetime) -> dict[str, SqlScalar]:
    """根据原父身份及独立摘要计算构造完整保留行期望。"""
    host = "run_" + parents.attempt.hex
    return {
        "id": correlation, "tenant_id": parents.tenant, "job_run_id": parents.job, "attempt_id": parents.attempt,
        "idempotency_key": parents.job_key, "reserved_host_run_id": host, "state": "reserved",
        "observed_at": None, "last_observation_sha256": None, "created_at": timestamp, "updated_at": timestamp,
        "version": 1, "original_invocation_attempt_id": parents.attempt, "original_invocation_attempt_fence": 1,
        "original_invocation_attempt_token_sha256": _TOKEN, "send_authority_id": None, "send_authority_fence": None,
        "send_authority_issued_at": None, "send_authority_expires_at": None, "send_authority_request_fingerprint": None,
        "send_authority_state": "UNISSUED", "send_authority_fingerprint": None, "sink_key_sha256": None,
        "start_dispatch_version": 0, "invocation_authority_slot_active": True,
        "invocation_authority_slot_fingerprint": _slot_fingerprint(
            parents.tenant, parents.job, correlation, host, parents.attempt, 1, _TOKEN,
        ),
    }


def _exercise_app(app: Engine, app_login: str, parents: _Parents) -> tuple[UUID, str]:
    """从真实 app LOGIN 执行四个例程并验证原始写入及租户隔离。"""
    reserve_params = {"tenant": parents.tenant, "job": parents.job, "attempt": parents.attempt,
                      "fence": 1, "token": _TOKEN}
    with app.connect() as connection:
        with connection.begin():
            assert connection.exec_driver_sql("SELECT session_user, current_user").one() == (app_login, app_login)
            _set_tenant(connection, parents.tenant)
            backend_pid, transaction_id = connection.exec_driver_sql(
                "SELECT pg_catalog.pg_backend_pid(), pg_catalog.txid_current()",
            ).one()
            reserved = connection.execute(text(_RESERVE), reserve_params).mappings().one()
            correlation = reserved["id"]
            timestamp = reserved["transaction_now"]
            assert isinstance(correlation, UUID) and isinstance(timestamp, datetime)
            assert reserved["result_kind"] == "CREATED"
            assert isinstance(database_now := reserved["database_now"], datetime) and database_now >= timestamp
            expected = _expected_reserved(parents, correlation, timestamp)
            assert {name: reserved[name] for name in _COLUMNS} == expected
            read_params = {"tenant": parents.tenant, "job": parents.job, "attempt": parents.attempt,
                           "correlation": correlation}
            assert dict(connection.execute(text(_READ), read_params).mappings().one()) == expected
            assert dict(connection.execute(text(_RECONCILE), read_params).mappings().one()) == expected
            assert connection.exec_driver_sql("SELECT pg_catalog.txid_current()").scalar_one() == transaction_id
            _assert_denied(connection, f"INSERT INTO {_TABLE} (id) VALUES (:correlation)", read_params)
            _assert_denied(connection, f"UPDATE {_TABLE} SET state = 'host_running' WHERE id = :correlation", read_params)
            _assert_denied(connection, f"SELECT id FROM {_TABLE} WHERE id = :correlation FOR UPDATE", read_params)

        with connection.begin():
            _set_tenant(connection, parents.tenant)
            assert connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() == backend_pid
            assert connection.exec_driver_sql("SELECT pg_catalog.txid_current()").scalar_one() != transaction_id
            host = "run_" + parents.attempt.hex
            completed = datetime(2026, 10, 23, tzinfo=timezone.utc)
            digest = sha256(dumps({
                "correlation_id": str(correlation), "host_run_id": host, "host_state": "succeeded",
                "host_completed_at": completed.isoformat(),
            }, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
            append_params = {**read_params, "version": 1, "host": host, "state": "succeeded",
                             "completed": completed, "digest": digest}
            before = connection.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
            appended = connection.execute(text(_APPEND), append_params).mappings().one()
            after = connection.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
            observed = appended["observed_at"]
            updated = connection.exec_driver_sql("SELECT pg_catalog.transaction_timestamp()").scalar_one()
            assert isinstance(observed, datetime) and before <= observed <= after
            assert appended["result_kind"] == "APPLIED"
            final = {**expected, "state": "host_succeeded", "observed_at": observed,
                     "last_observation_sha256": digest, "updated_at": updated, "version": 2}
            assert {name: appended[name] for name in _COLUMNS} == final
            assert dict(connection.execute(text(_READ), read_params).mappings().one()) == final
            assert connection.execute(text("""
                SELECT next_event_sequence FROM dayu_platform.job_runs WHERE id = :job
            """), read_params).scalar_one() == 1
            assert connection.execute(text("""
                SELECT count(*) FROM dayu_platform.job_events WHERE job_run_id = :job
            """), read_params).scalar_one() == 0

        with connection.begin():
            _set_tenant(connection, parents.other_tenant)
            for query, parameters in (
                (_RESERVE, reserve_params), (_READ, read_params), (_APPEND, append_params), (_RECONCILE, read_params),
            ):
                _assert_denied(connection, query, parameters, tenant_mismatch=True)
            assert connection.execute(text(_READ), {**read_params, "tenant": parents.other_tenant}).all() == []
            assert connection.execute(text(f"SELECT id FROM {_TABLE} WHERE id = :correlation"), read_params).all() == []
    return correlation, digest


def _exercise_audit(audit: Engine, audit_login: str, parents: _Parents, correlation: UUID, digest: str) -> None:
    """验证独立审计 LOGIN 只能切换到审计组后读取，无法执行四个例程或写表。"""
    with audit.begin() as connection:
        assert connection.exec_driver_sql("SELECT session_user, current_user").one() == (audit_login, audit_login)
        _set_tenant(connection, parents.other_tenant)
        assert connection.exec_driver_sql(f"SELECT id FROM {_TABLE}").all() == []
        connection.exec_driver_sql(f"SET LOCAL ROLE {_AUDIT}")
        assert connection.exec_driver_sql("SELECT session_user, current_user").one() == (audit_login, _AUDIT)
        assert connection.exec_driver_sql(
            f"SELECT id, state, version, last_observation_sha256 FROM {_TABLE}",
        ).all() == [(correlation, "host_succeeded", 2, digest)]
        parameters = {"tenant": parents.tenant, "job": parents.job, "attempt": parents.attempt,
                      "correlation": correlation, "fence": 1, "token": _TOKEN, "version": 2,
                      "host": "run_" + parents.attempt.hex, "state": "running", "completed": None, "digest": digest}
        for query in (_RESERVE, _READ, _APPEND, _RECONCILE):
            _assert_denied(connection, query, parameters)
        _assert_denied(connection, f"UPDATE {_TABLE} SET state = 'host_running' WHERE id = :correlation", parameters)


def _exercise_app_job_writes(app: Engine, audit: Engine, tenant: UUID) -> None:
    """经真实应用登录领取、续期和完成合成 Job，再用审计登录读取三张父表；不符时抛断言。"""
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-f0-parent-job").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    with app.begin() as connection:
        now = connection.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    queued = store.enqueue(scope, _make_request(
        descriptor=_descriptor(job_type="synthetic.f0-parent-job"),
        idempotency_key="f0-parent-lock-only",
        available_at=now,
        deadline_at=now + timedelta(minutes=10),
    ))
    claim = store.claim(scope, "synthetic-f0-parent-worker")
    assert claim is not None and claim.job_id == queued.job_id
    active = store.heartbeat(scope, claim.lease)
    finished = store.complete(scope, active.claim.lease, JobCompletion(_result()))
    assert finished.outcome is AttemptReceiptOutcome.SUCCEEDED

    with audit.begin() as connection:
        connection.exec_driver_sql(f"SET LOCAL ROLE {_AUDIT}")
        _set_tenant(connection, tenant)
        job, attempt, reason, *versions = connection.exec_driver_sql("""
            SELECT j.state, a.state, l.release_reason, j.version, a.version, l.version
            FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_attempts a ON (a.tenant_id, a.job_run_id) = (j.tenant_id, j.id)
            JOIN dayu_platform.job_leases l ON (l.tenant_id, l.job_run_id, l.attempt_id) = (j.tenant_id, j.id, a.id)
            WHERE j.id = %s AND a.id = %s
        """, (queued.job_id, claim.attempt_id)).one()
        assert (job, attempt, reason) == ("succeeded", "succeeded", "completion")
        assert all(type(version) is int and version > 1 for version in versions)


def test_f0_four_correlation_v2_calls_use_original_pg_and_exact_runtime_acl(v2_cluster: PlatformCluster) -> None:
    """在原 0008 隔离库验证 B1 实际调用、原始 ACL 切换与独立审计边界。"""
    bootstrap = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True)
    try:
        parents = _install_test_candidate(bootstrap)
        app_login = create_temporary_login(v2_cluster, "postgres", member_of=_APP)
        try:
            audit_login = create_temporary_login(v2_cluster, "postgres", member_of=_AUDIT)
            try:
                app = create_engine(app_login.dsn, hide_parameters=True)
                audit = create_engine(audit_login.dsn, hide_parameters=True)
                try:
                    correlation, digest = _exercise_app(app, app_login.role, parents)
                    _exercise_audit(audit, audit_login.role, parents, correlation, digest)
                    _exercise_app_job_writes(app, audit, parents.tenant)
                finally:
                    audit.dispose()
                    app.dispose()
            finally:
                drop_temporary_login(v2_cluster, audit_login)
        finally:
            drop_temporary_login(v2_cluster, app_login)
    finally:
        bootstrap.dispose()


@pytest.mark.parametrize("drift", (
    "ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO dayu_platform_app",
    "GRANT USAGE ON SCHEMA public TO dayu_platform_system_executor",
    "GRANT UPDATE ON dayu_platform.agent_run_correlations TO dayu_platform_app",
    "ALTER ROLE dayu_platform_app BYPASSRLS",
    "CREATE FUNCTION dayu_platform.reserve_agent_run_correlation_v2() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
))
def test_f0_correlation_v2_refuses_preexisting_drift(original_pg: Engine, drift: str) -> None:
    """原 ACL、角色或保留函数漂移时，在执行四个函数定义前拒绝。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _create_roles(connection)
        connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {_OWNER}")
        owner_oid, executor_oid = connection.exec_driver_sql(f"""
            SELECT '{_OWNER}'::regrole::oid, '{_EXECUTOR}'::regrole::oid
        """).one()
        install_f0_correlation_schema(connection)
        install_f0_correlation_guard(connection, lock)
        install_f0_parent_security(connection)
        connection.exec_driver_sql(drift)
        with pytest.raises(PlatformMigrationAdmissionError):
            install_f0_correlation_v2(connection, lock, function_owner_oid=owner_oid, executor_oid=executor_oid)
        assert connection.exec_driver_sql("""
            SELECT pg_catalog.to_regprocedure('dayu_platform.read_agent_run_correlation_v2(uuid,uuid,uuid,uuid)')
        """).scalar_one() is None
        transaction.rollback()
