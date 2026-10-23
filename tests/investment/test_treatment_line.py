"""纯合成 TreatmentLineV1 的字面规则、来源矩阵与固定错误边界。"""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import FrozenInstanceError, fields, replace
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Callable, Never, TypeAlias, TypeVar, cast
from uuid import UUID

import pytest

import dayu.investment.domain.treatment_line as t
from dayu.investment.domain.agent_assessment import (
    AgentAssessmentV1,
    AssessmentDecisionV1,
    AssessmentParseError,
    CitationV1,
    ClaimKindV1,
    ClaimV1,
    ParsedAgentAssessmentV1,
)

# 合成 UUID/hash 逐字冻结；它们不指向生产证券、封存或持久行。
H_A = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
H_B = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
H_C = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
H_D = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
TENANT = UUID("10000000-0000-0000-0000-000000000001")
EXPERIMENT = UUID("10000000-0000-0000-0000-000000000002")
BATCH = UUID("10000000-0000-0000-0000-000000000003")
UNIT = UUID("10000000-0000-0000-0000-000000000004")
CANDIDATE = UUID("10000000-0000-0000-0000-000000000005")
SECURITY = UUID("10000000-0000-0000-0000-000000000006")
EB = UUID("10000000-0000-0000-0000-000000000007")
QP = UUID("10000000-0000-0000-0000-000000000008")
RECEIPT = UUID("10000000-0000-0000-0000-000000000009")
INVOCATION = UUID("10000000-0000-0000-0000-000000000010")
EVIDENCE = UUID("10000000-0000-0000-0000-000000000011")
AS_ID = UUID("10000000-0000-0000-0000-000000000012")
BINDING = UUID("10000000-0000-0000-0000-000000000013")
WINDOW = UUID("10000000-0000-0000-0000-000000000014")
ARMS = {
    "Q0": (
        UUID("20000000-0000-0000-0000-000000000001"),
        UUID("30000000-0000-0000-0000-000000000001"),
        UUID("40000000-0000-0000-0000-000000000001"),
        UUID("50000000-0000-0000-0000-000000000001"),
    ),
    "A1": (
        UUID("20000000-0000-0000-0000-000000000002"),
        UUID("30000000-0000-0000-0000-000000000002"),
        UUID("40000000-0000-0000-0000-000000000002"),
        UUID("50000000-0000-0000-0000-000000000002"),
    ),
    "A2": (
        UUID("20000000-0000-0000-0000-000000000003"),
        UUID("30000000-0000-0000-0000-000000000003"),
        UUID("40000000-0000-0000-0000-000000000003"),
        UUID("50000000-0000-0000-0000-000000000003"),
    ),
}

_DTO: TypeAlias = (
    t.SyntheticRefV1
    | t.SyntheticUnitIdentityV1
    | t.SyntheticArmV1
    | t.SyntheticEligibilityReceiptV1
    | t.SyntheticUnitAnchorV1
    | t.SyntheticBaselineLineV1
    | t.SyntheticPolicyV1
    | t.SyntheticOwnSlotV1
    | t.SyntheticPrimaryBindingV1
    | t.SyntheticAssessmentV1
    | t.SyntheticTreatmentInputV1
    | t.TreatmentLineCalculationV1
    | ParsedAgentAssessmentV1
    | AgentAssessmentV1
    | ClaimV1
    | CitationV1
)
_Change: TypeAlias = _DTO | UUID | str | int | bool | None
_D = TypeVar("_D", bound=_DTO)
_Expected: TypeAlias = tuple[int, str, str, str | None, str | None]


def _unsafe(value: _D, **changes: _Change) -> _D:
    """仅测试绕过构造。参数：value、具名变化。返回：敌意副本。异常：无。

    getattr 只复制固定 dataclass 字段，用于验证聚合边界不会信任旧校验。
    """
    result = object.__new__(type(value))
    for field in fields(value):
        object.__setattr__(
            result, field.name, changes[field.name] if field.name in changes else getattr(value, field.name)
        )
    return result


def _parsed(
    decision: str, canonical: str = "SYNTHETIC-SEC", eb: t.SyntheticRefV1 | None = None
) -> ParsedAgentAssessmentV1:
    """自构造 Parsed DTO。参数：decision、canonical、EB。返回：自绑定声明。异常：parser 校验异常。"""
    bundle = t.SyntheticRefV1(EB, 1, H_A) if eb is None else eb
    abstain = decision == "ABSTAIN"
    claims = (ClaimV1(0, "C0000", ClaimKindV1.UNCERTAINTY if abstain else ClaimKindV1.THESIS, "合成论点", (0,)),)
    citations = (CitationV1(0, 0, EVIDENCE, 1, H_B, "CLAIM:C0000"),)
    if not abstain:
        citations += (CitationV1(1, 0, EVIDENCE, 1, H_B, "DECISION"),)
    if decision in ("CAUTION", "REJECT"):
        claims += (ClaimV1(1, "C0001", ClaimKindV1.UNCERTAINTY, "合成不确定性", (2,)),)
        citations += (CitationV1(2, 0, EVIDENCE, 1, H_B, "CLAIM:C0001"),)
    a = AgentAssessmentV1(
        "AgentAssessmentV1",
        1,
        EXPERIMENT,
        UNIT,
        CANDIDATE,
        canonical,
        bundle.identifier,
        bundle.version,
        bundle.sha256,
        "FIXTURE_H",
        AssessmentDecisionV1(decision),
        0 if abstain else 700000,
        (),
        claims,
        citations,
    )
    # 独立编码已公开的自绑定格式，不调用 reducer 或生产 O25 hash。
    tree = {
        "schema_name": "AgentAssessmentV1",
        "schema_version": 1,
        "experiment_id": str(EXPERIMENT),
        "unit_id": str(UNIT),
        "candidate_id": str(CANDIDATE),
        "security_id": canonical,
        "evidence_bundle_id": str(bundle.identifier),
        "evidence_bundle_version": bundle.version,
        "evidence_bundle_sha256": bundle.sha256,
        "horizon_id": "FIXTURE_H",
        "decision": decision,
        "confidence_ppm": a.confidence_ppm,
        "risk_flags": [],
        "claims": [
            {
                "claim_ordinal": c.claim_ordinal,
                "claim_id": c.claim_id,
                "kind": c.kind.value,
                "display_text": c.display_text,
                "citation_ordinals": list(c.citation_ordinals),
            }
            for c in claims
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
            for c in citations
        ],
    }
    encoded = json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return ParsedAgentAssessmentV1(
        a, encoded, hashlib.sha256(b"DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE\x00" + encoded).hexdigest()
    )


