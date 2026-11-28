"""可信运行内前驱的正文绑定；新增严格闭域，不修改冻结 calls/relational 分析器。

调用只新增限定的普通 SQL 整数标量函数；物理关系只新增单普通表的整数列投影。
复杂类型、调用形式、RLS、view、重写与返回转换继续拒绝，来源不授予任意语义许可。
"""

from hashlib import sha256
import json
from uuid import uuid4

from psycopg import sql
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from utils import q60_body_calls as calls
from utils import q60_body_pg_analysis_2 as pg
from utils import q60_body_relational as relational
from utils.q60_body_contract import (
    BodyAnalysisResult, BodyInput, EvidenceStage, NodeCoverage, ReturnConversionEvidence,
    SourceSpan, TreeEvidence, TrustedObject, TrustedPredecessors, AnalysisEnvironment,
    FunctionABI, TypeIdentity,
)
from utils.q60_body_pg_analysis import PGConnection
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_provenance_registry import ProvenanceRegistry
from utils.q60_provenance_registry import _raw_connection
from utils import q60_post_create as guard

_PROC = 1255
_RELATION = 1259
_INTEGER_TYPES = frozenset((16, 20, 21, 23))
_EMPTY = sha256(b"[]").hexdigest()


def verify_executor_body(connection: Connection, source: bytes, predecessors: TrustedPredecessors,
                         consumer: str) -> BodyAnalysisResult | None:
    """参数为执行器原连接、原文、来源只读能力及步骤；返回局部正文证据或非本支持域标志；拒绝抛 PG 错误。

    该前检只增加门禁，不取代既有真实类型验后。未覆盖原文仍须原 handler 严格拒绝。
    """
    statement = parse_statement(source)
    if set(statement) != {"CreateFunctionStmt"}:
        return None
    specification = guard.compile_function_source(source)
    if specification.language != "sql":
        return None
    body = parse_statement(specification.body.encode())
    select = record(body.get("SelectStmt", {}))
    if "targetList" not in select:
        return None
    targets = array(select["targetList"])
    if len(targets) != 1:
        return None
    target = record(record(targets[0])["ResTarget"])
    relation = "fromClause" in select
    if not relation and "FuncCall" not in record(target["val"]):
        return None
    driver = _raw_connection(connection)
    match = guard._BODY.search(source)
    pg._require(match is not None, "缺正文原位置")
    assert match is not None
    span = SourceSpan(match.start(2), match.end(2))
    names = calls._names(record(statement["CreateFunctionStmt"])["funcname"])
    pg._require(len(names) == 2, "函数名未限定")
    types: list[TypeIdentity] = []
    for name in specification.input_types + (specification.result,):
        oid = int(pg._row(driver, sql.SQL("SELECT {}::regtype::oid::text").format(sql.Literal(name)).as_string(driver))[0])
        canonical = {16: "bool", 20: "int8", 21: "int2", 23: "int4"}.get(oid, name)
        types.append(TypeIdentity(oid, "pg_catalog." + canonical if oid in _INTEGER_TYPES else name))
    env = pg._row(driver, "SELECT pg_backend_pid()::text,pg_current_xact_id()::text,(current_user::regrole::oid)::text,current_setting('search_path'),current_setting('row_security')")
    visible = pg._row(driver, "SELECT array_to_string(ARRAY(SELECT oid FROM pg_namespace WHERE nspname=ANY(current_schemas(true)) ORDER BY array_position(current_schemas(true),nspname)),',')")[0]
    request = BodyInput(source, sha256(source).hexdigest(), span,
        FunctionABI(names[0], names[1], specification.argument_names or (), tuple(types[:-1]), types[-1],
            specification.returns_set),
        AnalysisEnvironment(int(env[0]), env[1], int(env[2]), env[3], env[4], specification.security_definer,
            (("search_path", env[3]),), tuple(int(v) for v in visible.split(",")), _EMPTY), (),
        source_nodes(source, span, relation=relation))
    result = analyze_sql_body(driver, request, predecessors, consumer, relation=relation)
    if not result.accepted:
        guard._deny(connection, "0A000", "Q60_BODY_TRUSTED_PROOF_REQUIRED:" + result.reason)
    return result


