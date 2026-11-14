"""AgentAssessmentV1 的合成行为测试；不证明生产 bundle 或业务验收。"""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from uuid import UUID

import pytest

import dayu.investment.domain.agent_assessment as module
from dayu.investment.domain.agent_assessment import (
    MAX_ASSESSMENT_RAW_BYTES,
    AgentAssessmentV1,
    AssessmentDecisionV1,
    AssessmentExpectedContext,
    AssessmentParseError,
    AssessmentRejectionCode,
    CitationV1,
    ClaimKindV1,
    ClaimV1,
    ExpectedBundleItemV1,
    JsonValue,
    ParsedAgentAssessmentV1,
    parse_agent_assessment_v1,
)

GOLDEN = '{"candidate_id":"00000000-0000-0000-0000-000000000003","citations":[{"bundle_item_ordinal":0,"citation_ordinal":0,"claim_target":"CLAIM:C0000","evidence_id":"00000000-0000-0000-0000-000000000005","evidence_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","evidence_version":1},{"bundle_item_ordinal":0,"citation_ordinal":1,"claim_target":"DECISION","evidence_id":"00000000-0000-0000-0000-000000000005","evidence_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","evidence_version":1}],"claims":[{"citation_ordinals":[0],"claim_id":"C0000","claim_ordinal":0,"display_text":"增长","kind":"THESIS"}],"confidence_ppm":700000,"decision":"SUPPORT","evidence_bundle_id":"00000000-0000-0000-0000-000000000004","evidence_bundle_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","evidence_bundle_version":1,"experiment_id":"00000000-0000-0000-0000-000000000001","horizon_id":"FIXTURE_H","risk_flags":[],"schema_name":"AgentAssessmentV1","schema_version":1,"security_id":"SEC-1","unit_id":"00000000-0000-0000-0000-000000000002"}'
GOLDEN_HASH = "d817ce56925fc3284aa3b453cc9277a22b7fd4ce3c20a3b1325ae339482c90e7"


def _context() -> AssessmentExpectedContext:
    """生成固定测试身份。

    Args:
        无。
    Returns:
        合成上下文。
    Raises:
        无。
    """
    return AssessmentExpectedContext(
        UUID(int=1),
        UUID(int=2),
        UUID(int=3),
        "SEC-1",
        UUID(int=4),
        1,
        "a" * 64,
        "FIXTURE_H",
        (ExpectedBundleItemV1(0, UUID(int=5), 1, "b" * 64),),
    )


def _payload() -> dict[str, JsonValue]:
    """独立读取字面黄金输入，便于逐例变异。

    Args:
        无。
    Returns:
        新 JSON 树。
    Raises:
        无。
    """
    value: dict[str, JsonValue] = json.loads(GOLDEN)
    return value


def _raw(value: JsonValue) -> bytes:
    """编码测试输入，不调用生产编码器。

    Args:
        value: 测试树。
    Returns:
        UTF-8 bytes。
    Raises:
        无。
    """
    return json.dumps(value, ensure_ascii=False).encode()