def _fixture(
    arm: str = "A2",
    decision: str = "SUPPORT",
    b: int = 140,
    c: int = 100,
    lot: int = 10,
    cap: int = 375000,
    state: str = "VALIDATED",
    consumption: str = "USABLE",
    eligible: bool = True,
) -> t.SyntheticTreatmentInputV1:
    """构造逐字身份夹具。参数：数学/来源变化。返回：独立合成输入。异常：构造校验异常。"""
    identity = t.SyntheticUnitIdentityV1(
        TENANT,
        t.SyntheticRefV1(EXPERIMENT, 1, H_A),
        t.SyntheticRefV1(BATCH, 1, H_B),
        t.SyntheticRefV1(UNIT, 1, H_C),
        CANDIDATE,
        SECURITY,
    )
    eb, qp = t.SyntheticRefV1(EB, 1, H_A), t.SyntheticRefV1(QP, 1, H_D)
    eligibility = t.SyntheticEligibilityReceiptV1(
        t.SyntheticEligibilityV1.ELIGIBLE if eligible else t.SyntheticEligibilityV1.INELIGIBLE,
        None if eligible else "合成资格拒绝",
        1,
        H_A,
        H_B,
        t.SyntheticRefV1(RECEIPT, 1, H_C),
    )
    anchor = t.SyntheticUnitAnchorV1(identity, eb, qp, "FIXTURE_H", "SYNTHETIC-SEC", eligibility)
    arm_id, portfolio_id, ba_id, slot_id = ARMS[arm]
    member = t.SyntheticArmV1(arm_id, t.SyntheticArmCodeV1(arm))
    baseline = t.SyntheticBaselineLineV1(
        identity, member, t.SyntheticRefV1(portfolio_id, 1, H_A), t.SyntheticRefV1(ba_id, 1, H_B), qp, 0, H_C, c, b, lot
    )
    policy = t.SyntheticPolicyV1(qp, "TOWARD_ZERO", cap)
    slot = t.SyntheticOwnSlotV1(identity, member, slot_id, WINDOW, H_A, 0, H_B, H_C, 0, "PENDING") if eligible else None
    if not eligible or arm == "Q0":
        return t.SyntheticTreatmentInputV1(anchor, baseline, policy, slot, None, None)
    present = consumption == "USABLE" and state in ("VALIDATED", "ABSTAINED")
    failure = None if present else "合成底层失败"
    as_id, as_version, as_hash, as_state = (
        (AS_ID, 1, H_C, t.SyntheticAssessmentStateV1.SEALED) if present else (None, None, None, None)
    )
    parsed = _parsed("ABSTAIN" if state == "ABSTAINED" else decision) if present else None
    invocation, evidence = t.SyntheticRefV1(INVOCATION, 1, H_A), t.SyntheticRefV1(EVIDENCE, 1, H_B)
    evidence_state, disposition = t.SyntheticEvidenceStateV1(state), t.SyntheticConsumptionV1(consumption)
    binding = t.SyntheticPrimaryBindingV1(
        identity,
        eb,
        BINDING,
        H_D,
        t.SyntheticArmV1(ARMS["A1"][0], t.SyntheticArmCodeV1.A1),
        t.SyntheticArmV1(ARMS["A2"][0], t.SyntheticArmCodeV1.A2),
        invocation,
        evidence,
        evidence_state,
        disposition,
        failure,
        present,
        as_id,
        as_version,
        as_hash,
        as_state,
        H_D,
    )
    snapshot = t.SyntheticAssessmentV1(
        identity,
        eb,
        invocation,
        evidence,
        evidence_state,
        disposition,
        failure,
        as_id,
        as_version,
        as_hash,
        as_state,
        parsed,
    )
    return t.SyntheticTreatmentInputV1(anchor, baseline, policy, slot, binding, snapshot)


def _assert_result(value: t.SyntheticTreatmentInputV1, expected: _Expected) -> t.TreatmentLineCalculationV1:
    """断言全输出与直接构造。参数：source、独立期待。返回：结果。异常：AssertionError。"""
    result = t.reduce_treatment_line_v1(value)
    assert (
        result.treated_target_quantity,
        result.treatment_reason.value,
        result.local_disposition.value,
        result.fallback_marker,
        result.closed_reason,
    ) == expected
    assert result.source == value
    assert result.anchor == value.anchor
    assert result.baseline == value.baseline
    assert result.policy == value.policy
    assert result.own_slot == value.own_slot
    assert result.primary_binding == value.primary_binding
    assert result.assessment == value.assessment
    assert result.assessment_ref_sha256 == (
        None if value.primary_binding is None else value.primary_binding.assessment_ref_sha256
    )
    assert result.current_quantity == value.baseline.current_quantity
    assert result.baseline_target_quantity == value.baseline.baseline_target_quantity
    assert replace(result) == result == t.reduce_treatment_line_v1(value)
    return result


@pytest.mark.parametrize(
    "arm,decision,b,expected",
    [
        ("A1", "SUPPORT", 80, (80, "RISK_REDUCING", "ACTIONABLE", None, None)),
        ("A1", "SUPPORT", 100, (100, "BASELINE", "ACTIONABLE", None, None)),
        ("A1", "CAUTION", 80, (80, "RISK_REDUCING", "ACTIONABLE", None, None)),
        ("A1", "CAUTION", 100, (100, "BASELINE", "ACTIONABLE", None, None)),
        ("A1", "REJECT", 80, (80, "RISK_REDUCING", "ACTIONABLE", None, None)),
        ("A1", "REJECT", 100, (100, "BASELINE", "ACTIONABLE", None, None)),
        ("A2", "SUPPORT", 80, (80, "RISK_REDUCING", "ACTIONABLE", None, None)),
        ("A2", "SUPPORT", 100, (100, "BASELINE", "ACTIONABLE", None, None)),
        ("A2", "CAUTION", 80, (80, "RISK_REDUCING", "ACTIONABLE", None, None)),
        ("A2", "CAUTION", 100, (100, "BASELINE", "ACTIONABLE", None, None)),
        ("A2", "REJECT", 80, (80, "RISK_REDUCING", "ACTIONABLE", None, None)),
        ("A2", "REJECT", 100, (100, "BASELINE", "ACTIONABLE", None, None)),
    ],
)
def test_d07_literal_twelve(arm: str, decision: str, b: int, expected: _Expected) -> None:
    """十二个完整 D07 字面 oracle。参数：表项。返回：无。异常：AssertionError。"""
    result = _assert_result(_fixture(arm, decision, b), expected)
    for changes in (
        {"treated_target_quantity": b + 1},
        {"treatment_reason": t.TreatmentReasonV1.VETO},
        {"local_disposition": t.TreatmentDispositionV1.FALLBACK},
        {"fallback_marker": "ABSTAINED"},
        {"closed_reason": "UNIT_INELIGIBLE"},
    ):
        _error(lambda: replace(result, **changes), "RESULT_INVALID")
    if b == 100:
        _error(lambda: replace(result, treatment_reason=t.TreatmentReasonV1.RISK_REDUCING), "RESULT_INVALID")


