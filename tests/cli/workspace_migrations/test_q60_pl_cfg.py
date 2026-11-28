"""S1 控制结构正例及一处变异反例；不进行SQL类型验后。"""

from dataclasses import replace

import pytest

from utils.q60_pl_ast import parse_procedure
from utils.q60_pl_cfg import EdgeKind, build_cfg


def graph_body(body: str) -> bytes:
    """参数为正文；返回合成CREATE原字节；无预期异常。"""
    return ("CREATE FUNCTION q.f(p boolean) RETURNS integer LANGUAGE plpgsql AS $$" + body + "$$").encode()


@pytest.mark.parametrize("body,falls", [
    ("BEGIN RETURN 1; END", False),
    ("BEGIN IF p THEN RETURN 1; ELSE RETURN 0; END IF; END", False),
    ("BEGIN IF p THEN RETURN 1; END IF; END", True),
    ("BEGIN IF false THEN RETURN 1; ELSIF p THEN RETURN 2; ELSE RETURN 0; END IF; END", False),
    ("BEGIN RAISE NOTICE 'x'; END", True),
    ("BEGIN RAISE EXCEPTION 'x'; END", False),
    ("BEGIN NULL; END", True),
    ("BEGIN BEGIN RETURN 1; END; END", False),
    ("BEGIN RETURN; END", False),
    ("DECLARE v integer; BEGIN v:=1; PERFORM 1; RETURN v; END", False),
])
def test_all_structural_paths(body: str, falls: bool) -> None:
    """参数为结构正例和落空预期；返回无；剪掉不可达分支或合成RETURN掩盖落空抛断言。"""
    ast = parse_procedure(graph_body(body))
    graph = build_cfg(ast)
    assert graph.source_sha256 == ast.source_sha256
    assert graph.can_fall_through() is falls
    assert all(0 <= edge.source < len(graph.nodes) and 0 <= edge.target < len(graph.nodes) for edge in graph.edges)


@pytest.mark.parametrize("body", [
    "BEGIN CASE 1 WHEN 1 THEN RETURN 1; WHEN 2 THEN RETURN 2; ELSE RETURN 0; END CASE; END",
    "BEGIN CASE WHEN p THEN RETURN 1; ELSE RETURN 0; END CASE; END",
    "BEGIN CASE 1 WHEN 1 THEN RETURN 1; END CASE; END",
])
def test_case_keeps_all_tests_and_missing_else_exit(body: str) -> None:
    """参数为简单或搜索CASE；返回无；丢弃测试或无ELSE出口抛断言。"""
    graph = build_cfg(parse_procedure(graph_body(body)))
    assert not graph.can_fall_through()
    assert any(edge.kind == EdgeKind.TRUE for edge in graph.edges)
    assert any(edge.kind == EdgeKind.CASE_NOT_FOUND for edge in graph.edges) is ("ELSE" not in body)


@pytest.mark.parametrize("body,code", [
    ("BEGIN BEGIN RETURN 1; EXCEPTION WHEN others THEN RETURN 0; END; END", "Q60_PL_EXCEPTION_REQUIRES_S2"),
    ("BEGIN WHILE p LOOP NULL; END LOOP; RETURN 1; END", "Q60_PL_CFG_NODE_UNSUPPORTED"),
    ("BEGIN FOR i IN 1..2 LOOP NULL; END LOOP; RETURN 1; END", "Q60_PL_CFG_NODE_UNSUPPORTED"),
    ("BEGIN EXECUTE 'SELECT 1'; RETURN 1; END", "Q60_PL_CFG_NODE_UNSUPPORTED"),
    ("BEGIN SELECT 1; RETURN 1; END", "Q60_PL_CFG_NODE_UNSUPPORTED"),
])
def test_out_of_s1_structures_are_rejected(body: str, code: str) -> None:
    """参数为一处越界结构与拒绝码；返回无；未拒绝抛断言。"""
    with pytest.raises(ValueError, match=code):
        build_cfg(parse_procedure(graph_body(body)))


@pytest.mark.parametrize("action", [
    {"PLpgSQL_stmt_raise": {"elog_level": "wrong"}},
    {"PLpgSQL_stmt_return": {}, "PLpgSQL_stmt_assign": {}},
])
def test_damaged_ast_is_rejected(action: dict[str, dict[str, str]]) -> None:
    """参数为损坏载荷；返回无；损坏结构未拒绝抛断言。"""
    ast = parse_procedure(graph_body("BEGIN RETURN 1; END"))
    native = [{"PLpgSQL_function": {"action": action}}]
    with pytest.raises(ValueError):
        build_cfg(replace(ast, native=native))