def _nodes(value: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """读取夹具中的对象数组。

    Args:
        value: 根夹具。
        key: 数组键。
    Returns:
        成员字典列表，仍指向原可变测试树。
    Raises:
        AssertionError: 测试夹具形态错误。
    """
    nodes = value[key]
    assert isinstance(nodes, list)
    result: list[dict[str, JsonValue]] = []
    for node in nodes:
        assert isinstance(node, dict)
        result.append(node)
    return result


def _reject(raw: bytes, code: AssessmentRejectionCode, context: AssessmentExpectedContext | None = None) -> None:
    """同时断言固定码、固定消息与无原异常链。

    Args:
        raw: 拒绝输入。
        code: 唯一期望拒绝码。
        context: 可选合成身份。
    Returns:
        无。
    Raises:
        AssertionError: 拒绝行为不符。
    """
    expected = _context() if context is None else context
    before = repr(expected)
    with pytest.raises(AssessmentParseError) as caught:
        parse_agent_assessment_v1(raw, expected)
    assert repr(expected) == before
    assert caught.value.code is code
    assert str(caught.value) == code.value
    assert caught.value.args == (code.value,)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_literal_golden_and_replay() -> None:
    """独立字面向量固定字节与 domain 摘要。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 字节、摘要或重放漂移。
    """
    expected = _context()
    before = repr(expected)
    encoded = GOLDEN.encode()
    assert len(encoded) == 1095
    first = parse_agent_assessment_v1(encoded, expected)
    assert first.normalized_bytes == encoded
    assert first.parse_replay_sha256 == GOLDEN_HASH
    assert hashlib.sha256(b"DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE\x00" + encoded).hexdigest() == GOLDEN_HASH
    for _ in range(100):
        assert parse_agent_assessment_v1(encoded, expected) == first
    reordered = dict(reversed(tuple(_payload().items())))
    assert parse_agent_assessment_v1(json.dumps(reordered, ensure_ascii=True, indent=2).encode(), expected) == first
    assert repr(expected) == before
    assert ParsedAgentAssessmentV1(first.assessment, encoded, GOLDEN_HASH) == first
    assert replace(first) == first
    with pytest.raises(FrozenInstanceError):
        setattr(first.assessment, "confidence_ppm", 2)


@pytest.mark.parametrize("decision", ["SUPPORT", "CAUTION", "REJECT", "ABSTAIN"])
@pytest.mark.parametrize("risks", [[], ["DATA_INSUFFICIENT", "EVENT_RISK"]])
def test_decisions_and_risk_coverage(decision: str, risks: list[str]) -> None:
    """四类结论及空、多风险均有可接收正例。

    Args:
        decision: 结论。
        risks: 按序风险。
    Returns:
        无。
    Raises:
        AssertionError: 合法覆盖被拒绝。
    """
    value = _payload()
    value["decision"] = decision
    value["risk_flags"] = list(risks)
    claims = _nodes(value, "claims")
    citations = _nodes(value, "citations")
    if decision == "ABSTAIN":
        value["confidence_ppm"] = 0
        claims[0]["kind"] = "UNCERTAINTY"
        citations.pop()
    elif decision in ("CAUTION", "REJECT"):
        claims.append(
            {
                "claim_ordinal": 1,
                "claim_id": "C0001",
                "kind": "UNCERTAINTY",
                "display_text": "未知",
                "citation_ordinals": [2],
            }
        )
        citations.append(dict(citations[0], citation_ordinal=2, claim_target="CLAIM:C0001"))
    for risk in risks:
        citations.append(dict(citations[0], citation_ordinal=len(citations), claim_target=f"RISK_FLAG:{risk}"))
    value["claims"] = list(claims)
    value["citations"] = list(citations)
    parsed = parse_agent_assessment_v1(_raw(value), _context())
    assert parsed.assessment.decision.value == decision
    assert len(parsed.assessment.risk_flags) == len(risks)


def test_redundant_citation_and_unsorted_claim_references() -> None:
    """冗余合法引用保留；claim 的引用 ordinal 无升序要求。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 引用语义或摘要错误。
    """
    context = _context()
    context = replace(context, bundle_items=context.bundle_items + (ExpectedBundleItemV1(1, UUID(int=6), 2, "c" * 64),))
    value = _payload()
    citations = _nodes(value, "citations")
    citations.append(
        dict(
            citations[0],
            citation_ordinal=2,
            bundle_item_ordinal=1,
            evidence_id=str(UUID(int=6)),
            evidence_version=2,
            evidence_sha256="c" * 64,
        )
    )
    value["citations"] = list(citations)
    parsed = parse_agent_assessment_v1(_raw(value), context)
    assert len(parsed.assessment.citations) == 3
    assert parsed.assessment.claims[0].citation_ordinals == (0,)
    assert parsed.parse_replay_sha256 != GOLDEN_HASH
    _nodes(value, "claims")[0]["citation_ordinals"] = [2, 0]
    changed = parse_agent_assessment_v1(_raw(value), context)
    assert changed.assessment.claims[0].citation_ordinals == (2, 0)
    assert changed.parse_replay_sha256 != parsed.parse_replay_sha256


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\xef\xbb\xbf{}",
        b"\xff",
        b"{} {}",
        b'{"a":1,"a":2}',
        b'{"nested":{"a":1,"a":2}}',
        b'{"provider":1.0}',
        b"1e2",
        b"-0",
        b"NaN",
        b"Infinity",
        b"-Infinity",
        b'"\\u0000"',
        b'"\\ud800"',
        b'{"\\udfff":0}',
        b"[" * 2000 + b"]" * 2000,
        b"1" * 5000,
    ],
)
def test_json_rejections(raw: bytes) -> None:
    """JSON 语法与 Unicode 错误优先于禁止键。

    Args:
        raw: 原始坏 JSON。
    Returns:
        无。
    Raises:
        AssertionError: 错误类别漂移。
    """
    _reject(raw, AssessmentRejectionCode.JSON_INVALID)


