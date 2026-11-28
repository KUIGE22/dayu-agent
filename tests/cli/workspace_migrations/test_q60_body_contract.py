"""I0 公共契约与传输拒绝协议的纯单元测试，不连接 PostgreSQL。"""

from dataclasses import replace
from hashlib import sha256

import pytest

from utils.q60_body_contract import (
    AnalysisEnvironment, BodyInput, FunctionABI, ObjectPredecessor, RejectionCode,
    SourceSpan, TypeIdentity,
)
from utils.q60_body_pg_analysis import NoticeRecord, StatementCapture, checked_trees, validate_tree


@pytest.fixture
def request_input() -> BodyInput:
    """参数无；返回最小冻结请求；无预期异常。"""
    source = b"SELECT 1"
    return BodyInput(source, sha256(source).hexdigest(), SourceSpan(0, len(source)),
        FunctionABI("b", "f", (), (), TypeIdentity(20, "pg_catalog.int8")),
        AnalysisEnvironment(12, "123", 10, "pg_catalog, pg_temp", "on", False,
            (("search_path", "pg_catalog, pg_temp"),), (11,), "frozen"), (), (("SelectStmt", SourceSpan(0, len(source))),))


def test_frozen_contract_and_utf8_span(request_input: BodyInput) -> None:
    """参数为请求；返回无；摘要、字节位置或默认值漂移抛断言。"""
    request_input.validate()
    assert SourceSpan(0, 3).extract("中a".encode()) == "中".encode()
    assert request_input.abi.result.typmod == -1
    assert RejectionCode.COMPLETE.value == "Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED"
    predecessor = ObjectPredecessor(1255, 1234, 0, "b.x()", "abc", True)
    replace(request_input, predecessors=(predecessor,)).validate()


@pytest.mark.parametrize("span", [SourceSpan(-1, 1), SourceSpan(0, 0), SourceSpan(0, 9)])
def test_invalid_source_spans(span: SourceSpan) -> None:
    """参数为非法 span；返回无；越界未拒绝抛断言。"""
    with pytest.raises(ValueError):
        span.extract(b"SELECT 1")


@pytest.mark.parametrize("case", ["hash", "names", "digest", "empty", "span", "outside", "future", "duplicate", "receipt"])
def test_contract_rejects_incomplete_identity(request_input: BodyInput, case: str) -> None:
    """参数为请求与漂移类别；返回无；不完整身份、覆盖或前驱未拒绝抛断言。"""
    predecessor = ObjectPredecessor(1255, 99, 0, "b.x()", "abc", True)
    candidates = {
        "hash": replace(request_input, source_sha256="bad"),
        "names": replace(request_input, abi=replace(request_input.abi, parameter_names=("x",))),
        "digest": replace(request_input, environment=replace(request_input.environment, predecessor_sha256="")),
        "empty": replace(request_input, expected_nodes=()),
        "span": replace(request_input, expected_nodes=(("x", SourceSpan(0, 99)),)),
        "outside": replace(request_input, body_span=SourceSpan(1, 8)),
        "future": replace(request_input, predecessors=(replace(predecessor, installed=False),)),
        "duplicate": replace(request_input, predecessors=(predecessor, predecessor)),
        "receipt": replace(request_input, predecessors=(replace(predecessor, receipt_sha256=""),)),
    }
    with pytest.raises(ValueError):
        candidates[case].validate()


def test_synchronous_capture_requires_exact_counts_and_identity() -> None:
    """参数无；返回无；同语句原/重写树精确收取失败抛断言。"""
    tree = "{QUERY :targetList <>}"
    statement = "SELECT 1"
    capture = StatementCapture(12, "123", sha256(statement.encode()).hexdigest(), (
        NoticeRecord("parse tree:", tree, "00000"), NoticeRecord("rewritten parse tree:", "(" + tree + ")", "00000")))
    assert checked_trees(capture, 12, "123", statement, 1, 1) == ((tree,), ("(" + tree + ")",))
    for bad in (replace(capture, backend_pid=13), replace(capture, transaction_id="124"),
                replace(capture, statement_sha256="bad"), replace(capture, notices=capture.notices[:1]),
                replace(capture, notices=capture.notices * 2),
                replace(capture, notices=(NoticeRecord("warning", tree, "00000"),)),
                replace(capture, notices=(NoticeRecord("parse tree:", tree, "XX000"),))):
        with pytest.raises(ValueError):
            checked_trees(bad, 12, "123", statement, 1, 1)


@pytest.mark.parametrize("tree", ["", "{QUERY", "{FUTURE :x 1}", "{QUERY]", "{QUERY}garbage",
    "{QUERY}{QUERY}", "{QUERY :x \x00}", '{QUERY :x "unterminated}', "[1]", "(" * 129 + "{QUERY}" + ")" * 129,
    "{QUERY :x " + "a" * 1048576 + "}"])
def test_truncated_unknown_and_oversized_trees_fail_closed(tree: str) -> None:
    """参数为对抗树；返回无；截断、未知、超限或尾随垃圾未拒绝抛断言。"""
    with pytest.raises(ValueError):
        validate_tree(tree)


def test_tree_strings_do_not_invent_nodes() -> None:
    """参数无；返回无；引号内伪节点影响树数量或未知节点判断抛断言。"""
    assert validate_tree('{QUERY :x "{FUTURE}" :targetList ({TARGETENTRY :expr {CONST}})}') == ("QUERY", "TARGETENTRY", "CONST")
