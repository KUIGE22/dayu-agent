"""S3 静态SQL验收编排与逐原文盘点；复用S1门禁，绝不改变安装分派。"""

from dataclasses import dataclass, replace

from pglast.parser import ParseError

from utils.q60_body_contract import BodyAnalysisResult, BodyInput, TrustedPredecessors
from utils.q60_pl_ast import ProcedureAST, parse_procedure
from utils.q60_pl_expression import ExpressionRequest, SqlEvidenceConsumer
from utils.q60_pl_routine import analyze_s1
from utils.q60_pl_scope import ConflictPolicy, effective_policy
from utils.q60_pl_sql_statement import (
    SqlRefusal, StatementAnalysis, StatementConsumer, StatementRequest, analyze_statement,
)

_STATIC = frozenset(("PLpgSQL_stmt_execsql", "PLpgSQL_stmt_perform"))
_COLLECTION = frozenset(("PLpgSQL_stmt_return_next", "PLpgSQL_stmt_return_query"))


@dataclass(frozen=True)
class S3Inspection:
    """保留原文过程树与SQL节点身份；解析成功不表示关系/列或权限绑定成功。"""

    ast: ProcedureAST
    static_paths: tuple[tuple[str, ...], ...]
    has_exception: bool
    has_collection_return: bool
    semantic_blockers: tuple[str, ...]
    provenance_blockers: tuple[str, ...]


def inspect_s3(source: bytes) -> S3Inspection:
    """参数为CREATE原字节；返回原节点与互相独立的缺口；非法语法抛原生异常。

    S3包含嵌套在IF/赋值等表达式中的SQL，不能仅统计execsql/PERFORM来声称全覆盖。
    """
    ast = parse_procedure(source)
    kinds = {node.kind for node in ast.nodes}
    semantic = ["Q60_PL_COMPLETE_SOURCE_SPANS_REQUIRED", SqlRefusal.BRIDGE.value,
                "Q60_PL_RETURN_CONVERSION_REQUIRED", SqlRefusal.CONTEXT.value]
    if "PLpgSQL_exception_block" in kinds:
        semantic.append("Q60_PL_EXCEPTION_REQUIRES_S2")
    if kinds & _COLLECTION:
        semantic.append("Q60_PL_COLLECTION_REQUIRES_S5")
    if "PLpgSQL_recfield" in kinds:
        semantic.append("Q60_PL_FIELD_BINDING_REQUIRED")
    return S3Inspection(ast, tuple(n.path for n in ast.nodes if n.kind in _STATIC),
                        "PLpgSQL_exception_block" in kinds, bool(kinds & _COLLECTION),
                        tuple(semantic), (SqlRefusal.SOURCE.value,))


def _request_matches(statement: StatementRequest, request: BodyInput,
                     inspection: S3Inspection, configured: ConflictPolicy) -> bool:
    """参数为SQL请求、函数、原文检查与策略；返回原节点/逐状态身份是否匹配；坏scope抛 ValueError。"""
    expression = statement.expression
    expression.scope.validate(inspection.ast)
    paths = {node.path for node in inspection.ast.nodes if node.kind == "PLpgSQL_expr"
             and any(node.path[:len(parent)] == parent for parent in inspection.static_paths)}
    return (expression.body == request and expression.node_path in paths
            and expression.policy == effective_policy(inspection.ast, configured))


def analyze_s3(request: BodyInput, configured: ConflictPolicy = ConflictPolicy.ERROR,
               statements: tuple[StatementRequest, ...] = (),
               expressions: tuple[ExpressionRequest, ...] = (),
               trusted: TrustedPredecessors | None = None,
               consumer: StatementConsumer | None = None,
               expression_consumer: SqlEvidenceConsumer | None = None) -> BodyAnalysisResult:
    """参数为冻结函数、策略、逐状态SQL/表达式及可信消费者；返回默认拒绝；外部非ValueError原样传播。

    S1仍拥有过程/返回/作用域门禁；S3不伪造CFG绕过其静态SQL或S2拒绝。
    片段未穷尽、重写/列权限或参数映射缺失均无接受路径。
    """
    base = analyze_s1(request, configured, expressions, expression_consumer)
    results: list[StatementAnalysis] = []
    try:
        request.validate()
        inspection = inspect_s3(request.source)
        if inspection.ast.body_span != request.body_span:
            raise ValueError("Q60_PL_ROUTINE_SOURCE_IDENTITY_MISMATCH")
        for statement in statements:
            if not _request_matches(statement, request, inspection, configured):
                raise ValueError(SqlRefusal.REQUEST.value)
            results.append(analyze_statement(statement, trusted, consumer, expression_consumer))
        reasons = inspection.semantic_blockers
        if trusted is None:
            reasons += inspection.provenance_blockers
        reasons += tuple(result.refusal.value + ":" + result.detail for result in results)
    except (ValueError, ParseError) as error:
        reasons = (str(error),)
    reason = ";".join(dict.fromkeys((base.reason, *reasons)))
    evidence = base.evidence + tuple(tree for result in results if result.sql is not None
                                     for tree in result.sql.evidence)
    # 辅助回执保留，不把其中的SQL returns.proved冒充过程RETURN或静态SQL语境证明。
    coverage = tuple(replace(node, rejection_reason=reason) for node in base.coverage)
    return replace(base, accepted=False, reason=reason, coverage=coverage, evidence=evidence)
