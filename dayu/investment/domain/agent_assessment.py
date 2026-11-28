"""AgentAssessmentV1 的纯值对象与严格解析边界。

只校验结构、可信参数回显和内存引用；局部重放摘要不证明生产 seal、
上游授权或事实真实性。本模块仅依赖标准库，不执行外部 I/O。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import NoReturn, TypeAlias
from uuid import UUID

JsonValue: TypeAlias = None | bool | int | str | list["JsonValue"] | dict[str, "JsonValue"]
MAX_ASSESSMENT_RAW_BYTES = 65_536
_MAX_DISPLAY_BYTES = 800
_MAX_CONFIDENCE = 1_000_000
_REPLAY_DOMAIN = b"DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE\x00"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_ROOT_KEYS = frozenset(
    (
        "schema_name",
        "schema_version",
        "experiment_id",
        "unit_id",
        "candidate_id",
        "security_id",
        "evidence_bundle_id",
        "evidence_bundle_version",
        "evidence_bundle_sha256",
        "horizon_id",
        "decision",
        "confidence_ppm",
        "risk_flags",
        "claims",
        "citations",
    )
)
_CLAIM_KEYS = frozenset(("claim_ordinal", "claim_id", "kind", "display_text", "citation_ordinals"))
_CITATION_KEYS = frozenset(
    ("citation_ordinal", "bundle_item_ordinal", "evidence_id", "evidence_version", "evidence_sha256", "claim_target")
)
_FORBIDDEN = frozenset(
    "order qty quantity price account funds position portfolio arm arm_code baseline allocation target cash lot reservation broker qmt provider usage cost billing receipt invocation path uri url sql callback module function credential token api_key".split()
)
_CAMEL = re.compile(r"([a-z0-9])([A-Z])")
_ACRONYM = re.compile(r"([A-Z])([A-Z][a-z])")
_TOKENS = re.compile(r"[^\w]+|_+", re.UNICODE)


class AssessmentRejectionCode(str, Enum):
    """按阶段优先级排列的八个固定拒绝码。"""

    INPUT_INVALID = "assessment_input_invalid"
    PAYLOAD_TOO_LARGE = "assessment_payload_too_large"
    JSON_INVALID = "assessment_json_invalid"
    FORBIDDEN_KEY = "assessment_forbidden_key"
    SCHEMA_INVALID = "assessment_schema_invalid"
    ECHO_MISMATCH = "assessment_echo_mismatch"
    CITATION_INVALID = "assessment_citation_invalid"
    COVERAGE_INCOMPLETE = "assessment_coverage_incomplete"


class AssessmentDecisionV1(str, Enum):
    """评估结论闭集。"""

    SUPPORT = "SUPPORT"
    CAUTION = "CAUTION"
    REJECT = "REJECT"
    ABSTAIN = "ABSTAIN"


class ClaimKindV1(str, Enum):
    """展示论点类别闭集。"""

    THESIS = "THESIS"
    UNCERTAINTY = "UNCERTAINTY"


class AgentAssessmentRiskFlagV1(str, Enum):
    """风险标志唯一闭集真源。"""

    DATA_INSUFFICIENT = "DATA_INSUFFICIENT"
    EVIDENCE_CONFLICT = "EVIDENCE_CONFLICT"
    EVENT_RISK = "EVENT_RISK"
    FUNDAMENTAL_DOWNSIDE = "FUNDAMENTAL_DOWNSIDE"
    LIQUIDITY_RISK = "LIQUIDITY_RISK"
    MODEL_UNCERTAINTY = "MODEL_UNCERTAINTY"
    VALUATION_RISK = "VALUATION_RISK"


class AssessmentParseError(ValueError):
    """异常只保存固定拒绝码，不保存原始模型内容。"""

    def __init__(self, code: AssessmentRejectionCode) -> None:
        """构造脱敏异常。

        Args:
            code: 已闭合的错误类别。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(code.value)
        self.code = code


