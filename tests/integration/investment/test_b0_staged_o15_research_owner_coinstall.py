"""用合成 Job 验证冻结 ARC 与 O15 共用受限 owner 的策略。"""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    JobClaim,
    JobEnqueueRequest,
    JobHandlerDescriptor,
    build_canonical_document,
)
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment import test_b0_staged_o15_t1_dispatch as dispatch
from tests.integration.investment.o28_research_parent import (
    _DESCRIPTOR,
    Row,
    commit_generic_fixture,
)
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = dispatch._SOURCE.with_name("staged-o15-research-owner-coinstall.sql")
_SHA = "6e2a5da13455df47dee673ecd6bda57ab24be653acfd6dff9fbc7055f732abaa"
_WORKER = "synthetic-coinstalled-job"
_F0_WRITE_GUARD = "f0_parent_owner_lock_only_v1"
_NO_WRITE = {
    "job_runs": ("id", "staged_o15_owner_job_no_write_v1"),
    "job_attempts": ("job_run_id", "staged_o15_attempt_scope_v1"),
    "job_leases": ("job_run_id", "staged_o15_lease_scope_v1"),
}
_ACL = text("""
    SELECT c.relname,c.relacl::text,a.attnum,a.attacl::text
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
    WHERE c.relnamespace='dayu_platform'::regnamespace AND a.attnum>0
      AND c.relname IN ('job_definitions','job_runs','job_attempts','job_leases')
    ORDER BY c.relname,a.attnum
""")
_COINSTALL_POLICIES = text("""
    SELECT c.relname, p.polname, p.oid, p.polcmd::text, NOT p.polpermissive,
           p.polroles=ARRAY['dayu_platform_function_owner'::regrole::oid],
           pg_catalog.pg_get_expr(p.polqual,p.polrelid),
           pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid)
    FROM pg_catalog.pg_policy p JOIN pg_catalog.pg_class c ON c.oid=p.polrelid
    WHERE c.relnamespace='dayu_platform'::regnamespace
      AND p.polname IN ('staged_o15_owner_job_no_write_v1','staged_o15_attempt_scope_v1','staged_o15_lease_scope_v1')
    ORDER BY c.relname
""")


def install_research_owner_coinstall_fixture(conn: Connection) -> None:
    """核对候选字节并在隔离合成库执行。"""
    conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)


def _claim(
    admin: Engine,
    store: PostgresJobStore,
    scope: TenantScope,
    descriptor: JobHandlerDescriptor,
    key: str,
) -> JobClaim:
    """用原应用仓储真实入队并领取合成 Job。"""
    now = settlement._clock(admin)
    payload = build_canonical_document(
        {"synthetic": key},
        schema_name=descriptor.payload_schema_name,
        schema_version=descriptor.payload_schema_version,
    )
    queued = store.enqueue(
        scope,
        JobEnqueueRequest(
            descriptor,
            key,
            payload,
            now - timedelta(seconds=1),
            now + timedelta(minutes=3),
        ),
    )
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == queued.job_id
    return claim


def _visible(admin: Engine, tenant: UUID, job: UUID) -> tuple[bool, bool, bool]:
    """使用受限 owner 读取目标 Job，并验证该权限能取得原生行锁。"""
    params: Row = {"tenant": tenant, "job": job}
    with admin.begin() as conn:
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        return (
            conn.execute(
                text("SELECT id FROM dayu_platform.job_runs WHERE id=:job FOR UPDATE"), params
            ).scalar_one_or_none()
            is not None,
            conn.execute(
                text("SELECT id FROM dayu_platform.job_attempts WHERE job_run_id=:job FOR UPDATE"), params
            ).scalar_one_or_none()
            is not None,
            conn.execute(
                text("SELECT id FROM dayu_platform.job_leases WHERE job_run_id=:job FOR UPDATE"), params
            ).scalar_one_or_none()
            is not None,
        )