@pytest.mark.parametrize("arm", ["Q0", "A1", "A2"])
def test_ineligible(arm: str) -> None:
    """D01 三臂不要求 slot。参数：arm。返回：无。异常：AssertionError。"""
    value = _fixture(arm, eligible=False)
    _assert_result(value, (100, "INELIGIBLE", "INELIGIBLE", None, "UNIT_INELIGIBLE"))
    _source_error(_unsafe(value, own_slot=_fixture(arm).own_slot), "SOURCE_MATRIX_INVALID")


@pytest.mark.parametrize("b", [80, 100, 140])
def test_q0(b: int) -> None:
    """D02 对三个数量关系一致。参数：b。返回：无。异常：AssertionError。"""
    _assert_result(_fixture("Q0", b=b), (b, "BASELINE", "ACTIONABLE", None, None))


@pytest.mark.parametrize("arm", ["A1", "A2"])
@pytest.mark.parametrize(
    "consumption,reason,disposition,closed",
    [
        ("AUDIT_ONLY_CANCELLED", "CANCELLED", "CANCELLED", "CANCEL_REQUESTED"),
        ("AUDIT_ONLY_DEADLINE", "CANCELLED", "CANCELLED", "DEADLINE_EXCEEDED"),
        ("AUDIT_ONLY_INTEGRITY", "FAILED_CLOSED", "FAILED_CLOSED", "INTEGRITY_QUARANTINED"),
    ],
)
@pytest.mark.parametrize("b", [80, 100, 140])
def test_audit_priority(arm: str, consumption: str, reason: str, disposition: str, closed: str, b: int) -> None:
    """D03–D05 先于数量关系。参数：字面表项。返回：无。异常：AssertionError。"""
    _assert_result(_fixture(arm, b=b, consumption=consumption), (100, reason, disposition, None, closed))


@pytest.mark.parametrize("arm", ["A1", "A2"])
@pytest.mark.parametrize("state", ["ABSTAINED", "OUTPUT_REJECTED", "NO_USABLE_RESULT"])
@pytest.mark.parametrize("b", [80, 100, 140])
def test_fallback_priority(arm: str, state: str, b: int) -> None:
    """D06 三 marker 优先于 B<=C。参数：表项。返回：无。异常：AssertionError。"""
    _assert_result(_fixture(arm, b=b, state=state), (b, "FALLBACK", "FALLBACK", state, None))


@pytest.mark.parametrize(
    "arm,decision,target,reason",
    [
        ("A1", "REJECT", 100, "VETO"),
        ("A2", "REJECT", 100, "VETO"),
        ("A1", "SUPPORT", 140, "BASELINE"),
        ("A2", "SUPPORT", 140, "BASELINE"),
        ("A1", "CAUTION", 140, "BASELINE"),
    ],
)
def test_d08_d10(arm: str, decision: str, target: int, reason: str) -> None:
    """D08 和完整 D10。参数：独立字面表项。返回：无。异常：AssertionError。"""
    _assert_result(_fixture(arm, decision), (target, reason, "ACTIONABLE", None, None))


@pytest.mark.parametrize(
    "c,b,lot,cap,expected",
    [
        (100, 140, 10, 375000, 110),
        (7, 20, 5, 0, 7),
        (7, 20, 5, 1000000, 17),
        (0, 99999999999999999999999999999999999999, 1, 1000000, 99999999999999999999999999999999999999),
        (105, 145, 10, 375000, 115),
    ],
)
def test_cap_independent_integer_oracle(c: int, b: int, lot: int, cap: int, expected: int) -> None:
    """D09 字面目标和独立 divmod 不变量。参数：表项。返回：无。异常：AssertionError。"""
    numerator, denominator = (b - c) * cap, 1000000 * lot
    count, remainder = divmod(numerator, denominator)
    assert numerator == count * denominator + remainder and 0 <= remainder < denominator
    assert expected == c + count * lot
    with localcontext() as context:
        context.prec = 2
        _assert_result(_fixture("A2", "CAUTION", b, c, lot, cap), (expected, "CAP", "ACTIONABLE", None, None))
    if b > 10**30:
        assert numerator > 2**127 - 1


def _error(
    action: Callable[[], _DTO], code: str, ambient: ZeroDivisionError | None = None
) -> t.TreatmentCalculationError:
    """断言固定异常及实际链。参数：action、code、ambient。返回：错误。异常：AssertionError。"""
    with pytest.raises(t.TreatmentCalculationError) as caught:
        action()
    error = caught.value
    assert error.code.value == code and str(error) == code and error.args == (code,)
    assert vars(error) == {"code": error.code}
    assert error.__cause__ is None
    assert error.__context__ is None or error.__context__ is ambient
    assert not isinstance(error.__context__, AssessmentParseError)
    return error


def _source_error(value: t.SyntheticTreatmentInputV1, code: str) -> None:
    """同一非法完整源覆盖四入口。参数：value、code。返回：无。异常：AssertionError。"""
    _error(lambda: t.reduce_treatment_line_v1(value), code)
    _error(
        lambda: t.SyntheticTreatmentInputV1(
            value.anchor, value.baseline, value.policy, value.own_slot, value.primary_binding, value.assessment
        ),
        code,
    )
    _error(lambda: replace(value), code)
    result = t.reduce_treatment_line_v1(_fixture())
    _error(lambda: replace(result, source=value, treated_target_quantity=-99, fallback_marker="污染"), code)


