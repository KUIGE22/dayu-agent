"""S4 固定行验收编排；复用 S1 默认拒绝，不将目录或同型形状当完整语义证明。"""

from dataclasses import dataclass
from enum import Enum

from pglast.parser import ParseError

from utils.q60_body_contract import BodyAnalysisResult, BodyInput, NodeCoverage, RejectionCode, ReturnConversionEvidence
from utils.q60_pl_ast import parse_procedure
from utils.q60_pl_expression import ExpressionRequest, SqlEvidenceConsumer
from utils.q60_pl_routine_sql import analyze_s3
from utils.q60_pl_sql_statement import StatementConsumer, StatementRequest
from utils.q60_pl_row import RowBindingContext, authenticate_row
from utils.q60_pl_scope import ConflictPolicy
from utils.q60_pl_tupledesc import TupleDescription


class RowRefusal(str, Enum):
    """S4 尚缺的独立公共证明；不是推断原函数非法。"""

    PARSER = "Q60_PL_CATALOG_AWARE_PROCEDURE_AST_REQUIRED"
    PREDECESSOR = "Q60_PL_ROW_TRUSTED_PREDECESSOR_REQUIRED"
    COVERAGE = "Q60_PL_ROW_SOURCE_BINDING_AND_DATAFLOW_REQUIRED"
    SQL = "Q60_PL_ROW_SQL_TARGET_MAPPING_REQUIRED"
    RETURN = "Q60_PL_ROW_RETURN_CONVERSION_REQUIRED"


@dataclass(frozen=True)
class RowInspection:
    """原文字节静态结论；解析成功也仅表示语法，没有升级为语义通过。"""

    parsed: bool
    reason: str


def inspect_s4(source: bytes) -> RowInspection:
    """参数为原 CREATE 字节；返回原文解析结论及拒绝原因；非语法系统异常原样传播。"""
    try:
        parse_procedure(source)
    except ParseError as error:
        return RowInspection(False, RowRefusal.PARSER.value + ":" + str(error))
    except (ValueError, KeyError) as error:
        return RowInspection(False, str(error))
    return RowInspection(True, ";".join((RowRefusal.PREDECESSOR.value, RowRefusal.COVERAGE.value,
                                        RowRefusal.SQL.value, RowRefusal.RETURN.value)))


def analyze_s4(request: BodyInput, context: RowBindingContext | None = None,
               descriptors: tuple[TupleDescription, ...] = (),
               configured: ConflictPolicy = ConflictPolicy.ERROR,
               expressions: tuple[ExpressionRequest, ...] = (),
               consumer: SqlEvidenceConsumer | None = None,
               statements: tuple[StatementRequest, ...] = (),
               statement_consumer: StatementConsumer | None = None) -> BodyAnalysisResult:
    """参数为原请求、可信上下文、真实描述和S1表达式输入；返回严格拒绝；外部认证失败记入原因。

    复用 S3 编排（含 S1 门禁），保留原 SQL 回执；不能以辅助树冒充完整 PL 证明。
    数据流内核已有独立接口，但缺原文字段目标与 CFG 精确映射，不接受外部手填图作源证明。
    """
    reasons: list[str] = []
    try:
        request.validate()
        if context is None or context.body != request or not descriptors:
            raise ValueError(RowRefusal.PREDECESSOR.value)
        for descriptor in descriptors:
            authenticate_row(context, descriptor)
    except ValueError as error:
        reasons.append(str(error))
    inspection = inspect_s4(request.source)
    reasons.append(inspection.reason)
    trusted = context.trusted if context is not None and context.body == request and not reasons else None
    scalar = analyze_s3(request, configured, statements, expressions, trusted, statement_consumer, consumer)
    reasons.append(scalar.reason)
    reason = ";".join(dict.fromkeys(reasons))
    coverage = tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes)
    returns = ReturnConversionEvidence("pl-fixed-row", False, RowRefusal.RETURN.value, (), scalar.evidence)
    return BodyAnalysisResult(False, "0A000", RejectionCode.COMPLETE, reason, coverage, scalar.evidence, returns)
