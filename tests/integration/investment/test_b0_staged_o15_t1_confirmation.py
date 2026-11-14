"""隔离验收 SYSTEM 初代结算确认的访问控制和持久回执。"""

from collections.abc import Iterator
from contextlib import contextmanager
from secrets import token_hex
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_q77_request_codecs import _SHA as _CODEC_SHA
from tests.integration.investment.test_b0_q77_request_codecs import _CANDIDATE as _CODEC_SOURCE
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = _CODEC_SOURCE.with_name("staged-o15-buy-t1-confirmation.sql")
_SHA = "4af13aeb500b170811e6d4aa1ba9e0541fa43410d77e2cad0ec699596b2ca8f6"
_EXECUTOR = "dayu_platform_system_executor"
_CONFIRM = text("""
    SELECT x.* FROM dayu_platform.confirm_settlement_job_request_v1(
        :tenant_id,:obligation_id,:continuation_generation,CAST(:continuation_request_identity_sha256 AS char(64))
    ) x
""")
_READ = text("""
    SELECT x.* FROM dayu_platform.read_settlement_job_confirmation_v1(
        :tenant_id,:job_id,CAST(:continuation_request_identity_sha256 AS char(64))
    ) x
""")


def install_staged_o15_confirmation_fixture(admin: Engine) -> None:
    """装入固定回执编码与确认候选，核对仅 SYSTEM 具备直接调用权限。"""
    with admin.begin() as conn:
        for path, digest in ((_CODEC_SOURCE, _CODEC_SHA), (_SOURCE, _SHA)):
            conn.exec_driver_sql(_pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        for signature in (
            "dayu_platform.confirm_settlement_job_request_v1(uuid,uuid,bigint,char(64))",
            "dayu_platform.read_settlement_job_confirmation_v1(uuid,uuid,char(64))",
        ):
            actual = conn.execute(text("""
                SELECT p.prosecdef,p.provolatile,pg_catalog.pg_get_userbyid(p.proowner),
                       ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                             WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
                FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
            """), {"signature": signature}).one()
            assert actual == (True, "v", v6._OWNER, [_EXECUTOR])


@contextmanager
def staged_system_engine(admin: Engine) -> Iterator[Engine]:
    """构造独立继承 SYSTEM 权限的临时登录，并在使用结束后销毁。"""
    login = f"dayu_staged_o15_{token_hex(8)}"
    password = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE ROLE "{login}" LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS '
            f"PASSWORD '{password}'",
        )
        conn.exec_driver_sql(f'GRANT {_EXECUTOR} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    system = create_engine(admin.url.set(username=login, password=password), hide_parameters=True)
    try:
        with system.begin() as conn:
            assert conn.exec_driver_sql("""
                SELECT session_user,current_user,
                       pg_catalog.pg_has_role(session_user,'dayu_platform_system_executor','USAGE'),
                       pg_catalog.pg_has_role(session_user,'dayu_platform_app','MEMBER'),
                       NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')
            """).one() == (login, login, True, False, None)
        yield system
    finally:
        system.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')


def test_staged_o15_confirmation_rejects_cross_role_and_tenant_context(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """确认入口仅接受 SYSTEM 登录及同事务租户上下文，并且禁止直接写 Job。"""
    admin, app = shadow_v6_candidate_pg
    install_staged_o15_confirmation_fixture(admin)
    tenant = uuid4()
    params = {
        "tenant_id": tenant, "obligation_id": uuid4(), "continuation_generation": 0, "job_id": uuid4(),
        "continuation_request_identity_sha256": "f" * 64,
    }
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        conn.execute(_CONFIRM, params)
    runtime._assert_rejection(denied.value, "42501", "permission denied for function confirm_settlement_job_request_v1")
    with staged_system_engine(admin) as system:
        with pytest.raises(DBAPIError) as denied, system.begin() as conn:
            phase.snapshots._set_tenant(conn, uuid4())
            conn.execute(_READ, params)
        runtime._assert_rejection(denied.value, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with pytest.raises(DBAPIError) as denied, system.begin() as conn:
            conn.exec_driver_sql("UPDATE dayu_platform.job_runs SET version=version WHERE false")
        runtime._assert_rejection(denied.value, "42501", "permission denied for table job_runs")
        with system.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            assert conn.execute(_READ, params).one_or_none() is None


def test_staged_o15_confirmation_rejects_second_identity_for_same_job(
    pending_settlement_job: tuple[Engine, Engine, treatment.RetainedA2Fill, PostgresJobStore, TenantScope],
) -> None:
    """使用完整候选编码补入同 Job 冲突回执，核对读回和重放均拒绝。"""
    admin, _, staged, store, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    install_staged_o15_confirmation_fixture(admin)
    job = enqueue_settlement_job(store, scope, obligation, identity)
    keys = {**staged.obligation, "job_id": job.job_id}
    conflict = {**keys, "conflicting_identity": "f" * 64}
    with staged_system_engine(admin) as system:
        with system.begin() as conn:
            phase.snapshots._set_tenant(conn, keys["tenant_id"])
            assert conn.execute(_CONFIRM, keys).mappings().one()["job_run_id"] == job.job_id
        with admin.begin() as conn:
            assert conn.execute(text("""
                INSERT INTO dayu_platform.settlement_job_request_receipts
                SELECT sealed.*
                FROM dayu_platform.settlement_job_request_receipts r
                CROSS JOIN LATERAL dayu_platform._stage_o15_q77_seal_v1(
                    ROW(r.tenant_id,r.job_run_id,r.job_definition_id,r.job_type,r.payload_schema_name,r.payload_schema_version,
                        r.max_attempts,r.retry_base_seconds,r.retry_max_seconds,r.lease_duration_seconds,r.idempotency_key,
                        r.canonical_job_document_schema_name,r.canonical_job_document_schema_version,r.payload_bytes,r.payload_sha256,
                        r.original_available_at,r.deadline_at,r.request_fingerprint,CAST(:conflicting_identity AS char(64)),
                        NULL,r.request_receipt_version,NULL,r.created_at)::dayu_platform.settlement_job_request_receipts
                ) sealed
                WHERE (r.tenant_id,r.job_run_id) = (:tenant_id,:job_id)
                RETURNING request_identity_sha256
            """), conflict).scalar_one() == conflict["conflicting_identity"]
        for call in (_READ, _CONFIRM):
            with pytest.raises(DBAPIError) as rejected, system.begin() as conn:
                phase.snapshots._set_tenant(conn, keys["tenant_id"])
                conn.execute(call, keys)
            runtime._assert_rejection(rejected.value, "23514", "SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH")
