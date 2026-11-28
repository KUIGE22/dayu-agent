"""UnverifiedTreatmentCalculationV1 的逐分支、回显与拒绝矩阵测试。"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields, replace
from typing import cast
from uuid import UUID

import pytest

from dayu.investment.domain.baseline_allocation import (
    AllocationConstraint,
    AllocationLine,
    AllocationTerms,
    EligibleAllocationInput,
    IneligibleAllocationInput,
)
from dayu.investment.domain.execution_math import (
    ExecutionPrice,
    FeeSchedule,
)
from dayu.investment.domain.treatment_reducer import (
    ArmIdentityV1,
    AssessmentDecisionV1,
    AssessmentExecutionIdentityV1,
    AssessmentIdentityV1,
    AssessmentStateV1,
    BaselineAllocationIdentityV1,
    BaselineLineIdentityV1,
    ClosedReasonV1,
    ConsumptionDispositionV1,
    DecisionBatchIdentityV1,
    EligibilityResultV1,
    EvidenceBundleIdentityV1,
    EvidenceScopeV1,
    EvidenceStateV1,
    ExperimentIdentityV1,
    InvocationIdentityV1,
    PolicySnapshotIdentityV1,
    PortfolioIdentityV1,
    TreatmentArmCodeV1,
    TreatmentBaselineIdentityV1,
    TreatmentEligibilityV1,
    TreatmentEvidenceV1,
    TreatmentPolicyV1,
    TreatmentReasonV1,
    TreatmentRoundingV1,
    UnitIdentityV1,
    UnitPrimaryTreatmentBindingV1,
    UnverifiedTreatmentCalculationV1,
    reduce_treatment_line_v1,
)

USD = "USD"
ZERO_FEES = FeeSchedule(USD, ())
TENANT = UUID(int=1)
EXPERIMENT = UUID(int=11)
DECISION_BATCH = UUID(int=21)
UNIT = UUID(int=31)
CANDIDATE = UUID(int=32)
SECURITY = UUID(int=33)
PORTFOLIO = UUID(int=41)
BASELINE_BATCH = UUID(int=51)
POLICY = UUID(int=61)
ELIGIBILITY_RECEIPT = UUID(int=71)
EVIDENCE_BUNDLE = UUID(int=81)
INVOCATION = UUID(int=91)
EXECUTION_EVIDENCE = UUID(int=101)
ASSESSMENT = UUID(int=111)
BINDING = UUID(int=121)
Q0_ARM = UUID(int=130)
A1_ARM = UUID(int=131)
A2_ARM = UUID(int=132)
ACCOUNT = UUID(int=141)


def _h(value: int) -> str:
    """构造稳定的小写 64 位测试摘要。

    Args:
        value: 摘要种子。
    Returns:
        小写 64 位十六进制字符串。
    Raises:
        无；测试种子均在格式范围内。
    """
    return f"{value:064x}"


def _experiment(identifier: UUID = EXPERIMENT) -> ExperimentIdentityV1:
    """构造 experiment 身份回显。

    Args:
        identifier: 测试 experiment UUID。
    Returns:
        合法 experiment 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return ExperimentIdentityV1(identifier, 1, _h(2))


def _decision_batch(identifier: UUID = DECISION_BATCH) -> DecisionBatchIdentityV1:
    """构造 decision batch 身份回显。

    Args:
        identifier: 测试 batch UUID。
    Returns:
        合法 batch 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return DecisionBatchIdentityV1(identifier, 1, _h(3))


def _unit(
    identifier: UUID = UNIT,
    security_id: UUID = SECURITY,
    candidate_id: UUID = CANDIDATE,
) -> UnitIdentityV1:
    """构造 unit/candidate/security 身份回显。

    Args:
        identifier: 测试 unit UUID。
        security_id: 测试证券 UUID。
        candidate_id: 测试候选 UUID。
    Returns:
        合法 unit 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return UnitIdentityV1(identifier, 1, _h(4), candidate_id, security_id)


def _arm(code: TreatmentArmCodeV1) -> ArmIdentityV1:
    """构造固定臂身份。

    Args:
        code: 封闭臂代码。
    Returns:
        对应固定测试 UUID 的合法臂身份。
    Raises:
        TypeError: 代码类型非法。
        ValueError: 臂 UUID 为零。
    """
    identifiers = {
        TreatmentArmCodeV1.Q0: Q0_ARM,
        TreatmentArmCodeV1.A1: A1_ARM,
        TreatmentArmCodeV1.A2: A2_ARM,
    }
    return ArmIdentityV1(identifiers[code], code)


def _policy_snapshot(identifier: UUID = POLICY) -> PolicySnapshotIdentityV1:
    """构造 baseline QP 身份。

    Args:
        identifier: 测试 policy snapshot UUID。
    Returns:
        合法 QP 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return PolicySnapshotIdentityV1(identifier, 1, _h(5))


def _portfolio() -> PortfolioIdentityV1:
    """构造 portfolio 身份回显。

    Args:
        无。
    Returns:
        合法 portfolio 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return PortfolioIdentityV1(PORTFOLIO, 1, _h(6))


def _baseline_allocation() -> BaselineAllocationIdentityV1:
    """构造 baseline allocation batch 身份回显。

    Args:
        无。
    Returns:
        合法 BA 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return BaselineAllocationIdentityV1(BASELINE_BATCH, 1, _h(7))


def _identity(
    code: TreatmentArmCodeV1 = TreatmentArmCodeV1.Q0,
    *,
    ordinal: int = 3,
    security_id: UUID = SECURITY,
    policy_snapshot: PolicySnapshotIdentityV1 | None = None,
) -> TreatmentBaselineIdentityV1:
    """构造完整 T/E/D/U/A/P/BA/QP/line 身份。

    Args:
        code: treatment 臂代码。
        ordinal: baseline line 序号。
        security_id: unit 证券 UUID。
        policy_snapshot: 可选 QP 回显。
    Returns:
        合法完整身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return TreatmentBaselineIdentityV1(
        tenant_id=TENANT,
        experiment=_experiment(),
        decision_batch=_decision_batch(),
        unit=_unit(security_id=security_id),
        arm=_arm(code),
        portfolio=_portfolio(),
        baseline_allocation=_baseline_allocation(),
        policy_snapshot=_policy_snapshot() if policy_snapshot is None else policy_snapshot,
        baseline_line=BaselineLineIdentityV1(ordinal, _h(8)),
    )


