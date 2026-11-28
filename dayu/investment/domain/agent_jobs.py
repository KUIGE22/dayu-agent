"""Investment 的 Agent F0 纯值与显式 canonical 投影。

只依赖 stdlib、native jobs 与 neutral 合同。值的合法性不证明 accepted
snapshot/seal、PG 授权、预算 HOLD 或 provider 效果；这些仍由真实 owner 接纳。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from dayu.contracts.agent_canonical_json import (
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
    encode_canonical_json,
    parse_canonical_json,
    require_bounded_integer,
    require_record_keys,
)
from dayu.contracts.agent_execution import (
    HostInvocationOutcomeV1,
    ProviderLifecycleStateV1,
    ProviderObservationAuthorityV1,
    ProviderOperationIdentityStateV1,
    ProviderSendAuthorityV1,
    ReceiptEntryV1,
    ReceiptSetV1,
    ResultEvidenceV1,
    RunOutcomeEnvelopeV1,
    SinkKeyInputV1,
    UsageKindV1,
    encode_provider_send_authority_v1,
    encode_run_provider_receipt_v1,
    hash_run_provider_receipt_v1,
    hash_sink_key_input_v1,
    parse_outcome_document_body_v1,
    parse_provider_send_authority_v1,
    parse_receipt_set_v1,
    parse_run_outcome_envelope_v1,
    parse_run_provider_receipt_v1,
    parse_usage_observation_v1,
    provider_operation_identity_sha256_v1,
)
from dayu.investment.domain.jobs import (
    AuthorizedAgentRunV1,
    AgentRunOutcomeCommitRecordV1,
    AgentRunOutcomeCommitRequestV1,
    CanonicalJobDocument,
    JobExecutionRequest,
    JobHandlerDescriptor,
    JobInputError,
    agent_authorization_decision_sha256_v1,
)
from dayu.investment.domain.identifiers import TenantId

_I63_MAX = 9223372036854775807
_V32_MAX = 2147483647
_TIME_MAX = 253402300799999999
_STATIC_LIMIT = 1048576
_INTENT_LIMIT = 65536
_NATIVE_LIMIT = 65536
# 单个 native body 的 Base64 projection 可大于 body 的准入容量。
_NATIVE_TRANSPORT_LIMIT = 4 * ((_NATIVE_LIMIT + 2) // 3) + 6 * 96 + 256
_HASH = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_UUID = re.compile(r"[0-9a-f]{32}\Z", re.ASCII)
_CURRENCY = re.compile(r"[A-Z]{3}\Z", re.ASCII)


def _integer(value: int, minimum: int = 1, maximum: int = _I63_MAX) -> CanonicalInteger:
    """验证 exact integer 并产生确定语法节点。

    Args:
        value: 整数。
        minimum: 闭区间下界。
        maximum: 闭区间上界。
    Returns:
        最短十进制节点。
    Raises:
        ValueError: 类型或边界不合法。
    """
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid Agent integer")
    return CanonicalInteger(str(value))


def _uuid(value: UUID) -> str:
    """验证 exact UUID 并投影为原始十六字节的 lowerhex。

    Args:
        value: UUID 值。
    Returns:
        三十二字符 lowerhex。
    Raises:
        ValueError: 类型不合法。
    """
    if type(value) is not UUID:
        raise ValueError("Invalid Agent UUID")
    return value.hex


def _hash(value: str) -> str:
    """验证 lowerhex64，摘要本身不是授权。

    Args:
        value: 原始摘要。
    Returns:
        原始摘要。
    Raises:
        ValueError: 类型或格式不合法。
    """
    if type(value) is not str or _HASH.fullmatch(value) is None:
        raise ValueError("Invalid Agent hash")
    return value


def _text(value: str, maximum: int) -> str:
    """验证非空、无 NUL/首尾空白的 NFC UTF8 文本。

    Args:
        value: 原始文本。
        maximum: 最大 UTF8 字节。
    Returns:
        原始文本。
    Raises:
        ValueError: 类型、编码或边界不合法。
    """
    if (
        type(value) is not str
        or "\0" in value
        or value.strip() != value
        or unicodedata.normalize("NFC", value) != value
    ):
        raise ValueError("Invalid Agent text")
    try:
        size = len(value.encode("utf-8", errors="strict"))
    except UnicodeError as error:
        raise ValueError("Invalid Agent UTF8") from error
    if not 1 <= size <= maximum:
        raise ValueError("Invalid Agent text bound")
    return value


def _record(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """排序显式字段；调用方固定键集，不接收任意业务 payload。

    Args:
        entries: 本模块具名记录的字段。
    Returns:
        严格规范记录。
    Raises:
        ValueError: 键重复或节点类型不合法。
    """
    return CanonicalRecord(tuple(sorted(entries, key=lambda entry: entry[0].encode("utf-8"))))


def _closed_record(value: CanonicalValue, keys: tuple[str, ...]) -> CanonicalRecord:
    """将源代码声明的 ASCII 键集排序后交给 C0，不改变输入 wire 顺序。

    Args:
        value: 已按原 bytes 解析的严格节点。
        keys: 本模块源代码固定的完整键集。
    Returns:
        C0 验证的原始记录。
    Raises:
        ValueError: wire 顺序、missing/extra、重复声明或节点类型不合法。
    """
    return require_record_keys(value, tuple(sorted(keys)))


def _fields(value: CanonicalValue, keys: tuple[str, ...]) -> dict[str, CanonicalValue]:
    """收窄闭合节点并要求完整显式键集。

    Args:
        value: 原始语法节点。
        keys: 唯一合法键集。
    Returns:
        已收窄字段。
    Raises:
        ValueError: missing/extra 或类型不合法。
    """
    return dict(_closed_record(value, keys).entries)


def _read_text(value: CanonicalValue) -> str:
    """收窄精确字符串。

    Args:
        value: 语法节点。
    Returns:
        原始字符串。
    Raises:
        ValueError: 节点不是 exact str。
    """
    if type(value) is not str:
        raise ValueError("Expected Agent text")
    return value


def _read_uuid(value: CanonicalValue) -> UUID:
    """读取精确三十二字符 lowerhex UUID。

    Args:
        value: 语法节点。
    Returns:
        exact UUID。
    Raises:
        ValueError: 类型或规范表示不合法。
    """
    text = _read_text(value)
    if _UUID.fullmatch(text) is None:
        raise ValueError("Invalid Agent wire UUID")
    return UUID(hex=text)


def _read_integer(value: CanonicalValue, minimum: int = 1, maximum: int = _I63_MAX) -> int:
    """读取 exact bounded integer，不让 bool 经整数入口。

    Args:
        value: 语法节点。
        minimum: 下界。
        maximum: 上界。
    Returns:
        严格整数。
    Raises:
        ValueError: 类型或范围不合法。
    """
    return require_bounded_integer(value, minimum=minimum, maximum=maximum)


def _bytes(value: bytes, maximum: int) -> str:
    """将实际有界 bytes 投影为标准 padded Base64。

    Args:
        value: 原始 bytes。
        maximum: body 最大容量。
    Returns:
        Base64 文本。
    Raises:
        ValueError: 类型或容量不合法。
    """
    if type(value) is not bytes or len(value) > maximum:
        raise ValueError("Invalid Agent bytes")
    return base64.b64encode(value).decode("ascii")


def _read_bytes(value: CanonicalValue, maximum: int) -> bytes:
    """读取标准 Base64，验证解码再编码逐字相等。

    Args:
        value: 语法节点。
        maximum: body 最大容量。
    Returns:
        原始 bytes。
    Raises:
        ValueError: Base64、类型或容量不合法。
    """
    text = _read_text(value)
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("Invalid Agent Base64") from error
    if _bytes(raw, maximum) != text:
        raise ValueError("Noncanonical Agent Base64")
    return raw


def _domain_hash(domain: str, raw: bytes) -> str:
    """计算模块内具名固定 domain 的摘要。

    Args:
        domain: 具名固定 ASCII domain。
        raw: 已校验的完整规范 bytes。
    Returns:
        lowerhex64。
    Raises:
        UnicodeError: 编码错误，内部固定 domain 不应触发。
    """
    return hashlib.sha256(domain.encode("ascii") + b"\0" + raw).hexdigest()


def _currency(value: str) -> str:
    """验证独立三字母 currency，不推断账户事实。

    Args:
        value: 原始 currency。
    Returns:
        原始 currency。
    Raises:
        ValueError: 类型或格式不合法。
    """
    if type(value) is not str or _CURRENCY.fullmatch(value) is None:
        raise ValueError("Invalid Agent currency")
    return value


@dataclass(frozen=True, slots=True)
class ExperimentKeyV1:
    """ExperimentKeyV1 完整不可变键；不从摘要重建父事实。"""

    experiment_id: UUID
    experiment_version: int
    experiment_config_sha256: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_experiment_key_v1(self)


def _node_experiment_key_v1(value: ExperimentKeyV1) -> CanonicalRecord:
    """构造 ExperimentKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not ExperimentKeyV1:
        raise ValueError("Expected exact ExperimentKeyV1")
    result = _record(
        (
            ("experiment_id", _uuid(value.experiment_id)),
            ("experiment_version", _integer(value.experiment_version)),
            ("experiment_config_sha256", _hash(value.experiment_config_sha256)),
        )
    )
    return result


def _parse_experiment_key_v1_node(value: CanonicalValue) -> ExperimentKeyV1:
    """从闭合键集读取 ExperimentKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "experiment_id",
            "experiment_version",
            "experiment_config_sha256",
        ),
    )
    return ExperimentKeyV1(
        experiment_id=_read_uuid(f["experiment_id"]),
        experiment_version=_read_integer(f["experiment_version"]),
        experiment_config_sha256=_read_text(f["experiment_config_sha256"]),
    )


def encode_experiment_key_v1(value: ExperimentKeyV1) -> bytes:
    """编码 ExperimentKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_experiment_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_experiment_key_v1(raw: bytes) -> ExperimentKeyV1:
    """严格读取 ExperimentKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_experiment_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class DecisionKeyV1:
    """DecisionKeyV1 完整不可变键；不从摘要重建父事实。"""

    decision_batch_id: UUID
    decision_batch_version: int
    decision_batch_sha256: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_decision_key_v1(self)


def _node_decision_key_v1(value: DecisionKeyV1) -> CanonicalRecord:
    """构造 DecisionKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not DecisionKeyV1:
        raise ValueError("Expected exact DecisionKeyV1")
    result = _record(
        (
            ("decision_batch_id", _uuid(value.decision_batch_id)),
            ("decision_batch_version", _integer(value.decision_batch_version)),
            ("decision_batch_sha256", _hash(value.decision_batch_sha256)),
        )
    )
    return result