@pytest.mark.parametrize(
    "key",
    [
        "order",
        "apiKey",
        "API-KEY",
        "ａｐｉ＿ｋｅｙ",
        "providerMetadata",
        "target-price",
        "callbackURL",
        "AccountID",
        "foo.SQL.value",
        "armCode",
        "costEstimate",
        "claim_target",
        "other_target",
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_forbidden_keys(key: str, nested: bool) -> None:
    """禁止键在闭合 schema 前递归匹配完整 token。

    Args:
        key: 别名。
        nested: 是否埋入未知对象。
    Returns:
        无。
    Raises:
        AssertionError: 漏检或误分类。
    """
    value = _payload()
    value["unknown" if nested else key] = {key: 1} if nested else 1
    _reject(_raw(value), AssessmentRejectionCode.FORBIDDEN_KEY)


@pytest.mark.parametrize("raw", [b"null", b"[]", b"true", b"1", b'"x"'])
def test_non_object_schema(raw: bytes) -> None:
    """合法 JSON 非对象属于 schema 阶段。

    Args:
        raw: 合法标量或数组。
    Returns:
        无。
    Raises:
        AssertionError: 错误类别漂移。
    """
    _reject(raw, AssessmentRejectionCode.SCHEMA_INVALID)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("positioning", 1),
        ("schema_name", "other"),
        ("schema_version", True),
        ("schema_version", 2),
        ("experiment_id", "bad"),
        ("unit_id", str(UUID(int=0))),
        ("candidate_id", 1),
        ("security_id", " x"),
        ("evidence_bundle_version", True),
        ("evidence_bundle_version", 0),
        ("evidence_bundle_sha256", "A" * 64),
        ("horizon_id", ""),
        ("decision", "support"),
        ("confidence_ppm", True),
        ("confidence_ppm", -1),
        ("confidence_ppm", 1000001),
        ("risk_flags", ["EVENT_RISK", "DATA_INSUFFICIENT"]),
        ("risk_flags", ["EVENT_RISK", "EVENT_RISK"]),
        ("risk_flags", ["UNKNOWN"]),
        ("risk_flags", None),
        ("claims", {}),
        ("citations", None),
    ],
)
def test_root_schema(field: str, bad: JsonValue) -> None:
    """根字段类型、闭集与范围严格拒绝。

    Args:
        field: 变异字段。
        bad: 坏值。
    Returns:
        无。
    Raises:
        AssertionError: 未按结构拒绝。
    """
    value = _payload()
    value[field] = bad
    value["security_id"] = "ECHO_DRIFT" if field != "security_id" else bad
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)


@pytest.mark.parametrize("key", tuple(_payload()))
def test_missing_root_key(key: str) -> None:
    """根字段均不可省略。

    Args:
        key: 删除键。
    Returns:
        无。
    Raises:
        AssertionError: 键集未闭合。
    """
    value = _payload()
    del value[key]
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)


@pytest.mark.parametrize(
    "group,field,bad",
    [
        ("claims", "claim_ordinal", True),
        ("claims", "claim_ordinal", 1),
        ("claims", "claim_id", "C0001"),
        ("claims", "kind", "OTHER"),
        ("claims", "display_text", ""),
        ("claims", "display_text", "中" * 267),
        ("claims", "display_text", 1),
        ("claims", "citation_ordinals", []),
        ("claims", "citation_ordinals", [0, 0]),
        ("claims", "citation_ordinals", [True]),
        ("claims", "citation_ordinals", [-1]),
        ("citations", "citation_ordinal", 1),
        ("citations", "citation_ordinal", True),
        ("citations", "bundle_item_ordinal", -1),
        ("citations", "evidence_id", "bad"),
        ("citations", "evidence_version", True),
        ("citations", "evidence_version", 0),
        ("citations", "evidence_sha256", "X" * 64),
        ("citations", "claim_target", 1),
    ],
)
def test_child_schema(group: str, field: str, bad: JsonValue) -> None:
    """子字段先完整校验 schema，才允许进入 echo／引用。

    Args:
        group: 子数组。
        field: 变异键。
        bad: 坏值。
    Returns:
        无。
    Raises:
        AssertionError: 优先级或形态约束错误。
    """
    value = _payload()
    _nodes(value, group)[0][field] = bad
    value["security_id"] = "DRIFT"
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)