def _eligible_terms(current: int, lot_size: int = 100) -> AllocationTerms:
    """构造零费用、零价格的合法测试执行参数。

    Args:
        current: 当前已结算数量。
        lot_size: 整手单位。
    Returns:
        可构造合法 AllocationLine 的执行参数。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return AllocationTerms(
        ACCOUNT,
        current,
        lot_size,
        ExecutionPrice(0, USD),
        ZERO_FEES,
        ZERO_FEES,
        0,
    )


def _eligible_line(
    identity: TreatmentBaselineIdentityV1,
    current: int,
    baseline: int,
    lot_size: int = 100,
) -> AllocationLine:
    """构造与身份对齐的 eligible baseline line。

    Args:
        identity: 完整 treatment 身份。
        current: 当前数量 C。
        baseline: 基线目标 B。
        lot_size: 整手单位。
    Returns:
        局部算式合法的 AllocationLine。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 数量或整手关系非法。
    """
    request = EligibleAllocationInput(
        identity.baseline_line.baseline_line_ordinal,
        identity.unit.security_id,
        current,
        baseline,
        _eligible_terms(current, lot_size),
    )
    constraints = (AllocationConstraint.UNCHANGED,) if baseline == current else ()
    return AllocationLine(request, baseline, 0, constraints)


def _ineligible_line(identity: TreatmentBaselineIdentityV1, current: int = 1000) -> AllocationLine:
    """构造与身份对齐的 INELIGIBLE baseline line。

    Args:
        identity: 完整 treatment 身份。
        current: 当前数量 C。
    Returns:
        无新效果的 AllocationLine。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    request = IneligibleAllocationInput(
        identity.baseline_line.baseline_line_ordinal,
        identity.unit.security_id,
        current,
    )
    return AllocationLine(request, current, 0, (AllocationConstraint.UNIT_INELIGIBLE,))


def _eligible_authority() -> TreatmentEligibilityV1:
    """构造合法 ELIGIBLE 资格回显。

    Args:
        无。
    Returns:
        八字段资格 tuple。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return TreatmentEligibilityV1(
        EligibilityResultV1.ELIGIBLE,
        None,
        1,
        _h(20),
        _h(21),
        ELIGIBILITY_RECEIPT,
        1,
        _h(22),
    )


def _ineligible_authority(reason: str = "NOT_IN_UNIVERSE") -> TreatmentEligibilityV1:
    """构造合法 INELIGIBLE 资格回显。

    Args:
        reason: 测试资格原因。
    Returns:
        八字段资格 tuple。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return TreatmentEligibilityV1(
        EligibilityResultV1.INELIGIBLE,
        reason,
        1,
        _h(20),
        _h(21),
        ELIGIBILITY_RECEIPT,
        1,
        _h(22),
    )


def _policy(
    caution_cap_ppm: int = 333_333,
    snapshot: PolicySnapshotIdentityV1 | None = None,
) -> TreatmentPolicyV1:
    """构造 QP 对齐的策略回显。

    Args:
        caution_cap_ppm: 整数 caution cap。
        snapshot: 可选 QP。
    Returns:
        合法 treatment policy。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 字段值非法。
    """
    return TreatmentPolicyV1(
        _policy_snapshot() if snapshot is None else snapshot,
        caution_cap_ppm,
        TreatmentRoundingV1.TOWARD_ZERO,
    )


def _assessment(
    decision: AssessmentDecisionV1 = AssessmentDecisionV1.SUPPORT,
    *,
    version: int = 1,
    state: AssessmentStateV1 = AssessmentStateV1.SEALED,
) -> AssessmentIdentityV1:
    """构造完整 AS 回显。

    Args:
        decision: 模型决定。
        version: assessment 版本。
        state: assessment 状态。
    Returns:
        AS 身份。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 状态或版本非法。
    """
    return AssessmentIdentityV1(ASSESSMENT, version, _h(30), state, decision)


def _evidence(
    identity: TreatmentBaselineIdentityV1,
    *,
    evidence_state: EvidenceStateV1 = EvidenceStateV1.VALIDATED,
    disposition: ConsumptionDispositionV1 = ConsumptionDispositionV1.USABLE,
    decision: AssessmentDecisionV1 = AssessmentDecisionV1.SUPPORT,
    assessment_present: bool = True,
    failure_code: str | None = None,
    assessment_ref_sha256: str | None = None,
) -> TreatmentEvidenceV1:
    """构造合法 A1/A2 共享证据回显。

    Args:
        identity: 当前完整身份。
        evidence_state: 四值证据状态。
        disposition: 四值消费处置。
        decision: present 分支的模型决定。
        assessment_present: 是否携带完整 AS。
        failure_code: NO_AS 或 audit-only 的失败码。
        assessment_ref_sha256: 可选 assessment 引用摘要。
    Returns:
        合法完整证据回显。
    Raises:
        TypeError: 字段类型非法。
        ValueError: AS/NO_AS 或失败码矩阵非法。
    """
    return TreatmentEvidenceV1(
        scope=EvidenceScopeV1(
            identity.tenant_id,
            identity.experiment,
            identity.decision_batch,
            identity.unit,
        ),
        evidence_bundle=EvidenceBundleIdentityV1(EVIDENCE_BUNDLE, 1, _h(40)),
        binding=UnitPrimaryTreatmentBindingV1(
            _arm(TreatmentArmCodeV1.A1),
            _arm(TreatmentArmCodeV1.A2),
            BINDING,
            _h(41),
        ),
        invocation=InvocationIdentityV1(INVOCATION, 1, _h(42)),
        assessment_execution=AssessmentExecutionIdentityV1(EXECUTION_EVIDENCE, 1, _h(43)),
        evidence_state=evidence_state,
        consumption_disposition=disposition,
        failure_code=failure_code,
        assessment_present=assessment_present,
        assessment_ref_sha256=_h(44) if assessment_ref_sha256 is None else assessment_ref_sha256,
        assessment=_assessment(decision) if assessment_present else None,
    )


def _result_fingerprint(
    result: UnverifiedTreatmentCalculationV1,
) -> tuple[int, TreatmentReasonV1, str | None, ClosedReasonV1 | None]:
    """返回 treated target、reason、fallback marker 与 closed reason 四元组。

    Args:
        result: 待比对纯计算结果。
    Returns:
        ``(treated, reason, marker, closed)`` 精确四元组。
    Raises:
        无；仅读取已构造 DTO 字段。
    """
    return (
        result.treated_target_quantity,
        result.treatment_reason,
        result.fallback_marker,
        result.closed_reason,
    )


def _assert_result_matches(
    result: UnverifiedTreatmentCalculationV1,
    allocation: AllocationLine,
    expected: tuple[int, TreatmentReasonV1, str | None, ClosedReasonV1 | None],
) -> None:
    """校验结果完整保留原始 allocation 并匹配预期四元组。

    Args:
        result: 待校验纯计算结果。
        allocation: 构造结果时使用的原始分配行。
        expected: 预期 treated、reason、marker 与 closed 四元组。
    Returns:
        无。
    Raises:
        AssertionError: allocation 回显或结果四元组不一致。
    """
    assert result.allocation_line is allocation
    assert result.current_quantity == allocation.input.current_quantity
    assert result.baseline_target_quantity == allocation.target_quantity
    assert _result_fingerprint(result) == expected


