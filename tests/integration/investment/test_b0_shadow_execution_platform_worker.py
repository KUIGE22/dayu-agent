"""验证原 PlatformWorker 领取并完成公开 v6 影子 BUY。"""

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from psycopg import Connection as PsycopgConnection, Cursor, OperationalError
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.pool import PoolProxiedConnection

from dayu.host.process_intake import ProcessIntakeGate
from dayu.host.worker import PlatformWorker
from dayu.investment.config import PlatformQueueMode, PlatformQueueSettings
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    SHADOW_EXECUTION_JOB_DESCRIPTOR,
    JobCancellationSignalProtocol,
    JobAttemptReceipt,
    JobCancellationRequest,
    JobClaim,
    JobCompletion,
    JobEnqueueRequest,
    JobFailure,
    JobLeaseHandle,
    JobState,
    JobStateConflictError,
    build_canonical_document,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.services._shadow_execution_worker import ShadowExecutionWorkerGateway
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_combined_public_deployment as public
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.test_b0_settlement_job_claim_admission import _JOB_STATE, _enqueue_control
from tests.integration.investment.test_b0_settlement_job_recovery import _expire_actual_lease
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_WORKER = "synthetic-public-v6-platform-worker"
_STATE = text("SELECT state FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant,:job)")
_TERMINAL = text("""
    SELECT a.worker_id,a.fence,l.release_reason,r.outcome,r.result_bytes,r.result_sha256,r.safe_error_code
    FROM dayu_platform.job_attempts a
    JOIN dayu_platform.job_leases l
      ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(a.tenant_id,a.job_run_id,a.id,a.fence)
    JOIN dayu_platform.job_attempt_receipts r
      ON (r.tenant_id,r.job_run_id,r.attempt_id)=(a.tenant_id,a.job_run_id,a.id)
    WHERE (a.tenant_id,a.job_run_id)=(:tenant,:job)
""")


class _CompletionGuardGateway(ShadowExecutionWorkerGateway):
    """确认 Worker 使用的网关只接受它自己执行出的完成内容。"""

    async def execute_claim(
        self, scope: TenantScope, claim: JobClaim, cancellation: JobCancellationSignalProtocol,
    ) -> JobCompletion | JobFailure:
        """在真实经济完成前后分别尝试不匹配的完成。"""
        forged = JobCompletion(build_canonical_document(
            {"job_run_id": str(claim.job_id)}, schema_name="shadow_execution_result.v1", schema_version=1,
        ))
        with pytest.raises(JobStateConflictError):
            await asyncio.to_thread(self.complete, scope, claim.lease, forged)
        actual = await super().execute_claim(scope, claim, cancellation)
        with pytest.raises(JobStateConflictError):
            await asyncio.to_thread(self.complete, scope, claim.lease, forged)
        return actual



class _CancelAtCompletionGateway(_CompletionGuardGateway):
    """立下原取消意图后让实际 Worker 调用完成入口。"""

    def __init__(self, store: PostgresJobStore, app: Engine) -> None:
        """保留用于独立取消事务的真实通用仓储。"""
        super().__init__(create_platform_session_factory(app))
        self._test_canceller = store

    def complete(self, scope: TenantScope, lease: JobLeaseHandle, completion: JobCompletion) -> JobAttemptReceipt:
        """在真实完成结果与终态提交之间提交正常的取消意图。"""
        if completion.result.schema_name == "shadow_execution_result.v1":
            value = loads(completion.result.canonical_bytes)
            if "effects" in value:
                cancelled = self._test_canceller.cancel(
                    scope, JobCancellationRequest(lease.job_id, "synthetic Worker cancellation after economics"),
                )
                assert cancelled.job_state is JobState.CANCEL_REQUESTED
        return super().complete(scope, lease, completion)


def _state(admin: Engine, tenant: UUID, job: UUID) -> str:
    """用独立管理事务观察原 Job 已提交状态。"""
    with admin.connect() as conn:
        state = conn.execute(_STATE, {"tenant": tenant, "job": job}).scalar_one()
        assert isinstance(state, str)
        return state


async def _run_to_terminal(worker: PlatformWorker, admin: Engine, tenant: UUID, job: UUID, state: str) -> None:
    """按原入口运行和关闭 Worker，独立核对目标终态。"""
    task = asyncio.create_task(worker.run())
    try:
        async with asyncio.timeout(45):
            while not task.done() and await asyncio.to_thread(_state, admin, tenant, job) != state:
                await asyncio.sleep(0.05)
    finally:
        worker.request_stop()
        assert await asyncio.wait_for(task, timeout=30) == 0
    assert await asyncio.to_thread(_state, admin, tenant, job) == state


