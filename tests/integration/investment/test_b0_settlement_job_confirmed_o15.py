"""从待结算 A2 经过真实 Job、SYSTEM 确认和原 O15 验证两个提交边界。"""

from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import JobRepositoryFailureError
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_staged_o15_t1_confirmation import (
    _CONFIRM,
    _READ,
    install_staged_o15_confirmation_fixture,
    staged_system_engine,
)

pytestmark = pytest.mark.integration

_ACK = "synthetic SYSTEM Q77 COMMIT acknowledgement loss"
_CHAIN = text("""
    SELECT o.enqueue_state,o.economic_state,o.row_version,o.continuation_job_run_id,
           o.job_request_receipt_id,o.job_request_receipt_sha256,h.head_knowledge_commit_ordinal,
           (SELECT array_agg(e.event_kind ORDER BY e.event_ordinal)
            FROM dayu_platform.shadow_settlement_obligation_events e
            WHERE (e.tenant_id,e.obligation_id)=(o.tenant_id,o.obligation_id))
    FROM dayu_platform.shadow_settlement_obligations o
    JOIN dayu_platform.settlement_knowledge_heads h
    USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE o.tenant_id=:tenant_id AND o.obligation_id=:obligation_id
""")


def test_app_and_system_lost_ack_converge_then_original_o15_settles(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际 Job 与 SYSTEM 分别提交后丢 ACK，独立连接恢复并交给原结算。"""
    admin, app, staged, store, scope = pending_settlement_job
    obligation_id, identity = _keys(staged)
    pending = staged.obligation
    tenant = pending["tenant_id"]
    assert isinstance(tenant, UUID)
    install_staged_o15_confirmation_fixture(admin)
    with staged_system_engine(admin) as system:
        with pytest.raises(DBAPIError) as no_job, system.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            conn.execute(_CONFIRM, pending).one()
        runtime._assert_rejection(no_job.value, "23514", "SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH")

        app_commit = app.dialect.do_commit

        def lose_app_ack(connection: PoolProxiedConnection) -> None:
            """只在首次应用写者真的提交以后丢弃 ACK。"""
            app_commit(connection)
            raise OSError("synthetic app enqueue acknowledgement loss")

        with monkeypatch.context() as patch, pytest.raises(JobRepositoryFailureError):
            patch.setattr(app.dialect, "do_commit", lose_app_ack)
            enqueue_settlement_job(store, scope, obligation_id, identity)
        app.dispose()
        job = enqueue_settlement_job(store, scope, obligation_id, identity)
        keys = {**pending, "job_id": job.job_id}
        with pytest.raises(DBAPIError) as denied, app.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            conn.execute(_CONFIRM, keys).one()
        assert denied.value.orig is not None and "permission denied" in str(denied.value.orig)
        with admin.begin() as conn:
            assert conn.execute(_CHAIN, pending).one() == (
                "PENDING", "PENDING_T1", 0, None, None, None, 1, ["CREATED"],
            )
            conn.execute(text("""
                UPDATE dayu_platform.job_runs SET available_at=original_available_at+interval '1 second'
                WHERE tenant_id=:tenant_id AND id=:job_id
            """), keys)
        first_attempt: Row = {}
        with pytest.raises(OSError, match="synthetic SYSTEM rollback"), system.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            first_attempt = dict(conn.execute(_CONFIRM, keys).mappings().one())
            raise OSError("synthetic SYSTEM rollback")
        with system.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            assert conn.execute(_READ, keys).one_or_none() is None
        assert enqueue_settlement_job(store, scope, obligation_id, identity) == job
        with system.connect() as writer, system.connect() as reader:
            driver = writer.connection.driver_connection
            assert driver is not reader.connection.driver_connection
            system_commit = system.dialect.do_commit

            def lose_system_ack(connection: PoolProxiedConnection) -> None:
                """先真正提交 Q77，再让当前调用方收到错误。"""
                system_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError(_ACK)

            confirmed: Row = {}
            with monkeypatch.context() as patch:
                patch.setattr(system.dialect, "do_commit", lose_system_ack)
                with pytest.raises(OSError, match=f"^{_ACK}$"), writer.begin():
                    phase.snapshots._set_tenant(writer, tenant)
                    confirmed = dict(writer.execute(_CONFIRM, keys).mappings().one())
                    with reader.begin():
                        phase.snapshots._set_tenant(reader, tenant)
                        assert reader.execute(_READ, keys).one_or_none() is None
            writer.invalidate()
            with reader.begin():
                phase.snapshots._set_tenant(reader, tenant)
                assert dict(reader.execute(_READ, keys).mappings().one()) == confirmed
                assert dict(reader.execute(_CONFIRM, keys).mappings().one()) == confirmed
        assert confirmed["job_run_id"] == job.job_id
        assert confirmed["request_receipt_id"] == first_attempt["request_receipt_id"]
        assert confirmed["request_fingerprint"] == job.request_fingerprint
        assert confirmed["original_available_at"] == job.original_available_at
        assert enqueue_settlement_job(store, scope, obligation_id, identity) == job

        with admin.begin() as conn:
            assert conn.execute(_CHAIN, pending).one() == (
                "CONFIRMED", "PENDING_T1", 1, job.job_id, confirmed["request_receipt_id"],
                confirmed["request_receipt_sha256"], 2, ["CREATED", "ENQUEUE_CONFIRMED"],
            )
            o15._assert_order_at_cas(conn)
            committed = o15._settle(conn, pending)
        admin.dispose()
        with admin.begin() as conn:
            o15._assert_committed_settlement(conn, pending)
            assert o15._settle(conn, pending) == committed
            retained = read_shadow_settlement(conn, tenant, obligation_id)
            assert (retained.arm_code, retained.economic_ordinal, retained.knowledge_ordinal) == ("A2", 4, 4)
        with system.begin() as conn:
            phase.snapshots._set_tenant(conn, tenant)
            assert dict(conn.execute(_READ, keys).mappings().one()) == confirmed
