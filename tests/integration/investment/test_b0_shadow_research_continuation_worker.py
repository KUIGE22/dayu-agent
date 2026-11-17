"""以原 JobService 和 PlatformWorker 验证合成研究续接。"""

import asyncio
from json import loads
from os import defpath, environ
from pathlib import Path
from signal import SIGTERM
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired, run
from sys import executable
from time import monotonic, sleep
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import PoolProxiedConnection

from dayu.host.process_intake import ProcessIntakeGate
from dayu.host.worker import PlatformWorker
from dayu.investment.config import PlatformQueueMode, PlatformQueueSettings
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import (
    SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR,
    JobCancellationRequest,
    JobExecutionRequest,
    JobRepositoryFailureError,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.postgres_research_assessments import PostgresResearchAssessments, ResearchAssessmentWriteError
from dayu.services.job_service import JobExecutionRegistry, JobHandlerRegistry, JobService, JobServiceRuntimeAdapters
from dayu.services.shadow_research_continuation import ShadowResearchContinuationHandler, ShadowResearchContinuationSource
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_staged_assessment_rejection as assessment
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row, commit_generic_fixture, enqueue_and_reserve, seed_bound_research_invocation
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration


class _NoHostRuns:
    """续接 Job 的 Host 读接口。"""

    def get_run(self, run_id: str) -> None:
        """续接仅消费持久 C1，无关联 Host 运行。"""
        return None


def _research_job_service(app: Engine, executor: Engine) -> JobService:
    """为隔离测试构造同一套 JobService 注册与持久来源。装配失配时抛异常。"""
    descriptor = SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR
    descriptors = JobHandlerRegistry()
    descriptors.register_descriptor(descriptor)
    executions = JobExecutionRegistry(descriptors)
    repository = PostgresResearchAssessments(executor)
    executions.register_handler(descriptor, ShadowResearchContinuationHandler(repository))
    executions.seal()
    descriptors.seal()
    return JobService(
        job_store=PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True),
        descriptor_registry=descriptors,
        host_run_reader=_NoHostRuns(), execution_registry=executions,
        runtime_adapters=JobServiceRuntimeAdapters(pending_job_source=ShadowResearchContinuationSource(repository)),
    )


def _read_continuation_receipts(admin: Engine, tenant: UUID, source: UUID) -> tuple[Row, ...]:
    """读回原 Job 对应的续接终态回执。连接或结果异常时传播异常。"""
    with admin.begin() as observer:
        return tuple(dict(row) for row in observer.execute(text("""
            SELECT j.id AS continuation_job_id,r.outcome,r.result_bytes
            FROM dayu_platform.job_attempt_receipts r
            JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
            JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
            WHERE (j.tenant_id,d.job_type,j.idempotency_key)
                =(:tenant,'investment.shadow.research.continue.v1',:key)
            ORDER BY r.finalized_at
        """), {"tenant": tenant, "key": f"shadow-research-continuation:{source}"}).mappings())


async def _wait_for_completed_continuation(worker: PlatformWorker, admin: Engine, tenant: UUID, source: UUID) -> Row:
    """运行原 Worker 并等待自动发现的终态。超时或重复成功回执时抛断言。"""
    task = asyncio.create_task(worker.run())
    receipts: tuple[Row, ...] = ()
    try:
        async with asyncio.timeout(45):
            while not task.done():
                receipts = await asyncio.to_thread(_read_continuation_receipts, admin, tenant, source)
                if any(row["outcome"] == "succeeded" for row in receipts):
                    break
                await asyncio.sleep(0.05)
    finally:
        worker.request_stop()
        assert await asyncio.wait_for(task, timeout=30) == 0
    successes = [row for row in receipts if row["outcome"] == "succeeded"]
    assert len(successes) == 1 and isinstance(raw := successes[0]["result_bytes"], bytes)
    return loads(raw)


def run_research_continuation_job(admin: Engine, app: Engine, executor: Engine, keys: Row) -> Row:
    """通过原公共服务自动入队并完成续接。超时或父链不一致时抛断言。"""
    tenant, source = keys["tenant_id"], keys["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-research-worker").to_scope()
    return asyncio.run(_wait_for_completed_continuation(
        PlatformWorker(
            gateway=_research_job_service(app, executor), scope=scope, worker_id="synthetic-research-worker",
            intake_gate=ProcessIntakeGate(), settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
        ),
        admin, tenant, source,
    ))