def _parse_decision_key_v1_node(value: CanonicalValue) -> DecisionKeyV1:
    """从闭合键集读取 DecisionKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "decision_batch_id",
            "decision_batch_version",
            "decision_batch_sha256",
        ),
    )
    return DecisionKeyV1(
        decision_batch_id=_read_uuid(f["decision_batch_id"]),
        decision_batch_version=_read_integer(f["decision_batch_version"]),
        decision_batch_sha256=_read_text(f["decision_batch_sha256"]),
    )


def encode_decision_key_v1(value: DecisionKeyV1) -> bytes:
    """编码 DecisionKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_decision_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_decision_key_v1(raw: bytes) -> DecisionKeyV1:
    """严格读取 DecisionKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_decision_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class UnitKeyV1:
    """UnitKeyV1 完整不可变键；不从摘要重建父事实。"""

    unit_id: UUID
    unit_version: int
    unit_sha256: str
    candidate_id: UUID
    security_id: UUID

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_unit_key_v1(self)


def _node_unit_key_v1(value: UnitKeyV1) -> CanonicalRecord:
    """构造 UnitKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not UnitKeyV1:
        raise ValueError("Expected exact UnitKeyV1")
    result = _record(
        (
            ("unit_id", _uuid(value.unit_id)),
            ("unit_version", _integer(value.unit_version)),
            ("unit_sha256", _hash(value.unit_sha256)),
            ("candidate_id", _uuid(value.candidate_id)),
            ("security_id", _uuid(value.security_id)),
        )
    )
    return result


def _parse_unit_key_v1_node(value: CanonicalValue) -> UnitKeyV1:
    """从闭合键集读取 UnitKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "unit_id",
            "unit_version",
            "unit_sha256",
            "candidate_id",
            "security_id",
        ),
    )
    return UnitKeyV1(
        unit_id=_read_uuid(f["unit_id"]),
        unit_version=_read_integer(f["unit_version"]),
        unit_sha256=_read_text(f["unit_sha256"]),
        candidate_id=_read_uuid(f["candidate_id"]),
        security_id=_read_uuid(f["security_id"]),
    )


def encode_unit_key_v1(value: UnitKeyV1) -> bytes:
    """编码 UnitKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_unit_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_unit_key_v1(raw: bytes) -> UnitKeyV1:
    """严格读取 UnitKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_unit_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class InputKeyV1:
    """InputKeyV1 完整不可变键；不从摘要重建父事实。"""

    input_snapshot_id: UUID
    input_snapshot_version: int
    input_snapshot_sha256: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_input_key_v1(self)


def _node_input_key_v1(value: InputKeyV1) -> CanonicalRecord:
    """构造 InputKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not InputKeyV1:
        raise ValueError("Expected exact InputKeyV1")
    result = _record(
        (
            ("input_snapshot_id", _uuid(value.input_snapshot_id)),
            ("input_snapshot_version", _integer(value.input_snapshot_version)),
            ("input_snapshot_sha256", _hash(value.input_snapshot_sha256)),
        )
    )
    return result


def _parse_input_key_v1_node(value: CanonicalValue) -> InputKeyV1:
    """从闭合键集读取 InputKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "input_snapshot_id",
            "input_snapshot_version",
            "input_snapshot_sha256",
        ),
    )
    return InputKeyV1(
        input_snapshot_id=_read_uuid(f["input_snapshot_id"]),
        input_snapshot_version=_read_integer(f["input_snapshot_version"]),
        input_snapshot_sha256=_read_text(f["input_snapshot_sha256"]),
    )


def encode_input_key_v1(value: InputKeyV1) -> bytes:
    """编码 InputKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_input_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_input_key_v1(raw: bytes) -> InputKeyV1:
    """严格读取 InputKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_input_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class EvidenceKeyV1:
    """EvidenceKeyV1 完整不可变键；不从摘要重建父事实。"""

    evidence_bundle_id: UUID
    evidence_bundle_version: int
    evidence_bundle_sha256: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_evidence_key_v1(self)


def _node_evidence_key_v1(value: EvidenceKeyV1) -> CanonicalRecord:
    """构造 EvidenceKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not EvidenceKeyV1:
        raise ValueError("Expected exact EvidenceKeyV1")
    result = _record(
        (
            ("evidence_bundle_id", _uuid(value.evidence_bundle_id)),
            ("evidence_bundle_version", _integer(value.evidence_bundle_version)),
            ("evidence_bundle_sha256", _hash(value.evidence_bundle_sha256)),
        )
    )
    return result


def _parse_evidence_key_v1_node(value: CanonicalValue) -> EvidenceKeyV1:
    """从闭合键集读取 EvidenceKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "evidence_bundle_id",
            "evidence_bundle_version",
            "evidence_bundle_sha256",
        ),
    )
    return EvidenceKeyV1(
        evidence_bundle_id=_read_uuid(f["evidence_bundle_id"]),
        evidence_bundle_version=_read_integer(f["evidence_bundle_version"]),
        evidence_bundle_sha256=_read_text(f["evidence_bundle_sha256"]),
    )


def encode_evidence_key_v1(value: EvidenceKeyV1) -> bytes:
    """编码 EvidenceKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_evidence_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_evidence_key_v1(raw: bytes) -> EvidenceKeyV1:
    """严格读取 EvidenceKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_evidence_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class PricingKeyV1:
    """PricingKeyV1 完整不可变键；不从摘要重建父事实。"""

    pricing_snapshot_id: UUID
    pricing_snapshot_version: int
    pricing_snapshot_sha256: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_pricing_key_v1(self)


def _node_pricing_key_v1(value: PricingKeyV1) -> CanonicalRecord:
    """构造 PricingKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not PricingKeyV1:
        raise ValueError("Expected exact PricingKeyV1")
    result = _record(
        (
            ("pricing_snapshot_id", _uuid(value.pricing_snapshot_id)),
            ("pricing_snapshot_version", _integer(value.pricing_snapshot_version)),
            ("pricing_snapshot_sha256", _hash(value.pricing_snapshot_sha256)),
        )
    )
    return result


def _parse_pricing_key_v1_node(value: CanonicalValue) -> PricingKeyV1:
    """从闭合键集读取 PricingKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "pricing_snapshot_id",
            "pricing_snapshot_version",
            "pricing_snapshot_sha256",
        ),
    )
    return PricingKeyV1(
        pricing_snapshot_id=_read_uuid(f["pricing_snapshot_id"]),
        pricing_snapshot_version=_read_integer(f["pricing_snapshot_version"]),
        pricing_snapshot_sha256=_read_text(f["pricing_snapshot_sha256"]),
    )


def encode_pricing_key_v1(value: PricingKeyV1) -> bytes:
    """编码 PricingKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_pricing_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_pricing_key_v1(raw: bytes) -> PricingKeyV1:
    """严格读取 PricingKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_pricing_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class BudgetKeyV1:
    """BudgetKeyV1 完整不可变键；不从摘要重建父事实。"""

    budget_account_id: UUID
    budget_account_version: int
    period_start_utc_us: int
    period_end_utc_us: int
    currency: str
    budget_policy_sha256: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_budget_key_v1(self)


def _node_budget_key_v1(value: BudgetKeyV1) -> CanonicalRecord:
    """构造 BudgetKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not BudgetKeyV1:
        raise ValueError("Expected exact BudgetKeyV1")
    result = _record(
        (
            ("budget_account_id", _uuid(value.budget_account_id)),
            ("budget_account_version", _integer(value.budget_account_version)),
            ("period_start_utc_us", _integer(value.period_start_utc_us, 0, _TIME_MAX)),
            ("period_end_utc_us", _integer(value.period_end_utc_us, 0, _TIME_MAX)),
            ("currency", _currency(value.currency)),
            ("budget_policy_sha256", _hash(value.budget_policy_sha256)),
        )
    )
    if value.period_end_utc_us <= value.period_start_utc_us:
        raise ValueError("Invalid Agent budget period")
    return result


def _parse_budget_key_v1_node(value: CanonicalValue) -> BudgetKeyV1:
    """从闭合键集读取 BudgetKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "budget_account_id",
            "budget_account_version",
            "period_start_utc_us",
            "period_end_utc_us",
            "currency",
            "budget_policy_sha256",
        ),
    )
    return BudgetKeyV1(
        budget_account_id=_read_uuid(f["budget_account_id"]),
        budget_account_version=_read_integer(f["budget_account_version"]),
        period_start_utc_us=_read_integer(f["period_start_utc_us"], 0, _TIME_MAX),
        period_end_utc_us=_read_integer(f["period_end_utc_us"], 0, _TIME_MAX),
        currency=_read_text(f["currency"]),
        budget_policy_sha256=_read_text(f["budget_policy_sha256"]),
    )


def encode_budget_key_v1(value: BudgetKeyV1) -> bytes:
    """编码 BudgetKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_budget_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_budget_key_v1(raw: bytes) -> BudgetKeyV1:
    """严格读取 BudgetKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_budget_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class ReservationKeyV1:
    """ReservationKeyV1 完整不可变键；不从摘要重建父事实。"""

    reservation_id: UUID
    reservation_fingerprint: str

    def __post_init__(self) -> None:
        """验证完整字段而不授予业务 authority。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段类型或关系不合法。
        """
        _node_reservation_key_v1(self)


def _node_reservation_key_v1(value: ReservationKeyV1) -> CanonicalRecord:
    """构造 ReservationKeyV1 的显式节点。

    Args:
        value: 完整键。
    Returns:
        规范节点。
    Raises:
        ValueError: 类型、边界或关系不合法。
    """
    if type(value) is not ReservationKeyV1:
        raise ValueError("Expected exact ReservationKeyV1")
    result = _record(
        (
            ("reservation_id", _uuid(value.reservation_id)),
            ("reservation_fingerprint", _hash(value.reservation_fingerprint)),
        )
    )
    return result


def _parse_reservation_key_v1_node(value: CanonicalValue) -> ReservationKeyV1:
    """从闭合键集读取 ReservationKeyV1。

    Args:
        value: 原始节点。
    Returns:
        严格完整键。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "reservation_id",
            "reservation_fingerprint",
        ),
    )
    return ReservationKeyV1(
        reservation_id=_read_uuid(f["reservation_id"]),
        reservation_fingerprint=_read_text(f["reservation_fingerprint"]),
    )


