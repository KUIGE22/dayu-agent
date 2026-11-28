"""S1 表达式逐状态与公共SQL证据拒绝边界；替身不是实库证据桥。"""

from dataclasses import replace
from hashlib import sha256

import pytest

from utils.q60_body_contract import (
    AnalysisEnvironment, BodyAnalysisResult, BodyInput, EvidenceStage, FunctionABI,
    NodeCoverage, ReturnConversionEvidence, SourceSpan, TreeEvidence, TypeIdentity,
)
from utils.q60_pl_ast import parse_procedure
from utils.q60_pl_expression import (
    ExpressionContext, ExpressionRefusal, ExpressionRequest, ScalarState, analyze_expression,
)
from utils.q60_pl_scope import ConflictPolicy, parameter_scope

_INTEGER = TypeIdentity(23, "pg_catalog.int4")


def expression_request(body: str = "BEGIN RETURN 1; END") -> ExpressionRequest:
    """参数为合成正文；返回有完整测试身份的请求；非法正文抛解析异常。"""
    source = ("CREATE FUNCTION q.f(p integer) RETURNS integer LANGUAGE plpgsql AS $$" + body + "$$").encode()
    ast = parse_procedure(source)
    abi = FunctionABI("q", "f", ("p",), (_INTEGER,), _INTEGER)
    environment = AnalysisEnvironment(7, "11", 10, "pg_catalog,pg_temp", "on", False, (), (11,), "frontier")
    # 故意只用正文区间作测试片段，不能据此宣称完整源节点覆盖。
    request = BodyInput(source, sha256(source).hexdigest(), ast.body_span, abi, environment, (),
                        (("test_expression", ast.body_span),))
    scope = parameter_scope(ast, abi)
    state = ScalarState("entry", tuple((symbol.target, symbol.type) for symbol in scope.symbols))
    path = next(node.path for node in ast.nodes if node.kind == "PLpgSQL_expr")
    return ExpressionRequest(request, ast.body_span, path, scope, state,
                             ConflictPolicy.ERROR, ExpressionContext.RETURN, _INTEGER)


def sql_result(request: ExpressionRequest) -> BodyAnalysisResult:
    """参数为测试请求；返回故意声称成功的SQL替身回执；无预期异常。"""
    body = request.body
    evidence = tuple(TreeEvidence(stage, 7, "11", "statement", 91, body.source_sha256, ("test-tree",))
                     for stage in (EvidenceStage.PARSE, EvidenceStage.REWRITE))
    returns = ReturnConversionEvidence("sql-return", True, "test only", (), evidence)
    return BodyAnalysisResult(True, "00000", None, "test only",
                              (NodeCoverage("test_expression", request.span, ("test-path",), None),),
                              evidence, returns)


class Consumer:
    """显式携带冻结回执的测试消费者。"""

    def __init__(self, result: BodyAnalysisResult) -> None:
        """参数为替身回执；返回无；无预期异常。"""
        self.result = result

    def analyze(self, request: ExpressionRequest) -> BodyAnalysisResult:
        """参数为测试请求；返回预设回执；无预期异常。"""
        return self.result


@pytest.mark.parametrize("policy", list(ConflictPolicy))
def test_all_conflict_policies_require_real_bridge(policy: ConflictPolicy) -> None:
    """参数为三策略之一；返回无；策略替换冒充已验绑定抛断言。"""
    request = replace(expression_request(), policy=policy)
    assert analyze_expression(request).refusal == ExpressionRefusal.BRIDGE
    assert analyze_expression(request, Consumer(sql_result(request))).refusal == ExpressionRefusal.CONTEXT


@pytest.mark.parametrize("mutation", ["empty", "missing", "duplicate", "type", "span", "target", "path", "return"])
def test_invalid_state_is_rejected(mutation: str) -> None:
    """参数为单处状态变异；返回无；缺状态或跨语境目标未拒绝抛断言。"""
    request = expression_request()
    if mutation == "empty":
        request = replace(request, state=replace(request.state, key=""))
    elif mutation == "missing":
        request = replace(request, state=replace(request.state, types=()))
    elif mutation == "duplicate":
        request = replace(request, state=replace(request.state, types=request.state.types * 2))
    elif mutation == "type":
        identity, _ = request.state.types[0]
        request = replace(request, state=replace(request.state, types=((identity, replace(_INTEGER, oid=0)),)))
    elif mutation == "span":
        request = replace(request, span=SourceSpan(0, 1))
    elif mutation == "target":
        request = replace(request, target=None)
    elif mutation == "path":
        request = replace(request, node_path=())
    else:
        request = replace(request, target=replace(_INTEGER, oid=20))
    assert analyze_expression(request).refusal == ExpressionRefusal.STATE


@pytest.mark.parametrize("context", list(ExpressionContext))
def test_each_conversion_context_stays_unproved(context: ExpressionContext) -> None:
    """参数为转换语境；返回无；把SQL转换直接视作PL转换抛断言。"""
    request = replace(expression_request(), context=context)
    assert analyze_expression(request, Consumer(sql_result(request))).refusal == ExpressionRefusal.CONTEXT
    assert analyze_expression(replace(request, target=replace(_INTEGER, oid=0))).refusal == ExpressionRefusal.STATE


@pytest.mark.parametrize("mutation", ["pid", "xid", "source", "statement", "oid", "tree", "coverage", "stage", "proved", "accepted", "state", "path", "reason"])
def test_evidence_single_mutation_is_rejected(mutation: str) -> None:
    """参数为SQL证据的一处变异；返回无；身份或完整性变化未被识别抛断言。"""
    request = expression_request()
    result = sql_result(request)
    tree = result.evidence[0]
    identity = True
    if mutation == "pid":
        tree = replace(tree, backend_pid=8)
    elif mutation == "xid":
        tree = replace(tree, transaction_id="12")
    elif mutation == "source":
        tree = replace(tree, source_sha256="drift")
    elif mutation == "statement":
        tree = replace(tree, statement_sha256="")
    elif mutation == "oid":
        tree = replace(tree, function_oid=0)
    elif mutation == "tree":
        tree = replace(tree, trees=())
    else:
        identity = False
        if mutation == "coverage":
            result = replace(result, coverage=())
        elif mutation == "stage":
            result = replace(result, evidence=())
        elif mutation == "proved":
            result = replace(result, returns=replace(result.returns, proved=False))
        elif mutation == "accepted":
            result = replace(result, accepted=False)
        elif mutation == "state":
            result = replace(result, sqlstate="0A000")
        elif mutation == "path":
            result = replace(result, coverage=(replace(result.coverage[0], evidence_paths=()),))
        else:
            result = replace(result, coverage=(replace(result.coverage[0], rejection_reason="missing"),))
    if identity:
        result = replace(result, evidence=(tree, *result.evidence[1:]))
    expected = ExpressionRefusal.IDENTITY if identity else ExpressionRefusal.INCOMPLETE
    assert analyze_expression(request, Consumer(result)).refusal == expected


def test_bad_source_hash_raises_before_consumer() -> None:
    """参数无；返回无；源摘要漂移继续消费证据抛断言。"""
    request = expression_request()
    with pytest.raises(ValueError):
        analyze_expression(replace(request, body=replace(request.body, source_sha256="drift")))
