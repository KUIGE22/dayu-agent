"""有限数据流域、相关性、零轮与回边不动点验证。"""

from dataclasses import dataclass, replace

import pytest

from utils.q60_body_contract import TypeIdentity
from utils.q60_pl_cfg import ControlEdge, ControlFlowGraph, ControlNode, EdgeKind
from utils.q60_pl_dataflow import FlowState, VariableState, fixed_point
from utils.q60_pl_tupledesc import RecordDescription

_INT = TypeIdentity(23, "pg_catalog.int4")
_BOOL = TypeIdentity(16, "pg_catalog.bool")
_A = FlowState((VariableState("a", scalar=_INT), VariableState("b", scalar=_BOOL)))
_B = FlowState((VariableState("a", scalar=_BOOL), VariableState("b", scalar=_INT)))
_DOMAIN = frozenset((_A, _B))
_GRAPH = ControlFlowGraph("source", tuple(ControlNode((str(i),), "test") for i in range(4)),
    (ControlEdge(0, 1, EdgeKind.TRUE), ControlEdge(0, 3, EdgeKind.FALSE),
     ControlEdge(1, 2, EdgeKind.NEXT), ControlEdge(2, 1, EdgeKind.NEXT),
     ControlEdge(2, 3, EdgeKind.NEXT)), 0, 3)


@dataclass
class Transfer:
    """测试纯转移；循环节点把一个完整环境变为另一个。"""

    def apply(self, node: int, state: FlowState) -> frozenset[FlowState]:
        """参数为节点和状态；返回有限后继；无预期异常。"""
        return frozenset((_B if node == 2 else state,))


def test_loop_fixed_point_and_zero_iteration_preserve_correlations() -> None:
    """参数无；返回无；回边漏状态、逐变量虚构组合或遗漏零轮路径抛断言。"""
    result = fixed_point(_GRAPH, frozenset((_A,)), _DOMAIN, Transfer())
    assert result.inputs[1] == _DOMAIN and result.inputs[3] == _DOMAIN
    assert result.outputs[2] == frozenset((_B,))
    assert result.applications <= len(_GRAPH.nodes) * len(_DOMAIN)
    assert result.source_sha256 == "source"
    assert fixed_point(_GRAPH, frozenset((_A,)), _DOMAIN, Transfer()) == result


@pytest.mark.parametrize("case", ("entry", "exit", "edge", "hash", "domain", "initial", "outside"))
def test_bad_graph_and_domain_fail_closed(case: str) -> None:
    """参数为图或域变异；返回无；越界或域外状态未拒绝抛断言。"""
    graph, initial, domain = _GRAPH, frozenset((_A,)), _DOMAIN
    if case == "entry":
        graph = replace(graph, entry=-1)
    elif case == "exit":
        graph = replace(graph, fallthrough=4)
    elif case == "edge":
        graph = replace(graph, edges=(ControlEdge(0, 4, EdgeKind.NEXT),))
    elif case == "hash":
        graph = replace(graph, source_sha256="")
    elif case == "domain":
        domain = frozenset()
    elif case == "initial":
        initial = frozenset()
    else:
        domain = frozenset((_A,))
    with pytest.raises(ValueError):
        fixed_point(graph, initial, domain, Transfer())


def test_unreachable_nodes_and_unshaped_record_are_distinct() -> None:
    """参数无；返回无；不可达空集与未赋形状态混同抛断言。"""
    state = FlowState((VariableState("r", row=RecordDescription(None)),))
    graph = replace(_GRAPH, edges=())
    result = fixed_point(graph, frozenset((state,)), frozenset((state,)), Transfer())
    assert result.outputs[0] == frozenset((state,)) and result.inputs[1] == frozenset()
    with pytest.raises(ValueError):
        fixed_point(graph, _DOMAIN, frozenset((_A,)), Transfer())


def test_invalid_variable_and_environment() -> None:
    """参数无；返回无；无类型、双类型、重复或乱序键未拒绝抛断言。"""
    for key, scalar, row in (("", _INT, None), ("x", None, None),
                             ("x", _INT, RecordDescription(None)), ("x", replace(_INT, oid=0), None)):
        with pytest.raises(ValueError):
            VariableState(key, scalar, row)
    for values in ((_A.variables[0],) * 2, tuple(reversed(_A.variables))):
        with pytest.raises(ValueError):
            FlowState(values)