def _capability(predecessors: TrustedPredecessors) -> ProvenanceRegistry:
    """参数为正文只读能力；返回真实运行内账本；字典/自签协议实现/子类冒充抛 ValueError。"""
    pg._require(type(predecessors) is ProvenanceRegistry, "必须由执行器提供真实来源能力")
    assert isinstance(predecessors, ProvenanceRegistry)
    return predecessors


def bind_call(connection: PGConnection, predecessors: TrustedPredecessors, consumer: str,
              oid: int) -> tuple[TrustedObject, int, tuple[int, ...]]:
    """参数为原连接、可信能力、消费者及实际 funcid；返回来源版本和签名；任何来源/权限/描述漂移拒绝。"""
    registry = _capability(predecessors)
    registry.assert_connection(connection)
    registered = registry.authenticate(consumer, (_PROC, oid, 0))
    fields = record(json.loads(registered.image))
    pg._require(fields["prolang"] == "14" and fields["prokind"] == "f"
        and fields["proretset"] is False and fields["provariadic"] == "0"
        and fields["pronargdefaults"] == 0 and fields["proallargtypes"] is None
        and fields["proargmodes"] is None and fields["prosupport"] == "-"
        and fields["protrftypes"] is None, "callee 默认/变参/集合/多态/支持回调未证")
    result = int(str(fields["prorettype"]))
    arguments = tuple(int(str(v)) for v in array(fields["proargtypes"]))
    pg._require(result in _INTEGER_TYPES and all(v in _INTEGER_TYPES for v in arguments), "callee 非闭域类型")
    pg._require(pg._row(connection, f"SELECT has_function_privilege(current_user,{oid},'EXECUTE')::text") == ("true",), "callee EXECUTE 不足")
    return registered, result, arguments


def bind_relation(connection: PGConnection, predecessors: TrustedPredecessors, consumer: str,
                  oid: int) -> tuple[TrustedObject, tuple[int, ...]]:
    """参数为原连接、能力、消费者及实际 relid；返回来源及完整正列类型；RLS/view/继承/列或权限未证拒绝。"""
    registry = _capability(predecessors)
    registry.assert_connection(connection)
    registered = registry.authenticate(consumer, (_RELATION, oid, 0))
    fields = record(json.loads(registered.image))
    pg._require(fields["relkind"] == "r" and fields["relpersistence"] == "p"
        and fields["relrowsecurity"] is False and fields["relforcerowsecurity"] is False
        and fields["relhasrules"] is False and fields["relispartition"] is False, "关系 RLS/view/rule/分区未证")
    pg._require(pg._row(connection, f"SELECT (NOT EXISTS(SELECT FROM pg_inherits WHERE inhrelid={oid} OR inhparent={oid}))::text,has_table_privilege(current_user,{oid},'SELECT')::text") == ("true", "true"), "继承或 SELECT 权限未证")
    rows = array(json.loads(pg._row(connection, f"SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY attnum),'[]')::text FROM pg_attribute a WHERE attrelid={oid} AND attnum>0")[0]))
    columns: list[int] = []
    for index, value in enumerate(rows, 1):
        column = record(value)
        oid_type = int(str(column["atttypid"]))
        pg._require(column["attnum"] == index and column["attisdropped"] is False
            and column["atttypmod"] == -1 and column["attcollation"] == "0"
            and oid_type in _INTEGER_TYPES, "关系列描述未证")
        columns.append(oid_type)
    pg._require(bool(columns), "空关系描述")
    return registered, tuple(columns)


