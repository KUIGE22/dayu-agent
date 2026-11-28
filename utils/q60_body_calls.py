"""SQL 调用的闭域绑定证明；消费冻结 PG 取证协议，不接入安装分派。

用户前驱必须经过执行器来源能力认证，自报 receipt 仍明确拒绝。系统 pinned
对象按 PG16.14 bootstrap 基线认证；不从当前目录自举信任或重写重载算法。
"""

from dataclasses import replace
from hashlib import sha256
import json
from uuid import uuid4

from pglast import scan
from psycopg import sql

from dayu.investment.domain.evidence import JsonValue
from utils import q60_body_pg_analysis_2 as pg
from utils.q60_body_contract import (
    TrustedPredecessors,
    BodyAnalysisResult, BodyInput, EvidenceStage, NodeCoverage, RejectionCode,
    ReturnConversionEvidence, SourceSpan, TreeEvidence, TypeIdentity, ObjectPredecessor,
)
from utils.q60_body_pg_analysis import PGConnection
from utils.q60_pg16_ast import array, parse_statement, record

_PROC = 1255
_CATALOG = 11
_EMPTY_GRAPH = sha256(b"[]").hexdigest()
_PATH = "pg_catalog, pg_temp"
_MAX_DEPTH = 48
# 固定系统基线描述，绝不把目录当前值当期望值。类型转换同样必须在该闭域。
_ROUTINES = {
    1396: ("abs", "int8abs", 20, (20,), False),
    1397: ("abs", "int4abs", 23, (23,), False),
    463: ("int8pl", "int8pl", 20, (20, 20), False),
    481: ("int8", "int48", 20, (23,), True),
    754: ("int8", "int28", 20, (21,), True),
}
_NAMES = frozenset(v[0] for v in _ROUTINES.values())
_TYPES = frozenset((16, 20, 21, 23))
_FORMATS = frozenset((0, 1, 2))
_CASTS = frozenset((481, 754))
_CAST_SOURCES = {481: 23, 754: 21}


def _require(condition: bool, reason: str) -> None:
    """参数为条件与拒绝原因；返回无；条件不成立抛 ValueError。"""
    if not condition:
        raise ValueError(reason)


def _names(value: JsonValue) -> tuple[str, ...]:
    """参数为 raw 名字节点；返回字符串序列；异常形态抛 ValueError。"""
    result: list[str] = []
    for item in array(value):
        text = record(record(item)["String"])["sval"]
        _require(isinstance(text, str), "名字必须为字符串")
        result.append(str(text))
    return tuple(result)


def _raw_expression(value: JsonValue, depth: int = 0, *, allow_user_calls: bool = False) -> None:
    """参数为 raw 表达式、深度及用户名字枚举许可（不授予来源权威）；返回无；未知语法、unknown、特殊调用在 DDL 前拒绝。"""
    _require(depth < _MAX_DEPTH, "调用超深")
    node = record(value)
    _require(len(node) == 1, "表达式封装")
    kind = next(iter(node))
    fields = record(node[kind])
    if kind == "FuncCall":
        _require(not set(fields) - {"funcname", "args", "funcformat", "location"},
                 "默认参数/VARIADIC/命名参数/聚合/窗口调用未准入")
        names = _names(fields["funcname"])
        _require((allow_user_calls and len(names) == 2 and names[0] != "pg_catalog")
                 or names in tuple((name,) for name in _NAMES) + tuple(("pg_catalog", name) for name in _NAMES),
                 "图外或来源不可信 callee；默认参数/VARIADIC/多态未证")
        _require(fields.get("funcformat") == "COERCE_EXPLICIT_CALL", "调用格式未准入")
        for child in array(fields.get("args")):
            _raw_expression(child, depth + 1, allow_user_calls=allow_user_calls)
    elif kind == "TypeCast":
        _require(set(fields) == {"arg", "typeName", "location"}, "转换字段未证")
        typename = record(fields["typeName"])
        pg._raw_type(typename, TypeIdentity(20, "pg_catalog.int8"))
        _raw_expression(fields["arg"], depth + 1, allow_user_calls=allow_user_calls)
    elif kind == "ParamRef":
        _require(set(fields) == {"number", "location"} and type(fields["number"]) is int,
                 "参数形态未证")
    elif kind == "A_Const":
        _require(set(fields) == {"ival", "location"}, "unknown/NULL/非整数常量明确拒绝")
        integer = record(fields["ival"])["ival"]
        _require(type(integer) is int and -(1 << 31) <= integer < (1 << 31), "整数范围未证")
    else:
        raise ValueError("未证明源节点 " + kind)