def _require(valid: bool, code: AssessmentRejectionCode) -> None:
    """在明确校验边界拒绝失败条件。

    Args:
        valid: 是否满足约束。
        code: 固定拒绝类别。
    Returns:
        无。
    Raises:
        AssessmentParseError: 条件不成立。
    """
    if not valid:
        raise AssessmentParseError(code)


def _valid_text(value: str) -> bool:
    """检查非空、无边缘空白的身份文本。

    Args:
        value: 待检查文本。
    Returns:
        精确字符串且 Unicode 合法时为真。
    Raises:
        无。
    """
    return type(value) is str and bool(value) and value == value.strip() and _unicode_ok(value)


def _unicode_ok(value: str) -> bool:
    """判断文本能否安全进入 UTF-8 JSON。

    Args:
        value: 字符串。
    Returns:
        不含 NUL 或孤立 surrogate 时为真。
    Raises:
        无。
    """
    return "\x00" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)


def _valid_uuid(value: UUID) -> bool:
    """检查非 nil 的精确 UUID 值。

    Args:
        value: UUID 参数。
    Returns:
        精确 UUID 且非零时为真。
    Raises:
        无。
    """
    return type(value) is UUID and value.int != 0


def _valid_int(value: int, minimum: int = 0) -> bool:
    """拒绝 bool 冒充整数。

    Args:
        value: 整数字段。
        minimum: 含端点下界。
    Returns:
        精确整数满足范围时为真。
    Raises:
        无。
    """
    return type(value) is int and value >= minimum


def _valid_digest(value: str) -> bool:
    """检查小写 SHA-256 文本形态。

    Args:
        value: 摘要文本。
    Returns:
        精确 64 位小写十六进制时为真。
    Raises:
        无。
    """
    return type(value) is str and _DIGEST.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class ExpectedBundleItemV1:
    """可信调用方提供的一项不可变身份快照；自身不证明 seal。"""

    item_ordinal: int
    evidence_id: UUID
    evidence_version: int
    evidence_sha256: str

    def __post_init__(self) -> None:
        """检查快照的局部类型与范围。

        Args:
            self: 当前快照。
        Returns:
            无。
        Raises:
            AssessmentParseError: 输入不合法。
        """
        _require(
            type(self) is ExpectedBundleItemV1
            and _valid_int(self.item_ordinal)
            and _valid_uuid(self.evidence_id)
            and _valid_int(self.evidence_version, 1)
            and _valid_digest(self.evidence_sha256),
            AssessmentRejectionCode.INPUT_INVALID,
        )


@dataclass(frozen=True, slots=True)
class AssessmentExpectedContext:
    """已验证上游的参数形状；构造不赋予生产权限。"""

    experiment_id: UUID
    unit_id: UUID
    candidate_id: UUID
    security_id: str
    evidence_bundle_id: UUID
    evidence_bundle_version: int
    evidence_bundle_sha256: str
    horizon_id: str
    bundle_items: tuple[ExpectedBundleItemV1, ...]

    def __post_init__(self) -> None:
        """验证身份及连续只读 item 快照。

        Args:
            self: 当前上下文。
        Returns:
            无。
        Raises:
            AssessmentParseError: 参数类型、身份或 ordinal 非法。
        """
        code = AssessmentRejectionCode.INPUT_INVALID
        _require(
            type(self) is AssessmentExpectedContext
            and all(
                _valid_uuid(v) for v in (self.experiment_id, self.unit_id, self.candidate_id, self.evidence_bundle_id)
            )
            and _valid_text(self.security_id)
            and _valid_int(self.evidence_bundle_version, 1)
            and _valid_digest(self.evidence_bundle_sha256)
            and _valid_text(self.horizon_id)
            and type(self.bundle_items) is tuple,
            code,
        )
        for ordinal, item in enumerate(self.bundle_items):
            _require(type(item) is ExpectedBundleItemV1, code)
            item.__post_init__()
            _require(item.item_ordinal == ordinal, code)


