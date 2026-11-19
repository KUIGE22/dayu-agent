"""验收原 C1 研究结果的确定性拒绝及原生无评估绑定。"""

from collections.abc import Callable
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.contracts.agent_execution import RunOutcomeEnvelopeV1
from dayu.investment.domain.agent_assessment import (
    AssessmentDecisionV1,
    AssessmentExpectedContext,
    AssessmentParseError,
    AssessmentRejectionCode,
    ParsedAgentAssessmentV1,
    parse_agent_assessment_v1,
)
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import JobCancellationRequest
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.postgres_research_assessments import (
    AcceptedResearchBinding,
    CommittedResearchAssessment,
    PostgresResearchAssessments,
    ResearchAssessmentReadError,
    ResearchAssessmentWriteError,
    ResearchInvocationKey,
    ValidatedResearchResult,
)
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_o44_planner_bytes import _canonical, _domain_hash, _pinned
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import install_research_owner_coinstall_fixture
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration

_REJECTION_SQL = Path(__file__).resolve().parents[3] / (
    "docs/plans/shadow-execution-owner-20261114/staged-o34-o25-empty-assessment-rejection.sql"
)
_REJECTION_PIN = "2f5ec444ce4c9a79ba829fe3123b5631283abe82492433c919f213a7e0f7a53e"
_COMMITTED_RESULT_SQL = _REJECTION_SQL.with_name("staged-o30-committed-research-result.sql")
_ACCEPTED_SQL = _REJECTION_SQL.with_name("staged-o34-accepted-assessment.sql")
_ACCEPTED_PIN = "f7fb2ac184be230e5c4d677d1bcc59904e35ad6984c6d5282f4ca83274bf6bcc"
_ACCEPTED = text("""
    SELECT b.* FROM dayu_platform.stage_accepted_assessment_v1(
        :tenant_id,:invocation_id,:invocation_version,:intent_sha256,
        :result_id,:result_version,:result_sha256,:replay_sha256) b
""")
_ACCEPTED_INVALID = "STAGED_ACCEPTED_ASSESSMENT_INVALID"
_COMMITTED_RESULT_PIN = "89875e7773953f833927211edf03fb1bc4496103c8c79230da0ecf3b87671189"
_ASSESSMENT_SOURCE_SQL = _REJECTION_SQL.with_name("staged-o34-assessment-source.sql")
_ASSESSMENT_SOURCE_PIN = "bd35df6636ee864b52c3864dd2c8716cddde2e86ca9aaee34439582322054fd7"
_COMMITTED_RESULT = text("""
    SELECT r.* FROM dayu_platform.stage_committed_research_result_v1(
        :tenant_id,:invocation_id,:invocation_version,:intent_sha256) r
""")
_RESULT_INVALID = "STAGED_O30_COMMITTED_RESULT_SOURCE_INVALID"
_REJECTION = text("""
    SELECT b.* FROM dayu_platform.stage_assessment_rejection_v1(
        :tenant_id,:invocation_id,:invocation_version,:intent_sha256,:result_id,:result_version,:result_sha256) b
""")
_REJECTION_INVALID = "STAGED_ASSESSMENT_SOURCE_INVALID"
RejectedPayload = Literal["empty", "citation-digest"]
AssessmentPayload = RejectedPayload | Literal[
    "valid-assessment", "matching-citation", "wrong-echo", "uncovered-risk",
]


