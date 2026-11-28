"""S2 异常匹配及状态转移；不求值表达式、不建 CFG、不执行数据库操作。

条件名由调用方提供冻结 PG 条件表；未知条件绝不猜测。状态转移消费已经到达
出错点的变量状态，数据库恢复块入口版本，不能把变量也恢复到块入口。
"""

from dataclasses import dataclass
import re

from utils.q60_pl_expression import ScalarState

_STATE_PATTERN = re.compile(r"[0-9A-Z]{5}\Z")
_OTHERS_EXCLUDED = frozenset({"57014", "P0004"})
_STACKED_ITEMS = frozenset({"RETURNED_SQLSTATE", "COLUMN_NAME", "CONSTRAINT_NAME",
    "PG_DATATYPE_NAME", "MESSAGE_TEXT", "TABLE_NAME", "SCHEMA_NAME",
    "PG_EXCEPTION_DETAIL", "PG_EXCEPTION_HINT", "PG_EXCEPTION_CONTEXT"})
_RAISE_OPTIONS = frozenset({"ERRCODE", "MESSAGE", "DETAIL", "HINT", "COLUMN",
                            "CONSTRAINT", "DATATYPE", "TABLE", "SCHEMA"})
_RAISE_OPTION_ORDER = ("ERRCODE", "MESSAGE", "DETAIL", "HINT", "COLUMN",
                       "CONSTRAINT", "DATATYPE", "TABLE", "SCHEMA")


def validate_sqlstate(code: str) -> str:
    """参数为 SQLSTATE 原值；返回合法五位大写码；格式错误抛 ValueError。"""
    if _STATE_PATTERN.fullmatch(code) is None:
        raise ValueError("Q60_PL_SQLSTATE_INVALID:" + code)
    return code


@dataclass(frozen=True)
class ConditionCatalog:
    """冻结条件名映射；允许 PG 中同名条件对应多个码，不依赖手写分支。"""

    entries: tuple[tuple[str, str], ...]

    def resolve(self, condition: str) -> tuple[str, ...]:
        """参数为条件名或显式五位码；返回全部匹配码；未知名或坏目录抛 ValueError。"""
        for name, code in self.entries:
            if not name or name != name.lower():
                raise ValueError("Q60_PL_CONDITION_CATALOG_INVALID")
            validate_sqlstate(code)
        if _STATE_PATTERN.fullmatch(condition):
            return (condition,)
        codes = tuple(dict.fromkeys(code for name, code in self.entries if name == condition))
        if not codes:
            raise ValueError("Q60_PL_CONDITION_UNKNOWN:" + condition)
        return codes


@dataclass(frozen=True)
class ExceptionHandler:
    """同一块内的有序 handler；路径来自原 AST，条件之间为 OR。"""

    path: tuple[str, ...]
    conditions: tuple[str, ...]


def match_handler(code: str, handlers: tuple[ExceptionHandler, ...],
                  catalog: ConditionCatalog) -> ExceptionHandler | None:
    """参数为实际错误码、有序 handler 和条件表；返回首个匹配项；未知条件抛 ValueError。

    先验证所有条件，避免首项匹配掩盖后续拼错；类别码匹配同类所有错误。
    OTHERS 排除 query_canceled/assert_failure，显式条件仍可捕获它们。
    """
    validate_sqlstate(code)
    resolved: list[tuple[ExceptionHandler, tuple[str, ...]]] = []
    for handler in handlers:
        if not handler.path or not handler.conditions:
            raise ValueError("Q60_PL_HANDLER_INVALID")
        codes = tuple(value for condition in handler.conditions if condition != "others"
                      for value in catalog.resolve(condition))
        resolved.append((handler, codes))
    for handler, codes in resolved:
        if (("others" in handler.conditions and code not in _OTHERS_EXCLUDED)
                or any(code == item or (item.endswith("000") and code[:2] == item[:2])
                       for item in codes)):
            return handler
    return None


@dataclass(frozen=True)
class ExceptionState:
    """出错点的类型状态、数据库版本及当前异常栈；不存储或推断标量运行值。"""

    variables: ScalarState
    database_version: str
    stacked: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExceptionTransfer:
    """一个已知错误的转移结果；未匹配时继续向外传播，handler 错误不回到同块。"""

    state: ExceptionState
    handler: ExceptionHandler | None
    propagating: str | None


def transfer_exception(failed: ExceptionState, entry_database_version: str, code: str,
                       handlers: tuple[ExceptionHandler, ...],
                       catalog: ConditionCatalog) -> ExceptionTransfer:
    """参数为出错状态、块入口数据库版本、错误及 handler；返回转移；缺版本或错误非法抛 ValueError。"""
    if not entry_database_version or not failed.database_version or not failed.variables.key:
        raise ValueError("Q60_PL_EXCEPTION_STATE_INVALID")
    handler = match_handler(code, handlers, catalog)
    stack = failed.stacked + (code,) if handler is not None else failed.stacked
    state = ExceptionState(failed.variables, entry_database_version, stack)
    return ExceptionTransfer(state, handler, code if handler is None else None)


def leave_handler(state: ExceptionState) -> ExceptionState:
    """参数为 handler 末状态；返回恢复外层异常栈的状态；不在 handler 内抛 ValueError。"""
    if not state.stacked:
        raise ValueError("Q60_PL_STACKED_CONTEXT_REQUIRED")
    return ExceptionState(state.variables, state.database_version, state.stacked[:-1])


def stacked_diagnostics(state: ExceptionState, items: tuple[str, ...]) -> tuple[tuple[str, str | None], ...]:
    """参数为当前状态和诊断项；返回 SQLSTATE 与其它待取证值；上下文或项目非法抛 ValueError。

    None 表示尚未取证，不是 PG 的空字符串；消息/对象名必须由真实异常证据提供。
    """
    validate_stacked_items(items, bool(state.stacked))
    return tuple((item, state.stacked[-1] if item == "RETURNED_SQLSTATE" else None) for item in items)


def validate_raise_options(options: tuple[str, ...], *, has_message: bool,
                           has_condition: bool) -> None:
    """参数为 USING 项名与已有消息/条件标志；返回无；未知、重复或重复定义抛 ValueError。

    此处只验结构，所有值表达式和动态 ERRCODE 仍须逐状态消费 S1 证据。
    """
    if (len(set(options)) != len(options) or any(name not in _RAISE_OPTIONS for name in options)
            or (has_message and "MESSAGE" in options) or (has_condition and "ERRCODE" in options)):
        raise ValueError("Q60_PL_RAISE_OPTIONS_INVALID")


def native_raise_option(number: int) -> str:
    """参数为PG16原生USING枚举；返回项目名；未知编号抛 ValueError，不当作已支持项。"""
    if isinstance(number, bool) or not 0 <= number < len(_RAISE_OPTION_ORDER):
        raise ValueError("Q60_PL_RAISE_OPTION_UNKNOWN")
    return _RAISE_OPTION_ORDER[number]


def validate_stacked_items(items: tuple[str, ...], in_handler: bool) -> None:
    """参数为STACKED项目和词法handler上下文；返回无；缺上下文/未知项目抛 ValueError。"""
    if not in_handler:
        raise ValueError("Q60_PL_STACKED_CONTEXT_REQUIRED")
    if not items or any(item not in _STACKED_ITEMS for item in items):
        raise ValueError("Q60_PL_DIAGNOSTIC_ITEM_UNKNOWN")
