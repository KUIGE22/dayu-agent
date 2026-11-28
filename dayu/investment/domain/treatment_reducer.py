"""逐证券 treatment 的确定性纯计算。

本模块只把已捕获的身份、资格、基线与执行证据归约为
``UnverifiedTreatmentCalculationV1``。它不读取数据库或时钟，不认证来源，
不生成 UUID、摘要或时间，不创建交易权限，也不代表 O29/O49 任一写入
owner 的持久化结果。ELIGIBLE/INELIGIBLE 的受信复验、表 65 写入以及
O26 提案均必须由各自 owner 在后续流程完成。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import NamedTuple
from uuid import UUID

from dayu.investment.domain.baseline_allocation import (
    AllocationLine,
    EligibleAllocationInput,
)
from dayu.investment.domain.execution_math import MAX_MINOR_UNITS, PPM_SCALE

_HEX_64 = re.compile(r"[0-9a-f]{64}")
_MIN_SQL_BIGINT = -(2**63)
_MAX_SQL_BIGINT = 2**63 - 1
_MAX_SQL_INTEGER = 2**31 - 1
_ASSESSMENT_VERSION = 1
_ELIGIBILITY_RECEIPT_VERSION = 1
_INELIGIBLE_REASON_MAX_LENGTH = 48
_FAILURE_CODE_MAX_LENGTH = 64
_FALLBACK_MARKER_MAX_LENGTH = 64


class TreatmentArmCodeV1(str, Enum):
    """冻结的 v1 treatment 臂代码。"""

    Q0 = "Q0"
    A1 = "A1"
    A2 = "A2"


class EligibilityResultV1(str, Enum):
    """单元资格结论；具体资格来源仍由后续 owner 复验。"""

    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"


class TreatmentRoundingV1(str, Enum):
    """v1 treatment 数量取整规则。"""

    TOWARD_ZERO = "TOWARD_ZERO"


class EvidenceStateV1(str, Enum):
    """执行证据的冻结状态。"""

    VALIDATED = "VALIDATED"
    ABSTAINED = "ABSTAINED"
    OUTPUT_REJECTED = "OUTPUT_REJECTED"
    NO_USABLE_RESULT = "NO_USABLE_RESULT"


class ConsumptionDispositionV1(str, Enum):
    """执行证据消费处置。"""

    USABLE = "USABLE"
    AUDIT_ONLY_CANCELLED = "AUDIT_ONLY_CANCELLED"
    AUDIT_ONLY_DEADLINE = "AUDIT_ONLY_DEADLINE"
    AUDIT_ONLY_INTEGRITY = "AUDIT_ONLY_INTEGRITY"


class AssessmentDecisionV1(str, Enum):
    """已封存 assessment 的模型决定。"""

    SUPPORT = "SUPPORT"
    CAUTION = "CAUTION"
    REJECT = "REJECT"
    ABSTAIN = "ABSTAIN"


class AssessmentStateV1(str, Enum):
    """assessment 状态；treatment 只能消费 SEALED。"""

    DRAFT = "DRAFT"
    SEALED = "SEALED"


class TreatmentReasonV1(str, Enum):
    """纯计算结果中的 treatment 原因。"""

    BASELINE = "BASELINE"
    VETO = "VETO"
    CAP = "CAP"
    FALLBACK = "FALLBACK"
    CANCELLED = "CANCELLED"
    FAILED_CLOSED = "FAILED_CLOSED"
    RISK_REDUCING = "RISK_REDUCING"
    INELIGIBLE = "INELIGIBLE"


class ClosedReasonV1(str, Enum):
    """需要关闭或隔离该行时的冻结原因。"""

    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    DEADLINE_EXCEEDED = "DEADLINE_EXCEEDED"
    INTEGRITY_QUARANTINED = "INTEGRITY_QUARANTINED"
    UNIT_INELIGIBLE = "UNIT_INELIGIBLE"


def _strict_integer(value: int, lower: int, upper: int, label: str) -> None:
    """校验严格内置整数及包含边界。

    Args:
        value: 待校验值。
        lower: 包含下界。
        upper: 包含上界。
        label: 中文错误标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 值不是严格内置 ``int``。
        ValueError: 值超出包含边界。
    """
    if type(value) is not int:
        raise TypeError(f"{label}必须是内置整数")
    if not lower <= value <= upper:
        raise ValueError(f"{label}超出范围")


def _positive_version(value: int, label: str) -> None:
    """校验物理 bigint 范围内的严格正整数版本。

    Args:
        value: 待校验版本。
        label: 中文错误标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 版本不是严格内置 ``int``。
        ValueError: 版本不为正或超出 bigint 范围。
    """
    _strict_integer(value, 1, _MAX_SQL_BIGINT, label)


def _non_negative_ordinal(value: int) -> None:
    """校验行序号为非负物理 integer。

    Args:
        value: 待校验行序号。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 序号不是严格内置 ``int``。
        ValueError: 序号为负或超出 integer 范围。
    """
    _strict_integer(value, 0, _MAX_SQL_INTEGER, "baseline line ordinal")


def _nonzero_uuid(value: UUID, label: str) -> None:
    """校验非零 UUID，不认证其业务来源。

    Args:
        value: 待校验 UUID。
        label: 中文错误标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 值不是严格 ``UUID``。
        ValueError: UUID 为零值。
    """
    if type(value) is not UUID:
        raise TypeError(f"{label}必须是 UUID")
    if value.int == 0:
        raise ValueError(f"{label}不能是零 UUID")


def _lower_hex_digest(value: str, label: str) -> None:
    """校验严格小写 64 位十六进制摘要。

    Args:
        value: 待校验摘要。
        label: 中文错误标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 摘要不是内置字符串。
        ValueError: 摘要不是小写 64 位十六进制。
    """
    if type(value) is not str:
        raise TypeError(f"{label}必须是字符串")
    if _HEX_64.fullmatch(value) is None:
        raise ValueError(f"{label}必须是小写 64 位十六进制")


def _required_text(value: str, maximum: int, label: str) -> None:
    """校验非空白且不超过字符上限的显式文本值。

    Args:
        value: 待校验文本。
        maximum: 最大字符数。
        label: 中文错误标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 值不是内置字符串。
        ValueError: 文本为空、全空白或超长。
    """
    if type(value) is not str:
        raise TypeError(f"{label}必须是字符串")
    if not value.strip():
        raise ValueError(f"{label}不能为空")
    if len(value) > maximum:
        raise ValueError(f"{label}超长")


@dataclass(frozen=True, slots=True)
class ExperimentIdentityV1:
    """experiment 身份回显 E。"""

    experiment_id: UUID
    experiment_version: int
    experiment_config_sha256: str

    def __post_init__(self) -> None:
        """校验 experiment UUID、版本与配置摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.experiment_id, "experiment_id")
        _positive_version(self.experiment_version, "experiment_version")
        _lower_hex_digest(self.experiment_config_sha256, "experiment_config_sha256")