@pytest.mark.parametrize("group,field", [("claims", "claim_id"), ("citations", "evidence_id")])
@pytest.mark.parametrize("extra", [True, False])
def test_child_closed_keys(group: str, field: str, extra: bool) -> None:
    """子对象也禁止 extra 与省略。

    Args:
        group: 数组键。
        field: 必需字段。
        extra: 是否插入普通未知键。
    Returns:
        无。
    Raises:
        AssertionError: schema 未闭合。
    """
    value = _payload()
    node = _nodes(value, group)[0]
    if extra:
        node["positioning"] = 0
    else:
        del node[field]
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("experiment_id", str(UUID(int=11))),
        ("unit_id", str(UUID(int=12))),
        ("candidate_id", str(UUID(int=13))),
        ("security_id", "OTHER"),
        ("evidence_bundle_id", str(UUID(int=14))),
        ("evidence_bundle_version", 2),
        ("evidence_bundle_sha256", "d" * 64),
        ("horizon_id", "OTHER"),
    ],
)
def test_echo_priority(field: str, bad: JsonValue) -> None:
    """根回显错误优先于错误引用。

    Args:
        field: 身份字段。
        bad: 合法形态的漂移值。
    Returns:
        无。
    Raises:
        AssertionError: echo 优先级错误。
    """
    value = _payload()
    value[field] = bad
    _nodes(value, "citations")[0]["claim_target"] = "broken"
    _reject(_raw(value), AssessmentRejectionCode.ECHO_MISMATCH)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("claim_target", "broken"),
        ("claim_target", "decision"),
        ("claim_target", "DECISION:x"),
        ("claim_target", "CLAIM:C9999"),
        ("claim_target", "CLAIM:C00000"),
        ("claim_target", "RISK_FLAG:EVENT_RISK"),
        ("claim_target", "RISK_FLAG:OTHER"),
        ("bundle_item_ordinal", 1),
        ("evidence_id", str(UUID(int=6))),
        ("evidence_version", 2),
        ("evidence_sha256", "c" * 64),
    ],
)
def test_citation_priority(field: str, bad: JsonValue) -> None:
    """引用坏值优先于缺失 decision coverage。

    Args:
        field: 引用字段。
        bad: 坏引用。
    Returns:
        无。
    Raises:
        AssertionError: 引用优先级错误。
    """
    value = _payload()
    citations = _nodes(value, "citations")
    citations[0][field] = bad
    value["citations"] = [citations[0]]
    _reject(_raw(value), AssessmentRejectionCode.CITATION_INVALID)


@pytest.mark.parametrize("references", [[9], [1]])
def test_missing_or_wrong_claim_citation(references: list[int]) -> None:
    """claim 指向不存在引用或别的 target 均拒绝。

    Args:
        references: 引用 ordinal。
    Returns:
        无。
    Raises:
        AssertionError: claim 链接失败未检出。
    """
    value = _payload()
    _nodes(value, "claims")[0]["citation_ordinals"] = list(references)
    _reject(_raw(value), AssessmentRejectionCode.CITATION_INVALID)


@pytest.mark.parametrize("case", ["decision", "risk", "thesis", "caution", "reject", "abstain_empty", "abstain_thesis"])
def test_coverage(case: str) -> None:
    """结构与引用合法后校验结论 kind 与覆盖。

    Args:
        case: 失败覆盖场景。
    Returns:
        无。
    Raises:
        AssertionError: 覆盖规则错误。
    """
    value = _payload()
    if case == "decision":
        value["citations"] = [_nodes(value, "citations")[0]]
    elif case == "risk":
        value["risk_flags"] = ["EVENT_RISK"]
    elif case == "thesis":
        _nodes(value, "claims")[0]["kind"] = "UNCERTAINTY"
    elif case in ("caution", "reject"):
        value["decision"] = case.upper()
    else:
        value["decision"] = "ABSTAIN"
        value["confidence_ppm"] = 0
        if case == "abstain_empty":
            value["claims"] = []
            value["citations"] = []
    _reject(_raw(value), AssessmentRejectionCode.COVERAGE_INCOMPLETE)