@dataclass(frozen=True, slots=True)
class ClaimV1:
    """只保存不可变字段的展示论点。"""

    claim_ordinal: int
    claim_id: str
    kind: ClaimKindV1
    display_text: str
    citation_ordinals: tuple[int, ...]

    def __post_init__(self) -> None:
        """校验论点自身结构，不访问上游。

        Args:
            self: 当前论点。
        Returns:
            无。
        Raises:
            AssessmentParseError: 固定结构错误。
        """
        code = AssessmentRejectionCode.SCHEMA_INVALID
        _require(
            type(self) is ClaimV1
            and _valid_int(self.claim_ordinal)
            and type(self.claim_id) is str
            and self.claim_id == f"C{self.claim_ordinal:04d}"
            and type(self.kind) is ClaimKindV1
            and type(self.display_text) is str
            and _unicode_ok(self.display_text)
            and 1 <= len(self.display_text.encode("utf-8")) <= _MAX_DISPLAY_BYTES
            and type(self.citation_ordinals) is tuple
            and bool(self.citation_ordinals),
            code,
        )
        _require(
            all(_valid_int(v) for v in self.citation_ordinals)
            and len(set(self.citation_ordinals)) == len(self.citation_ordinals),
            code,
        )


@dataclass(frozen=True, slots=True)
class CitationV1:
    """引用的局部身份与 target；不证明 bundle 权威。"""

    citation_ordinal: int
    bundle_item_ordinal: int
    evidence_id: UUID
    evidence_version: int
    evidence_sha256: str
    claim_target: str

    def __post_init__(self) -> None:
        """检查引用自身形态与 target 语法。

        Args:
            self: 当前引用。
        Returns:
            无。
        Raises:
            AssessmentParseError: 固定结构或引用错误。
        """
        _require(
            type(self) is CitationV1
            and _valid_int(self.citation_ordinal)
            and _valid_int(self.bundle_item_ordinal)
            and _valid_uuid(self.evidence_id)
            and _valid_int(self.evidence_version, 1)
            and _valid_digest(self.evidence_sha256)
            and type(self.claim_target) is str
            and _unicode_ok(self.claim_target),
            AssessmentRejectionCode.SCHEMA_INVALID,
        )
        _require(_valid_target(self.claim_target), AssessmentRejectionCode.CITATION_INVALID)


def _valid_target(target: str) -> bool:
    """识别精确 decision、risk 或 claim target 语法。

    Args:
        target: 已确认的字符串。
    Returns:
        符合闭合 target 形式时为真。
    Raises:
        无。
    """
    return (
        target == "DECISION"
        or target in {f"RISK_FLAG:{v.value}" for v in AgentAssessmentRiskFlagV1}
        or re.fullmatch(r"CLAIM:C[0-9]{4,}", target) is not None
    )


@dataclass(frozen=True, slots=True)
class AgentAssessmentV1:
    """公开纯值对象；局部约束通过不等于 parser 或生产授权见证。"""

    schema_name: str
    schema_version: int
    experiment_id: UUID
    unit_id: UUID
    candidate_id: UUID
    security_id: str
    evidence_bundle_id: UUID
    evidence_bundle_version: int
    evidence_bundle_sha256: str
    horizon_id: str
    decision: AssessmentDecisionV1
    confidence_ppm: int
    risk_flags: tuple[AgentAssessmentRiskFlagV1, ...]
    claims: tuple[ClaimV1, ...]
    citations: tuple[CitationV1, ...]

    def __post_init__(self) -> None:
        """验证结构、引用关系和结论覆盖。

        Args:
            self: 当前评估。
        Returns:
            无。
        Raises:
            AssessmentParseError: 固定结构、引用或覆盖错误。
        """
        _validate_assessment_shape(self)
        _validate_relations(self)