def encode_reservation_key_v1(value: ReservationKeyV1) -> bytes:
    """编码 ReservationKeyV1 的唯一规范表示。

    Args:
        value: 完整值。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 类型或字段不合法。
    """
    return encode_canonical_json(_node_reservation_key_v1(value), max_bytes=_STATIC_LIMIT)


def parse_reservation_key_v1(raw: bytes) -> ReservationKeyV1:
    """严格读取 ReservationKeyV1，不修正非规范输入。

    Args:
        raw: 完整规范 bytes。
    Returns:
        严格完整键。
    Raises:
        ValueError: 表示、类型或字段不合法。
    """
    return _parse_reservation_key_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


def _native_document_node(value: CanonicalJobDocument) -> CanonicalRecord:
    """验证 native 四字段的原 bytes/bare hash，并应用新 F0 严格语法。

    Args:
        value: native 文档。
    Returns:
        四字段 projection。
    Raises:
        ValueError: 类型、容量、语法或 bare hash 不合法。
    """
    if type(value) is not CanonicalJobDocument:
        raise ValueError("Expected exact native document")
    name = _text(value.schema_name, 96)
    version = _integer(value.schema_version, 1, _V32_MAX)
    body = _bytes(value.canonical_bytes, _NATIVE_LIMIT)
    digest = _hash(value.sha256)
    parse_canonical_json(value.canonical_bytes, max_bytes=_NATIVE_LIMIT)
    if hashlib.sha256(value.canonical_bytes).hexdigest() != digest:
        raise ValueError("Invalid native bare hash")
    return _record((("schema_name", name), ("schema_version", version), ("canonical_bytes", body), ("sha256", digest)))


def _parse_native_document_node(value: CanonicalValue) -> CanonicalJobDocument:
    """还原完整 native 四字段值，不调用可能收窄 opaque 整数的旧 parser。

    Args:
        value: 四字段节点。
    Returns:
        原生文档。
    Raises:
        ValueError: 字段、bytes 或 bare hash 不合法。
    """
    f = _fields(value, ("schema_name", "schema_version", "canonical_bytes", "sha256"))
    result = CanonicalJobDocument(
        _read_text(f["schema_name"]),
        _read_integer(f["schema_version"], 1, _V32_MAX),
        _read_bytes(f["canonical_bytes"], _NATIVE_LIMIT),
        _read_text(f["sha256"]),
    )
    _native_document_node(result)
    return result


def _node_job_descriptor_v1(value: JobHandlerDescriptor) -> CanonicalRecord:
    """验证完整 native descriptor 的七字段 projection。

    Args:
        value: 注册描述符。
    Returns:
        七字段节点。
    Raises:
        ValueError: 类型、边界或 retry 关系不合法。
    """
    if type(value) is not JobHandlerDescriptor:
        raise ValueError("Expected exact JobHandlerDescriptor")
    result = _record(
        (
            ("job_type", _text(value.job_type, 96)),
            ("payload_schema_name", _text(value.payload_schema_name, 96)),
            ("payload_schema_version", _integer(value.payload_schema_version, 1, _V32_MAX)),
            ("max_attempts", _integer(value.max_attempts, 1, _V32_MAX)),
            ("retry_base_seconds", _integer(value.retry_base_seconds, 1, _V32_MAX)),
            ("retry_max_seconds", _integer(value.retry_max_seconds, 1, _V32_MAX)),
            ("lease_duration_seconds", _integer(value.lease_duration_seconds, 1, _V32_MAX)),
        )
    )
    if value.retry_max_seconds < value.retry_base_seconds:
        raise ValueError("Invalid Agent descriptor retry interval")
    return result


def _parse_job_descriptor_v1_node(value: CanonicalValue) -> JobHandlerDescriptor:
    """从完整七字段节点还原 native descriptor。

    Args:
        value: 规范节点。
    Returns:
        注册描述符。
    Raises:
        ValueError: 字段或关系不合法。
    """
    f = _fields(
        value,
        (
            "job_type",
            "payload_schema_name",
            "payload_schema_version",
            "max_attempts",
            "retry_base_seconds",
            "retry_max_seconds",
            "lease_duration_seconds",
        ),
    )
    result = JobHandlerDescriptor(
        _read_text(f["job_type"]),
        _read_text(f["payload_schema_name"]),
        _read_integer(f["payload_schema_version"], 1, _V32_MAX),
        _read_integer(f["max_attempts"], 1, _V32_MAX),
        _read_integer(f["retry_base_seconds"], 1, _V32_MAX),
        _read_integer(f["retry_max_seconds"], 1, _V32_MAX),
        _read_integer(f["lease_duration_seconds"], 1, _V32_MAX),
    )
    _node_job_descriptor_v1(result)
    return result


def encode_job_descriptor_v1(value: JobHandlerDescriptor) -> bytes:
    """编码注册描述符的七字段规范投影。

    Args:
        value: 完整描述符。
    Returns:
        规范 bytes。
    Raises:
        ValueError: 值不合法。
    """
    return encode_canonical_json(_node_job_descriptor_v1(value), max_bytes=_STATIC_LIMIT)


def parse_job_descriptor_v1(raw: bytes) -> JobHandlerDescriptor:
    """严格读取注册描述符的七字段投影。

    Args:
        raw: 完整规范 bytes。
    Returns:
        完整描述符。
    Raises:
        ValueError: 输入表示或字段不合法。
    """
    return _parse_job_descriptor_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


def _node_authorized_agent_run_v1(value: AuthorizedAgentRunV1) -> CanonicalRecord:
    """验证 native 授权公开 value hash，投影全部十二字段。

    Args:
        value: 冻结授权值。
    Returns:
        十二字段节点。
    Raises:
        ValueError: 类型或摘要不合法。
    """
    if (
        type(value) is not AuthorizedAgentRunV1
        or agent_authorization_decision_sha256_v1(value) != value.authorization_decision_sha256
    ):
        raise ValueError("Invalid AuthorizedAgentRunV1")
    return _record(
        (
            ("schema_version", _integer(value.schema_version, 1, 1)),
            ("tenant_id", _uuid(value.tenant_id)),
            ("job_run_id", _uuid(value.job_run_id)),
            ("original_attempt_id", _uuid(value.original_attempt_id)),
            ("current_attempt_id", _uuid(value.current_attempt_id)),
            ("correlation_id", _uuid(value.correlation_id)),
            ("reserved_host_run_id", _text(value.reserved_host_run_id, 256)),
            ("authorization_decision_sha256", _hash(value.authorization_decision_sha256)),
            ("transaction_now_utc_us", _integer(value.transaction_now_utc_us, 0, _TIME_MAX)),
            ("deadline_at_utc_us", _integer(value.deadline_at_utc_us, 0, _TIME_MAX)),
            ("host_timeout_ms", _integer(value.host_timeout_ms, 1, 600000)),
            ("start_dispatch_version", _integer(value.start_dispatch_version, 0, 0)),
        )
    )


def _parse_authorized_agent_run_v1_node(value: CanonicalValue) -> AuthorizedAgentRunV1:
    """还原原生授权十二字段，不用时钟或 UUID 生成器。

    Args:
        value: 规范节点。
    Returns:
        严格授权值。
    Raises:
        ValueError: 字段、公式或摘要不合法。
    """
    f = _fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "original_attempt_id",
            "current_attempt_id",
            "correlation_id",
            "reserved_host_run_id",
            "authorization_decision_sha256",
            "transaction_now_utc_us",
            "deadline_at_utc_us",
            "host_timeout_ms",
            "start_dispatch_version",
        ),
    )
    return AuthorizedAgentRunV1(
        _read_integer(f["schema_version"], 1, 1),
        _read_uuid(f["tenant_id"]),
        _read_uuid(f["job_run_id"]),
        _read_uuid(f["original_attempt_id"]),
        _read_uuid(f["current_attempt_id"]),
        _read_uuid(f["correlation_id"]),
        _read_text(f["reserved_host_run_id"]),
        _read_text(f["authorization_decision_sha256"]),
        _read_integer(f["transaction_now_utc_us"], 0, _TIME_MAX),
        _read_integer(f["deadline_at_utc_us"], 0, _TIME_MAX),
        _read_integer(f["host_timeout_ms"], 1, 600000),
        _read_integer(f["start_dispatch_version"], 0, 0),
    )


def encode_authorized_agent_run_v1(value: AuthorizedAgentRunV1) -> bytes:
    """编码授权完整 value，保留自身决策摘要字段。

    Args:
        value: 完整授权值。
    Returns:
        十二字段规范 bytes。
    Raises:
        ValueError: 值不合法。
    """
    return encode_canonical_json(_node_authorized_agent_run_v1(value), max_bytes=_STATIC_LIMIT)


def parse_authorized_agent_run_v1(raw: bytes) -> AuthorizedAgentRunV1:
    """严格读取授权完整 value。

    Args:
        raw: 完整规范 bytes。
    Returns:
        冻结授权值。
    Raises:
        ValueError: 表示、字段或摘要不合法。
    """
    return _parse_authorized_agent_run_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


@dataclass(frozen=True, slots=True)
class StaticAgentJobPlanV1:
    """StaticAgentJobPlanV1 完整冻结值；不证明真实 schema/HOLD/authorization 接纳。"""

    schema_version: int
    tenant_id: UUID
    definition_id: UUID
    job_run_id: UUID
    registered_descriptor: JobHandlerDescriptor
    payload: CanonicalJobDocument
    request_fingerprint: str
    experiment: ExperimentKeyV1
    decision_batch: DecisionKeyV1
    unit: UnitKeyV1
    accepted_model_snapshot: CanonicalJobDocument
    accepted_prompt_snapshot: CanonicalJobDocument
    accepted_schema_snapshot: CanonicalJobDocument
    accepted_pricing_snapshot: CanonicalJobDocument
    accepted_budget_policy_snapshot: CanonicalJobDocument
    static_plan_sha256: str

    def __post_init__(self) -> None:
        """验证字段与明确 DAG 关系，不分配 UUID、时钟或真实权限。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段、hash 或交叉关系不合法。
        """
        _validate_static_plan_body_v1(self)