def test_repeated_pure_calculation_is_identical_and_unverified() -> None:
    """验证 Q0 重复纯调用等值、冻结且不暴露持久化/交易权限字段。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 结果不等值、可变或越界暴露字段。
    """
    identity = _identity(TreatmentArmCodeV1.Q0)
    allocation = _eligible_line(identity, 1000, 700)
    eligibility = _eligible_authority()
    policy = _policy()
    first = reduce_treatment_line_v1(identity, allocation, eligibility, policy, None)
    second = reduce_treatment_line_v1(identity, allocation, eligibility, policy, None)
    assert first == second
    assert first.identity is identity
    assert first.eligibility is eligibility
    assert first.policy is policy
    assert first.evidence is None
    assert first.current_quantity == 1000
    assert first.baseline_target_quantity == 700
    assert first.treated_target_quantity == 700
    assert first.treatment_reason is TreatmentReasonV1.BASELINE
    assert first.fallback_marker is None
    assert first.closed_reason is None
    with pytest.raises(FrozenInstanceError):
        first.treated_target_quantity = 1  # type: ignore[misc]
    names = {item.name for item in fields(first)}
    assert "line_disposition" not in names
    assert "treatment_line_id" not in names
    assert "created_at" not in names
    assert "trade_permission" not in names


@pytest.mark.parametrize("code", list(TreatmentArmCodeV1))
def test_ineligible_three_arms_have_no_evidence(code: TreatmentArmCodeV1) -> None:
    """验证 INELIGIBLE 三臂均保持 C、无证据且使用唯一关闭原因。

    Args:
        code: 参数化 treatment 臂。
    Returns:
        无。
    Raises:
        AssertionError: 任一 INELIGIBLE 分支不复用 current quantity。
    """
    identity = _identity(code)
    result = reduce_treatment_line_v1(
        identity,
        _ineligible_line(identity, 1000),
        _ineligible_authority(),
        _policy(),
        None,
    )
    assert result.treated_target_quantity == 1000
    assert result.treatment_reason is TreatmentReasonV1.INELIGIBLE
    assert result.fallback_marker is None
    assert result.closed_reason is ClosedReasonV1.UNIT_INELIGIBLE
    assert result.evidence is None


@pytest.mark.parametrize(("current", "baseline"), [(1000, 700), (1000, 1000), (1000, 1300)])
def test_eligible_q0_always_copies_baseline(current: int, baseline: int) -> None:
    """验证 Q0 在 B<C、B=C、B>C 时均复制 feasible baseline target。

    Args:
        current: 当前数量 C。
        baseline: 基线目标 B。
    Returns:
        无。
    Raises:
        AssertionError: Q0 未复制 baseline 或 reason 不成立。
    """
    identity = _identity(TreatmentArmCodeV1.Q0)
    result = reduce_treatment_line_v1(
        identity,
        _eligible_line(identity, current, baseline),
        _eligible_authority(),
        _policy(),
        None,
    )
    assert result.treated_target_quantity == baseline
    assert result.treatment_reason is TreatmentReasonV1.BASELINE
    assert result.closed_reason is None


@pytest.mark.parametrize(
    ("code", "decision", "current", "baseline", "expected_reason", "expected_target"),
    [
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.SUPPORT, 1000, 700, TreatmentReasonV1.RISK_REDUCING, 700),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.CAUTION, 1000, 700, TreatmentReasonV1.RISK_REDUCING, 700),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.REJECT, 1000, 700, TreatmentReasonV1.RISK_REDUCING, 700),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.CAUTION, 1000, 700, TreatmentReasonV1.RISK_REDUCING, 700),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.SUPPORT, 1000, 1000, TreatmentReasonV1.BASELINE, 1000),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.CAUTION, 1000, 1000, TreatmentReasonV1.BASELINE, 1000),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.REJECT, 1000, 1000, TreatmentReasonV1.BASELINE, 1000),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.SUPPORT, 1000, 2000, TreatmentReasonV1.BASELINE, 2000),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.CAUTION, 1000, 2000, TreatmentReasonV1.BASELINE, 2000),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.SUPPORT, 1000, 2000, TreatmentReasonV1.BASELINE, 2000),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.REJECT, 1000, 2000, TreatmentReasonV1.VETO, 1000),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.REJECT, 1000, 2000, TreatmentReasonV1.VETO, 1000),
    ],
)
def test_validated_quantity_and_decision_matrix(
    code: TreatmentArmCodeV1,
    decision: AssessmentDecisionV1,
    current: int,
    baseline: int,
    expected_reason: TreatmentReasonV1,
    expected_target: int,
) -> None:
    """覆盖 VALIDATED 在三臂、三种数量关系和决定下的完整普通矩阵。

    Args:
        code: treatment 臂。
        decision: assessment 决定。
        current: 当前数量 C。
        baseline: 基线目标 B。
        expected_reason: 预期 reason。
        expected_target: 预期 treated target。
    Returns:
        无。
    Raises:
        AssertionError: 结果与冻结矩阵不符。
    """
    identity = _identity(code)
    result = reduce_treatment_line_v1(
        identity,
        _eligible_line(identity, current, baseline),
        _eligible_authority(),
        _policy(),
        _evidence(identity, decision=decision),
    )
    assert result.treatment_reason is expected_reason
    assert result.treated_target_quantity == expected_target
    assert result.fallback_marker is None
    assert result.closed_reason is None


