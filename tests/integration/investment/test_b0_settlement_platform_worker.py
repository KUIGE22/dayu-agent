"""运行实际 PlatformWorker 核对合成结算与两笔独立提交。"""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from subprocess import DEVNULL, run
from threading import Event
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import OperationalError
from psycopg.errors import LockNotAvailable
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.pool import PoolProxiedConnection

from dayu.host.process_intake import ProcessIntakeGate
from dayu.host.worker import PlatformWorker
from dayu.investment.config import PlatformQueueMode, PlatformQueueSettings
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    JobCancellationSignalProtocol,
    JobClaim,
    JobCompletion,
    JobEnqueueRequest,
    JobStateConflictError,
    build_canonical_document,
)
from dayu.investment.storage._settlement_job_enqueue import SHADOW_SETTLEMENT_JOB_DESCRIPTOR, enqueue_settlement_job
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.services._shadow_settlement_worker import ShadowSettlementWorkerGateway
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.o15_worker_cli_fixture import (
    SETTLEMENT_CLI_WORKER,
    assert_worker_settlement_receipt,
    run_settlement_cli_for_obligations,
    settlement_cli_args,
    settlement_cli_env,
)
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_settlement_job_claim_admission import (
    _JOB_STATE,
    _enqueue_control,
    install_staged_o15_claim_fixture,
)
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys, stage_pending_settlement_job
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
)
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration

_POLL_TIMEOUT_SECONDS = 10.0
_JOB_AND_ECONOMY = text("""
    SELECT j.state,o.economic_state
    FROM dayu_platform.job_runs j
    JOIN dayu_platform.shadow_settlement_obligations o
      ON (o.tenant_id,o.continuation_job_run_id)=(j.tenant_id,j.id)
    WHERE (j.tenant_id,j.id,o.obligation_id)=(:tenant,:job,:obligation)
""")


class _CompletionGuardGateway(ShadowSettlementWorkerGateway):
    """在正常 worker 路径用真实 claim 验证伪造完成被拒绝。"""

    async def execute_claim(
        self, scope: TenantScope, claim: JobClaim, cancellation: JobCancellationSignalProtocol,
    ) -> JobCompletion:
        """在经济操作前后拒绝非原 O15 的完成结果。

        Args:
            scope: 当前合成租户。
            claim: 当前真实受保护领取。
            cancellation: 原 worker 取消信号。
        Returns:
            仅返回实际执行的原 O15 完成结果。
        Raises:
            AssertionError: 伪造完成未被明确拒绝。
            RuntimeError: 真实执行失败。
        """
        forged = JobCompletion(build_canonical_document(
            {"obligation_id": str(claim.job_id)}, schema_name="investment.shadow-settlement-result", schema_version=1,
        ))
        with pytest.raises(JobStateConflictError):
            await asyncio.to_thread(self.complete, scope, claim.lease, forged)
        actual = await super().execute_claim(scope, claim, cancellation)
        with pytest.raises(JobStateConflictError):
            await asyncio.to_thread(self.complete, scope, claim.lease, forged)
        return actual


def _committed_states(admin: Engine, tenant: UUID, job: UUID, obligation: UUID) -> tuple[str, str]:
    """用独立管理连接观察已提交的 Job 与经济状态。

    Args:
        admin: 隔离 PostgreSQL 管理员引擎。
        tenant: 合成租户。
        job: 实际结算 Job。
        obligation: 该 Job 的原 Q21 义务。
    Returns:
        Job 状态和经济状态。
    Raises:
        AssertionError: 读回的状态类型错误。
        DBAPIError: 独立读回失败。
    """
    with admin.connect() as conn:
        job_state, economic_state = conn.execute(
            _JOB_AND_ECONOMY, {"tenant": tenant, "job": job, "obligation": obligation},
        ).one()
    assert isinstance(job_state, str) and isinstance(economic_state, str)
    return job_state, economic_state