@dataclass(frozen=True, slots=True)
class DecisionBatchIdentityV1:
    """decision batch 身份回显 D。"""

    decision_batch_id: UUID
    decision_batch_version: int
    decision_batch_sha256: str

    def __post_init__(self) -> None:
        """校验 batch UUID、版本与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.decision_batch_id, "decision_batch_id")
        _positive_version(self.decision_batch_version, "decision_batch_version")
        _lower_hex_digest(self.decision_batch_sha256, "decision_batch_sha256")


@dataclass(frozen=True, slots=True)
class UnitIdentityV1:
    """unit/candidate/security 身份回显 U。"""

    unit_id: UUID
    unit_version: int
    unit_sha256: str
    candidate_id: UUID
    security_id: UUID

    def __post_init__(self) -> None:
        """校验 unit UUID、版本、摘要及候选证券 UUID。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.unit_id, "unit_id")
        _positive_version(self.unit_version, "unit_version")
        _lower_hex_digest(self.unit_sha256, "unit_sha256")
        _nonzero_uuid(self.candidate_id, "candidate_id")
        _nonzero_uuid(self.security_id, "security_id")


@dataclass(frozen=True, slots=True)
class ArmIdentityV1:
    """固定 treatment 臂身份回显 A。"""

    arm_id: UUID
    arm_code: TreatmentArmCodeV1

    def __post_init__(self) -> None:
        """校验非零臂 UUID 与封闭臂代码。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 臂 UUID 为零。
        """
        _nonzero_uuid(self.arm_id, "arm_id")
        if type(self.arm_code) is not TreatmentArmCodeV1:
            raise TypeError("arm_code 必须是 TreatmentArmCodeV1")


@dataclass(frozen=True, slots=True)
class PortfolioIdentityV1:
    """portfolio 身份回显 P。"""

    portfolio_id: UUID
    portfolio_version: int
    portfolio_sha256: str

    def __post_init__(self) -> None:
        """校验 portfolio UUID、版本与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.portfolio_id, "portfolio_id")
        _positive_version(self.portfolio_version, "portfolio_version")
        _lower_hex_digest(self.portfolio_sha256, "portfolio_sha256")


@dataclass(frozen=True, slots=True)
class BaselineAllocationIdentityV1:
    """baseline allocation batch 身份回显 BA。"""

    baseline_allocation_batch_id: UUID
    baseline_version: int
    baseline_sha256: str

    def __post_init__(self) -> None:
        """校验 baseline UUID、版本与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.baseline_allocation_batch_id, "baseline_allocation_batch_id")
        _positive_version(self.baseline_version, "baseline_version")
        _lower_hex_digest(self.baseline_sha256, "baseline_sha256")


