"""以原 JobService 和 PlatformWorker 验证合成研究续接。"""

import asyncio
from datetime import datetime, timedelta
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.host.process_intake import ProcessIntakeGate
from dayu.host.worker import PlatformWorker
from dayu.investment.config import PlatformQueueMode, PlatformQueueSettings
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import (
    SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR,
    JobCancellationRequest,
    JobEnqueueRequest,
    JobExecutionRequest,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.postgres_research_assessments import PostgresResearchAssessments, ResearchAssessmentWriteError
from dayu.services.job_service import JobExecutionRegistry, JobHandlerRegistry, JobService
from dayu.services.shadow_research_continuation import ShadowResearchContinuationHandler, research_continuation_payload
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_staged_assessment_rejection as assessment
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_platform_worker import _run_to_terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration


class _NoHostRuns:
    """续接 Job 的 Host 读接口。"""

    def get_run(self, run_id: str) -> None:
        """续接仅消费持久 C1，无关联 Host 运行。"""
        return None


def run_research_continuation_job(
    admin: Engine, app: Engine, executor: Engine, keys: Row, *, verify_queue_isolation: bool = False,
) -> Row:
    """通过原公共服务完成续接，返回独立读回的完成文档。超时或父链不一致时抛断言。"""
    tenant, source = keys["tenant_id"], keys["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-research-worker").to_scope()
    sessions = create_platform_session_factory(app)
    descriptor = SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR
    descriptors = JobHandlerRegistry()
    descriptors.register_descriptor(descriptor)
    executions = JobExecutionRegistry(descriptors)
    executions.register_handler(descriptor, ShadowResearchContinuationHandler(PostgresResearchAssessments(executor)))
    executions.seal()
    descriptors.seal()
    with admin.connect() as reader:
        now = reader.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    service = JobService(
        job_store=PostgresJobStore(sessions, research_continuation_only=True), descriptor_registry=descriptors,
        host_run_reader=_NoHostRuns(), execution_registry=executions,
    )
    enqueued = service.enqueue(scope, JobEnqueueRequest(
        descriptor, f"synthetic-research-continuation:{source}", research_continuation_payload(source),
        now, now + timedelta(minutes=2),
    ))
    if verify_queue_isolation:
        assert PostgresJobStore(sessions).claim(scope, "unconfigured-research-worker") is None
    worker = PlatformWorker(
        gateway=service, scope=scope, worker_id="synthetic-research-worker", intake_gate=ProcessIntakeGate(),
        settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
    )
    asyncio.run(_run_to_terminal(worker, admin, tenant, enqueued.job_id, "succeeded"))
    with admin.begin() as observer:
        receipt = observer.execute(text("""
            SELECT outcome,result_bytes FROM dayu_platform.job_attempt_receipts
            WHERE (tenant_id,job_run_id)=(:tenant,:job)
        """), {"tenant": tenant, "job": enqueued.job_id}).one()
    assert receipt.outcome == "succeeded"
    return loads(receipt.result_bytes)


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
        completed = run_research_continuation_job(admin, app, executor, keys, verify_queue_isolation=True)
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
        with admin.connect() as reader:
            now = reader.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        enqueued = store.enqueue(scope, JobEnqueueRequest(
            SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR, f"synthetic-research-continuation:{source}",
            research_continuation_payload(source), now, now + timedelta(minutes=2),
        ))
        claim = store.claim(scope, "synthetic-research-worker")
        assert claim is not None and claim.job_id == enqueued.job_id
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
                store.cancel(scope, JobCancellationRequest(enqueued.job_id, "synthetic continuation cancellation"))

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
