"""S1 编排、原文57项及默认拒绝回归；不声称实库运行通过。"""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from dayu.investment.domain.evidence import JsonValue
from tests.cli.workspace_migrations.test_q60_pl_expression import Consumer, expression_request, sql_result
from utils.q60_body_contract import RejectionCode, SourceSpan
from utils.q60_pg16_ast import array, record
from utils.q60_pl_routine import RoutineRefusal, analyze_s1, check_raise_format, inspect_s1
from utils.q60_pl_scope import ConflictPolicy

_SAMPLES = Path("/tmp/q60_task19/revised-batches.json")


@pytest.mark.parametrize("message,count", [("", 0), ("%%", 0), ("%%%", 1), ("% %", 2), ("中文 % %%", 1)])
def test_raise_format_positive_and_single_mutation(message: str, count: int) -> None:
    """参数为合法格式与个数；返回无；增加一个占位符未拒绝抛断言。"""
    check_raise_format(message, count)
    with pytest.raises(ValueError, match="Q60_PL_RAISE_PARAMETER_COUNT_MISMATCH"):
        check_raise_format(message + "%", count)
    with pytest.raises(ValueError):
        check_raise_format(message, -1)


@pytest.mark.parametrize("body", [
    "BEGIN RETURN '1'::text; END",
    "BEGIN RETURN 'x'::text; END",
    "BEGIN RETURN q.no_call(); END",
    "BEGIN IF false THEN RETURN q.no_call(); END IF; RETURN 1; END",
    "BEGIN CASE 1 WHEN 1 THEN RETURN 1; ELSE RETURN q.no_call(); END CASE; END",
    "BEGIN RAISE NOTICE '%',1; RETURN 1; END",
    "BEGIN RAISE NOTICE USING MESSAGE=q.no_call()::text; RETURN 1; END",
    "DECLARE v integer:=1; BEGIN v:=q.no_call(); RETURN v; END",
])
def test_delayed_return_and_calls_never_pass_on_parse_alone(body: str) -> None:
    """参数为语法可过的正反例；返回无；延迟转换、调用或不可达分支被误放行抛断言。"""
    expression = expression_request(body)
    result = analyze_s1(expression.body)
    assert not result.accepted and result.sqlstate == "0A000"
    assert result.rejection == RejectionCode.COMPLETE
    assert not result.returns.proved
    assert RoutineRefusal.SQL_BRIDGE.value in result.reason
    assert RoutineRefusal.SOURCE_COVERAGE.value in result.reason
    assert all(node.rejection_reason and not node.evidence_paths for node in result.coverage)


def test_inspection_distinguishes_local_and_field_blockers() -> None:
    """参数无；返回无；把局部datum或复合字段当已验标量抛断言。"""
    local = inspect_s1(expression_request("DECLARE v integer; BEGIN RETURN v; END").body.source)
    assert RoutineRefusal.LOCAL_SCOPE in local.blockers
    source = b"CREATE FUNCTION q.f(p q.t) RETURNS int LANGUAGE plpgsql AS $$BEGIN RETURN p.i; END$$"
    assert RoutineRefusal.FIELD in inspect_s1(source).blockers
    case = expression_request("BEGIN CASE 1 WHEN 1 THEN RETURN 1; ELSE RETURN 0; END CASE; END")
    assert RoutineRefusal.LOCAL_SCOPE not in inspect_s1(case.body.source).blockers


def test_expression_consumer_remains_diagnostic_only() -> None:
    """参数无；返回无；SQL替身成功绕过PL语境或返回证据抛断言。"""
    expression = expression_request()
    result = analyze_s1(expression.body, expressions=(expression,), consumer=Consumer(sql_result(expression)))
    assert not result.accepted and len(result.evidence) == 2
    assert "Q60_PL_CONTEXT_BINDING_CONTRACT_REQUIRED" in result.reason
    assert not result.returns.conversion_oids and not result.returns.proved


def test_scope_parameter_count_is_not_silently_truncated() -> None:
    """参数无；返回无；ABI参数名字与类型数量不等未拒绝抛断言。"""
    expression = expression_request()
    request = replace(expression.body, abi=replace(expression.body.abi, parameter_names=()))
    assert "Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED" in analyze_s1(request).reason


@pytest.mark.parametrize("mutation", ["hash", "span", "abi", "set", "table", "policy", "path", "source", "scope", "syntax"])
def test_single_identity_or_unsupported_mutation(mutation: str) -> None:
    """参数为单处源、ABI、环境或请求变异；返回无；越界未拒绝抛断言。"""
    expression = expression_request()
    request = expression.body
    if mutation == "hash":
        request = replace(request, source_sha256="drift")
    elif mutation == "span":
        request = replace(request, body_span=SourceSpan(request.body_span.start + 1, request.body_span.end))
    elif mutation == "abi":
        request = replace(request, abi=replace(request.abi, polymorphic=True))
    elif mutation == "set":
        request = replace(request, abi=replace(request.abi, returns_set=True))
    elif mutation == "table":
        request = replace(request, abi=replace(request.abi, table_columns=(("v", request.abi.result),)))
    elif mutation == "policy":
        expression = replace(expression, policy=ConflictPolicy.COLUMN)
    elif mutation == "path":
        expression = replace(expression, node_path=("fake",))
    elif mutation == "source":
        expression = replace(expression, body=replace(request, source_sha256="drift"))
    elif mutation == "scope":
        block = replace(expression.scope.block, source_sha256="drift")
        expression = replace(expression, scope=replace(expression.scope, block=block))
    else:
        source = request.source.replace(b"RETURN 1", b"RETURN (")
        request = replace(request, source=source, source_sha256=sha256(source).hexdigest())
    result = analyze_s1(request, expressions=(expression,))
    assert not result.accepted and result.reason
    assert not result.evidence


@pytest.mark.parametrize("policy", list(ConflictPolicy))
def test_source_directive_controls_expression_policy(policy: ConflictPolicy) -> None:
    """参数为三种编译策略；返回无；忽略源码指令或跨策略复用回执抛断言。"""
    expression = expression_request("#variable_conflict " + policy.value + "\nBEGIN RETURN 1; END")
    assert inspect_s1(expression.body.source).policy == policy
    expression = replace(expression, policy=policy)
    result = analyze_s1(expression.body, expressions=(expression,))
    assert RoutineRefusal.EXPRESSION.value not in result.reason
    assert RoutineRefusal.SQL_BRIDGE.value in result.reason


@pytest.mark.skipif(not _SAMPLES.exists(), reason="任务19外部精确清单不存在")
def test_exact_57_sources_have_explicit_static_refusals() -> None:
    """参数无；返回无；逐id/摘要/结构或拒绝数漂移抛断言；不构造虚假实库环境。"""
    document: JsonValue = json.loads(_SAMPLES.read_text())
    samples = [record(item) for item in array(document) if record(item)["revised_batch"] == "S1-scalar"]
    assert len(samples) == 57 and len({str(item["id"]) for item in samples}) == 57
    local = fields = 0
    for sample in samples:
        source = str(sample["source"]).encode()
        assert sha256(source).hexdigest() == sample["sha256"]
        assert sample["projected"] is False
        inspection = inspect_s1(source)
        assert inspection.cfg.source_sha256 == sample["sha256"]
        assert RoutineRefusal.SQL_BRIDGE in inspection.blockers
        assert RoutineRefusal.SOURCE_COVERAGE in inspection.blockers
        local += RoutineRefusal.LOCAL_SCOPE in inspection.blockers
        fields += RoutineRefusal.FIELD in inspection.blockers
    assert local >= 15 and fields == 20
