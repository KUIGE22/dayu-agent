"""S2 原文盘点与默认拒绝编排；复用 S1，不另造异常 CFG 或 SQL 绑定器。"""

from dataclasses import dataclass

from pglast.parser import ParseError

from utils.q60_body_contract import (
    BodyAnalysisResult, BodyInput, NodeCoverage, RejectionCode,
    ReturnConversionEvidence, TrustedPredecessors,
)
from utils.q60_pg16_ast import array, record
from utils.q60_pl_ast import ProcedureAST, parse_procedure
from utils.q60_pl_cfg import build_cfg
from utils.q60_pl_exception import (
    ExceptionHandler, native_raise_option, validate_raise_options, validate_stacked_items,
)
from utils.q60_pl_expression import ExpressionRequest, SqlEvidenceConsumer, analyze_expression
from utils.q60_pl_routine import RoutineRefusal, analyze_s1, check_raise_format
from utils.q60_pl_scope import ConflictPolicy, effective_policy, parameter_scope

_EXCEPTION = "PLpgSQL_exception"
_BLOCKERS = (RoutineRefusal.SQL_BRIDGE.value, RoutineRefusal.SOURCE_COVERAGE.value,
             RoutineRefusal.RETURN.value, "Q60_PL_EXCEPTION_PREFIX_STATES_REQUIRED")


@dataclass(frozen=True)
class S2Inspection:
    """原文 handler 清单及诚实缺口；不把语法解析成功视为静态通过。"""

    ast: ProcedureAST
    handlers: tuple[ExceptionHandler, ...]
    blockers: tuple[str, ...]


def inspect_s2(source: bytes, configured: ConflictPolicy = ConflictPolicy.ERROR) -> S2Inspection:
    """参数为完整原字节与编译策略；返回 handler 和缺口；无异常块或非法语法抛异常。"""
    ast = parse_procedure(source)
    effective_policy(ast, configured)
    handlers: list[ExceptionHandler] = []
    for node in ast.nodes:
        payload = record(node.payload)
        if node.kind == _EXCEPTION:
            conditions = tuple(record(record(item)["PLpgSQL_condition"])["condname"]
                               for item in array(payload.get("conditions", [])))
            if not conditions or any(not isinstance(item, str) for item in conditions):
                raise ValueError("Q60_PL_HANDLER_INVALID")
            handlers.append(ExceptionHandler(node.path, tuple(str(item) for item in conditions)))
        if node.kind == "PLpgSQL_stmt_raise" and isinstance(payload.get("message"), str):
            check_raise_format(str(payload["message"]), len(array(payload.get("params", []))))
        if node.kind == "PLpgSQL_stmt_raise":
            options: list[str] = []
            for item in array(payload.get("options", [])):
                number = record(record(item)["PLpgSQL_raise_option"]).get("opt_type")
                if not isinstance(number, int):
                    raise ValueError("Q60_PL_RAISE_OPTION_UNKNOWN")
                options.append(native_raise_option(number))
            validate_raise_options(tuple(options), has_message="message" in payload,
                                   has_condition="condname" in payload)
        if node.kind == "PLpgSQL_stmt_getdiag":
            if payload.get("is_stacked") is not True:
                raise ValueError("Q60_PL_CURRENT_DIAGNOSTICS_REQUIRES_S3")
            items = tuple(str(record(record(item)["PLpgSQL_diag_item"])["kind"])
                          for item in array(payload.get("diag_items", [])))
            validate_stacked_items(items, _EXCEPTION in node.path)
    if not handlers:
        raise ValueError("Q60_PL_S2_EXCEPTION_REQUIRED")
    blockers: list[str] = list(_BLOCKERS)
    try:
        build_cfg(ast)
    except ValueError as error:
        # 冻结 S1 CFG 不支持异常；保留其原拒绝，禁止投影/删除 handler 后谎称完整建图。
        blockers.append(str(error))
    return S2Inspection(ast, tuple(handlers), tuple(blockers))


def analyze_s2(request: BodyInput, consumer_step: str, predecessors: TrustedPredecessors,
               configured: ConflictPolicy = ConflictPolicy.ERROR,
               expressions: tuple[ExpressionRequest, ...] = (),
               consumer: SqlEvidenceConsumer | None = None) -> BodyAnalysisResult:
    """参数为冻结请求、消费步骤、可信登记能力及表达式；返回拒绝回执；非预期桥异常传播。

    通过公共协议逐地址认证真实登记表；报告清单不作为可信输入。S1 的结构拒绝和
    逐状态表达式拒绝均保留，缺异常前缀/完整覆盖时永不产生 accepted=True。
    """
    reasons: list[str] = []
    results: list[BodyAnalysisResult] = []
    try:
        request.validate()
        if not consumer_step:
            raise ValueError("Q60_PL_CONSUMER_STEP_REQUIRED")
        for predecessor in request.predecessors:
            address = (predecessor.class_oid, predecessor.object_oid, predecessor.sub_id)
            trusted = predecessors.authenticate(consumer_step, address)
            if trusted.address != address or not trusted.creation_step or trusted.sequence <= 0:
                raise ValueError("Q60_PL_TRUSTED_PREDECESSOR_INVALID")
        inspection = inspect_s2(request.source, configured)
        if inspection.ast.body_span != request.body_span:
            raise ValueError(RoutineRefusal.IDENTITY.value)
        parameter_scope(inspection.ast, request.abi).validate(inspection.ast)
        reasons.extend(inspection.blockers)
        results.append(analyze_s1(request, configured))
        paths = {node.path for node in inspection.ast.nodes if node.kind == "PLpgSQL_expr"}
        for expression in expressions:
            if (expression.body != request or expression.node_path not in paths
                    or expression.policy != effective_policy(inspection.ast, configured)):
                raise ValueError(RoutineRefusal.EXPRESSION.value)
            expression.scope.validate(inspection.ast)
            result = analyze_expression(expression, consumer)
            reasons.append(result.refusal.value)
            if result.sql is not None:
                results.append(result.sql)
    except (ValueError, ParseError) as error:
        reasons.append(str(error))
    reasons.extend(result.reason for result in results if not result.accepted)
    reason = ";".join(dict.fromkeys(reasons))
    evidence = tuple(tree for result in results for tree in result.evidence)
    coverage = tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes)
    returns = ReturnConversionEvidence("pl-exception-return", False, RoutineRefusal.RETURN.value, (), evidence)
    return BodyAnalysisResult(False, "0A000", RejectionCode.COMPLETE, reason, coverage, evidence, returns)
