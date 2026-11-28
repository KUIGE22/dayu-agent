"""S1 过程控制边；不做值求值、异常 handler 匹配或类型数据流。

条件两侧都保留，包括字面 false。CASE 无 ELSE 保留独立 case-not-found 终点；
RAISE ERROR 仅是控制终点，不是 S2 异常状态转移。S1 没有循环，循环默认拒绝。
"""

from dataclasses import dataclass, field
from enum import Enum

from dayu.investment.domain.evidence import JsonValue
from utils.q60_pg16_ast import array, record
from utils.q60_pl_ast import ProcedureAST

_ERROR_LEVEL = 21
_BLOCK = "PLpgSQL_stmt_block"
_IF = "PLpgSQL_stmt_if"
_CASE = "PLpgSQL_stmt_case"
_RETURN = "PLpgSQL_stmt_return"
_RAISE = "PLpgSQL_stmt_raise"
_SIMPLE = frozenset({"PLpgSQL_stmt_assign", "PLpgSQL_stmt_perform"})


class EdgeKind(str, Enum):
    """控制边种类；TRUE/FALSE 表示潜在路径，不表示执行了表达式。"""

    NEXT = "next"
    TRUE = "true"
    FALSE = "false"
    RETURN = "return"
    RAISE = "raise"
    CASE_NOT_FOUND = "case_not_found"


@dataclass(frozen=True)
class ControlNode:
    """控制节点以原生 AST 路径标识；不把行锚冒充完整源区间。"""

    path: tuple[str, ...]
    kind: str


@dataclass(frozen=True)
class ControlEdge:
    """两个控制节点之间的一条潜在控制边。"""

    source: int
    target: int
    kind: EdgeKind


@dataclass(frozen=True)
class ControlFlowGraph:
    """仅结构 CFG；源哈希、入口和正常落空出口用于防止跨源拼接。"""

    source_sha256: str
    nodes: tuple[ControlNode, ...]
    edges: tuple[ControlEdge, ...]
    entry: int
    fallthrough: int

    def can_fall_through(self) -> bool:
        """参数无；返回是否有路径落到函数尾；无预期异常，不剪枝常量条件。"""
        visited: set[int] = set()
        pending = [self.entry]
        while pending:
            node = pending.pop()
            if node == self.fallthrough:
                return True
            if node not in visited:
                visited.add(node)
                pending.extend(edge.target for edge in self.edges if edge.source == node)
        return False


@dataclass
class _Builder:
    """仅拥有建图期间的节点和边；不持有目录、SQL、类型或异常状态。"""

    nodes: list[ControlNode] = field(default_factory=list[ControlNode])
    edges: list[ControlEdge] = field(default_factory=list[ControlEdge])

    def node(self, path: tuple[str, ...], kind: str) -> int:
        """参数为 AST 路径和种类；返回新节点序号；无预期异常。"""
        self.nodes.append(ControlNode(path, kind))
        return len(self.nodes) - 1

    def sequence(self, values: JsonValue, path: tuple[str, ...], following: int) -> int:
        """参数为语句数组、路径及后继；返回入口；未知语句抛 ValueError。"""
        statements = array(values)
        current = following
        for index in reversed(range(len(statements))):
            current = self.statement(statements[index], (*path, str(index)), current)
        return current

    def statement(self, value: JsonValue, path: tuple[str, ...], following: int) -> int:
        """参数为单语句、路径及后继；返回入口；异常块、循环和未知形态明确拒绝。"""
        wrapper = record(value)
        if len(wrapper) != 1:
            raise ValueError("Q60_PL_CFG_STATEMENT_INVALID")
        kind, payload = next(iter(wrapper.items()))
        data = record(payload)
        position = (*path, kind)
        node = self.node(position, kind)
        if kind == _BLOCK:
            if "exceptions" in data:
                raise ValueError("Q60_PL_EXCEPTION_REQUIRES_S2")
            target = self.sequence(data.get("body", []), (*position, "body"), following)
        elif kind == _RETURN:
            if not data:
                # 离线测试编译器补的空 RETURN 不是原文标量返回保证。
                self.edges.append(ControlEdge(node, following, EdgeKind.NEXT))
                return node
            target = self.node((*position, "exit"), "return_exit")
            self.edges.append(ControlEdge(node, target, EdgeKind.RETURN))
            return node
        elif kind == _RAISE:
            level = data.get("elog_level", _ERROR_LEVEL)
            if not isinstance(level, int) or isinstance(level, bool):
                raise ValueError("Q60_PL_RAISE_LEVEL_INVALID")
            if level >= _ERROR_LEVEL:
                target = self.node((*position, "exit"), "raise_exit")
                self.edges.append(ControlEdge(node, target, EdgeKind.RAISE))
                return node
            target = following
        elif kind == _IF:
            target = self.sequence(data.get("else_body", []), (*position, "else_body"), following)
            for index, branch in reversed(tuple(enumerate(array(data.get("elsif_list", []))))):
                branch_data = record(record(branch)["PLpgSQL_if_elsif"])
                branch_path = (*position, "elsif_list", str(index), "PLpgSQL_if_elsif")
                test = self.node(branch_path, "PLpgSQL_if_elsif")
                yes = self.sequence(branch_data.get("stmts", []), (*branch_path, "stmts"), following)
                self.edges.extend((ControlEdge(test, yes, EdgeKind.TRUE), ControlEdge(test, target, EdgeKind.FALSE)))
                target = test
            yes = self.sequence(data.get("then_body", []), (*position, "then_body"), following)
            self.edges.extend((ControlEdge(node, yes, EdgeKind.TRUE), ControlEdge(node, target, EdgeKind.FALSE)))
            return node
        elif kind == _CASE:
            if data.get("have_else", False):
                target = self.sequence(data.get("else_stmts", []), (*position, "else_stmts"), following)
            else:
                target = self.node((*position, "case_not_found"), "case_not_found_exit")
            for index, branch in reversed(tuple(enumerate(array(data.get("case_when_list", []))))):
                branch_data = record(record(branch)["PLpgSQL_case_when"])
                branch_path = (*position, "case_when_list", str(index), "PLpgSQL_case_when")
                test = self.node(branch_path, "PLpgSQL_case_when")
                yes = self.sequence(branch_data.get("stmts", []), (*branch_path, "stmts"), following)
                false_kind = (EdgeKind.CASE_NOT_FOUND if self.nodes[target].kind == "case_not_found_exit"
                              else EdgeKind.FALSE)
                self.edges.extend((ControlEdge(test, yes, EdgeKind.TRUE), ControlEdge(test, target, false_kind)))
                target = test
        elif kind in _SIMPLE:
            target = following
        else:
            raise ValueError("Q60_PL_CFG_NODE_UNSUPPORTED:" + kind)
        self.edges.append(ControlEdge(node, target, EdgeKind.NEXT))
        return node


def build_cfg(ast: ProcedureAST) -> ControlFlowGraph:
    """参数为原文过程 AST；返回 S1 控制图；异常、循环、范围外语句或损坏树抛 ValueError。"""
    function = record(record(array(ast.native)[0])["PLpgSQL_function"])
    builder = _Builder()
    fallthrough = builder.node((), "fallthrough_exit")
    entry = builder.statement(function["action"], ("0", "PLpgSQL_function", "action"), fallthrough)
    return ControlFlowGraph(ast.source_sha256, tuple(builder.nodes), tuple(builder.edges), entry, fallthrough)