def _node_static_plan_body_v1(value: StaticAgentJobPlanV1) -> CanonicalRecord:
    """构造 StaticPlanBodyV1 的显式完整投影。

    Args:
        value: 完整冻结值。
    Returns:
        固定字段规范节点。
    Raises:
        ValueError: 类型、边界或嵌套值不合法。
    """
    if type(value) is not StaticAgentJobPlanV1:
        raise ValueError("Expected exact StaticAgentJobPlanV1")
    return _record(
        (
            ("schema_version", _integer(value.schema_version, 1, 1)),
            ("tenant_id", _uuid(value.tenant_id)),
            ("definition_id", _uuid(value.definition_id)),
            ("job_run_id", _uuid(value.job_run_id)),
            ("registered_descriptor", _node_job_descriptor_v1(value.registered_descriptor)),
            ("payload", _native_document_node(value.payload)),
            ("request_fingerprint", _hash(value.request_fingerprint)),
            ("experiment", _node_experiment_key_v1(value.experiment)),
            ("decision_batch", _node_decision_key_v1(value.decision_batch)),
            ("unit", _node_unit_key_v1(value.unit)),
            ("accepted_model_snapshot", _native_document_node(value.accepted_model_snapshot)),
            ("accepted_prompt_snapshot", _native_document_node(value.accepted_prompt_snapshot)),
            ("accepted_schema_snapshot", _native_document_node(value.accepted_schema_snapshot)),
            ("accepted_pricing_snapshot", _native_document_node(value.accepted_pricing_snapshot)),
            ("accepted_budget_policy_snapshot", _native_document_node(value.accepted_budget_policy_snapshot)),
        )
    )


def _parse_static_plan_body_v1_node(value: CanonicalValue) -> StaticAgentJobPlanV1:
    """读取 StaticPlanBodyV1 的完整键集并计算公开派生摘要。

    Args:
        value: 原始节点。
    Returns:
        已校验的冻结值。
    Raises:
        ValueError: 字段、bytes 或交叉关系不合法。
    """
    f = _fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "definition_id",
            "job_run_id",
            "registered_descriptor",
            "payload",
            "request_fingerprint",
            "experiment",
            "decision_batch",
            "unit",
            "accepted_model_snapshot",
            "accepted_prompt_snapshot",
            "accepted_schema_snapshot",
            "accepted_pricing_snapshot",
            "accepted_budget_policy_snapshot",
        ),
    )
    return StaticAgentJobPlanV1(
        schema_version=_read_integer(f["schema_version"], 1, 1),
        tenant_id=_read_uuid(f["tenant_id"]),
        definition_id=_read_uuid(f["definition_id"]),
        job_run_id=_read_uuid(f["job_run_id"]),
        registered_descriptor=_parse_job_descriptor_v1_node(f["registered_descriptor"]),
        payload=_parse_native_document_node(f["payload"]),
        request_fingerprint=_read_text(f["request_fingerprint"]),
        experiment=_parse_experiment_key_v1_node(f["experiment"]),
        decision_batch=_parse_decision_key_v1_node(f["decision_batch"]),
        unit=_parse_unit_key_v1_node(f["unit"]),
        accepted_model_snapshot=_parse_native_document_node(f["accepted_model_snapshot"]),
        accepted_prompt_snapshot=_parse_native_document_node(f["accepted_prompt_snapshot"]),
        accepted_schema_snapshot=_parse_native_document_node(f["accepted_schema_snapshot"]),
        accepted_pricing_snapshot=_parse_native_document_node(f["accepted_pricing_snapshot"]),
        accepted_budget_policy_snapshot=_parse_native_document_node(f["accepted_budget_policy_snapshot"]),
        static_plan_sha256=_domain_hash(
            "dayu.agent.static-plan/v1", encode_canonical_json(value, max_bytes=_STATIC_LIMIT)
        ),
    )


def encode_static_plan_body_v1(value: StaticAgentJobPlanV1) -> bytes:
    """编码 StaticPlanBodyV1，不把自己的派生摘要写回前像。

    Args:
        value: 完整冻结值。
    Returns:
        实际有界 canonical bytes。
    Raises:
        ValueError: 值、关系或容量不合法。
    """
    _validate_static_plan_body_v1(value)
    return encode_canonical_json(_node_static_plan_body_v1(value), max_bytes=_STATIC_LIMIT)


def parse_static_plan_body_v1(raw: bytes) -> StaticAgentJobPlanV1:
    """严格读取 StaticPlanBodyV1，不接受 missing/extra 或非规范 bytes。

    Args:
        raw: 完整 canonical bytes。
    Returns:
        已校验冻结值。
    Raises:
        ValueError: 表示、字段或交叉关系不合法。
    """
    return _parse_static_plan_body_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


def hash_static_plan_body_v1(value: StaticAgentJobPlanV1) -> str:
    """计算 StaticPlanBodyV1 的具名独立 domain hash。

    Args:
        value: 完整冻结值。
    Returns:
        lowerhex64。
    Raises:
        ValueError: 字段、关系或容量不合法。
    """
    return _domain_hash("dayu.agent.static-plan/v1", encode_static_plan_body_v1(value))


@dataclass(frozen=True, slots=True)
class AgentInvocationIntentV1:
    """AgentInvocationIntentV1 完整冻结值；不证明真实 schema/HOLD/authorization 接纳。"""

    schema_version: int
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    original_attempt_id: UUID
    invocation_id: UUID
    invocation_version: int
    experiment: ExperimentKeyV1
    decision_batch: DecisionKeyV1
    unit: UnitKeyV1
    input_snapshot: InputKeyV1
    evidence_bundle: EvidenceKeyV1
    execution_contract_sha256: str
    prompt_snapshot_sha256: str
    toolset_sha256: str
    schema_snapshot_sha256: str
    model_snapshot_sha256: str
    pricing_snapshot: PricingKeyV1
    budget_account: BudgetKeyV1
    reservation: ReservationKeyV1
    sink_key_sha256: str
    static_plan_sha256: str
    request_fingerprint: str
    intent_idempotency_fingerprint: str

    def __post_init__(self) -> None:
        """验证字段与明确 DAG 关系，不分配 UUID、时钟或真实权限。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段、hash 或交叉关系不合法。
        """
        _validate_agent_invocation_intent_v1(self)


def _node_agent_invocation_intent_v1(value: AgentInvocationIntentV1) -> CanonicalRecord:
    """构造 IntentBodyV1 的显式完整投影。

    Args:
        value: 完整冻结值。
    Returns:
        固定字段规范节点。
    Raises:
        ValueError: 类型、边界或嵌套值不合法。
    """
    if type(value) is not AgentInvocationIntentV1:
        raise ValueError("Expected exact AgentInvocationIntentV1")
    return _record(
        (
            ("schema_version", _integer(value.schema_version, 1, 1)),
            ("tenant_id", _uuid(value.tenant_id)),
            ("job_run_id", _uuid(value.job_run_id)),
            ("correlation_id", _uuid(value.correlation_id)),
            ("reserved_host_run_id", _text(value.reserved_host_run_id, 256)),
            ("original_attempt_id", _uuid(value.original_attempt_id)),
            ("invocation_id", _uuid(value.invocation_id)),
            ("invocation_version", _integer(value.invocation_version)),
            ("experiment", _node_experiment_key_v1(value.experiment)),
            ("decision_batch", _node_decision_key_v1(value.decision_batch)),
            ("unit", _node_unit_key_v1(value.unit)),
            ("input_snapshot", _node_input_key_v1(value.input_snapshot)),
            ("evidence_bundle", _node_evidence_key_v1(value.evidence_bundle)),
            ("execution_contract_sha256", _hash(value.execution_contract_sha256)),
            ("prompt_snapshot_sha256", _hash(value.prompt_snapshot_sha256)),
            ("toolset_sha256", _hash(value.toolset_sha256)),
            ("schema_snapshot_sha256", _hash(value.schema_snapshot_sha256)),
            ("model_snapshot_sha256", _hash(value.model_snapshot_sha256)),
            ("pricing_snapshot", _node_pricing_key_v1(value.pricing_snapshot)),
            ("budget_account", _node_budget_key_v1(value.budget_account)),
            ("reservation", _node_reservation_key_v1(value.reservation)),
            ("sink_key_sha256", _hash(value.sink_key_sha256)),
            ("static_plan_sha256", _hash(value.static_plan_sha256)),
            ("request_fingerprint", _hash(value.request_fingerprint)),
            ("intent_idempotency_fingerprint", _hash(value.intent_idempotency_fingerprint)),
        )
    )