def _selection(request: BodyInput, *, allow_user_calls: bool = False) -> JsonValue:
    """参数为原请求和用户名字枚举许可；返回单列 SELECT 表达式；关系、多列或未证节点抛 ValueError。"""
    statement = parse_statement(request.body_span.extract(request.source))
    _require(set(statement) == {"SelectStmt"}, "仅支持 SELECT")
    fields = record(statement["SelectStmt"])
    _require(not set(fields) - {"targetList", "limitOption", "op"}, "关系/重写/RLS 未证")
    _require(fields.get("limitOption") == "LIMIT_OPTION_DEFAULT" and fields.get("op") == "SETOP_NONE", "SELECT 枚举")
    target = record(record(pg._one(fields["targetList"]))["ResTarget"])
    _require(set(target) == {"val", "location"}, "目标别名未证")
    _raw_expression(target["val"], allow_user_calls=allow_user_calls)
    return target["val"]


def _token_ranges(body: bytes) -> tuple[tuple[int, int, str], ...]:
    """参数为 UTF8 正文；返回字节 token 区间及种类；词法错误原样传播。"""
    offsets = [0]
    for character in body.decode():
        offsets.append(offsets[-1] + len(character.encode()))
    return tuple((offsets[t.start], offsets[t.end + 1], t.name) for t in scan(body.decode())
                 if t.name not in ("C_COMMENT", "SQL_COMMENT"))


def _span(value: JsonValue, tokens: tuple[tuple[int, int, str], ...], offset: int) -> SourceSpan:
    """参数为受限表达式、字节 token 与正文偏移；返回完整表达式区间；缺位置/不平衡拒绝。"""
    node = record(value)
    kind = next(iter(node))
    fields = record(node[kind])
    location = fields.get("location")
    _require(type(location) is int, "源位置缺失")
    matches = [index for index, token in enumerate(tokens) if token[0] == location]
    _require(len(matches) == 1, "源位置不是 token 边界")
    index = matches[0]
    start, end, _ = tokens[index]
    if kind == "TypeCast":
        argument = _span(fields["arg"], tokens, offset)
        typename = record(fields["typeName"])
        type_location = typename["location"]
        type_index = next(i for i, token in enumerate(tokens) if token[0] == type_location)
        end = tokens[type_index][1]
        if type_index + 2 < len(tokens) and tokens[type_index + 1][2] == "ASCII_46":
            end = tokens[type_index + 2][1]
        return SourceSpan(argument.start, offset + end)
    if kind == "FuncCall":
        level = 0
        opened = False
        for _, token_end, name in tokens[index:]:
            if name == "ASCII_40":
                level += 1
                opened = True
            elif name == "ASCII_41":
                level -= 1
                if opened and level == 0:
                    return SourceSpan(offset + start, offset + token_end)
        raise ValueError("调用括号未闭合")
    if kind == "A_Const" and tokens[index][2] == "ASCII_45":
        end = tokens[index + 1][1]
    return SourceSpan(offset + start, offset + end)