def _call_source(request: BodyInput) -> tuple[JsonValue, tuple[tuple[str, SourceSpan, str], ...]]:
    """参数为原文请求；返回仅一层限定用户调用及逐节点路径；其它调用/语法在 CREATE 前拒绝。"""
    select = record(parse_statement(request.body_span.extract(request.source))["SelectStmt"])
    pg._require(set(select) <= {"targetList", "limitOption", "op"}, "调用路径不接受关系或其它 SELECT 子句")
    pg._require(select.get("limitOption") == "LIMIT_OPTION_DEFAULT" and select.get("op") == "SETOP_NONE", "SELECT 枚举")
    target = record(record(pg._one(select["targetList"]))["ResTarget"])
    pg._require(set(target) == {"val", "location"}, "目标别名未证")
    raw = record(target["val"])
    pg._require(set(raw) == {"FuncCall"}, "可信路径要求普通调用")
    fields = record(raw["FuncCall"])
    pg._require(set(fields) <= {"funcname", "args", "funcformat", "location"}
        and fields.get("funcformat") == "COERCE_EXPLICIT_CALL", "特殊调用未证")
    names = calls._names(fields["funcname"])
    pg._require(len(names) == 2 and names[0] != "pg_catalog", "用户调用必须限定 schema")
    for child in array(fields.get("args", [])):
        pg._require(set(record(child)) <= {"ParamRef", "A_Const"}, "嵌套/转换调用继续拒绝")
        calls._raw_expression(child)
    tokens = calls._token_ranges(request.body_span.extract(request.source))
    span = calls._span(raw, tokens, request.body_span.start)
    entries = (("SelectStmt", request.body_span, "SelectStmt"),
        ("ResTarget", span, "SelectStmt.targetList[0].ResTarget")) + calls._raw_entries(
            raw, tokens, request.body_span.start, "SelectStmt.targetList[0].ResTarget.val")
    return raw, entries


def source_nodes(source: bytes, span: SourceSpan, *, relation: bool) -> tuple[tuple[str, SourceSpan], ...]:
    """参数为原文/正文位置与路径类别；返回独立源节点清单；不支持语法抛 ValueError。"""
    if relation:
        return relational.source_nodes(source, span)
    # 本入口不构造环境或伪造来源，只枚举闭域调用的词法位置。
    select = record(parse_statement(span.extract(source))["SelectStmt"])
    target = record(record(pg._one(select["targetList"]))["ResTarget"])
    tokens = calls._token_ranges(span.extract(source))
    expression_span = calls._span(target["val"], tokens, span.start)
    entries = (("SelectStmt", span, ""), ("ResTarget", expression_span, "")) + calls._raw_entries(target["val"], tokens, span.start, "")
    return tuple((kind, position) for kind, position, _ in entries)


def _call_tree(connection: PGConnection, tree: JsonValue, request: BodyInput,
               predecessors: TrustedPredecessors, consumer: str, raw: JsonValue) -> tuple[NodeCoverage, ...]:
    """参数为原绑定树、请求、来源和 raw 调用；返回逐节点映射；实际 OID/参数/源位置不符拒绝。"""
    expression = pg._expression(pg._query(tree, 1))
    fields = pg._fields(expression, "FUNCEXPR")
    oid = relational._number(fields["funcid"])
    registered, result, arguments = bind_call(connection, predecessors, consumer, oid)
    pg._require(fields["funcresulttype"] == result == request.abi.result.oid
        and fields["funcretset"] is False and fields["funcvariadic"] is False
        and fields["funcformat"] == 0 and fields["funccollid"] == fields["inputcollid"] == 0,
        "调用/返回转换描述未证")
    raw_fields = record(record(raw)["FuncCall"])
    pg._require(".".join(calls._names(raw_fields["funcname"])) == registered.signature.split("(", 1)[0]
        and fields["location"] == raw_fields["location"], "调用源绑定不符")
    children = array(fields["args"])
    raw_children = array(raw_fields.get("args", []))
    pg._require(len(children) == len(raw_children) == len(arguments)
        and tuple(pg._source_type(v, request) for v in children) == arguments,
        "参数绑定/默认/隐式转换未证")
    paths = {"SelectStmt": "", "SelectStmt.targetList[0].ResTarget": "fields.targetList[0]"}
    base = "SelectStmt.targetList[0].ResTarget.val.FuncCall"
    bound_path = "fields.targetList[0].fields.expr"
    paths[base] = bound_path
    for index, _ in enumerate(calls._names(raw_fields["funcname"])):
        paths[base + f".funcname[{index}].String"] = bound_path + ".fields.funcid"
    for index, (left, right) in enumerate(zip(raw_children, children, strict=True)):
        calls._bind(left, right, bound_path + f".fields.args[{index}]", base + f".args[{index}]", paths)
    _, entries = _call_source(request)
    pg._require(set(paths) == {path for _, _, path in entries}, "源节点覆盖未闭合")
    return tuple(NodeCoverage(kind, span, ("parse.trees[1]." + paths[path],
        "rewrite.trees[1][0]." + paths[path]), None) for kind, span, path in entries)