@pytest.mark.parametrize("cancelled", (False, True), ids=("success", "cancel-intent"))
def test_platform_worker_routes_public_v6_and_preserves_ordinary_queue(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, cancelled: bool,
) -> None:
    """原 Worker 领取公开 BUY，断开已提交连接后恢复经济和成功回执。"""
    admin, app = shadow_v6_candidate_pg
    public._install(admin)
    monkeypatch.setattr(config, "_BODY", public._COMBINED_BODY_SHA)
    with admin.connect() as conn:
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    due = stamp + timedelta(days=1)
    params, _, _ = locked._issued_locked_capture(
        admin, app, issue_only=True, next_open=due, source_callback=seed_buy_fill_unit_policy,
    )
    tenant, job = params["tenant"], params["job"]
    assert isinstance(tenant, UUID) and isinstance(job, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    sessions = create_platform_session_factory(app)
    generic = PostgresJobStore(sessions)
    with admin.begin() as conn:
        o15._seed_pending_job_definition(conn, tenant, UUID(int=1), due, due + timedelta(seconds=30))
        knowledge = dict(conn.execute(text("""
            SELECT tenant_id,experiment_id,experiment_version,experiment_config_sha256
            FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
        """), params).mappings().one())
        head, _ = o15.seed_settlement_knowledge_genesis(conn, knowledge)
        o15._insert(conn, "settlement_knowledge_heads", head)
    assert generic.claim(scope, "synthetic-generic-control") is None
    ordinary = _enqueue_control(generic, scope, stamp, "synthetic-v6-ordinary")
    assert _state(admin, tenant, job) == "ready"
    gateway = _CancelAtCompletionGateway(generic, app) if cancelled else _CompletionGuardGateway(sessions)
    target = "cancelled" if cancelled else "succeeded"
    worker = PlatformWorker(
        gateway=gateway, scope=scope, worker_id=_WORKER, intake_gate=ProcessIntakeGate(),
        settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
    )

    discarded: list[str] = []
    retained: dict[str, tuple[str, ...]] | None = None
    economic_backend: int | None = None
    original_commit = app.dialect.do_commit

    def mark_target_transaction(
        conn: Connection, cursor: Cursor[tuple[SqlScalar, ...]], statement: str,
        parameters: Mapping[str, SqlScalar], context: ExecutionContext, executemany: bool,
    ) -> None:
        """区分经济和回执事务与同时运行的心跳。"""
        if "FROM dayu_shadow_execution.execute_request_v1(" in statement:
            conn.info["synthetic_v6_target"] = "economics"
        elif "INSERT INTO dayu_platform.job_attempt_receipts" in statement:
            conn.info["synthetic_v6_target"] = "completion"

    def discard_target_ack(connection: PoolProxiedConnection) -> None:
        """观察实际经济与终态提交，仅切断各自第一次已提交连接。"""
        nonlocal retained, economic_backend
        kind = connection.info.pop("synthetic_v6_target", None)
        original_commit(connection)
        if kind is None:
            return
        state = _state(admin, tenant, job)
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        if kind == "economics" and not discarded and state == "leased":
            observed = fill._snapshot(admin)
            if not observed[fill._RETAINED]:
                return
            retained = observed
            economic_backend = driver.info.backend_pid
            discarded.append("economics")
        elif kind == "completion" and discarded == ["economics"] and state == target:
            assert economic_backend != driver.info.backend_pid
            discarded.append("completion")
        else:
            return
        driver.close()
        raise OperationalError("synthetic public v6 Worker lost commit acknowledgement")

    event.listen(app, "before_cursor_execute", mark_target_transaction)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", discard_target_ack)
            asyncio.run(_run_to_terminal(worker, admin, tenant, job, target))
    finally:
        event.remove(app, "before_cursor_execute", mark_target_transaction)
    assert discarded == ["economics", "completion"]
    assert retained is not None and fill._snapshot(admin) == retained
    assert len(retained[admission._RETAINED]) == len(retained[fill._RETAINED]) == 1
    with admin.connect() as conn:
        who, fence, release, outcome, raw, digest, error = conn.execute(_TERMINAL, params).one()
        if cancelled:
            assert (who, fence, release, outcome, raw, digest, error) == (
                _WORKER, 1, "cancel_intent", "cancelled", None, None, "cancelled",
            )
        else:
            assert (who, fence, release, outcome, error) == (_WORKER, 1, "completion", "succeeded", None)
            assert sha256(raw).hexdigest() == digest
            result = loads(raw)
            assert (result["tenant_id"], result["request_id"], result["job_run_id"]) == (
                str(tenant), str(params["request"]), str(job),
            )
            assert [entry["economic_commit_ordinal"] for entry in result["effects"]] == [2, 3]
            assert [(entry["economic_commit_ordinal"], entry["economic_transaction_ordinal"])
                    for entry in result["transactions"]] == [(2, 0), (3, 0), (3, 1), (3, 2)]
        assert conn.execute(_JOB_STATE, {"tenant": tenant, "job": ordinary}).one() == (
            "ready", 0, ["job_created"], 0, 0, 0,
        )
    claim = generic.claim(scope, "synthetic-generic-control")
    assert claim is not None and claim.job_id == ordinary


def test_reserved_queue_rejects_wrong_definition_and_unissued_request(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """错误定义无 attempt，规范但未签发的伪请求无经济写入。"""
    admin, app = shadow_v6_candidate_pg
    public._install(admin)
    shadow = SHADOW_EXECUTION_JOB_DESCRIPTOR
    sessions = create_platform_session_factory(app)
    generic = PostgresJobStore(sessions)
    dedicated = PostgresJobStore(sessions, shadow_execution_only=True)
    wrong_tenant, spoofed_tenant = UUID(int=731), UUID(int=732)
    with admin.begin() as conn:
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        for tenant in (wrong_tenant, spoofed_tenant):
            conn.execute(text("""
                INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
                VALUES (:tenant,:slug,'Synthetic v6 queue control','active')
            """), {"tenant": tenant, "slug": f"v6-control-{tenant.int}"})
    assert isinstance(stamp, datetime)
    wrong_scope = Principal(tenant_id=TenantId(str(wrong_tenant)), user_id=_WORKER).to_scope()
    forged_scope = Principal(tenant_id=TenantId(str(spoofed_tenant)), user_id=_WORKER).to_scope()
    payload = build_canonical_document({
        "proposal_id": str(UUID(int=733)), "proposal_sha256": "a" * 64,
        "proposal_version": 1, "request_id": str(UUID(int=734)), "schema_version": 1,
    }, schema_name=shadow.payload_schema_name, schema_version=shadow.payload_schema_version)
    wrong = generic.enqueue(wrong_scope, JobEnqueueRequest(
        replace(shadow, max_attempts=4), "wrong-definition", payload,
        stamp + timedelta(microseconds=1), stamp + timedelta(minutes=1),
    ))
    assert dedicated.claim(wrong_scope, _WORKER) is None
    assert generic.claim(wrong_scope, _WORKER) is None
    assert _state(admin, wrong_tenant, wrong.job_id) == "ready"
    expired_wrong = generic.enqueue(wrong_scope, JobEnqueueRequest(
        replace(shadow, max_attempts=4), "expired-wrong-definition", payload,
        stamp - timedelta(minutes=2), stamp - timedelta(minutes=1),
    ))
    assert dedicated.claim(wrong_scope, _WORKER) is None
    assert generic.claim(wrong_scope, _WORKER) is None
    assert _state(admin, wrong_tenant, expired_wrong.job_id) == "ready"
    forged = generic.enqueue(forged_scope, JobEnqueueRequest(
        shadow, "synthetic-unissued", payload, stamp, stamp + timedelta(minutes=1),
    ))
    expired_shadow = generic.enqueue(forged_scope, JobEnqueueRequest(
        shadow, "expired-shadow-ready", payload, stamp - timedelta(minutes=2), stamp - timedelta(minutes=1),
    ))
    assert generic.claim(forged_scope, _WORKER) is None
    assert _state(admin, spoofed_tenant, expired_shadow.job_id) == "ready"
    recovery_job = generic.enqueue(forged_scope, JobEnqueueRequest(
        shadow, "expired-leased-shadow", payload, stamp - timedelta(seconds=1), stamp + timedelta(minutes=1),
    ))
    ordinary = _enqueue_control(generic, forged_scope, stamp, "synthetic-recover-ordinary")
    shadow_lease = dedicated.claim(forged_scope, _WORKER)
    ordinary_lease = generic.claim(forged_scope, _WORKER)
    assert shadow_lease is not None and shadow_lease.job_id == recovery_job.job_id
    assert ordinary_lease is not None and ordinary_lease.job_id == ordinary
    _expire_actual_lease(admin, spoofed_tenant, recovery_job.job_id, shadow_lease.attempt_id)
    _expire_actual_lease(admin, spoofed_tenant, ordinary, ordinary_lease.attempt_id)
    assert [recovery.job_id for recovery in generic.recover(forged_scope)] == [ordinary]
    assert _state(admin, spoofed_tenant, recovery_job.job_id) == "leased"
    assert [recovery.job_id for recovery in dedicated.recover(forged_scope)] == [recovery_job.job_id]
    assert _state(admin, spoofed_tenant, expired_shadow.job_id) == "failed"
    dedicated.cancel(forged_scope, JobCancellationRequest(recovery_job.job_id, "synthetic recovery complete"))
    before = fill._snapshot(admin)
    gateway = ShadowExecutionWorkerGateway(sessions)
    worker = PlatformWorker(
        gateway=gateway, scope=forged_scope, worker_id=_WORKER, intake_gate=ProcessIntakeGate(),
        settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
    )
    asyncio.run(_run_to_terminal(worker, admin, spoofed_tenant, forged.job_id, "failed"))
    with admin.connect() as conn:
        assert conn.execute(_TERMINAL, {"tenant": spoofed_tenant, "job": forged.job_id}).one() == (
            _WORKER, 1, "failure", "failed", None, None, "source_invalid",
        )
    assert fill._snapshot(admin) == before