@pytest.mark.parametrize("rejected", [False, True], ids=["accepted", "citation-rejected"])
def test_worker_consumes_committed_research_and_records_completion(
    shadow_v6_pg: tuple[Engine, Engine], rejected: bool,
) -> None:
    """通过实际入队、领取、处理与终态回执验证两条分支。身份或持久效果失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = assessment.commit_research_source(
            admin, app, executor, unit, payload_case="citation-digest" if rejected else "valid-assessment",
        )
        tenant, source = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(source, UUID)
        assert not _read_continuation_receipts(admin, tenant, source)
        completed = run_research_continuation_job(admin, app, executor, keys)
        assert run_research_continuation_job(admin, app, executor, keys) == completed
    with admin.begin() as observer:
        assert observer.execute(text("""
            SELECT state FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant,:source)
        """), {"tenant": tenant, "source": source}).scalar_one() == "leased"
        stored = observer.execute(text("""
            SELECT r.result_id,r.result_version,r.result_sha256,b.binding_id,b.binding_sha256,
                   b.assessment_execution_evidence_id,b.evidence_sha256,b.failure_code
            FROM dayu_platform.agent_research_invocations i
            JOIN dayu_platform.agent_research_invocation_results r USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            JOIN dayu_platform.unit_primary_treatment_bindings b USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            WHERE (i.tenant_id,i.job_run_id)=(:tenant,:source)
        """), {"tenant": tenant, "source": source}).one()
    assert stored.failure_code == ("assessment_citation_invalid" if rejected else None)
    assert completed == {
        "source_job_id": str(source),
        "result_id": str(stored.result_id), "result_version": stored.result_version, "result_sha256": stored.result_sha256,
        "binding_id": str(stored.binding_id), "binding_sha256": stored.binding_sha256,
        "assessment_execution_evidence_id": str(stored.assessment_execution_evidence_id),
        "evidence_sha256": stored.evidence_sha256, "rejection_code": stored.failure_code,
    }


def test_research_continuation_rejects_wrong_source_and_stops_after_own_cancellation(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用实际领取验证源身份和 Q31 提交后的续接取消。原绑定或父链失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = assessment.commit_research_source(admin, app, executor, unit, payload_case="valid-assessment")
        tenant, source = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(source, UUID)
        scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-research-worker").to_scope()
        store = PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True)
        claim = _research_job_service(app, executor).claim(scope, "synthetic-research-worker")
        assert claim is not None
        request = JobExecutionRequest(
            claim.tenant_id, claim.definition_id, claim.job_id, claim.attempt_id,
            claim.attempt_number, claim.descriptor, claim.payload, claim.deadline_at,
        )
        repo = PostgresResearchAssessments(executor)
        with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_WRITE_INVALID"):
            repo.process_committed_job(scope, uuid4(), continuation_claim=request)
        original_commit = executor.dialect.do_commit
        cancelled = False

        def cancel_after_projection(connection: PoolProxiedConnection) -> None:
            """在 Q31 实际提交后，经独立应用事务取消续接。"""
            nonlocal cancelled
            original_commit(connection)
            if not cancelled:
                cancelled = True
                store.cancel(scope, JobCancellationRequest(claim.job_id, "synthetic continuation cancellation"))

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", cancel_after_projection)
            with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_ACCEPT_INVALID"):
                repo.process_committed_job(scope, source, continuation_claim=request)
        assert cancelled
    with admin.begin() as observer:
        assert observer.execute(text("""
            SELECT
              (SELECT count(*) FROM dayu_platform.agent_research_invocation_results WHERE tenant_id=:tenant),
              (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant)
        """), {"tenant": tenant}).one() == (1, 0)


def test_research_worker_recovers_lost_o01_and_enqueue_acknowledgements(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """两次真实提交后断开连接，从原生 O01 和唯一入队记录恢复。异常或父链错接时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    tenant, source = invocation["tenant_id"], invocation["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-research-worker").to_scope()
    envelope, _ = research._typed_outcome(arc, invocation, b"{}")
    original_commit = app.dialect.do_commit
    lost_pids: list[int] = []

    def lose_committed_ack(connection: PoolProxiedConnection) -> None:
        """让 PostgreSQL 完成提交，然后关闭当前物理连接。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        original_commit(connection)
        driver.close()
        lost_pids.append(pid)
        raise OSError("synthetic continuation acknowledgement loss")

    with system.staged_system_engine(admin) as executor:
        repository = PostgresResearchAssessments(executor)
        assert repository.pending_continuations(scope) == ()
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", lose_committed_ack)
            with pytest.raises(OSError, match="synthetic continuation acknowledgement loss"):
                commit_generic_fixture(app, arc, envelope=envelope)
        app.dispose()
        source_request, = ShadowResearchContinuationSource(repository).pending_requests(scope)
        queued = text("""
            SELECT j.id,j.state,j.original_available_at,j.deadline_at FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
            WHERE (j.tenant_id,d.job_type,j.idempotency_key)=(:tenant,:kind,:key)
        """)
        params = {"tenant": tenant, "kind": SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR.job_type,
                  "key": source_request.idempotency_key}
        with admin.begin() as reader:
            assert reader.execute(queued, params).one_or_none() is None
        service = _research_job_service(app, executor)
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", lose_committed_ack)
            with pytest.raises(JobRepositoryFailureError):
                service.claim(scope, "synthetic-research-worker")
        app.dispose()
        assert len(lost_pids) == 2 and lost_pids[0] != lost_pids[1]
        assert repository.pending_continuations(scope) == ()
        with admin.begin() as reader:
            first = reader.execute(queued, params).one()
        retry = _research_job_service(app, executor).enqueue(scope, source_request)
        assert retry.idempotency_reused and retry.job_id == first.id
        assert (first.state, first.original_available_at, first.deadline_at) == (
            "ready", source_request.available_at, source_request.deadline_at,
        )
        assert PostgresJobStore(create_platform_session_factory(app)).claim(scope, "unconfigured-research-worker") is None
        completed = run_research_continuation_job(admin, app, executor, {"tenant_id": tenant, "job_run_id": source})
        assert completed["rejection_code"] == "assessment_schema_invalid"
        with admin.begin() as reader:
            final = reader.execute(queued, params).one()
        assert (final.id, final.state) == (first.id, "succeeded")


def _research_cli_args(workspace: Path, tenant: UUID) -> list[str]:
    """构造测试隔离 Worker 的原 CLI 入参。无外部 I/O。"""
    return [executable, "-m", "dayu", "platform", "worker", "--tenant-id", str(tenant),
            "--queue", "shadow-research", "--base", str(workspace)]


def _research_cli_env(app: Engine, system_url: URL) -> dict[str, str]:
    """仅传入测试启动所需环境，不继承其他平台凭据。DSN 仅置于进程环境。"""
    return {
        "PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
        "DAYU_PLATFORM_ENABLED": "1", "DAYU_PLATFORM_PROFILE": "integration",
        "DAYU_PLATFORM_POSTGRES_DSN": app.url.render_as_string(hide_password=False),
        "DAYU_SHADOW_RESEARCH_SYSTEM_DSN": system_url.render_as_string(hide_password=False),
    }


def run_research_cli_continuation_job(admin: Engine, app: Engine, executor: Engine, keys: Row, workspace: Path) -> Row:
    """从真实 CLI 自动完成续接，返回独立读取的回执。进程、信号或回执失配时抛断言。"""
    tenant, source = keys["tenant_id"], keys["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    workspace.mkdir(parents=True, exist_ok=True)
    output = workspace / "research-worker.log"
    with output.open("w", encoding="utf-8") as log:
        process = Popen(
            _research_cli_args(workspace, tenant), stdin=DEVNULL, stdout=log, stderr=STDOUT,
            env=_research_cli_env(app, executor.url), text=True,
        )
        completed: tuple[Row, ...] = ()
        until = monotonic() + 45
        try:
            while process.poll() is None and monotonic() < until:
                completed = _read_continuation_receipts(admin, tenant, source)
                if completed:
                    break
                sleep(0.05)
        finally:
            if process.poll() is None:
                process.send_signal(SIGTERM)
            try:
                exit_code = process.wait(timeout=20)
            except TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
    assert exit_code == 0, output.read_text()
    assert len(completed) == 1 and completed[0]["outcome"] == "succeeded", output.read_text()
    raw = completed[0]["result_bytes"]
    assert isinstance(raw, bytes)
    result: Row = loads(raw)
    assert result["source_job_id"] == str(source)
    return result


@pytest.mark.parametrize("payload_case", ["valid-assessment", "citation-digest"])
def test_cli_shadow_research_worker_starts_on_fresh_isolated_database(
    shadow_v6_pg: tuple[Engine, Engine], tmp_path: Path, payload_case: Literal["valid-assessment", "citation-digest"],
) -> None:
    """由空隔离库上的候选和真实 CLI 运行续接。启动、收据或关闭失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = assessment.commit_research_source(admin, app, executor, unit, payload_case=payload_case)
        tenant, source = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(source, UUID)
        assert not _read_continuation_receipts(admin, tenant, source)
        result = run_research_cli_continuation_job(admin, app, executor, keys, tmp_path)
        assert result["rejection_code"] == ("assessment_citation_invalid" if payload_case == "citation-digest" else None)


def test_cli_shadow_research_worker_refuses_wrong_database_and_role(
    shadow_v6_pg: tuple[Engine, Engine], tmp_path: Path,
) -> None:
    """对不同数据库名和普通应用登录验证启动拒绝。状态或安全诊断失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    tenant = unit["tenant_id"]
    assert isinstance(tenant, UUID)
    with system.staged_system_engine(admin) as executor:
        for candidate in (executor.url.set(database="postgres"), app.url):
            rejected = run(
                _research_cli_args(tmp_path, tenant), stdin=DEVNULL, capture_output=True,
                text=True, env=_research_cli_env(app, candidate), timeout=15,
            )
            assert rejected.returncode == 2
            assert rejected.stdout == "" and rejected.stderr == "platform 配置或启动准入失败\n"