def test_shared_owner_preserves_original_research_and_settlement_boundaries(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
) -> None:
    """验证双通道实际调用、错误领取、禁止写入及旧领取的可核对性。"""
    admin, app, staged, store, scope = pending_settlement_job
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    dispatch.install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            GRANT UPDATE (enqueue_state,continuation_job_run_id,job_request_receipt_id,job_request_receipt_version,
                job_request_receipt_sha256,continuation_sha256,economic_state,closed_at,{settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
    research = _claim(admin, store, scope, _DESCRIPTOR, "synthetic-coinstall-research")
    unrelated = _claim(
        admin, store, scope, replace(_DESCRIPTOR, job_type="fixture_research_other"), "synthetic-unrelated"
    )
    other_tenant = uuid4()
    with admin.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
            VALUES (:tenant,'coinstall-foreign','Synthetic foreign tenant','active')
        """),
            {"tenant": other_tenant},
        )
    other_scope = Principal(tenant_id=TenantId(str(other_tenant)), user_id=_WORKER).to_scope()
    foreign = _claim(admin, store, other_scope, _DESCRIPTOR, "synthetic-coinstall-foreign")
    simulation_store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    simulation = _claim(admin, simulation_store, scope, v6._DESCRIPTOR, "synthetic-coinstall-simulation")

    raw_token = research.lease.raw_token
    params = {
        "tenant": tenant,
        "job": research.job_id,
        "attempt": research.attempt_id,
        "fence": research.lease.fence,
        "token": sha256(raw_token.encode()).hexdigest(),
    }
    with pytest.raises(DBAPIError) as hidden, app.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(text(b1._RESERVE), params).one()
    runtime._assert_rejection(hidden.value, "P0001", "JOB_LEASE_LOST")
    with admin.begin() as conn:
        acl = conn.execute(_ACL).all()
        source_oids = {table: oid for table, _, oid, *_ in conn.execute(_COINSTALL_POLICIES)}
        assert set(source_oids) == {"job_attempts", "job_leases"}
        with conn.begin_nested() as drift:
            conn.exec_driver_sql("ALTER POLICY staged_o15_lease_scope_v1 ON dayu_platform.job_leases USING (true)")
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                install_research_owner_coinstall_fixture(conn)
            runtime._assert_rejection(invalid.value, "55000", "SHADOW_RESEARCH_COINSTALL_SOURCE_INVALID")
            drift.rollback()
        install_research_owner_coinstall_fixture(conn)
        assert conn.execute(_ACL).all() == acl
        policies = conn.execute(_COINSTALL_POLICIES).all()
        assert [row[0] for row in policies] == sorted(_NO_WRITE)
        for table, name, oid, command, restrictive, direct_owner, predicate, check in policies:
            assert name == _NO_WRITE[table][1]
            assert (restrictive, direct_owner, check) == (True, True, "false")
            if table == "job_runs":
                assert (command, predicate) == ("w", "true")
            else:
                # 冻结安装器核对原谓词后在原 OID 上扩展可见范围。
                assert oid == source_oids[table] and command == "*" and predicate
    assert _visible(admin, tenant, research.job_id) == (True, True, True)
    assert _visible(admin, tenant, unrelated.job_id) == (True, False, False)
    assert _visible(admin, tenant, foreign.job_id) == (False, False, False)
    assert _visible(admin, tenant, simulation.job_id) == (True, True, True)
    for table, (key, _) in _NO_WRITE.items():
        with pytest.raises(DBAPIError) as denied, admin.begin() as conn:
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            conn.execute(text(f"UPDATE dayu_platform.{table} SET version=version WHERE {key}=:job"), params)
        runtime._assert_rejection(
            denied.value, "42501", f'new row violates row-level security policy "{_F0_WRITE_GUARD}" for table "{table}"'
        )

    with pytest.raises(DBAPIError) as wrong_token, app.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(text(b1._RESERVE), {**params, "token": "0" * 64}).one()
    runtime._assert_rejection(wrong_token.value, "P0001", "JOB_LEASE_LOST")
    with app.begin() as conn:
        v6._tenant(conn, params)
        arc: Row = dict(conn.execute(text(b1._RESERVE), params).mappings().one())
        assert arc["result_kind"] == "CREATED"
    assert commit_generic_fixture(app, arc)["host_outcome"] == "NO_SEND_PROVEN"
    with admin.begin() as conn:
        conn.execute(
            text("UPDATE dayu_platform.job_definitions SET status='disabled' WHERE id=:definition"),
            {"definition": research.definition_id},
        )
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(text(b1._RESERVE), params).mappings().one()["result_kind"] == "EXACT_REPLAY"

    obligation, identity = _keys(staged)
    queued = enqueue_settlement_job(store, scope, obligation, identity)
    qualified = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    assert qualified.claim(scope, _WORKER) is None
    assert _visible(admin, tenant, queued.job_id) == (True, False, False)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()["job_run_id"] == queued.job_id
    due = qualified.claim(scope, _WORKER)
    assert due is not None and due.job_id == queued.job_id
    assert _visible(admin, tenant, due.job_id) == (True, True, True)
    assert execute_claimed_settlement(qualified, scope, due).outcome is AttemptReceiptOutcome.SUCCEEDED
