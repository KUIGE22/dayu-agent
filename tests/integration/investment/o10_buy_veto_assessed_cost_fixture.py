"""为 O10 同一评估群体封存原生实付费用。"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.contracts.agent_execution import RunOutcomeEnvelopeV1
from tests.integration.investment import p09_native_billing_conflict as observed
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as experiment_population
from tests.integration.investment import test_b0_native_assessment_lineage as assessment
from tests.integration.investment import test_b0_native_cost_population as cost_population
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_same_unit_peer_veto as veto
from tests.integration.investment import test_b0_staged_billing_actual as actual
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_staged_cost_cuts as cuts
from tests.integration.investment.o28_research_parent import Row

_BINDING = text(f"""
    SELECT binding_id,binding_sha256 FROM dayu_platform.{assessment._Q39}
    WHERE {experiment_population._UNIT_KEY}
""")


@dataclass(frozen=True, slots=True)
class O10BuyVetoAssessedCost:
    """保留同一 REJECT 调用的 Q70、Q88、Q35、Q52 和 Q51。"""

    cost: Row
    cut: Row
    allocation: Row
    resolution: Row
    matched: Row


def _complete_reject_outcome(arc: Row, invocation: Row, raw: bytes) -> tuple[RunOutcomeEnvelopeV1, str]:
    """用原 C1 编解码器为既有 REJECT 生成可计价的 COMPLETE 信封。"""
    return complete._complete_outcome(invocation, arc, complete._P09_COMPLETE_COUNTS, raw=raw)


def prepare_o10_buy_veto_assessed_source(
    admin: Engine, app: Engine, unit: Row, scope: Row, *,
    prepare_source_item: Callable[[Connection, Row, Row], None] | None = assessment._seed_source_item,
    read_assessment_context: Callable[[Connection, Row], tuple[assessment.AssessmentExpectedContext, Row]] = (
        assessment._read_assessment_context
    ),
) -> veto.RetainedPeerAssessment:
    """在 Q13 物化期间提交 REJECT 原生评估及该调用的首版费用估算。

    Args:
        admin: 隔离测试管理引擎。
        app: 原生 Job、ARC 和 O01 的受限应用引擎。
        unit: 正式 BUY 所属的完整 Q12 身份。
        scope: 原 Q0 投资组合的完整身份。
        prepare_source_item: 核对或准备原生评估的证据来源。
        read_assessment_context: 沿实际 Q12 验证评估来源与字节。
    Returns:
        同一调用的原生评估、实际已提交结果和 4 minor 的估算。
    Raises:
        AssertionError: 评估来源、用量或费用不符。
    """
    source = veto.seed_retained_peer_reject(
        admin, app, unit, scope, require_materializing_batch=True,
        build_outcome=_complete_reject_outcome, prepare_sent_cost=complete._prepare_p09_complete,
        prepare_source_item=prepare_source_item, read_assessment_context=read_assessment_context,
        revise_sent_cost=cuts._commit_p09_initial_estimate,
    )
    keys = {**unit, **source.result, "tenant": unit["tenant_id"]}
    assert complete._decimal_estimate(admin, keys, complete._P09_COMPLETE_COUNTS) == Decimal(4)
    return source


def seal_o10_buy_veto_assessed_cost(
    admin: Engine, unit: Row, monkeypatch: pytest.MonkeyPatch, *, evaluation_version: int = 1,
) -> O10BuyVetoAssessedCost:
    """从实际 O09 冻结范围读取原 REJECT，独立导入合成实付并封存费用截点。

    Args:
        admin: 已完成 O11、O10 和 O09 的隔离测试管理引擎。
        unit: 该群体唯一 Q12 的完整身份。
        monkeypatch: 在真实提交后注入回执丢失，随后用独立连接回读。
        evaluation_version: 下游 Q53 评估版本。
    Returns:
        已提交实付解析、账单、分摊、费用集与截点。
    Raises:
        AssertionError: 冻结群体、原评估或账单与费用截点不一致。
        SQLAlchemyError: 原生所有者调用或约束拒绝。
    """
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, unit["tenant_id"])
        experiment = cas._read(conn, cas._EXPERIMENT, unit)
        current = cas._read(conn, cas._UNIT, unit)
        batch = experiment_population._read_batch_projection(conn, unit)
        assert (experiment["state"], experiment["frozen_materialized_unit_count"]) == ("FROZEN", 1)
        assert (batch["input_state"], batch["execution_state"]) == ("FROZEN", "ALL_SLOTS_TERMINAL")
        assert (current["unit_state"], current["row_version"], current["eligibility_result"]) == ("OUTCOME_PENDING", 3, "ELIGIBLE")
        assert isinstance(horizon := experiment["horizon_id"], str)

        binding = dict(conn.execute(_BINDING, unit).mappings().one())
        reject = treatment._assessment(conn, {**unit, **binding})
        invocation, receipt = observed._sent_source(conn, unit)
        assert reject["decision"] == "REJECT"
        assert all(reject[name] == invocation[name] for name in (*phase._UNIT_KEY, *assessment._INVOCATION))

        actual._install_actual_lane(conn)
        cuts._install_cost_cut_owners(conn)

    keys = {**unit, **invocation, "tenant": unit["tenant_id"]}
    matched, resolution = actual._advance_actual(admin, keys, receipt, monkeypatch=monkeypatch)
    allocation, cost, cut = cuts._seal_native_cost_cut(
        admin, resolution, horizon_id=horizon, evaluation_version=evaluation_version,
        request_id=uuid4(), monkeypatch=monkeypatch,
    )
    assert matched["match_sha256"] == resolution["billing_source_sha256"]
    assert (allocation["state"], allocation["source_effective_charge_minor"], allocation["source_adjustment_minor"]) == (
        "SEALED", 3, -1,
    )
    assert (cost["state"], cost["expected_invocation_count"], cost["expected_entry_count"], cost["total_effective_cost_minor"]) == (
        "SEALED", 1, 1, 3,
    )
    assert isinstance(resolved_at := resolution["created_at"], datetime)
    assert isinstance(cost_cutoff_at := cut["cost_cutoff_at"], datetime) and resolved_at <= cost_cutoff_at

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(conn, unit["tenant_id"])
        preimage, numbers = cost_population._read_cost_population_at_cut(conn, cost)
        assert numbers == ((invocation["invocation_id"], Decimal(3)),)
        assert sha256(preimage).hexdigest() == cost["invocation_population_manifest_root_sha256"]
        entry = conn.execute(cuts._Q71_ROWS, cost).mappings().one()
        member = conn.execute(cuts._Q36_ROWS, allocation).mappings().one()
        assert all(entry[name] == resolution[name] for name in (*cost_population._RESOLUTION, *cost_population._COMMIT))
        assert all(entry[f"cut_{name}"] == cut[name] for name in cost_population._COMMIT)
        assert all(entry[name] == member[name] for name in cuts._ALLOCATION_MEMBER)
        assert (entry["entry_ordinal"], entry["recipient_kind"], entry["arm_recipient_arm_code"],
                entry["arm_weight_ppm"], entry["arm_allocated_minor"], entry["effective_cost_basis"],
                entry["billing_status"], entry["resolution_delta_minor"]) == (0, "ARM", "Q0", 1_000_000, 3, "ACTUAL", "MATCHED", -1)
    return O10BuyVetoAssessedCost(cost, cut, allocation, resolution, matched)