def _raw_entries(value: JsonValue, tokens: tuple[tuple[int, int, str], ...], offset: int,
                 path: str) -> tuple[tuple[str, SourceSpan, str], ...]:
    """参数为闭域 raw 表达式、token、偏移及 raw 路径；返回逐节点精确区间；异常形态拒绝。"""
    node = record(value)
    kind = next(iter(node))
    fields = record(node[kind])
    span = _span(value, tokens, offset)
    entries = [(kind, span, path + "." + kind)]
    base = path + "." + kind
    if kind == "FuncCall":
        name_tokens = tuple(t for t in tokens if span.start <= offset + t[0] < span.end)
        for index, _ in enumerate(_names(fields["funcname"])):
            token = name_tokens[index * 2]
            entries.append(("String", SourceSpan(offset + token[0], offset + token[1]), base + f".funcname[{index}].String"))
        for index, child in enumerate(array(fields.get("args"))):
            entries.extend(_raw_entries(child, tokens, offset, base + f".args[{index}]"))
    elif kind == "TypeCast":
        entries.extend(_raw_entries(fields["arg"], tokens, offset, base + ".arg"))
        typename = record(fields["typeName"])
        type_start = typename["location"]
        _require(type(type_start) is int, "类型位置")
        type_span = SourceSpan(offset + int(str(type_start)), span.end)
        entries.append(("TypeName", type_span, base + ".typeName"))
        # bigint 等关键字由 PG 展开为两个 String；共享真实类型 token 区间。
        for index, _ in enumerate(_names(typename["names"])):
            entries.append(("String", type_span, base + f".typeName.names[{index}].String"))
    return tuple(entries)


def _entries(source: bytes, body_span: SourceSpan, *, allow_user_calls: bool = False) -> tuple[tuple[str, SourceSpan, str], ...]:
    """参数为原字节、正文区间和用户名字枚举许可；返回闭域全节点/区间/raw路径；未知 raw 语法拒绝。"""
    body = body_span.extract(source)
    _require(len(body) <= pg._MAX_BYTES, "正文超限")
    select = record(parse_statement(body)["SelectStmt"])
    target = record(record(pg._one(select["targetList"]))["ResTarget"])
    expression = target["val"]
    _raw_expression(expression, allow_user_calls=allow_user_calls)
    tokens = _token_ranges(body)
    span = _span(expression, tokens, body_span.start)
    return (("SelectStmt", body_span, "SelectStmt"),
            ("ResTarget", span, "SelectStmt.targetList[0].ResTarget")) + _raw_entries(
                expression, tokens, body_span.start, "SelectStmt.targetList[0].ResTarget.val")


def source_nodes(source: bytes, body_span: SourceSpan, *, allow_user_calls: bool = False) -> tuple[tuple[str, SourceSpan], ...]:
    """参数为完整原字节、正文区间和用户名字枚举许可；返回独立节点清单（不认证来源）；未知语法或源位置拒绝。"""
    return tuple((kind, span) for kind, span, _ in _entries(source, body_span, allow_user_calls=allow_user_calls))


def _descriptor(oid: int) -> dict[str, JsonValue]:
    """参数为固定系统 OID；返回 PG16.14 完整期望行；非闭域目标抛 KeyError。"""
    name, implementation, result, arguments, leakproof = _ROUTINES[oid]
    return {
        "oid": str(oid), "proname": name, "pronamespace": str(_CATALOG), "proowner": "10",
        "prolang": "12", "prokind": "f", "prosrc": implementation, "prorettype": str(result),
        "proargtypes": [str(v) for v in arguments], "pronargs": len(arguments),
        "proisstrict": True, "proleakproof": leakproof, "provolatile": "i", "proparallel": "s",
        "proretset": False, "prosecdef": False, "proacl": None, "probin": None, "prosqlbody": None,
        "proconfig": None, "proargnames": None, "proallargtypes": None, "proargmodes": None,
        "proargdefaults": None, "pronargdefaults": 0, "provariadic": "0", "prosupport": "-",
        "protrftypes": None, "procost": 1, "prorows": 0,
    }