async def _run_until_completed(
    worker: PlatformWorker, admin: Engine, tenant: UUID, job: UUID, obligation: UUID,
    *, locked_q79: Connection | None = None, lock_rejected: Event | None = None,
) -> None:
    """运行真实 worker，读到持久完成后走正常停止闸门。

    Args:
        worker: 真实 PlatformWorker 及结算 gateway。
        admin: 用于独立观察的隔离数据库引擎。
        tenant: 合成租户。
        job: 实际结算 Job。
        obligation: 同一 Q21 义务。
        locked_q79: 正常领取路径中的独立 Q79 竞争事务。
        lock_rejected: PostgreSQL 确认 NOWAIT 被拒绝后的跨线程信号。
    Returns:
        无。
    Raises:
        AssertionError: worker 异常结束，或结束后未读到真实完成。
        TimeoutError: 限时内未完成。
    """
    task = asyncio.create_task(worker.run())
    try:
        async with asyncio.timeout(_POLL_TIMEOUT_SECONDS):
            while not task.done():
                if locked_q79 is not None and lock_rejected is not None and lock_rejected.is_set():
                    locked_q79.rollback()
                    locked_q79 = None
                states = await asyncio.to_thread(_committed_states, admin, tenant, job, obligation)
                if states == ("succeeded", "SETTLED"):
                    break
                await asyncio.sleep(0.02)
    finally:
        worker.request_stop()
        exit_code = await asyncio.wait_for(task, timeout=_POLL_TIMEOUT_SECONDS)
    assert exit_code == 0
    assert _committed_states(admin, tenant, job, obligation) == ("succeeded", "SETTLED")