def _validate_assessment_shape(value: AgentAssessmentV1) -> None:
    """按根字段和数组顺序验证本地结构。

    Args:
        value: 待校验评估。
    Returns:
        无。
    Raises:
        AssessmentParseError: 结构不合法。
    """
    code = AssessmentRejectionCode.SCHEMA_INVALID
    _require(
        type(value) is AgentAssessmentV1
        and type(value.schema_name) is str
        and value.schema_name == "AgentAssessmentV1"
        and type(value.schema_version) is int
        and value.schema_version == 1,
        code,
    )
    _require(
        all(_valid_uuid(v) for v in (value.experiment_id, value.unit_id, value.candidate_id, value.evidence_bundle_id))
        and _valid_text(value.security_id)
        and _valid_int(value.evidence_bundle_version, 1)
        and _valid_digest(value.evidence_bundle_sha256)
        and _valid_text(value.horizon_id),
        code,
    )
    _require(
        type(value.decision) is AssessmentDecisionV1
        and _valid_int(value.confidence_ppm)
        and value.confidence_ppm <= _MAX_CONFIDENCE
        and (value.decision is not AssessmentDecisionV1.ABSTAIN or value.confidence_ppm == 0),
        code,
    )
    _require(
        type(value.risk_flags) is tuple and all(type(v) is AgentAssessmentRiskFlagV1 for v in value.risk_flags), code
    )
    _require(all(a.value < b.value for a, b in zip(value.risk_flags, value.risk_flags[1:])), code)
    _require(type(value.claims) is tuple and type(value.citations) is tuple, code)
    for ordinal, claim in enumerate(value.claims):
        _require(type(claim) is ClaimV1, code)
        claim.__post_init__()
        _require(claim.claim_ordinal == ordinal, code)
    for ordinal, citation in enumerate(value.citations):
        _require(type(citation) is CitationV1, code)
        # target 属于下一阶段；完整结构扫描先于任意引用错误。
        _require(
            _valid_int(citation.citation_ordinal)
            and citation.citation_ordinal == ordinal
            and _valid_int(citation.bundle_item_ordinal)
            and _valid_uuid(citation.evidence_id)
            and _valid_int(citation.evidence_version, 1)
            and _valid_digest(citation.evidence_sha256)
            and type(citation.claim_target) is str
            and _unicode_ok(citation.claim_target),
            code,
        )


def _validate_relations(value: AgentAssessmentV1) -> None:
    """校验局部 target、claim 引用及结论覆盖。

    Args:
        value: 结构已经合法的评估。
    Returns:
        无。
    Raises:
        AssessmentParseError: 引用或覆盖不完整。
    """
    code = AssessmentRejectionCode.CITATION_INVALID
    targets = (
        {"DECISION"}
        | {f"CLAIM:{c.claim_id}" for c in value.claims}
        | {f"RISK_FLAG:{r.value}" for r in value.risk_flags}
    )
    for citation in value.citations:
        _require(citation.claim_target in targets, code)
    for claim in value.claims:
        for ordinal in claim.citation_ordinals:
            _require(
                ordinal < len(value.citations) and value.citations[ordinal].claim_target == f"CLAIM:{claim.claim_id}",
                code,
            )
    # 不反向穷尽同 claim 的冗余合法引用；它们仍参与规范化与摘要。
    emitted = {c.claim_target for c in value.citations}
    kinds = {c.kind for c in value.claims}
    code = AssessmentRejectionCode.COVERAGE_INCOMPLETE
    _require(all(f"RISK_FLAG:{r.value}" in emitted for r in value.risk_flags), code)
    if value.decision is AssessmentDecisionV1.ABSTAIN:
        _require(ClaimKindV1.UNCERTAINTY in kinds and ClaimKindV1.THESIS not in kinds, code)
    else:
        _require("DECISION" in emitted and ClaimKindV1.THESIS in kinds, code)
        if value.decision in (AssessmentDecisionV1.CAUTION, AssessmentDecisionV1.REJECT):
            _require(ClaimKindV1.UNCERTAINTY in kinds, code)


