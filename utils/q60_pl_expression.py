"""S1 逐状态表达式证据消费；不实现 PostgreSQL 类型推断或重载选择。

公共 body_contract 目前不能表示 PL 参数映射、语境等价及逐层转换身份。
因此即使 SQL 分析成功也保留拒绝，不能把 SQL RETURN/INSERT 转换当作 PL 转换。
"""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from utils.q60_body_contract import BodyAnalysisResult, BodyInput, EvidenceStage, SourceSpan, TypeIdentity
from utils.q60_pl_scope import ConflictPolicy, DeclarationIdentity, Scope


class ExpressionContext(str, Enum):
    """区分表达式求值与 PL 的布尔、赋值和返回转换位置。"""

    VALUE = "value"
    BOOLEAN = "boolean"
    ASSIGNMENT = "assignment"
    RETURN = "return"
    RAISE_TEXT = "raise_text"
    DISCARD = "discard"


class ExpressionRefusal(str, Enum):
    """可审计的证据缺口；不是伪造的 PostgreSQL 运行错误。"""

    STATE = "Q60_PL_EXPRESSION_STATE_INVALID"
    BRIDGE = "Q60_PL_SQL_EVIDENCE_BRIDGE_UNAVAILABLE"
    IDENTITY = "Q60_PL_SQL_EVIDENCE_IDENTITY_MISMATCH"
    INCOMPLETE = "Q60_PL_SQL_EVIDENCE_INCOMPLETE"
    CONTEXT = "Q60_PL_CONTEXT_BINDING_CONTRACT_REQUIRED"


@dataclass(frozen=True)
class ScalarState:
    """一个控制入口的符号类型环境；NULL 值不会改变声明类型，未知类型不能填 text。"""

    key: str
    types: tuple[tuple[DeclarationIdentity, TypeIdentity], ...]


@dataclass(frozen=True)
class ExpressionRequest:
    """原文片段、原函数及单个输入状态；目标与冲突策略均为显式字段。"""

    body: BodyInput
    span: SourceSpan
    node_path: tuple[str, ...]
    scope: Scope
    state: ScalarState
    policy: ConflictPolicy
    context: ExpressionContext
    target: TypeIdentity | None


class SqlEvidenceConsumer(Protocol):
    """外部同根 SQL 证据提供者；只返回冻结公共契约，不授权 PL 验收。

    当前 I0 没有这个 PL 适配器。测试替身仅验证拒绝边界，不是生产桥。
    """

    def analyze(self, request: ExpressionRequest) -> BodyAnalysisResult:
        """参数为原文及逐状态语境；返回 SQL 取证结果；目录漂移或分析失败可抛 ValueError。"""
        ...


@dataclass(frozen=True)
class ExpressionAnalysis:
    """逐状态保留辅助 SQL 回执；不凭 conversion_oids 猜出转换顺序或类型链。"""

    state_key: str
    refusal: ExpressionRefusal
    sql: BodyAnalysisResult | None = None


def _valid_request(request: ExpressionRequest) -> bool:
    """参数为表达式请求；返回标量状态及语境是否自洽；源位置非法抛 ValueError。"""
    request.body.validate()
    request.span.extract(request.body.source)
    if (request.span.start < request.body.body_span.start
            or request.span.end > request.body.body_span.end
            or not request.node_path or not request.state.key):
        return False
    identities = tuple(identity for identity, _ in request.state.types)
    visible = {symbol.target: symbol.type for symbol in request.scope.visible_symbols()}
    if (len(set(identities)) != len(identities) or dict(request.state.types) != visible
            or any(type_id.oid <= 0 for _, type_id in request.state.types)):
        return False
    needs_target = request.context in (ExpressionContext.BOOLEAN, ExpressionContext.ASSIGNMENT,
                                      ExpressionContext.RETURN, ExpressionContext.RAISE_TEXT)
    if needs_target and request.target is None:
        return False
    if request.target is not None and request.target.oid <= 0:
        return False
    if request.context == ExpressionContext.RETURN and request.target != request.body.abi.result:
        return False
    return True


def analyze_expression(request: ExpressionRequest,
                       consumer: SqlEvidenceConsumer | None = None) -> ExpressionAnalysis:
    """参数为单状态请求和可选同根消费者；返回明确拒绝及辅助证据；非法原文/桥错误原样抛出。

    不执行 SQL、不合成另一份 CREATE、不把 boolean 语境当显式 bool cast。
    未取得 PL 原参数映射和转换链的公共协议前，任何 SQL 回执均不提升为 PL 通过。
    """
    if not _valid_request(request):
        return ExpressionAnalysis(request.state.key, ExpressionRefusal.STATE)
    if consumer is None:
        return ExpressionAnalysis(request.state.key, ExpressionRefusal.BRIDGE)
    result = consumer.analyze(request)
    environment = request.body.environment
    expected = (environment.backend_pid, environment.transaction_id, request.body.source_sha256)
    if any((tree.backend_pid, tree.transaction_id, tree.source_sha256) != expected
           or not tree.statement_sha256 or tree.function_oid <= 0 or not tree.trees
           for tree in result.evidence):
        return ExpressionAnalysis(request.state.key, ExpressionRefusal.IDENTITY, result)
    coverage = tuple(node for node in result.coverage if node.span == request.span)
    stages = {tree.stage for tree in result.evidence}
    if (not result.accepted or result.sqlstate != "00000" or result.rejection is not None
            or not result.returns.proved or not coverage
            or any(node.rejection_reason is not None or not node.evidence_paths for node in coverage)
            or not {EvidenceStage.PARSE, EvidenceStage.REWRITE} <= stages):
        return ExpressionAnalysis(request.state.key, ExpressionRefusal.INCOMPLETE, result)
    # BodyAnalysisResult 没有逐状态参数/类型映射与 PL 转换链字段；拒绝过早放行。
    return ExpressionAnalysis(request.state.key, ExpressionRefusal.CONTEXT, result)