@pytest.mark.parametrize("lose_acks", (False, True), ids=("q79-nowait-retry", "economic-and-job-commit-ack-loss"))
def test_platform_worker_dispatches_real_settlement_and_preserves_ordinary_job(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    monkeypatch: pytest.MonkeyPatch,
    lose_acks: bool,
) -> None:
    """通过 PlatformWorker 验证结算、完成回执以及普通工作隔离。

    Args:
        pending_settlement_job: 原生 A2 FILL、PENDING 义务和受限应用仓储。
        monkeypatch: 仅用于隔离应用引擎的驱动提交确认注入。
        lose_acks: 是否在经济提交与 Job 完成提交后分别丢弃 ACK。
    Returns:
        无。
    Raises:
        AssertionError: 实际持久状态、回执或 ACK 恢复偏离契约。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    admin, app, staged, generic, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    job = enqueue_settlement_job(generic, scope, obligation, identity)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        assert conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()["job_run_id"] == job.job_id
    with admin.begin() as conn:
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        o15._assert_order_at_cas(conn)
    ordinary = _enqueue_control(generic, scope, now, "synthetic-platform-worker-ordinary-control")
    gateway_class = ShadowSettlementWorkerGateway if lose_acks else _CompletionGuardGateway
    gateway = gateway_class(create_platform_session_factory(app))
    worker = PlatformWorker(
        gateway=gateway, scope=scope, worker_id=SETTLEMENT_CLI_WORKER, intake_gate=ProcessIntakeGate(),
        settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
    )

    discarded: list[str] = []
    economic_commit: dict[str, tuple[str, ...]] | None = None
    driver_commit = app.dialect.do_commit

    def discard_commit_ack(connection: PoolProxiedConnection) -> None:
        """真实提交后独立核对可见状态，再只丢失目标提交的确认。

        Args:
            connection: 真实应用连接，管理员观察使用另一引擎。
        Returns:
            非目标提交时正常返回。
        Raises:
            OSError: 经济或 Job 完成首次提交后的合成 ACK 丢失。
        """
        nonlocal economic_commit
        driver_commit(connection)
        states = _committed_states(admin, tenant, job.job_id, obligation)
        if states == ("leased", "SETTLED") and not discarded:
            with admin.begin() as observer:
                o15._assert_committed_settlement(observer, staged.obligation)
                economic_commit = o15._snapshot(observer, staged.obligation)
            discarded.append("economics")
        elif states == ("succeeded", "SETTLED") and discarded == ["economics"]:
            discarded.append("job-completion")
        else:
            return
        app.dispose()
        raise OSError("synthetic PlatformWorker COMMIT acknowledgement loss")

    if lose_acks:
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", discard_commit_ack)
            asyncio.run(_run_until_completed(worker, admin, tenant, job.job_id, obligation))
    else:
        lock_rejected = Event()

        def observe_lock_error(context: ExceptionContext) -> None:
            """仅在真实 Q79 NOWAIT 竞争失败时通知独立持锁事务。

            Args:
                context: 应用驱动报告的原 SQL 错误。
            Returns:
                无。
            Raises:
                无。
            """
            error = context.original_exception
            if isinstance(error, LockNotAvailable) and "settlement_knowledge_heads" in (error.diag.context or ""):
                lock_rejected.set()

        event.listen(app, "handle_error", observe_lock_error)
        try:
            with admin.connect() as holder:
                holder.execute(text("""
                    SELECT 1 FROM dayu_platform.settlement_knowledge_heads
                    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                        = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
                    FOR UPDATE
                """), staged.obligation).one()
                asyncio.run(_run_until_completed(
                    worker, admin, tenant, job.job_id, obligation, locked_q79=holder, lock_rejected=lock_rejected,
                ))
        finally:
            event.remove(app, "handle_error", observe_lock_error)
        assert lock_rejected.is_set()
    assert discarded == (["economics", "job-completion"] if lose_acks else [])

    with admin.begin() as conn:
        o15._assert_committed_settlement(conn, staged.obligation)
        if economic_commit is not None:
            assert o15._snapshot(conn, staged.obligation) == economic_commit
        assert conn.execute(_JOB_STATE, {"tenant": tenant, "job": ordinary}).one() == (
            "ready", 0, ["job_created"], 0, 0, 0,
        )
        _assert_completed_settlement_job(conn, tenant, job.job_id, obligation)


def _assert_completed_settlement_job(conn: Connection, tenant: UUID, job_id: UUID, obligation: UUID) -> None:
    """用独立连接比较结算 Job 终态与原账本回执。参数为实际租户、Job 和义务键，失配时抛断言。"""
    assert conn.execute(_JOB_STATE, {"tenant": tenant, "job": job_id}).one() == (
        "succeeded", 1, ["job_created", "job_claimed", "job_completed"], 1, 1, 1,
    )
    retained = read_shadow_settlement(conn, tenant, obligation)
    assert_worker_settlement_receipt(conn, tenant, job_id, retained)


def test_cli_shadow_settlement_consumes_only_confirmed_jobs(
    installed_research_pg: tuple[Engine, Engine], tmp_path: Path,
) -> None:
    """用独立安装和真实 CLI 核对确认、结算、终态及普通与未确认 Job 隔离。失配时抛断言。"""
    admin, app, staged, generic, scope = stage_pending_settlement_job(*installed_research_pg, research_installed=True)
    obligation, identity = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    job = enqueue_settlement_job(generic, scope, obligation, identity)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        assert conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()["job_run_id"] == job.job_id
    with admin.begin() as conn:
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        o15._assert_order_at_cas(conn)
    ordinary = _enqueue_control(generic, scope, now, "synthetic-settlement-cli-ordinary")
    descriptor = SHADOW_SETTLEMENT_JOB_DESCRIPTOR
    unconfirmed = generic.enqueue(scope, JobEnqueueRequest(
        descriptor, "synthetic-settlement-cli-unconfirmed",
        build_canonical_document(
            {"obligation_id": str(uuid4())}, schema_name=descriptor.payload_schema_name,
            schema_version=descriptor.payload_schema_version,
        ),
        now - timedelta(seconds=1), now + timedelta(minutes=5),
    )).job_id
    assert run_settlement_cli_for_obligations(admin, app, tenant, (obligation,), tmp_path) == (job.job_id,)
    assert _committed_states(admin, tenant, job.job_id, obligation) == ("succeeded", "SETTLED")
    with admin.begin() as conn:
        o15._assert_committed_settlement(conn, staged.obligation)
        for job_id in (ordinary, unconfirmed):
            assert conn.execute(_JOB_STATE, {"tenant": tenant, "job": job_id}).one() == (
                "ready", 0, ["job_created"], 0, 0, 0,
            )
        _assert_completed_settlement_job(conn, tenant, job.job_id, obligation)


def test_cli_shadow_settlement_rejects_missing_candidates_and_system_login(
    shadow_v6_candidate_pg: tuple[Engine, Engine], tmp_path: Path,
) -> None:
    """真实 CLI 拒绝缺 O15 入口的应用登录及无应用角色的 SYSTEM 登录，证据失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    tenant = uuid4()
    absent = run(
        settlement_cli_args(tmp_path, tenant), stdin=DEVNULL, capture_output=True,
        text=True, env=settlement_cli_env(app), timeout=15,
    )
    assert absent.returncode == 2 and absent.stderr == "platform 配置或启动准入失败\n"
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with confirmation.staged_system_engine(admin) as system:
        wrong_login = run(
            settlement_cli_args(tmp_path, tenant), stdin=DEVNULL, capture_output=True,
            text=True, env=settlement_cli_env(system), timeout=15,
        )
        for system_url in (app.url, system.url.set(database="postgres")):
            denied_system = run(
                settlement_cli_args(tmp_path, tenant), stdin=DEVNULL, capture_output=True,
                text=True, env=settlement_cli_env(app, system_url=system_url), timeout=15,
            )
            assert denied_system.returncode == 2 and denied_system.stderr == "platform 配置或启动准入失败\n"
    assert wrong_login.returncode == 2 and wrong_login.stderr == "platform 配置或启动准入失败\n"



