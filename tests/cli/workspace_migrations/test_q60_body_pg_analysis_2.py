"""I0-2 的逐字段、源节点和失败闭合纯单元反例；不访问数据库。"""

from dataclasses import replace
from hashlib import sha256

import pytest

from utils import q60_body_pg_analysis_2 as bridge
from utils.q60_body_contract import AnalysisEnvironment, BodyInput, FunctionABI, SourceSpan, TypeIdentity
from utils.q60_body_pg_analysis import NoticeRecord, StatementCapture

# 固定 PG16.14 SELECT 1 的完整 Query 样本；测试通过变异挑战解析与语义边界。
_SELECT = """{QUERY
 :commandType 1 :querySource 0 :canSetTag true :utilityStmt <>
 :resultRelation 0 :hasAggs false :hasWindowFuncs false :hasTargetSRFs false
 :hasSubLinks false :hasDistinctOn false :hasRecursive false :hasModifyingCTE false
 :hasForUpdate false :hasRowSecurity false :isReturn false :cteList <> :rtable <>
 :rteperminfos <> :jointree {FROMEXPR :fromlist <> :quals <>}
 :mergeActionList <> :mergeUseOuterJoin false
 :targetList ({TARGETENTRY :expr {CONST :consttype 23 :consttypmod -1
 :constcollid 0 :constlen 4 :constbyval true :constisnull false :location 7
 :constvalue 4 [ 1 0 0 0 0 0 0 0 ]} :resno 1 :resname ?column?
 :ressortgroupref 0 :resorigtbl 0 :resorigcol 0 :resjunk false})
 :override 0 :onConflict <> :returningList <> :groupClause <> :groupDistinct false
 :groupingSets <> :havingQual <> :windowClause <> :distinctClause <> :sortClause <>
 :limitOffset <> :limitCount <> :limitOption 0 :rowMarks <> :setOperations <>
 :constraintDeps <> :withCheckOptions <> :stmt_location 0 :stmt_len 0} """
_VAR = """{VAR :varno 2 :varattno 1 :vartype 23 :vartypmod -1 :varcollid 0
 :varnullingrels (b) :varlevelsup 0 :varnosyn 2 :varattnosyn 1 :location 7}"""
_CONVERSION = """{FUNCEXPR :funcid 481 :funcresulttype 20 :funcretset false
 :funcvariadic false :funcformat 2 :funccollid 0 :inputcollid 0 :args (""" + _VAR + ") :location -1}"


def _request(body: str = "SELECT 1") -> BodyInput:
    """参数为测试正文；返回不带连接的冻结请求；不合法语法原样抛异常。"""
    source = ("CREATE FUNCTION b.f() RETURNS pg_catalog.int8 LANGUAGE sql SECURITY INVOKER "
        "SET search_path=pg_catalog,pg_temp AS $body$" + body + "$body$").encode()
    start = source.index(b"$body$") + len(b"$body$")
    span = SourceSpan(start,start+len(body.encode()))
    nodes = tuple((kind,span) for kind,span,_ in bridge.source_nodes(source,span))
    return BodyInput(source,sha256(source).hexdigest(),span,FunctionABI("b","f",(),(),TypeIdentity(20,"pg_catalog.int8")),
        AnalysisEnvironment(1,"1",10,"pg_catalog, pg_temp","on",False,(("search_path","pg_catalog, pg_temp"),),(11,),sha256(b"[]").hexdigest()),(),nodes)


def test_complete_select_and_real_source_paths() -> None:
    """参数无；返回无；完整字段、逐节点位置或原始声明不符抛断言。"""
    request = _request()
    tree = bridge.parse_complete_tree(_SELECT)
    fields = bridge._query(tree,1)
    assert bridge._source_type(bridge._expression(fields),request) == 23
    nodes = bridge.source_nodes(request.source,request.body_span)
    bridge._check_source_paths(tree,nodes,request.body_span.start)
    assert [kind for kind,_,_ in nodes] == ["A_Const","ResTarget","SelectStmt"]
    assert nodes[0][1].extract(request.source) == b"1"
    bridge._raw_header(request)
    assert bridge._conversion(bridge.parse_complete_tree(_CONVERSION),23,20) == (481,)
    assert bridge._conversion(bridge.parse_complete_tree(_VAR),23,23) == ()