def _parse_agent_invocation_intent_v1_node(value: CanonicalValue) -> AgentInvocationIntentV1:
    """读取 IntentBodyV1 的完整键集并计算公开派生摘要。

    Args:
        value: 原始节点。
    Returns:
        已校验的冻结值。
    Raises:
        ValueError: 字段、bytes 或交叉关系不合法。
    """
    f = _fields(
        value,
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "original_attempt_id",
            "invocation_id",
            "invocation_version",
            "experiment",
            "decision_batch",
            "unit",
            "input_snapshot",
            "evidence_bundle",
            "execution_contract_sha256",
            "prompt_snapshot_sha256",
            "toolset_sha256",
            "schema_snapshot_sha256",
            "model_snapshot_sha256",
            "pricing_snapshot",
            "budget_account",
            "reservation",
            "sink_key_sha256",
            "static_plan_sha256",
            "request_fingerprint",
            "intent_idempotency_fingerprint",
        ),
    )
    return AgentInvocationIntentV1(
        schema_version=_read_integer(f["schema_version"], 1, 1),
        tenant_id=_read_uuid(f["tenant_id"]),
        job_run_id=_read_uuid(f["job_run_id"]),
        correlation_id=_read_uuid(f["correlation_id"]),
        reserved_host_run_id=_read_text(f["reserved_host_run_id"]),
        original_attempt_id=_read_uuid(f["original_attempt_id"]),
        invocation_id=_read_uuid(f["invocation_id"]),
        invocation_version=_read_integer(f["invocation_version"]),
        experiment=_parse_experiment_key_v1_node(f["experiment"]),
        decision_batch=_parse_decision_key_v1_node(f["decision_batch"]),
        unit=_parse_unit_key_v1_node(f["unit"]),
        input_snapshot=_parse_input_key_v1_node(f["input_snapshot"]),
        evidence_bundle=_parse_evidence_key_v1_node(f["evidence_bundle"]),
        execution_contract_sha256=_read_text(f["execution_contract_sha256"]),
        prompt_snapshot_sha256=_read_text(f["prompt_snapshot_sha256"]),
        toolset_sha256=_read_text(f["toolset_sha256"]),
        schema_snapshot_sha256=_read_text(f["schema_snapshot_sha256"]),
        model_snapshot_sha256=_read_text(f["model_snapshot_sha256"]),
        pricing_snapshot=_parse_pricing_key_v1_node(f["pricing_snapshot"]),
        budget_account=_parse_budget_key_v1_node(f["budget_account"]),
        reservation=_parse_reservation_key_v1_node(f["reservation"]),
        sink_key_sha256=_read_text(f["sink_key_sha256"]),
        static_plan_sha256=_read_text(f["static_plan_sha256"]),
        request_fingerprint=_read_text(f["request_fingerprint"]),
        intent_idempotency_fingerprint=_read_text(f["intent_idempotency_fingerprint"]),
    )


def encode_agent_invocation_intent_v1(value: AgentInvocationIntentV1) -> bytes:
    """编码 IntentBodyV1，不把自己的派生摘要写回前像。

    Args:
        value: 完整冻结值。
    Returns:
        实际有界 canonical bytes。
    Raises:
        ValueError: 值、关系或容量不合法。
    """
    _validate_agent_invocation_intent_v1(value)
    return encode_canonical_json(_node_agent_invocation_intent_v1(value), max_bytes=_INTENT_LIMIT)


def parse_agent_invocation_intent_v1(raw: bytes) -> AgentInvocationIntentV1:
    """严格读取 IntentBodyV1，不接受 missing/extra 或非规范 bytes。

    Args:
        raw: 完整 canonical bytes。
    Returns:
        已校验冻结值。
    Raises:
        ValueError: 表示、字段或交叉关系不合法。
    """
    return _parse_agent_invocation_intent_v1_node(parse_canonical_json(raw, max_bytes=_INTENT_LIMIT))


def hash_agent_invocation_intent_v1(value: AgentInvocationIntentV1) -> str:
    """计算 IntentBodyV1 的具名独立 domain hash。

    Args:
        value: 完整冻结值。
    Returns:
        lowerhex64。
    Raises:
        ValueError: 字段、关系或容量不合法。
    """
    return _domain_hash("dayu.agent.invocation-intent/v1", encode_agent_invocation_intent_v1(value))


@dataclass(frozen=True, slots=True)
class BoundAgentInvocationV1:
    """BoundAgentInvocationV1 完整冻结值；不证明真实 schema/HOLD/authorization 接纳。"""

    schema_version: int
    authorized_run: AuthorizedAgentRunV1
    invocation_id: UUID
    invocation_version: int
    budget_account: BudgetKeyV1
    reservation: ReservationKeyV1
    sink_key_sha256: str
    intent_canonical_bytes: bytes
    intent_sha256: str
    binding_fingerprint: str

    def __post_init__(self) -> None:
        """验证字段与明确 DAG 关系，不分配 UUID、时钟或真实权限。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段、hash 或交叉关系不合法。
        """
        _validate_bound_body_v1(self)


def _node_bound_body_v1(value: BoundAgentInvocationV1) -> CanonicalRecord:
    """构造 BoundBodyV1 的显式完整投影。

    Args:
        value: 完整冻结值。
    Returns:
        固定字段规范节点。
    Raises:
        ValueError: 类型、边界或嵌套值不合法。
    """
    if type(value) is not BoundAgentInvocationV1:
        raise ValueError("Expected exact BoundAgentInvocationV1")
    return _record(
        (
            ("schema_version", _integer(value.schema_version, 1, 1)),
            ("authorized_run", _node_authorized_agent_run_v1(value.authorized_run)),
            ("invocation_id", _uuid(value.invocation_id)),
            ("invocation_version", _integer(value.invocation_version)),
            ("budget_account", _node_budget_key_v1(value.budget_account)),
            ("reservation", _node_reservation_key_v1(value.reservation)),
            ("sink_key_sha256", _hash(value.sink_key_sha256)),
            ("intent_canonical_bytes", _bytes(value.intent_canonical_bytes, _INTENT_LIMIT)),
            ("intent_sha256", _hash(value.intent_sha256)),
        )
    )


def _parse_bound_body_v1_node(value: CanonicalValue) -> BoundAgentInvocationV1:
    """读取 BoundBodyV1 的完整键集并计算公开派生摘要。

    Args:
        value: 原始节点。
    Returns:
        已校验的冻结值。
    Raises:
        ValueError: 字段、bytes 或交叉关系不合法。
    """
    f = _fields(
        value,
        (
            "schema_version",
            "authorized_run",
            "invocation_id",
            "invocation_version",
            "budget_account",
            "reservation",
            "sink_key_sha256",
            "intent_canonical_bytes",
            "intent_sha256",
        ),
    )
    return BoundAgentInvocationV1(
        schema_version=_read_integer(f["schema_version"], 1, 1),
        authorized_run=_parse_authorized_agent_run_v1_node(f["authorized_run"]),
        invocation_id=_read_uuid(f["invocation_id"]),
        invocation_version=_read_integer(f["invocation_version"]),
        budget_account=_parse_budget_key_v1_node(f["budget_account"]),
        reservation=_parse_reservation_key_v1_node(f["reservation"]),
        sink_key_sha256=_read_text(f["sink_key_sha256"]),
        intent_canonical_bytes=_read_bytes(f["intent_canonical_bytes"], _INTENT_LIMIT),
        intent_sha256=_read_text(f["intent_sha256"]),
        binding_fingerprint=_domain_hash(
            "dayu.agent.invocation-binding/v1", encode_canonical_json(value, max_bytes=_STATIC_LIMIT)
        ),
    )


def encode_bound_body_v1(value: BoundAgentInvocationV1) -> bytes:
    """编码 BoundBodyV1，不把自己的派生摘要写回前像。

    Args:
        value: 完整冻结值。
    Returns:
        实际有界 canonical bytes。
    Raises:
        ValueError: 值、关系或容量不合法。
    """
    _validate_bound_body_v1(value)
    return encode_canonical_json(_node_bound_body_v1(value), max_bytes=_STATIC_LIMIT)


def parse_bound_body_v1(raw: bytes) -> BoundAgentInvocationV1:
    """严格读取 BoundBodyV1，不接受 missing/extra 或非规范 bytes。

    Args:
        raw: 完整 canonical bytes。
    Returns:
        已校验冻结值。
    Raises:
        ValueError: 表示、字段或交叉关系不合法。
    """
    return _parse_bound_body_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


def hash_bound_body_v1(value: BoundAgentInvocationV1) -> str:
    """计算 BoundBodyV1 的具名独立 domain hash。

    Args:
        value: 完整冻结值。
    Returns:
        lowerhex64。
    Raises:
        ValueError: 字段、关系或容量不合法。
    """
    return _domain_hash("dayu.agent.invocation-binding/v1", encode_bound_body_v1(value))


@dataclass(frozen=True, slots=True)
class DispatchableAgentInvocationV1:
    """DispatchableAgentInvocationV1 完整冻结值；不证明真实 schema/HOLD/authorization 接纳。"""

    schema_version: int
    bound_invocation: BoundAgentInvocationV1
    provider_send_authority: ProviderSendAuthorityV1
    adapter_binding_sha256: str

    def __post_init__(self) -> None:
        """验证字段与明确 DAG 关系，不分配 UUID、时钟或真实权限。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 字段、hash 或交叉关系不合法。
        """
        _validate_adapter_body_v1(self)


def _node_adapter_body_v1(value: DispatchableAgentInvocationV1) -> CanonicalRecord:
    """构造 AdapterBodyV1 的显式完整投影。

    Args:
        value: 完整冻结值。
    Returns:
        固定字段规范节点。
    Raises:
        ValueError: 类型、边界或嵌套值不合法。
    """
    if type(value) is not DispatchableAgentInvocationV1:
        raise ValueError("Expected exact DispatchableAgentInvocationV1")
    return _record(
        (
            ("schema_version", _integer(value.schema_version, 1, 1)),
            ("bound_invocation", _node_bound_value_v1(value.bound_invocation)),
            ("provider_send_authority", _authority_node(value.provider_send_authority)),
        )
    )


def _parse_adapter_body_v1_node(value: CanonicalValue) -> DispatchableAgentInvocationV1:
    """读取 AdapterBodyV1 的完整键集并计算公开派生摘要。

    Args:
        value: 原始节点。
    Returns:
        已校验的冻结值。
    Raises:
        ValueError: 字段、bytes 或交叉关系不合法。
    """
    f = _fields(
        value,
        (
            "schema_version",
            "bound_invocation",
            "provider_send_authority",
        ),
    )
    return DispatchableAgentInvocationV1(
        schema_version=_read_integer(f["schema_version"], 1, 1),
        bound_invocation=_parse_bound_value_v1_node(f["bound_invocation"]),
        provider_send_authority=_parse_authority_node(f["provider_send_authority"]),
        adapter_binding_sha256=_domain_hash(
            "dayu.agent.adapter-binding/v1", encode_canonical_json(value, max_bytes=_STATIC_LIMIT)
        ),
    )


def encode_adapter_body_v1(value: DispatchableAgentInvocationV1) -> bytes:
    """编码 AdapterBodyV1，不把自己的派生摘要写回前像。

    Args:
        value: 完整冻结值。
    Returns:
        实际有界 canonical bytes。
    Raises:
        ValueError: 值、关系或容量不合法。
    """
    _validate_adapter_body_v1(value)
    return encode_canonical_json(_node_adapter_body_v1(value), max_bytes=_STATIC_LIMIT)