def _projection(value: AgentAssessmentV1) -> dict[str, JsonValue]:
    """固定字段投影，不依赖 dataclass 动态反射。

    Args:
        value: 已验证评估。
    Returns:
        可编码的精确 JSON 树。
    Raises:
        无。
    """
    return {
        "schema_name": value.schema_name,
        "schema_version": value.schema_version,
        "experiment_id": str(value.experiment_id),
        "unit_id": str(value.unit_id),
        "candidate_id": str(value.candidate_id),
        "security_id": value.security_id,
        "evidence_bundle_id": str(value.evidence_bundle_id),
        "evidence_bundle_version": value.evidence_bundle_version,
        "evidence_bundle_sha256": value.evidence_bundle_sha256,
        "horizon_id": value.horizon_id,
        "decision": value.decision.value,
        "confidence_ppm": value.confidence_ppm,
        "risk_flags": [r.value for r in value.risk_flags],
        "claims": [
            {
                "claim_ordinal": c.claim_ordinal,
                "claim_id": c.claim_id,
                "kind": c.kind.value,
                "display_text": c.display_text,
                "citation_ordinals": list(c.citation_ordinals),
            }
            for c in value.claims
        ],
        "citations": [
            {
                "citation_ordinal": c.citation_ordinal,
                "bundle_item_ordinal": c.bundle_item_ordinal,
                "evidence_id": str(c.evidence_id),
                "evidence_version": c.evidence_version,
                "evidence_sha256": c.evidence_sha256,
                "claim_target": c.claim_target,
            }
            for c in value.citations
        ],
    }