def _relation_tree(connection: PGConnection, tree: JsonValue, request: BodyInput,
                   predecessors: TrustedPredecessors, consumer: str) -> tuple[NodeCoverage, ...]:
    """参数为完整原关系树与可信上下文；返回单表列投影覆盖；任何未证字段/权限/重写抛 ValueError。"""
    query = relational._fields(tree, "QUERY")
    for name in pg._QUERY_FALSE:
        pg._require(query[name] is False, "物理关系 Query 标志未证: " + name)
    for name in pg._QUERY_NULL:
        pg._require(query[name] is None, "物理关系 Query 字段未证: " + name)
    pg._require(all(query[name] == 0 for name in pg._QUERY_ZERO) and query["commandType"] == 1
        and query["resultRelation"] == 0 and query["utilityStmt"] is None, "非 SELECT 或命令描述")
    rte = relational._fields(pg._one(query["rtable"]), "RANGETBLENTRY")
    oid = relational._number(rte["relid"])
    _, columns = bind_relation(connection, predecessors, consumer, oid)
    pg._require(rte["rtekind"] == 0 and rte["relkind"] == "r" and rte["rellockmode"] == 1
        and rte["tablesample"] is None and rte["perminfoindex"] == 1
        and rte["lateral"] is False and rte["inh"] is False and rte["inFromCl"] is True
        and rte["securityQuals"] is None, "单表 RTE 描述未证；必须 ONLY")
    aliases = relational._fields(rte["eref"], "ALIAS")
    pg._require(len(array(aliases["colnames"])) == len(columns), "列别名数量")
    target = relational._fields(pg._one(query["targetList"]), "TARGETENTRY")
    var = relational._fields(target["expr"], "VAR")
    column = relational._number(var["varattno"])
    pg._require(1 <= column <= len(columns) and var["varno"] == var["varnosyn"] == 1
        and var["varattnosyn"] == column and var["varlevelsup"] == 0 and var["varnullingrels"] == ["b"]
        and var["vartype"] == columns[column - 1] == request.abi.result.oid
        and var["vartypmod"] == -1 and var["varcollid"] == 0, "列绑定/返回类型未证")
    pg._require(target["resno"] == 1 and target["resjunk"] is False and target["ressortgroupref"] == 0
        and target["resorigtbl"] == oid and target["resorigcol"] == column, "目标列来源未证")
    permission = relational._fields(pg._one(query["rteperminfos"]), "RTEPERMISSIONINFO")
    pg._require(permission == {"relid": oid, "inh": False, "requiredPerms": 2, "checkAsUser": 0,
        "selectedCols": ["b", column + 7], "insertedCols": ["b"], "updatedCols": ["b"]}, "完整 SELECT 权限位图未证")
    jointree = relational._fields(query["jointree"], "FROMEXPR")
    pg._require(jointree["quals"] is None and relational._fields(pg._one(jointree["fromlist"]), "RANGETBLREF") == {"rtindex": 1}, "仅单表投影")
    return tuple(NodeCoverage(item.kind, item.span, item.evidence_paths[:2], None)
                 for item in relational._coverage(request, tree))