@pytest.mark.parametrize(("cap_ppm", "expected_target"), [(0, 1000), (333_333, 1300), (1_000_000, 2000)])
def test_a2_caution_cap_zero_intermediate_and_max(cap_ppm: int, expected_target: int) -> None:
    """验证 A2 CAUTION 的整手先乘后除公式覆盖 0、中间与最大 cap。

    Args:
        cap_ppm: 参数化 caution cap。
        expected_target: 手算预期 target。
    Returns:
        无。
    Raises:
        AssertionError: CAP 公式、整手或边界结果不符。
    """
    identity = _identity(TreatmentArmCodeV1.A2)
    result = reduce_treatment_line_v1(
        identity,
        _eligible_line(identity, 1000, 2000, lot_size=100),
        _eligible_authority(),
        _policy(cap_ppm),
        _evidence(identity, decision=AssessmentDecisionV1.CAUTION),
    )
    expected_delta = ((2000 - 1000) * cap_ppm // (1_000_000 * 100)) * 100
    assert result.treatment_reason is TreatmentReasonV1.CAP
    assert result.treated_target_quantity == expected_target
    assert result.treated_target_quantity == 1000 + expected_delta


@pytest.mark.parametrize(
    ("evidence_state", "decision", "current", "baseline"),
    [
        (EvidenceStateV1.ABSTAINED, AssessmentDecisionV1.ABSTAIN, 1000, 1700),
        (EvidenceStateV1.ABSTAINED, AssessmentDecisionV1.ABSTAIN, 1000, 700),
        (EvidenceStateV1.OUTPUT_REJECTED, AssessmentDecisionV1.SUPPORT, 1000, 1700),
        (EvidenceStateV1.OUTPUT_REJECTED, AssessmentDecisionV1.SUPPORT, 1000, 700),
        (EvidenceStateV1.NO_USABLE_RESULT, AssessmentDecisionV1.SUPPORT, 1000, 1700),
        (EvidenceStateV1.NO_USABLE_RESULT, AssessmentDecisionV1.SUPPORT, 1000, 700),
    ],
)
def test_fallback_states_preserve_baseline_and_echo_exact_marker(
    evidence_state: EvidenceStateV1,
    decision: AssessmentDecisionV1,
    current: int,
    baseline: int,
) -> None:
    """验证三种 fallback 在 B>C/B<C 均复制 B 且 marker 精确回显 state。

    Args:
        evidence_state: 三种 fallback 状态之一。
        decision: present 分支的辅助决定；非 present 分支不会使用。
        current: 当前数量 C。
        baseline: 基线目标 B。
    Returns:
        无。
    Raises:
        AssertionError: fallback target、reason 或 marker 不符。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    present = evidence_state is EvidenceStateV1.ABSTAINED
    if present:
        evidence = _evidence(identity, evidence_state=evidence_state, decision=decision)
    else:
        evidence = _evidence(
            identity,
            evidence_state=evidence_state,
            assessment_present=False,
            failure_code="MODEL_OUTPUT_UNUSABLE",
        )
    result = reduce_treatment_line_v1(
        identity,
        _eligible_line(identity, current, baseline),
        _eligible_authority(),
        _policy(),
        evidence,
    )
    assert result.treated_target_quantity == baseline
    assert result.treatment_reason is TreatmentReasonV1.FALLBACK
    assert result.fallback_marker == evidence_state.value
    assert result.closed_reason is None
    assert result.evidence is evidence


@pytest.mark.parametrize(
    ("disposition", "reason", "closed", "current", "baseline"),
    [
        (
            ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY,
            TreatmentReasonV1.FAILED_CLOSED,
            ClosedReasonV1.INTEGRITY_QUARANTINED,
            1000,
            700,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY,
            TreatmentReasonV1.FAILED_CLOSED,
            ClosedReasonV1.INTEGRITY_QUARANTINED,
            1000,
            1000,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_CANCELLED,
            TreatmentReasonV1.CANCELLED,
            ClosedReasonV1.CANCEL_REQUESTED,
            1000,
            700,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_CANCELLED,
            TreatmentReasonV1.CANCELLED,
            ClosedReasonV1.CANCEL_REQUESTED,
            1000,
            1000,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_DEADLINE,
            TreatmentReasonV1.CANCELLED,
            ClosedReasonV1.DEADLINE_EXCEEDED,
            1000,
            700,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_DEADLINE,
            TreatmentReasonV1.CANCELLED,
            ClosedReasonV1.DEADLINE_EXCEEDED,
            1000,
            1000,
        ),
    ],
)
def test_audit_only_precedes_risk_reducing_baseline(
    disposition: ConsumptionDispositionV1,
    reason: TreatmentReasonV1,
    closed: ClosedReasonV1,
    current: int,
    baseline: int,
) -> None:
    """验证取消/期限/完整性优先于 B<=C，且不产生新的 reducer action。

    Args:
        disposition: audit-only 消费处置。
        reason: 预期 treatment reason。
        closed: 预期 closed reason。
        current: 当前数量 C。
        baseline: 基线目标 B。
    Returns:
        无。
    Raises:
        AssertionError: 取消/完整性结果未保持 C 或优先级错误。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    evidence = _evidence(
        identity,
        disposition=disposition,
        assessment_present=False,
        failure_code="AUDIT_ONLY_CLOSED",
    )
    result = reduce_treatment_line_v1(
        identity,
        _eligible_line(identity, current, baseline),
        _eligible_authority(),
        _policy(),
        evidence,
    )
    assert result.treated_target_quantity == 1000
    assert result.treatment_reason is reason
    assert result.closed_reason is closed
    assert result.fallback_marker is None


def test_evidence_presence_rules_for_q0_a1_a2_and_ineligible() -> None:
    """验证 Q0/INELIGIBLE 无证据而 eligible A1/A2 必须有证据。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: reducer 未拒绝非法证据存在性。
    """
    q0 = _identity(TreatmentArmCodeV1.Q0)
    q0_evidence = _evidence(_identity(TreatmentArmCodeV1.A1))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(q0, _eligible_line(q0, 1000, 1000), _eligible_authority(), _policy(), q0_evidence)

    a1 = _identity(TreatmentArmCodeV1.A1)
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(a1, _eligible_line(a1, 1000, 1000), _eligible_authority(), _policy(), None)

    ineligible = _identity(TreatmentArmCodeV1.A2)
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(
            ineligible,
            _ineligible_line(ineligible),
            _ineligible_authority(),
            _policy(),
            _evidence(ineligible),
        )


def test_evidence_rejects_present_as_mismatch_in_both_directions() -> None:
    """验证 present 与完整 AS 缺失/多余两个方向均拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一方向未被构造期矩阵拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    valid = _evidence(identity)
    with pytest.raises(ValueError):
        replace(valid, assessment_present=False)
    with pytest.raises(ValueError):
        replace(valid, assessment=None)

    no_as = _evidence(
        identity,
        evidence_state=EvidenceStateV1.NO_USABLE_RESULT,
        assessment_present=False,
        failure_code="NO_RESULT",
    )
    with pytest.raises(ValueError):
        replace(no_as, assessment_present=True, assessment=_assessment())


@pytest.mark.parametrize(
    ("state", "decision"),
    [
        (EvidenceStateV1.VALIDATED, AssessmentDecisionV1.ABSTAIN),
        (EvidenceStateV1.ABSTAINED, AssessmentDecisionV1.SUPPORT),
        (EvidenceStateV1.OUTPUT_REJECTED, AssessmentDecisionV1.SUPPORT),
        (EvidenceStateV1.NO_USABLE_RESULT, AssessmentDecisionV1.SUPPORT),
    ],
)
def test_evidence_rejects_invalid_as_state_and_decision(
    state: EvidenceStateV1,
    decision: AssessmentDecisionV1,
) -> None:
    """验证 VALIDATED/ABSTAINED 决定约束及 OUTPUT/NO_USABLE 不得带 AS。

    Args:
        state: 参数化证据状态。
        decision: 参数化 assessment 决定。
    Returns:
        无。
    Raises:
        AssertionError: 非法 AS/state 组合未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    if state in (EvidenceStateV1.OUTPUT_REJECTED, EvidenceStateV1.NO_USABLE_RESULT):
        failure_code = "UNUSABLE"
        evidence = _evidence(
            identity,
            evidence_state=state,
            assessment_present=False,
            failure_code=failure_code,
        )
        assert evidence.failure_code == failure_code
        with pytest.raises(ValueError) as exc_info:
            replace(
                evidence,
                assessment_present=True,
                assessment=_assessment(decision),
            )
        assert str(exc_info.value) == "只有 USABLE+VALIDATED/ABSTAINED 可以携带 AS"
    else:
        with pytest.raises(ValueError):
            _evidence(identity, evidence_state=state, decision=decision)


@pytest.mark.parametrize(
    ("disposition", "failure_code"),
    [
        (ConsumptionDispositionV1.AUDIT_ONLY_CANCELLED, "CANCELLED"),
        (ConsumptionDispositionV1.AUDIT_ONLY_DEADLINE, "DEADLINE_EXCEEDED"),
        (ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY, "INTEGRITY_QUARANTINED"),
    ],
)
def test_audit_only_rejects_attached_assessment(
    disposition: ConsumptionDispositionV1,
    failure_code: str,
) -> None:
    """验证任 audit-only 处置都不能消费完整 AS。

    Args:
        disposition: 参数化 audit-only 消费处置。
        failure_code: 该处置原本合法的非空失败码。
    Returns:
        无。
    Raises:
        AssertionError: audit-only AS 未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    evidence = _evidence(
        identity,
        disposition=disposition,
        assessment_present=False,
        failure_code=failure_code,
    )
    assert evidence.assessment_present is False
    assert evidence.assessment is None
    assert evidence.failure_code == failure_code
    with pytest.raises(ValueError) as exc_info:
        replace(
            evidence,
            assessment_present=True,
            assessment=_assessment(),
        )
    assert str(exc_info.value) == "只有 USABLE+VALIDATED/ABSTAINED 可以携带 AS"


def test_evidence_requires_failure_for_no_as_and_forbids_for_clean_as() -> None:
    """验证 NO_AS/audit-only 必须失败码，clean AS 必须无失败码。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 失败码矩阵未严格执行。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    no_as = _evidence(
        identity,
        evidence_state=EvidenceStateV1.OUTPUT_REJECTED,
        assessment_present=False,
        failure_code="OUTPUT_INVALID",
    )
    with pytest.raises(ValueError):
        replace(no_as, failure_code=None)

    clean = _evidence(identity)
    with pytest.raises(ValueError):
        replace(clean, failure_code="UNEXPECTED_FAILURE")

    audit = _evidence(
        identity,
        disposition=ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY,
        assessment_present=False,
        failure_code="INTEGRITY_FAIL",
    )
    with pytest.raises(ValueError):
        replace(audit, failure_code=None)


def test_assessment_ref_is_required_in_both_as_and_no_as_branches() -> None:
    """验证 AS 与 NO_AS 均必须保留非空合法 assessment_ref_sha256。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 缺失或非法摘要未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    with pytest.raises(ValueError):
        _evidence(identity, assessment_ref_sha256="")
    with pytest.raises(ValueError):
        _evidence(identity, assessment_ref_sha256="A" * 64)
    no_as = _evidence(
        identity,
        evidence_state=EvidenceStateV1.NO_USABLE_RESULT,
        assessment_present=False,
        failure_code="NO_RESULT",
    )
    assert len(no_as.assessment_ref_sha256) == 64


@pytest.mark.parametrize(
    ("state", "version"),
    [(AssessmentStateV1.DRAFT, 1), (AssessmentStateV1.SEALED, 2)],
)
def test_assessment_requires_sealed_version_one(state: AssessmentStateV1, version: int) -> None:
    """验证 treatment 只接受 SEALED 且版本为 1 的 AS。

    Args:
        state: 参数化 assessment 状态。
        version: 参数化 assessment 版本。
    Returns:
        无。
    Raises:
        AssertionError: DRAFT 或非 1 版本未被拒绝。
    """
    with pytest.raises(ValueError):
        _assessment(version=version, state=state)


def test_cross_scope_and_arm_echoes_are_rejected() -> None:
    """验证 tenant/experiment/batch/unit/当前臂跨行拼接均拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 至少一个跨行回显未被否决。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    allocation = _eligible_line(identity, 1000, 1000)
    eligibility = _eligible_authority()
    policy = _policy()
    evidence = _evidence(identity)

    cross_tenant = replace(identity, tenant_id=UUID(int=999))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(cross_tenant, allocation, eligibility, policy, evidence)

    cross_experiment = replace(identity, experiment=_experiment(UUID(int=998)))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(cross_experiment, allocation, eligibility, policy, evidence)

    cross_batch = replace(identity, decision_batch=_decision_batch(UUID(int=997)))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(cross_batch, allocation, eligibility, policy, evidence)

    cross_unit = replace(identity, unit=_unit(UUID(int=996)))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(cross_unit, allocation, eligibility, policy, evidence)

    cross_arm_identity = replace(identity, arm=ArmIdentityV1(UUID(int=995), TreatmentArmCodeV1.A1))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(cross_arm_identity, allocation, eligibility, policy, evidence)

    wrong_scope_evidence = replace(
        evidence,
        scope=EvidenceScopeV1(
            UUID(int=994),
            identity.experiment,
            identity.decision_batch,
            identity.unit,
        ),
    )
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(identity, allocation, eligibility, policy, wrong_scope_evidence)


def test_cross_security_ordinal_and_qp_are_rejected() -> None:
    """验证 security、baseline ordinal 与 QP 拼接均拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 至少一个回显不对齐未拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    eligibility = _eligible_authority()
    policy = _policy()
    evidence = _evidence(identity)

    wrong_security = _eligible_line(
        replace(identity, unit=_unit(security_id=UUID(int=993))),
        1000,
        1000,
    )
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(identity, wrong_security, eligibility, policy, evidence)

    wrong_ordinal = _eligible_line(replace(identity, baseline_line=BaselineLineIdentityV1(4, _h(8))), 1000, 1000)
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(identity, wrong_ordinal, eligibility, policy, evidence)

    wrong_policy = _policy(snapshot=_policy_snapshot(UUID(int=992)))
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(identity, _eligible_line(identity, 1000, 1000), eligibility, wrong_policy, evidence)


def test_eligibility_branch_must_match_allocation_input() -> None:
    """验证资格结果与 AllocationLine eligible/ineligible 分支必须一致。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 资格分支错配未被拒绝。
    """
    eligible_identity = _identity(TreatmentArmCodeV1.Q0)
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(
            eligible_identity,
            _eligible_line(eligible_identity, 1000, 1000),
            _ineligible_authority(),
            _policy(),
            None,
        )

    ineligible_identity = _identity(TreatmentArmCodeV1.Q0)
    with pytest.raises(ValueError):
        reduce_treatment_line_v1(
            ineligible_identity,
            _ineligible_line(ineligible_identity),
            _eligible_authority(),
            _policy(),
            None,
        )


def test_binding_requires_distinct_a1_a2_arms() -> None:
    """验证 A1/A2 binding 不得复用同一 arm_id。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 重复臂 ID 未被拒绝。
    """
    with pytest.raises(ValueError):
        UnitPrimaryTreatmentBindingV1(
            ArmIdentityV1(A1_ARM, TreatmentArmCodeV1.A1),
            ArmIdentityV1(A1_ARM, TreatmentArmCodeV1.A2),
            BINDING,
            _h(41),
        )


def test_strict_integer_bool_uuid_hash_and_text_shapes() -> None:
    """验证 bool/int、零 UUID、摘要、原因、失败码与 bool present 严格拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一严格形状负例未被拒绝。
    """
    with pytest.raises(TypeError):
        AssessmentExecutionIdentityV1(UUID(int=1), cast(int, True), _h(43))
    with pytest.raises(TypeError):
        BaselineLineIdentityV1(cast(int, True), _h(8))
    with pytest.raises(ValueError):
        BaselineLineIdentityV1(-1, _h(8))
    with pytest.raises(ValueError):
        ArmIdentityV1(UUID(int=0), TreatmentArmCodeV1.A1)
    with pytest.raises(ValueError):
        PolicySnapshotIdentityV1(POLICY, 1, "A" * 64)
    with pytest.raises(TypeError):
        ArmIdentityV1(A1_ARM, cast(TreatmentArmCodeV1, "A1"))
    with pytest.raises(TypeError):
        TreatmentPolicyV1(_policy_snapshot(), cast(int, True), TreatmentRoundingV1.TOWARD_ZERO)
    with pytest.raises(ValueError):
        TreatmentPolicyV1(_policy_snapshot(), -1, TreatmentRoundingV1.TOWARD_ZERO)
    with pytest.raises(ValueError):
        TreatmentPolicyV1(_policy_snapshot(), 1_000_001, TreatmentRoundingV1.TOWARD_ZERO)
    with pytest.raises(TypeError):
        TreatmentPolicyV1(_policy_snapshot(), 1, cast(TreatmentRoundingV1, "TOWARD_ZERO"))
    with pytest.raises(ValueError):
        TreatmentEligibilityV1(
            EligibilityResultV1.INELIGIBLE,
            "",
            1,
            _h(20),
            _h(21),
            ELIGIBILITY_RECEIPT,
            1,
            _h(22),
        )
    with pytest.raises(ValueError):
        TreatmentEligibilityV1(
            EligibilityResultV1.INELIGIBLE,
            "X" * 49,
            1,
            _h(20),
            _h(21),
            ELIGIBILITY_RECEIPT,
            1,
            _h(22),
        )
    with pytest.raises(ValueError):
        TreatmentEligibilityV1(
            EligibilityResultV1.ELIGIBLE,
            "UNEXPECTED",
            1,
            _h(20),
            _h(21),
            ELIGIBILITY_RECEIPT,
            1,
            _h(22),
        )
    identity = _identity(TreatmentArmCodeV1.A1)
    valid = _evidence(identity)
    with pytest.raises(TypeError):
        replace(valid, assessment_present=cast(bool, 1))
    with pytest.raises(ValueError):
        replace(valid, failure_code="")
    with pytest.raises(ValueError):
        replace(valid, failure_code="X" * 65)


@pytest.mark.parametrize(
    ("result", "reason", "treatment_reason"),
    [
        (EligibilityResultV1.ELIGIBLE, None, TreatmentReasonV1.BASELINE),
        (EligibilityResultV1.INELIGIBLE, "NOT_IN_UNIVERSE", TreatmentReasonV1.INELIGIBLE),
    ],
)
@pytest.mark.parametrize("policy_version", [0, -1, -(2**63), 2**63 - 1])
def test_eligibility_policy_version_accepts_full_bigint_range(
    result: EligibilityResultV1,
    reason: str | None,
    treatment_reason: TreatmentReasonV1,
    policy_version: int,
) -> None:
    """验证两支资格均接受并原样回显完整有符号 bigint policy 版本。

    Args:
        result: 参数化资格分支。
        reason: 参数化不合格原因。
        treatment_reason: 该分支预期的 treatment 原因。
        policy_version: 参数化 policy 版本。
    Returns:
        无。
    Raises:
        AssertionError: 合法版本被拒绝或未被纯计算原样回显。
    """
    authority = _eligible_authority() if result is EligibilityResultV1.ELIGIBLE else _ineligible_authority()
    eligibility = replace(authority, eligibility_policy_version=policy_version)
    identity = _identity(TreatmentArmCodeV1.Q0)
    allocation = (
        _eligible_line(identity, 1000, 700) if result is EligibilityResultV1.ELIGIBLE else _ineligible_line(identity)
    )
    reduced = reduce_treatment_line_v1(identity, allocation, eligibility, _policy(), None)
    assert reduced.eligibility is eligibility
    assert reduced.eligibility.eligibility_policy_version == policy_version
    assert reduced.treatment_reason is treatment_reason
    assert reason == eligibility.ineligible_reason


@pytest.mark.parametrize("policy_version", [-(2**63) - 1, 2**63])
def test_eligibility_policy_version_rejects_values_outside_bigint(policy_version: int) -> None:
    """验证 policy 版本超出有符号 bigint 两端时精确拒绝。

    Args:
        policy_version: 参数化越界版本。
    Returns:
        无。
    Raises:
        AssertionError: 越界版本未被 ``ValueError`` 拒绝。
    """
    with pytest.raises(ValueError):
        replace(_eligible_authority(), eligibility_policy_version=policy_version)


@pytest.mark.parametrize("policy_version", [cast(int, True), cast(int, 0.0)])
def test_eligibility_policy_version_rejects_bool_and_float(policy_version: int) -> None:
    """验证 policy 版本不接受 bool 或 float。

    Args:
        policy_version: 参数化非严格整数。
    Returns:
        无。
    Raises:
        AssertionError: 非严格整数未被 ``TypeError`` 拒绝。
    """
    with pytest.raises(TypeError):
        replace(_eligible_authority(), eligibility_policy_version=policy_version)


@pytest.mark.parametrize(
    ("result", "reason", "treatment_reason"),
    [
        (EligibilityResultV1.ELIGIBLE, None, TreatmentReasonV1.BASELINE),
        (EligibilityResultV1.INELIGIBLE, "NOT_IN_UNIVERSE", TreatmentReasonV1.INELIGIBLE),
    ],
)
def test_eligibility_receipt_version_one_is_accepted_and_echoed(
    result: EligibilityResultV1,
    reason: str | None,
    treatment_reason: TreatmentReasonV1,
) -> None:
    """验证两支资格均接受并原样回显 receipt 版本 1。

    Args:
        result: 参数化资格分支。
        reason: 参数化不合格原因。
        treatment_reason: 该分支预期的 treatment 原因。
    Returns:
        无。
    Raises:
        AssertionError: receipt 版本 1 被拒绝或未被纯计算原样回显。
    """
    authority = _eligible_authority() if result is EligibilityResultV1.ELIGIBLE else _ineligible_authority()
    eligibility = replace(authority, eligibility_receipt_version=1)
    identity = _identity(TreatmentArmCodeV1.Q0)
    allocation = (
        _eligible_line(identity, 1000, 700) if result is EligibilityResultV1.ELIGIBLE else _ineligible_line(identity)
    )
    reduced = reduce_treatment_line_v1(identity, allocation, eligibility, _policy(), None)
    assert reduced.eligibility is eligibility
    assert reduced.eligibility.eligibility_receipt_version == 1
    assert reduced.treatment_reason is treatment_reason
    assert reason == eligibility.ineligible_reason


@pytest.mark.parametrize("receipt_version", [0, 2, -1])
def test_eligibility_receipt_version_rejects_values_other_than_one(receipt_version: int) -> None:
    """验证 receipt 版本 0、2 与 -1 精确拒绝。

    Args:
        receipt_version: 参数化非 1 整数。
    Returns:
        无。
    Raises:
        AssertionError: 非 1 整数未被 ``ValueError`` 拒绝。
    """
    with pytest.raises(ValueError):
        replace(_eligible_authority(), eligibility_receipt_version=receipt_version)


def test_eligibility_receipt_version_rejects_bool() -> None:
    """验证 receipt 版本拒绝 bool。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: bool 未被 ``TypeError`` 拒绝。
    """
    with pytest.raises(TypeError):
        replace(_eligible_authority(), eligibility_receipt_version=cast(int, True))


def test_result_dto_rejects_inconsistent_branch_combinations() -> None:
    """验证结果 DTO 拒绝手工构造的非法 INELIGIBLE/FALLBACK/CAP 组合。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 结果分支不变量未执行。
    """
    ineligible_identity = _identity(TreatmentArmCodeV1.Q0)
    ineligible = reduce_treatment_line_v1(
        ineligible_identity,
        _ineligible_line(ineligible_identity),
        _ineligible_authority(),
        _policy(),
        None,
    )
    with pytest.raises(ValueError):
        replace(ineligible, treated_target_quantity=999)
    with pytest.raises(ValueError):
        replace(ineligible, treatment_reason=TreatmentReasonV1.BASELINE)

    identity = _identity(TreatmentArmCodeV1.A2)
    evidence = _evidence(
        identity,
        evidence_state=EvidenceStateV1.NO_USABLE_RESULT,
        assessment_present=False,
        failure_code="NO_RESULT",
    )
    fallback = reduce_treatment_line_v1(
        identity,
        _eligible_line(identity, 1000, 1700),
        _eligible_authority(),
        _policy(),
        evidence,
    )
    with pytest.raises(ValueError):
        replace(fallback, fallback_marker="ABSTAINED")
    with pytest.raises(ValueError):
        replace(fallback, treated_target_quantity=1000)

    caution_identity = _identity(TreatmentArmCodeV1.A2)
    cap = reduce_treatment_line_v1(
        caution_identity,
        _eligible_line(caution_identity, 1000, 2000),
        _eligible_authority(),
        _policy(),
        _evidence(caution_identity, decision=AssessmentDecisionV1.CAUTION),
    )
    with pytest.raises(ValueError):
        replace(cap, treated_target_quantity=2100)


def test_cap_dto_requires_exact_formula_from_original_lot() -> None:
    """验证 CAP 公开 DTO 只接受原始整手行推导出的精确 target。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 正确 target 未保留或区间内的错误 target 未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A2)
    allocation = _eligible_line(identity, 1000, 2000, lot_size=100)
    result = reduce_treatment_line_v1(
        identity,
        allocation,
        _eligible_authority(),
        _policy(caution_cap_ppm=333_333),
        _evidence(identity, decision=AssessmentDecisionV1.CAUTION),
    )
    assert isinstance(allocation.input, EligibleAllocationInput)
    assert allocation.input.terms.lot_size == 100
    _assert_result_matches(result, allocation, (1300, TreatmentReasonV1.CAP, None, None))
    for forged_target in (1500, 1800):
        with pytest.raises(ValueError):
            replace(result, treated_target_quantity=forged_target)