@dataclass(frozen=True, slots=True)
class PolicySnapshotIdentityV1:
    """表 22 的 QP 身份回显。"""

    policy_snapshot_id: UUID
    policy_snapshot_version: int
    policy_snapshot_sha256: str

    def __post_init__(self) -> None:
        """校验 policy snapshot UUID、版本与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.policy_snapshot_id, "policy_snapshot_id")
        _positive_version(self.policy_snapshot_version, "policy_snapshot_version")
        _lower_hex_digest(self.policy_snapshot_sha256, "policy_snapshot_sha256")


@dataclass(frozen=True, slots=True)
class BaselineLineIdentityV1:
    """baseline line identity 回显。"""

    baseline_line_ordinal: int
    baseline_line_sha256: str

    def __post_init__(self) -> None:
        """校验非负行序号与小写 64 位行摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 行序号为负或摘要格式非法。
        """
        _non_negative_ordinal(self.baseline_line_ordinal)
        _lower_hex_digest(self.baseline_line_sha256, "baseline_line_sha256")


@dataclass(frozen=True, slots=True)
class TreatmentBaselineIdentityV1:
    """逐证券 treatment 的完整 T/E/D/U/A/P/BA/QP/line 身份。"""

    tenant_id: UUID
    experiment: ExperimentIdentityV1
    decision_batch: DecisionBatchIdentityV1
    unit: UnitIdentityV1
    arm: ArmIdentityV1
    portfolio: PortfolioIdentityV1
    baseline_allocation: BaselineAllocationIdentityV1
    policy_snapshot: PolicySnapshotIdentityV1
    baseline_line: BaselineLineIdentityV1

    def __post_init__(self) -> None:
        """校验身份字段类型及租户 UUID。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段或嵌套身份类型非法。
            ValueError: 租户 UUID 为零。
        """
        _nonzero_uuid(self.tenant_id, "tenant_id")
        if type(self.experiment) is not ExperimentIdentityV1:
            raise TypeError("experiment 身份类型非法")
        if type(self.decision_batch) is not DecisionBatchIdentityV1:
            raise TypeError("decision_batch 身份类型非法")
        if type(self.unit) is not UnitIdentityV1:
            raise TypeError("unit 身份类型非法")
        if type(self.arm) is not ArmIdentityV1:
            raise TypeError("arm 身份类型非法")
        if type(self.portfolio) is not PortfolioIdentityV1:
            raise TypeError("portfolio 身份类型非法")
        if type(self.baseline_allocation) is not BaselineAllocationIdentityV1:
            raise TypeError("baseline_allocation 身份类型非法")
        if type(self.policy_snapshot) is not PolicySnapshotIdentityV1:
            raise TypeError("policy_snapshot 身份类型非法")
        if type(self.baseline_line) is not BaselineLineIdentityV1:
            raise TypeError("baseline_line 身份类型非法")


@dataclass(frozen=True, slots=True)
class TreatmentEligibilityV1:
    """资格结论与收据回显；不认证资格源或收据真伪。"""

    result: EligibilityResultV1
    ineligible_reason: str | None
    eligibility_policy_version: int
    eligibility_policy_sha256: str
    eligibility_input_sha256: str
    eligibility_receipt_id: UUID
    eligibility_receipt_version: int
    eligibility_receipt_sha256: str

    def __post_init__(self) -> None:
        """校验八字段资格 tuple 的分支一致性。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 分支原因、版本、UUID 或摘要不合法。
        """
        if type(self.result) is not EligibilityResultV1:
            raise TypeError("eligibility result 必须是 EligibilityResultV1")
        if self.result is EligibilityResultV1.ELIGIBLE:
            if self.ineligible_reason is not None:
                raise ValueError("ELIGIBLE 不能携带 ineligible_reason")
        else:
            if self.ineligible_reason is None:
                raise ValueError("INELIGIBLE 必须携带原因")
            _required_text(self.ineligible_reason, _INELIGIBLE_REASON_MAX_LENGTH, "ineligible_reason")
        _strict_integer(
            self.eligibility_policy_version,
            _MIN_SQL_BIGINT,
            _MAX_SQL_BIGINT,
            "eligibility_policy_version",
        )
        _lower_hex_digest(self.eligibility_policy_sha256, "eligibility_policy_sha256")
        _lower_hex_digest(self.eligibility_input_sha256, "eligibility_input_sha256")
        _nonzero_uuid(self.eligibility_receipt_id, "eligibility_receipt_id")
        _strict_integer(
            self.eligibility_receipt_version,
            _ELIGIBILITY_RECEIPT_VERSION,
            _ELIGIBILITY_RECEIPT_VERSION,
            "eligibility_receipt_version",
        )
        _lower_hex_digest(self.eligibility_receipt_sha256, "eligibility_receipt_sha256")


@dataclass(frozen=True, slots=True)
class TreatmentPolicyV1:
    """treatment 所需 QP 回显及整百万分比 caution cap。"""

    policy_snapshot: PolicySnapshotIdentityV1
    caution_cap_ppm: int
    rounding: TreatmentRoundingV1

    def __post_init__(self) -> None:
        """校验 QP、cap 整数范围与固定取整规则。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: QP 或取整规则类型非法。
            ValueError: cap 越界或取整规则不是 TOWARD_ZERO。
        """
        if type(self.policy_snapshot) is not PolicySnapshotIdentityV1:
            raise TypeError("policy_snapshot 类型非法")
        _strict_integer(self.caution_cap_ppm, 0, PPM_SCALE, "caution_cap_ppm")
        if type(self.rounding) is not TreatmentRoundingV1:
            raise TypeError("rounding 必须是 TreatmentRoundingV1")
        if self.rounding is not TreatmentRoundingV1.TOWARD_ZERO:
            raise ValueError("v1 treatment 只允许 TOWARD_ZERO")


@dataclass(frozen=True, slots=True)
class EvidenceBundleIdentityV1:
    """evidence bundle 身份回显 EB。"""

    evidence_bundle_id: UUID
    evidence_bundle_version: int
    evidence_bundle_sha256: str

    def __post_init__(self) -> None:
        """校验 EB UUID、版本与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.evidence_bundle_id, "evidence_bundle_id")
        _positive_version(self.evidence_bundle_version, "evidence_bundle_version")
        _lower_hex_digest(self.evidence_bundle_sha256, "evidence_bundle_sha256")