@pytest.mark.parametrize(
    "state,consumption,present",
    [
        ("VALIDATED", "USABLE", True),
        ("ABSTAINED", "USABLE", True),
        ("OUTPUT_REJECTED", "USABLE", False),
        ("NO_USABLE_RESULT", "USABLE", False),
        ("VALIDATED", "AUDIT_ONLY_CANCELLED", False),
        ("ABSTAINED", "AUDIT_ONLY_CANCELLED", False),
        ("OUTPUT_REJECTED", "AUDIT_ONLY_CANCELLED", False),
        ("NO_USABLE_RESULT", "AUDIT_ONLY_CANCELLED", False),
        ("VALIDATED", "AUDIT_ONLY_DEADLINE", False),
        ("ABSTAINED", "AUDIT_ONLY_DEADLINE", False),
        ("OUTPUT_REJECTED", "AUDIT_ONLY_DEADLINE", False),
        ("NO_USABLE_RESULT", "AUDIT_ONLY_DEADLINE", False),
        ("VALIDATED", "AUDIT_ONLY_INTEGRITY", False),
        ("ABSTAINED", "AUDIT_ONLY_INTEGRITY", False),
        ("OUTPUT_REJECTED", "AUDIT_ONLY_INTEGRITY", False),
        ("NO_USABLE_RESULT", "AUDIT_ONLY_INTEGRITY", False),
    ],
)
def test_sixteen_source_cells_and_two_inversions(state: str, consumption: str, present: bool) -> None:
    """十六格逐格正例及 failure/AS 存在性取反。参数：字面格。返回：无。异常：AssertionError。"""
    value = _fixture(state=state, consumption=consumption)
    binding, snapshot = value.primary_binding, value.assessment
    assert binding is not None and snapshot is not None
    assert binding.assessment_present is present
    assert (binding.failure_code is None) is present
    t.reduce_treatment_line_v1(value)
    failure = "同步取反" if present else None
    _source_error(
        _unsafe(
            value,
            primary_binding=replace(binding, failure_code=failure),
            assessment=replace(snapshot, failure_code=failure),
        ),
        "SOURCE_MATRIX_INVALID",
    )
    changes: dict[str, _Change] = (
        {"assessment_id": None, "assessment_version": None, "assessment_sha256": None, "assessment_state": None}
        if present
        else {
            "assessment_id": AS_ID,
            "assessment_version": 1,
            "assessment_sha256": H_C,
            "assessment_state": t.SyntheticAssessmentStateV1.SEALED,
        }
    )
    changed_binding = replace(binding, assessment_present=not present, **changes)
    changed_snapshot = replace(
        snapshot, parsed=None if present else _parsed("ABSTAIN" if state == "ABSTAINED" else "SUPPORT"), **changes
    )
    _source_error(_unsafe(value, primary_binding=changed_binding, assessment=changed_snapshot), "SOURCE_MATRIX_INVALID")


def _bad_sources() -> list[tuple[t.SyntheticTreatmentInputV1, str]]:
    """生成独立源故障与重叠。参数：无。返回：期待码列表。异常：夹具构造失败。"""
    value = _fixture()
    binding, snapshot, slot = value.primary_binding, value.assessment, value.own_slot
    assert binding is not None and snapshot is not None and slot is not None and snapshot.parsed is not None
    bad_eb = replace(binding.evidence_bundle, version=2)
    mismatch = replace(binding, evidence_bundle=bad_eb)
    invalid_lot = _unsafe(value.baseline, lot_size=0)
    corrupted = _unsafe(snapshot.parsed, normalized_bytes="不能泄漏")
    parser_broken = _unsafe(value, assessment=_unsafe(snapshot, parsed=corrupted))
    return [
        (_unsafe(value, baseline=_unsafe(value.baseline, current_quantity=True)), "INPUT_INVALID"),
        (_unsafe(value, primary_binding=mismatch), "IDENTITY_MISMATCH"),
        (_unsafe(value, own_slot=None), "SOURCE_MATRIX_INVALID"),
        (_unsafe(value, baseline=invalid_lot), "ARITHMETIC_INVALID"),
        (parser_broken, "INPUT_INVALID"),
        (
            _unsafe(
                value, baseline=_unsafe(invalid_lot, current_quantity=True), primary_binding=mismatch, own_slot=None
            ),
            "INPUT_INVALID",
        ),
        (_unsafe(value, primary_binding=mismatch, own_slot=None, baseline=invalid_lot), "IDENTITY_MISMATCH"),
        (_unsafe(value, own_slot=None, baseline=invalid_lot), "SOURCE_MATRIX_INVALID"),
        (_unsafe(value, primary_binding=mismatch, assessment=_unsafe(snapshot, parsed=corrupted)), "INPUT_INVALID"),
        (
            _unsafe(value, primary_binding=mismatch, assessment=replace(snapshot, parsed=_parsed("ABSTAIN"))),
            "IDENTITY_MISMATCH",
        ),
        (_unsafe(value, assessment=replace(snapshot, parsed=_parsed("ABSTAIN"))), "SOURCE_MATRIX_INVALID"),
    ]


def test_first_error_and_ambient_chains() -> None:
    """五阶段首错与调用方 ambient 不污染内部链。参数：无。返回：无。异常：AssertionError。"""
    cases = _bad_sources()
    valid_result = t.reduce_treatment_line_v1(_fixture())
    for source, code in cases:
        _source_error(source, code)
    for source, code in cases:
        try:
            _ = 1 / 0
        except ZeroDivisionError as ambient:
            before = ambient.__cause__, ambient.__context__, ambient.args
            for action in (
                lambda: t.reduce_treatment_line_v1(source),
                lambda: replace(source),
                lambda: t.SyntheticTreatmentInputV1(
                    source.anchor,
                    source.baseline,
                    source.policy,
                    source.own_slot,
                    source.primary_binding,
                    source.assessment,
                ),
                lambda: replace(valid_result, source=source, fallback_marker="污染"),
            ):
                _error(action, code, ambient)
            assert (ambient.__cause__, ambient.__context__, ambient.args) == before
    try:
        _ = 1 / 0
    except ZeroDivisionError as ambient:
        _error(lambda: replace(valid_result, fallback_marker="污染"), "RESULT_INVALID", ambient)
        assert ambient.__context__ is None and ambient.__cause__ is None


@pytest.mark.parametrize("bad", [True, 0.5, float("nan"), float("inf"), Decimal("100")])
def test_non_integer_quantities(bad: bool | float | Decimal) -> None:
    """拒绝隐式数值转换。参数：bad。返回：无。异常：AssertionError。"""
    value = _fixture()
    for field in ("current_quantity", "baseline_target_quantity", "lot_size"):
        _source_error(_unsafe(value, baseline=_unsafe(value.baseline, **{field: cast(int, bad)})), "INPUT_INVALID")
    _source_error(_unsafe(value, policy=_unsafe(value.policy, caution_cap_ppm=cast(int, bad))), "INPUT_INVALID")


@pytest.mark.parametrize(
    "field,bad", [("current_quantity", -1), ("baseline_target_quantity", 10**38), ("lot_size", 0), ("lot_size", 10**38)]
)
def test_integer_range(field: str, bad: int) -> None:
    """精确整数越界固定 V4。参数：字段、bad。返回：无。异常：AssertionError。"""
    value = _fixture()
    _source_error(_unsafe(value, baseline=_unsafe(value.baseline, **{field: bad})), "ARITHMETIC_INVALID")