def test_cap_dto_reads_lot_from_retained_allocation_line() -> None:
    """验证非 100 手时 CAP 使用 AllocationLine 的 lot，而非外部回显。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 原始 lot 未参与计算或伪造 target 未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A2)
    allocation = _eligible_line(identity, 1000, 2000, lot_size=250)
    result = reduce_treatment_line_v1(
        identity,
        allocation,
        _eligible_authority(),
        _policy(caution_cap_ppm=333_333),
        _evidence(identity, decision=AssessmentDecisionV1.CAUTION),
    )
    assert isinstance(allocation.input, EligibleAllocationInput)
    assert allocation.input.terms.lot_size == 250
    _assert_result_matches(result, allocation, (1250, TreatmentReasonV1.CAP, None, None))
    with pytest.raises(ValueError):
        replace(result, treated_target_quantity=1300)


@pytest.mark.parametrize(
    ("disposition", "reason", "closed"),
    [
        (
            ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY,
            TreatmentReasonV1.FAILED_CLOSED,
            ClosedReasonV1.INTEGRITY_QUARANTINED,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_CANCELLED,
            TreatmentReasonV1.CANCELLED,
            ClosedReasonV1.CANCEL_REQUESTED,
        ),
        (
            ConsumptionDispositionV1.AUDIT_ONLY_DEADLINE,
            TreatmentReasonV1.CANCELLED,
            ClosedReasonV1.DEADLINE_EXCEEDED,
        ),
    ],
)
def test_audit_only_dto_rejects_fallback_risk_and_baseline_forgeries(
    disposition: ConsumptionDispositionV1,
    reason: TreatmentReasonV1,
    closed: ClosedReasonV1,
) -> None:
    """验证 audit-only 结果不能被改写为普通 reducer 结果。

    Args:
        disposition: audit-only 消费处置。
        reason: 该处置对应的唯一 reason。
        closed: 该处置对应的唯一关闭原因。
    Returns:
        无。
    Raises:
        AssertionError: 合法 audit-only 四元组未保留或任一伪造未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.A1)
    forged_cases: tuple[tuple[int, TreatmentReasonV1, str | None, ClosedReasonV1 | None], ...] = (
        (1700, TreatmentReasonV1.FALLBACK, EvidenceStateV1.ABSTAINED.value, None),
        (700, TreatmentReasonV1.RISK_REDUCING, None, None),
        (1000, TreatmentReasonV1.BASELINE, None, None),
    )
    for baseline, forged_reason, forged_marker, forged_closed in forged_cases:
        allocation = _eligible_line(identity, 1000, baseline)
        evidence = _evidence(
            identity,
            evidence_state=EvidenceStateV1.ABSTAINED,
            disposition=disposition,
            assessment_present=False,
            failure_code="AUDIT_ONLY_CLOSED",
        )
        result = reduce_treatment_line_v1(identity, allocation, _eligible_authority(), _policy(), evidence)
        _assert_result_matches(result, allocation, (1000, reason, None, closed))
        with pytest.raises(ValueError):
            replace(
                result,
                treated_target_quantity=baseline,
                treatment_reason=forged_reason,
                fallback_marker=forged_marker,
                closed_reason=forged_closed,
            )