def test_abstain_confidence_and_display_bounds() -> None:
    """ABSTAIN confidence 属于 schema；display 原样保留至 800 bytes。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 边界或文本改写。
    """
    value = _payload()
    value["decision"] = "ABSTAIN"
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)
    value = _payload()
    text = " " + "x" * 798 + " "
    _nodes(value, "claims")[0]["display_text"] = text
    assert parse_agent_assessment_v1(_raw(value), _context()).assessment.claims[0].display_text == text
    _nodes(value, "claims")[0]["display_text"] = "x" * 801
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)


@pytest.mark.parametrize("raw", [None, "{}", bytearray(b"{}"), memoryview(b"{}")])
def test_raw_type(raw: bytes) -> None:
    """精确 bytes admission 拒绝其它输入。

    Args:
        raw: 故意注入错误运行时类型。
    Returns:
        无。
    Raises:
        AssertionError: 类型被转换。
    """
    _reject(raw, AssessmentRejectionCode.INPUT_INVALID)


def test_raw_size_and_admission_priority() -> None:
    """输入优先于超限，超限优先于 decode；恰好上限可接收。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: admission 顺序或边界错误。
    """
    _reject(b"\xff" * (MAX_ASSESSMENT_RAW_BYTES + 1), AssessmentRejectionCode.PAYLOAD_TOO_LARGE)
    padded = GOLDEN.encode() + b" " * (MAX_ASSESSMENT_RAW_BYTES - len(GOLDEN.encode()))
    assert parse_agent_assessment_v1(padded, _context()).normalized_bytes == GOLDEN.encode()


@pytest.mark.parametrize("context", [None, {}, "bad"])
def test_expected_type_precedes_size(context: AssessmentExpectedContext) -> None:
    """错误 expected 与超限 raw 同时出现时只报输入错误。

    Args:
        context: 故意注入非上下文。
    Returns:
        无。
    Raises:
        AssertionError: 优先级错误。
    """
    with pytest.raises(AssessmentParseError, match="^assessment_input_invalid$"):
        parse_agent_assessment_v1(b"x" * (MAX_ASSESSMENT_RAW_BYTES + 1), context)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("experiment_id", None),
        ("unit_id", UUID(int=0)),
        ("candidate_id", "uuid"),
        ("security_id", ""),
        ("security_id", " SEC-1"),
        ("horizon_id", "x\x00"),
        ("horizon_id", "\ud800"),
        ("evidence_bundle_version", True),
        ("evidence_bundle_version", 0),
        ("evidence_bundle_sha256", "A" * 64),
        ("bundle_items", []),
        ("bundle_items", ({},)),
        ("bundle_items", (ExpectedBundleItemV1(1, UUID(int=5), 1, "b" * 64),)),
    ],
)
def test_expected_direct_construction(field: str, bad: JsonValue | UUID | tuple[ExpectedBundleItemV1, ...]) -> None:
    """expected 的 replace 不能绕过只读快照约束。

    Args:
        field: 参数字段。
        bad: 非法构造值。
    Returns:
        无。
    Raises:
        AssertionError: 无效上下文被接受。
    """
    with pytest.raises(AssessmentParseError, match="^assessment_input_invalid$"):
        replace(_context(), **{field: bad})


@pytest.mark.parametrize(
    "field,bad",
    [
        ("item_ordinal", True),
        ("item_ordinal", -1),
        ("evidence_id", UUID(int=0)),
        ("evidence_id", "bad"),
        ("evidence_version", True),
        ("evidence_version", 0),
        ("evidence_sha256", "bad"),
    ],
)
def test_expected_item_direct(field: str, bad: JsonValue | UUID) -> None:
    """item 直接构造也检查精确类型。

    Args:
        field: item 字段。
        bad: 非法值。
    Returns:
        无。
    Raises:
        AssertionError: 无效 item 被接受。
    """
    with pytest.raises(AssessmentParseError, match="^assessment_input_invalid$"):
        replace(_context().bundle_items[0], **{field: bad})