@pytest.mark.parametrize(("old","new"),[(":hasRowSecurity false",":hasRowSecurity true"),(":commandType 1",":commandType 3"),
    (":querySource 0",":querySource 1"),(":canSetTag true",":canSetTag false"),(":resjunk false",":resjunk true"),
    (":resno 1",":resno 2"),(":resorigcol 0",":resorigcol 1"),(":quals <>",":quals 1"),
    (":rtable <>",":rtable (1)"),(":limitCount <>",":limitCount 1"),(":stmt_location 0",":stmt_location -2")])
def test_query_semantic_mutants_rejected(old: str,new: str) -> None:
    """参数为真实 Query 单字段变异；返回无；语义越界未拒绝抛断言。"""
    with pytest.raises(ValueError):
        bridge._query(bridge.parse_complete_tree(_SELECT.replace(old,new)),1)


@pytest.mark.parametrize("raw",["",_SELECT[:-3],_SELECT+"junk",_SELECT+'"',_SELECT.replace("{QUERY","{UNKNOWN"),
    _SELECT.replace(":stmt_len 0",":stmt_len 0 :extra 0"),_SELECT.replace(":stmt_len 0",":stmt_len 0 :stmt_len 0"),
    _SELECT.replace(":canSetTag true",":canSetTag 1"),_SELECT.replace(":resno 1",':resno "1"'),
    _SELECT.replace(":constvalue 4 [ 1 0 0 0 0 0 0 0 ]",":constvalue 4 [ 1 0 ]"),
    _SELECT.replace(":stmt_len 0",":stmt_len 4294967296"),_SELECT+"\x00","("*70+_SELECT+")"*70])
def test_corrupt_transport_and_fields_rejected(raw: str) -> None:
    """参数为截断/重复/伪类型/越界/未知标签等反例；返回无；未拒绝抛断言。"""
    with pytest.raises(ValueError):
        bridge.parse_complete_tree(raw)


@pytest.mark.parametrize(("old","new"),[(":funcid 481",":funcid 480"),(":funcformat 2",":funcformat 1"),
    (":funcretset false",":funcretset true"),(":vartype 23",":vartype 21"),(":varlevelsup 0",":varlevelsup 1"),
    (":varattno 1",":varattno 2"),(":varno 2",":varno 1"),(":varnullingrels (b)",":varnullingrels (b 1)"),
    (":inputcollid 0",":inputcollid 100"),(":location -1",":location 7")])
def test_assignment_conversion_mutants_rejected(old: str,new: str) -> None:
    """参数为返回转换逐字段变异；返回无；错误 OID/列/层级/coercion 形式未拒绝抛断言。"""
    with pytest.raises(ValueError):
        bridge._conversion(bridge.parse_complete_tree(_CONVERSION.replace(old,new)),23,20)


@pytest.mark.parametrize(("old","new"),[("LANGUAGE sql","LANGUAGE plpgsql"),("b.f()","b.g()"),
    ("pg_catalog.int8","b.d"),("SECURITY INVOKER","SECURITY DEFINER"),("pg_catalog,pg_temp","public"),
    ("LANGUAGE sql","STRICT LANGUAGE sql"),("LANGUAGE sql","LANGUAGE sql LANGUAGE sql")])
def test_raw_create_preflight_before_validator(old: str,new: str) -> None:
    """参数为原始 CREATE 变异；返回无；不符声明进入 validator 前未被拒绝抛断言。"""
    request = _request()
    source = request.source.replace(old.encode(),new.encode())
    start = source.index(b"$body$")+len(b"$body$")
    request = replace(request,source=source,source_sha256=sha256(source).hexdigest(),body_span=SourceSpan(start,start+len(b"SELECT 1")))
    with pytest.raises(ValueError):
        bridge._raw_header(request)


def test_multidimensional_array_source_spans_and_unknown_refusal() -> None:
    """参数无；返回无；嵌套数组精确位置、UTF8 注释或调用/unknown 默认拒绝不符抛断言。"""
    request = _request("/* 中文 */ SELECT ARRAY[[1,2],[3,4]]")
    nodes = bridge.source_nodes(request.source,request.body_span)
    arrays = [span.extract(request.source) for kind,span,_ in nodes if kind == "A_ArrayExpr"]
    assert arrays == [b"[1,2]",b"[3,4]",b"ARRAY[[1,2],[3,4]]"]
    for body in ("SELECT 'abc'","SELECT p1","SELECT f.p1","SELECT abs(1)","SELECT 1 FROM b.t","SELECT 1 AS x"):
        source = body.encode()
        with pytest.raises(ValueError):
            bridge.source_nodes(source,SourceSpan(0,len(source)))


