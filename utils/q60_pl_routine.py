"""S1 无异常标量编排与静态盘点；辅助结构成功绝不授予安装许可。

P0 仍缺完整源节点区间、局部块归属，I0 尚无 PL 表达式等价桥。
本模块显式保留这些缺口，所有验收默认拒绝；不调用项目正文或目录访问。
"""

from dataclasses import dataclass
from enum import Enum

from pglast.parser import ParseError

from utils.q60_body_contract import (
    BodyAnalysisResult, BodyInput, NodeCoverage, RejectionCode, ReturnConversionEvidence,
)
from utils.q60_pg16_ast import array, record
from utils.q60_pl_ast import NodeOrigin, ProcedureAST, parse_procedure
from utils.q60_pl_cfg import ControlFlowGraph, build_cfg
from utils.q60_pl_expression import (
    ExpressionAnalysis, ExpressionRequest, SqlEvidenceConsumer, analyze_expression,
)
from utils.q60_pl_scope import ConflictPolicy, effective_policy, parameter_scope


class RoutineRefusal(str, Enum):
    """S1 的结构、作用域及证据边界拒绝原因；详细结构错误另外保留。"""

    SQL_BRIDGE = "Q60_PL_SQL_EVIDENCE_BRIDGE_UNAVAILABLE"
    SOURCE_COVERAGE = "Q60_PL_COMPLETE_SOURCE_SPANS_REQUIRED"
    LOCAL_SCOPE = "Q60_PL_LOCAL_SCOPE_OWNERSHIP_REQUIRED"
    FIELD = "Q60_PL_FIELD_BINDING_REQUIRED"
    RETURN = "Q60_PL_RETURN_CONVERSION_REQUIRED"
    ABI = "Q60_PL_SCALAR_ABI_PROOF_REQUIRED"
    IDENTITY = "Q60_PL_ROUTINE_SOURCE_IDENTITY_MISMATCH"
    EXPRESSION = "Q60_PL_EXPRESSION_REQUEST_IDENTITY_MISMATCH"


@dataclass(frozen=True)
class S1Inspection:
    """只对原字节给出结构诊断；不包含伪造的类型、目录或实库结论。"""

    ast: ProcedureAST
    cfg: ControlFlowGraph
    policy: ConflictPolicy
    blockers: tuple[RoutineRefusal, ...]


def check_raise_format(message: str, parameter_count: int) -> None:
    """参数为原生 RAISE 消息及参数个数；返回无；负数或百分号占位数量不符抛 ValueError。"""
    placeholders = 0
    position = 0
    while position < len(message):
        if message[position] == "%":
            if position + 1 < len(message) and message[position + 1] == "%":
                position += 2
                continue
            placeholders += 1
        position += 1
    if parameter_count < 0 or placeholders != parameter_count:
        raise ValueError("Q60_PL_RAISE_PARAMETER_COUNT_MISMATCH")


def inspect_s1(source: bytes, configured: ConflictPolicy = ConflictPolicy.ERROR) -> S1Inspection:
    """参数为 CREATE 原字节及冻结编译策略；返回静态结构与缺口；语法/范围外形态抛异常。

    只接受原文 AST，不用任务19的结构投影；字段节点是待证引用，不当作 RECORD 声明。
    """
    ast = parse_procedure(source)
    policy = effective_policy(ast, configured)
    cfg = build_cfg(ast)
    blockers = [RoutineRefusal.SQL_BRIDGE, RoutineRefusal.SOURCE_COVERAGE, RoutineRefusal.RETURN]
    for node in ast.nodes:
        payload = record(node.payload)
        if node.kind == "PLpgSQL_stmt_raise":
            message = payload.get("message")
            if isinstance(message, str):
                check_raise_format(message, len(array(payload.get("params", []))))
        if (node.kind == "PLpgSQL_var" and node.origin != NodeOrigin.SYNTHETIC
                and isinstance(payload.get("lineno"), int)
                and RoutineRefusal.LOCAL_SCOPE not in blockers):
            blockers.append(RoutineRefusal.LOCAL_SCOPE)
        if node.kind == "PLpgSQL_recfield" and RoutineRefusal.FIELD not in blockers:
            blockers.append(RoutineRefusal.FIELD)
    return S1Inspection(ast, cfg, policy, tuple(blockers))


def _refused(request: BodyInput, reasons: tuple[str, ...],
             expressions: tuple[ExpressionAnalysis, ...] = ()) -> BodyAnalysisResult:
    """参数为原请求、缺口和表达式回执；返回0A000拒绝；无预期异常，证据不升级为通过。"""
    reason = ";".join(dict.fromkeys(reasons))
    evidence = tuple(tree for expression in expressions if expression.sql is not None
                     for tree in expression.sql.evidence)
    coverage = tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes)
    returns = ReturnConversionEvidence("pl-scalar-return", False, RoutineRefusal.RETURN.value, (), evidence)
    return BodyAnalysisResult(False, "0A000", RejectionCode.COMPLETE, reason, coverage, evidence, returns)


def analyze_s1(request: BodyInput, configured: ConflictPolicy = ConflictPolicy.ERROR,
               expressions: tuple[ExpressionRequest, ...] = (),
               consumer: SqlEvidenceConsumer | None = None) -> BodyAnalysisResult:
    """参数为冻结函数、冲突策略、逐状态片段与可选SQL消费者；返回S1默认拒绝；桥异常原样传播。

    先验原文和结构，再验参数作用域与片段同源身份，最后消费每个状态的SQL辅助证据。
    未提供片段不会获得空集通过；缺局部归属/完整span也不会用行号或参数帧替代。
    """
    try:
        request.validate()
        inspection = inspect_s1(request.source, configured)
        if inspection.ast.body_span != request.body_span:
            return _refused(request, (RoutineRefusal.IDENTITY.value,))
        scope = parameter_scope(inspection.ast, request.abi)
        scope.validate(inspection.ast)
        if request.abi.polymorphic or request.abi.returns_set or request.abi.table_columns:
            return _refused(request, (RoutineRefusal.ABI.value,))
        for expression in expressions:
            expression.scope.validate(inspection.ast)
            if (expression.body != request or expression.policy != inspection.policy
                    or expression.node_path not in {node.path for node in inspection.ast.nodes
                                                    if node.kind == "PLpgSQL_expr"}):
                return _refused(request, (RoutineRefusal.EXPRESSION.value,))
    except (ValueError, ParseError) as error:
        return _refused(request, (str(error),))
    results = tuple(analyze_expression(expression, consumer) for expression in expressions)
    reasons = tuple(blocker.value for blocker in inspection.blockers)
    return _refused(request, reasons + tuple(result.refusal.value for result in results), results)