@pytest.mark.parametrize(
    "field,bad",
    [
        ("claim_ordinal", True),
        ("claim_id", "C0001"),
        ("kind", "THESIS"),
        ("display_text", "\ud800"),
        ("display_text", "\x00"),
        ("citation_ordinals", []),
        ("citation_ordinals", [0]),
        ("citation_ordinals", (True,)),
        ("citation_ordinals", ({},)),
    ],
)
def test_claim_direct(field: str, bad: JsonValue | tuple[int, ...]) -> None:
    """claim 的直接 replace 拒绝可变嵌套与非闭合类型。

    Args:
        field: claim 字段。
        bad: 非法值。
    Returns:
        无。
    Raises:
        AssertionError: 结构校验被绕过。
    """
    claim = ClaimV1(0, "C0000", ClaimKindV1.THESIS, "增长", (0,))
    with pytest.raises(AssessmentParseError, match="^assessment_schema_invalid$"):
        replace(claim, **{field: bad})


@pytest.mark.parametrize(
    "field,bad,code",
    [
        ("citation_ordinal", True, AssessmentRejectionCode.SCHEMA_INVALID),
        ("evidence_version", 0, AssessmentRejectionCode.SCHEMA_INVALID),
        ("claim_target", "CLAIM:C9999:splice", AssessmentRejectionCode.CITATION_INVALID),
        ("claim_target", "RISK_FLAG:OTHER", AssessmentRejectionCode.CITATION_INVALID),
    ],
)
def test_citation_direct(field: str, bad: JsonValue, code: AssessmentRejectionCode) -> None:
    """citation 直接构造检查局部 schema 和 target。

    Args:
        field: 引用字段。
        bad: 非法值。
        code: 预期固定码。
    Returns:
        无。
    Raises:
        AssertionError: 直接构造校验被绕过。
    """
    citation = CitationV1(0, 0, UUID(int=5), 1, "b" * 64, "CLAIM:C0000")
    with pytest.raises(AssessmentParseError) as caught:
        replace(citation, **{field: bad})
    assert caught.value.code is code


@pytest.mark.parametrize(
    "field,bad",
    [
        ("schema_name", "bad"),
        ("schema_version", True),
        ("experiment_id", UUID(int=0)),
        ("security_id", ""),
        ("decision", "SUPPORT"),
        ("confidence_ppm", True),
        ("risk_flags", []),
        ("risk_flags", ("EVENT_RISK",)),
        ("claims", []),
        ("claims", ({},)),
        ("citations", []),
        ("citations", ({},)),
    ],
)
def test_root_direct_structure(field: str, bad: JsonValue | UUID | tuple[str, ...]) -> None:
    """root 的公开 replace 拒绝可变或错误 nested 类型。

    Args:
        field: 根字段。
        bad: 非法值。
    Returns:
        无。
    Raises:
        AssertionError: root 约束被绕过。
    """
    root: AgentAssessmentV1 = parse_agent_assessment_v1(GOLDEN.encode(), _context()).assessment
    with pytest.raises(AssessmentParseError, match="^assessment_schema_invalid$"):
        replace(root, **{field: bad})


def test_root_direct_relations() -> None:
    """公开 root 构造执行相同的局部关系和覆盖检查。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: root 局部不变量未守住。
    """
    root: AgentAssessmentV1 = parse_agent_assessment_v1(GOLDEN.encode(), _context()).assessment
    with pytest.raises(AssessmentParseError, match="^assessment_citation_invalid$"):
        replace(root, claims=(replace(root.claims[0], citation_ordinals=(1,)),))
    with pytest.raises(AssessmentParseError, match="^assessment_coverage_incomplete$"):
        replace(root, citations=(root.citations[0],))
    with pytest.raises(AssessmentParseError, match="^assessment_coverage_incomplete$"):
        replace(root, decision=AssessmentDecisionV1.CAUTION)
    with pytest.raises(AssessmentParseError, match="^assessment_schema_invalid$"):
        replace(root, claims=(root.claims[0], root.claims[0]))
    with pytest.raises(AssessmentParseError, match="^assessment_schema_invalid$"):
        replace(root, citations=(root.citations[1],))