def test_node_position_and_type_authority_cannot_be_forged() -> None:
    """参数无；返回无；源位置或 OID/名字/typmod/collation 伪造未拒绝抛断言。"""
    request = _request()
    tree = bridge.parse_complete_tree(_SELECT.replace(":location 7",":location 8"))
    with pytest.raises(ValueError,match="位置"):
        bridge._check_source_paths(tree,bridge.source_nodes(request.source,request.body_span),request.body_span.start)
    for identity in (TypeIdentity(20,"pg_catalog.int4"),TypeIdentity(20,"pg_catalog.int8",3),TypeIdentity(20,"pg_catalog.int8",-1,100),TypeIdentity(99999,"b.d")):
        with pytest.raises(ValueError):
            bridge._sql_type(identity)


def test_jsonb_type_source_nodes_and_unformatted_token_escaping() -> None:
    """参数无；返回无；JSON 内引号/方括号/换行、限定名和负整数源区间不符抛断言。"""
    request = _request("SELECT '{\"x\":[1,2]}'::pg_catalog.jsonb")
    nodes = bridge.source_nodes(request.source,request.body_span)
    assert [span.extract(request.source) for kind,span,_ in nodes if kind == "String"] == [b"pg_catalog",b"jsonb"]
    assert [span.extract(request.source) for kind,span,_ in nodes if kind == "TypeCast"] == [b"'{\"x\":[1,2]}'::pg_catalog.jsonb"]
    sample = '{A_CONST :val "SELECT\\ \'\\{\"x\":[1,2]\\}\'" :location 7}'
    assert bridge._fields(bridge.parse_complete_tree(sample),"A_CONST")["val"] == 'SELECT \'{"x":[1,2]}\''
    request = _request("SELECT -1")
    assert request.expected_nodes[0][1].extract(request.source) == b"-1"


@pytest.mark.parametrize("drift",["pid","xid","sha","missing","extra","order","state","utility-field","body-field"])
def test_complete_capture_correlations_reject_mutants(drift: str) -> None:
    """参数为回执变异；返回无；错身份/消息/utility 模型/正文未知字段未拒绝抛断言。"""
    request = _request()
    statement = request.source.decode()
    utility = bridge._utility_dump(statement)
    notices = (NoticeRecord("parse tree:",bridge._format_dump(utility),"00000"),
        NoticeRecord("rewritten parse tree:",bridge._format_dump("("+utility+")"),"00000"),
        NoticeRecord("parse tree:",_SELECT,"00000"),NoticeRecord("rewritten parse tree:","("+_SELECT+")","00000"))
    capture = StatementCapture(1,"1",sha256(statement.encode()).hexdigest(),notices)
    parsed, rewritten = bridge.checked_complete_trees(capture,request,statement)
    assert len(parsed) == len(rewritten) == 2
    if drift == "pid":
        capture = replace(capture,backend_pid=0)
    elif drift == "xid":
        capture = replace(capture,transaction_id="0")
    elif drift == "sha":
        capture = replace(capture,statement_sha256="bad")
    elif drift == "missing":
        capture = replace(capture,notices=notices[:-1])
    elif drift == "extra":
        capture = replace(capture,notices=notices+notices)
    elif drift == "order":
        capture = replace(capture,notices=tuple(reversed(notices)))
    elif drift == "state":
        capture = replace(capture,notices=(replace(notices[0],state="01000"),)+notices[1:])
    elif drift == "utility-field":
        capture = replace(capture,notices=(replace(notices[0],detail=notices[0].detail.replace(":commandType 6",":commandType 1")),)+notices[1:])
    else:
        capture = replace(capture,notices=notices[:2]+(replace(notices[2],detail=_SELECT.replace(":stmt_len 0",":stmt_len 0 :extra 0")),notices[3]))
    with pytest.raises(ValueError):
        bridge.checked_complete_trees(capture,request,statement)