def install_assessment_rejection(conn: Connection) -> None:
    """用隔离管理连接安装固定候选，文件摘要或数据库权限失配时抛异常。"""
    conn.exec_driver_sql(_pinned(_COMMITTED_RESULT_SQL, _COMMITTED_RESULT_PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(_pinned(_REJECTION_SQL, _REJECTION_PIN).decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(_pinned(_ASSESSMENT_SOURCE_SQL, _ASSESSMENT_SOURCE_PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(_pinned(_ACCEPTED_SQL, _ACCEPTED_PIN).decode(), execution_options=archive._NO_PARAMETERS)


def read_assessment(executor: Engine, keys: Row, *, tenant: UUID | None = None) -> ValidatedResearchResult:
    """用受限运行仓储读取绑定身份的评估。测试键类型错误或父链失配时抛异常。"""
    tenant_id = keys["tenant_id"] if tenant is None else tenant
    invocation, version, digest = keys["invocation_id"], keys["invocation_version"], keys["intent_sha256"]
    assert isinstance(tenant_id, UUID) and isinstance(invocation, UUID) and isinstance(version, int) and isinstance(digest, str)
    principal = Principal(tenant_id=TenantId(str(tenant_id)), user_id="synthetic-primary-research").to_scope()
    return PostgresResearchAssessments(executor).read(principal, ResearchInvocationKey(invocation, version, digest))


def persist_accepted_assessment(executor: Engine, parsed: ValidatedResearchResult) -> AcceptedResearchBinding:
    """经 SYSTEM 运行仓储写入原解析结果。父链、解析结果或提交失配时抛异常。"""
    principal = Principal(tenant_id=TenantId(str(parsed.tenant_id)), user_id="synthetic-primary-research").to_scope()
    return PostgresResearchAssessments(executor).persist_accepted(principal, parsed)


def _assessment_payload(context: AssessmentExpectedContext, case: AssessmentPayload | AssessmentDecisionV1) -> bytes:
    """按解析上下文构造合成载荷并返回规范字节。来源条目缺失或编码失败时抛异常。"""
    if case == "empty":
        return b"{}"
    if case == "valid-assessment":
        return research._fixture_raw(context, AssessmentDecisionV1.SUPPORT)
    if isinstance(case, AssessmentDecisionV1):
        return research._fixture_raw(context, case)
    item = context.bundle_items[0]
    other_digest = sha256(("synthetic citation " + item.evidence_sha256).encode()).hexdigest()
    assert other_digest != item.evidence_sha256
    return _canonical({
        "schema_name": "AgentAssessmentV1", "schema_version": 1,
        "experiment_id": str(context.experiment_id),
        "unit_id": str(uuid4() if case == "wrong-echo" else context.unit_id),
        "candidate_id": str(context.candidate_id), "security_id": context.security_id,
        "evidence_bundle_id": str(context.evidence_bundle_id), "evidence_bundle_version": context.evidence_bundle_version,
        "evidence_bundle_sha256": context.evidence_bundle_sha256, "horizon_id": context.horizon_id,
        "decision": "ABSTAIN", "confidence_ppm": 0, "risk_flags": ["EVENT_RISK"] if case == "uncovered-risk" else [],
        "claims": [{
            "claim_ordinal": 0, "claim_id": "C0000", "kind": "UNCERTAINTY",
            "display_text": "合成证据不足以支持判断", "citation_ordinals": [0],
        }],
        "citations": [{
            "citation_ordinal": 0, "bundle_item_ordinal": item.item_ordinal,
            "evidence_id": str(item.evidence_id), "evidence_version": item.evidence_version,
            "evidence_sha256": item.evidence_sha256 if case in ("matching-citation", "uncovered-risk") else other_digest,
            "claim_target": "CLAIM:C0000",
        }],
    })


def commit_research_source(
    admin: Engine, app: Engine, executor: Engine, scope: Row, *, payload_case: AssessmentPayload | AssessmentDecisionV1,
    expected_market: tuple[str, str] | None = None, guarded_hold: bool = False,
    build_outcome: Callable[[Row, Row, bytes], tuple[RunOutcomeEnvelopeV1, str]] = research._typed_outcome,
    read_assessment_context: Callable[[Connection, Row], tuple[AssessmentExpectedContext, Row]] | None = None,
) -> tuple[Row, bytes, AssessmentExpectedContext, str, str]:
    """从指定的只读证据上下文提交原生 Job 的合成 C1，返回全键、载荷、上下文和信封及用量摘要。"""
    assert read_assessment_context is None or expected_market is None
    arc = enqueue_and_reserve(admin, app, scope)
    with admin.begin() as conn:
        if read_assessment_context is None:
            context, _ = research._read_assessment_context(conn, scope, expected_market)
        else:
            context, _ = read_assessment_context(conn, scope)
        invocation = seed_bound_research_invocation(conn, scope, arc, guarded_hold=guarded_hold)
    raw = _assessment_payload(context, payload_case)
    envelope, usage = build_outcome(arc, invocation, raw)
    keys = {**invocation, "tenant": scope["tenant_id"]}
    v6._assert_rejected(executor, _COMMITTED_RESULT, keys, "23514", _RESULT_INVALID)
    with pytest.raises(ResearchAssessmentReadError, match="RESEARCH_ASSESSMENT_SOURCE_INVALID"):
        read_assessment(executor, keys)
    outcome = commit_generic_fixture(app, arc, envelope=envelope)
    assert outcome["envelope_sha256"] == envelope.envelope_sha256
    return keys, raw, context, envelope.envelope_sha256, usage


def process_committed_research_job(
    executor: Engine, keys: Row, *, tenant: UUID | None = None,
) -> CommittedResearchAssessment:
    """经运行仓储按真实 Job 续接已提交的研究结果。身份或阶段失败时抛异常。"""
    tenant_id, job = keys["tenant_id"] if tenant is None else tenant, keys["job_run_id"]
    assert isinstance(tenant_id, UUID) and isinstance(job, UUID)
    principal = Principal(tenant_id=TenantId(str(tenant_id)), user_id="synthetic-primary-research").to_scope()
    return PostgresResearchAssessments(executor).process_committed_job(principal, job)


def commit_research_test_payload(
    admin: Engine, app: Engine, executor: Engine, scope: Row, *, payload_case: AssessmentPayload | AssessmentDecisionV1,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Row, Row, bytes, AssessmentExpectedContext]:
    """提交实际合成 O01 并单独验收 Q31 写入。返回子键及解析上下文，失配时抛异常。"""
    keys, raw, context, envelope_sha, usage = commit_research_source(admin, app, executor, scope, payload_case=payload_case)
    v6._assert_rejected(app, _COMMITTED_RESULT, keys, "42501",
                        "permission denied for function stage_committed_research_result_v1")
    v6._assert_rejected(executor, _COMMITTED_RESULT, {**keys, "tenant": uuid4()}, "42501",
                        "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
    result = writers._commit_and_replay(executor, _COMMITTED_RESULT, keys, monkeypatch)
    with executor.begin() as replay:
        v6._tenant(replay, keys)
        replay.exec_driver_sql("SET LOCAL bytea_output='escape'")
        assert dict(replay.execute(_COMMITTED_RESULT, keys).mappings().one()) == result
    keys = {**scope, **result, "tenant": scope["tenant_id"]}
    with admin.begin() as reader:
        assert research._durable_raw(reader, result) == raw
        assert result["generic_envelope_sha256"] == envelope_sha
        assert result["usage_observation_sha256"] == usage
    return keys, result, raw, context


def _install_rejection_fixture(admin: Engine) -> None:
    """安装隔离的研究与拒绝例程。固定依赖或权限不符时传播异常。"""
    system.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as installer:
        install_research_owner_coinstall_fixture(installer)
        install_assessment_rejection(installer)


@pytest.mark.parametrize(("payload_case", "rejection_code"), [
    ("empty", AssessmentRejectionCode.SCHEMA_INVALID),
    ("citation-digest", AssessmentRejectionCode.CITATION_INVALID),
    ("valid-assessment", None),
    (AssessmentDecisionV1.CAUTION, None),
    (AssessmentDecisionV1.REJECT, None),
    ("matching-citation", None),
    ("wrong-echo", AssessmentRejectionCode.ECHO_MISMATCH),
    ("uncovered-risk", AssessmentRejectionCode.COVERAGE_INCOMPLETE),
], ids=["empty-assessment", "citation-digest", "valid-assessment", "valid-caution", "valid-reject",
        "matching-citation", "wrong-echo", "uncovered-risk"])
def test_staged_assessment_rejection_reads_exact_committed_payload(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    payload_case: AssessmentPayload | AssessmentDecisionV1, rejection_code: AssessmentRejectionCode | None,
) -> None:
    """以隔离引擎和合成变体验证 C1 拒绝优先级、原库双写和重放。父键、结果或权限失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, scope, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    _install_rejection_fixture(admin)
    counts = text("""
        SELECT
          (SELECT count(*) FROM dayu_platform.agent_assessment_execution_evidence WHERE tenant_id=:tenant),
          (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant),
          (SELECT count(*) FROM dayu_platform.agent_assessments WHERE tenant_id=:tenant)
    """)
    with system.staged_system_engine(admin) as executor:
        keys, result, raw, context = commit_research_test_payload(
            admin, app, executor, scope, payload_case=payload_case, monkeypatch=monkeypatch,
        )
        v6._assert_rejected(app, _REJECTION, keys, "42501", "permission denied for function stage_assessment_rejection_v1")
        retained = read_assessment(executor, keys)
        assert retained.tenant_id == keys["tenant_id"] and retained.invocation.invocation_id == keys["invocation_id"]
        assert (retained.result_id, retained.result_version, retained.result_sha256) == tuple(result[name] for name in research._RESULT)
        assert retained.raw_result_sha256 == sha256(raw).hexdigest()
        with pytest.raises(ResearchAssessmentReadError, match="RESEARCH_ASSESSMENT_SOURCE_INVALID"):
            read_assessment(app, keys)
        with pytest.raises(ResearchAssessmentReadError, match="RESEARCH_ASSESSMENT_SOURCE_INVALID"):
            read_assessment(executor, keys, tenant=uuid4())
        with pytest.raises(ResearchAssessmentReadError, match="RESEARCH_ASSESSMENT_SOURCE_INVALID"):
            read_assessment(executor, {**keys, "intent_sha256": "0"*64})
        if rejection_code is None:
            decision = (
                payload_case if isinstance(payload_case, AssessmentDecisionV1)
                else AssessmentDecisionV1.ABSTAIN if payload_case == "matching-citation" else AssessmentDecisionV1.SUPPORT
            )
            expected = parse_agent_assessment_v1(raw, context)
            assert expected.assessment.decision is decision and retained.assessment == expected
        else:
            with pytest.raises(AssessmentParseError) as rejected:
                parse_agent_assessment_v1(raw, context)
            assert retained.assessment is rejected.value.code is rejection_code
            forged = _domain_hash("DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE", raw)
            v6._assert_rejected(executor, _ACCEPTED, {**keys, "replay_sha256": forged}, "23514", _ACCEPTED_INVALID)
        if payload_case not in ("empty", "citation-digest"):
            v6._assert_rejected(executor, _REJECTION, keys, "23514", _REJECTION_INVALID)
            with admin.begin() as reader:
                assert reader.execute(counts, keys).one() == (0, 0, 0)
            if isinstance(retained.assessment, ParsedAgentAssessmentV1):
                _verify_accepted_assessment(admin, app, executor, keys, retained, monkeypatch)
            return
        assert rejection_code is not None
        v6._assert_rejected(executor, _REJECTION, {**keys, "result_sha256": "0"*64}, "23514", _REJECTION_INVALID)
        v6._assert_rejected(executor, _REJECTION, {**keys, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with admin.begin() as blocker:
            blocker.execute(text("""
                SELECT 1 FROM dayu_platform.quant_experiment_units
                WHERE (tenant_id,unit_id,unit_version,unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
                FOR UPDATE
            """), keys).scalar_one()
            v6._assert_rejected(executor, _REJECTION, keys, "40001", "STAGED_ASSESSMENT_SOURCE_RETRY")
        with executor.connect() as writer:
            with writer.begin() as trial:
                v6._tenant(writer, keys)
                writer.execute(_REJECTION, keys).one()
                with admin.begin() as observer:
                    assert observer.execute(counts, keys).one() == (0, 0, 0)
                trial.rollback()
        with admin.begin() as reader:
            assert reader.execute(counts, keys).one() == (0, 0, 0)
        binding = writers._commit_and_replay(executor, _REJECTION, keys, monkeypatch)
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert reader.execute(counts, keys).one() == (1, 1, 0)
        evidence = reader.execute(text("""
            SELECT e.* FROM dayu_platform.agent_assessment_execution_evidence e
            JOIN dayu_platform.unit_primary_treatment_bindings b
              USING (tenant_id,invocation_id,invocation_version,intent_sha256,
                     assessment_execution_evidence_id,evidence_version,evidence_sha256,evidence_state,consumption_disposition)
            WHERE b.tenant_id=:tenant_id AND b.binding_id=:binding_id AND b.binding_sha256=:binding_sha256
        """), binding).mappings().one()
        assert tuple(evidence[key] for key in research._RESULT) == tuple(result[key] for key in research._RESULT)
        assert (evidence["evidence_state"], evidence["consumption_disposition"], evidence["failure_code"],
                evidence["raw_result_sha256"]) == ("OUTPUT_REJECTED", "USABLE", rejection_code.value, sha256(raw).hexdigest())
        assert (binding["assessment_present"], binding["assessment_id"], binding["assessment_state"]) == (False, None, None)
        assert binding["assessment_ref_sha256"] == _domain_hash("DAYU_ASSESSMENT_REF_V1", b'"NO_AS"')
    for table in (research._Q34, research._Q39):
        v6._assert_rejected(admin, text(f"DELETE FROM dayu_platform.{table} WHERE tenant_id=:tenant_id"),
                            keys, "55000", "SHADOW_REQUEST_IMMUTABLE")
    v6._assert_rejected(admin, text("""
        DELETE FROM dayu_platform.agent_research_invocation_results WHERE tenant_id=:tenant_id
    """), keys, "55000", "SHADOW_REQUEST_IMMUTABLE")


def _verify_accepted_assessment(
    admin: Engine, app: Engine, executor: Engine, keys: Row, retained: ValidatedResearchResult, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证六表原子提交、不可变和 ACK 恢复。与原解析器的结果不一致时抛断言。"""
    parsed = retained.assessment
    assert isinstance(parsed, ParsedAgentAssessmentV1)
    keys = {**keys, "replay_sha256": parsed.parse_replay_sha256}
    v6._assert_rejected(app, _ACCEPTED, keys, "42501", "permission denied for function stage_accepted_assessment_v1")
    v6._assert_rejected(executor, _ACCEPTED, {**keys, "replay_sha256": "0"*64}, "23514", _ACCEPTED_INVALID)
    tables = (research._Q34, research._Q37, research._Q38, research._Q39, research._Q63, research._Q64)
    counts = text("SELECT " + ",".join(
        f"(SELECT count(*) FROM dayu_platform.{table} WHERE tenant_id=:tenant_id)" for table in tables
    ))
    with executor.connect() as writer, writer.begin() as trial:
        v6._tenant(writer, keys)
        writer.execute(_ACCEPTED, keys).one()
        with admin.begin() as observer:
            assert observer.execute(counts, keys).one() == (0, 0, 0, 0, 0, 0)
        trial.rollback()
    binding = writers._commit_and_replay(executor, _ACCEPTED, keys, monkeypatch)
    replay = persist_accepted_assessment(executor, retained)
    assert (replay.binding_id, replay.binding_sha256, replay.assessment_id, replay.evidence_sha256) == tuple(
        binding[name] for name in ("binding_id", "binding_sha256", "assessment_id", "evidence_sha256")
    )
    model = parsed.assessment
    with admin.begin() as reader:
        assert reader.execute(counts, keys).one() == (1, 1, len(model.citations), 1, len(model.claims), len(model.risk_flags))
        actual = reader.execute(text("""
            SELECT a.decision,a.confidence_ppm,a.content_root_sha256,a.state,a.expected_citation_count,e.raw_result_sha256
            FROM dayu_platform.agent_assessments a
            JOIN dayu_platform.agent_assessment_execution_evidence e
              USING (tenant_id,assessment_execution_evidence_id,evidence_version,evidence_sha256)
            WHERE a.tenant_id=:tenant_id AND a.assessment_id=:assessment_id
        """), binding).one()
        assert actual == (model.decision.value, model.confidence_ppm, parsed.parse_replay_sha256,
                          "SEALED", len(model.citations), retained.raw_result_sha256)
        assert [tuple(row) for row in reader.execute(text("""
            SELECT claim_id,claim_kind,display_text FROM dayu_platform.agent_assessment_claims
            WHERE tenant_id=:tenant_id AND assessment_id=:assessment_id ORDER BY claim_ordinal
        """), binding)] == [(claim.claim_id, claim.kind.value, claim.display_text) for claim in model.claims]
        assert reader.execute(text("""
            SELECT risk_flag FROM dayu_platform.agent_assessment_risk_flags
            WHERE tenant_id=:tenant_id AND assessment_id=:assessment_id ORDER BY flag_ordinal
        """), binding).scalars().all() == [flag.value for flag in model.risk_flags]
        stored_citations = reader.execute(text("""
            SELECT bundle_item_ordinal,artifact_id,artifact_version,artifact_content_sha256,
                   CASE target_kind WHEN 'CLAIM' THEN 'CLAIM:'||target_claim_id
                   WHEN 'RISK' THEN 'RISK_FLAG:'||target_risk_flag ELSE target_kind END
            FROM dayu_platform.agent_assessment_citations
            WHERE tenant_id=:tenant_id AND assessment_id=:assessment_id ORDER BY citation_ordinal
        """), binding).all()
        assert [tuple(row) for row in stored_citations] == [
            (citation.bundle_item_ordinal,citation.evidence_id,citation.evidence_version,citation.evidence_sha256,citation.claim_target)
            for citation in model.citations
        ]
    for table in tables:
        if table != research._Q64 or model.risk_flags:
            v6._assert_rejected(admin, text(f"DELETE FROM dayu_platform.{table} WHERE tenant_id=:tenant_id"),
                                keys, "55000", "SHADOW_REQUEST_IMMUTABLE")


@pytest.mark.parametrize(("payload_case", "lost_at"), [("valid-assessment", 1), ("citation-digest", 3)],
                         ids=["accepted-q31-ack", "rejected-q39-ack"])
def test_committed_research_job_process_resumes_after_database_ack_loss(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, payload_case: RejectedPayload | Literal["valid-assessment"],
    lost_at: int,
) -> None:
    """沿真实 Job 续接 C1，模拟 Q31 或 Q39 提交确认丢失。原父身份或持久结果失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, scope, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    _install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, raw, _, _, usage = commit_research_source(admin, app, executor, scope, payload_case=payload_case)
        for engine, target in ((app, None), (executor, uuid4())):
            with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_WRITE_INVALID"):
                process_committed_research_job(engine, keys, tenant=target)
        with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_WRITE_INVALID"):
            process_committed_research_job(executor, {**keys, "job_run_id": uuid4()})

        commit = executor.dialect.do_commit
        committed = 0

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """在目标事务实际提交后关闭驱动并模拟响应丢失。"""
            nonlocal committed
            commit(connection)
            committed += 1
            if committed == lost_at:
                driver = connection.driver_connection
                assert isinstance(driver, PsycopgConnection)
                driver.close()
                raise OSError("synthetic committed research acknowledgement loss")

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", lose_ack)
            with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_WRITE_INVALID"):
                process_committed_research_job(executor, keys)
        assert committed == lost_at
        executor.dispose()
        counts = text("""
            SELECT
                (SELECT count(*) FROM dayu_platform.agent_research_invocation_results WHERE tenant_id=:tenant_id),
                (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant_id)
        """)
        with admin.begin() as observer:
            assert observer.execute(counts, keys).one() == (1, 0 if lost_at == 1 else 1)
        retained = process_committed_research_job(executor, keys)
        assert process_committed_research_job(executor, keys) == retained
        assert retained.result.raw_result_sha256 == sha256(raw).hexdigest()
        if payload_case == "valid-assessment":
            assert isinstance(retained.binding, AcceptedResearchBinding)
        else:
            assert retained.result.assessment is AssessmentRejectionCode.CITATION_INVALID
        with admin.begin() as observer:
            assert observer.execute(counts, keys).one() == (1, 1)
            actual = observer.execute(text("""
                SELECT r.result_id,r.result_sha256,r.usage_observation_sha256,b.binding_id,b.binding_sha256
                FROM dayu_platform.agent_research_invocation_results r
                JOIN dayu_platform.unit_primary_treatment_bindings b USING (tenant_id,invocation_id,invocation_version,intent_sha256)
                WHERE r.tenant_id=:tenant_id AND r.invocation_id=:invocation_id
            """), keys).one()
            assert actual == (
                retained.result.result_id, retained.result.result_sha256, usage,
                retained.binding.binding_id, retained.binding.binding_sha256,
            )


@pytest.mark.parametrize("payload_case", ["valid-assessment", "citation-digest"])
def test_committed_research_job_cancellation_between_result_and_binding(
    shadow_v6_pg: tuple[Engine, Engine], payload_case: Literal["valid-assessment", "citation-digest"],
) -> None:
    """确认已提交 Q31 仍可重放，原 Job 随后取消时不新增 Q34/Q39。关系或状态失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, scope, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    _install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = commit_research_source(admin, app, executor, scope, payload_case=payload_case)
        with executor.begin() as conn:
            v6._tenant(conn, keys)
            original = conn.execute(_COMMITTED_RESULT, keys).mappings().one()
        tenant, job = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(job, UUID)
        principal = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-primary-research").to_scope()
        store = PostgresJobStore(create_platform_session_factory(app))
        store.cancel(principal, JobCancellationRequest(job_id=job, reason="synthetic cancellation after result projection"))
        with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_(WRITE|ACCEPT)_INVALID"):
            process_committed_research_job(executor, keys)
        with executor.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_COMMITTED_RESULT, keys).mappings().one() == original
        with admin.begin() as observer:
            assert observer.execute(text("""
                SELECT
                  (SELECT count(*) FROM dayu_platform.agent_assessment_execution_evidence WHERE tenant_id=:tenant_id),
                  (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant_id)
            """), keys).one() == (0, 0)


@pytest.mark.parametrize("close_reason", ["cancelled", "deadline"])
def test_staged_committed_result_respects_job_closure(
    shadow_v6_pg: tuple[Engine, Engine], close_reason: Literal["cancelled", "deadline"],
) -> None:
    """沿原 Job 父行核对锁重试、取消或截止后无 Q31 写入。状态或读回失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, scope, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    _install_rejection_fixture(admin)
    deadline = timedelta(seconds=10) if close_reason == "deadline" else timedelta(minutes=5)
    arc = enqueue_and_reserve(admin, app, scope, deadline_after=deadline)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, scope, arc)
    envelope, _ = research._typed_outcome(arc, invocation, b"{}")
    commit_generic_fixture(app, arc, envelope=envelope)
    tenant, job = scope["tenant_id"], arc["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(job, UUID)
    keys = {**invocation, "tenant": tenant}
    with system.staged_system_engine(admin) as executor:
        if close_reason == "cancelled":
            with admin.begin() as blocker:
                blocker.execute(text("""
                    SELECT id FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant_id,:job_run_id) FOR UPDATE
                """), keys).scalar_one()
                v6._assert_rejected(executor, _COMMITTED_RESULT, keys, "40001", "STAGED_O30_COMMITTED_RESULT_RETRY")
            store = PostgresJobStore(create_platform_session_factory(app))
            principal = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-primary-research").to_scope()
            store.cancel(principal, JobCancellationRequest(job_id=job, reason="synthetic cancellation before result consumption"))
        else:
            with admin.begin() as reader:
                reader.execute(text("""
                    SELECT pg_catalog.pg_sleep_until(deadline_at)
                    FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant_id,:job_run_id)
                """), keys).one()
        v6._assert_rejected(executor, _COMMITTED_RESULT, keys, "23514", _RESULT_INVALID)
    with admin.begin() as reader:
        assert reader.execute(text("""
            SELECT cancel_requested_at IS NOT NULL,clock_timestamp()>=deadline_at
            FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant_id,:job_run_id)
        """), keys).one() == (close_reason == "cancelled", close_reason == "deadline")
        assert reader.execute(text("""
            SELECT count(*) FROM dayu_platform.agent_research_invocation_results WHERE tenant_id=:tenant_id
        """), keys).scalar_one() == 0
