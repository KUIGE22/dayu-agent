"""TreatmentLineV1 的单行合成计算，不证明声明来源或授予生产权限。

所有数量均为独立抽象原子整数；本模块不访问外部系统，不创建持久身份。
验证固定按形状、身份、来源矩阵、算术、结果复算顺序进行。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Never, Self, TypeAlias
from uuid import UUID

from dayu.investment.domain.agent_assessment import (
    AgentAssessmentV1,
    AssessmentDecisionV1,
    AssessmentParseError,
    CitationV1,
    ClaimV1,
    ParsedAgentAssessmentV1,
)

MAX_QUANTITY = 10**38 - 1
PPM_DENOMINATOR = 1_000_000
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class TreatmentCalculationCode(str, Enum):
    """合成 API 的固定首错类别。"""

    INPUT_INVALID = "INPUT_INVALID"
    IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
    SOURCE_MATRIX_INVALID = "SOURCE_MATRIX_INVALID"
    ARITHMETIC_INVALID = "ARITHMETIC_INVALID"
    RESULT_INVALID = "RESULT_INVALID"


class TreatmentCalculationError(ValueError):
    """仅保存固定 code，不保存原始源或内部异常。"""

    def __init__(self, code: TreatmentCalculationCode) -> None:
        """初始化固定异常。参数：code 类别。返回：无。异常：无。"""
        super().__init__(code.value)
        self.code = code


class SyntheticArmCodeV1(str, Enum):
    """三臂声明。"""

    Q0 = "Q0"
    A1 = "A1"
    A2 = "A2"


class SyntheticEligibilityV1(str, Enum):
    """资格声明。"""

    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"


class SyntheticEvidenceStateV1(str, Enum):
    """证据结果状态。"""

    VALIDATED = "VALIDATED"
    ABSTAINED = "ABSTAINED"
    OUTPUT_REJECTED = "OUTPUT_REJECTED"
    NO_USABLE_RESULT = "NO_USABLE_RESULT"


class SyntheticConsumptionV1(str, Enum):
    """证据消费范围。"""

    USABLE = "USABLE"
    AUDIT_ONLY_CANCELLED = "AUDIT_ONLY_CANCELLED"
    AUDIT_ONLY_DEADLINE = "AUDIT_ONLY_DEADLINE"
    AUDIT_ONLY_INTEGRITY = "AUDIT_ONLY_INTEGRITY"


class SyntheticAssessmentStateV1(str, Enum):
    """AS 的局部封存声明；不构成真实 seal。"""

    SEALED = "SEALED"


class TreatmentReasonV1(str, Enum):
    """有限采纳的计算原因。"""

    BASELINE = "BASELINE"
    VETO = "VETO"
    CAP = "CAP"
    FALLBACK = "FALLBACK"
    CANCELLED = "CANCELLED"
    FAILED_CLOSED = "FAILED_CLOSED"
    RISK_REDUCING = "RISK_REDUCING"
    INELIGIBLE = "INELIGIBLE"


class TreatmentDispositionV1(str, Enum):
    """纯结果分类；ACTIONABLE 也不是订单许可。"""

    ACTIONABLE = "ACTIONABLE"
    FALLBACK = "FALLBACK"
    CANCELLED = "CANCELLED"
    FAILED_CLOSED = "FAILED_CLOSED"
    INELIGIBLE = "INELIGIBLE"


def _require(valid: bool, code: TreatmentCalculationCode) -> None:
    """拒绝条件。参数：valid、固定 code。返回：无。异常：TreatmentCalculationError。"""
    if not valid:
        raise TreatmentCalculationError(code)


class _MissingV1(Enum):
    """仅供调用形状检查的缺参哨兵，不进入实例。"""

    VALUE = "MISSING"


_MISSING = _MissingV1.VALUE


@dataclass(frozen=True, slots=True)
class _SyntheticValue:
    """叶声明共享结构复验；不保存动态数据。"""

    def __post_init__(self) -> None:
        """检查本地结构。参数：self。返回：无。异常：TreatmentCalculationError。"""
        _shape(self)


_ConstructorArgument: TypeAlias = _SyntheticValue | ParsedAgentAssessmentV1 | UUID | int | str | None


def _constructor_shape(positional_count: int, keyword_present: tuple[bool, ...]) -> bool:
    """检查每个字段恰好由位置或具名参数提供一次。参数：位置数、具名存在性。返回：完整且无重复。异常：无。"""
    return positional_count <= len(keyword_present) and all(
        (index < positional_count) != supplied for index, supplied in enumerate(keyword_present)
    )


@dataclass(frozen=True, slots=True)
class SyntheticRefV1(_SyntheticValue):
    """不透明的 id/version/hash 声明。"""

    identifier: UUID
    version: int
    sha256: str

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        identifier: UUID | _MissingV1 = _MISSING,
        version: int | _MissingV1 = _MISSING,
        sha256: str | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    identifier is not _MISSING,
                    version is not _MISSING,
                    sha256 is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticRefV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticUnitIdentityV1(_SyntheticValue):
    """完整 T/E/D/U 声明。"""

    tenant_id: UUID
    experiment: SyntheticRefV1
    decision_batch: SyntheticRefV1
    unit: SyntheticRefV1
    candidate_id: UUID
    security_uuid: UUID

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        tenant_id: UUID | _MissingV1 = _MISSING,
        experiment: SyntheticRefV1 | _MissingV1 = _MISSING,
        decision_batch: SyntheticRefV1 | _MissingV1 = _MISSING,
        unit: SyntheticRefV1 | _MissingV1 = _MISSING,
        candidate_id: UUID | _MissingV1 = _MISSING,
        security_uuid: UUID | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    tenant_id is not _MISSING,
                    experiment is not _MISSING,
                    decision_batch is not _MISSING,
                    unit is not _MISSING,
                    candidate_id is not _MISSING,
                    security_uuid is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticUnitIdentityV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticArmV1(_SyntheticValue):
    """本地臂身份。"""

    arm_id: UUID
    arm_code: SyntheticArmCodeV1

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        arm_id: UUID | _MissingV1 = _MISSING,
        arm_code: SyntheticArmCodeV1 | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    arm_id is not _MISSING,
                    arm_code is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticArmV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticEligibilityReceiptV1(_SyntheticValue):
    """完整资格 result/receipt/policy/input 声明。"""

    result: SyntheticEligibilityV1
    ineligible_reason: str | None
    policy_version: int
    policy_sha256: str
    input_sha256: str
    receipt: SyntheticRefV1

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        result: SyntheticEligibilityV1 | _MissingV1 = _MISSING,
        ineligible_reason: str | None | _MissingV1 = _MISSING,
        policy_version: int | _MissingV1 = _MISSING,
        policy_sha256: str | _MissingV1 = _MISSING,
        input_sha256: str | _MissingV1 = _MISSING,
        receipt: SyntheticRefV1 | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    result is not _MISSING,
                    ineligible_reason is not _MISSING,
                    policy_version is not _MISSING,
                    policy_sha256 is not _MISSING,
                    input_sha256 is not _MISSING,
                    receipt is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticEligibilityReceiptV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticUnitAnchorV1(_SyntheticValue):
    """独立单元 EB/QP 和 canonical 声明。"""

    identity: SyntheticUnitIdentityV1
    evidence_bundle: SyntheticRefV1
    quant_policy: SyntheticRefV1
    horizon_id: str
    security_canonical_expected: str
    eligibility: SyntheticEligibilityReceiptV1

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        identity: SyntheticUnitIdentityV1 | _MissingV1 = _MISSING,
        evidence_bundle: SyntheticRefV1 | _MissingV1 = _MISSING,
        quant_policy: SyntheticRefV1 | _MissingV1 = _MISSING,
        horizon_id: str | _MissingV1 = _MISSING,
        security_canonical_expected: str | _MissingV1 = _MISSING,
        eligibility: SyntheticEligibilityReceiptV1 | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    identity is not _MISSING,
                    evidence_bundle is not _MISSING,
                    quant_policy is not _MISSING,
                    horizon_id is not _MISSING,
                    security_canonical_expected is not _MISSING,
                    eligibility is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticUnitAnchorV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticBaselineLineV1(_SyntheticValue):
    """仅数量相关的本臂 baseline projection。"""

    identity: SyntheticUnitIdentityV1
    arm: SyntheticArmV1
    portfolio: SyntheticRefV1
    baseline_allocation: SyntheticRefV1
    quant_policy: SyntheticRefV1
    line_ordinal: int
    line_sha256: str
    current_quantity: int
    baseline_target_quantity: int
    lot_size: int

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        identity: SyntheticUnitIdentityV1 | _MissingV1 = _MISSING,
        arm: SyntheticArmV1 | _MissingV1 = _MISSING,
        portfolio: SyntheticRefV1 | _MissingV1 = _MISSING,
        baseline_allocation: SyntheticRefV1 | _MissingV1 = _MISSING,
        quant_policy: SyntheticRefV1 | _MissingV1 = _MISSING,
        line_ordinal: int | _MissingV1 = _MISSING,
        line_sha256: str | _MissingV1 = _MISSING,
        current_quantity: int | _MissingV1 = _MISSING,
        baseline_target_quantity: int | _MissingV1 = _MISSING,
        lot_size: int | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    identity is not _MISSING,
                    arm is not _MISSING,
                    portfolio is not _MISSING,
                    baseline_allocation is not _MISSING,
                    quant_policy is not _MISSING,
                    line_ordinal is not _MISSING,
                    line_sha256 is not _MISSING,
                    current_quantity is not _MISSING,
                    baseline_target_quantity is not _MISSING,
                    lot_size is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticBaselineLineV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticPolicyV1(_SyntheticValue):
    """合成取整政策。"""

    quant_policy: SyntheticRefV1
    lot_rounding: str
    caution_cap_ppm: int

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        quant_policy: SyntheticRefV1 | _MissingV1 = _MISSING,
        lot_rounding: str | _MissingV1 = _MISSING,
        caution_cap_ppm: int | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    quant_policy is not _MISSING,
                    lot_rounding is not _MISSING,
                    caution_cap_ppm is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticPolicyV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticOwnSlotV1(_SyntheticValue):
    """当前臂的独立 slot 和本地前态。"""

    identity: SyntheticUnitIdentityV1
    arm: SyntheticArmV1
    decision_slot_id: UUID
    execution_window_id: UUID
    slot_sha256: str
    last_event_ordinal: int
    last_event_sha256: str
    projection_sha256: str
    row_version: int
    projection_state: str

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        identity: SyntheticUnitIdentityV1 | _MissingV1 = _MISSING,
        arm: SyntheticArmV1 | _MissingV1 = _MISSING,
        decision_slot_id: UUID | _MissingV1 = _MISSING,
        execution_window_id: UUID | _MissingV1 = _MISSING,
        slot_sha256: str | _MissingV1 = _MISSING,
        last_event_ordinal: int | _MissingV1 = _MISSING,
        last_event_sha256: str | _MissingV1 = _MISSING,
        projection_sha256: str | _MissingV1 = _MISSING,
        row_version: int | _MissingV1 = _MISSING,
        projection_state: str | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    identity is not _MISSING,
                    arm is not _MISSING,
                    decision_slot_id is not _MISSING,
                    execution_window_id is not _MISSING,
                    slot_sha256 is not _MISSING,
                    last_event_ordinal is not _MISSING,
                    last_event_sha256 is not _MISSING,
                    projection_sha256 is not _MISSING,
                    row_version is not _MISSING,
                    projection_state is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticOwnSlotV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticPrimaryBindingV1(_SyntheticValue):
    """双臂成员和独立 R/X/AS echo 声明。"""

    identity: SyntheticUnitIdentityV1
    evidence_bundle: SyntheticRefV1
    binding_id: UUID
    binding_sha256: str
    a1_arm: SyntheticArmV1
    a2_arm: SyntheticArmV1
    invocation: SyntheticRefV1
    evidence: SyntheticRefV1
    evidence_state: SyntheticEvidenceStateV1
    consumption_disposition: SyntheticConsumptionV1
    failure_code: str | None
    assessment_present: bool
    assessment_id: UUID | None
    assessment_version: int | None
    assessment_sha256: str | None
    assessment_state: SyntheticAssessmentStateV1 | None
    assessment_ref_sha256: str

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        identity: SyntheticUnitIdentityV1 | _MissingV1 = _MISSING,
        evidence_bundle: SyntheticRefV1 | _MissingV1 = _MISSING,
        binding_id: UUID | _MissingV1 = _MISSING,
        binding_sha256: str | _MissingV1 = _MISSING,
        a1_arm: SyntheticArmV1 | _MissingV1 = _MISSING,
        a2_arm: SyntheticArmV1 | _MissingV1 = _MISSING,
        invocation: SyntheticRefV1 | _MissingV1 = _MISSING,
        evidence: SyntheticRefV1 | _MissingV1 = _MISSING,
        evidence_state: SyntheticEvidenceStateV1 | _MissingV1 = _MISSING,
        consumption_disposition: SyntheticConsumptionV1 | _MissingV1 = _MISSING,
        failure_code: str | None | _MissingV1 = _MISSING,
        assessment_present: bool | _MissingV1 = _MISSING,
        assessment_id: UUID | None | _MissingV1 = _MISSING,
        assessment_version: int | None | _MissingV1 = _MISSING,
        assessment_sha256: str | None | _MissingV1 = _MISSING,
        assessment_state: SyntheticAssessmentStateV1 | None | _MissingV1 = _MISSING,
        assessment_ref_sha256: str | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    identity is not _MISSING,
                    evidence_bundle is not _MISSING,
                    binding_id is not _MISSING,
                    binding_sha256 is not _MISSING,
                    a1_arm is not _MISSING,
                    a2_arm is not _MISSING,
                    invocation is not _MISSING,
                    evidence is not _MISSING,
                    evidence_state is not _MISSING,
                    consumption_disposition is not _MISSING,
                    failure_code is not _MISSING,
                    assessment_present is not _MISSING,
                    assessment_id is not _MISSING,
                    assessment_version is not _MISSING,
                    assessment_sha256 is not _MISSING,
                    assessment_state is not _MISSING,
                    assessment_ref_sha256 is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticPrimaryBindingV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticAssessmentV1(_SyntheticValue):
    """独立证据快照和可选 AS/Parsed 自绑定声明。"""

    identity: SyntheticUnitIdentityV1
    evidence_bundle: SyntheticRefV1
    invocation: SyntheticRefV1
    evidence: SyntheticRefV1
    evidence_state: SyntheticEvidenceStateV1
    consumption_disposition: SyntheticConsumptionV1
    failure_code: str | None
    assessment_id: UUID | None
    assessment_version: int | None
    assessment_sha256: str | None
    assessment_state: SyntheticAssessmentStateV1 | None
    parsed: ParsedAgentAssessmentV1 | None

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        identity: SyntheticUnitIdentityV1 | _MissingV1 = _MISSING,
        evidence_bundle: SyntheticRefV1 | _MissingV1 = _MISSING,
        invocation: SyntheticRefV1 | _MissingV1 = _MISSING,
        evidence: SyntheticRefV1 | _MissingV1 = _MISSING,
        evidence_state: SyntheticEvidenceStateV1 | _MissingV1 = _MISSING,
        consumption_disposition: SyntheticConsumptionV1 | _MissingV1 = _MISSING,
        failure_code: str | None | _MissingV1 = _MISSING,
        assessment_id: UUID | None | _MissingV1 = _MISSING,
        assessment_version: int | None | _MissingV1 = _MISSING,
        assessment_sha256: str | None | _MissingV1 = _MISSING,
        assessment_state: SyntheticAssessmentStateV1 | None | _MissingV1 = _MISSING,
        parsed: ParsedAgentAssessmentV1 | None | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    identity is not _MISSING,
                    evidence_bundle is not _MISSING,
                    invocation is not _MISSING,
                    evidence is not _MISSING,
                    evidence_state is not _MISSING,
                    consumption_disposition is not _MISSING,
                    failure_code is not _MISSING,
                    assessment_id is not _MISSING,
                    assessment_version is not _MISSING,
                    assessment_sha256 is not _MISSING,
                    assessment_state is not _MISSING,
                    parsed is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticAssessmentV1, cls).__new__(cls)


@dataclass(frozen=True, slots=True)
class SyntheticTreatmentInputV1(_SyntheticValue):
    """单行聚合合成输入。"""

    anchor: SyntheticUnitAnchorV1
    baseline: SyntheticBaselineLineV1
    policy: SyntheticPolicyV1
    own_slot: SyntheticOwnSlotV1 | None
    primary_binding: SyntheticPrimaryBindingV1 | None
    assessment: SyntheticAssessmentV1 | None

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        anchor: SyntheticUnitAnchorV1 | _MissingV1 = _MISSING,
        baseline: SyntheticBaselineLineV1 | _MissingV1 = _MISSING,
        policy: SyntheticPolicyV1 | _MissingV1 = _MISSING,
        own_slot: SyntheticOwnSlotV1 | None | _MissingV1 = _MISSING,
        primary_binding: SyntheticPrimaryBindingV1 | None | _MissingV1 = _MISSING,
        assessment: SyntheticAssessmentV1 | None | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    anchor is not _MISSING,
                    baseline is not _MISSING,
                    policy is not _MISSING,
                    own_slot is not _MISSING,
                    primary_binding is not _MISSING,
                    assessment is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(SyntheticTreatmentInputV1, cls).__new__(cls)

    def __post_init__(self) -> None:
        """按固定阶段复验。参数：self。返回：无。异常：TreatmentCalculationError。"""
        _validate_source(self)


@dataclass(frozen=True, slots=True)
class TreatmentLineCalculationV1(_SyntheticValue):
    """可复算的纯结果；完整 echo 不构成来源认证。"""

    source: SyntheticTreatmentInputV1
    anchor: SyntheticUnitAnchorV1
    baseline: SyntheticBaselineLineV1
    policy: SyntheticPolicyV1
    own_slot: SyntheticOwnSlotV1 | None
    primary_binding: SyntheticPrimaryBindingV1 | None
    assessment: SyntheticAssessmentV1 | None
    assessment_ref_sha256: str | None
    current_quantity: int
    baseline_target_quantity: int
    treated_target_quantity: int
    treatment_reason: TreatmentReasonV1
    local_disposition: TreatmentDispositionV1
    fallback_marker: str | None
    closed_reason: str | None

    def __new__(
        cls,
        /,
        *positional: _ConstructorArgument,
        source: SyntheticTreatmentInputV1 | _MissingV1 = _MISSING,
        anchor: SyntheticUnitAnchorV1 | _MissingV1 = _MISSING,
        baseline: SyntheticBaselineLineV1 | _MissingV1 = _MISSING,
        policy: SyntheticPolicyV1 | _MissingV1 = _MISSING,
        own_slot: SyntheticOwnSlotV1 | None | _MissingV1 = _MISSING,
        primary_binding: SyntheticPrimaryBindingV1 | None | _MissingV1 = _MISSING,
        assessment: SyntheticAssessmentV1 | None | _MissingV1 = _MISSING,
        assessment_ref_sha256: str | None | _MissingV1 = _MISSING,
        current_quantity: int | _MissingV1 = _MISSING,
        baseline_target_quantity: int | _MissingV1 = _MISSING,
        treated_target_quantity: int | _MissingV1 = _MISSING,
        treatment_reason: TreatmentReasonV1 | _MissingV1 = _MISSING,
        local_disposition: TreatmentDispositionV1 | _MissingV1 = _MISSING,
        fallback_marker: str | None | _MissingV1 = _MISSING,
        closed_reason: str | None | _MissingV1 = _MISSING,
        **unknown: Never,
    ) -> Self:
        """前置校验调用形状。参数：显式声明字段。返回：标准空实例。异常：TreatmentCalculationError。"""
        _require(
            not unknown
            and _constructor_shape(
                len(positional),
                (
                    source is not _MISSING,
                    anchor is not _MISSING,
                    baseline is not _MISSING,
                    policy is not _MISSING,
                    own_slot is not _MISSING,
                    primary_binding is not _MISSING,
                    assessment is not _MISSING,
                    assessment_ref_sha256 is not _MISSING,
                    current_quantity is not _MISSING,
                    baseline_target_quantity is not _MISSING,
                    treated_target_quantity is not _MISSING,
                    treatment_reason is not _MISSING,
                    local_disposition is not _MISSING,
                    fallback_marker is not _MISSING,
                    closed_reason is not _MISSING,
                ),
            ),
            TreatmentCalculationCode.INPUT_INVALID,
        )
        return super(TreatmentLineCalculationV1, cls).__new__(cls)

    def __post_init__(self) -> None:
        """按固定阶段复验。参数：self。返回：无。异常：TreatmentCalculationError。"""
        _validate_result(self)


def _present(value: _SyntheticValue | ParsedAgentAssessmentV1 | AgentAssessmentV1 | ClaimV1 | CitationV1) -> bool:
    """防御绕过构造的缺字段。参数：具体 DTO。返回：全部 slot 存在。异常：无。

    只逐字段读取已声明的具体类型，不使用动态属性读取；其后仍执行完整形状校验。
    """
    valid = True
    try:
        if type(value) is SyntheticRefV1:
            _ = (
                value.identifier,
                value.version,
                value.sha256,
            )
        elif type(value) is SyntheticUnitIdentityV1:
            _ = (
                value.tenant_id,
                value.experiment,
                value.decision_batch,
                value.unit,
                value.candidate_id,
                value.security_uuid,
            )
        elif type(value) is SyntheticArmV1:
            _ = (
                value.arm_id,
                value.arm_code,
            )
        elif type(value) is SyntheticEligibilityReceiptV1:
            _ = (
                value.result,
                value.ineligible_reason,
                value.policy_version,
                value.policy_sha256,
                value.input_sha256,
                value.receipt,
            )
        elif type(value) is SyntheticUnitAnchorV1:
            _ = (
                value.identity,
                value.evidence_bundle,
                value.quant_policy,
                value.horizon_id,
                value.security_canonical_expected,
                value.eligibility,
            )
        elif type(value) is SyntheticBaselineLineV1:
            _ = (
                value.identity,
                value.arm,
                value.portfolio,
                value.baseline_allocation,
                value.quant_policy,
                value.line_ordinal,
                value.line_sha256,
                value.current_quantity,
                value.baseline_target_quantity,
                value.lot_size,
            )
        elif type(value) is SyntheticPolicyV1:
            _ = (
                value.quant_policy,
                value.lot_rounding,
                value.caution_cap_ppm,
            )
        elif type(value) is SyntheticOwnSlotV1:
            _ = (
                value.identity,
                value.arm,
                value.decision_slot_id,
                value.execution_window_id,
                value.slot_sha256,
                value.last_event_ordinal,
                value.last_event_sha256,
                value.projection_sha256,
                value.row_version,
                value.projection_state,
            )
        elif type(value) is SyntheticPrimaryBindingV1:
            _ = (
                value.identity,
                value.evidence_bundle,
                value.binding_id,
                value.binding_sha256,
                value.a1_arm,
                value.a2_arm,
                value.invocation,
                value.evidence,
                value.evidence_state,
                value.consumption_disposition,
                value.failure_code,
                value.assessment_present,
                value.assessment_id,
                value.assessment_version,
                value.assessment_sha256,
                value.assessment_state,
                value.assessment_ref_sha256,
            )
        elif type(value) is SyntheticAssessmentV1:
            _ = (
                value.identity,
                value.evidence_bundle,
                value.invocation,
                value.evidence,
                value.evidence_state,
                value.consumption_disposition,
                value.failure_code,
                value.assessment_id,
                value.assessment_version,
                value.assessment_sha256,
                value.assessment_state,
                value.parsed,
            )
        elif type(value) is SyntheticTreatmentInputV1:
            _ = (
                value.anchor,
                value.baseline,
                value.policy,
                value.own_slot,
                value.primary_binding,
                value.assessment,
            )
        elif type(value) is TreatmentLineCalculationV1:
            _ = (
                value.source,
                value.anchor,
                value.baseline,
                value.policy,
                value.own_slot,
                value.primary_binding,
                value.assessment,
                value.assessment_ref_sha256,
                value.current_quantity,
                value.baseline_target_quantity,
                value.treated_target_quantity,
                value.treatment_reason,
                value.local_disposition,
                value.fallback_marker,
                value.closed_reason,
            )
        elif type(value) is ParsedAgentAssessmentV1:
            _ = (
                value.assessment,
                value.normalized_bytes,
                value.parse_replay_sha256,
            )
        elif type(value) is AgentAssessmentV1:
            _ = (
                value.schema_name,
                value.schema_version,
                value.experiment_id,
                value.unit_id,
                value.candidate_id,
                value.security_id,
                value.evidence_bundle_id,
                value.evidence_bundle_version,
                value.evidence_bundle_sha256,
                value.horizon_id,
                value.decision,
                value.confidence_ppm,
                value.risk_flags,
                value.claims,
                value.citations,
            )
        elif type(value) is ClaimV1:
            _ = (
                value.claim_ordinal,
                value.claim_id,
                value.kind,
                value.display_text,
                value.citation_ordinals,
            )
        elif type(value) is CitationV1:
            _ = (
                value.citation_ordinal,
                value.bundle_item_ordinal,
                value.evidence_id,
                value.evidence_version,
                value.evidence_sha256,
                value.claim_target,
            )
        else:
            valid = False
    except AttributeError:
        valid = False
    return valid


def _uuid(value: UUID) -> bool:
    """检查身份。参数：value。返回：精确非 nil UUID。异常：无。"""
    return type(value) is UUID and value.int != 0


def _positive(value: int, minimum: int = 1) -> bool:
    """检查身份整数。参数：value、下界。返回：精确整数范围合法。异常：无。"""
    return type(value) is int and value >= minimum


def _digest(value: str) -> bool:
    """检查 opaque 摘要形状。参数：value。返回：64 小写 hex。异常：无。"""
    return type(value) is str and _DIGEST.fullmatch(value) is not None


def _unicode(value: str) -> bool:
    """检查可编码文本。参数：value。返回：无 NUL 或孤立 surrogate。异常：无。"""
    return "\x00" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)


def _text(value: str, limit: int) -> bool:
    """检查身份文本。参数：value、字符容量。返回：合法非空字符串。异常：无。"""
    return type(value) is str and 0 < len(value) <= limit and _unicode(value)


def _canonical_text(value: str) -> bool:
    """检查声明的 canonical 身份文本。参数：value。返回：合法非空无边缘空白文本。异常：无。"""
    return type(value) is str and bool(value) and value == value.strip() and _unicode(value)


def _child(value: _SyntheticValue, expected: type[_SyntheticValue]) -> None:
    """复验具体叶类型。参数：value、expected。返回：无。异常：TreatmentCalculationError。"""
    _require(type(value) is expected, TreatmentCalculationCode.INPUT_INVALID)
    _shape(value)


def _parsed_ok(value: ParsedAgentAssessmentV1) -> bool:
    """隔离 parser 自绑定异常。参数：value。返回：复验成功。异常：非 parser 程序缺陷。

    先防御确切 DTO 的缺字段形状，再调用原 API；捕获区外由调用者固定转码。
    """
    if type(value) is not ParsedAgentAssessmentV1 or not _present(value):
        return False
    a = value.assessment
    if type(a) is not AgentAssessmentV1 or not _present(a):
        return False
    if type(a.claims) is not tuple or type(a.citations) is not tuple:
        return False
    if not all(type(c) is ClaimV1 and _present(c) for c in a.claims):
        return False
    if not all(type(c) is CitationV1 and _present(c) for c in a.citations):
        return False
    valid = True
    try:
        value.__post_init__()
    except AssessmentParseError:
        valid = False
    return valid


def _as_shape(value: SyntheticPrimaryBindingV1 | SyntheticAssessmentV1) -> None:
    """只查可选 AS 单字段形状。参数：value。返回：无。异常：TreatmentCalculationError。"""
    code = TreatmentCalculationCode.INPUT_INVALID
    _require(value.assessment_id is None or _uuid(value.assessment_id), code)
    _require(value.assessment_version is None or _positive(value.assessment_version), code)
    _require(value.assessment_sha256 is None or _digest(value.assessment_sha256), code)
    _require(value.assessment_state is None or type(value.assessment_state) is SyntheticAssessmentStateV1, code)


def _shape(value: _SyntheticValue) -> None:
    """完整 V1 扫描，叶值只校结构。参数：value。返回：无。异常：TreatmentCalculationError。"""
    code = TreatmentCalculationCode.INPUT_INVALID
    _require(_present(value), code)
    if type(value) is SyntheticRefV1:
        _require(_uuid(value.identifier) and _positive(value.version) and _digest(value.sha256), code)
    elif type(value) is SyntheticUnitIdentityV1:
        _require(all(_uuid(v) for v in (value.tenant_id, value.candidate_id, value.security_uuid)), code)
        for ref in (value.experiment, value.decision_batch, value.unit):
            _child(ref, SyntheticRefV1)
    elif type(value) is SyntheticArmV1:
        _require(_uuid(value.arm_id) and type(value.arm_code) is SyntheticArmCodeV1, code)
    elif type(value) is SyntheticEligibilityReceiptV1:
        _require(type(value.result) is SyntheticEligibilityV1, code)
        _require(value.ineligible_reason is None or type(value.ineligible_reason) is str, code)
        _require(_positive(value.policy_version) and _digest(value.policy_sha256) and _digest(value.input_sha256), code)
        _child(value.receipt, SyntheticRefV1)
    elif type(value) is SyntheticUnitAnchorV1:
        _child(value.identity, SyntheticUnitIdentityV1)
        _child(value.evidence_bundle, SyntheticRefV1)
        _child(value.quant_policy, SyntheticRefV1)
        _child(value.eligibility, SyntheticEligibilityReceiptV1)
        _require(
            _text(value.horizon_id, 48)
            and _canonical_text(value.horizon_id)
            and _canonical_text(value.security_canonical_expected),
            code,
        )
    elif type(value) is SyntheticBaselineLineV1:
        _child(value.identity, SyntheticUnitIdentityV1)
        _child(value.arm, SyntheticArmV1)
        for ref in (value.portfolio, value.baseline_allocation, value.quant_policy):
            _child(ref, SyntheticRefV1)
        _require(_positive(value.line_ordinal, 0) and _digest(value.line_sha256), code)
        _require(
            all(type(v) is int for v in (value.current_quantity, value.baseline_target_quantity, value.lot_size)), code
        )
    elif type(value) is SyntheticPolicyV1:
        _child(value.quant_policy, SyntheticRefV1)
        _require(type(value.lot_rounding) is str and type(value.caution_cap_ppm) is int, code)
    elif type(value) is SyntheticOwnSlotV1:
        _child(value.identity, SyntheticUnitIdentityV1)
        _child(value.arm, SyntheticArmV1)
        _require(_uuid(value.decision_slot_id) and _uuid(value.execution_window_id), code)
        _require(all(_digest(v) for v in (value.slot_sha256, value.last_event_sha256, value.projection_sha256)), code)
        _require(_positive(value.last_event_ordinal, 0) and _positive(value.row_version, 0), code)
        _require(type(value.projection_state) is str, code)
    elif type(value) in (SyntheticPrimaryBindingV1, SyntheticAssessmentV1):
        # 使用 isinstance 仅作静态联合收窄；上方 exact type 已拒绝子类。
        assert isinstance(value, (SyntheticPrimaryBindingV1, SyntheticAssessmentV1))
        _child(value.identity, SyntheticUnitIdentityV1)
        for ref in (value.evidence_bundle, value.invocation, value.evidence):
            _child(ref, SyntheticRefV1)
        _require(type(value.evidence_state) is SyntheticEvidenceStateV1, code)
        _require(type(value.consumption_disposition) is SyntheticConsumptionV1, code)
        _require(value.failure_code is None or type(value.failure_code) is str, code)
        _as_shape(value)
        if type(value) is SyntheticPrimaryBindingV1:
            _require(_uuid(value.binding_id) and _digest(value.binding_sha256), code)
            _child(value.a1_arm, SyntheticArmV1)
            _child(value.a2_arm, SyntheticArmV1)
            _require(type(value.assessment_present) is bool and _digest(value.assessment_ref_sha256), code)
        else:
            assert isinstance(value, SyntheticAssessmentV1)
            if value.parsed is not None:
                _require(_parsed_ok(value.parsed), code)
    elif type(value) is SyntheticTreatmentInputV1:
        _child(value.anchor, SyntheticUnitAnchorV1)
        _child(value.baseline, SyntheticBaselineLineV1)
        _child(value.policy, SyntheticPolicyV1)
        if value.own_slot is not None:
            _child(value.own_slot, SyntheticOwnSlotV1)
        if value.primary_binding is not None:
            _child(value.primary_binding, SyntheticPrimaryBindingV1)
        if value.assessment is not None:
            _child(value.assessment, SyntheticAssessmentV1)
    else:
        _require(False, code)


def _identity(value: SyntheticTreatmentInputV1) -> None:
    """比较已存在的独立身份。参数：value。返回：无。异常：TreatmentCalculationError。"""
    code = TreatmentCalculationCode.IDENTITY_MISMATCH
    u, b, binding, snapshot = value.anchor, value.baseline, value.primary_binding, value.assessment
    _require(b.identity == u.identity and b.quant_policy == u.quant_policy == value.policy.quant_policy, code)
    if value.own_slot is not None:
        _require(value.own_slot.identity == u.identity and value.own_slot.arm == b.arm, code)
    for model in (binding, snapshot):
        if model is not None:
            _require(model.identity == u.identity and model.evidence_bundle == u.evidence_bundle, code)
    if binding is not None:
        _require(binding.a1_arm.arm_code is SyntheticArmCodeV1.A1, code)
        _require(binding.a2_arm.arm_code is SyntheticArmCodeV1.A2, code)
        _require(binding.a1_arm.arm_id != binding.a2_arm.arm_id, code)
        if b.arm.arm_code is SyntheticArmCodeV1.A1:
            _require(b.arm == binding.a1_arm, code)
        elif b.arm.arm_code is SyntheticArmCodeV1.A2:
            _require(b.arm == binding.a2_arm, code)
    if binding is not None and snapshot is not None:
        _require(
            binding.invocation == snapshot.invocation
            and binding.evidence == snapshot.evidence
            and binding.evidence_state is snapshot.evidence_state
            and binding.consumption_disposition is snapshot.consumption_disposition
            and binding.failure_code == snapshot.failure_code,
            code,
        )
        # 缺失属于 V3；两边存在且不同才属于 V2。
        for left, right in (
            (binding.assessment_id, snapshot.assessment_id),
            (binding.assessment_version, snapshot.assessment_version),
            (binding.assessment_sha256, snapshot.assessment_sha256),
            (binding.assessment_state, snapshot.assessment_state),
        ):
            if left is not None and right is not None:
                _require(type(left) is type(right) and left == right, code)
    if snapshot is not None and snapshot.parsed is not None:
        a = snapshot.parsed.assessment
        _require(
            a.experiment_id == u.identity.experiment.identifier
            and a.unit_id == u.identity.unit.identifier
            and a.candidate_id == u.identity.candidate_id
            and a.security_id == u.security_canonical_expected
            and a.evidence_bundle_id == u.evidence_bundle.identifier
            and a.evidence_bundle_version == u.evidence_bundle.version
            and a.evidence_bundle_sha256 == u.evidence_bundle.sha256
            and a.horizon_id == u.horizon_id,
            code,
        )


def _as_values(value: SyntheticPrimaryBindingV1 | SyntheticAssessmentV1) -> tuple[UUID | int | str | None, ...]:
    """提取 AS 四字段。参数：value。返回：固定只读 tuple。异常：无。"""
    return value.assessment_id, value.assessment_version, value.assessment_sha256, value.assessment_state


def _matrix(value: SyntheticTreatmentInputV1) -> None:
    """执行资格、slot、后缀与十六格矩阵。参数：value。返回：无。异常：TreatmentCalculationError。"""
    code = TreatmentCalculationCode.SOURCE_MATRIX_INVALID
    eligibility, b = value.anchor.eligibility, value.baseline
    _require(value.policy.lot_rounding == "TOWARD_ZERO", code)
    if eligibility.result is SyntheticEligibilityV1.INELIGIBLE:
        _require(eligibility.ineligible_reason is not None and _text(eligibility.ineligible_reason, 48), code)
        _require(value.own_slot is None and value.primary_binding is None and value.assessment is None, code)
        return
    _require(eligibility.ineligible_reason is None, code)
    _require(value.own_slot is not None, code)
    assert value.own_slot is not None
    _require(value.own_slot.projection_state == "PENDING", code)
    if b.arm.arm_code is SyntheticArmCodeV1.Q0:
        _require(value.primary_binding is None and value.assessment is None, code)
        return
    binding, snapshot = value.primary_binding, value.assessment
    _require(binding is not None and snapshot is not None, code)
    assert binding is not None and snapshot is not None
    present = binding.consumption_disposition is SyntheticConsumptionV1.USABLE and binding.evidence_state in (
        SyntheticEvidenceStateV1.VALIDATED,
        SyntheticEvidenceStateV1.ABSTAINED,
    )
    failure = binding.failure_code
    _require((failure is None) if present else (failure is not None and _text(failure, 64)), code)
    _require(binding.assessment_present is present, code)
    for model in (binding, snapshot):
        _require(
            all(v is not None for v in _as_values(model)) if present else all(v is None for v in _as_values(model)),
            code,
        )
    _require((snapshot.parsed is not None) is present, code)
    if snapshot.parsed is not None:
        a = snapshot.parsed.assessment
        if binding.evidence_state is SyntheticEvidenceStateV1.ABSTAINED:
            _require(a.decision is AssessmentDecisionV1.ABSTAIN and a.confidence_ppm == 0, code)
        else:
            _require(
                a.decision in (AssessmentDecisionV1.SUPPORT, AssessmentDecisionV1.CAUTION, AssessmentDecisionV1.REJECT),
                code,
            )


def _arithmetic(value: SyntheticTreatmentInputV1) -> None:
    """校验独立整数范围。参数：value。返回：无。异常：TreatmentCalculationError。"""
    b = value.baseline
    _require(
        0 <= b.current_quantity <= MAX_QUANTITY
        and 0 <= b.baseline_target_quantity <= MAX_QUANTITY
        and 1 <= b.lot_size <= MAX_QUANTITY
        and 0 <= value.policy.caution_cap_ppm <= PPM_DENOMINATOR,
        TreatmentCalculationCode.ARITHMETIC_INVALID,
    )


def _validate_source(value: SyntheticTreatmentInputV1) -> None:
    """唯一有序源验证器。参数：value。返回：无。异常：TreatmentCalculationError。"""
    _require(type(value) is SyntheticTreatmentInputV1, TreatmentCalculationCode.INPUT_INVALID)
    _shape(value)
    _identity(value)
    _matrix(value)
    _arithmetic(value)


_Kernel: TypeAlias = tuple[int, TreatmentReasonV1, TreatmentDispositionV1, str | None, str | None]


def _kernel(value: SyntheticTreatmentInputV1) -> _Kernel:
    """选择互斥 D01–D10。参数：合法源。返回：五字段数学结果。异常：TreatmentCalculationError。"""
    b, binding, snapshot = value.baseline, value.primary_binding, value.assessment
    c, target = b.current_quantity, b.baseline_target_quantity
    reason, disposition = TreatmentReasonV1, TreatmentDispositionV1
    if value.anchor.eligibility.result is SyntheticEligibilityV1.INELIGIBLE:  # D01
        return c, reason.INELIGIBLE, disposition.INELIGIBLE, None, "UNIT_INELIGIBLE"
    if b.arm.arm_code is SyntheticArmCodeV1.Q0:  # D02
        return target, reason.BASELINE, disposition.ACTIONABLE, None, None
    assert binding is not None and snapshot is not None
    consumption = binding.consumption_disposition
    if consumption is SyntheticConsumptionV1.AUDIT_ONLY_CANCELLED:  # D03
        return c, reason.CANCELLED, disposition.CANCELLED, None, "CANCEL_REQUESTED"
    if consumption is SyntheticConsumptionV1.AUDIT_ONLY_DEADLINE:  # D04
        return c, reason.CANCELLED, disposition.CANCELLED, None, "DEADLINE_EXCEEDED"
    if consumption is SyntheticConsumptionV1.AUDIT_ONLY_INTEGRITY:  # D05
        return c, reason.FAILED_CLOSED, disposition.FAILED_CLOSED, None, "INTEGRITY_QUARANTINED"
    if binding.evidence_state is not SyntheticEvidenceStateV1.VALIDATED:  # D06
        return target, reason.FALLBACK, disposition.FALLBACK, binding.evidence_state.value, None
    if target <= c:  # D07：等量原因由 Root 有限裁决固定。
        return target, reason.RISK_REDUCING if target < c else reason.BASELINE, disposition.ACTIONABLE, None, None
    assert snapshot.parsed is not None
    decision = snapshot.parsed.assessment.decision
    if decision is AssessmentDecisionV1.REJECT:  # D08
        return c, reason.VETO, disposition.ACTIONABLE, None, None
    if b.arm.arm_code is SyntheticArmCodeV1.A2 and decision is AssessmentDecisionV1.CAUTION:  # D09
        delta = target - c
        allowed = (delta * value.policy.caution_cap_ppm // (PPM_DENOMINATOR * b.lot_size)) * b.lot_size
        capped = c + allowed
        _require(
            0 <= allowed <= delta and c <= capped <= target <= MAX_QUANTITY, TreatmentCalculationCode.ARITHMETIC_INVALID
        )
        return capped, reason.CAP, disposition.ACTIONABLE, None, None
    _require(
        decision is AssessmentDecisionV1.SUPPORT
        or (b.arm.arm_code is SyntheticArmCodeV1.A1 and decision is AssessmentDecisionV1.CAUTION),
        TreatmentCalculationCode.RESULT_INVALID,
    )
    return target, reason.BASELINE, disposition.ACTIONABLE, None, None  # D10


def _echo_shape_ok(value: TreatmentLineCalculationV1) -> bool:
    """先扫描结果 echo 的结构。参数：value。返回：形状合法。异常：非定义内程序缺陷。

    输出的非法叶值只转为 V5；转换在捕获区外发生，保留调用方 ambient。
    """
    valid = True
    try:
        _child(value.anchor, SyntheticUnitAnchorV1)
        _child(value.baseline, SyntheticBaselineLineV1)
        _child(value.policy, SyntheticPolicyV1)
        if value.own_slot is not None:
            _child(value.own_slot, SyntheticOwnSlotV1)
        if value.primary_binding is not None:
            _child(value.primary_binding, SyntheticPrimaryBindingV1)
        if value.assessment is not None:
            _child(value.assessment, SyntheticAssessmentV1)
    except TreatmentCalculationError:
        valid = False
    return valid


def _result_source_present(value: TreatmentLineCalculationV1) -> bool:
    """检查结果最先需要的源字段。参数：value。返回：源 slot 存在。异常：无。"""
    valid = True
    try:
        _ = value.source
    except AttributeError:
        valid = False
    return valid


def _validate_result(value: TreatmentLineCalculationV1) -> None:
    """先验源再复算输出与完整 echo。参数：value。返回：无。异常：TreatmentCalculationError。"""
    _require(
        type(value) is TreatmentLineCalculationV1 and _result_source_present(value),
        TreatmentCalculationCode.INPUT_INVALID,
    )
    _validate_source(value.source)
    code = TreatmentCalculationCode.RESULT_INVALID
    _require(_present(value), code)
    _require(_echo_shape_ok(value), code)
    source = value.source
    _require(
        type(value.anchor) is SyntheticUnitAnchorV1
        and value.anchor == source.anchor
        and type(value.baseline) is SyntheticBaselineLineV1
        and value.baseline == source.baseline
        and type(value.policy) is SyntheticPolicyV1
        and value.policy == source.policy
        and type(value.own_slot) is type(source.own_slot)
        and value.own_slot == source.own_slot
        and type(value.primary_binding) is type(source.primary_binding)
        and value.primary_binding == source.primary_binding
        and type(value.assessment) is type(source.assessment)
        and value.assessment == source.assessment,
        code,
    )
    ref = None if source.primary_binding is None else source.primary_binding.assessment_ref_sha256
    _require(type(value.assessment_ref_sha256) is type(ref) and value.assessment_ref_sha256 == ref, code)
    _require(
        type(value.current_quantity) is int
        and value.current_quantity == source.baseline.current_quantity
        and type(value.baseline_target_quantity) is int
        and value.baseline_target_quantity == source.baseline.baseline_target_quantity
        and type(value.treated_target_quantity) is int
        and type(value.treatment_reason) is TreatmentReasonV1
        and type(value.local_disposition) is TreatmentDispositionV1
        and (value.fallback_marker is None or type(value.fallback_marker) is str)
        and (value.closed_reason is None or type(value.closed_reason) is str),
        code,
    )
    _require(
        (
            value.treated_target_quantity,
            value.treatment_reason,
            value.local_disposition,
            value.fallback_marker,
            value.closed_reason,
        )
        == _kernel(source),
        code,
    )


def reduce_treatment_line_v1(
    *positional: SyntheticTreatmentInputV1,
    value: SyntheticTreatmentInputV1 | _MissingV1 = _MISSING,
    **unknown: Never,
) -> TreatmentLineCalculationV1:
    """计算一个合成单行。参数：value，拒绝未知或重复字段。返回：可复算结果。异常：TreatmentCalculationError。

    只验证声明的一致性；不查询真实证券、封存、政策、slot 或另一臂调用。
    """
    _require(
        not unknown and _constructor_shape(len(positional), (value is not _MISSING,)),
        TreatmentCalculationCode.INPUT_INVALID,
    )
    source = positional[0] if positional else value
    _require(type(source) is SyntheticTreatmentInputV1, TreatmentCalculationCode.INPUT_INVALID)
    assert isinstance(source, SyntheticTreatmentInputV1)
    _validate_source(source)
    target, reason, disposition, marker, closed = _kernel(source)
    return TreatmentLineCalculationV1(
        source,
        source.anchor,
        source.baseline,
        source.policy,
        source.own_slot,
        source.primary_binding,
        source.assessment,
        None if source.primary_binding is None else source.primary_binding.assessment_ref_sha256,
        source.baseline.current_quantity,
        source.baseline.baseline_target_quantity,
        target,
        reason,
        disposition,
        marker,
        closed,
    )