def analyze_sql_body(connection: PGConnection, request: BodyInput, predecessors: TrustedPredecessors,
                     consumer: str, *, relation: bool = False) -> BodyAnalysisResult:
    """参数为同根原请求、执行器能力与消费者；返回严格局部证明或拒绝；PG 原码传播。

    所有来源先于 CREATE 验证，原调用/关系由 PG 原树绑定，不执行正文。
    自有子事务回滚之前显式撤销全部登记，不能靠目录恢复复活历史。
    """
    request.validate()
    registry = _capability(predecessors)
    try:
        pg._require(not request.predecessors and request.environment.predecessor_sha256 == _EMPTY,
            "禁止把外部 receipt/installed 字典当来源能力")
        pg._require(not request.abi.returns_set and not request.abi.table_columns and not request.abi.polymorphic,
            "集合/复合/多态 ABI 未证")
        pg._require(request.environment.search_path == "pg_catalog, pg_temp", "search_path 未证")
        for identity in request.abi.parameter_types + (request.abi.result,):
            pg._require(identity.oid in _INTEGER_TYPES, "非闭域 ABI 类型")
            pg._sql_type(identity)
        pg._raw_header(request)
        pg._require(source_nodes(request.source, request.body_span, relation=relation) == request.expected_nodes, "源节点清单不符")
        if relation:
            references = relational.base_relations(request.body_span.extract(request.source))
            pg._require(len(references) == 1 and references[0][0] is not None, "要求一个限定物理关系")
            name = ".".join(part for part in references[0] if part is not None)
            oid = int(pg._row(connection, sql.SQL("SELECT {}::regclass::oid::text").format(sql.Literal(name)).as_string(connection))[0])
            bind_relation(connection, predecessors, consumer, oid)
            raw: JsonValue = None
        else:
            raw, _ = _call_source(request)
            names = calls._names(record(record(raw)["FuncCall"])["funcname"])
            rows = array(json.loads(pg._row(connection, sql.SQL("SELECT coalesce(jsonb_agg(p.oid),'[]')::text FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname={} AND p.proname={}").format(sql.Literal(names[0]), sql.Literal(names[1])).as_string(connection))[0]))
            pg._require(bool(rows), "callee 不存在")
            for value in rows:
                bind_call(connection, predecessors, consumer, int(str(value)))
    except ValueError as error:
        return calls._refused(request, str(error))
    pg._environment(connection, request)
    before = pg._snapshot(connection)
    token = "q60_trusted_" + uuid4().hex
    connection.execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(token)))
    try:
        capture = pg._capture(connection, request.source.decode())
        if relation:
            parsed, rewritten, tree, _ = relational._checked(capture, request, request.source.decode())
            coverage = _relation_tree(connection, tree, request, predecessors, consumer)
        else:
            parsed, rewritten = pg.checked_complete_trees(capture, request, request.source.decode())
            tree = pg.parse_complete_tree(parsed[1])
            rewrite = pg._one(pg.parse_complete_tree(rewritten[1]))
            pg._require(pg._normalized(tree) == pg._normalized(rewrite), "重写/RLS 未证")
            coverage = _call_tree(connection, tree, request, predecessors, consumer, raw)
        oid = pg._created(connection, request, before)
        evidence = tuple(TreeEvidence(stage, capture.backend_pid, capture.transaction_id,
            capture.statement_sha256, oid, request.source_sha256, trees)
            for stage, trees in ((EvidenceStage.PARSE, parsed), (EvidenceStage.REWRITE, rewritten)))
        return BodyAnalysisResult(True, "00000", None, "可信运行内前驱与同型正文局部证明；不授予安装许可",
            coverage, evidence, ReturnConversionEvidence("trusted-same-type", True,
                "PG16.14 单标量同型，无返回转换", (), evidence))
    except ValueError as error:
        return calls._refused(request, str(error))
    finally:
        registry.invalidate_subtransaction()
        connection.execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(token)))
        connection.execute(sql.SQL("RELEASE SAVEPOINT {}").format(sql.Identifier(token)))
        pg._require(pg._snapshot(connection) == before, "回滚目录差量非零")
        pg._environment(connection, request)