def test_q0_below_current_dto_rejects_risk_reducing_forgery() -> None:
    """验证 Q0 的 B<C 基线结果不能被伪造成 RISK_REDUCING。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: Q0 基线结果未保留或伪造 reason 未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.Q0)
    allocation = _eligible_line(identity, 1000, 700)
    result = reduce_treatment_line_v1(identity, allocation, _eligible_authority(), _policy(), None)
    _assert_result_matches(result, allocation, (700, TreatmentReasonV1.BASELINE, None, None))
    with pytest.raises(ValueError):
        replace(result, treatment_reason=TreatmentReasonV1.RISK_REDUCING)


def test_ineligible_dto_rejects_forged_quantity_echoes() -> None:
    """验证 INELIGIBLE 的 C/B 不能脱离原始 allocation line 改写。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 合法 INELIGIBLE 结果未保留或任一数量回显伪造未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.Q0)
    allocation = _ineligible_line(identity, current=1000)
    result = reduce_treatment_line_v1(
        identity,
        allocation,
        _ineligible_authority(),
        _policy(),
        None,
    )
    _assert_result_matches(
        result, allocation, (1000, TreatmentReasonV1.INELIGIBLE, None, ClosedReasonV1.UNIT_INELIGIBLE)
    )
    with pytest.raises(ValueError):
        replace(result, baseline_target_quantity=1200)
    with pytest.raises(ValueError):
        replace(result, current_quantity=900, baseline_target_quantity=900, treated_target_quantity=900)


