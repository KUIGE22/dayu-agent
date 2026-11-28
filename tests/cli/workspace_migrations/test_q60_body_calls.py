"""SQL 调用 raw 边界、源区间与逐字段绑定反例；不访问数据库。"""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import re

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_body_calls as calls
from utils import q60_body_pg_analysis_2 as pg
from utils.q60_post_create import compile_function_source
from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _sql_sources
from utils.q60_body_contract import BodyInput, SourceSpan
from utils.q60_pg16_ast import record, parse_statement
from tests.cli.workspace_migrations.test_q60_body_pg_analysis_2 import _request as base_request


def _request(body: str) -> BodyInput:
    """参数为正文；返回冻结测试请求及完整清单；未知 raw 语法抛 ValueError。"""
    original = base_request()
    source = original.source.replace(b"SELECT 1", body.encode())
    span = SourceSpan(original.body_span.start, original.body_span.start + len(body.encode()))
    request = replace(original, source=source, source_sha256=sha256(source).hexdigest(), body_span=span)
    predecessors = calls.bootstrap_predecessors()
    request = replace(request, predecessors=predecessors, environment=replace(request.environment,
        predecessor_sha256=calls.predecessor_digest(predecessors)))
    return replace(request, expected_nodes=calls.source_nodes(source, span))


def _expression(body: str) -> JsonValue:
    """参数为 SELECT；返回唯一 raw 表达式；错误语法原样传播。"""
    fields = record(parse_statement(body.encode())["SelectStmt"])
    targets = fields["targetList"]
    assert isinstance(targets, list)
    return record(record(targets[0])["ResTarget"])["val"]


@pytest.mark.parametrize("body", ["SELECT abs('1')", "SELECT abs(NULL)", "SELECT abs(true)",
    "SELECT b.abs(1)", "SELECT abs(DISTINCT 1)",
    "SELECT abs(1) OVER ()", "SELECT abs(VARIADIC ARRAY[1])", "SELECT abs(x=>1)",
    "SELECT abs(1+2)", "SELECT abs(ARRAY[1])", "SELECT abs(1::text)"])
def test_unproved_raw_expression_rejected_before_capture(body: str) -> None:
    """参数为 unknown/特殊调用/未知转换反例；返回无；未拒绝抛断言。"""
    with pytest.raises(ValueError):
        calls._raw_expression(_expression(body))


@pytest.mark.parametrize("body", ["SELECT abs(1)", "SELECT pg_catalog.abs(-1)",
    "/* 中文 */ SELECT abs(pg_catalog.int8($1))", "SELECT abs($1::bigint)"])
def test_independent_raw_inventory_uses_utf8_expression_spans(body: str) -> None:
    """参数为含中文、限定名、嵌套及转换的正文；返回无；区间或全节点清单不符抛断言。"""
    request = _request(body)
    request.validate()
    nodes = request.expected_nodes
    call_spans = [span.extract(request.source).decode() for kind, span in nodes if kind == "FuncCall"]
    assert call_spans[0] == body[body.index("SELECT") + len("SELECT "):]
    assert all(request.body_span.start <= span.start < span.end <= request.body_span.end for _, span in nodes)
    assert calls._selection(request) == _expression(body)
    assert any(kind == "String" for kind, _ in nodes)


@pytest.mark.parametrize("body", ["SELECT abs(1) FROM x", "SELECT abs(1),abs(2)", "SELECT abs(1) AS x"])
def test_select_shape_is_not_weakened(body: str) -> None:
    """参数为关系/多列/别名；返回无；源形状逃逸抛断言。"""
    request = base_request()
    source = request.source.replace(b"SELECT 1", body.encode())
    request = replace(request, source=source, source_sha256=sha256(source).hexdigest(),
        body_span=SourceSpan(request.body_span.start, request.body_span.start+len(body)))
    with pytest.raises(ValueError):
        calls._selection(request)


def _constant() -> dict[str, JsonValue]:
    """参数无；返回完整 int4 分析常量；无预期异常。"""
    return {"tag": "CONST", "fields": {"consttype": 23, "consttypmod": -1, "constcollid": 0,
        "constlen": 4, "constbyval": True, "constisnull": False, "location": 11,
        "constvalue": {"length": 4, "bytes": [1,0,0,0,0,0,0,0]}}}


def _call() -> dict[str, JsonValue]:
    """参数无；返回完整 abs(int4) 分析节点；无预期异常。"""
    return {"tag": "FUNCEXPR", "fields": {"funcid": 1397, "funcresulttype": 23,
        "funcretset": False, "funcvariadic": False, "funcformat": 0,
        "funccollid": 0, "inputcollid": 0, "args": [_constant()], "location": 7}}


@pytest.mark.parametrize("mutation", ["location", "callee-name", "format", "default-expanded", "constant-datum", "constant-tag"])
def test_source_to_analysis_binding_is_checked_per_expression(mutation: str) -> None:
    """参数为分析树变异；返回无；错误目标、位置、Datum 或隐藏展开未拒绝抛断言。"""
    analyzed = _call()
    fields = record(analyzed["fields"])
    if mutation == "location":
        fields["location"] = 9
    elif mutation == "callee-name":
        fields["funcid"] = 481
    elif mutation == "format":
        fields["funcformat"] = 1
    elif mutation == "default-expanded":
        fields["args"] = [_constant(), _constant()]
    else:
        constant = _constant()
        if mutation == "constant-datum":
            record(constant["fields"])["constvalue"] = {"length": 4, "bytes": [2,0,0,0,0,0,0,0]}
        else:
            constant["tag"] = "PARAM"
        fields["args"] = [constant]
    with pytest.raises(ValueError):
        calls._bind(_expression("SELECT abs(1)"), analyzed, "expr", "raw", {})


def test_raw_bounds_and_inventory_tamper_are_not_normalized() -> None:
    """参数无；返回无；超深、非法名字、超范围整数或源摘要损坏未拒绝抛断言。"""
    with pytest.raises(ValueError):
        calls._raw_expression(_expression("SELECT abs(1)"), calls._MAX_DEPTH)
    with pytest.raises(ValueError):
        calls._names([{"String": {"sval": 1}}])
    with pytest.raises(ValueError):
        calls._raw_expression({"A_Const": {"ival": {"ival": 1 << 32}, "location": 0}})
    request = _request("SELECT abs(1)")
    with pytest.raises(ValueError):
        replace(request, source_sha256="bad").validate()


def test_original_23_source_partition_stays_rejected_without_running_create() -> None:
    """参数无；静态核对23份原字节与首门禁；错误分区、来源摘要漂移或未证调用获准抛断言。"""
    # 来源函数只读重放 v6，不创建数据库、不运行安装分派。
    repository = Path(__file__).resolve().parents[3]
    frozen = (repository / "docs/plans/q60-body-verifier-20261126/i0-2-report.md").read_text()
    rows = re.findall(r"\| (a\d+:s\d+) \|[^\n]*未证明源节点 FuncCall[^\n]*`([a-f0-9]{64})`", frozen)
    assert len(rows) == len(set(identity for identity, _ in rows)) == 23
    sources = dict(_sql_sources())
    for identity, digest in rows:
        source = sources[identity]
        assert sha256(source).hexdigest() == digest
        body = compile_function_source(source).body.encode()
        start = source.index(body)
        span = SourceSpan(start, start + len(body))
        with pytest.raises(ValueError, match="未证明源节点 FuncCall"):
            pg.source_nodes(source, span)
        with pytest.raises(ValueError):
            calls.source_nodes(source, span)
