"""按已采用NEW U21 profile构造纯声明摘要；不认证来源、风险、权限或持久化。

固定身份由调用者明确提供。模块不分配ID、不读时钟/数据库/文件，
不执行reducer或risk决策；返回值和frozen类型都不是发布或调用见证。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import re
from typing import Literal, NoReturn, TypeAlias
import unicodedata
from uuid import UUID

import dayu.contracts.agent_canonical_json as canonical
from dayu.contracts.agent_canonical_json import (
    CanonicalArray,
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
)

_Domain: TypeAlias = Literal[
    "treatment-content", "line-content", "proposal-content", "risk-content",
    "units", "securities", "baseline-treatment", "lines", "proposal-input",
]
_FieldKind: TypeAlias = Literal[
    "uuid", "hash", "i4", "v4", "v8", "count", "quantity", "delta", "lot", "text", "bool",
]
_MAX_POPULATION = 1024
_I4_MIN = -(2**31)
_I4_MAX = 2**31 - 1
_I8_MAX = 2**63 - 1
_QUANTITY_MAX = 10**38 - 1
_DOMAIN_PREFIX = "dayu.u21."
_VERSION_LEXEME = "1"
_HASH_PATTERN = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_TYPE = "C0_TYPE"
_SCHEMA = "C0_SCHEMA"
_RANGE = "C0_RANGE"
_POPULATION = "C0_POPULATION"
_LINK = "C0_LINK"
_BOUNDS_ERROR = "C0_BOUNDS"
_DIGEST_ERROR = "C0_DIGEST"


@dataclass(frozen=True, slots=True)
class CanonicalDigestV1:
    """普通摘要值；可手工构造，使用时必须重新有界验证，不提供可信标签。"""

    domain: _Domain
    canonical_bytes: bytes = field(repr=False)
    sha256: str


@dataclass(frozen=True, slots=True)
class PopulationLineInputV1:
    """显式必给的三份闭合声明；不证明其真实source或policy来源。"""

    treatment_content: CanonicalRecord = field(repr=False)
    line_content: CanonicalRecord = field(repr=False)
    risk_input: CanonicalRecord = field(repr=False)


@dataclass(frozen=True, slots=True)
class PopulationManifestsV1:
    """同一声明人口的四份有序manifest纯值。"""

    units: CanonicalDigestV1
    securities: CanonicalDigestV1
    baseline_treatment: CanonicalDigestV1
    lines: CanonicalDigestV1


@dataclass(frozen=True, slots=True)
class ProposalConstructionV1:
    """NEW构造结果，不表示native发布、实际完整人口或原UOW成功。"""

    ordered_treatments: tuple[CanonicalDigestV1, ...]
    ordered_lines: tuple[CanonicalDigestV1, ...]
    manifests: PopulationManifestsV1
    input_fingerprint: CanonicalDigestV1
    proposal: CanonicalDigestV1


@dataclass(frozen=True, slots=True)
class _Field:
    """固定R1列的局部类型规则；不是通用schema或serializer接口。"""

    name: str
    kind: _FieldKind
    nullable: bool
    max_chars: int


@dataclass(frozen=True, slots=True)
class _Bounds:
    """固定domain的F0上限，所有维度显式给出。"""

    max_bytes: int
    max_nodes: int
    max_depth: int
    max_array_items: int


@dataclass(frozen=True, slots=True)
class _LineData:
    """一次调用内重新验证的局部声明，不作为公共cache或来源凭证。"""

    treatment: CanonicalRecord
    line: CanonicalRecord
    risk_input: CanonicalRecord


@dataclass(frozen=True, slots=True)
class _ProposalData:
    """一次有界复核的局部解码结果，供同次batch逐成员使用。"""

    header: CanonicalRecord
    proposal_sha256: str
    lines: tuple[CanonicalRecord, ...]
    line_sha256s: tuple[str, ...]
    risk_inputs: tuple[CanonicalRecord, ...]


_ROW_BOUNDS = _Bounds(16384, 128, 3, 1)
_HEADER_BOUNDS = _Bounds(65536, 128, 3, 1)
_MANIFEST_BOUNDS = _Bounds(1048576, 32768, 5, _MAX_POPULATION)
_INPUT_BOUNDS = _Bounds(8388608, 65536, 7, _MAX_POPULATION)
_BOUNDS: dict[_Domain, _Bounds] = {
    "treatment-content": _ROW_BOUNDS, "line-content": _ROW_BOUNDS,
    "proposal-content": _HEADER_BOUNDS, "risk-content": _ROW_BOUNDS,
    "units": _MANIFEST_BOUNDS, "securities": _MANIFEST_BOUNDS,
    "baseline-treatment": _MANIFEST_BOUNDS, "lines": _MANIFEST_BOUNDS,
    "proposal-input": _INPUT_BOUNDS,
}

# 固定R1字段表在authoring时从已核safe15列逐项转录；运行时不读schema文件。
_TREATMENT_FIELDS: tuple[_Field, ...] = (
    _Field('a1_binding_id', 'uuid', True, 0),
    _Field('a1_binding_sha256', 'hash', True, 0),
    _Field('a2_binding_id', 'uuid', True, 0),
    _Field('a2_binding_sha256', 'hash', True, 0),
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('assessment_execution_evidence_id', 'uuid', True, 0),
    _Field('assessment_present', 'bool', True, 0),
    _Field('assessment_ref_sha256', 'hash', True, 0),
    _Field('assessment_state', 'text', True, 8),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_line_ordinal', 'i4', False, 0),
    _Field('baseline_line_sha256', 'hash', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_target_quantity', 'quantity', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('candidate_id', 'uuid', False, 0),
    _Field('closed_reason', 'text', True, 64),
    _Field('consumption_disposition', 'text', True, 32),
    _Field('current_quantity', 'quantity', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('eligibility_disposition', 'text', False, 12),
    _Field('eligibility_input_sha256', 'hash', False, 0),
    _Field('eligibility_policy_sha256', 'hash', False, 0),
    _Field('eligibility_policy_version', 'v8', False, 0),
    _Field('eligibility_receipt_id', 'uuid', False, 0),
    _Field('eligibility_receipt_sha256', 'hash', False, 0),
    _Field('eligibility_receipt_version', 'v8', False, 0),
    _Field('evidence_sha256', 'hash', True, 0),
    _Field('evidence_state', 'text', True, 24),
    _Field('evidence_version', 'v8', True, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('fallback_marker', 'text', True, 64),
    _Field('ineligible_reason', 'text', True, 48),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('primary_intent_sha256', 'hash', True, 0),
    _Field('primary_invocation_id', 'uuid', True, 0),
    _Field('primary_invocation_version', 'v8', True, 0),
    _Field('security_id', 'uuid', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
    _Field('treated_target_quantity', 'quantity', False, 0),
    _Field('treatment_line_id', 'uuid', False, 0),
    _Field('treatment_line_version', 'v8', False, 0),
    _Field('treatment_reason', 'text', False, 24),
    _Field('unit_id', 'uuid', False, 0),
    _Field('unit_sha256', 'hash', False, 0),
    _Field('unit_version', 'v8', False, 0),
)

_LINE_FIELDS: tuple[_Field, ...] = (
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_line_ordinal', 'i4', False, 0),
    _Field('baseline_line_sha256', 'hash', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_target_quantity', 'quantity', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('candidate_id', 'uuid', False, 0),
    _Field('closed_reason', 'text', True, 64),
    _Field('current_quantity', 'quantity', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('fallback_marker', 'text', True, 48),
    _Field('line_disposition', 'text', False, 16),
    _Field('line_ordinal', 'i4', False, 0),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('proposal_id', 'uuid', False, 0),
    _Field('proposal_version', 'v8', False, 0),
    _Field('proposed_target_quantity', 'quantity', False, 0),
    _Field('security_id', 'uuid', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
    _Field('treatment_line_id', 'uuid', False, 0),
    _Field('treatment_line_sha256', 'hash', False, 0),
    _Field('treatment_line_version', 'v8', False, 0),
    _Field('treatment_reason', 'text', False, 24),
    _Field('unit_id', 'uuid', False, 0),
    _Field('unit_sha256', 'hash', False, 0),
    _Field('unit_version', 'v8', False, 0),
)

_PROPOSAL_FIELDS: tuple[_Field, ...] = (
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_treatment_root_sha256', 'hash', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('cancelled_count', 'count', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('expected_line_count', 'count', False, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('failed_closed_count', 'count', False, 0),
    _Field('fallback_count', 'count', False, 0),
    _Field('ineligible_count', 'count', False, 0),
    _Field('input_fingerprint', 'hash', False, 0),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('proposal_id', 'uuid', False, 0),
    _Field('proposal_line_root_sha256', 'hash', False, 0),
    _Field('proposal_policy_sha256', 'hash', False, 0),
    _Field('proposal_version', 'v8', False, 0),
    _Field('reducer_version', 'v4', False, 0),
    _Field('security_manifest_root_sha256', 'hash', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
    _Field('unit_manifest_root_sha256', 'hash', False, 0),
)

_RISK_FIELDS: tuple[_Field, ...] = (
    _Field('accepted_delta_quantity', 'delta', False, 0),
    _Field('accepted_target_quantity', 'quantity', False, 0),
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_line_ordinal', 'i4', False, 0),
    _Field('baseline_line_sha256', 'hash', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('candidate_id', 'uuid', False, 0),
    _Field('current_quantity', 'quantity', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('lot_size', 'lot', False, 0),
    _Field('market_snapshot_sha256', 'hash', False, 0),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_snapshot_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('proposal_id', 'uuid', False, 0),
    _Field('proposal_line_ordinal', 'i4', False, 0),
    _Field('proposal_line_sha256', 'hash', False, 0),
    _Field('proposal_sha256', 'hash', False, 0),
    _Field('proposal_version', 'v8', False, 0),
    _Field('reason_code', 'text', False, 48),
    _Field('risk_policy_sha256', 'hash', False, 0),
    _Field('risk_verdict_id', 'uuid', False, 0),
    _Field('security_id', 'uuid', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
    _Field('treatment_line_id', 'uuid', False, 0),
    _Field('treatment_line_sha256', 'hash', False, 0),
    _Field('treatment_line_version', 'v8', False, 0),
    _Field('unit_id', 'uuid', False, 0),
    _Field('unit_sha256', 'hash', False, 0),
    _Field('unit_version', 'v8', False, 0),
    _Field('verdict', 'text', False, 8),
)

_ANCHOR_FIELDS: tuple[_Field, ...] = (
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('policy_snapshot_id', 'uuid', False, 0),
    _Field('policy_snapshot_sha256', 'hash', False, 0),
    _Field('policy_snapshot_version', 'v8', False, 0),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('proposal_policy_sha256', 'hash', False, 0),
    _Field('reducer_version', 'v4', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
)

_SEED_FIELDS: tuple[_Field, ...] = (
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('cancelled_count', 'count', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('failed_closed_count', 'count', False, 0),
    _Field('fallback_count', 'count', False, 0),
    _Field('ineligible_count', 'count', False, 0),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('proposal_id', 'uuid', False, 0),
    _Field('proposal_policy_sha256', 'hash', False, 0),
    _Field('proposal_version', 'v8', False, 0),
    _Field('reducer_version', 'v4', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
)

_EXPECTED_FIELDS: tuple[_Field, ...] = (
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_line_ordinal', 'i4', False, 0),
    _Field('baseline_line_sha256', 'hash', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('candidate_id', 'uuid', False, 0),
    _Field('security_id', 'uuid', False, 0),
    _Field('unit_id', 'uuid', False, 0),
    _Field('unit_sha256', 'hash', False, 0),
    _Field('unit_version', 'v8', False, 0),
)

_RISK_INPUT_FIELDS: tuple[_Field, ...] = (
    _Field('lot_size', 'lot', False, 0),
    _Field('market_snapshot_sha256', 'hash', False, 0),
    _Field('portfolio_snapshot_sha256', 'hash', False, 0),
    _Field('risk_policy_sha256', 'hash', False, 0),
)

_TREATMENT_SOURCE_FIELDS: tuple[_Field, ...] = (
    _Field('a1_binding_id', 'uuid', True, 0),
    _Field('a1_binding_sha256', 'hash', True, 0),
    _Field('a2_binding_id', 'uuid', True, 0),
    _Field('a2_binding_sha256', 'hash', True, 0),
    _Field('arm_code', 'text', False, 2),
    _Field('arm_id', 'uuid', False, 0),
    _Field('assessment_execution_evidence_id', 'uuid', True, 0),
    _Field('assessment_present', 'bool', True, 0),
    _Field('assessment_ref_sha256', 'hash', True, 0),
    _Field('assessment_state', 'text', True, 8),
    _Field('baseline_allocation_batch_id', 'uuid', False, 0),
    _Field('baseline_line_ordinal', 'i4', False, 0),
    _Field('baseline_line_sha256', 'hash', False, 0),
    _Field('baseline_sha256', 'hash', False, 0),
    _Field('baseline_target_quantity', 'quantity', False, 0),
    _Field('baseline_version', 'v8', False, 0),
    _Field('candidate_id', 'uuid', False, 0),
    _Field('consumption_disposition', 'text', True, 32),
    _Field('current_quantity', 'quantity', False, 0),
    _Field('decision_batch_id', 'uuid', False, 0),
    _Field('decision_batch_sha256', 'hash', False, 0),
    _Field('decision_batch_version', 'v8', False, 0),
    _Field('eligibility_disposition', 'text', False, 12),
    _Field('eligibility_input_sha256', 'hash', False, 0),
    _Field('eligibility_policy_sha256', 'hash', False, 0),
    _Field('eligibility_policy_version', 'v8', False, 0),
    _Field('eligibility_receipt_id', 'uuid', False, 0),
    _Field('eligibility_receipt_sha256', 'hash', False, 0),
    _Field('eligibility_receipt_version', 'v8', False, 0),
    _Field('evidence_sha256', 'hash', True, 0),
    _Field('evidence_state', 'text', True, 24),
    _Field('evidence_version', 'v8', True, 0),
    _Field('experiment_config_sha256', 'hash', False, 0),
    _Field('experiment_id', 'uuid', False, 0),
    _Field('experiment_version', 'v8', False, 0),
    _Field('ineligible_reason', 'text', True, 48),
    _Field('portfolio_id', 'uuid', False, 0),
    _Field('portfolio_sha256', 'hash', False, 0),
    _Field('portfolio_version', 'v8', False, 0),
    _Field('primary_intent_sha256', 'hash', True, 0),
    _Field('primary_invocation_id', 'uuid', True, 0),
    _Field('primary_invocation_version', 'v8', True, 0),
    _Field('security_id', 'uuid', False, 0),
    _Field('tenant_id', 'uuid', False, 0),
    _Field('unit_id', 'uuid', False, 0),
    _Field('unit_sha256', 'hash', False, 0),
    _Field('unit_version', 'v8', False, 0),
)

_C12_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'tenant_id')

_U5_KEYS: tuple[str, ...] = ('candidate_id', 'security_id', 'unit_id', 'unit_sha256', 'unit_version')

_B3_KEYS: tuple[str, ...] = ('baseline_allocation_batch_id', 'baseline_sha256', 'baseline_version')

_MEMBER_KEYS: tuple[str, ...] = ('baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_version', 'candidate_id', 'security_id', 'unit_id', 'unit_sha256', 'unit_version')

_MANIFEST_ANCHOR_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_sha256', 'baseline_version', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'tenant_id')

_COMMON17_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_sha256', 'baseline_version', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'proposal_policy_sha256', 'reducer_version', 'tenant_id')

_TREATMENT_ID_KEYS: tuple[str, ...] = ('treatment_line_id', 'treatment_line_version')

_P2_KEYS: tuple[str, ...] = ('proposal_id', 'proposal_version')

_SHARED_LINE_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_version', 'candidate_id', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'security_id', 'tenant_id', 'unit_id', 'unit_sha256', 'unit_version')

_LINE_QUANTITY_ECHO_KEYS = ("current_quantity", "baseline_target_quantity")

_BASELINE_TREATMENT_KEYS: tuple[str, ...] = ('baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_version', 'candidate_id', 'security_id', 'treatment_line_id', 'treatment_line_sha256', 'treatment_line_version', 'unit_id', 'unit_sha256', 'unit_version')

_RISK_LINE_KEYS: tuple[str, ...] = ('arm_code', 'arm_id', 'baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_version', 'candidate_id', 'current_quantity', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'proposal_id', 'proposal_version', 'security_id', 'tenant_id', 'treatment_line_id', 'treatment_line_sha256', 'treatment_line_version', 'unit_id', 'unit_sha256', 'unit_version')

_TREATMENT_SOURCE_KEYS: tuple[str, ...] = ('a1_binding_id', 'a1_binding_sha256', 'a2_binding_id', 'a2_binding_sha256', 'arm_code', 'arm_id', 'assessment_execution_evidence_id', 'assessment_present', 'assessment_ref_sha256', 'assessment_state', 'baseline_allocation_batch_id', 'baseline_line_ordinal', 'baseline_line_sha256', 'baseline_sha256', 'baseline_target_quantity', 'baseline_version', 'candidate_id', 'consumption_disposition', 'current_quantity', 'decision_batch_id', 'decision_batch_sha256', 'decision_batch_version', 'eligibility_disposition', 'eligibility_input_sha256', 'eligibility_policy_sha256', 'eligibility_policy_version', 'eligibility_receipt_id', 'eligibility_receipt_sha256', 'eligibility_receipt_version', 'evidence_sha256', 'evidence_state', 'evidence_version', 'experiment_config_sha256', 'experiment_id', 'experiment_version', 'ineligible_reason', 'portfolio_id', 'portfolio_sha256', 'portfolio_version', 'primary_intent_sha256', 'primary_invocation_id', 'primary_invocation_version', 'security_id', 'tenant_id', 'unit_id', 'unit_sha256', 'unit_version')

_COUNTER_KEYS: tuple[str, ...] = ('cancelled_count', 'failed_closed_count', 'fallback_count', 'ineligible_count')



def _fail(code: str) -> NoReturn:
    """参数：固定错误码；返回：不返回；异常：仅固定ValueError，不回显输入。"""
    raise ValueError(code) from None


def _get(record: CanonicalRecord, name: str) -> CanonicalValue:
    """参数：已闭合record与固定键；返回：原值；异常：缺键时固定schema码。"""
    for key, value in record.entries:
        if key == name:
            return value
    _fail(_SCHEMA)


def _entry_key(entry: tuple[str, CanonicalValue]) -> bytes:
    """参数：内部固定条目；返回：UTF8键；异常：非法Unicode交由F0拒绝。"""
    return entry[0].encode("utf-8", errors="strict")


def _record(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """参数：内部完整固定条目；返回：F0严格键序record；异常：F0固定错误。"""
    return CanonicalRecord(tuple(sorted(entries, key=_entry_key)))


def _keys(fields: tuple[_Field, ...]) -> tuple[str, ...]:
    """参数：固定字段表；返回：其已排序完整键；异常：无。"""
    return tuple(item.name for item in fields)


def _select(record: CanonicalRecord, names: tuple[str, ...]) -> CanonicalRecord:
    """参数：record与固定列投影；返回：完整F0投影；异常：缺键固定拒绝。"""
    return _record(tuple((name, _get(record, name)) for name in names))


def _text(value: CanonicalValue, maximum: int) -> str:
    """参数：声明值/字符界；返回：未修改原文；异常：类型/范围或非规范文本固定拒绝。"""
    if type(value) is not str:
        _fail(_TYPE)
    if not value or len(value) > maximum or "\x00" in value or value != value.strip():
        _fail(_RANGE)
    valid_utf8 = True
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        valid_utf8 = False
    if not valid_utf8 or unicodedata.normalize("NFC", value) != value:
        _fail(_RANGE)
    return value


def _integer(value: CanonicalValue, minimum: int, maximum: int) -> int:
    """参数：F0值与闭区间；返回：exact整数；异常：非exact词元/越界固定拒绝。"""
    if type(value) is not CanonicalInteger:
        _fail(_TYPE)
    result: int | None = None
    try:
        result = canonical.require_bounded_integer(value, minimum=minimum, maximum=maximum)
    except ValueError:
        pass
    if result is None:
        _fail(_RANGE)
    return result


def _check_field(value: CanonicalValue, rule: _Field) -> None:
    """参数：值与固定列规则；返回：无；异常：不作转换/default，非法即固定拒绝。"""
    if value is None:
        if not rule.nullable:
            _fail(_TYPE)
        return
    if rule.kind == "bool":
        if type(value) is not bool:
            _fail(_TYPE)
    elif rule.kind == "text":
        _text(value, rule.max_chars)
    elif rule.kind == "hash":
        if _HASH_PATTERN.fullmatch(_text(value, 64)) is None:
            _fail(_RANGE)
    elif rule.kind == "uuid":
        text = _text(value, 36)
        parsed: UUID | None = None
        try:
            parsed = UUID(text)
        except ValueError:
            pass
        if parsed is None or str(parsed) != text:
            _fail(_RANGE)
    elif rule.kind == "i4":
        _integer(value, _I4_MIN, _I4_MAX)
    elif rule.kind == "v4":
        _integer(value, 1, _I4_MAX)
    elif rule.kind == "v8":
        _integer(value, 1, _I8_MAX)
    elif rule.kind == "count":
        _integer(value, 0, _I4_MAX)
    elif rule.kind == "delta":
        _integer(value, -_QUANTITY_MAX, _QUANTITY_MAX)
    elif rule.kind == "lot":
        _integer(value, 1, _QUANTITY_MAX)
    else:
        _integer(value, 0, _QUANTITY_MAX)


def _validate_record(value: CanonicalValue, fields: tuple[_Field, ...]) -> CanonicalRecord:
    """参数：闭合语法值/固定schema；返回：exact已核record；异常：固定type/schema/range码。"""
    if type(value) is not CanonicalRecord:
        _fail(_TYPE)
    record: CanonicalRecord | None = None
    try:
        record = canonical.require_record_keys(value, _keys(fields))
    except (ValueError, UnicodeError):
        pass
    if record is None:
        _fail(_SCHEMA)
    for rule in fields:
        _check_field(_get(record, rule.name), rule)
    return record


def _same(left: CanonicalRecord, right: CanonicalRecord, names: tuple[str, ...]) -> None:
    """参数：两record及固定交集；返回：无；异常：任一逐值不同固定link码，不覆盖。"""
    for name in names:
        if _get(left, name) != _get(right, name):
            _fail(_LINK)


def _parse(raw: bytes, bounds: _Bounds) -> CanonicalValue:
    """参数：bytes与四显式界；返回：原F0有界树；异常：固定bounds码，无原异常文本。"""
    result: CanonicalValue = None
    valid = True
    try:
        result = canonical.parse_canonical_json(
            raw, max_bytes=bounds.max_bytes, max_nodes=bounds.max_nodes,
            max_depth=bounds.max_depth, max_array_items=bounds.max_array_items,
        )
    except (ValueError, UnicodeError, RecursionError):
        valid = False
    if not valid:
        _fail(_BOUNDS_ERROR)
    return result


def _digest(domain: _Domain, content: CanonicalValue) -> CanonicalDigestV1:
    """参数：固定domain与已闭合内容；返回：NEW前像及SHA；异常：显式预算或F0失败固定拒绝。"""
    bounds = _BOUNDS[domain]
    envelope = _record((
        ("content", content), ("domain", _DOMAIN_PREFIX + domain),
        ("version", CanonicalInteger(_VERSION_LEXEME)),
    ))
    raw: bytes | None = None
    try:
        raw = canonical.encode_canonical_json(envelope, max_bytes=bounds.max_bytes)
    except (ValueError, UnicodeError, RecursionError):
        pass
    if raw is None:
        _fail(_BOUNDS_ERROR)
    _parse(raw, bounds)
    return CanonicalDigestV1(domain, raw, sha256(raw).hexdigest())


def _read_digest(value: CanonicalDigestV1, domain: _Domain) -> CanonicalValue:
    """参数：可外来伪造的值/固定domain；返回：新bounded解码内容；异常：任一绑定错固定拒绝。"""
    if type(value) is not CanonicalDigestV1 or type(value.domain) is not str or value.domain != domain:
        _fail(_TYPE)
    if type(value.canonical_bytes) is not bytes:
        _fail(_TYPE)
    if not value.canonical_bytes or len(value.canonical_bytes) > _BOUNDS[domain].max_bytes:
        _fail(_BOUNDS_ERROR)
    digest_text = _text(value.sha256, 64)
    if _HASH_PATTERN.fullmatch(digest_text) is None or sha256(value.canonical_bytes).hexdigest() != digest_text:
        _fail(_DIGEST_ERROR)
    decoded = _parse(value.canonical_bytes, _BOUNDS[domain])
    if type(decoded) is not CanonicalRecord:
        _fail(_SCHEMA)
    envelope: CanonicalRecord | None = None
    try:
        envelope = canonical.require_record_keys(decoded, ("content", "domain", "version"))
    except (ValueError, UnicodeError):
        pass
    if envelope is None or _get(envelope, "domain") != _DOMAIN_PREFIX + domain:
        _fail(_DIGEST_ERROR)
    version = _get(envelope, "version")
    if type(version) is not CanonicalInteger or version.lexeme != _VERSION_LEXEME:
        _fail(_DIGEST_ERROR)
    return _get(envelope, "content")


def _array(value: CanonicalValue, count: int) -> tuple[CanonicalValue, ...]:
    """参数：F0值与确切人口；返回：原不可变items；异常：非array/人口错固定拒绝。"""
    if type(value) is not CanonicalArray or type(value.items) is not tuple or len(value.items) != count:
        _fail(_POPULATION)
    return value.items


def _container(value: CanonicalValue) -> CanonicalRecord:
    """参数：manifest/fingerprint内容；返回：仅anchor/items容器；异常：schema固定拒绝。"""
    if type(value) is not CanonicalRecord:
        _fail(_TYPE)
    result: CanonicalRecord | None = None
    try:
        result = canonical.require_record_keys(value, ("anchor", "items"))
    except (ValueError, UnicodeError):
        pass
    if result is None:
        _fail(_SCHEMA)
    return result


def _identity_key(record: CanonicalRecord, names: tuple[str, ...]) -> tuple[str, ...]:
    """参数：已验证record/固定身份列；返回：完整可hash词元tuple；异常：非身份标量固定拒绝。"""
    parts: list[str] = []
    for name in names:
        value = _get(record, name)
        if type(value) is str:
            parts.append(value)
        elif type(value) is CanonicalInteger:
            parts.append(value.lexeme)
        else:
            _fail(_TYPE)
    return tuple(parts)


def _ordinal(record: CanonicalRecord) -> int:
    """参数：含baseline ordinal的已核record；返回：原int4数值；异常：固定整数错误。"""
    return _integer(_get(record, "baseline_line_ordinal"), _I4_MIN, _I4_MAX)


def _line_ordinal(data: _LineData) -> int:
    """参数：局部line数据；返回：原baseline ordinal；异常：固定整数错误。"""
    return _ordinal(data.line)


def _population(records: tuple[CanonicalRecord, ...]) -> None:
    """参数：完整有序成员；返回：无；异常：重复/非严格业务序/错误ordinal继承固定拒绝。"""
    ordinals: set[int] = set()
    units: set[str] = set()
    members: set[tuple[str, ...]] = set()
    securities: set[str] = set()
    previous: int | None = None
    for record in records:
        ordinal = _ordinal(record)
        unit = _text(_get(record, "unit_id"), 36)
        member = _identity_key(record, _MEMBER_KEYS)
        security = _text(_get(record, "security_id"), 36)
        if ordinal in ordinals or unit in units or member in members or security in securities:
            _fail(_POPULATION)
        if previous is not None and ordinal <= previous:
            _fail(_POPULATION)
        ordinals.add(ordinal)
        units.add(unit)
        members.add(member)
        securities.add(security)
        previous = ordinal


def _treatment_population(records: tuple[CanonicalRecord, ...]) -> None:
    """参数：同S的T声明；返回：无；异常：同treatment身份不得以异版本/内容重用。"""
    identities: set[str] = set()
    for record in records:
        identity = _text(_get(record, "treatment_line_id"), 36)
        if identity in identities:
            _fail(_POPULATION)
        identities.add(identity)


def _check_count(count: int) -> None:
    """参数：声明人口数；返回：无；异常：空或超过固定上限拒绝，不截断。"""
    if not 1 <= count <= _MAX_POPULATION:
        _fail(_POPULATION)


def _counts(record: CanonicalRecord, count: int) -> None:
    """参数：显式分类count与已核N；返回：无；异常：超界拒绝，不推导native分类。"""
    for name in _COUNTER_KEYS:
        _integer(_get(record, name), 0, count)


def _line_links(treatment: CanonicalRecord, line: CanonicalRecord, digest_text: str | None) -> None:
    """参数：T/L 声明及可选已算 T 摘要。无返回，引用、原数量或序号不符时固定拒绝。"""
    _same(treatment, line, _SHARED_LINE_KEYS)
    _same(treatment, line, _TREATMENT_ID_KEYS)
    _same(treatment, line, _LINE_QUANTITY_ECHO_KEYS)
    if _get(line, "line_ordinal") != _get(line, "baseline_line_ordinal"):
        _fail(_LINK)
    if digest_text is not None and _get(line, "treatment_line_sha256") != digest_text:
        _fail(_LINK)


def construct_treatment_content_v1(content: CanonicalValue) -> CanonicalDigestV1:
    """参数：明确给定T53声明；返回：NEW纯摘要；异常：schema/type/range/bounds拒绝，不认证来源。"""
    return _digest("treatment-content", _validate_record(content, _TREATMENT_FIELDS))


def construct_line_content_v1(
    content: CanonicalValue, *, treatment: CanonicalDigestV1,
) -> CanonicalDigestV1:
    """参数：L35及可外来构造的T值；返回：重新核绑定的line摘要；异常：固定guard拒绝。"""
    treatment_record = _validate_record(_read_digest(treatment, "treatment-content"), _TREATMENT_FIELDS)
    line = _validate_record(content, _LINE_FIELDS)
    _line_links(treatment_record, line, treatment.sha256)
    return _digest("line-content", line)


def _manifests(
    anchor: CanonicalRecord, lines: tuple[CanonicalRecord, ...], line_digests: tuple[str, ...],
) -> PopulationManifestsV1:
    """参数：已核完整S/原序摘要；返回：四全数组manifest；异常：F0/预算固定拒绝。"""
    manifest_anchor = _select(anchor, _MANIFEST_ANCHOR_KEYS)
    units: tuple[CanonicalValue, ...] = tuple(_select(line, _U5_KEYS) for line in lines)
    securities: tuple[CanonicalValue, ...] = tuple(_get(line, "security_id") for line in lines)
    baseline_treatment: tuple[CanonicalValue, ...] = tuple(_select(line, _BASELINE_TREATMENT_KEYS) for line in lines)
    line_items: tuple[CanonicalValue, ...] = tuple(
        _record((("line_ordinal", _get(line, "line_ordinal")), ("line_sha256", digest_text)))
        for line, digest_text in zip(lines, line_digests, strict=True)
    )
    return PopulationManifestsV1(
        _digest("units", _record((("anchor", manifest_anchor), ("items", CanonicalArray(units))))),
        _digest("securities", _record((("anchor", manifest_anchor), ("items", CanonicalArray(securities))))),
        _digest("baseline-treatment", _record((("anchor", manifest_anchor), ("items", CanonicalArray(baseline_treatment))))),
        _digest("lines", _record((("anchor", manifest_anchor), ("items", CanonicalArray(line_items))))),
    )


def _fingerprint_items(anchor: CanonicalRecord, items: tuple[CanonicalRecord, ...]) -> CanonicalDigestV1:
    """参数：本次已核且同序的anchor/完整entry；返回：唯一输入前像；异常：沿原F0预算拒绝。"""
    return _digest("proposal-input", _record((("anchor", anchor), ("items", CanonicalArray(items)))))


def _fingerprint(anchor: CanonicalRecord, rows: tuple[_LineData, ...]) -> CanonicalDigestV1:
    """参数：真实含义未认证的固定anchor/完整声明；返回：输入摘要，不含本次新ID；异常：预算拒绝。"""
    items: tuple[CanonicalRecord, ...] = tuple(
        _record((("risk_input", row.risk_input), ("treatment_source", _select(row.treatment, _TREATMENT_SOURCE_KEYS))))
        for row in rows
    )
    return _fingerprint_items(anchor, items)


def _source_entry(value: CanonicalValue) -> CanonicalRecord:
    """参数：单个source-only声明；返回：两键及source47/risk4已核record；异常：固定类型/schema码。"""
    if type(value) is not CanonicalRecord:
        _fail(_TYPE)
    result: CanonicalRecord | None = None
    try:
        result = canonical.require_record_keys(value, ("risk_input", "treatment_source"))
    except (ValueError, UnicodeError):
        pass
    if result is None:
        _fail(_SCHEMA)
    _validate_record(_get(result, "treatment_source"), _TREATMENT_SOURCE_FIELDS)
    _validate_record(_get(result, "risk_input"), _RISK_INPUT_FIELDS)
    return result


def _source_entry_ordinal(entry: CanonicalRecord) -> int:
    """参数：已核两键entry；返回：其source原int4 ordinal；异常：固定类型/整数码。"""
    source = _get(entry, "treatment_source")
    if type(source) is not CanonicalRecord:
        _fail(_TYPE)
    return _ordinal(source)


def construct_proposal_input_fingerprint_v1(
    source_anchor: CanonicalRecord,
    expected_members: tuple[CanonicalRecord, ...],
    entries: tuple[CanonicalRecord, ...],
) -> CanonicalDigestV1:
    """参数：anchor20、完整expected10人口、source47/risk4配对声明；返回：NEW pre-ID纯输入摘要。

    异常：schema/type/range/完整人口/link/预算固定拒绝，不回显输入。
    不分配本次T/P/R身份、不构造T/L/P、不认证真实source或risk配对；expected只参与校验。
    """
    anchor = _validate_record(source_anchor, _ANCHOR_FIELDS)
    if type(expected_members) is not tuple or type(entries) is not tuple:
        _fail(_TYPE)
    count = len(entries)
    _check_count(count)
    if len(expected_members) != count:
        _fail(_POPULATION)
    expected = tuple(_validate_record(member, _EXPECTED_FIELDS) for member in expected_members)
    expected = tuple(sorted(expected, key=_ordinal))
    _population(expected)
    # 排序的是整个配对entry，不能分别重排risk和source后再拼接。
    ordered = tuple(sorted((_source_entry(entry) for entry in entries), key=_source_entry_ordinal))
    sources: list[CanonicalRecord] = []
    for entry in ordered:
        source = _get(entry, "treatment_source")
        if type(source) is not CanonicalRecord:
            _fail(_TYPE)
        sources.append(source)
    _population(tuple(sources))
    for member, source in zip(expected, sources, strict=True):
        _same(anchor, source, _MANIFEST_ANCHOR_KEYS)
        _same(anchor, member, _B3_KEYS)
        _same(member, source, _MEMBER_KEYS)
    return _fingerprint_items(anchor, ordered)


def _header(
    seed: CanonicalRecord, manifests: PopulationManifestsV1, fingerprint: CanonicalDigestV1, count: int,
) -> CanonicalDigestV1:
    """参数：必给seed和内部fresh计算值；返回：final P；异常：schema或预算固定拒绝，不定state。"""
    entries: tuple[tuple[str, CanonicalValue], ...] = seed.entries + (
        ("input_fingerprint", fingerprint.sha256),
        ("unit_manifest_root_sha256", manifests.units.sha256),
        ("security_manifest_root_sha256", manifests.securities.sha256),
        ("baseline_treatment_root_sha256", manifests.baseline_treatment.sha256),
        ("proposal_line_root_sha256", manifests.lines.sha256),
        ("expected_line_count", CanonicalInteger(str(count))),
    )
    return _digest("proposal-content", _validate_record(_record(entries), _PROPOSAL_FIELDS))


def construct_proposal_v1(
    source_anchor: CanonicalRecord,
    proposal_seed: CanonicalRecord,
    expected_members: tuple[CanonicalRecord, ...],
    entries: tuple[PopulationLineInputV1, ...],
) -> ProposalConstructionV1:
    """参数：四个显式必给声明；返回：九domain中proposal闭包；异常：完整S/COMMON17/link固定拒绝。

    仅核声明人口；不认证expected_members就是完整原生source，也不分配身份或判policy。
    """
    anchor = _validate_record(source_anchor, _ANCHOR_FIELDS)
    seed = _validate_record(proposal_seed, _SEED_FIELDS)
    # COMMON17必须在本入口任何前像/hash之前核，不覆盖任一侧。
    _same(anchor, seed, _COMMON17_KEYS)
    if type(expected_members) is not tuple or type(entries) is not tuple:
        _fail(_TYPE)
    count = len(entries)
    _check_count(count)
    if len(expected_members) != count:
        _fail(_POPULATION)
    _counts(seed, count)
    expected = tuple(_validate_record(member, _EXPECTED_FIELDS) for member in expected_members)
    expected = tuple(sorted(expected, key=_ordinal))
    _population(expected)
    rows: list[_LineData] = []
    for entry in entries:
        if type(entry) is not PopulationLineInputV1:
            _fail(_TYPE)
        treatment = _validate_record(entry.treatment_content, _TREATMENT_FIELDS)
        line = _validate_record(entry.line_content, _LINE_FIELDS)
        risk_input = _validate_record(entry.risk_input, _RISK_INPUT_FIELDS)
        _same(anchor, treatment, _MANIFEST_ANCHOR_KEYS)
        _same(seed, line, _P2_KEYS)
        _line_links(treatment, line, None)
        rows.append(_LineData(treatment, line, risk_input))
    ordered = tuple(sorted(rows, key=_line_ordinal))
    lines = tuple(row.line for row in ordered)
    _population(lines)
    _treatment_population(tuple(row.treatment for row in ordered))
    for expected_member, line in zip(expected, lines, strict=True):
        _same(anchor, expected_member, _B3_KEYS)
        _same(expected_member, line, _MEMBER_KEYS)
    # 先核完完整S/身份，再计算任何T或line摘要。
    treatments = tuple(construct_treatment_content_v1(row.treatment) for row in ordered)
    line_values = tuple(
        construct_line_content_v1(row.line, treatment=treatment)
        for row, treatment in zip(ordered, treatments, strict=True)
    )
    manifests = _manifests(anchor, lines, tuple(value.sha256 for value in line_values))
    fingerprint = _fingerprint(anchor, ordered)
    proposal = _header(seed, manifests, fingerprint, count)
    return ProposalConstructionV1(treatments, line_values, manifests, fingerprint, proposal)


def _match_digest(actual: CanonicalDigestV1, expected: CanonicalDigestV1) -> None:
    """参数：外来与fresh期待值；返回：无；异常：先bounded复核，再拒绝任何字节/摘要差异。"""
    _read_digest(actual, expected.domain)
    if actual.canonical_bytes != expected.canonical_bytes or actual.sha256 != expected.sha256:
        _fail(_LINK)


def _revalidate_proposal(value: ProposalConstructionV1) -> _ProposalData:
    """参数：可手工伪造的proposal值；返回：本次局部decoded数据；异常：全部图/预算/link固定拒绝。

    一次O(N)完整复核；私有结果仅留在同次调用，不是公共trusted/cache token。
    """
    if type(value) is not ProposalConstructionV1 or type(value.manifests) is not PopulationManifestsV1:
        _fail(_TYPE)
    if type(value.ordered_treatments) is not tuple or type(value.ordered_lines) is not tuple:
        _fail(_TYPE)
    count = len(value.ordered_lines)
    _check_count(count)
    if len(value.ordered_treatments) != count:
        _fail(_POPULATION)
    header = _validate_record(_read_digest(value.proposal, "proposal-content"), _PROPOSAL_FIELDS)
    if _integer(_get(header, "expected_line_count"), 1, _MAX_POPULATION) != count:
        _fail(_POPULATION)
    _counts(header, count)
    fingerprint = _container(_read_digest(value.input_fingerprint, "proposal-input"))
    anchor = _validate_record(_get(fingerprint, "anchor"), _ANCHOR_FIELDS)
    _same(anchor, header, _COMMON17_KEYS)
    if _get(header, "input_fingerprint") != value.input_fingerprint.sha256:
        _fail(_LINK)
    source_items = _array(_get(fingerprint, "items"), count)
    treatments = tuple(
        _validate_record(_read_digest(item, "treatment-content"), _TREATMENT_FIELDS)
        for item in value.ordered_treatments
    )
    lines = tuple(
        _validate_record(_read_digest(item, "line-content"), _LINE_FIELDS)
        for item in value.ordered_lines
    )
    _population(lines)
    _treatment_population(treatments)
    risk_inputs: list[CanonicalRecord] = []
    for treatment, line, treatment_value, source in zip(
        treatments, lines, value.ordered_treatments, source_items, strict=True,
    ):
        if type(source) is not CanonicalRecord:
            _fail(_TYPE)
        source_record: CanonicalRecord | None = None
        try:
            source_record = canonical.require_record_keys(source, ("risk_input", "treatment_source"))
        except (ValueError, UnicodeError):
            pass
        if source_record is None:
            _fail(_SCHEMA)
        declared_source = _validate_record(_get(source_record, "treatment_source"), _TREATMENT_SOURCE_FIELDS)
        if declared_source != _select(treatment, _TREATMENT_SOURCE_KEYS):
            _fail(_LINK)
        _same(anchor, treatment, _MANIFEST_ANCHOR_KEYS)
        _same(header, line, _P2_KEYS)
        _line_links(treatment, line, treatment_value.sha256)
        risk_inputs.append(_validate_record(_get(source_record, "risk_input"), _RISK_INPUT_FIELDS))
    line_hashes = tuple(item.sha256 for item in value.ordered_lines)
    expected_manifests = _manifests(anchor, lines, line_hashes)
    _match_digest(value.manifests.units, expected_manifests.units)
    _match_digest(value.manifests.securities, expected_manifests.securities)
    _match_digest(value.manifests.baseline_treatment, expected_manifests.baseline_treatment)
    _match_digest(value.manifests.lines, expected_manifests.lines)
    rows = tuple(_LineData(treatment, line, risk) for treatment, line, risk in zip(treatments, lines, risk_inputs, strict=True))
    expected_fingerprint = _fingerprint(anchor, rows)
    _match_digest(value.input_fingerprint, expected_fingerprint)
    expected_header = _header(_select(header, _keys(_SEED_FIELDS)), expected_manifests, expected_fingerprint, count)
    _match_digest(value.proposal, expected_header)
    return _ProposalData(header, value.proposal.sha256, lines, line_hashes, tuple(risk_inputs))


def _risk_index(record: CanonicalRecord, lookup: dict[tuple[str, ...], int]) -> int:
    """参数：R40及本次完整成员索引；返回：确切S位置；异常：无匹配完整U5/B5则拒绝。"""
    index = lookup.get(_identity_key(record, _MEMBER_KEYS))
    if index is None:
        _fail(_LINK)
    return index


def _risk_digest(record: CanonicalRecord, proposal: _ProposalData, index: int) -> CanonicalDigestV1:
    """参数：已核R40、本次重核提案和成员位置；返回：风险摘要；异常：提案行同名字段、引用或四项风险输入不一致时拒绝。"""
    line = proposal.lines[index]
    _same(record, line, _RISK_LINE_KEYS)
    if _get(record, "proposal_sha256") != proposal.proposal_sha256:
        _fail(_LINK)
    if _get(record, "proposal_line_ordinal") != _get(line, "line_ordinal"):
        _fail(_LINK)
    if _get(record, "proposal_line_sha256") != proposal.line_sha256s[index]:
        _fail(_LINK)
    # LINK01：同完整U5/B5、同已核业务顺序，不能仅凭数组下标或security猜配。
    _same(record, proposal.risk_inputs[index], _keys(_RISK_INPUT_FIELDS))
    return _digest("risk-content", record)


def construct_risk_content_v1(
    content: CanonicalValue, *, proposal: ProposalConstructionV1,
) -> CanonicalDigestV1:
    """参数：R40声明与外来proposal；返回：NEW risk摘要；异常：bounded复核与四输入/link错拒绝。

    不判断risk policy或verdict是否真实/批准。
    """
    verified = _revalidate_proposal(proposal)
    record = _validate_record(content, _RISK_FIELDS)
    lookup = {_identity_key(line, _MEMBER_KEYS): index for index, line in enumerate(verified.lines)}
    return _risk_digest(record, verified, _risk_index(record, lookup))


def construct_risk_population_v1(
    contents: tuple[CanonicalRecord, ...], *, proposal: ProposalConstructionV1,
) -> tuple[CanonicalDigestV1, ...]:
    """参数：显式完整risk声明tuple及proposal；返回：同S顺序risk摘要；异常：缺多、成员或verdict ID重复、link或预算拒绝。

    整份proposal只bounded复核一次，私有helper逐risk做同样LINK01，避免O(N²)。
    """
    verified = _revalidate_proposal(proposal)
    if type(contents) is not tuple:
        _fail(_TYPE)
    count = len(verified.lines)
    if len(contents) != count:
        _fail(_POPULATION)
    lookup = {_identity_key(line, _MEMBER_KEYS): index for index, line in enumerate(verified.lines)}
    results: dict[int, CanonicalDigestV1] = {}
    risk_ids: set[str] = set()
    for content in contents:
        record = _validate_record(content, _RISK_FIELDS)
        index = _risk_index(record, lookup)
        if index in results:
            _fail(_POPULATION)
        digest = _risk_digest(record, verified, index)
        risk_id = _text(_get(record, "risk_verdict_id"), 36)
        if risk_id in risk_ids:
            _fail(_POPULATION)
        risk_ids.add(risk_id)
        results[index] = digest
    if len(results) != count:
        _fail(_POPULATION)
    return tuple(results[index] for index in range(count))