def test_normal_matrix_remains_valid_with_complete_input_echo() -> None:
    """验证收紧后的公开 DTO 继续接受全部正常结果分支。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 正常分支被误拒或四元组与合同矩阵不一致。
    """
    q0 = _identity(TreatmentArmCodeV1.Q0)
    for baseline in (700, 1000, 1300):
        allocation = _eligible_line(q0, 1000, baseline)
        result = reduce_treatment_line_v1(q0, allocation, _eligible_authority(), _policy(), None)
        _assert_result_matches(result, allocation, (baseline, TreatmentReasonV1.BASELINE, None, None))

    for code in TreatmentArmCodeV1:
        identity = _identity(code)
        allocation = _ineligible_line(identity, current=1000)
        result = reduce_treatment_line_v1(identity, allocation, _ineligible_authority(), _policy(), None)
        _assert_result_matches(
            result,
            allocation,
            (1000, TreatmentReasonV1.INELIGIBLE, None, ClosedReasonV1.UNIT_INELIGIBLE),
        )

    a1 = _identity(TreatmentArmCodeV1.A1)
    audit_cases: tuple[tuple[ConsumptionDispositionV1, TreatmentReasonV1, ClosedReasonV1], ...] = (
        (
            ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY,
            TreatmentReasonV1.FAILED_CLOSED,
            ClosedReasonV1.INTEGRITY_QUARANTINED,
        ),
        (ConsumptionDispositionV1.AUDIT_ONLY_CANCELLED, TreatmentReasonV1.CANCELLED, ClosedReasonV1.CANCEL_REQUESTED),
        (ConsumptionDispositionV1.AUDIT_ONLY_DEADLINE, TreatmentReasonV1.CANCELLED, ClosedReasonV1.DEADLINE_EXCEEDED),
    )
    for disposition, reason, closed in audit_cases:
        allocation = _eligible_line(a1, 1000, 1700)
        evidence = _evidence(
            a1,
            disposition=disposition,
            assessment_present=False,
            failure_code="AUDIT_ONLY_CLOSED",
        )
        result = reduce_treatment_line_v1(a1, allocation, _eligible_authority(), _policy(), evidence)
        _assert_result_matches(result, allocation, (1000, reason, None, closed))

    for evidence_state in (
        EvidenceStateV1.ABSTAINED,
        EvidenceStateV1.OUTPUT_REJECTED,
        EvidenceStateV1.NO_USABLE_RESULT,
    ):
        present = evidence_state is EvidenceStateV1.ABSTAINED
        allocation = _eligible_line(a1, 1000, 1700)
        evidence = _evidence(
            a1,
            evidence_state=evidence_state,
            decision=AssessmentDecisionV1.ABSTAIN if present else AssessmentDecisionV1.SUPPORT,
            assessment_present=present,
            failure_code=None if present else "NO_USABLE_RESULT",
        )
        result = reduce_treatment_line_v1(a1, allocation, _eligible_authority(), _policy(), evidence)
        _assert_result_matches(result, allocation, (1700, TreatmentReasonV1.FALLBACK, evidence_state.value, None))

    validated_cases: tuple[tuple[TreatmentArmCodeV1, AssessmentDecisionV1, int, int, int, TreatmentReasonV1], ...] = (
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.SUPPORT, 1000, 700, 700, TreatmentReasonV1.RISK_REDUCING),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.CAUTION, 1000, 700, 700, TreatmentReasonV1.RISK_REDUCING),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.REJECT, 1000, 700, 700, TreatmentReasonV1.RISK_REDUCING),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.SUPPORT, 1000, 1000, 1000, TreatmentReasonV1.BASELINE),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.REJECT, 1000, 1000, 1000, TreatmentReasonV1.BASELINE),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.SUPPORT, 1000, 2000, 2000, TreatmentReasonV1.BASELINE),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.CAUTION, 1000, 2000, 2000, TreatmentReasonV1.BASELINE),
        (TreatmentArmCodeV1.A1, AssessmentDecisionV1.REJECT, 1000, 2000, 1000, TreatmentReasonV1.VETO),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.SUPPORT, 1000, 2000, 2000, TreatmentReasonV1.BASELINE),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.CAUTION, 1000, 2000, 1300, TreatmentReasonV1.CAP),
        (TreatmentArmCodeV1.A2, AssessmentDecisionV1.CAUTION, 1000, 700, 700, TreatmentReasonV1.RISK_REDUCING),
    )
    for code, decision, current, baseline, expected_target, expected_reason in validated_cases:
        identity = _identity(code)
        allocation = _eligible_line(identity, current, baseline)
        result = reduce_treatment_line_v1(
            identity,
            allocation,
            _eligible_authority(),
            _policy(),
            _evidence(identity, decision=decision),
        )
        _assert_result_matches(result, allocation, (expected_target, expected_reason, None, None))


def test_wrong_top_level_types_are_rejected() -> None:
    """验证 reducer 对顶层错误类型在进入计算前失败。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误顶层类型未被拒绝。
    """
    identity = _identity(TreatmentArmCodeV1.Q0)
    allocation = _eligible_line(identity, 1000, 1000)
    eligibility = _eligible_authority()
    policy = _policy()
    with pytest.raises(TypeError):
        reduce_treatment_line_v1(cast(TreatmentBaselineIdentityV1, "bad"), allocation, eligibility, policy, None)
    with pytest.raises(TypeError):
        reduce_treatment_line_v1(identity, cast(AllocationLine, "bad"), eligibility, policy, None)
    with pytest.raises(TypeError):
        reduce_treatment_line_v1(identity, allocation, cast(TreatmentEligibilityV1, "bad"), policy, None)
    with pytest.raises(TypeError):
        reduce_treatment_line_v1(identity, allocation, eligibility, cast(TreatmentPolicyV1, "bad"), None)
    with pytest.raises(TypeError):
        reduce_treatment_line_v1(
            identity,
            allocation,
            eligibility,
            policy,
            cast(TreatmentEvidenceV1, "bad"),
        )