@dataclass(frozen=True, slots=True)
class InvocationIdentityV1:
    """PRIMARY invocation 身份回显 R。"""

    invocation_id: UUID
    invocation_version: int
    intent_sha256: str

    def __post_init__(self) -> None:
        """校验 invocation UUID、版本与 intent 摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.invocation_id, "invocation_id")
        _positive_version(self.invocation_version, "invocation_version")
        _lower_hex_digest(self.intent_sha256, "intent_sha256")


@dataclass(frozen=True, slots=True)
class AssessmentExecutionIdentityV1:
    """assessment execution evidence 身份回显 X。"""

    assessment_execution_evidence_id: UUID
    evidence_version: int
    evidence_sha256: str

    def __post_init__(self) -> None:
        """校验 X UUID、版本与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID 为零、版本非正或摘要格式非法。
        """
        _nonzero_uuid(self.assessment_execution_evidence_id, "assessment_execution_evidence_id")
        _positive_version(self.evidence_version, "evidence_version")
        _lower_hex_digest(self.evidence_sha256, "evidence_sha256")


@dataclass(frozen=True, slots=True)
class EvidenceScopeV1:
    """证据必须逐字段回显的 T/E/D/U 范围。"""

    tenant_id: UUID
    experiment: ExperimentIdentityV1
    decision_batch: DecisionBatchIdentityV1
    unit: UnitIdentityV1

    def __post_init__(self) -> None:
        """校验证据范围字段类型与租户 UUID。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段或嵌套身份类型非法。
            ValueError: 租户 UUID 为零。
        """
        _nonzero_uuid(self.tenant_id, "evidence tenant_id")
        if type(self.experiment) is not ExperimentIdentityV1:
            raise TypeError("evidence experiment 类型非法")
        if type(self.decision_batch) is not DecisionBatchIdentityV1:
            raise TypeError("evidence decision_batch 类型非法")
        if type(self.unit) is not UnitIdentityV1:
            raise TypeError("evidence unit 类型非法")


@dataclass(frozen=True, slots=True)
class UnitPrimaryTreatmentBindingV1:
    """表 39 的 A1/A2 双臂绑定与 binding 回显。"""

    a1_arm: ArmIdentityV1
    a2_arm: ArmIdentityV1
    binding_id: UUID
    binding_sha256: str

    def __post_init__(self) -> None:
        """校验 A1/A2 臂代码、不同臂 ID、binding UUID 与摘要。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 臂代码、臂唯一性、UUID 或摘要非法。
        """
        if type(self.a1_arm) is not ArmIdentityV1 or type(self.a2_arm) is not ArmIdentityV1:
            raise TypeError("A1/A2 必须是 ArmIdentityV1")
        if self.a1_arm.arm_code is not TreatmentArmCodeV1.A1:
            raise ValueError("a1_arm 必须使用 A1")
        if self.a2_arm.arm_code is not TreatmentArmCodeV1.A2:
            raise ValueError("a2_arm 必须使用 A2")
        if self.a1_arm.arm_id == self.a2_arm.arm_id:
            raise ValueError("A1/A2 必须使用不同 arm_id")
        _nonzero_uuid(self.binding_id, "binding_id")
        _lower_hex_digest(self.binding_sha256, "binding_sha256")


@dataclass(frozen=True, slots=True)
class AssessmentIdentityV1:
    """已封存 assessment 的完整 AS 回显。"""

    assessment_id: UUID
    assessment_version: int
    assessment_sha256: str
    state: AssessmentStateV1
    decision: AssessmentDecisionV1

    def __post_init__(self) -> None:
        """校验 AS UUID、版本、摘要、SEALED 状态与决定。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: UUID、版本、摘要、状态或决定非法。
        """
        _nonzero_uuid(self.assessment_id, "assessment_id")
        _positive_version(self.assessment_version, "assessment_version")
        if self.assessment_version != _ASSESSMENT_VERSION:
            raise ValueError("assessment_version 必须为 1")
        _lower_hex_digest(self.assessment_sha256, "assessment_sha256")
        if type(self.state) is not AssessmentStateV1:
            raise TypeError("assessment state 必须是 AssessmentStateV1")
        if self.state is not AssessmentStateV1.SEALED:
            raise ValueError("treatment 只能回显 SEALED assessment")
        if type(self.decision) is not AssessmentDecisionV1:
            raise TypeError("assessment decision 必须是 AssessmentDecisionV1")


@dataclass(frozen=True, slots=True)
class TreatmentEvidenceV1:
    """A1/A2 eligible 行共享的完整 R/X 与合法 AS/NO_AS 回显。"""

    scope: EvidenceScopeV1
    evidence_bundle: EvidenceBundleIdentityV1
    binding: UnitPrimaryTreatmentBindingV1
    invocation: InvocationIdentityV1
    assessment_execution: AssessmentExecutionIdentityV1
    evidence_state: EvidenceStateV1
    consumption_disposition: ConsumptionDispositionV1
    failure_code: str | None
    assessment_present: bool
    assessment_ref_sha256: str
    assessment: AssessmentIdentityV1 | None

    def __post_init__(self) -> None:
        """校验证据嵌套类型、AS/NO_AS 双向一致性与失败码矩阵。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段或嵌套值类型非法，包括非 bool 的 present。
            ValueError: AS/NO_AS、状态、决定或失败码矩阵不成立。
        """
        if type(self.scope) is not EvidenceScopeV1:
            raise TypeError("scope 类型非法")
        if type(self.evidence_bundle) is not EvidenceBundleIdentityV1:
            raise TypeError("evidence_bundle 类型非法")
        if type(self.binding) is not UnitPrimaryTreatmentBindingV1:
            raise TypeError("binding 类型非法")
        if type(self.invocation) is not InvocationIdentityV1:
            raise TypeError("invocation 类型非法")
        if type(self.assessment_execution) is not AssessmentExecutionIdentityV1:
            raise TypeError("assessment_execution 类型非法")
        if type(self.evidence_state) is not EvidenceStateV1:
            raise TypeError("evidence_state 必须是 EvidenceStateV1")
        if type(self.consumption_disposition) is not ConsumptionDispositionV1:
            raise TypeError("consumption_disposition 必须是 ConsumptionDispositionV1")
        if type(self.assessment_present) is not bool:
            raise TypeError("assessment_present 必须是内置 bool")
        _lower_hex_digest(self.assessment_ref_sha256, "assessment_ref_sha256")
        if self.failure_code is not None:
            _required_text(self.failure_code, _FAILURE_CODE_MAX_LENGTH, "failure_code")
        if self.assessment is not None and type(self.assessment) is not AssessmentIdentityV1:
            raise TypeError("assessment 类型非法")

        has_assessment = self.assessment is not None
        usable_clean = self.consumption_disposition is ConsumptionDispositionV1.USABLE and self.evidence_state in (
            EvidenceStateV1.VALIDATED,
            EvidenceStateV1.ABSTAINED,
        )
        if self.assessment_present is not has_assessment:
            raise ValueError("assessment_present 必须与完整 AS 的有无一致")
        if self.assessment_present is not usable_clean:
            raise ValueError("只有 USABLE+VALIDATED/ABSTAINED 可以携带 AS")

        if has_assessment:
            if self.assessment is None:
                raise ValueError("assessment_present 为真时必须存在 AS")
            if self.evidence_state is EvidenceStateV1.VALIDATED:
                if self.assessment.decision not in (
                    AssessmentDecisionV1.SUPPORT,
                    AssessmentDecisionV1.CAUTION,
                    AssessmentDecisionV1.REJECT,
                ):
                    raise ValueError("VALIDATED 不能携带 ABSTAIN 决定")
            elif self.assessment.decision is not AssessmentDecisionV1.ABSTAIN:
                raise ValueError("ABSTAINED 必须携带 ABSTAIN 决定")

        if usable_clean:
            if self.failure_code is not None:
                raise ValueError("USABLE+VALIDATED/ABSTAINED 不得携带 failure_code")
        elif self.failure_code is None:
            raise ValueError("NO_AS 或 audit-only 证据必须携带 failure_code")


@dataclass(frozen=True, slots=True)
class UnverifiedTreatmentCalculationV1:
    """逐证券 treatment 的未鉴权纯计算结果。

    该值保留完整输入回显及原始 ``AllocationLine``，但不是表 65 的
    ``TreatmentLineV1``，不携带 treatment line id/version/hash、持久化
    owner、提案 disposition、交易权限或任何已认证来源声明。
    """

    identity: TreatmentBaselineIdentityV1
    allocation_line: AllocationLine
    eligibility: TreatmentEligibilityV1
    policy: TreatmentPolicyV1
    evidence: TreatmentEvidenceV1 | None
    current_quantity: int
    baseline_target_quantity: int
    treated_target_quantity: int
    treatment_reason: TreatmentReasonV1
    fallback_marker: str | None
    closed_reason: ClosedReasonV1 | None

    def __post_init__(self) -> None:
        """从完整输入重算并校验结果字段类型、范围与逐项一致性。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段或嵌套值类型非法。
            ValueError: 数量、原因、关闭状态、证据回显或完整输入重算结果不一致。
        """
        if type(self.identity) is not TreatmentBaselineIdentityV1:
            raise TypeError("identity 类型非法")
        if type(self.allocation_line) is not AllocationLine:
            raise TypeError("allocation_line 类型非法")
        if type(self.eligibility) is not TreatmentEligibilityV1:
            raise TypeError("eligibility 类型非法")
        if type(self.policy) is not TreatmentPolicyV1:
            raise TypeError("policy 类型非法")
        if self.evidence is not None and type(self.evidence) is not TreatmentEvidenceV1:
            raise TypeError("evidence 类型非法")
        _strict_integer(self.current_quantity, 0, MAX_MINOR_UNITS, "current_quantity")
        _strict_integer(self.baseline_target_quantity, 0, MAX_MINOR_UNITS, "baseline_target_quantity")
        _strict_integer(self.treated_target_quantity, 0, MAX_MINOR_UNITS, "treated_target_quantity")
        if type(self.treatment_reason) is not TreatmentReasonV1:
            raise TypeError("treatment_reason 必须是 TreatmentReasonV1")
        if self.closed_reason is not None and type(self.closed_reason) is not ClosedReasonV1:
            raise TypeError("closed_reason 必须是 ClosedReasonV1 或 None")
        if self.fallback_marker is not None:
            _required_text(self.fallback_marker, _FALLBACK_MARKER_MAX_LENGTH, "fallback_marker")
        _validate_result_matrix(self)


def _validate_policy_alignment(identity: TreatmentBaselineIdentityV1, policy: TreatmentPolicyV1) -> None:
    """校验 policy 回显的 QP 与 baseline identity 逐字段相等。

    Args:
        identity: 完整 treatment 身份。
        policy: 策略回显。
    Returns:
        合法时返回 None。
    Raises:
        ValueError: QP 身份不一致。
    """
    if policy.policy_snapshot != identity.policy_snapshot:
        raise ValueError("policy snapshot 与 identity QP 不一致")


def _validate_evidence_alignment(identity: TreatmentBaselineIdentityV1, evidence: TreatmentEvidenceV1) -> None:
    """校验证据的 T/E/D/U 与当前 A 臂回显。

    Args:
        identity: 完整 treatment 身份。
        evidence: A1/A2 共享证据回显。
    Returns:
        合法时返回 None。
    Raises:
        ValueError: tenant、experiment、batch、unit 或当前臂不一致。
    """
    if evidence.scope.tenant_id != identity.tenant_id:
        raise ValueError("evidence tenant 与 identity 不一致")
    if evidence.scope.experiment != identity.experiment:
        raise ValueError("evidence experiment 与 identity 不一致")
    if evidence.scope.decision_batch != identity.decision_batch:
        raise ValueError("evidence decision batch 与 identity 不一致")
    if evidence.scope.unit != identity.unit:
        raise ValueError("evidence unit 与 identity 不一致")
    if identity.arm.arm_code is TreatmentArmCodeV1.A1:
        current_arm = evidence.binding.a1_arm
    elif identity.arm.arm_code is TreatmentArmCodeV1.A2:
        current_arm = evidence.binding.a2_arm
    else:
        raise ValueError("Q0 不能具有 A1/A2 treatment evidence")
    if current_arm != identity.arm:
        raise ValueError("evidence 当前臂与 identity A 不一致")


class _TreatmentOutcomeV1(NamedTuple):
    """唯一 reducer 选择逻辑产出的内部不可变结果。"""

    current_quantity: int
    baseline_target_quantity: int
    treated_target_quantity: int
    treatment_reason: TreatmentReasonV1
    fallback_marker: str | None
    closed_reason: ClosedReasonV1 | None


def _validate_result_matrix(result: UnverifiedTreatmentCalculationV1) -> None:
    """从完整输入复核公开 DTO 的每一个结果字段。

    Args:
        result: 待校验纯计算结果。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入字段类型非法。
        ValueError: 输入关系或任一结果字段与唯一 reducer 选择不精确一致。
    """
    expected = _calculate_treatment(
        result.identity,
        result.allocation_line,
        result.eligibility,
        result.policy,
        result.evidence,
    )
    actual = _TreatmentOutcomeV1(
        result.current_quantity,
        result.baseline_target_quantity,
        result.treated_target_quantity,
        result.treatment_reason,
        result.fallback_marker,
        result.closed_reason,
    )
    if actual != expected:
        raise ValueError("结果必须与完整输入的唯一 reducer 选择逐项一致")


def _allowed_caution_delta(baseline_target: int, current_quantity: int, caution_cap_ppm: int, lot_size: int) -> int:
    """按先乘后除及整手向零取整计算 CAUTION 允许买量。

    Args:
        baseline_target: 基线目标 B。
        current_quantity: 当前已结算数量 C。
        caution_cap_ppm: 零至百万的整数 cap。
        lot_size: 原始 eligible 行的正整手单位。
    Returns:
        不超过 ``B-C`` 的非负整手数量。
    Raises:
        ValueError: 输入关系不是 B>C 或 lot_size 非正。
    """
    if baseline_target <= current_quantity:
        raise ValueError("CAUTION cap 只适用于 B>C")
    if type(lot_size) is not int or lot_size <= 0:
        raise ValueError("lot_size 必须为正整数")
    return ((baseline_target - current_quantity) * caution_cap_ppm // (PPM_SCALE * lot_size)) * lot_size


def _validate_allocation_alignment(identity: TreatmentBaselineIdentityV1, allocation_line: AllocationLine) -> None:
    """校验 allocation line 的证券和行序号逐字段回显。

    Args:
        identity: 完整 treatment 身份。
        allocation_line: 已按局部算式校验的基线行。
    Returns:
        合法时返回 None。
    Raises:
        ValueError: security_id 或 baseline line ordinal 不一致。
    """
    if allocation_line.input.security_id != identity.unit.security_id:
        raise ValueError("allocation security_id 与 identity unit 不一致")
    if allocation_line.input.line_ordinal != identity.baseline_line.baseline_line_ordinal:
        raise ValueError("allocation line_ordinal 与 identity baseline line 不一致")


def _validate_eligibility_branch(eligibility: TreatmentEligibilityV1, allocation_line: AllocationLine) -> bool:
    """校验资格结论与 allocation 的 eligible/ineligible 输入分支一致。

    Args:
        eligibility: 资格回显。
        allocation_line: 基线行。
    Returns:
        ``allocation_line.input`` 是否为 eligible 分支。
    Raises:
        ValueError: 资格结论与输入分支不一致。
    """
    is_eligible = isinstance(allocation_line.input, EligibleAllocationInput)
    if is_eligible != (eligibility.result is EligibilityResultV1.ELIGIBLE):
        raise ValueError("eligibility result 与 allocation 输入分支不一致")
    return is_eligible


def _select_treatment(
    identity: TreatmentBaselineIdentityV1,
    current: int,
    baseline: int,
    policy: TreatmentPolicyV1,
    evidence: TreatmentEvidenceV1,
    lot_size: int,
) -> tuple[int, TreatmentReasonV1, str | None, ClosedReasonV1 | None]:
    """按唯一优先顺序选择 A1/A2 eligible 行的结果分支。

    Args:
        identity: 完整 treatment 身份。
        current: 当前数量 C。
        baseline: 基线目标 B。
        policy: 已验证 QP 对齐的策略。
        evidence: 已验证 unit/arm 对齐的证据。
        lot_size: 原始 eligible 行整手单位。
    Returns:
        treated target、reason、fallback marker 与 closed reason。
    Raises:
        ValueError: 合法证据落入了不应出现的状态组合。
    """
    disposition = evidence.consumption_disposition
    if disposition is ConsumptionDispositionV1.AUDIT_ONLY_INTEGRITY:
        return current, TreatmentReasonV1.FAILED_CLOSED, None, ClosedReasonV1.INTEGRITY_QUARANTINED
    if disposition is ConsumptionDispositionV1.AUDIT_ONLY_CANCELLED:
        return current, TreatmentReasonV1.CANCELLED, None, ClosedReasonV1.CANCEL_REQUESTED
    if disposition is ConsumptionDispositionV1.AUDIT_ONLY_DEADLINE:
        return current, TreatmentReasonV1.CANCELLED, None, ClosedReasonV1.DEADLINE_EXCEEDED

    if evidence.evidence_state in (
        EvidenceStateV1.ABSTAINED,
        EvidenceStateV1.OUTPUT_REJECTED,
        EvidenceStateV1.NO_USABLE_RESULT,
    ):
        return baseline, TreatmentReasonV1.FALLBACK, evidence.evidence_state.value, None

    if evidence.evidence_state is not EvidenceStateV1.VALIDATED or evidence.assessment is None:
        raise ValueError("USABLE evidence 缺少合法 VALIDATED assessment")
    if baseline < current:
        return baseline, TreatmentReasonV1.RISK_REDUCING, None, None
    if baseline == current:
        return baseline, TreatmentReasonV1.BASELINE, None, None
    if evidence.assessment.decision is AssessmentDecisionV1.REJECT:
        return current, TreatmentReasonV1.VETO, None, None
    if identity.arm.arm_code is TreatmentArmCodeV1.A2 and evidence.assessment.decision is AssessmentDecisionV1.CAUTION:
        allowed = _allowed_caution_delta(baseline, current, policy.caution_cap_ppm, lot_size)
        return current + allowed, TreatmentReasonV1.CAP, None, None
    return baseline, TreatmentReasonV1.BASELINE, None, None


def _calculate_treatment(
    identity: TreatmentBaselineIdentityV1,
    allocation_line: AllocationLine,
    eligibility: TreatmentEligibilityV1,
    policy: TreatmentPolicyV1,
    evidence: TreatmentEvidenceV1 | None,
) -> _TreatmentOutcomeV1:
    """从完整输入执行唯一 treatment 选择，不构造公开结果 DTO。

    Args:
        identity: 完整 T/E/D/U/A/P/BA/QP/line 身份回显。
        allocation_line: 已按局部算式校验的基线分配行。
        eligibility: 资格结果与收据回显。
        policy: treatment QP 与 caution cap。
        evidence: A1/A2 eligible 行的共享证据；Q0 或 INELIGIBLE 必须为 None。
    Returns:
        当前量、基线与 treated 目标、原因、fallback marker 和关闭原因。
    Raises:
        TypeError: 顶层参数类型非法。
        ValueError: 跨 tenant/experiment/batch/unit/arm/security/ordinal/QP 回显、
            资格分支、证据矩阵或结果范围不成立。
    """
    if type(identity) is not TreatmentBaselineIdentityV1:
        raise TypeError("identity 必须是 TreatmentBaselineIdentityV1")
    if type(allocation_line) is not AllocationLine:
        raise TypeError("allocation_line 必须是 AllocationLine")
    if type(eligibility) is not TreatmentEligibilityV1:
        raise TypeError("eligibility 必须是 TreatmentEligibilityV1")
    if type(policy) is not TreatmentPolicyV1:
        raise TypeError("policy 必须是 TreatmentPolicyV1")
    if evidence is not None and type(evidence) is not TreatmentEvidenceV1:
        raise TypeError("evidence 必须是 TreatmentEvidenceV1 或 None")

    _validate_allocation_alignment(identity, allocation_line)
    _validate_policy_alignment(identity, policy)
    is_eligible = _validate_eligibility_branch(eligibility, allocation_line)

    current = allocation_line.input.current_quantity
    baseline = allocation_line.target_quantity
    if eligibility.result is EligibilityResultV1.INELIGIBLE:
        if evidence is not None:
            raise ValueError("INELIGIBLE 三臂均不得携带 evidence")
        return _TreatmentOutcomeV1(
            current,
            baseline,
            current,
            TreatmentReasonV1.INELIGIBLE,
            None,
            ClosedReasonV1.UNIT_INELIGIBLE,
        )

    if not is_eligible or not isinstance(allocation_line.input, EligibleAllocationInput):
        raise ValueError("ELIGIBLE 必须具有 EligibleAllocationInput")
    lot_size = allocation_line.input.terms.lot_size

    if identity.arm.arm_code is TreatmentArmCodeV1.Q0:
        if evidence is not None:
            raise ValueError("ELIGIBLE Q0 不得携带 evidence")
        treated = baseline
        reason = TreatmentReasonV1.BASELINE
        fallback_marker: str | None = None
        closed_reason: ClosedReasonV1 | None = None
    else:
        if evidence is None:
            raise ValueError("ELIGIBLE A1/A2 必须携带 evidence")
        _validate_evidence_alignment(identity, evidence)
        treated, reason, fallback_marker, closed_reason = _select_treatment(
            identity, current, baseline, policy, evidence, lot_size
        )

    if not 0 <= treated <= MAX_MINOR_UNITS:
        raise ValueError("treated target 超出整数最小单位范围")
    if (treated - current) % lot_size != 0:
        raise ValueError("treated target 与 current 的差量必须是整手倍数")
    return _TreatmentOutcomeV1(
        current,
        baseline,
        treated,
        reason,
        fallback_marker,
        closed_reason,
    )


def reduce_treatment_line_v1(
    identity: TreatmentBaselineIdentityV1,
    allocation_line: AllocationLine,
    eligibility: TreatmentEligibilityV1,
    policy: TreatmentPolicyV1,
    evidence: TreatmentEvidenceV1 | None,
) -> UnverifiedTreatmentCalculationV1:
    """把一条基线行归约为未鉴权的逐证券 treatment 纯计算值。

    Args:
        identity: 完整 T/E/D/U/A/P/BA/QP/line 身份回显。
        allocation_line: 已按局部算式校验的基线分配行。
        eligibility: 资格结果与收据回显。
        policy: treatment QP 与 caution cap。
        evidence: A1/A2 eligible 行的共享证据；Q0 或 INELIGIBLE 必须为 None。
    Returns:
        冻结且完整回显输入的 ``UnverifiedTreatmentCalculationV1``。
    Raises:
        TypeError: 顶层参数类型非法。
        ValueError: 跨 tenant/experiment/batch/unit/arm/security/ordinal/QP 回显、
            资格分支、证据矩阵或结果范围不成立。
    """
    outcome = _calculate_treatment(identity, allocation_line, eligibility, policy, evidence)
    return UnverifiedTreatmentCalculationV1(
        identity=identity,
        allocation_line=allocation_line,
        eligibility=eligibility,
        policy=policy,
        evidence=evidence,
        current_quantity=outcome.current_quantity,
        baseline_target_quantity=outcome.baseline_target_quantity,
        treated_target_quantity=outcome.treated_target_quantity,
        treatment_reason=outcome.treatment_reason,
        fallback_marker=outcome.fallback_marker,
        closed_reason=outcome.closed_reason,
    )