_INTAKE_STATE = text("""
    SELECT o.enqueue_state, o.economic_state, j.id,
           (SELECT count(*) FROM dayu_platform.settlement_job_request_receipts r
            WHERE (r.tenant_id,r.job_run_id)=(j.tenant_id,j.id))
    FROM dayu_platform.shadow_settlement_obligations o
    LEFT JOIN dayu_platform.job_runs j ON
         (j.tenant_id,j.definition_id,j.idempotency_key)=
         (o.tenant_id,o.continuation_job_definition_id,o.continuation_job_idempotency_key)
    WHERE (o.tenant_id,o.obligation_id)=(:tenant,:obligation)
""")


def test_cli_shadow_settlement_discovers_and_confirms_native_obligation(
    installed_research_pg: tuple[Engine, Engine], tmp_path: Path,
) -> None:
    """从未入队的原 Q21 启动真实 Worker，核对应用入队、SYSTEM 确认和账本终态。失配时抛断言。"""
    admin, app, staged, generic, scope = stage_pending_settlement_job(*installed_research_pg, research_installed=True)
    obligation, identity = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    keys = {"tenant": tenant, "obligation": obligation}
    with admin.begin() as conn:
        assert conn.execute(_INTAKE_STATE, keys).one() == ("PENDING", "PENDING_T1", None, 0)
        o15._assert_order_at_cas(conn)
    with confirmation.staged_system_engine(admin) as system:
        (job,) = run_settlement_cli_for_obligations(admin, app, tenant, (obligation,), tmp_path, system_url=system.url)
    with admin.begin() as conn:
        assert conn.execute(_INTAKE_STATE, keys).one() == ("CONFIRMED", "SETTLED", job, 1)
        o15._assert_committed_settlement(conn, staged.obligation)
        _assert_completed_settlement_job(conn, tenant, job, obligation)
    assert enqueue_settlement_job(generic, scope, obligation, identity).job_id == job


def test_settlement_intake_recovers_application_and_system_commit_responses(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """应用和 SYSTEM 各真实提交后丢失响应，验证原 Job/Q77 重放及后续领取。身份失配则抛断言。"""
    admin, app, staged, _, scope = stage_pending_settlement_job(*installed_research_pg, research_installed=True)
    obligation, _ = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    keys = {"tenant": tenant, "obligation": obligation}
    discarded: list[UUID] = []
    system_backends: list[int] = []

    def lose_application_ack(connection: PoolProxiedConnection) -> None:
        """提交应用事务后读回首次入队并丢弃其确认。其他提交返回正常结果。"""
        commit_application(connection)
        if discarded:
            return
        with admin.begin() as observer:
            enqueue_state, state, job, receipts = observer.execute(_INTAKE_STATE, keys).one()
            assert (enqueue_state, state, receipts) == ("PENDING", "PENDING_T1", 0) and isinstance(job, UUID)
        discarded.append(job)
        raise OperationalError("synthetic settlement enqueue commit response loss")

    def lose_system_ack(connection: PoolProxiedConnection) -> None:
        """提交 SYSTEM 事务后核对同一 Job 的 Q77，只丢掉首次确认响应。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        system_backends.append(driver.info.backend_pid)
        commit_system(connection)
        if len(discarded) != 1:
            return
        with admin.begin() as observer:
            assert observer.execute(_INTAKE_STATE, keys).one() == ("CONFIRMED", "PENDING_T1", discarded[0], 1)
        discarded.append(discarded[0])
        raise OperationalError("synthetic settlement confirmation commit response loss")

    with confirmation.staged_system_engine(admin) as system, monkeypatch.context() as patch:
        commit_application = app.dialect.do_commit
        commit_system = system.dialect.do_commit
        patch.setattr(app.dialect, "do_commit", lose_application_ack)
        patch.setattr(system.dialect, "do_commit", lose_system_ack)
        gateway = ShadowSettlementWorkerGateway(create_platform_session_factory(app), system_engine=system)
        claim = gateway.claim(scope, SETTLEMENT_CLI_WORKER)
    assert claim is not None and discarded == [claim.job_id, claim.job_id]
    assert len(system_backends) == 2 and system_backends[0] != system_backends[1]
    with admin.begin() as conn:
        assert conn.execute(_INTAKE_STATE, keys).one() == ("CONFIRMED", "PENDING_T1", claim.job_id, 1)
        assert conn.execute(_JOB_STATE, {"tenant": tenant, "job": claim.job_id}).one() == (
            "leased", 1, ["job_created", "job_claimed"], 1, 1, 0,
        )
