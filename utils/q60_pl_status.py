"""S3 的 FOUND 与 ROW_COUNT 独立状态；只描述成功语句，不执行或推断 SQL。"""

from dataclasses import dataclass
from enum import Enum


class StatusEvent(str, Enum):
    """区分 SQL、集合追加、循环退出和不改变 SQL 状态的过程操作。"""

    SELECT_INTO = "select_into"
    PERFORM = "perform"
    DML = "dml"
    RETURN_QUERY = "return_query"
    RETURN_NEXT = "return_next"
    ASSIGNMENT = "assignment"
    DIAGNOSTICS = "diagnostics"
    LOOP_EXIT = "loop_exit"


class DiagnosticItem(str, Enum):
    """当前只实现普通 GET DIAGNOSTICS ROW_COUNT；STACKED 留给异常层。"""

    ROW_COUNT = "ROW_COUNT"


@dataclass(frozen=True)
class SqlStatus:
    """函数入口 FOUND=false、ROW_COUNT=0；None 表示静态未知，不能假装零行。"""

    found: bool | None = False
    row_count: int | None = 0

    def __post_init__(self) -> None:
        """参数由构造器提供；返回无；负行数抛 ValueError。"""
        if self.row_count is not None and (type(self.row_count) is not int or self.row_count < 0):
            raise ValueError("Q60_PL_ROW_COUNT_INVALID")


_SQL_EVENTS = frozenset((StatusEvent.SELECT_INTO, StatusEvent.PERFORM,
                         StatusEvent.DML, StatusEvent.RETURN_QUERY))


def transition(status: SqlStatus, event: StatusEvent, processed: int | None = None,
               *, iterated: bool | None = None) -> SqlStatus:
    """参数为旧状态、成功事件、SPI处理行数和循环退出标志；返回新状态；非法组合抛 ValueError。

    processed 是实际 SPI_processed，不能把底层查询全量行数当作非STRICT INTO的处理行数。
    失败语句没有成功后继；异常处理器内的状态由S2另行建模，不在这里猜测。
    """
    if processed is not None and (type(processed) is not int or processed < 0):
        raise ValueError("Q60_PL_ROW_COUNT_INVALID")
    if event in _SQL_EVENTS:
        if iterated is not None:
            raise ValueError("Q60_PL_SQL_LOOP_STATUS_MIXED")
        return SqlStatus(None if processed is None else processed > 0, processed)
    if processed is not None:
        raise ValueError("Q60_PL_NON_SQL_ROW_COUNT")
    if event == StatusEvent.LOOP_EXIT:
        return SqlStatus(iterated, status.row_count)
    if iterated is not None:
        raise ValueError("Q60_PL_NON_LOOP_ITERATED")
    return status


def get_diagnostics(status: SqlStatus, item: DiagnosticItem,
                    *, stacked: bool = False) -> int | None:
    """参数为状态、诊断枚举和STACKED标志；返回未转换的诊断值；STACKED或未知项目抛 ValueError。

    此处读取不改变FOUND/ROW_COUNT；诊断目标的PL赋值转换必须由表达式层另证。
    """
    if stacked or item != DiagnosticItem.ROW_COUNT:
        raise ValueError("Q60_PL_DIAGNOSTICS_CONTEXT_UNSUPPORTED")
    return status.row_count