@pytest.mark.parametrize(
    "field,bad",
    [
        ("assessment", None),
        ("assessment", {}),
        ("normalized_bytes", "bytes"),
        ("normalized_bytes", b"{}"),
        ("parse_replay_sha256", "0" * 64),
        ("parse_replay_sha256", "bad"),
    ],
)
def test_wrapper_direct_mismatches(field: str, bad: JsonValue | bytes) -> None:
    """wrapper 三项任意错配必须固定输入拒绝。

    Args:
        field: wrapper 字段。
        bad: 不匹配值。
    Returns:
        无。
    Raises:
        AssertionError: wrapper 未自绑定。
    """
    parsed = parse_agent_assessment_v1(GOLDEN.encode(), _context())
    with pytest.raises(AssessmentParseError, match="^assessment_input_invalid$"):
        replace(parsed, **{field: bad})


def test_wrapper_assessment_self_binding_and_purity() -> None:
    """bytes/hash 自洽不足以替代 assessment 绑定；模块只导入纯标准库。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: wrapper 或依赖边界被破坏。
    """
    parsed = parse_agent_assessment_v1(GOLDEN.encode(), _context())
    other = replace(parsed.assessment, confidence_ppm=1)
    with pytest.raises(AssessmentParseError, match="^assessment_input_invalid$"):
        replace(parsed, assessment=other)
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module is not None
            imports.add(node.module)
    assert imports == {"__future__", "hashlib", "json", "re", "unicodedata", "dataclasses", "enum", "typing", "uuid"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"open", "eval", "exec", "__import__"}


@pytest.mark.parametrize("raw", [b'{"marker":"SYNTHETIC_PRIVATE_MARKER"', b'{"marker":"SYNTHETIC_PRIVATE_MARKER\xff"}'])
def test_json_errors_detach_payload_context(raw: bytes) -> None:
    """畸形 JSON 与 UTF-8 的原始合成标记不可经异常上下文恢复。

    Args:
        raw: 含合成标记的坏字节。
    Returns:
        无。
    Raises:
        AssertionError: 固定错误仍保存原始异常链。
    """
    _reject(raw, AssessmentRejectionCode.JSON_INVALID)


@pytest.mark.parametrize("group", ["root", "citations"])
def test_uuid_errors_detach_payload_context(group: str) -> None:
    """UUID 转换也不可把合成原文留在异常上下文中。

    Args:
        group: 根或引用 UUID 字段。
    Returns:
        无。
    Raises:
        AssertionError: UUID 转换错误链残留。
    """
    value = _payload()
    if group == "root":
        value["experiment_id"] = "SYNTHETIC_PRIVATE_MARKER"
    else:
        _nodes(value, "citations")[0]["evidence_id"] = "SYNTHETIC_PRIVATE_MARKER"
    _reject(_raw(value), AssessmentRejectionCode.SCHEMA_INVALID)


def _reject_assessment_with_context(self: AgentAssessmentV1) -> None:
    """模拟 wrapper 重校验所捕获的带敏感链局部错误。

    Args:
        self: 要求重校验的精确 assessment 实例。
    Returns:
        不返回。
    Raises:
        AssessmentParseError: 固定码但刻意附带合成原始异常。
    """
    raise AssessmentParseError(AssessmentRejectionCode.SCHEMA_INVALID) from ValueError("SYNTHETIC_PRIVATE_MARKER")


def test_wrapper_conversion_detaches_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """wrapper 重新验证错误须在转换后彻底断开原异常链。

    Args:
        monkeypatch: 只在本测试替换局部验证器。
    Returns:
        无。
    Raises:
        AssertionError: wrapper 未执行重校验或仍保留原始异常。
    """
    parsed = parse_agent_assessment_v1(GOLDEN.encode(), _context())
    monkeypatch.setattr(AgentAssessmentV1, "__post_init__", _reject_assessment_with_context)
    with pytest.raises(AssessmentParseError) as caught:
        replace(parsed)
    assert caught.value.code is AssessmentRejectionCode.INPUT_INVALID
    assert str(caught.value) == "assessment_input_invalid"
    assert caught.value.args == ("assessment_input_invalid",)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_forbidden_array_path_sentinel_collision() -> None:
    """对象键 [] 不可冒充数组成员，从而获得 claim_target 豁免。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 禁止键优先级错误或真实数组成员被拒绝。
    """
    _reject(b'{"citations":{"[]":{"claim_target":"DECISION"}}}', AssessmentRejectionCode.FORBIDDEN_KEY)
    assert parse_agent_assessment_v1(GOLDEN.encode(), _context()).normalized_bytes == GOLDEN.encode()