@pytest.mark.parametrize("cap", [-1, 1000001])
def test_cap_range(cap: int) -> None:
    """PPM 边界固定 V4。参数：cap。返回：无。异常：AssertionError。"""
    value = _fixture()
    _source_error(_unsafe(value, policy=replace(value.policy, caution_cap_ppm=cap)), "ARITHMETIC_INVALID")


def test_identity_echoes() -> None:
    """独立身份逐字段比较且不掩盖缺失矩阵。参数：无。返回：无。异常：AssertionError。"""
    value = _fixture()
    binding, snapshot, slot = value.primary_binding, value.assessment, value.own_slot
    assert binding is not None and snapshot is not None and slot is not None
    for changed in (
        replace(binding, evidence_bundle=replace(binding.evidence_bundle, identifier=RECEIPT)),
        replace(binding, evidence_bundle=replace(binding.evidence_bundle, version=2)),
        replace(binding, evidence_bundle=replace(binding.evidence_bundle, sha256=H_D)),
        replace(binding, invocation=replace(binding.invocation, version=2)),
        replace(binding, evidence=replace(binding.evidence, sha256=H_D)),
        replace(binding, failure_code="原文不同"),
        replace(binding, evidence_state=t.SyntheticEvidenceStateV1.OUTPUT_REJECTED),
        replace(binding, consumption_disposition=t.SyntheticConsumptionV1.AUDIT_ONLY_CANCELLED),
        replace(binding, a1_arm=replace(binding.a1_arm, arm_code=t.SyntheticArmCodeV1.A2)),
        replace(binding, a2_arm=replace(binding.a2_arm, arm_code=t.SyntheticArmCodeV1.A1)),
        replace(binding, a2_arm=replace(binding.a2_arm, arm_id=binding.a1_arm.arm_id)),
        replace(binding, a2_arm=replace(binding.a2_arm, arm_id=RECEIPT)),
        replace(binding, assessment_id=RECEIPT),
        replace(binding, assessment_version=2),
        replace(binding, assessment_sha256=H_D),
    ):
        _source_error(_unsafe(value, primary_binding=changed), "IDENTITY_MISMATCH")
    for field in ("tenant_id", "candidate_id", "security_uuid"):
        changed = replace(value.baseline.identity, **{field: RECEIPT})
        _source_error(_unsafe(value, baseline=replace(value.baseline, identity=changed)), "IDENTITY_MISMATCH")
    for field in ("experiment", "decision_batch", "unit"):
        ref = getattr(value.baseline.identity, field)
        assert isinstance(ref, t.SyntheticRefV1)
        for changed_ref in (replace(ref, identifier=RECEIPT), replace(ref, version=2), replace(ref, sha256=H_D)):
            _source_error(
                _unsafe(
                    value,
                    baseline=replace(value.baseline, identity=replace(value.baseline.identity, **{field: changed_ref})),
                ),
                "IDENTITY_MISMATCH",
            )
    _source_error(
        _unsafe(value, baseline=replace(value.baseline, quant_policy=replace(value.baseline.quant_policy, version=2))),
        "IDENTITY_MISMATCH",
    )
    _source_error(
        _unsafe(value, policy=replace(value.policy, quant_policy=replace(value.policy.quant_policy, version=2))),
        "IDENTITY_MISMATCH",
    )
    _source_error(_unsafe(value, own_slot=replace(slot, arm=binding.a1_arm)), "IDENTITY_MISMATCH")
    _source_error(
        _unsafe(value, own_slot=replace(slot, identity=replace(slot.identity, tenant_id=RECEIPT))), "IDENTITY_MISMATCH"
    )
    _source_error(
        _unsafe(value, assessment=replace(snapshot, parsed=_parsed("SUPPORT", "OTHER-CANONICAL"))), "IDENTITY_MISMATCH"
    )
    for ref in (
        replace(snapshot.evidence_bundle, identifier=RECEIPT),
        replace(snapshot.evidence_bundle, version=2),
        replace(snapshot.evidence_bundle, sha256=H_D),
    ):
        _source_error(
            _unsafe(value, assessment=replace(snapshot, parsed=_parsed("SUPPORT", eb=ref))), "IDENTITY_MISMATCH"
        )
    _source_error(_unsafe(value, anchor=replace(value.anchor, horizon_id="OTHER_H")), "IDENTITY_MISMATCH")


def test_source_suffixes_and_text() -> None:
    """资格、slot、AS 后缀及原样文本容量。参数：无。返回：无。异常：AssertionError。"""
    for arm in ("Q0", "A1", "A2"):
        value = _fixture(arm)
        _source_error(_unsafe(value, own_slot=None), "SOURCE_MATRIX_INVALID")
        assert value.own_slot is not None
        for state in ("CANCELLED", "FAILED_CLOSED", "NO_TRADE", "UNKNOWN"):
            _source_error(
                _unsafe(value, own_slot=replace(value.own_slot, projection_state=state)), "SOURCE_MATRIX_INVALID"
            )
    value, model = _fixture("Q0"), _fixture()
    _source_error(
        _unsafe(value, primary_binding=model.primary_binding, assessment=model.assessment), "SOURCE_MATRIX_INVALID"
    )
    for arm in ("Q0", "A1", "A2"):
        ineligible = _fixture(arm, eligible=False)
        # 模型后缀保持当前 A 的身份匹配（Q0 不要求成员匹配）。
        suffix = _fixture("A1" if arm == "A1" else "A2")
        _source_error(
            _unsafe(ineligible, primary_binding=suffix.primary_binding, assessment=suffix.assessment),
            "SOURCE_MATRIX_INVALID",
        )
    binding, snapshot = model.primary_binding, model.assessment
    assert binding is not None and snapshot is not None
    for changed in (
        _unsafe(model, primary_binding=None),
        _unsafe(model, assessment=None),
        _unsafe(model, primary_binding=replace(binding, assessment_present=False)),
        _unsafe(model, assessment=replace(snapshot, parsed=None)),
    ):
        _source_error(changed, "SOURCE_MATRIX_INVALID")
    for field in ("assessment_id", "assessment_version", "assessment_sha256", "assessment_state"):
        _source_error(_unsafe(model, primary_binding=replace(binding, **{field: None})), "SOURCE_MATRIX_INVALID")
        _source_error(_unsafe(model, assessment=replace(snapshot, **{field: None})), "SOURCE_MATRIX_INVALID")
    for text in ("", "x" * 65, "\ud800", "\x00"):
        _source_error(
            _unsafe(
                model,
                primary_binding=replace(binding, failure_code=text),
                assessment=replace(snapshot, failure_code=text),
            ),
            "SOURCE_MATRIX_INVALID",
        )
    fallback = _fixture(state="OUTPUT_REJECTED")
    fb, fs = fallback.primary_binding, fallback.assessment
    assert fb is not None and fs is not None
    _assert_result(
        replace(
            fallback,
            primary_binding=replace(fb, failure_code=" 原样 文本 "),
            assessment=replace(fs, failure_code=" 原样 文本 "),
        ),
        (140, "FALLBACK", "FALLBACK", "OUTPUT_REJECTED", None),
    )
    for text in ("", "x" * 49, "\ud800", "\x00"):
        ineligible = _fixture(eligible=False)
        _source_error(
            _unsafe(
                ineligible,
                anchor=replace(
                    ineligible.anchor, eligibility=replace(ineligible.anchor.eligibility, ineligible_reason=text)
                ),
            ),
            "SOURCE_MATRIX_INVALID",
        )
    _source_error(
        _unsafe(
            model, anchor=replace(model.anchor, eligibility=replace(model.anchor.eligibility, ineligible_reason="额外"))
        ),
        "SOURCE_MATRIX_INVALID",
    )
    _source_error(_unsafe(model, policy=replace(model.policy, lot_rounding="FLOOR")), "SOURCE_MATRIX_INVALID")