def parse_adapter_body_v1(raw: bytes) -> DispatchableAgentInvocationV1:
    """严格读取 AdapterBodyV1，不接受 missing/extra 或非规范 bytes。

    Args:
        raw: 完整 canonical bytes。
    Returns:
        已校验冻结值。
    Raises:
        ValueError: 表示、字段或交叉关系不合法。
    """
    return _parse_adapter_body_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


def hash_adapter_body_v1(value: DispatchableAgentInvocationV1) -> str:
    """计算 AdapterBodyV1 的具名独立 domain hash。

    Args:
        value: 完整冻结值。
    Returns:
        lowerhex64。
    Raises:
        ValueError: 字段、关系或容量不合法。
    """
    return _domain_hash("dayu.agent.adapter-binding/v1", encode_adapter_body_v1(value))


def _validate_static_plan_body_v1(value: StaticAgentJobPlanV1) -> None:
    """校验静态原件摘要和 payload/descriptor 的局部一致性。

    Args:
        value: 完整静态计划。
    Returns:
        无。
    Raises:
        ValueError: 字段、描述符或摘要不一致。
    """
    node = _node_static_plan_body_v1(value)
    if _hash(value.static_plan_sha256) != _domain_hash(
        "dayu.agent.static-plan/v1", encode_canonical_json(node, max_bytes=_STATIC_LIMIT)
    ):
        raise ValueError("Invalid static plan hash")
    if (value.payload.schema_name, value.payload.schema_version) != (
        value.registered_descriptor.payload_schema_name,
        value.registered_descriptor.payload_schema_version,
    ):
        raise ValueError("Static payload descriptor mismatch")


def _intent_idempotency_node(value: AgentInvocationIntentV1) -> CanonicalRecord:
    """排除唯一 idempotency 自身字段，不改变其余完整 lineage。

    Args:
        value: 完整 intent。
    Returns:
        固定二十四字段前像。
    Raises:
        ValueError: 字段或嵌套值不合法。
    """
    node = _node_agent_invocation_intent_v1(value)
    return CanonicalRecord(
        tuple((name, item) for name, item in node.entries if name != "intent_idempotency_fingerprint")
    )


def _validate_agent_invocation_intent_v1(value: AgentInvocationIntentV1) -> None:
    """验证 sink 与 idempotency，不从任何摘要推测 sealed 事实。

    Args:
        value: 完整 intent。
    Returns:
        无。
    Raises:
        ValueError: 字段、sink 或 idempotency 不一致。
    """
    node = _intent_idempotency_node(value)
    expected_sink = hash_sink_key_input_v1(
        SinkKeyInputV1(1, value.tenant_id, value.job_run_id, value.correlation_id, value.reserved_host_run_id)
    )
    if value.sink_key_sha256 != expected_sink:
        raise ValueError("Intent sink mismatch")
    expected = _domain_hash("dayu.agent.intent-idempotency/v1", encode_canonical_json(node, max_bytes=_INTENT_LIMIT))
    if value.intent_idempotency_fingerprint != expected:
        raise ValueError("Intent idempotency mismatch")


def encode_intent_idempotency_input_v1(value: AgentInvocationIntentV1) -> bytes:
    """编码排除自身 idempotency 的固定 intent 前像。

    Args:
        value: 完整已校验 intent。
    Returns:
        固定二十四字段 canonical bytes。
    Raises:
        ValueError: 字段、关系或容量不合法。
    """
    _validate_agent_invocation_intent_v1(value)
    return encode_canonical_json(_intent_idempotency_node(value), max_bytes=_INTENT_LIMIT)


def parse_intent_idempotency_input_v1(raw: bytes) -> AgentInvocationIntentV1:
    """严格读取独立前像，依 DAG 先算 idempotency 再构造完整 intent。

    Args:
        raw: 固定二十四字段的 canonical bytes。
    Returns:
        带正确 idempotency 的完整冻结 intent。
    Raises:
        ValueError: 表示、字段、sink 或容量不合法。
    """
    node = _closed_record(
        parse_canonical_json(raw, max_bytes=_INTENT_LIMIT),
        (
            "schema_version",
            "tenant_id",
            "job_run_id",
            "correlation_id",
            "reserved_host_run_id",
            "original_attempt_id",
            "invocation_id",
            "invocation_version",
            "experiment",
            "decision_batch",
            "unit",
            "input_snapshot",
            "evidence_bundle",
            "execution_contract_sha256",
            "prompt_snapshot_sha256",
            "toolset_sha256",
            "schema_snapshot_sha256",
            "model_snapshot_sha256",
            "pricing_snapshot",
            "budget_account",
            "reservation",
            "sink_key_sha256",
            "static_plan_sha256",
            "request_fingerprint",
        ),
    )
    digest = _domain_hash("dayu.agent.intent-idempotency/v1", raw)
    return _parse_agent_invocation_intent_v1_node(_record(node.entries + (("intent_idempotency_fingerprint", digest),)))


def hash_intent_idempotency_v1(value: AgentInvocationIntentV1) -> str:
    """计算 intent-idempotency 固定域摘要。

    Args:
        value: 完整 intent。
    Returns:
        lowerhex64。
    Raises:
        ValueError: 值不合法。
    """
    return _domain_hash("dayu.agent.intent-idempotency/v1", encode_intent_idempotency_input_v1(value))


def _validate_bound_body_v1(value: BoundAgentInvocationV1) -> None:
    """验证原授权、完整 intent、预算键、sink 与 binding 的全部已知关系。

    Args:
        value: 完整 bound 值。
    Returns:
        无。
    Raises:
        ValueError: 任一完整键、原 bytes 或摘要不一致。
    """
    node = _node_bound_body_v1(value)
    intent = parse_agent_invocation_intent_v1(value.intent_canonical_bytes)
    authorized = value.authorized_run
    if value.intent_sha256 != hash_agent_invocation_intent_v1(intent):
        raise ValueError("Bound intent hash mismatch")
    if (
        intent.tenant_id,
        intent.job_run_id,
        intent.correlation_id,
        intent.reserved_host_run_id,
        intent.original_attempt_id,
    ) != (
        authorized.tenant_id,
        authorized.job_run_id,
        authorized.correlation_id,
        authorized.reserved_host_run_id,
        authorized.original_attempt_id,
    ):
        raise ValueError("Bound authorization identity mismatch")
    if (
        intent.invocation_id,
        intent.invocation_version,
        intent.budget_account,
        intent.reservation,
        intent.sink_key_sha256,
    ) != (
        value.invocation_id,
        value.invocation_version,
        value.budget_account,
        value.reservation,
        value.sink_key_sha256,
    ):
        raise ValueError("Bound complete intent key mismatch")
    if _hash(value.binding_fingerprint) != _domain_hash(
        "dayu.agent.invocation-binding/v1", encode_canonical_json(node, max_bytes=_STATIC_LIMIT)
    ):
        raise ValueError("Bound fingerprint mismatch")


def _node_bound_value_v1(value: BoundAgentInvocationV1) -> CanonicalRecord:
    """在固定 BoundBody 后加入已验证 binding fingerprint。

    Args:
        value: 完整 bound 值。
    Returns:
        固定十字段节点。
    Raises:
        ValueError: 值或交叉关系不合法。
    """
    _validate_bound_body_v1(value)
    return _record(_node_bound_body_v1(value).entries + (("binding_fingerprint", _hash(value.binding_fingerprint)),))


def _parse_bound_value_v1_node(value: CanonicalValue) -> BoundAgentInvocationV1:
    """验证显式 stored binding，不以重算覆盖错误的原摘要。

    Args:
        value: 十字段节点。
    Returns:
        严格 bound 值。
    Raises:
        ValueError: 字段、摘要或关系不合法。
    """
    node = _closed_record(
        value,
        (
            "schema_version",
            "authorized_run",
            "invocation_id",
            "invocation_version",
            "budget_account",
            "reservation",
            "sink_key_sha256",
            "intent_canonical_bytes",
            "intent_sha256",
            "binding_fingerprint",
        ),
    )
    f = dict(node.entries)
    result = _parse_bound_body_v1_node(
        CanonicalRecord(tuple((name, item) for name, item in node.entries if name != "binding_fingerprint"))
    )
    if _hash(_read_text(f["binding_fingerprint"])) != result.binding_fingerprint:
        raise ValueError("Stored Bound fingerprint mismatch")
    return result


def encode_bound_value_v1(value: BoundAgentInvocationV1) -> bytes:
    """编码含原 binding fingerprint 的固定十字段 bound value。

    Args:
        value: 完整 bound 值。
    Returns:
        canonical bytes。
    Raises:
        ValueError: 值、关系或容量不合法。
    """
    return encode_canonical_json(_node_bound_value_v1(value), max_bytes=_STATIC_LIMIT)


def parse_bound_value_v1(raw: bytes) -> BoundAgentInvocationV1:
    """严格读取 stored bound value，不回填错误摘要。

    Args:
        raw: 完整 canonical bytes。
    Returns:
        严格 bound 值。
    Raises:
        ValueError: 表示、字段或关系不合法。
    """
    return _parse_bound_value_v1_node(parse_canonical_json(raw, max_bytes=_STATIC_LIMIT))


def _authority_node(value: ProviderSendAuthorityV1) -> CanonicalValue:
    """使用 neutral 唯一公开 codec 投影完整十一字段 authority。

    Args:
        value: actual typed authority。
    Returns:
        已验证规范节点。
    Raises:
        ValueError: authority 字段不合法。
    """
    return parse_canonical_json(encode_provider_send_authority_v1(value), max_bytes=_STATIC_LIMIT)


def _parse_authority_node(value: CanonicalValue) -> ProviderSendAuthorityV1:
    """交给 neutral 唯一公开 codec 读取 authority。

    Args:
        value: authority 节点。
    Returns:
        完整 authority。
    Raises:
        ValueError: 节点、键集或字段不合法。
    """
    return parse_provider_send_authority_v1(encode_canonical_json(value, max_bytes=_STATIC_LIMIT))


