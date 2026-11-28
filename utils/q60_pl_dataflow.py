"""有限类型状态的数据流内核；保留整套环境的相关性，不求值、不访问 SQL。"""

from collections import deque
from dataclasses import dataclass
from typing import Protocol

from utils.q60_body_contract import TypeIdentity
from utils.q60_pl_cfg import ControlFlowGraph
from utils.q60_pl_tupledesc import RecordDescription


@dataclass(frozen=True)
class VariableState:
    """调用者提供的词法声明键及标量或行状态；未赋形行不冒充通用类型。"""

    declaration: str
    scalar: TypeIdentity | None = None
    row: RecordDescription | None = None

    def __post_init__(self) -> None:
        """参数由构造器提供；返回无；空键、混合或缺失类型抛 ValueError。"""
        if (not self.declaration or (self.scalar is None) == (self.row is None)
                or (self.scalar is not None and self.scalar.oid <= 0)):
            raise ValueError("Q60_PL_FLOW_VARIABLE_INVALID")


@dataclass(frozen=True)
class FlowState:
    """一个完整环境；合流保留环境集合，避免逐变量合并产生不存在的组合。"""

    variables: tuple[VariableState, ...]

    def __post_init__(self) -> None:
        """参数由构造器提供；返回无；声明键重复或非规范顺序抛 ValueError。"""
        keys = tuple(variable.declaration for variable in self.variables)
        if keys != tuple(sorted(set(keys))):
            raise ValueError("Q60_PL_FLOW_DECLARATIONS_INVALID")


class StateTransfer(Protocol):
    """单环境转移由能力层提供；内核通过集合提升保证合流单调。"""

    def apply(self, node: int, state: FlowState) -> frozenset[FlowState]:
        """参数为节点和单环境；返回有限后继环境；未知语义应抛 ValueError。"""
        ...


@dataclass(frozen=True)
class FlowResult:
    """每个 CFG 节点的不动点入口及出口；空集表示不可达而非未知类型。"""

    source_sha256: str
    inputs: tuple[frozenset[FlowState], ...]
    outputs: tuple[frozenset[FlowState], ...]
    applications: int


def fixed_point(graph: ControlFlowGraph, initial: frozenset[FlowState],
                universe: frozenset[FlowState], transfer: StateTransfer) -> FlowResult:
    """参数为图、入口集合、冻结有限状态域和纯转移；返回最小不动点；越域/坏图抛 ValueError。

    每个节点环境对仅求一次转移。回边不截断迭代，不把超限状态压成 text/record；
    状态域必须由调用者先冻结，转移产出域外形态立即拒绝。
    """
    count = len(graph.nodes)
    if (not graph.source_sha256 or not universe or not initial or not initial <= universe
            or not 0 <= graph.entry < count or not 0 <= graph.fallthrough < count
            or any(not 0 <= edge.source < count or not 0 <= edge.target < count for edge in graph.edges)):
        raise ValueError("Q60_PL_FLOW_GRAPH_OR_DOMAIN_INVALID")
    inputs = [set[FlowState]() for _ in graph.nodes]
    outputs = [set[FlowState]() for _ in graph.nodes]
    seen = [set[FlowState]() for _ in graph.nodes]
    successors = [set[int]() for _ in graph.nodes]
    for edge in graph.edges:
        successors[edge.source].add(edge.target)
    inputs[graph.entry].update(initial)
    pending = deque([graph.entry])
    queued = {graph.entry}
    applications = 0
    while pending:
        node = pending.popleft()
        queued.remove(node)
        fresh = inputs[node] - seen[node]
        produced: set[FlowState] = set()
        for state in fresh:
            result = transfer.apply(node, state)
            applications += 1
            if not result <= universe:
                raise ValueError("Q60_PL_FLOW_STATE_OUTSIDE_FINITE_DOMAIN")
            produced.update(result)
        seen[node].update(fresh)
        outputs[node].update(produced)
        for target in successors[node]:
            difference = outputs[node] - inputs[target]
            if difference:
                inputs[target].update(difference)
                if target not in queued:
                    queued.add(target)
                    pending.append(target)
    return FlowResult(graph.source_sha256, tuple(frozenset(states) for states in inputs),
                      tuple(frozenset(states) for states in outputs), applications)