def test_shapes_constructor_and_boundary() -> None:
    """具体类型、缺字段、未知 keyword 与 parser 边界。参数：无。返回：无。异常：AssertionError。"""
    value = _fixture()
    binding, snapshot = value.primary_binding, value.assessment
    assert binding is not None and snapshot is not None and snapshot.parsed is not None
    for bad_ref in (None, "A" * 64, "a" * 63, "g" * 64, 123):
        _source_error(_unsafe(value, primary_binding=_unsafe(binding, assessment_ref_sha256=bad_ref)), "INPUT_INVALID")
    for changes in (
        {"evidence_state": "UNKNOWN"},
        {"consumption_disposition": "UNKNOWN"},
        {"failure_code": 123},
        {"assessment_present": 1},
        {"assessment_state": "UNKNOWN"},
        {"assessment_version": True},
        {"assessment_id": UUID(int=0)},
        {"assessment_sha256": "BAD"},
    ):
        _source_error(_unsafe(value, primary_binding=_unsafe(binding, **changes)), "INPUT_INVALID")
    _source_error(
        _unsafe(value, baseline=_unsafe(value.baseline, arm=_unsafe(value.baseline.arm, arm_code="UNKNOWN"))),
        "INPUT_INVALID",
    )
    _source_error(
        _unsafe(value, anchor=_unsafe(value.anchor, eligibility=_unsafe(value.anchor.eligibility, result="UNKNOWN"))),
        "INPUT_INVALID",
    )
    _source_error(_unsafe(value, primary_binding=cast(t.SyntheticPrimaryBindingV1, {})), "INPUT_INVALID")
    _source_error(_unsafe(value, anchor=cast(t.SyntheticUnitAnchorV1, [])), "INPUT_INVALID")
    for altered in (
        _unsafe(snapshot.parsed, normalized_bytes="RAW_SECRET"),
        _unsafe(snapshot.parsed, parse_replay_sha256=H_D),
        _unsafe(snapshot.parsed, assessment=_unsafe(snapshot.parsed.assessment, decision="UNKNOWN")),
        cast(ParsedAgentAssessmentV1, object.__new__(ParsedAgentAssessmentV1)),
        _unsafe(snapshot.parsed, assessment=cast(AgentAssessmentV1, object.__new__(AgentAssessmentV1))),
        _unsafe(snapshot.parsed, assessment=_unsafe(snapshot.parsed.assessment, claims=cast(ClaimV1, "not tuple"))),
    ):
        _source_error(_unsafe(value, assessment=_unsafe(snapshot, parsed=altered)), "INPUT_INVALID")
    with pytest.raises(AssessmentParseError):
        replace(snapshot.parsed, parse_replay_sha256=H_D)
    for field in ("delta", "side"):
        kwargs = {field: cast(Never, "unexpected")}
        _error(
            lambda: t.SyntheticTreatmentInputV1(
                value.anchor,
                value.baseline,
                value.policy,
                value.own_slot,
                value.primary_binding,
                value.assessment,
                **kwargs,
            ),
            "INPUT_INVALID",
        )
        _error(lambda: t.reduce_treatment_line_v1(value, **kwargs), "INPUT_INVALID")
    _error(lambda: t.SyntheticRefV1(UUID(int=0), 1, H_A), "INPUT_INVALID")
    _error(lambda: replace(value.baseline, current_quantity=True), "INPUT_INVALID")
    _error(lambda: replace(snapshot, failure_code=cast(str, 1)), "INPUT_INVALID")
    _error(lambda: t.reduce_treatment_line_v1(cast(t.SyntheticTreatmentInputV1, {})), "INPUT_INVALID")


def test_result_echo_and_field_tampering() -> None:
    """源合法时全部结果篡改为 V5。参数：无。返回：无。异常：AssertionError。"""
    result = t.reduce_treatment_line_v1(_fixture())
    for field, changed in (
        ("anchor", replace(result.anchor, horizon_id="OTHER")),
        ("baseline", replace(result.baseline, lot_size=11)),
        ("baseline", replace(result.baseline, portfolio=replace(result.baseline.portfolio, sha256=H_D))),
        (
            "baseline",
            replace(result.baseline, baseline_allocation=replace(result.baseline.baseline_allocation, sha256=H_D)),
        ),
        ("policy", replace(result.policy, caution_cap_ppm=1)),
        ("own_slot", None),
        ("primary_binding", None),
        ("assessment", None),
        ("assessment_ref_sha256", H_A),
        ("current_quantity", True),
        ("baseline_target_quantity", -1),
        ("treated_target_quantity", True),
        ("treated_target_quantity", 101),
        ("treatment_reason", "BASELINE"),
        ("local_disposition", "ACTIONABLE"),
        ("fallback_marker", "ABSTAINED"),
        ("closed_reason", "CANCEL_REQUESTED"),
    ):
        _error(lambda: replace(result, **{field: changed}), "RESULT_INVALID")
    fallback = t.reduce_treatment_line_v1(_fixture(state="OUTPUT_REJECTED"))
    for marker in (None, "", "UNKNOWN", "x" * 49, "x" * 64, "非ASCII", 123):
        _error(lambda: replace(fallback, fallback_marker=marker), "RESULT_INVALID")
    _error(lambda: replace(result, closed_reason=123), "RESULT_INVALID")
    # 原源合法地改变后必须重算；保留旧 echo 的结果被拒绝。
    changed_source = replace(result.source, baseline=replace(result.baseline, baseline_target_quantity=150))
    _error(lambda: replace(result, source=changed_source), "RESULT_INVALID")
    assert t.reduce_treatment_line_v1(changed_source).treated_target_quantity == 150
    with pytest.raises(FrozenInstanceError):
        setattr(result, "treated_target_quantity", 999)
    assert not hasattr(result, "__dict__")


