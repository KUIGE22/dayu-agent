"""S3 嵌入SQL语境、运行期行数规则和可信前驱消费；不自建绑定或重载算法。

公共SQL契约尚无PL参数映射、逐列赋值链与权限/重写的过程语境等价证明。
辅助SQL回执无论成功与否都不能使本模块签发完整PL通过。
"""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from utils.q60_body_contract import BodyAnalysisResult, TrustedPredecessors
from utils.q60_pl_expression import (
    ExpressionRefusal, ExpressionRequest, SqlEvidenceConsumer, analyze_expression,
)


class SqlCommand(str, Enum):
    """过程SQL命令与丢弃结果语境，RETURN NEXT/QUERY不属于静态SQL语句。"""

    SELECT = "select"
    PERFORM = "perform"
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"


class SqlRefusal(str, Enum):
    """来源缺失与尚未实现的过程语义使用不同拒绝码。"""

    SOURCE = "Q60_PL_SQL_TRUSTED_PREDECESSOR_REQUIRED"
    BRIDGE = "Q60_PL_SQL_STATEMENT_BRIDGE_UNAVAILABLE"
    CONTEXT = "Q60_PL_SQL_PARAMETER_COLUMN_PRIVILEGE_REWRITE_PROOF_REQUIRED"
    REQUEST = "Q60_PL_SQL_STATEMENT_REQUEST_INVALID"


@dataclass(frozen=True)
class StatementShape:
    """PL目标与SQL输出形态；只描述规则，不把形态匹配当类型或权限证明。"""

    command: SqlCommand
    into: bool = False
    strict: bool = False
    returning: bool = False
    target_columns: int = 0
    result_columns: int = 0
    strict_multi_assignment: bool = False
    too_many_rows: bool = False

    def validate(self) -> None:
        """参数无；返回无；矛盾的PL语境、目标或结果形态抛 ValueError。"""
        dml = self.command in (SqlCommand.INSERT, SqlCommand.UPDATE, SqlCommand.DELETE)
        if (self.target_columns < 0 or self.result_columns < 0
                or self.into != (self.target_columns > 0)
                or self.strict and not self.into
                or self.returning and not dml
                or self.into and dml and not self.returning
                or self.command == SqlCommand.PERFORM and self.into
                or dml and not self.returning and self.result_columns != 0):
            raise ValueError(SqlRefusal.REQUEST.value)


@dataclass(frozen=True)
class TargetMapping:
    """按位置的赋值来源；None是缺列补NULL，额外源列只记录被丢弃，不证明转换。"""

    source_columns: tuple[int | None, ...]
    discarded_columns: tuple[int, ...]


def target_mapping(shape: StatementShape) -> TargetMapping:
    """参数为标量目标列表形态；返回PG默认按位置映射；严格多目标配置列数不等抛 ValueError。

    STRICT控制行数而不是列数；不能把STRICT等同strict_multi_assignment。
    RECORD/复合目标和RETURN QUERY严格描述均不适用此标量列表接口。
    """
    shape.validate()
    if not shape.into:
        raise ValueError(SqlRefusal.REQUEST.value)
    if shape.strict_multi_assignment and shape.target_columns != shape.result_columns:
        raise ValueError("42804")
    return TargetMapping(tuple(i if i <= shape.result_columns else None
                               for i in range(1, shape.target_columns + 1)),
                         tuple(range(shape.target_columns + 1, shape.result_columns + 1)))


def cardinality_error(shape: StatementShape, rows: int) -> str | None:
    """参数为已绑定形态与结果行数；返回运行期SQLSTATE或None；负行数/坏形态抛 ValueError。

    这里只是运行规则，不因潜在零行/多行拒绝合法函数；DML RETURNING多行即使非STRICT也报错。
    """
    shape.validate()
    if rows < 0:
        raise ValueError("Q60_PL_ROW_COUNT_INVALID")
    if not shape.into:
        if shape.command == SqlCommand.SELECT or shape.returning:
            return "42601"  # 有结果的静态SQL必须有目标，PERFORM单独表达丢弃。
        return None
    if rows == 0 and shape.strict:
        return "P0002"
    if rows > 1 and (shape.strict or shape.returning or shape.too_many_rows):
        return "P0003"
    return None


@dataclass(frozen=True)
class StatementRequest:
    """同源逐状态表达式与PL目标形态；来源地址从冻结BodyInput前驱读取。"""

    expression: ExpressionRequest
    shape: StatementShape
    consumer_step: str


class StatementConsumer(Protocol):
    """文本验后器的PL语境适配器；必须内部使用可信路径解析关系/列/权限/重写。"""

    def analyze_statement(self, request: StatementRequest,
                          trusted: TrustedPredecessors) -> BodyAnalysisResult:
        """参数为原文语境和执行器来源能力；返回辅助SQL证据；漂移或未证绑定抛 ValueError。"""
        ...


@dataclass(frozen=True)
class StatementAnalysis:
    """只保留辅助回执和拒绝；没有可被误读为完整PL通过的accepted字段。"""

    refusal: SqlRefusal
    detail: str
    sql: BodyAnalysisResult | None = None


def analyze_statement(request: StatementRequest, trusted: TrustedPredecessors | None = None,
                      consumer: StatementConsumer | None = None,
                      expressions: SqlEvidenceConsumer | None = None) -> StatementAnalysis:
    """参数为原文请求、来源、SQL桥及表达式消费者；返回分类拒绝；非ValueError外部异常原样传播。

    authenticate只消费公共协议，不能把当前目录或自报receipt补签为前驱。
    当前缺生产PL桥；即便测试协议返回成功，仍拒绝语境等价性，绝不授予绑定权威。
    """
    try:
        request.shape.validate()
        request.expression.body.validate()
        expression = analyze_expression(request.expression, expressions)
        if not request.consumer_step or expression.refusal == ExpressionRefusal.STATE:
            raise ValueError(SqlRefusal.REQUEST.value)
    except ValueError as error:
        return StatementAnalysis(SqlRefusal.REQUEST, str(error))
    if trusted is None:
        return StatementAnalysis(SqlRefusal.SOURCE, "来源不可证：缺执行器同根可信前驱能力")
    try:
        for predecessor in request.expression.body.predecessors:
            trusted.authenticate(request.consumer_step,
                                 (predecessor.class_oid, predecessor.object_oid, predecessor.sub_id))
    except ValueError as error:
        return StatementAnalysis(SqlRefusal.SOURCE, "来源不可证：" + str(error))
    if consumer is None:
        return StatementAnalysis(SqlRefusal.BRIDGE, "语义未实现：生产PL静态SQL桥缺失")
    try:
        result = consumer.analyze_statement(request, trusted)
    except ValueError as error:
        return StatementAnalysis(SqlRefusal.CONTEXT, "语义未实现或绑定被拒绝：" + str(error))
    return StatementAnalysis(SqlRefusal.CONTEXT, "语义未实现：" + expression.refusal.value, result)
