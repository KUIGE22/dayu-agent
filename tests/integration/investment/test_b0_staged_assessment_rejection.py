"""验收原 C1 研究结果的确定性拒绝及原生无评估绑定。"""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.contracts.agent_execution import RunOutcomeEnvelopeV1
from dayu.investment.domain.agent_assessment import (
    AssessmentDecisionV1,
    AssessmentExpectedContext,
    AssessmentParseError,
    AssessmentRejectionCode,
    parse_agent_assessment_v1,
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
    seed_invocation_result,
)
from tests.integration.investment.test_b0_o44_planner_bytes import _domain_hash, _pinned
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import install_research_owner_coinstall_fixture
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration

_REJECTION_SQL = Path(__file__).resolve().parents[3] / (
    "docs/plans/shadow-execution-owner-20261114/staged-o34-o25-empty-assessment-rejection.sql"
)
_REJECTION_PIN = "ce2ddcfa904dee1d2e8668531928f8ee31f625323781c993150caac9789a7fcc"
_REJECTION = text("""
    SELECT b.* FROM dayu_platform.stage_empty_assessment_rejection_v1(
        :tenant_id,:invocation_id,:invocation_version,:intent_sha256,:result_id,:result_version,:result_sha256) b
""")
_REJECTION_INVALID = "STAGED_EMPTY_ASSESSMENT_SOURCE_INVALID"


def install_empty_assessment_rejection(conn: Connection) -> None:
    """用隔离管理连接安装固定候选，文件摘要或数据库权限失配时抛异常。"""
    conn.exec_driver_sql(_pinned(_REJECTION_SQL, _REJECTION_PIN).decode(), execution_options=archive._NO_PARAMETERS)


def commit_rejection_test_payload(
    admin: Engine, app: Engine, scope: Row, *, empty_payload: bool,
    expected_market: tuple[str, str] | None = None, guarded_hold: bool = False,
    build_outcome: Callable[[Row, Row, bytes], tuple[RunOutcomeEnvelopeV1, str]] = research._typed_outcome,
) -> tuple[Row, Row, bytes, AssessmentExpectedContext]:
    """从合成单元的原生 Job 提交真实 O01 并读回 Q31。返回父键、结果、原字节及解析上下文，来源失配时抛异常。"""
    arc = enqueue_and_reserve(admin, app, scope)
    with admin.begin() as conn:
        context, _ = research._read_assessment_context(conn, scope, expected_market)
        invocation = seed_bound_research_invocation(conn, scope, arc, guarded_hold=guarded_hold)
    raw = b"{}" if empty_payload else research._fixture_raw(context, AssessmentDecisionV1.SUPPORT)
    envelope, usage = build_outcome(arc, invocation, raw)
    outcome = commit_generic_fixture(app, arc, envelope=envelope)
    with admin.begin() as conn:
        result = seed_invocation_result(conn, invocation, usage_observation_sha256=usage)
    keys = {**scope, **result, "tenant": scope["tenant_id"]}
    with admin.begin() as reader:
        assert research._durable_raw(reader, result) == raw
        assert result["generic_envelope_sha256"] == outcome["envelope_sha256"]
    return keys, result, raw, context


@pytest.mark.parametrize("empty_payload", [True, False], ids=["empty-assessment", "valid-assessment"])
def test_staged_assessment_rejection_reads_exact_committed_payload(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, empty_payload: bool,
) -> None:
    """以隔离引擎验证真实 C1 裸对象判拒、原库双写和重放。父键、结果或权限失配时断言失败。"""
    admin, app = shadow_v6_pg
    _, _, scope, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    system.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as installer:
        install_research_owner_coinstall_fixture(installer)
        install_empty_assessment_rejection(installer)
    keys, result, raw, context = commit_rejection_test_payload(admin, app, scope, empty_payload=empty_payload)
    v6._assert_rejected(app, _REJECTION, keys, "42501", "permission denied for function stage_empty_assessment_rejection_v1")
    counts = text("""
        SELECT
          (SELECT count(*) FROM dayu_platform.agent_assessment_execution_evidence WHERE tenant_id=:tenant),
          (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant),
          (SELECT count(*) FROM dayu_platform.agent_assessments WHERE tenant_id=:tenant)
    """)
    with system.staged_system_engine(admin) as executor:
        if not empty_payload:
            assert parse_agent_assessment_v1(raw, context).assessment.decision is AssessmentDecisionV1.SUPPORT
            v6._assert_rejected(executor, _REJECTION, keys, "23514", _REJECTION_INVALID)
            with admin.begin() as reader:
                assert reader.execute(counts, keys).one() == (0, 0, 0)
            return
        with pytest.raises(AssessmentParseError) as rejected:
            parse_agent_assessment_v1(raw, context)
        assert rejected.value.code is AssessmentRejectionCode.SCHEMA_INVALID
        v6._assert_rejected(executor, _REJECTION, {**keys, "result_sha256": "0"*64}, "23514", _REJECTION_INVALID)
        v6._assert_rejected(executor, _REJECTION, {**keys, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with admin.begin() as blocker:
            blocker.execute(text("""
                SELECT 1 FROM dayu_platform.quant_experiment_units
                WHERE (tenant_id,unit_id,unit_version,unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
                FOR UPDATE
            """), keys).scalar_one()
            v6._assert_rejected(executor, _REJECTION, keys, "40001", "STAGED_EMPTY_ASSESSMENT_SOURCE_RETRY")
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
                evidence["raw_result_sha256"]) == ("OUTPUT_REJECTED", "USABLE", rejected.value.code.value, sha256(raw).hexdigest())
        assert (binding["assessment_present"], binding["assessment_id"], binding["assessment_state"]) == (False, None, None)
        assert binding["assessment_ref_sha256"] == _domain_hash("DAYU_ASSESSMENT_REF_V1", b'"NO_AS"')
    for table in (research._Q34, research._Q39):
        v6._assert_rejected(admin, text(f"DELETE FROM dayu_platform.{table} WHERE tenant_id=:tenant_id"),
                            keys, "55000", "SHADOW_REQUEST_IMMUTABLE")