def test_negative_capabilities_and_shared_declared_binding() -> None:
    """合法合成声明不能认证真实映射、AS seal 或 ref preimage。参数：无。返回：无。异常：AssertionError。"""
    a1, a2 = _fixture("A1"), _fixture("A2")
    assert a1.primary_binding == a2.primary_binding and a1.assessment == a2.assessment
    assert a1.own_slot != a2.own_slot and a1.baseline != a2.baseline
    binding, snapshot = a2.primary_binding, a2.assessment
    assert binding is not None and snapshot is not None
    changed = replace(a2, primary_binding=replace(binding, assessment_ref_sha256=H_A))
    assert t.reduce_treatment_line_v1(a2).assessment_ref_sha256 == H_D
    assert t.reduce_treatment_line_v1(changed).assessment_ref_sha256 == H_A
    # 没有真实主数据查询：自洽但虚构的 canonical 与合法自构造 Parsed 仍可通过。
    invented = replace(
        a2,
        anchor=replace(a2.anchor, security_canonical_expected="INVENTED-CANONICAL"),
        assessment=replace(snapshot, parsed=_parsed("SUPPORT", "INVENTED-CANONICAL")),
    )
    assert t.reduce_treatment_line_v1(invented).anchor.security_canonical_expected == "INVENTED-CANONICAL"
    assert type(snapshot.parsed) is ParsedAgentAssessmentV1


def test_pure_imports_and_no_persistent_identity() -> None:
    """静态核纯模块依赖与字段边界。参数：无。返回：无。异常：AssertionError。"""
    tree = ast.parse(Path(t.__file__).read_text())
    imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imports <= {"__future__", "dataclasses", "enum", "typing", "uuid", "dayu.investment.domain.agent_assessment"}
    assert {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names} == {"re"}
    assert {f.name for f in fields(t.TreatmentLineCalculationV1)}.isdisjoint(
        {"treatment_line_id", "version", "sha256", "created_at", "delta", "side", "risk_direction"}
    )
    assert {f.name for f in fields(t.SyntheticBaselineLineV1)}.isdisjoint({"delta", "side", "risk_direction"})


def test_missing_fields_and_broken_result_echoes() -> None:
    """敌意缺字段统一固定码。参数：无。返回：无。异常：AssertionError。"""
    value = _fixture()
    assert value.assessment is not None and value.assessment.parsed is not None
    parsed = value.assessment.parsed
    for changed in (
        _unsafe(parsed, assessment=_unsafe(parsed.assessment, claims=cast(ClaimV1, (object.__new__(ClaimV1),)))),
        _unsafe(
            parsed, assessment=_unsafe(parsed.assessment, citations=cast(CitationV1, (object.__new__(CitationV1),)))
        ),
    ):
        _source_error(_unsafe(value, assessment=_unsafe(value.assessment, parsed=changed)), "INPUT_INVALID")
    _source_error(
        _unsafe(value, anchor=cast(t.SyntheticUnitAnchorV1, object.__new__(t.SyntheticUnitAnchorV1))), "INPUT_INVALID"
    )
    result = t.reduce_treatment_line_v1(value)
    for name, changed in (
        ("anchor", cast(t.SyntheticUnitAnchorV1, object.__new__(t.SyntheticUnitAnchorV1))),
        ("baseline", _unsafe(value.baseline, current_quantity=True)),
        ("assessment", _unsafe(value.assessment, parsed=_unsafe(parsed, parse_replay_sha256=H_D))),
    ):
        _error(lambda: replace(result, **{name: changed}), "RESULT_INVALID")
    _error(lambda: replace(result, anchor=cast(t.SyntheticUnitAnchorV1, [])), "RESULT_INVALID")


def test_quantity_and_numpy_are_not_atomic_integer_inputs() -> None:
    """现有 Quantity 与 NumPy 标量不隐式转整数。参数：无。返回：无。异常：AssertionError。"""
    from dayu.investment.domain.money import Quantity
    import numpy as np

    value = _fixture()
    for invalid in (Quantity(Decimal("100")), np.int64(100)):
        _source_error(
            _unsafe(value, baseline=_unsafe(value.baseline, current_quantity=cast(int, invalid))), "INPUT_INVALID"
        )


def test_missing_and_extra_arguments_have_fixed_input_error() -> None:
    """调用形状在标准初始化前拒绝。参数：无。返回：无。异常：AssertionError。"""
    value = _fixture()
    _error(lambda: t.SyntheticRefV1.__new__(t.SyntheticRefV1), "INPUT_INVALID")
    _error(lambda: t.SyntheticTreatmentInputV1.__new__(t.SyntheticTreatmentInputV1), "INPUT_INVALID")
    _error(lambda: t.TreatmentLineCalculationV1.__new__(t.TreatmentLineCalculationV1), "INPUT_INVALID")
    _error(lambda: t.reduce_treatment_line_v1(), "INPUT_INVALID")
    extra = cast(Never, "extra")
    _error(lambda: t.SyntheticRefV1.__new__(t.SyntheticRefV1, RECEIPT, 1, H_A, extra), "INPUT_INVALID")
    _error(lambda: t.reduce_treatment_line_v1(value, extra), "INPUT_INVALID")
    _error(lambda: t.SyntheticRefV1.__new__(t.SyntheticRefV1, RECEIPT, 1, H_A, delta=extra), "INPUT_INVALID")


def test_canonical_declaration_does_not_invent_a_length_limit() -> None:
    """canonical 按 parser 文本契约检查，不新造容量规则。参数：无。返回：无。异常：AssertionError。"""
    value = _fixture()
    assert value.assessment is not None
    canonical = "SYNTHETIC-" + "X" * 300
    consistent = replace(
        value,
        anchor=replace(value.anchor, security_canonical_expected=canonical),
        assessment=replace(value.assessment, parsed=_parsed("SUPPORT", canonical)),
    )
    assert t.reduce_treatment_line_v1(consistent).anchor.security_canonical_expected == canonical


def test_duplicate_position_and_keyword_shape_is_fixed() -> None:
    """重复参数在分配前固定拒绝，不泄漏 Python TypeError。参数：无。返回：无。异常：AssertionError。"""
    value = _fixture()
    _error(lambda: t.SyntheticRefV1.__new__(t.SyntheticRefV1, RECEIPT, 1, H_A, identifier=RECEIPT), "INPUT_INVALID")
    _error(lambda: t.reduce_treatment_line_v1(value, value=value), "INPUT_INVALID")
    assert t.SyntheticRefV1(identifier=RECEIPT, version=1, sha256=H_A) == t.SyntheticRefV1(RECEIPT, 1, H_A)
    assert t.reduce_treatment_line_v1(value=value) == t.reduce_treatment_line_v1(value)