def _validate_adapter_body_v1(value: DispatchableAgentInvocationV1) -> None:
    """核对完整 Bound/Authority 交叉键，不比较两个不同阶段的 PG now。

    Args:
        value: 完整 dispatchable 值。
    Returns:
        无。
    Raises:
        ValueError: 任何交叉键、原 tuple 或摘要不一致。
    """
    node = _node_adapter_body_v1(value)
    b = value.bound_invocation
    a = value.provider_send_authority
    if (
        a.correlation_id,
        a.reserved_host_run_id,
        a.sink_key_sha256,
        a.binding_fingerprint,
        a.start_dispatch_version,
    ) != (
        b.authorized_run.correlation_id,
        b.authorized_run.reserved_host_run_id,
        b.sink_key_sha256,
        b.binding_fingerprint,
        b.authorized_run.start_dispatch_version,
    ):
        raise ValueError("Adapter complete authority key mismatch")
    if _hash(value.adapter_binding_sha256) != _domain_hash(
        "dayu.agent.adapter-binding/v1", encode_canonical_json(node, max_bytes=_STATIC_LIMIT)
    ):
        raise ValueError("Adapter binding hash mismatch")


def validate_static_intent_lineage_v1(
    static_plan: StaticAgentJobPlanV1,
    intent: AgentInvocationIntentV1,
    *,
    expected_input_snapshot: InputKeyV1,
    expected_evidence_bundle: EvidenceKeyV1,
    expected_pricing_snapshot: PricingKeyV1,
    expected_budget_account: BudgetKeyV1,
    expected_reservation: ReservationKeyV1,
) -> None:
    """核对静态计划、intent 与独立 owner 提供的完整键；不认证 sealed 事实。

    Args:
        static_plan: 完整静态计划。
        intent: 完整 intent。
        expected_input_snapshot: 独立完整 input 键。
        expected_evidence_bundle: 独立完整 evidence 键。
        expected_pricing_snapshot: 独立完整 pricing 键。
        expected_budget_account: 独立完整预算键。
        expected_reservation: 独立完整 reservation 键。
    Returns:
        无。
    Raises:
        ValueError: 任一 lineage、snapshot bytes/hash 或完整键不一致。
    """
    _validate_static_plan_body_v1(static_plan)
    _validate_agent_invocation_intent_v1(intent)
    _node_input_key_v1(expected_input_snapshot)
    _node_evidence_key_v1(expected_evidence_bundle)
    _node_pricing_key_v1(expected_pricing_snapshot)
    _node_budget_key_v1(expected_budget_account)
    _node_reservation_key_v1(expected_reservation)
    if (
        intent.tenant_id,
        intent.job_run_id,
        intent.experiment,
        intent.decision_batch,
        intent.unit,
        intent.static_plan_sha256,
        intent.request_fingerprint,
    ) != (
        static_plan.tenant_id,
        static_plan.job_run_id,
        static_plan.experiment,
        static_plan.decision_batch,
        static_plan.unit,
        static_plan.static_plan_sha256,
        static_plan.request_fingerprint,
    ):
        raise ValueError("Static intent complete lineage mismatch")
    if (
        intent.model_snapshot_sha256,
        intent.prompt_snapshot_sha256,
        intent.schema_snapshot_sha256,
        intent.pricing_snapshot.pricing_snapshot_sha256,
    ) != (
        static_plan.accepted_model_snapshot.sha256,
        static_plan.accepted_prompt_snapshot.sha256,
        static_plan.accepted_schema_snapshot.sha256,
        static_plan.accepted_pricing_snapshot.sha256,
    ):
        raise ValueError("Static intent snapshot mismatch")
    if (
        intent.input_snapshot,
        intent.evidence_bundle,
        intent.pricing_snapshot,
        intent.budget_account,
        intent.reservation,
    ) != (
        expected_input_snapshot,
        expected_evidence_bundle,
        expected_pricing_snapshot,
        expected_budget_account,
        expected_reservation,
    ):
        raise ValueError("Intent expected complete key mismatch")
    # 预算 policy 语义键属于 snapshot 的 accepted schema；不把四字段文档裸 SHA 冒充该键。
    # 此处保留完整 policy snapshot 原件，首单不声称已接纳未知 A0 schema。


def _native_tenant_uuid(value: TenantId) -> UUID:
    """在新 Agent 边界显式读取 native 文本 UUID，不改变普通 TenantId。

    Args:
        value: 原生租户值。
    Returns:
        相同十六字节身份的 UUID。
    Raises:
        ValueError: 不是原生租户或规范 UUID 文本。
    """
    if type(value) is not TenantId or type(value.value) is not str:
        raise ValueError("Invalid native tenant type")
    parsed = UUID(value.value)
    if value.value not in (parsed.hex, str(parsed)):
        raise ValueError("Noncanonical native tenant UUID")
    return parsed


def validate_static_request_v1(
    static_plan: StaticAgentJobPlanV1, request: JobExecutionRequest, *, expected_request_fingerprint: str
) -> None:
    """核对 ordinary 八字段 request 的静态部分，原 enqueue fingerprint 由 owner 提供。

    Args:
        static_plan: 已验证静态计划。
        request: 当前原生八字段 request。
        expected_request_fingerprint: 原 jobs enqueue 生成器持久值，不重建缺失 available_at。
    Returns:
        无。
    Raises:
        ValueError: 完整描述符、payload、父键或原 fingerprint 不一致。
    """
    _validate_static_plan_body_v1(static_plan)
    if type(request) is not JobExecutionRequest:
        raise ValueError("Expected exact JobExecutionRequest")
    _uuid(request.definition_id)
    _uuid(request.job_id)
    if (static_plan.tenant_id, static_plan.definition_id, static_plan.job_run_id) != (
        _native_tenant_uuid(request.tenant_id),
        request.definition_id,
        request.job_id,
    ):
        raise ValueError("Static request identity mismatch")
    _node_job_descriptor_v1(request.descriptor)
    _native_document_node(request.payload)
    if (static_plan.registered_descriptor, static_plan.payload, static_plan.request_fingerprint) != (
        request.descriptor,
        request.payload,
        _hash(expected_request_fingerprint),
    ):
        raise ValueError("Static request descriptor/payload/fingerprint mismatch")


class AgentRunDirectiveCodeV1(StrEnum):
    """Agent readback 所需的五个闭合 directive。"""

    START_REQUIRED = "START_REQUIRED"
    WAIT = "WAIT"
    REDELIVER = "REDELIVER"
    READBACK = "READBACK"
    READBACK_ONLY = "READBACK_ONLY"


@dataclass(frozen=True, slots=True)
class AgentRunDirectiveV1:
    """只携完整不可变 readback 身份，不携 caller envelope 或业务成功。"""

    schema_version: int
    code: AgentRunDirectiveCodeV1
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    invocation_id: UUID
    invocation_version: int
    sink_key_sha256: str
    original_attempt_id: UUID
    initial_completing_attempt_id: UUID

    def __post_init__(self) -> None:
        """校验闭合 code 和全部身份，不推断真实 readback。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 类型或字段不合法。
        """
        _integer(self.schema_version, 1, 1)
        if type(self.code) is not AgentRunDirectiveCodeV1:
            raise ValueError("Invalid Agent directive code")
        for value in (
            self.tenant_id,
            self.job_run_id,
            self.correlation_id,
            self.invocation_id,
            self.original_attempt_id,
            self.initial_completing_attempt_id,
        ):
            _uuid(value)
        _text(self.reserved_host_run_id, 256)
        _integer(self.invocation_version)
        _hash(self.sink_key_sha256)


def validate_agent_run_outcome_wire_v1(
    value: AgentRunOutcomeCommitRequestV1 | AgentRunOutcomeCommitRecordV1,
) -> None:
    """以已接受 C1 parser 核对原生请求或持久记录的完整十八字段。

    Args:
        value: 精确 C2 请求或记录，包含未经改写的 envelope 与文档字节。
    Returns:
        无；本校验不证明 PG 授权、提交、Host 或 provider 效果。
    Raises:
        JobInputError: 类型、规范 wire、历史证据或原生字段对应关系非法。
    """
    _read_validated_agent_run_outcome_wire_v1(value)


def _read_validated_agent_run_outcome_wire_v1(
    value: AgentRunOutcomeCommitRequestV1 | AgentRunOutcomeCommitRecordV1,
) -> RunOutcomeEnvelopeV1:
    """核对十九字段原生记录或十八字段请求并返回已验证的 C1 信封。

    value 提供完整原始字节和原生身份。线格式或身份失配时抛 JobInputError。
    """
    if type(value) not in (AgentRunOutcomeCommitRequestV1, AgentRunOutcomeCommitRecordV1):
        raise JobInputError("AGENT_OUTCOME_WIRE_INVALID")
    try:
        value.__post_init__()
        envelope = parse_run_outcome_envelope_v1(value.envelope_bytes)
        if (
            UUID(value.tenant_id.value),
            value.sink_key_sha256,
            value.job_run_id,
            value.correlation_id,
            value.reserved_host_run_id,
            value.original_invocation_attempt_id,
            value.original_invocation_attempt_fence,
            value.original_invocation_attempt_token_sha256,
            value.completing_attempt_id,
            value.completing_attempt_fence,
            value.completing_attempt_token_sha256,
            value.host_outcome.value,
            value.envelope_bytes,
            value.envelope_sha256,
            value.result_schema_name,
            value.result_schema_version,
            value.result_document_bytes,
            value.result_document_sha256,
        ) != (
            envelope.tenant_id,
            envelope.sink_key_sha256,
            envelope.job_run_id,
            envelope.correlation_id,
            envelope.reserved_host_run_id,
            envelope.original_attempt_id,
            envelope.original_fence,
            envelope.original_token_sha256,
            envelope.initial_completing_attempt_id,
            envelope.initial_completing_fence,
            envelope.initial_completing_token_sha256,
            envelope.host_invocation_outcome.value,
            envelope.canonical_envelope_bytes,
            envelope.envelope_sha256,
            envelope.result_schema_name,
            envelope.result_schema_version,
            envelope.result_canonical_bytes,
            envelope.result_sha256,
        ):
            raise JobInputError("AGENT_OUTCOME_WIRE_INVALID")
        return envelope
    except (ValueError, UnicodeError, OverflowError):
        raise JobInputError("AGENT_OUTCOME_WIRE_INVALID") from None