def _normalized(value: AgentAssessmentV1) -> bytes:
    """编码唯一 UTF-8 规范表示，保留数组顺序及文本。

    Args:
        value: 已验证评估。
    Returns:
        无 BOM、无尾换行的 bytes。
    Raises:
        无。
    """
    return json.dumps(_projection(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


@dataclass(frozen=True, slots=True)
class ParsedAgentAssessmentV1:
    """自绑定的局部重放结果；不是生产 seal 或 parser 执行见证。"""

    assessment: AgentAssessmentV1
    normalized_bytes: bytes
    parse_replay_sha256: str

    def __post_init__(self) -> None:
        """重编码 assessment 并检查三者绑定。

        Args:
            self: 当前结果。
        Returns:
            无。
        Raises:
            AssessmentParseError: 固定输入错误。
        """
        code = AssessmentRejectionCode.INPUT_INVALID
        _require(
            type(self) is ParsedAgentAssessmentV1
            and type(self.assessment) is AgentAssessmentV1
            and type(self.normalized_bytes) is bytes
            and _valid_digest(self.parse_replay_sha256),
            code,
        )
        valid_assessment = True
        try:
            self.assessment.__post_init__()
        except AssessmentParseError:
            valid_assessment = False
        # 离开捕获区间后再拒绝，避免隐式上下文保留被转换异常。
        _require(valid_assessment, code)
        encoded = _normalized(self.assessment)
        _require(
            self.normalized_bytes == encoded
            and self.parse_replay_sha256 == hashlib.sha256(_REPLAY_DOMAIN + encoded).hexdigest(),
            code,
        )


def _reject_number(_: str) -> NoReturn:
    """拒绝浮点与非标准常量，不保存原 token。

    Args:
        _: JSON 数字 token。
    Returns:
        不返回。
    Raises:
        AssessmentParseError: JSON 错误。
    """
    raise AssessmentParseError(AssessmentRejectionCode.JSON_INVALID)


def _parse_integer(token: str) -> int:
    """额外拒绝负零数值 token。

    Args:
        token: 整数 token。
    Returns:
        精确整数。
    Raises:
        ValueError: 负零或超大整数。
    """
    if token == "-0":
        raise ValueError
    return int(token)


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """在对象构造前拒绝任意深度重复键。

    Args:
        pairs: JSON 成员序列。
    Returns:
        键唯一的字典。
    Raises:
        ValueError: 有重复键。
    """
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _scan_unicode(root: JsonValue) -> None:
    """迭代扫描所有键与字符串值，保证 JSON 阶段优先。

    Args:
        root: 解码 JSON 树。
    Returns:
        无。
    Raises:
        AssessmentParseError: 存在非法 Unicode。
    """
    pending = [root]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            _require(_unicode_ok(value), AssessmentRejectionCode.JSON_INVALID)
        elif isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def _forbidden_key(key: str) -> bool:
    """按 NFKC、camel/acronym 边界与完整 token 匹配禁止表。

    Args:
        key: 已验证 Unicode 的对象键。
    Returns:
        命中封闭表时为真。
    Raises:
        无。
    """
    normalized = unicodedata.normalize("NFKC", key)
    split = _CAMEL.sub(r"\1_\2", _ACRONYM.sub(r"\1_\2", normalized))
    tokens = tuple(t.lower() for t in _TOKENS.split(split) if t)
    return (
        normalized.lower() in _FORBIDDEN
        or any(t in _FORBIDDEN for t in tokens)
        or any("_".join(tokens[i : i + 2]) in _FORBIDDEN for i in range(len(tokens) - 1))
    )


def _scan_forbidden(root: JsonValue) -> None:
    """扫描未知嵌套值；仅精确 citations 成员 claim_target 豁免。

    Args:
        root: Unicode 已合法的 JSON 树。
    Returns:
        无。
    Raises:
        AssessmentParseError: 任意深度命中禁止键。
    """
    pending: list[tuple[JsonValue, tuple[str | None, ...]]] = [(root, ())]
    while pending:
        value, path = pending.pop()
        if isinstance(value, dict):
            for key, child in value.items():
                exception = path == ("citations", None) and key == "claim_target"
                _require(exception or not _forbidden_key(key), AssessmentRejectionCode.FORBIDDEN_KEY)
                pending.append((child, path + (key,)))
        elif isinstance(value, list):
            pending.extend((child, path + (None,)) for child in value)


def _mapping(value: JsonValue, keys: frozenset[str]) -> dict[str, JsonValue]:
    """读取精确闭合 JSON 对象。

    Args:
        value: JSON 节点。
        keys: 精确字段集合。
    Returns:
        原对象。
    Raises:
        AssessmentParseError: 类型或键集不符。
    """
    if not isinstance(value, dict):
        raise AssessmentParseError(AssessmentRejectionCode.SCHEMA_INVALID)
    _require(set(value) == keys, AssessmentRejectionCode.SCHEMA_INVALID)
    return value


def _string(value: JsonValue) -> str:
    """读取不转换的精确字符串。

    Args:
        value: JSON 字段。
    Returns:
        原文本。
    Raises:
        AssessmentParseError: 类型错误。
    """
    if type(value) is not str:
        raise AssessmentParseError(AssessmentRejectionCode.SCHEMA_INVALID)
    return value


def _integer(value: JsonValue, minimum: int = 0) -> int:
    """读取非 bool 的有界下限整数。

    Args:
        value: JSON 字段。
        minimum: 含端点下界。
    Returns:
        原整数。
    Raises:
        AssessmentParseError: 类型或范围错误。
    """
    if type(value) is not int or value < minimum:
        raise AssessmentParseError(AssessmentRejectionCode.SCHEMA_INVALID)
    return value


def _array(value: JsonValue) -> list[JsonValue]:
    """读取精确 JSON 数组。

    Args:
        value: JSON 字段。
    Returns:
        原数组。
    Raises:
        AssessmentParseError: 类型错误。
    """
    if not isinstance(value, list):
        raise AssessmentParseError(AssessmentRejectionCode.SCHEMA_INVALID)
    return value


def _uuid(value: JsonValue) -> UUID:
    """读取非 nil UUID，回显阶段另查 canonical 原文。

    Args:
        value: JSON 字符串字段。
    Returns:
        UUID 值。
    Raises:
        AssessmentParseError: 非 UUID 或 nil。
    """
    text = _string(value)
    result: UUID | None = None
    try:
        result = UUID(text)
    except ValueError:
        pass
    if result is None:
        raise AssessmentParseError(AssessmentRejectionCode.SCHEMA_INVALID)
    _require(_valid_uuid(result), AssessmentRejectionCode.SCHEMA_INVALID)
    return result


def _schema_tree(root: JsonValue) -> dict[str, JsonValue]:
    """完整结构校验先于 echo 与引用检查。

    Args:
        root: 通过禁止键检查的 JSON 树。
    Returns:
        形态合法的根对象。
    Raises:
        AssessmentParseError: 固定结构错误。
    """
    value = _mapping(root, _ROOT_KEYS)
    code = AssessmentRejectionCode.SCHEMA_INVALID
    _require(_string(value["schema_name"]) == "AgentAssessmentV1" and _integer(value["schema_version"]) == 1, code)
    for key in ("experiment_id", "unit_id", "candidate_id"):
        _uuid(value[key])
    _require(_valid_text(_string(value["security_id"])), code)
    _uuid(value["evidence_bundle_id"])
    _integer(value["evidence_bundle_version"], 1)
    _require(
        _valid_digest(_string(value["evidence_bundle_sha256"])) and _valid_text(_string(value["horizon_id"])), code
    )
    _require(_string(value["decision"]) in {v.value for v in AssessmentDecisionV1}, code)
    confidence = _integer(value["confidence_ppm"])
    _require(confidence <= _MAX_CONFIDENCE and (value["decision"] != "ABSTAIN" or confidence == 0), code)
    flags = [_string(r) for r in _array(value["risk_flags"])]
    _require(
        all(r in {v.value for v in AgentAssessmentRiskFlagV1} for r in flags)
        and all(a < b for a, b in zip(flags, flags[1:])),
        code,
    )
    for ordinal, node in enumerate(_array(value["claims"])):
        claim = _mapping(node, _CLAIM_KEYS)
        _require(_integer(claim["claim_ordinal"]) == ordinal and _string(claim["claim_id"]) == f"C{ordinal:04d}", code)
        _require(_string(claim["kind"]) in {v.value for v in ClaimKindV1}, code)
        text = _string(claim["display_text"])
        _require(1 <= len(text.encode("utf-8")) <= _MAX_DISPLAY_BYTES, code)
        citations = tuple(_integer(c) for c in _array(claim["citation_ordinals"]))
        _require(bool(citations) and len(citations) == len(set(citations)), code)
    for ordinal, node in enumerate(_array(value["citations"])):
        citation = _mapping(node, _CITATION_KEYS)
        _require(_integer(citation["citation_ordinal"]) == ordinal, code)
        _integer(citation["bundle_item_ordinal"])
        _uuid(citation["evidence_id"])
        _integer(citation["evidence_version"], 1)
        _require(_valid_digest(_string(citation["evidence_sha256"])), code)
        _string(citation["claim_target"])
    return value


def _echo(value: dict[str, JsonValue], expected: AssessmentExpectedContext) -> None:
    """按设计字段顺序检查根身份精确回显。

    Args:
        value: 结构合法的根对象。
        expected: 可信调用方上下文。
    Returns:
        无。
    Raises:
        AssessmentParseError: 任一回显不符。
    """
    pairs = (
        ("experiment_id", str(expected.experiment_id)),
        ("unit_id", str(expected.unit_id)),
        ("candidate_id", str(expected.candidate_id)),
        ("security_id", expected.security_id),
        ("evidence_bundle_id", str(expected.evidence_bundle_id)),
        ("evidence_bundle_version", expected.evidence_bundle_version),
        ("evidence_bundle_sha256", expected.evidence_bundle_sha256),
        ("horizon_id", expected.horizon_id),
    )
    for key, match in pairs:
        _require(value[key] == match, AssessmentRejectionCode.ECHO_MISMATCH)


def _build(value: dict[str, JsonValue], expected: AssessmentExpectedContext) -> AgentAssessmentV1:
    """检查 item 全字段并构造不可变评估。

    Args:
        value: 已通过结构与 echo 的 JSON 对象。
        expected: 可信 item 快照。
    Returns:
        已验证本地约束的纯值对象。
    Raises:
        AssessmentParseError: 引用或覆盖错误。
    """
    claims: list[ClaimV1] = []
    for node in _array(value["claims"]):
        c = _mapping(node, _CLAIM_KEYS)
        claims.append(
            ClaimV1(
                _integer(c["claim_ordinal"]),
                _string(c["claim_id"]),
                ClaimKindV1(_string(c["kind"])),
                _string(c["display_text"]),
                tuple(_integer(v) for v in _array(c["citation_ordinals"])),
            )
        )
    citations: list[CitationV1] = []
    for node in _array(value["citations"]):
        c = _mapping(node, _CITATION_KEYS)
        ordinal = _integer(c["bundle_item_ordinal"])
        _require(ordinal < len(expected.bundle_items), AssessmentRejectionCode.CITATION_INVALID)
        item = expected.bundle_items[ordinal]
        _require(
            c["evidence_id"] == str(item.evidence_id)
            and c["evidence_version"] == item.evidence_version
            and c["evidence_sha256"] == item.evidence_sha256,
            AssessmentRejectionCode.CITATION_INVALID,
        )
        citations.append(
            CitationV1(
                _integer(c["citation_ordinal"]),
                ordinal,
                _uuid(c["evidence_id"]),
                _integer(c["evidence_version"], 1),
                _string(c["evidence_sha256"]),
                _string(c["claim_target"]),
            )
        )
    return AgentAssessmentV1(
        _string(value["schema_name"]),
        _integer(value["schema_version"]),
        _uuid(value["experiment_id"]),
        _uuid(value["unit_id"]),
        _uuid(value["candidate_id"]),
        _string(value["security_id"]),
        _uuid(value["evidence_bundle_id"]),
        _integer(value["evidence_bundle_version"], 1),
        _string(value["evidence_bundle_sha256"]),
        _string(value["horizon_id"]),
        AssessmentDecisionV1(_string(value["decision"])),
        _integer(value["confidence_ppm"]),
        tuple(AgentAssessmentRiskFlagV1(_string(r)) for r in _array(value["risk_flags"])),
        tuple(claims),
        tuple(citations),
    )


def parse_agent_assessment_v1(raw: bytes, expected: AssessmentExpectedContext) -> ParsedAgentAssessmentV1:
    """严格解析有界模型字节，返回自绑定的本地重放结果。

    Args:
        raw: 原始 UTF-8 JSON bytes，可含合法 JSON 空白与转义。
        expected: 已验证调用方提供的只读身份与 item 快照。
    Returns:
        不可变评估、规范化 bytes 及 domain 分离的局部摘要。
    Raises:
        AssessmentParseError: 按输入、大小、JSON、禁止键、结构、echo、引用、覆盖优先级拒绝。
    """
    _require(type(expected) is AssessmentExpectedContext and type(raw) is bytes, AssessmentRejectionCode.INPUT_INVALID)
    expected.__post_init__()
    _require(len(raw) <= MAX_ASSESSMENT_RAW_BYTES, AssessmentRejectionCode.PAYLOAD_TOO_LARGE)
    value: JsonValue = None
    valid_json = True
    try:
        if raw.startswith(b"\xef\xbb\xbf"):
            raise ValueError
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_float=_reject_number,
            parse_constant=_reject_number,
            parse_int=_parse_integer,
        )
        _scan_unicode(value)
    except (UnicodeError, ValueError, RecursionError):
        valid_json = False
    # from None 只隐藏显示；必须离开捕获区间，才不携带原始 doc/object。
    _require(valid_json, AssessmentRejectionCode.JSON_INVALID)
    _scan_forbidden(value)
    shaped = _schema_tree(value)
    _echo(shaped, expected)
    assessment = _build(shaped, expected)
    encoded = _normalized(assessment)
    return ParsedAgentAssessmentV1(assessment, encoded, hashlib.sha256(_REPLAY_DOMAIN + encoded).hexdigest())