_DirectConstructor: TypeAlias = Callable[[dict[str, Never]], _DTO]


def _constructor_keyword_cases() -> list[tuple[_DTO, _DirectConstructor]]:
    """列举十二个公开 DTO 的完整合法构造。参数：无。返回：实例/直接调用对。异常：夹具异常。"""
    source = _fixture()
    anchor, baseline, policy = source.anchor, source.baseline, source.policy
    identity, arm, receipt = anchor.identity, baseline.arm, anchor.eligibility
    slot, binding, snapshot = source.own_slot, source.primary_binding, source.assessment
    assert slot is not None and binding is not None and snapshot is not None
    result = t.reduce_treatment_line_v1(source)
    ref = identity.experiment
    return [
        (ref, lambda extra: t.SyntheticRefV1(ref.identifier, ref.version, ref.sha256, **extra)),
        (
            identity,
            lambda extra: t.SyntheticUnitIdentityV1(
                identity.tenant_id,
                identity.experiment,
                identity.decision_batch,
                identity.unit,
                identity.candidate_id,
                identity.security_uuid,
                **extra,
            ),
        ),
        (arm, lambda extra: t.SyntheticArmV1(arm.arm_id, arm.arm_code, **extra)),
        (
            receipt,
            lambda extra: t.SyntheticEligibilityReceiptV1(
                receipt.result,
                receipt.ineligible_reason,
                receipt.policy_version,
                receipt.policy_sha256,
                receipt.input_sha256,
                receipt.receipt,
                **extra,
            ),
        ),
        (
            anchor,
            lambda extra: t.SyntheticUnitAnchorV1(
                anchor.identity,
                anchor.evidence_bundle,
                anchor.quant_policy,
                anchor.horizon_id,
                anchor.security_canonical_expected,
                anchor.eligibility,
                **extra,
            ),
        ),
        (
            baseline,
            lambda extra: t.SyntheticBaselineLineV1(
                baseline.identity,
                baseline.arm,
                baseline.portfolio,
                baseline.baseline_allocation,
                baseline.quant_policy,
                baseline.line_ordinal,
                baseline.line_sha256,
                baseline.current_quantity,
                baseline.baseline_target_quantity,
                baseline.lot_size,
                **extra,
            ),
        ),
        (
            policy,
            lambda extra: t.SyntheticPolicyV1(
                policy.quant_policy, policy.lot_rounding, policy.caution_cap_ppm, **extra
            ),
        ),
        (
            slot,
            lambda extra: t.SyntheticOwnSlotV1(
                slot.identity,
                slot.arm,
                slot.decision_slot_id,
                slot.execution_window_id,
                slot.slot_sha256,
                slot.last_event_ordinal,
                slot.last_event_sha256,
                slot.projection_sha256,
                slot.row_version,
                slot.projection_state,
                **extra,
            ),
        ),
        (
            binding,
            lambda extra: t.SyntheticPrimaryBindingV1(
                binding.identity,
                binding.evidence_bundle,
                binding.binding_id,
                binding.binding_sha256,
                binding.a1_arm,
                binding.a2_arm,
                binding.invocation,
                binding.evidence,
                binding.evidence_state,
                binding.consumption_disposition,
                binding.failure_code,
                binding.assessment_present,
                binding.assessment_id,
                binding.assessment_version,
                binding.assessment_sha256,
                binding.assessment_state,
                binding.assessment_ref_sha256,
                **extra,
            ),
        ),
        (
            snapshot,
            lambda extra: t.SyntheticAssessmentV1(
                snapshot.identity,
                snapshot.evidence_bundle,
                snapshot.invocation,
                snapshot.evidence,
                snapshot.evidence_state,
                snapshot.consumption_disposition,
                snapshot.failure_code,
                snapshot.assessment_id,
                snapshot.assessment_version,
                snapshot.assessment_sha256,
                snapshot.assessment_state,
                snapshot.parsed,
                **extra,
            ),
        ),
        (
            source,
            lambda extra: t.SyntheticTreatmentInputV1(
                source.anchor,
                source.baseline,
                source.policy,
                source.own_slot,
                source.primary_binding,
                source.assessment,
                **extra,
            ),
        ),
        (
            result,
            lambda extra: t.TreatmentLineCalculationV1(
                result.source,
                result.anchor,
                result.baseline,
                result.policy,
                result.own_slot,
                result.primary_binding,
                result.assessment,
                result.assessment_ref_sha256,
                result.current_quantity,
                result.baseline_target_quantity,
                result.treated_target_quantity,
                result.treatment_reason,
                result.local_disposition,
                result.fallback_marker,
                result.closed_reason,
                **extra,
            ),
        ),
    ]


@pytest.mark.parametrize("keyword", ["cls", "self", "positional", "unknown"])
def test_all_twelve_constructor_internal_names_are_unknown(keyword: str) -> None:
    """内部参数名也须经固定错误边界。参数：未知 keyword。返回：无。异常：AssertionError。"""
    cases = _constructor_keyword_cases()
    assert len(cases) == 12 and len({type(value) for value, _ in cases}) == 12
    extra = {keyword: cast(Never, "EXTRA")}
    for value, direct in cases:
        _error(lambda: direct(extra), "INPUT_INVALID")
        _error(lambda: replace(value, **extra), "INPUT_INVALID")
        assert direct({}) == value
        try:
            _ = 1 / 0
        except ZeroDivisionError as ambient:
            before = ambient.__cause__, ambient.__context__, ambient.args
            _error(lambda: direct(extra), "INPUT_INVALID", ambient)
            _error(lambda: replace(value, **extra), "INPUT_INVALID", ambient)
            assert (ambient.__cause__, ambient.__context__, ambient.args) == before


def test_constructor_cls_keyword_with_all_named_fields_is_fixed() -> None:
    """纯 keyword 调用也在分配前拒绝 cls。参数：无。返回：无。异常：AssertionError。"""
    extra = {"cls": cast(Never, "EXTRA")}
    _error(lambda: t.SyntheticRefV1(identifier=RECEIPT, version=1, sha256=H_A, **extra), "INPUT_INVALID")
    _error(
        lambda: t.SyntheticRefV1.__new__(t.SyntheticRefV1, identifier=RECEIPT, version=1, sha256=H_A, **extra),
        "INPUT_INVALID",
    )