def bootstrap_predecessors() -> tuple[ObjectPredecessor, ...]:
    """参数无；返回本模块可认证的系统前驱基线；不读取目录、不签发用户对象回执，无预期异常。

    调用方必须显式把这些系统节点纳入冻结图；分析器不会静默补边。
    receipt 是固定版本完整目录基线摘要，只有再通过实库逐字段认证才有效。
    """
    nodes: list[ObjectPredecessor] = []
    for oid in sorted(_ROUTINES):
        name, _, _, arguments, _ = _ROUTINES[oid]
        signature = "pg_catalog." + name + "(" + ",".join("pg_catalog." + pg._TYPE_NAMES[t] for t in arguments) + ")"
        digest = sha256(json.dumps(_descriptor(oid), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        nodes.append(ObjectPredecessor(_PROC, oid, 0, signature, digest, True))
    return tuple(nodes)


def predecessor_digest(predecessors: tuple[ObjectPredecessor, ...]) -> str:
    """参数为有序冻结前驱；返回规范摘要；只摘要不认证，无预期异常。"""
    rows = [(p.class_oid, p.object_oid, p.sub_id, p.identity, p.receipt_sha256, p.installed) for p in predecessors]
    return sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def _user_environment(request: BodyInput) -> BodyInput:
    """参数为带系统前驱的请求；返回供冻结桥检查的空用户前驱环境；伪造/图外/用户前驱拒绝。

    先精确认证固定系统基线及图摘要，再消去系统节点；冻结桥的用户前驱拒绝不被放宽。
    不把 installed 或摘要当作用户来源证明；实库系统基线由下一步 _routine 再验。
    """
    trusted = bootstrap_predecessors()
    _require(all(p in trusted for p in request.predecessors), "图内用户 callee 来源不可信或系统 receipt 伪造")
    _require(request.environment.predecessor_sha256 == predecessor_digest(request.predecessors), "前驱图摘要漂移")
    return replace(request, predecessors=(), environment=replace(request.environment, predecessor_sha256=_EMPTY_GRAPH))


def _routine(connection: PGConnection, oid: int, predecessors: TrustedPredecessors | None = None,
             consumer: str = "") -> tuple[int, tuple[int, ...]]:
    """参数为连接、实际 OID、可选来源能力和消费者步骤；返回认证后的返回/参数类型；非基线对象、默认/变参/多态或权限漂移拒绝。"""
    if oid not in _ROUTINES and predecessors is not None:
        registered = pg.authenticated_object(connection, predecessors, consumer, (_PROC, oid, 0))
        fields = record(json.loads(registered.image))
        _require(fields["prolang"] == "14" and fields["prokind"] == "f"
            and fields["proretset"] is False and fields["provariadic"] == "0"
            and fields["pronargdefaults"] == 0 and fields["proallargtypes"] is None
            and fields["proargmodes"] is None and fields["prosupport"] == "-"
            and fields["protrftypes"] is None, "callee 默认/变参/集合/多态/支持回调未证")
        result = int(str(fields["prorettype"]))
        arguments = tuple(int(str(v)) for v in array(fields["proargtypes"]))
        _require(result in _TYPES and all(v in _TYPES for v in arguments), "callee 非闭域类型")
        _require(pg._row(connection, f"SELECT has_function_privilege(current_user,{oid},'EXECUTE')::text") == ("true",), "callee EXECUTE 权限不足")
        return result, arguments
    _require(oid in _ROUTINES, "绑定到图外或未认证函数（含默认参数/VARIADIC/多态）")
    _, _, result, arguments, _ = _ROUTINES[oid]
    expected = _descriptor(oid)
    actual = record(json.loads(pg._row(connection, f"SELECT to_jsonb(p)::text FROM pg_proc p WHERE oid={oid}")[0]))
    _require(actual == expected, "callee 完整目录/owner/ACL/默认参数/VARIADIC/多态漂移")
    _require(pg._row(connection, f"SELECT has_function_privilege(current_user,{oid},'EXECUTE')::text") == ("true",), "callee EXECUTE 权限不足")
    if oid in _CASTS:
        source = _CAST_SOURCES[oid]
        cast = pg._row(connection, f"SELECT castsource::text,casttarget::text,castfunc::text,castcontext::text,castmethod::text FROM pg_cast WHERE castsource={source} AND casttarget=20")
        _require(cast == (str(source), "20", str(oid), "i", "f"), "隐式转换目录漂移")
    return result, arguments


def _typed(connection: PGConnection, value: JsonValue, request: BodyInput, calls: list[int], depth: int = 0,
           predecessors: TrustedPredecessors | None = None, consumer: str = "") -> int:
    """参数为连接、完整表达式、请求、调用序列、深度、可选能力和消费者；返回类型；未知转换、字段或参数描述拒绝。"""
    _require(depth < _MAX_DEPTH, "分析树超深")
    node = record(value)
    if node["tag"] != "FUNCEXPR":
        return pg._source_type(value, request)
    fields = pg._fields(value, "FUNCEXPR")
    oid = fields["funcid"]
    _require(type(oid) is int, "callee OID 类型")
    result, arguments = _routine(connection, int(str(oid)), predecessors, consumer)
    _require((predecessors is not None and oid not in _ROUTINES) or any(p.class_oid == _PROC and p.object_oid == oid and p.sub_id == 0 for p in request.predecessors),
             "实际 callee/转换函数不在冻结图内前驱")
    _require(fields["funcresulttype"] == result and fields["funcretset"] is False
             and fields["funcvariadic"] is False and fields["funcformat"] in _FORMATS
             and fields["funccollid"] == fields["inputcollid"] == 0, "调用全字段未证")
    _require(fields["funcformat"] == 0 or oid in _CASTS, "非转换函数不能伪装转换链")
    actual = tuple(_typed(connection, child, request, calls, depth + 1, predecessors, consumer) for child in array(fields["args"]))
    _require(actual == arguments, "分析后参数签名不符；默认参数/VARIADIC/多态拒绝")
    calls.append(int(str(oid)))
    return result


def _authenticate_raw_calls(connection: PGConnection, value: JsonValue,
                            predecessors: TrustedPredecessors, consumer: str) -> None:
    """参数为连接、已准入源表达式、能力和步骤；返回无；逐个候选在 CREATE 前认证，未登记重载拒绝。"""
    node = record(value)
    if "TypeCast" in node:
        _authenticate_raw_calls(connection, record(node["TypeCast"])["arg"], predecessors, consumer)
    elif "FuncCall" in node:
        fields = record(node["FuncCall"])
        names = _names(fields["funcname"])
        if len(names) == 2 and names[0] != "pg_catalog":
            rows = array(json.loads(pg._row(connection, sql.SQL(
                "SELECT coalesce(jsonb_agg(p.oid),'[]')::text FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname={} AND p.proname={}").format(
                sql.Literal(names[0]), sql.Literal(names[1])).as_string(connection))[0]))
            _require(bool(rows), "callee 不存在")
            for oid in rows:
                _routine(connection, int(str(oid)), predecessors, consumer)
        for child in array(fields.get("args")):
            _authenticate_raw_calls(connection, child, predecessors, consumer)


def _bind(raw: JsonValue, analyzed: JsonValue, path: str, raw_path: str, paths: dict[str, str],
          user_names: dict[int, tuple[str, ...]] | None = None) -> None:
    """参数为 raw/分析表达式、路径输出及已认证用户 OID 名字表；返回无；源位置、调用名、参数或显式/隐式转换不匹配拒绝。"""
    node = record(raw)
    kind = next(iter(node))
    fields = record(node[kind])
    bound = record(analyzed)
    target = record(bound["fields"])
    # PG 插入的隐式转换不消耗 raw 节点，必须保留到相同源表达式的路径。
    if bound["tag"] == "FUNCEXPR" and target["funcformat"] == 2:
        _require(target["location"] == -1, "隐式转换位置")
        _bind(raw, pg._one(target["args"]), path + ".fields.args[0]", raw_path, paths, user_names)
        return
    _require(target["location"] == fields["location"], "源位置绑定不符")
    base = raw_path + "." + kind
    paths[base] = path
    if kind == "FuncCall":
        _require(bound["tag"] == "FUNCEXPR" and target["funcformat"] == 0, "原调用不是普通 FuncExpr")
        oid = int(str(target["funcid"]))
        if user_names is not None and oid in user_names:
            _require(user_names[oid] == _names(fields["funcname"]), "源调用名与登记目标不符")
        else:
            _require(oid in _ROUTINES and _ROUTINES[oid][0] == _names(fields["funcname"])[-1], "源调用名与目录目标不符")
        for index, _ in enumerate(_names(fields["funcname"])):
            paths[base + f".funcname[{index}].String"] = path + ".fields.funcid"
        raw_args, bound_args = array(fields.get("args")), array(target["args"])
        _require(len(raw_args) == len(bound_args), "默认参数或变参展开明确拒绝")
        for index, (left, right) in enumerate(zip(raw_args, bound_args, strict=True)):
            _bind(left, right, path + f".fields.args[{index}]", base + f".args[{index}]", paths, user_names)
    elif kind == "TypeCast":
        _require(bound["tag"] == "FUNCEXPR" and target["funcformat"] == 1 and target["funcresulttype"] == 20, "显式转换类别未证")
        _bind(fields["arg"], pg._one(target["args"]), path + ".fields.args[0]", base + ".arg", paths, user_names)
        paths[base + ".typeName"] = path + ".fields.funcresulttype"
        for index, _ in enumerate(_names(record(fields["typeName"])["names"])):
            paths[base + f".typeName.names[{index}].String"] = path + ".fields.funcresulttype"
    elif kind == "ParamRef":
        _require(bound["tag"] == "PARAM" and target["paramid"] == fields["number"], "参数源绑定")
    else:
        _require(bound["tag"] == "CONST", "常量源绑定")
        datum = record(target["constvalue"])
        raw_bytes = array(datum["bytes"])
        _require(all(type(v) is int for v in raw_bytes), "常量 Datum 字节")
        integer = int.from_bytes(bytes(int(str(v)) & 255 for v in raw_bytes[:4]), "little", signed=True)
        _require(integer == record(fields["ival"])["ival"], "常量源值与 Datum 不符")


def _refused(request: BodyInput, reason: str) -> BodyAnalysisResult:
    """参数为请求与原因；返回冻结契约拒绝；无预期异常。"""
    return BodyAnalysisResult(False, "0A000", RejectionCode.CALLSITE, reason,
        tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes), (),
        ReturnConversionEvidence("call-binding", False, reason, (), ()))


def analyze_sql_body(connection: PGConnection, request: BodyInput, *,
                     predecessors: TrustedPredecessors | None = None, consumer: str = "") -> BodyAnalysisResult:
    """参数为独占同根连接、冻结请求、可选来源能力及消费者步骤；返回闭域调用证明或拒绝；PG 原码与环境漂移抛异常。

    原 CREATE 的 validator 分析裁定重载，无第二套 PG 算法；不执行正文。
    仅返回同型非 collatable 标量，返回隐式赋值转换尚未扩展。自报用户前驱拒绝，
    系统 pinned 目标按固定基线认证；用户目标只消费真实来源能力。任何路径退出均回滚自有 CREATE。
    """
    request.validate()
    try:
        _require(request.environment.search_path == _PATH, "错误 search_path；要求 pg_catalog,pg_temp")
        environment_request = _user_environment(request)
        if predecessors is not None:
            pg.trusted_registry(connection, predecessors)
            _require(bool(consumer), "可信前驱缺消费者步骤")
        _require(not request.abi.returns_set and not request.abi.table_columns and not request.abi.polymorphic, "集合/多态 ABI 未证")
        for identity in request.abi.parameter_types + (request.abi.result,):
            _require(identity.oid in _TYPES, "用户/复合/其它类型或 collation 未证")
            pg._sql_type(identity)
        pg._raw_header(request)
        raw = _selection(request, allow_user_calls=predecessors is not None)
        _require(source_nodes(request.source, request.body_span, allow_user_calls=predecessors is not None) == request.expected_nodes, "源节点清单缺失/伪造/乱序")
    except ValueError as error:
        return _refused(request, str(error))
    if predecessors is not None:
        try:
            _authenticate_raw_calls(connection, raw, predecessors, consumer)
        except ValueError as error:
            return _refused(request, str(error))
    registry = pg.trusted_registry(connection, predecessors) if predecessors is not None else None
    pg._environment(connection, environment_request, predecessors)
    # 所有允许的分析期函数及隐式转换提前验真，避免当前目录自举信任。
    for predecessor in request.predecessors:
        _routine(connection, predecessor.object_oid)
    before = pg._snapshot(connection)
    token = "q60_calls_" + uuid4().hex
    connection.execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(token)))
    try:
        captured = pg._capture(connection, request.source.decode())
        parsed, rewritten = pg.checked_complete_trees(captured, request, request.source.decode())
        tree = pg.parse_complete_tree(parsed[1])
        rewrite = pg._one(pg.parse_complete_tree(rewritten[1]))
        expression = pg._expression(pg._query(tree, 1))
        pg._query(rewrite, 1)
        _require(pg._normalized(tree) == pg._normalized(rewrite), "一般重写未证")
        calls: list[int] = []
        actual_type = _typed(connection, expression, request, calls, predecessors=predecessors, consumer=consumer)
        _require(bool(calls), "正文没有调用")
        _require(actual_type == request.abi.result.oid, "返回赋值转换未证；仅支持同型返回")
        paths = {"SelectStmt": "", "SelectStmt.targetList[0].ResTarget": "fields.targetList[0]"}
        user_names: dict[int, tuple[str, ...]] = {}
        if predecessors is not None:
            for oid in calls:
                if oid not in _ROUTINES:
                    registered = pg.authenticated_object(connection, predecessors, consumer, (_PROC, oid, 0))
                    fields = record(json.loads(registered.image))
                    namespace = pg._row(connection, f"SELECT nspname FROM pg_namespace WHERE oid={int(str(fields['pronamespace']))}")[0]
                    user_names[oid] = (namespace, str(fields["proname"]))
        _bind(raw, expression, "fields.targetList[0].fields.expr", "SelectStmt.targetList[0].ResTarget.val", paths, user_names)
        function_oid = pg._created(connection, request, before)
        evidence = tuple(TreeEvidence(stage, captured.backend_pid, captured.transaction_id,
            captured.statement_sha256, function_oid, request.source_sha256, trees)
            for stage, trees in ((EvidenceStage.PARSE, parsed), (EvidenceStage.REWRITE, rewritten)))
        entries = _entries(request.source, request.body_span, allow_user_calls=predecessors is not None)
        _require(set(paths) == {raw_path for _, _, raw_path in entries}, "源节点覆盖未闭合")
        coverage = tuple(NodeCoverage(kind, span,
            ("parse.trees[1]" + ("." + paths[raw_path] if paths[raw_path] else ""),
             "rewrite.trees[1][0]" + ("." + paths[raw_path] if paths[raw_path] else "")), None)
             for kind, span, raw_path in entries)
        return BodyAnalysisResult(True, "00000", None, "PG 唯一绑定/系统基线/同型返回闭合；未接入分派", coverage, evidence,
            ReturnConversionEvidence("same-type-call", True,
                "原 validator Query 的结果与 ABI 同型、typmod=-1、collation=0；没有返回转换", (), evidence))
    except ValueError as error:
        return _refused(request, str(error))
    finally:
        if registry is not None:
            registry.invalidate_subtransaction()
        connection.execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(token)))
        connection.execute(sql.SQL("RELEASE SAVEPOINT {}").format(sql.Identifier(token)))
        _require(pg._snapshot(connection) == before, "回滚后十六目录差量非零")
        pg._environment(connection, environment_request, predecessors)