def verify_committed_c1_send_intent_v1(
    original: AgentRunOutcomeCommitRecordV1, *, receipt_bytes: bytes, receipt_sha256: str, request_fingerprint: str,
) -> None:
    """比较原 C1 成功信封的首 SEND_INTENT 和独立提供的首叶。

    original 提供原十八字段及提交时间。receipt_bytes、receipt_sha256 和
    request_fingerprint 分别为候选叶的原字节、原域摘要和客户端请求指纹。
    完全相等时返回 None；缺叶、非规范线格式或身份失配时抛 ValueError。
    """
    if type(original) is not AgentRunOutcomeCommitRecordV1:
        raise ValueError("C1 首 SEND_INTENT 需要精确持久记录")
    envelope = _read_validated_agent_run_outcome_wire_v1(original)
    history: ReceiptSetV1 = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
    if (
        envelope.host_invocation_outcome is not HostInvocationOutcomeV1.RESULT_COMMITTED
        or not history.entries
        or history.entries[-1].receipt.lifecycle_state is not ProviderLifecycleStateV1.DONE
    ):
        raise ValueError("C1 缺少完整成功生命周期")

    first: ReceiptEntryV1 = history.entries[0]
    receipt = parse_run_provider_receipt_v1(receipt_bytes)
    usage = parse_usage_observation_v1(receipt.usage_observation_bytes)
    operation = ProviderOperationIdentityStateV1.NOT_OBSERVED
    if (
        first.lifecycle_ordinal != 0
        or receipt.request_ordinal != 0
        or receipt.lifecycle_state is not ProviderLifecycleStateV1.SEND_INTENT
        or receipt.provider_request_id is not None
        or usage.kind is not UsageKindV1.NOT_OBSERVED
        or receipt.run_id != history.reserved_host_run_id
        or first.provider_operation_identity_state is not operation
        or first.provider_operation_identity_sha256 != provider_operation_identity_sha256_v1(operation, None)
        or first.request_fingerprint != request_fingerprint
        or first.receipt_sha256 != receipt_sha256
        or hash_run_provider_receipt_v1(receipt) != receipt_sha256
        or encode_run_provider_receipt_v1(first.receipt) != receipt_bytes
    ):
        raise ValueError("C1 首 SEND_INTENT 绑定失配")


@dataclass(frozen=True, slots=True)
class SuccessfulProviderLifecycleEntryV1:
    """保留 C1 原回执字节及 Q32 所需的具名字段。"""

    request_ordinal: int
    lifecycle_ordinal: int
    lifecycle_state: str
    usage_classification: str
    operation_state: str
    operation_id: str | None
    operation_sha256: str
    raw_receipt_bytes: bytes
    receipt_sha256: str
    occurred_at_utc_us: int


@dataclass(frozen=True, slots=True)
class SuccessfulProviderLifecycleV1:
    """已提交成功结果的完整 C1 生命周期投影。"""

    sink_key_sha256: str
    envelope_sha256: str
    manifest_sha256: str
    terminal_usage_sha256: str
    entries: tuple[SuccessfulProviderLifecycleEntryV1, ...]


def _classify_provider_receipt_usage(state: ProviderLifecycleStateV1, usage: UsageKindV1) -> str:
    """根据原 C1 用量和成功生命周期选择 Q32 分类。"""
    if state is ProviderLifecycleStateV1.DONE:
        return "TERMINAL_USAGE" if usage is UsageKindV1.COMPLETE else "TERMINAL_NO_USAGE"
    if usage in (UsageKindV1.COMPLETE, UsageKindV1.PARTIAL):
        return "USAGE_CANDIDATE"
    if usage is UsageKindV1.UNAVAILABLE:
        return "UNKNOWN_USAGE"
    return "NO_USAGE_YET"


def read_committed_assessment_payload_v1(
    tenant_id: UUID, envelope_bytes: bytes, envelope_sha256: str, result_bytes: bytes,
) -> tuple[bytes, str]:
    """验证留存的 C1 评估信封。

    参数为租户、原信封字节及摘要和原结果字节。返回 AgentAssessmentV1 载荷字节与摘要。
    身份、信封、文档或载荷规格不匹配时抛 ValueError。
    """
    envelope = parse_run_outcome_envelope_v1(envelope_bytes)
    if (
        envelope.tenant_id != tenant_id
        or envelope.host_invocation_outcome is not HostInvocationOutcomeV1.RESULT_COMMITTED
        or envelope.result_canonical_bytes != result_bytes
        or envelope.envelope_sha256 != envelope_sha256
    ):
        raise ValueError("C1 评估信封与持久结果不匹配")
    body = parse_outcome_document_body_v1(result_bytes)
    if not isinstance(body.evidence, ResultEvidenceV1):
        raise ValueError("C1 已提交评估缺少结果证据")
    payload = body.evidence.payload
    if (payload.schema_name, payload.schema_version) != ("AgentAssessmentV1", 1):
        raise ValueError("C1 已提交评估载荷规格不匹配")
    return payload.canonical_bytes, payload.sha256


def project_success_provider_lifecycle_v1(original: AgentRunOutcomeCommitRecordV1) -> SuccessfulProviderLifecycleV1:
    """从已经校验的原 O01 记录提取完整成功生命周期。"""
    envelope = parse_run_outcome_envelope_v1(original.envelope_bytes)
    history = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
    if (
        envelope.host_invocation_outcome is not HostInvocationOutcomeV1.RESULT_COMMITTED
        or not history.entries or history.entries[-1].receipt.lifecycle_state is not ProviderLifecycleStateV1.DONE
    ):
        raise ValueError("Expected successful C1 provider lifecycle")
    projected = []
    for entry in history.entries:
        receipt = entry.receipt
        usage = parse_usage_observation_v1(receipt.usage_observation_bytes)
        projected.append(SuccessfulProviderLifecycleEntryV1(
            receipt.request_ordinal, entry.lifecycle_ordinal, receipt.lifecycle_state.value,
            _classify_provider_receipt_usage(receipt.lifecycle_state, usage.kind),
            entry.provider_operation_identity_state.value, receipt.provider_request_id,
            entry.provider_operation_identity_sha256, encode_run_provider_receipt_v1(receipt),
            entry.receipt_sha256, receipt.occurred_at_utc_us,
        ))
    return SuccessfulProviderLifecycleV1(
        envelope.sink_key_sha256, envelope.envelope_sha256, envelope.lifecycle_receipt_set_sha256,
        history.entries[-1].receipt.usage_observation_sha256, tuple(projected),
    )


__all__ = [
    "O20ProjectionRegistrationV1",
    "SuccessfulProviderLifecycleEntryV1",
    "SuccessfulProviderLifecycleV1",
    "project_success_provider_lifecycle_v1",
    "read_committed_assessment_payload_v1",
    "validate_agent_run_outcome_wire_v1",
    "verify_committed_c1_send_intent_v1",
    "ExperimentKeyV1",
    "encode_experiment_key_v1",
    "parse_experiment_key_v1",
    "DecisionKeyV1",
    "encode_decision_key_v1",
    "parse_decision_key_v1",
    "UnitKeyV1",
    "encode_unit_key_v1",
    "parse_unit_key_v1",
    "InputKeyV1",
    "encode_input_key_v1",
    "parse_input_key_v1",
    "EvidenceKeyV1",
    "encode_evidence_key_v1",
    "parse_evidence_key_v1",
    "PricingKeyV1",
    "encode_pricing_key_v1",
    "parse_pricing_key_v1",
    "BudgetKeyV1",
    "encode_budget_key_v1",
    "parse_budget_key_v1",
    "ReservationKeyV1",
    "encode_reservation_key_v1",
    "parse_reservation_key_v1",
    "encode_job_descriptor_v1",
    "parse_job_descriptor_v1",
    "encode_authorized_agent_run_v1",
    "parse_authorized_agent_run_v1",
    "StaticAgentJobPlanV1",
    "encode_static_plan_body_v1",
    "parse_static_plan_body_v1",
    "hash_static_plan_body_v1",
    "AgentInvocationIntentV1",
    "encode_agent_invocation_intent_v1",
    "parse_agent_invocation_intent_v1",
    "hash_agent_invocation_intent_v1",
    "BoundAgentInvocationV1",
    "encode_bound_body_v1",
    "parse_bound_body_v1",
    "hash_bound_body_v1",
    "DispatchableAgentInvocationV1",
    "encode_adapter_body_v1",
    "parse_adapter_body_v1",
    "hash_adapter_body_v1",
    "encode_intent_idempotency_input_v1",
    "parse_intent_idempotency_input_v1",
    "hash_intent_idempotency_v1",
    "encode_bound_value_v1",
    "parse_bound_value_v1",
    "validate_static_intent_lineage_v1",
    "validate_static_request_v1",
    "AgentRunDirectiveCodeV1",
    "AgentRunDirectiveV1",
]


@dataclass(frozen=True, slots=True, repr=False)
class O20ProjectionRegistrationV1:
    """独立登记与原路由的纯值；构造本身不证明来源或数据库授权。"""

    ledger_id: UUID
    admission_id: UUID
    expected_authority: ProviderObservationAuthorityV1


def verify_send_intent_leaf_v1(
    receipt_bytes: bytes, receipt_sha256: str, *, request_ordinal: int,
) -> str | None:
    """核对首 SEND_INTENT 叶的原字节、摘要、生命周期与请求序号。

    Args:
        receipt_bytes: 首叶的原编码字节。
        receipt_sha256: 首叶的十六进制摘要。
        request_ordinal: 预期的请求序号。
    Returns:
        首叶声明的 run_id；任一项不符时返回 None。
    Raises:
        ValueError: 原字节无法按运行回执契约解析。
    """
    receipt = parse_run_provider_receipt_v1(receipt_bytes)
    if (
        encode_run_provider_receipt_v1(receipt) != receipt_bytes
        or hash_run_provider_receipt_v1(receipt) != receipt_sha256
        or receipt.lifecycle_state is not ProviderLifecycleStateV1.SEND_INTENT
        or receipt.request_ordinal != request_ordinal
    ):
        return None
    return receipt.run_id
