"""PG16.14 无扩展闭域语义复核：位置参数、内置标量/数组及显式 JSONB 字面量。

消费冻结桥的同步诊断接口；不改变安装分派。只对无关系、无调用（含内置输入已认证的 JSONB 显式字面量转换）的单目标 SELECT
给出完整局部证明。其它源节点、返回类别、前驱及环境均显式拒绝。目录权威限于
受信 PG16.14 bootstrap 内置对象，不以调用方提交的用户对象 receipt 自行背书。
"""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import NoReturn
from uuid import uuid4

from pglast import scan
from pglast.parser import parse_sql_json
from psycopg import sql
from psycopg.pq import TransactionStatus

from dayu.investment.domain.evidence import JsonValue
from utils.q60_provenance_registry import ProvenanceRegistry
from utils.q60_body_contract import (
    TrustedPredecessors, TrustedObject,
    BodyAnalysisResult, BodyInput, EvidenceStage, NodeCoverage, RejectionCode,
    ReturnConversionEvidence, SourceSpan, TreeEvidence, TypeIdentity,
)
from utils.q60_body_pg_analysis import PGConnection, StatementCapture, capture_statement
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_pg_node_tree import parse_node_tree

_MAX_BYTES = 1_048_576
_MAX_DEPTH = 64
_MAX_TOKENS = 250_000
_INT4_MIN = -(1 << 31)
_INT4_MAX = (1 << 31) - 1
_INT8_OID = 20
_INT4_OID = 23
_CAST_OID = 481
_PROC_CLASS = 1255
_NAMESPACE_CLASS = 2615
_BOOTSTRAP_OWNER = 10
_TYPE_NAMES = {16: "bool", 20: "int8", 21: "int2", 23: "int4",
               3802: "jsonb", 1000: "_bool", 1005: "_int2", 1007: "_int4", 1016: "_int8"}
_ARRAY_ELEMENTS = {1000: 16, 1005: 21, 1007: 23, 1016: 20}
# nodeToString 的 outToken 用反斜杠转义空白和分隔符，不能按空白直接切词。
_TOKEN = re.compile(r'(?:\\.|[^\s{}()])+|[{}()]', re.DOTALL)
_INTEGER = re.compile(r'-?(?:0|[1-9][0-9]*)\Z')
_IDENT = re.compile(r'[a-z_][a-z_0-9]*\Z')
_CATALOGS = ("pg_namespace", "pg_proc", "pg_class", "pg_attribute", "pg_type", "pg_depend",
             "pg_shdepend", "pg_roles", "pg_auth_members", "pg_policy", "pg_rewrite",
             "pg_constraint", "pg_extension", "pg_default_acl", "pg_event_trigger", "pg_language")
_QUERY_FALSE = ("hasAggs hasWindowFuncs hasTargetSRFs hasSubLinks hasDistinctOn hasRecursive "
                "hasModifyingCTE hasForUpdate hasRowSecurity isReturn mergeUseOuterJoin groupDistinct").split()
_QUERY_NULL = ("cteList mergeActionList onConflict returningList groupClause groupingSets havingQual "
               "windowClause distinctClause sortClause limitOffset limitCount rowMarks setOperations "
               "constraintDeps withCheckOptions").split()
_QUERY_ZERO = ("querySource override limitOption").split()
_QUERY_FIELDS = frozenset(_QUERY_FALSE + _QUERY_NULL + _QUERY_ZERO +
    "commandType canSetTag utilityStmt resultRelation rtable rteperminfos jointree targetList stmt_location stmt_len".split())
# 字段集合来自固定版本 outfuncs；上下文语义在 _query/_bridge/_utility 逐字段裁定。
_SCHEMAS: dict[str, str] = {
    "QUERY": " ".join(sorted(_QUERY_FIELDS)),
    "CREATEFUNCTIONSTMT": "is_procedure replace funcname parameters returnType options sql_body",
    "FUNCTIONPARAMETER": "name argType mode defexpr",
    "TYPENAME": "names typeOid setof pct_type typmods typemod arrayBounds location",
    "DEFELEM": "defnamespace defname arg defaction location",
    "VARIABLESETSTMT": "kind name args is_local",
    "A_CONST": "val location",
    "PREPARESTMT": "name argtypes query",
    "INSERTSTMT": "relation cols selectStmt onConflictClause returningList withClause override",
    "RANGEVAR": "catalogname schemaname relname inh relpersistence alias location",
    "SELECTSTMT": "distinctClause intoClause targetList fromClause whereClause groupClause groupDistinct havingClause windowClause valuesLists sortClause limitOffset limitCount limitOption lockingClause withClause op all larg rarg",
    "RESTARGET": "name indirection val location",
    "PARAMREF": "number location",
    "TYPECAST": "arg typeName location",
    "A_ARRAYEXPR": "elements location",
    "FROMEXPR": "fromlist quals",
    "TARGETENTRY": "expr resno resname ressortgroupref resorigtbl resorigcol resjunk",
    "PARAM": "paramkind paramid paramtype paramtypmod paramcollid location",
    "FUNCEXPR": "funcid funcresulttype funcretset funcvariadic funcformat funccollid inputcollid args location",
    "ARRAYEXPR": "array_typeid array_collid element_typeid elements multidims location",
    "ARRAYCOERCEEXPR": "arg elemexpr resulttype resulttypmod resultcollid coerceformat location",
    "RANGETBLREF": "rtindex",
    "ALIAS": "aliasname colnames",
    "RTEPERMISSIONINFO": "relid inh requiredPerms checkAsUser selectedCols insertedCols updatedCols",
}
_EXPR_TAGS = frozenset(("CONST", "VAR", "CASETESTEXPR"))
_LOCATION_FIELDS = frozenset(("location", "stmt_location", "stmt_len"))


_BOOLEAN_FIELDS = frozenset(_QUERY_FALSE + "canSetTag is_procedure replace setof pct_type is_local inh lateral inFromCl security_barrier resjunk all funcretset funcvariadic multidims".split())
_INTEGER_FIELDS = frozenset(_QUERY_ZERO + "commandType resultRelation stmt_location stmt_len typeOid typemod location mode defaction kind number paramkind paramid paramtype paramtypmod paramcollid rtekind relid rellockmode perminfoindex rtindex requiredPerms checkAsUser resno ressortgroupref resorigtbl resorigcol funcid funcresulttype funcformat funccollid inputcollid array_typeid array_collid element_typeid resulttype resulttypmod resultcollid coerceformat".split())


def _field_types(fields: dict[str, JsonValue]) -> None:
    """参数为完整字段；返回无；布尔/整数混淆、越界值或非原生词法抛 ValueError。"""
    for name, value in fields.items():
        if name in _BOOLEAN_FIELDS:
            _require(type(value) is bool, "字段必须为 boolean: " + name)
        elif name in _INTEGER_FIELDS:
            _require(type(value) is int and -(1 << 31) <= value < (1 << 32), "字段必须为 int32/OID: " + name)


def _deny(reason: str) -> NoReturn:
    """参数为具体拒绝原因；无返回；始终抛 ValueError，供上层保留默认拒绝。"""
    raise ValueError("Q60_I0_2: " + reason)


def _require(condition: bool, reason: str) -> None:
    """参数为必须成立的断言及原因；返回无；不成立抛 ValueError。"""
    if not condition:
        _deny(reason)


@dataclass
class _Reader:
    """有界树游标；未知字段不容忍，重复字段不会被字典覆盖。"""

    tokens: tuple[str, ...]
    position: int = 0

    def take(self) -> str:
        """参数无；返回下一 token；截断抛 ValueError。"""
        _require(self.position < len(self.tokens), "树截断")
        token = self.tokens[self.position]
        self.position += 1
        return token

    def peek(self) -> str:
        """参数无；返回未消费 token；截断抛 ValueError。"""
        _require(self.position < len(self.tokens), "树截断")
        return self.tokens[self.position]

    def value(self, depth: int = 0) -> JsonValue:
        """参数为深度；返回完整结构值；超深、非法字段/分隔符抛 ValueError。"""
        _require(depth <= _MAX_DEPTH, "树超深")
        token = self.take()
        if token == "{":
            tag = self.take()
            fields: dict[str, JsonValue] = {}
            start = self.position - 2
            while self.peek() != "}":
                label = self.take()
                _require(label.startswith(":"), "缺字段标签")
                name = label[1:]
                _require(name not in fields, "重复字段 " + name)
                value = self.value(depth + 1)
                if tag == "CONST" and name == "constvalue" and type(value) is int:
                    value = {"length": value, "bytes": self.value(depth + 1)}
                fields[name] = value
            self.take()
            _field_types(fields)
            node: dict[str, JsonValue] = {"tag": tag, "fields": fields}
            if tag in _EXPR_TAGS:
                # 复用已有逐字段/Datum 严格解析器；不能因为见过标签就接纳表达式。
                parse_node_tree(" ".join(self.tokens[start:self.position]))
            elif tag == "RANGETBLENTRY":
                _require(fields.get("rtekind") in (0, 1), "未证 RTE 种类")
                common = "alias eref rtekind relid relkind rellockmode perminfoindex lateral inh inFromCl securityQuals".split()
                variant = "tablesample" if fields.get("rtekind") == 0 else "subquery security_barrier"
                _require(set(fields) == set(common + variant.split()), "未知 RTE 字段或种类")
            else:
                _require(tag in _SCHEMAS and set(fields) == set(_SCHEMAS[tag].split()), "未知节点/字段 " + tag)
            return node
        if token in ("(", "["):
            closer = ")" if token == "(" else "]"
            values: list[JsonValue] = []
            while self.peek() != closer:
                values.append(self.value(depth + 1))
            self.take()
            return values
        _require(token not in ("}", ")", "]") and not token.startswith(":"), "非法值")
        if token == "<>":
            return None
        if token in ("true", "false"):
            return token == "true"
        if _INTEGER.fullmatch(token):
            value = int(token)
            _require(-(1 << 63) <= value < (1 << 64), "整数越界")
            return value
        if token.startswith('"'):
            _require(token.endswith('"'), "引号截断")
            token = token[1:-1]
        return re.sub(r"\\(.)", r"\1", token, flags=re.DOTALL)


def parse_complete_tree(raw: str) -> JsonValue:
    """参数为完整 PG16.14 树；返回不丢字段的结构；未知形态、尾随、截断、超限抛 ValueError。

    此入口只完成结构和字段集合；签发结果还必须通过各上下文逐字段语义裁定。
    native binding 树必须在 debug_pretty_print=off 下收取；不猜测修复 pretty 截断的 Datum。
    """
    _require(bool(raw) and len(raw.encode()) <= _MAX_BYTES and "\x00" not in raw, "树大小/NUL")
    tokens_list: list[str] = []
    position = 0
    for match in _TOKEN.finditer(raw):
        _require(not raw[position:match.start()].strip(), "非法词法间隙")
        tokens_list.append(match.group())
        position = match.end()
    _require(not raw[position:].strip(), "非法尾随词法")
    tokens = tuple(tokens_list)
    _require(len(tokens) <= _MAX_TOKENS, "token 超限")
    reader = _Reader(tokens)
    value = reader.value()
    _require(reader.position == len(tokens), "尾随树或垃圾")
    return value


_FORMAT_WIDTH = 78
_QUERY_ORDER = "commandType querySource canSetTag utilityStmt resultRelation hasAggs hasWindowFuncs hasTargetSRFs hasSubLinks hasDistinctOn hasRecursive hasModifyingCTE hasForUpdate hasRowSecurity isReturn cteList rtable rteperminfos jointree mergeActionList mergeUseOuterJoin targetList override onConflict returningList groupClause groupDistinct groupingSets havingQual windowClause distinctClause sortClause limitOffset limitCount limitOption rowMarks setOperations constraintDeps withCheckOptions stmt_location stmt_len".split()
_RAW_TAGS = {name: name.upper() for name in ("CreateFunctionStmt", "FunctionParameter", "TypeName", "DefElem", "VariableSetStmt", "PrepareStmt", "InsertStmt", "RangeVar", "SelectStmt", "ResTarget", "ParamRef", "A_ArrayExpr", "TypeCast")}
_RAW_DEFAULTS: dict[str, JsonValue] = {"typeOid": 0, "typemod": -1, "location": -1, "mode": 100, "defaction": 0, "kind": 0, "limitOption": 0, "op": 0, "override": 0, "inh": True}
_RAW_FALSE = frozenset("is_procedure replace setof pct_type is_local groupDistinct all".split())
_RAW_EMBEDDED = {"returnType": "TypeName", "argType": "TypeName", "typeName": "TypeName", "relation": "RangeVar"}
_RAW_ENUMS = {"FUNC_PARAM_DEFAULT": 100, "DEFELEM_UNSPEC": 0, "VAR_SET_VALUE": 0,
    "LIMIT_OPTION_DEFAULT": 0, "SETOP_NONE": 0, "OVERRIDING_NOT_SET": 0}


def _out_token(value: str) -> str:
    """参数为已准入字符串；返回 PG16 outToken 的逐字节转义；无预期异常。"""
    if not value:
        return '\"\"'
    prefix = "\\" if value[0] in '<"0123456789' or (len(value)>1 and value[0] in "+-" and value[1] in ".0123456789") else ""
    return prefix + "".join(("\\" if c in " \n\t(){}\\" else "") + c for c in value)


def _format_dump(raw: str) -> str:
    """参数为受限 nodeToString 模型；返回固定16.14 format_node_dump 字节输出；无预期异常。

    必须正向逐字节匹配，不猜测恢复损坏的 pretty Datum，也不把行首数字拼接成新值。
    """
    data = raw.encode()
    position = 0
    lines: list[bytes] = []
    while len(data) - position > _FORMAT_WIDTH:
        end = position + _FORMAT_WIDTH
        if data[end] == ord(" "):
            lines.append(data[position:end])
            position = end + 1
        else:
            last_space = data.rfind(b" ", position + 1, end)
            if last_space >= 0:
                lines.append(data[position:last_space])
                position = last_space + 1
            else:
                lines.append(data[position:end])
                position = end
    if position < len(data):
        lines.append(data[position:])
    return b"".join(line + b"\n" for line in lines).decode()


def _raw_dump(value: JsonValue, quoted: bool = False) -> str:
    """参数为 PG16 raw AST 值及 String 标志；返回封闭字段的 nodeToString 模型；未知节点/字段拒绝。"""
    if value is None:
        return "<>"
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        token = _out_token(value)
        return '"' + (token if value else "") + '"' if quoted else token
    if isinstance(value, list):
        return "(" + " ".join(_raw_dump(child) for child in value) + ")" if value else "<>"
    node = record(value)
    _require(len(node) == 1, "raw AST 模型封装")
    kind = next(iter(node))
    fields = record(node[kind])
    if kind == "String":
        _require(set(fields) == {"sval"}, "String 模型字段")
        return _raw_dump(fields["sval"], True)
    if kind in ("Integer", "Boolean"):
        _require(set(fields) == {"ival" if kind == "Integer" else "boolval"}, "标量模型字段")
        return _raw_dump(fields["ival" if kind == "Integer" else "boolval"])
    if kind == "List":
        _require(set(fields) == {"items"}, "List 模型字段")
        return _raw_dump(fields["items"])
    if kind == "A_Const":
        _require(set(fields) in ({"sval", "location"}, {"ival", "location"}), "raw 常量模型")
        key = "sval" if "sval" in fields else "ival"
        item = record(fields[key])[key]
        return "{A_CONST :val " + _raw_dump(item, key == "sval") + " :location " + str(fields["location"]) + "}"
    _require(kind in _RAW_TAGS, "未知 raw AST 模型 " + kind)
    schema = _SCHEMAS[_RAW_TAGS[kind]].split()
    _require(not set(fields) - set(schema), "未知 raw AST 模型字段")
    parts: list[str] = []
    for name in schema:
        child: JsonValue = fields.get(name, False if name in _RAW_FALSE else _RAW_DEFAULTS.get(name))
        if name in _RAW_EMBEDDED and child is not None:
            embedded: dict[str, JsonValue] = {_RAW_EMBEDDED[name]: child}
            child = embedded
        if name in ("mode", "defaction", "kind", "limitOption", "op", "override") and isinstance(child, str):
            _require(child in _RAW_ENUMS, "未知 raw AST 枚举")
            child = _RAW_ENUMS[child]
        parts.append(":" + name + " " + _raw_dump(child))
    return "{" + _RAW_TAGS[kind] + " " + " ".join(parts) + "}"


def _utility_dump(statement: str) -> str:
    """参数为唯一可信 CREATE/PREPARE；返回全部 utility Query 字段的原始模型；未知 raw 节点拒绝。"""
    document = record(json.loads(parse_sql_json(statement)))
    raw = record(_one(document["stmts"]))
    fields: dict[str, JsonValue] = {name: None for name in _QUERY_ORDER}
    fields.update({name: False for name in _QUERY_FALSE})
    fields.update({name: 0 for name in _QUERY_ZERO})
    fields.update({"commandType": 6, "canSetTag": True, "resultRelation": 0,
        "stmt_location": raw.get("stmt_location", 0), "stmt_len": raw.get("stmt_len", 0)})
    return "{QUERY " + " ".join(":" + name + " " + (_raw_dump(raw["stmt"]) if name == "utilityStmt" else _raw_dump(fields[name])) for name in _QUERY_ORDER) + "}"


def _capture(connection: PGConnection, statement: str) -> StatementCapture:
    """参数为独占根连接和可信命令；返回冻结桥回执；禁用有损 pretty 并精确恢复 GUC，PG 错误传播。"""
    saved = _row(connection, "SHOW debug_pretty_print")[0]
    connection.execute("SET LOCAL debug_pretty_print=off")
    try:
        return capture_statement(connection, statement)
    finally:
        connection.execute(sql.SQL("SET LOCAL debug_pretty_print={}").format(sql.Literal(saved)))


def checked_complete_trees(capture: StatementCapture, request: BodyInput, statement: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """参数为冻结桥同步回执、原请求和命令；返回两对完整原/重写树；身份/数量/字段错误拒绝。

    消费同一冻结 capture 接口，使用新模块的完整 outToken/字段解析。utility 的原始
    AST 模型逐字段正向序列化、套用固定版本格式器后与两条原诊断逐字节比对，保留实际
    诊断作证据，不把有损 pretty 字节猜测复原为新树。
    """
    _require((capture.backend_pid, capture.transaction_id, capture.statement_sha256) ==
        (request.environment.backend_pid, request.environment.transaction_id, sha256(statement.encode()).hexdigest()), "回执身份/命令摘要漂移")
    _require(tuple(n.message for n in capture.notices) == ("parse tree:", "rewritten parse tree:") * 2, "缺树/多树/乱序")
    parsed: list[str] = []
    rewritten: list[str] = []
    model = _utility_dump(statement)
    for index, notice in enumerate(capture.notices):
        _require(notice.state == "00000", "非成功诊断")
        if index < 2:
            expected = _format_dump(model if index == 0 else "(" + model + ")")
            _require(notice.detail == expected, "utility 全字段正向序列化不符")
        else:
            parse_complete_tree(notice.detail)
        (parsed if notice.message == "parse tree:" else rewritten).append(notice.detail)
    return tuple(parsed), tuple(rewritten)


def _fields(value: JsonValue, tag: str) -> dict[str, JsonValue]:
    """参数为结构值及所需标签；返回完整字段；错误标签或结构抛 ValueError。"""
    node = record(value)
    _require(node.get("tag") == tag, "节点应为 " + tag)
    return record(node["fields"])


def _one(value: JsonValue) -> JsonValue:
    """参数为单元素列表；返回唯一元素；错误数量抛 ValueError。"""
    values = array(value)
    _require(len(values) == 1, "应恰有一个节点")
    return values[0]


def _normalized(value: JsonValue) -> JsonValue:
    """参数为已验结构；返回仅去位置的递归副本；无预期异常。"""
    if isinstance(value, dict):
        return {key: _normalized(child) for key, child in value.items() if key not in _LOCATION_FIELDS}
    if isinstance(value, list):
        return [_normalized(child) for child in value]
    return value


def _query(value: JsonValue, command: int) -> dict[str, JsonValue]:
    """参数为 Query 及命令种类；返回逐字段语义已限界的字段；关系/重写/其它功能抛 ValueError。"""
    fields = _fields(value, "QUERY")
    _require(fields["commandType"] == command and type(fields["commandType"]) is int, "命令种类")
    _require(fields["canSetTag"] is True, "命令标签")
    for name in _QUERY_FALSE:
        _require(fields[name] is False, "不支持 Query 标志 " + name)
    for name in _QUERY_NULL:
        _require(fields[name] is None, "不支持 Query 字段 " + name)
    for name in _QUERY_ZERO:
        _require(type(fields[name]) is int and fields[name] == 0, "不支持 Query 枚举 " + name)
    for name in ("stmt_location", "stmt_len"):
        position = fields[name]
        _require(type(position) is int and position >= -1, "语句位置")
    _require(fields["resultRelation"] == (1 if command == 3 else 0), "目标关系位置")
    if command == 6:
        for name in ("rtable", "rteperminfos", "jointree", "targetList"):
            _require(fields[name] is None, "utility 不应有执行树")
    else:
        _require(fields["utilityStmt"] is None, "正文不能含 utility")
        if command == 1:
            _require(fields["rtable"] is None and fields["rteperminfos"] is None, "一般关系/重写/RLS 未证")
        jointree = _fields(fields["jointree"], "FROMEXPR")
        _require(jointree["quals"] is None, "谓词未证")
        if command == 1:
            _require(jointree["fromlist"] is None, "FROM 未证")
        target = _fields(_one(fields["targetList"]), "TARGETENTRY")
        _require(target["resno"] == 1 and target["resjunk"] is False and isinstance(target["resname"], str), "返回列描述")
        for name in ("ressortgroupref", "resorigtbl", "resorigcol"):
            _require(type(target[name]) is int and target[name] == 0, "返回列来源/排序")
    return fields


def _expression(query: dict[str, JsonValue]) -> JsonValue:
    """参数为已验单列 Query；返回目标表达式；形状不符抛 ValueError。"""
    return _fields(_one(query["targetList"]), "TARGETENTRY")["expr"]


def _type_name(value: JsonValue) -> str:
    """参数为 raw TypeName；返回闭域内规范类型名；域、typmod/多态或数组维度声明抛 ValueError。"""
    fields = _fields(value, "TYPENAME")
    _require(fields["names"] in (["pg_catalog", "int2"], ["pg_catalog", "int4"], ["pg_catalog", "int8"], ["pg_catalog", "bool"], ["pg_catalog", "jsonb"], ["jsonb"]), "参数/返回类型名")
    _require(fields["typeOid"] == 0 and fields["typemod"] == -1 and fields["setof"] is False and fields["pct_type"] is False and fields["typmods"] is None, "复杂类型描述未证")
    bounds = fields["arrayBounds"]
    _require(bounds is None or bounds == [-1], "声明多维数组参数的 raw 等价未证")
    _require(type(fields["location"]) is int, "类型位置")
    names = array(fields["names"])
    return "pg_catalog." + str(names[-1]) + ("[]" if bounds else "")


def _raw_expression(value: JsonValue) -> None:
    """参数为 utility 中的原表达式；返回无；仅参数、整型常量和数组递归，未知字段值抛 ValueError。"""
    node = record(value)
    tag = node["tag"]
    fields = record(node["fields"])
    _require(type(fields.get("location")) is int, "原节点位置")
    if tag == "PARAMREF":
        _require(type(fields["number"]) is int and fields["number"] > 0, "参数序号")
    elif tag == "A_CONST":
        _require(type(fields["val"]) in (int, bool, str), "常量种类")
    elif tag == "TYPECAST":
        _require(_type_name(fields["typeName"]) == "pg_catalog.jsonb", "仅显式 JSONB 常量转换")
        literal = _fields(fields["arg"], "A_CONST")
        _require(isinstance(literal["val"], str) and type(literal["location"]) is int, "JSONB 字面量")
    elif tag == "A_ARRAYEXPR":
        for element in array(fields["elements"]):
            _raw_expression(element)
    else:
        _deny("utility 内的未证表达式")


def _utility(value: JsonValue, request: BodyInput, prepared: str | None = None) -> None:
    """参数为 utility Query、原请求和可选 PREPARE 名；返回无；逐字段不符抛 ValueError。"""
    query = _query(value, 6)
    if prepared is None:
        fields = _fields(query["utilityStmt"], "CREATEFUNCTIONSTMT")
        _require(fields["is_procedure"] is False and fields["replace"] is False and fields["sql_body"] is None, "原函数创建模式")
        _require(fields["funcname"] == [request.abi.schema, request.abi.name], "原函数身份")
        _require(_type_name(fields["returnType"]) == request.abi.result.sql_name, "返回类型 ABI")
        parameters = [] if fields["parameters"] is None else array(fields["parameters"])
        _require(len(parameters) == len(request.abi.parameter_types), "参数数量")
        for parameter, name, identity in zip(parameters, request.abi.parameter_names, request.abi.parameter_types, strict=True):
            part = _fields(parameter, "FUNCTIONPARAMETER")
            _require(part["name"] == (name or None) and part["mode"] == ord("d") and part["defexpr"] is None, "默认/命名/参数模式")
            _require(_type_name(part["argType"]) == identity.sql_name, "参数 ABI")
        for option in array(fields["options"]):
            part = _fields(option, "DEFELEM")
            _require(part["defnamespace"] is None and part["defaction"] == 0 and type(part["location"]) is int, "选项范围")
            name, arg = part["defname"], part["arg"]
            if name == "language":
                _require(arg == "sql", "语言")
            elif name == "as":
                _require(arg == [request.body_span.extract(request.source).decode()], "原文字节")
            elif name == "security":
                _require(arg == int(request.environment.security_definer), "安全属性")
            elif name == "volatility":
                _require(arg in ("immutable", "stable", "volatile"), "函数 volatility")
            elif name == "set":
                setting = _fields(arg, "VARIABLESETSTMT")
                _require(setting["kind"] == 0 and setting["name"] == "search_path" and setting["is_local"] is False, "配置选项")
                values: list[str] = []
                for item in array(setting["args"]):
                    constant = _fields(item, "A_CONST")
                    _require(isinstance(constant["val"], str) and type(constant["location"]) is int, "配置值")
                    values.append(str(constant["val"]))
                _require(", ".join(values) == request.environment.search_path, "配置路径")
            else:
                _deny("尚未证明的 CREATE 选项")
    else:
        fields = _fields(query["utilityStmt"], "PREPARESTMT")
        _require(fields["name"] == prepared, "准备语句身份")
        types = [] if fields["argtypes"] is None else array(fields["argtypes"])
        _require(tuple(_type_name(t) for t in types) == tuple(t.sql_name for t in request.abi.parameter_types), "PREPARE 参数类型")
        insert = _fields(fields["query"], "INSERTSTMT")
        for name in ("cols", "onConflictClause", "returningList", "withClause"):
            _require(insert[name] is None, "辅助 INSERT 越界")
        _require(insert["override"] == 0, "INSERT override")
        relation = _fields(insert["relation"], "RANGEVAR")
        _require(relation["catalogname"] is None and relation["schemaname"] == "pg_temp" and relation["relname"] == prepared and relation["inh"] is True and relation["relpersistence"] == "p" and relation["alias"] is None and type(relation["location"]) is int, "辅助关系身份")
        selection = _fields(insert["selectStmt"], "SELECTSTMT")
        for name, child in selection.items():
            if name == "targetList":
                target = _fields(_one(child), "RESTARGET")
                _require(target["name"] is None and target["indirection"] is None and type(target["location"]) is int, "辅助目标")
                _raw_expression(target["val"])
            elif name in ("groupDistinct", "all"):
                _require(child is False, "辅助 SELECT 标志")
            elif name in ("op", "limitOption"):
                _require(child == 0, "辅助 SELECT 枚举")
            else:
                _require(child is None, "辅助 SELECT 字段 " + name)


def _source_ends(body: bytes) -> dict[int, int]:
    """参数为 UTF8 正文；返回 token/数组起点到半开终点的映射；不平衡括号抛 ValueError。

    pglast.scan 使用字符位置，PG AST 使用字节位置；先建立线性偏移表，避免中文注释漂移。
    """
    text = body.decode()
    offsets = [0]
    for character in text:
        offsets.append(offsets[-1] + len(character.encode()))
    tokens = tuple(token for token in scan(text) if token.name not in ("C_COMMENT", "SQL_COMMENT"))
    ends: dict[int, int] = {}
    stack: list[tuple[int, int | None]] = []
    for index, token in enumerate(tokens):
        start, end = offsets[token.start], offsets[token.end + 1]
        ends[start] = end
        if token.name == "IDENT" and index + 2 < len(tokens) and tokens[index + 1].name == "ASCII_46" and tokens[index + 2].name == "IDENT":
            ends[start] = offsets[tokens[index + 2].end + 1]
        if token.name == "ASCII_45" and index + 1 < len(tokens) and tokens[index + 1].name == "ICONST":
            ends[start] = offsets[tokens[index + 1].end + 1]
        if token.name == "ASCII_91":
            alias = offsets[tokens[index - 1].start] if index and tokens[index - 1].name == "ARRAY" else None
            stack.append((start, alias))
        elif token.name == "ASCII_93":
            _require(bool(stack), "数组右界")
            opening, alias = stack.pop()
            ends[opening] = end
            if alias is not None:
                ends[alias] = end
    _require(not stack, "数组左界未闭合")
    return ends


def _source_expression(value: JsonValue, body: bytes, ends: dict[int, int], offset: int, path: str,
                       nodes: list[tuple[str, SourceSpan, str]]) -> SourceSpan:
    """参数为 AST 表达式、词法终点/偏移及路径；返回精确覆盖区间并积累全节点；未知节点抛 ValueError。"""
    _require(path.count("fields") <= _MAX_DEPTH, "源节点超深")
    wrapper = record(value)
    _require(len(wrapper) == 1, "源节点封装")
    kind = next(iter(wrapper))
    fields = record(wrapper[kind])
    if kind == "TypeCast":
        _require(set(fields) == {"arg", "typeName", "location"}, "JSONB cast 字段")
        argument = record(fields["arg"])
        _require(set(argument) == {"A_Const"}, "仅 JSONB 字面量转换；一般 cast 未证")
        literal = record(argument["A_Const"])
        _require(set(literal) == {"sval", "location"} and isinstance(record(literal["sval"])["sval"], str), "仅 unknown 字面量到 JSONB")
        type_fields = record(fields["typeName"])
        _raw_type(type_fields, TypeIdentity(3802, "pg_catalog.jsonb"))
        literal_start = literal["location"]
        type_start = type_fields["location"]
        _require(type(literal_start) is int and type(type_start) is int and literal_start in ends and type_start in ends, "JSONB 字面量/类型位置")
        if type(literal_start) is not int or type(type_start) is not int:
            _deny("JSONB 位置必须为整数")
        span = SourceSpan(offset + literal_start, offset + ends[type_start])
        raw_type = body[type_start:ends[type_start]]
        _require(re.fullmatch(rb"(?:pg_catalog\.)?jsonb", raw_type, re.IGNORECASE) is not None, "带引号或注释的类型名位置未证")
        nodes.append(("A_Const", SourceSpan(offset + literal_start, offset + ends[literal_start]), path))
        part_start = type_start
        for part in raw_type.split(b"."):
            nodes.append(("String", SourceSpan(offset + part_start, offset + part_start + len(part)), path + ".fields.consttype"))
            part_start += len(part) + 1
        nodes.extend((("TypeName", SourceSpan(offset + type_start, offset + ends[type_start]), path + ".fields.consttype"), ("TypeCast", span, path)))
        return span
    location = fields.get("location")
    _require(type(location) is int, "源节点缺位置")
    start = int(str(location))
    _require(start in ends, "源位置不是 token 边界")
    end = ends[start]
    if kind == "A_Const":
        _require(set(fields) == {"ival", "location"} and type(record(fields["ival"]).get("ival")) is int, "仅整数常量；unknown 未证")
        integer = record(fields["ival"])["ival"]
        _require(type(integer) is int and _INT4_MIN <= integer <= _INT4_MAX, "超出 int4 原常量域")
    elif kind == "ParamRef":
        _require(set(fields) == {"number", "location"} and type(fields["number"]) is int and fields["number"] > 0, "位置参数形态")
    elif kind == "A_ArrayExpr":
        _require(set(fields) == {"elements", "location"}, "数组字段")
        elements = array(fields["elements"])
        _require(bool(elements), "空数组缺元素类型")
        for index, element in enumerate(elements):
            _source_expression(element, body, ends, offset, path + f".fields.elements[{index}]", nodes)
    else:
        _deny("未证明源节点 " + kind)
    span = SourceSpan(offset + start, offset + end)
    nodes.append((kind, span, path))
    return span


def source_nodes(source: bytes, body_span: SourceSpan) -> tuple[tuple[str, SourceSpan, str], ...]:
    """参数为完整原文与正文区间；返回独立重建的全节点/位置/证据路径；未知语法抛 ValueError。"""
    body = body_span.extract(source)
    _require(len(body) <= _MAX_BYTES, "正文超限")
    statement = parse_statement(body)
    _require(set(statement) == {"SelectStmt"}, "未证 SQL 语句 " + ",".join(statement))
    select = record(statement["SelectStmt"])
    _require(not set(select) - {"targetList", "limitOption", "op"} and select.get("limitOption") == "LIMIT_OPTION_DEFAULT" and select.get("op") == "SETOP_NONE", "关系/重写/RLS 或多语句未证")
    _require(len(array(select["targetList"])) == 1, "多列返回描述不在标量闭域")
    target = record(record(_one(select["targetList"]))["ResTarget"])
    _require(set(target) == {"val", "location"}, "目标别名/展开未证")
    nodes: list[tuple[str, SourceSpan, str]] = []
    expression_span = _source_expression(target["val"], body, _source_ends(body), body_span.start, "fields.targetList[0].fields.expr", nodes)
    nodes.append(("ResTarget", expression_span, "fields.targetList[0]"))
    nodes.append(("SelectStmt", body_span, ""))
    return tuple(nodes)


def _check_source_paths(tree: JsonValue, nodes: tuple[tuple[str, SourceSpan, str], ...], body_offset: int) -> None:
    """参数为原分析树、独立源节点路径及偏移；返回无；节点种类或位置映射不符抛 ValueError。"""
    tags = {"SelectStmt": "QUERY", "ResTarget": "TARGETENTRY", "A_Const": "CONST", "ParamRef": "PARAM", "A_ArrayExpr": "ARRAYEXPR", "TypeCast": "CONST"}
    for kind, span, path in nodes:
        value = tree
        for name, index in re.findall(r"([a-zA-Z_]+)|\[([0-9]+)\]", path):
            value = record(value)[name] if name else array(value)[int(index)]
        if kind in ("TypeName", "String"):
            _require(type(value) is int and value == 3802, "源 JSONB 类型映射")
            continue
        fields = _fields(value, tags[kind])
        if kind in ("A_Const", "ParamRef", "A_ArrayExpr"):
            _require(fields["location"] == span.start - body_offset, "源节点位置映射不符")


def _sql_type(identity: TypeIdentity) -> sql.Composed:
    """参数为受支持内置类型身份；返回安全 SQL 类型；OID/名字/typmod/collation 不符抛 ValueError。"""
    _require(identity.oid in _TYPE_NAMES and identity.typmod == -1 and identity.collation_oid == 0, "域/复合/多态/typmod/collation 无扩展路线下不可证")
    name = _TYPE_NAMES[identity.oid]
    expected = "pg_catalog." + (_TYPE_NAMES[_ARRAY_ELEMENTS[identity.oid]] + "[]" if identity.oid in _ARRAY_ELEMENTS else name)
    _require(identity.sql_name == expected, "类型 OID/SQL 名不一致")
    return sql.Composed((sql.Identifier("pg_catalog", _TYPE_NAMES[_ARRAY_ELEMENTS[identity.oid]] if identity.oid in _ARRAY_ELEMENTS else name), sql.SQL("[]" if identity.oid in _ARRAY_ELEMENTS else "")))


def _row(connection: PGConnection, query: str) -> tuple[str, ...]:
    """参数为连接和可信查询；返回唯一文本行；空结果或 NULL 抛 ValueError，PG 错误原样传播。"""
    row = connection.execute(query.encode()).fetchone()
    _require(row is not None and all(isinstance(v, str) for v in row), "目录回执残缺")
    if row is None:
        _deny("目录无行")
    return row


def _snapshot(connection: PGConnection, function_oid: int = 0) -> tuple[str, ...]:
    """参数为根连接和可选排除的自有新函数；返回十六目录逐行 SHA256；PG 错误原样传播。"""
    hashes: list[str] = []
    for name in _CATALOGS:
        predicate = ""
        if function_oid:
            if name == "pg_proc":
                predicate = f" WHERE oid <> {function_oid}"
            elif name == "pg_depend":
                predicate = f" WHERE NOT (classid={_PROC_CLASS} AND objid={function_oid})"
            elif name == "pg_shdepend":
                predicate = f" WHERE NOT (classid={_PROC_CLASS} AND objid={function_oid} AND dbid=(SELECT oid FROM pg_database WHERE datname=current_database()))"
        query = "SELECT encode(sha256(convert_to(coalesce(string_agg(v, E'\\n' ORDER BY v),''),'UTF8')),'hex') FROM (SELECT to_jsonb(t)::text AS v FROM pg_catalog." + name + " t" + predicate + ") s"
        hashes.append(_row(connection, query)[0])
    return tuple(hashes)


def _bootstrap_routines(connection: PGConnection) -> None:
    """参数为根连接；返回无；SQL validator/JSONB 输入/int48 完整 bootstrap 目录行或权限不符拒绝。"""
    descriptors = ((2248, "fmgr_sql_validator", "fmgr_sql_validator", "2278", "26", "s", False),
        (3806, "jsonb_in", "jsonb_in", "3802", "2275", "i", False),
        (481, "int8", "int48", "20", "23", "i", True))
    for oid, name, source, result, argument, volatility, leakproof in descriptors:
        actual = record(json.loads(_row(connection, f"SELECT to_jsonb(p)::text FROM pg_proc p WHERE oid={oid}")[0]))
        expected: dict[str, JsonValue] = {"oid": str(oid), "proname": name, "pronamespace": "11", "proowner": "10", "prolang": "12", "prokind": "f",
            "prosrc": source, "prorettype": result, "proargtypes": [argument], "pronargs": 1,
            "proisstrict": True, "proleakproof": leakproof, "provolatile": volatility, "proparallel": "s",
            "proretset": False, "prosecdef": False, "proacl": None, "probin": None, "prosqlbody": None,
            "proconfig": None, "proargnames": None, "proallargtypes": None, "proargmodes": None,
            "proargdefaults": None, "pronargdefaults": 0, "provariadic": "0", "prosupport": "-",
            "protrftypes": None, "procost": 1, "prorows": 0}
        _require(actual == expected, "bootstrap validator/输入函数/481 完整目录漂移")
        _require(_row(connection, f"SELECT has_function_privilege(current_user,{oid},'EXECUTE')::text") == ("true",), "bootstrap 函数执行权限")
    language = record(json.loads(_row(connection, "SELECT to_jsonb(l)::text FROM pg_language l WHERE oid=14")[0]))
    _require(language == {"oid": "14", "lanname": "sql", "lanowner": "10", "lanispl": False,
        "lanpltrusted": True, "lanplcallfoid": "0", "laninline": "0", "lanvalidator": "2248", "lanacl": None}, "SQL 语言目录漂移")
    _require(_row(connection, "SELECT nspname,nspowner::text FROM pg_namespace WHERE oid=11") == ("pg_catalog", "10"), "bootstrap schema 漂移")


def trusted_registry(connection: PGConnection, predecessors: TrustedPredecessors) -> ProvenanceRegistry:
    """参数为消费者物理连接和只读能力；返回同根真实账本；字典、自签实现、跨根或跨连接抛 ValueError。"""
    _require(type(predecessors) is ProvenanceRegistry, "必须由执行器提供真实来源能力")
    assert isinstance(predecessors, ProvenanceRegistry)
    predecessors.assert_connection(connection)
    return predecessors


def authenticated_object(connection: PGConnection, predecessors: TrustedPredecessors,
                         consumer: str, address: tuple[int, int, int]) -> TrustedObject:
    """参数为连接、能力、消费者和实际地址；返回已验后图前驱；空消费者、失效、漂移或缺边抛 ValueError。"""
    _require(bool(consumer), "可信前驱缺消费者步骤")
    return trusted_registry(connection, predecessors).authenticate(consumer, address)


def _environment(connection: PGConnection, request: BodyInput,
                 predecessors: TrustedPredecessors | None = None) -> None:
    """参数为根连接、冻结请求及可选同根来源能力；返回无；身份、GUC、目录权限或用户前驱未闭合抛 ValueError。"""
    if predecessors is not None:
        trusted_registry(connection, predecessors)
    env = request.environment
    _require(connection.info.transaction_status is TransactionStatus.INTRANS, "必须持有原根事务")
    current = _row(connection, "SELECT pg_backend_pid()::text,pg_current_xact_id()::text,current_setting('server_version_num'),(current_user::regrole::oid)::text,current_setting('search_path'),current_setting('row_security'),current_setting('check_function_bodies')")
    _require(current == (str(env.backend_pid), env.transaction_id, "160014", str(env.owner_oid), env.search_path, env.row_security, "on"), "会话/根事务/owner/GUC 漂移")
    _require(env.config == (("search_path", env.search_path),), "额外 proconfig 未证")
    visible = _row(connection, "SELECT coalesce(array_to_string(ARRAY(SELECT oid FROM pg_namespace WHERE nspname=ANY(current_schemas(true)) ORDER BY array_position(current_schemas(true),nspname)),','),'')")[0]
    _require(tuple(int(v) for v in visible.split(",") if v) == env.visible_schema_oids, "可见 schema 漂移")
    _require(not request.predecessors and env.predecessor_sha256 == sha256(b"[]").hexdigest(), "非空用户前驱不能凭 receipt 字符串验真")
    guard = _row(connection, "SELECT (NOT EXISTS(SELECT FROM pg_event_trigger WHERE evtenabled<>'D'))::text,(NOT EXISTS(SELECT FROM pg_default_acl))::text,(NOT EXISTS(SELECT FROM pg_extension WHERE extname<>'plpgsql'))::text,current_setting('shared_preload_libraries'),current_setting('session_preload_libraries'),current_setting('local_preload_libraries')")
    _require(guard == ("true", "true", "true", "", "", ""), "事件/缺省 ACL/扩展或 preload 未证")
    # 依赖权威来自固定 bootstrap 身份和机制，不从当前见到的用户 OID 自举。
    for oid, name in _TYPE_NAMES.items():
        element = _ARRAY_ELEMENTS.get(oid, 0)
        shape = _row(connection, f"SELECT typname,typnamespace::text,typowner::text,typtype::text,typbasetype::text,typcollation::text,typelem::text FROM pg_type WHERE oid={oid}")
        _require(shape == (name, "11", "10", "b", "0", "0", str(element)), "bootstrap 类型漂移")
    jsonb_shape = _row(connection, "SELECT typlen::text,typbyval::text,typinput::oid::text,typoutput::oid::text,typreceive::oid::text,typsend::oid::text,typmodin::oid::text,typmodout::oid::text,typrelid::text FROM pg_type WHERE oid=3802")
    _require(jsonb_shape == ("-1", "false", "3806", "3804", "3805", "3803", "0", "0", "0"), "JSONB 内置输入/输出身份漂移")
    _bootstrap_routines(connection)
    if request.abi.result.oid == 3802 or any(t.oid == 3802 for t in request.abi.parameter_types) or any(kind == "TypeCast" for kind, _ in request.expected_nodes):
        _require(env.search_path == "pg_catalog, pg_temp", "JSONB 未限定类型名必须排除隐式 temp 抢先")
    permission = _row(connection, sql.SQL("SELECT has_schema_privilege(current_user,{},'USAGE')::text,has_schema_privilege(current_user,{},'CREATE')::text,has_schema_privilege(current_user,'pg_catalog','USAGE')::text,has_database_privilege(current_user,current_database(),'TEMP')::text").format(sql.Literal(request.abi.schema), sql.Literal(request.abi.schema)).as_string(connection))
    _require(permission == ("true", "true", "true", "true"), "schema/TEMP 权限不足")


def _created(connection: PGConnection, request: BodyInput, before: tuple[str, ...]) -> int:
    """参数为原 CREATE 后连接、请求及前目录；返回已验 OID；ABI/目录边或额外差量抛 ValueError。"""
    abi = request.abi
    signature = abi.schema + "." + abi.name + "(" + ",".join(t.sql_name for t in abi.parameter_types) + ")"
    query = sql.SQL("SELECT to_jsonb(p)::text FROM pg_proc p WHERE oid={}::regprocedure").format(sql.Literal(signature))
    fields = record(json.loads(_row(connection, query.as_string(connection))[0]))
    oid_text = fields["oid"]
    _require(isinstance(oid_text, str) and oid_text.isdecimal(), "函数 OID")
    oid = int(str(oid_text))
    schema_oid = int(_row(connection, sql.SQL("SELECT oid::text FROM pg_namespace WHERE nspname={}").format(sql.Literal(abi.schema)).as_string(connection))[0])
    expected: dict[str, JsonValue] = {"proname": abi.name, "pronamespace": str(schema_oid),
        "proowner": str(request.environment.owner_oid), "prolang": "14", "prokind": "f",
        "prosecdef": request.environment.security_definer, "proretset": False, "prorettype": str(abi.result.oid),
        "prosrc": request.body_span.extract(request.source).decode(), "prosqlbody": None,
        "proconfig": ["search_path=" + request.environment.search_path], "proacl": None,
        "proargtypes": [str(t.oid) for t in abi.parameter_types], "pronargs": len(abi.parameter_types),
        "proargnames": list(abi.parameter_names) if abi.parameter_names else None,
        "proallargtypes": None, "proargmodes": None, "proargdefaults": None, "pronargdefaults": 0,
        "provariadic": "0", "prosupport": "-", "proisstrict": False, "proleakproof": False,
        "provolatile": _volatility(request), "proparallel": "u", "probin": None, "protrftypes": None,
        "procost": 100, "prorows": 0}
    _require(set(fields) == set(expected) | {"oid"} and all(fields[k] == v for k, v in expected.items()), "原函数完整目录行/ABI 不符")
    _require(_snapshot(connection, oid) == before, "原 CREATE 发生未解释目录差量")
    dependencies = _row(connection, f"SELECT coalesce(string_agg(objsubid::text||':'||refclassid::text||':'||refobjid::text||':'||refobjsubid::text||':'||deptype::text,',' ORDER BY refclassid,refobjid,refobjsubid,deptype),'') FROM pg_depend WHERE classid={_PROC_CLASS} AND objid={oid}")[0]
    _require(dependencies == f"0:{_NAMESPACE_CLASS}:{schema_oid}:0:n", "持久依赖差量不符")
    shared = _row(connection, f"SELECT coalesce(string_agg(objsubid::text||':'||refclassid::text||':'||refobjid::text||':'||deptype::text,',' ORDER BY refclassid,refobjid,deptype),'') FROM pg_shdepend WHERE classid={_PROC_CLASS} AND objid={oid} AND dbid=(SELECT oid FROM pg_database WHERE datname=current_database())")[0]
    expected_owner = "" if request.environment.owner_oid == _BOOTSTRAP_OWNER else f"0:1260:{request.environment.owner_oid}:o"
    _require(shared == expected_owner, "owner/ACL 共享依赖不符")
    return oid


def _source_type(value: JsonValue, request: BodyInput) -> int:
    """参数为源分析表达式和 ABI；返回经逐字段验证的结果类型；未知绑定/typmod/collation 抛 ValueError。"""
    node = record(value)
    tag = node["tag"]
    fields = record(node["fields"])
    if tag == "CONST":
        if fields["consttype"] == 3802:
            _require(fields["consttypmod"] == -1 and fields["constcollid"] == 0 and fields["constlen"] == -1 and fields["constbyval"] is False and fields["constisnull"] is False, "JSONB 常量描述")
            return 3802
        _require(fields["consttype"] == _INT4_OID and fields["consttypmod"] == -1 and fields["constcollid"] == 0 and fields["constlen"] == 4 and fields["constbyval"] is True and fields["constisnull"] is False, "仅非空 int4 常量")
        return _INT4_OID
    if tag == "PARAM":
        _require(fields["paramkind"] == 0 and type(fields["paramid"]) is int, "非外部位置参数")
        index = fields["paramid"]
        if type(index) is not int or not 1 <= index <= len(request.abi.parameter_types):
            _deny("越界位置参数")
        expected = request.abi.parameter_types[index - 1]
        _require(fields["paramtype"] == expected.oid and fields["paramtypmod"] == -1 and fields["paramcollid"] == 0, "参数分析类型不符")
        _require(type(fields["location"]) is int, "参数位置")
        return expected.oid
    if tag == "ARRAYEXPR":
        _require(fields["array_typeid"] in _ARRAY_ELEMENTS and fields["array_collid"] == 0 and type(fields["multidims"]) is bool, "数组描述")
        array_oid = fields["array_typeid"]
        if type(array_oid) is not int:
            _deny("数组 OID")
        _require(fields["element_typeid"] == _ARRAY_ELEMENTS[array_oid], "数组元素类型")
        child_type = array_oid if fields["multidims"] else _ARRAY_ELEMENTS[array_oid]
        _require(all(_source_type(child, request) == child_type for child in array(fields["elements"])), "数组元素绑定")
        return array_oid
    _deny("未证源分析节点 " + str(tag))


def _check_var(value: JsonValue, source_oid: int) -> None:
    """参数为桥 VAR 和源类型；返回无；层级、列号、类型或 nullingrels 不符抛 ValueError。"""
    fields = _fields(value, "VAR")
    expected: dict[str, JsonValue] = {"varno": 2, "varattno": 1, "vartype": source_oid,
        "vartypmod": -1, "varcollid": 0, "varnullingrels": ["b"], "varlevelsup": 0,
        "varnosyn": 2, "varattnosyn": 1}
    _require(all(fields[k] == v for k, v in expected.items()) and type(fields["location"]) is int, "桥 VAR 绑定不符")


def _conversion(value: JsonValue, source_oid: int, target_oid: int) -> tuple[int, ...]:
    """参数为辅助目标表达式及源/目标 OID；返回同源转换函数；未知转换形态抛 ValueError。"""
    if source_oid == target_oid:
        _check_var(value, source_oid)
        return ()
    if (source_oid, target_oid) == (1007, 1016):
        fields = _fields(value, "ARRAYCOERCEEXPR")
        _require(fields["resulttype"] == 1016 and fields["resulttypmod"] == -1 and fields["resultcollid"] == 0 and fields["coerceformat"] == 2 and fields["location"] == -1, "数组转换属性")
        _check_var(fields["arg"], source_oid)
        function = _fields(fields["elemexpr"], "FUNCEXPR")
        element = _fields(_one(function["args"]), "CASETESTEXPR")
        _require(element == {"typeId": 23, "typeMod": -1, "collation": 0}, "数组元素转换输入")
    else:
        _require((source_oid, target_oid) == (_INT4_OID, _INT8_OID), "未证赋值转换类别")
        function = _fields(value, "FUNCEXPR")
        _check_var(_one(function["args"]), source_oid)
    expected: dict[str, JsonValue] = {"funcid": _CAST_OID, "funcresulttype": _INT8_OID,
        "funcretset": False, "funcvariadic": False, "funcformat": 2,
        "funccollid": 0, "inputcollid": 0, "location": -1}
    _require(all(function[k] == v for k, v in expected.items()), "481 的逐字段转换属性")
    return (_CAST_OID,)


def _bridge(value: JsonValue, source: JsonValue, request: BodyInput, table_oid: int,
            table_name: str) -> tuple[int, ...]:
    """参数为辅助 INSERT、原源树、请求及自有表；返回已证转换；全部 RTE/权限/列映射不符拒绝。"""
    query = _query(value, 3)
    entries = array(query["rtable"])
    _require(len(entries) == 2, "辅助 RTE 数量")
    relation, subquery = (_fields(part, "RANGETBLENTRY") for part in entries)
    _require(relation["alias"] is None and _fields(relation["eref"], "ALIAS") == {"aliasname": table_name, "colnames": ["v"]}, "表别名/列名")
    defaults: dict[str, JsonValue] = {"rtekind": 0, "relid": table_oid, "relkind": "r", "rellockmode": 3,
        "tablesample": None, "perminfoindex": 1, "lateral": False, "inh": False, "inFromCl": False, "securityQuals": None}
    _require(all(relation[k] == v for k, v in defaults.items()), "目标关系绑定")
    subdefaults: dict[str, JsonValue] = {"rtekind": 1, "security_barrier": False, "relid": 0,
        "relkind": None, "rellockmode": 0, "perminfoindex": 0, "lateral": False, "inh": False, "inFromCl": False, "securityQuals": None}
    _require(all(subquery[k] == v for k, v in subdefaults.items()), "源子查询描述")
    source_query = _query(subquery["subquery"], 1)
    _require(_normalized(_expression(source_query)) == _normalized(source), "PREPARE 与函数参数/源表达式不等价")
    for name in ("alias", "eref"):
        alias = _fields(subquery[name], "ALIAS")
        _require(alias["aliasname"] == "*SELECT*" and (alias["colnames"] is None if name == "alias" else alias["colnames"] == [_fields(_one(source_query["targetList"]), "TARGETENTRY")["resname"]]), "子查询别名")
    permission = _fields(_one(query["rteperminfos"]), "RTEPERMISSIONINFO")
    _require(permission == {"relid": table_oid, "inh": False, "requiredPerms": 1, "checkAsUser": 0,
        "selectedCols": ["b"], "insertedCols": ["b", 8], "updatedCols": ["b"]}, "INSERT 权限或列位图")
    fromlist = _fields(query["jointree"], "FROMEXPR")["fromlist"]
    _require(_fields(_one(fromlist), "RANGETBLREF") == {"rtindex": 2}, "源 RTE 映射")
    target = _fields(_one(query["targetList"]), "TARGETENTRY")
    _require(target["resname"] == "v", "目标列名")
    return _conversion(target["expr"], _source_type(source, request), request.abi.result.oid)


def _raw_type(value: JsonValue, identity: TypeIdentity) -> None:
    """参数为原始 TypeName 和 ABI；返回无；未知字段/用户类型在任何 DDL 前拒绝。"""
    fields = record(value)
    _require(not set(fields) - {"names", "typemod", "arrayBounds", "location"}, "原始复杂类型未准入")
    names = [record(record(item)["String"])["sval"] for item in array(fields["names"])]
    bounds = fields.get("arrayBounds")
    _require(bounds is None or bounds == [{"Integer": {"ival": -1}}], "声明多维或有界类型未证")
    _require(fields.get("typemod") == -1 and type(fields.get("location")) is int, "原始类型 typmod/位置")
    expected = identity.sql_name.removeprefix("pg_catalog.").removesuffix("[]")
    _require((names == ["pg_catalog", expected] or (expected == "jsonb" and names == ["jsonb"])) and bool(bounds) == (identity.oid in _ARRAY_ELEMENTS), "原始类型与 ABI 不符")


def _raw_header(request: BodyInput) -> None:
    """参数为原 CREATE；返回无；在分析期可能执行用户 validator/输入函数之前拒绝任何不符声明。"""
    header = record(parse_statement(request.source).get("CreateFunctionStmt"))
    _require(not set(header) - {"funcname", "parameters", "returnType", "options"}, "替换/过程/标准体未准入")
    names = tuple(record(record(v)["String"])["sval"] for v in array(header["funcname"]))
    _require(names == (request.abi.schema, request.abi.name), "原始函数名与 ABI 不符")
    _raw_type(header["returnType"], request.abi.result)
    parameters = [] if "parameters" not in header else array(header["parameters"])
    _require(len(parameters) == len(request.abi.parameter_types), "原始参数数量")
    for value, name, identity in zip(parameters, request.abi.parameter_names, request.abi.parameter_types, strict=True):
        fields = record(record(value)["FunctionParameter"])
        _require(not set(fields) - {"name", "argType", "mode"} and fields.get("mode") == "FUNC_PARAM_DEFAULT" and fields.get("name", "") == name, "默认/名称/参数模式未准入")
        _raw_type(fields["argType"], identity)
    seen: list[str] = []
    for value in array(header["options"]):
        fields = record(record(value)["DefElem"])
        _require(set(fields) == {"defname", "arg", "defaction", "location"} and fields["defaction"] == "DEFELEM_UNSPEC" and type(fields["location"]) is int, "原始选项形态")
        name = fields["defname"]
        _require(isinstance(name, str), "选项名")
        seen.append(str(name))
        argument = fields["arg"]
        if name == "language":
            _require(argument == {"String": {"sval": "sql"}}, "原始语言未准入")
        elif name == "as":
            _require(argument == {"List": {"items": [{"String": {"sval": request.body_span.extract(request.source).decode()}}]}}, "原始正文位置不符")
        elif name == "security":
            _require(argument == {"Boolean": {"boolval": request.environment.security_definer}}, "原始安全属性不符")
        elif name == "volatility":
            _require(argument in ({"String": {"sval": "immutable"}}, {"String": {"sval": "stable"}}, {"String": {"sval": "volatile"}}), "原始 volatility 未准入")
        elif name == "set":
            setting = record(record(argument)["VariableSetStmt"])
            _require(set(setting) == {"kind", "name", "args"} and setting["kind"] == "VAR_SET_VALUE" and setting["name"] == "search_path", "原始配置未准入")
            values: list[str] = []
            for item in array(setting["args"]):
                constant = record(record(item)["A_Const"])
                _require(set(constant) == {"sval", "location"}, "原始配置值")
                text = record(constant["sval"])["sval"]
                _require(isinstance(text, str) and _IDENT.fullmatch(text) is not None, "原始配置名称")
                values.append(str(text))
            _require(", ".join(values) == request.environment.search_path, "原始 search_path 不符")
        else:
            _deny("CREATE 选项未准入")
    _require(seen.count("language") == seen.count("as") == seen.count("set") == 1 and seen.count("security") <= 1 and seen.count("volatility") <= 1, "重复/缺失选项")
    _require("security" in seen or not request.environment.security_definer, "默认 invoker 不符")


def _volatility(request: BodyInput) -> str:
    """参数为已准入原始声明；返回其 volatility 目录枚举；不合法结构抛 ValueError/KeyError。"""
    header = record(parse_statement(request.source)["CreateFunctionStmt"])
    for value in array(header["options"]):
        fields = record(record(value)["DefElem"])
        if fields["defname"] == "volatility":
            return {"immutable": "i", "stable": "s", "volatile": "v"}[str(record(record(fields["arg"])["String"])["sval"])]
    return "v"


def _refused(request: BodyInput, reason: str) -> BodyAnalysisResult:
    """参数为原请求及原因；返回冻结契约默认拒绝；无预期异常。"""
    return BodyAnalysisResult(False, "0A000", RejectionCode.COMPLETE, reason,
        tuple(NodeCoverage(kind, span, (), reason) for kind, span in request.expected_nodes), (),
        ReturnConversionEvidence("unproved", False, reason, (), ()))


def analyze_sql_body(connection: PGConnection, request: BodyInput, *,
                     predecessors: TrustedPredecessors | None = None) -> BodyAnalysisResult:
    """参数为独占原根连接、冻结请求及可选同根来源能力；返回闭域证明或拒绝；PG 原生错误/漂移抛异常。

    accepted 只表示本模块的局部证明闭合，未接入安装分派。原 CREATE 和辅助表均回滚，
    PREPARE 显式释放；不执行函数正文，不查询优化计划，不签发用户前驱权限。
    """
    request.validate()
    try:
        _require(not request.abi.returns_set and not request.abi.table_columns and not request.abi.polymorphic, "SETOF/TABLE/多态无扩展路线下不可证")
        result_sql = _sql_type(request.abi.result)
        parameter_sql = tuple(_sql_type(t) for t in request.abi.parameter_types)
        nodes = source_nodes(request.source, request.body_span)
        _require(tuple((kind, span) for kind, span, _ in nodes) == request.expected_nodes, "源节点清单缺失/伪造/乱序")
        _require(all(_IDENT.fullmatch(name) for name in (request.abi.schema, request.abi.name)), "函数标识符")
        _raw_header(request)
        _require(not request.predecessors, "非空用户前驱无可信认证接口，拒绝")
    except ValueError as error:
        return _refused(request, str(error))
    registry = trusted_registry(connection, predecessors) if predecessors is not None else None
    _environment(connection, request, predecessors)
    before = _snapshot(connection)
    token = "q60_i02_" + uuid4().hex
    evidence: list[TreeEvidence] = []
    connection.execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(token)))
    try:
        original = request.source.decode()
        captured = _capture(connection, original)
        parsed, rewritten = checked_complete_trees(captured, request, original)
        original_trees = (parse_complete_tree(_utility_dump(original)), parse_complete_tree(parsed[1]))
        original_rewrites = (original_trees[0], _one(parse_complete_tree(rewritten[1])))
        _utility(original_trees[0], request)
        _require(_normalized(original_trees[0]) == _normalized(original_rewrites[0]), "utility 重写不等价")
        query = _query(original_trees[1], 1)
        _query(original_rewrites[1], 1)
        _require(_normalized(original_trees[1]) == _normalized(original_rewrites[1]), "一般重写/RLS 无扩展路线下不可证")
        source = _expression(query)
        _source_type(source, request)
        _check_source_paths(original_trees[1], nodes, request.body_span.start)
        function_oid = _created(connection, request, before)
        for stage, trees in ((EvidenceStage.PARSE, parsed), (EvidenceStage.REWRITE, rewritten)):
            evidence.append(TreeEvidence(stage, request.environment.backend_pid, request.environment.transaction_id,
                captured.statement_sha256, function_oid, request.source_sha256, trees))
        connection.execute(sql.SQL("CREATE TEMP TABLE {}(v {})").format(sql.Identifier(token), result_sql))
        table = _row(connection, sql.SQL("SELECT c.oid::text,a.atttypid::text,a.atttypmod::text,a.attcollation::text,c.relowner::text,(NOT c.relrowsecurity)::text FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=1 WHERE c.oid={}::regclass").format(sql.Literal("pg_temp." + token)).as_string(connection))
        _require(table[1:] == (str(request.abi.result.oid), "-1", "0", str(request.environment.owner_oid), "true"), "辅助返回列目录不符")
        parameters_sql = sql.SQL("({})").format(sql.SQL(",").join(parameter_sql)) if parameter_sql else sql.SQL("")
        body = request.body_span.extract(request.source).decode().rstrip().removesuffix(";")
        prepared = sql.SQL("PREPARE {}{} AS INSERT INTO pg_temp.{} ").format(sql.Identifier(token), parameters_sql, sql.Identifier(token)).as_string(connection) + body
        helper_before = _snapshot(connection)
        capture = _capture(connection, prepared)
        bridge_parse, bridge_rewrite = checked_complete_trees(capture, request, prepared)
        bridge_trees = (parse_complete_tree(_utility_dump(prepared)), parse_complete_tree(bridge_parse[1]))
        bridge_rewrites = (bridge_trees[0], _one(parse_complete_tree(bridge_rewrite[1])))
        _utility(bridge_trees[0], request, token)
        _require(_normalized(bridge_trees[0]) == _normalized(bridge_rewrites[0]), "PREPARE utility 重写")
        conversions = _bridge(bridge_trees[1], source, request, int(table[0]), token)
        _bridge(bridge_rewrites[1], source, request, int(table[0]), token)
        _require(_normalized(bridge_trees[1]) == _normalized(bridge_rewrites[1]), "赋值桥重写不等价")
        parameters_read = _row(connection, sql.SQL("SELECT parameter_types::oid[]::text FROM pg_prepared_statements WHERE name={}").format(sql.Literal(token)).as_string(connection))[0]
        _require(parameters_read == "{" + ",".join(str(t.oid) for t in request.abi.parameter_types) + "}", "准备参数具体化不符")
        _require(_row(connection, sql.SQL("SELECT count(*)::text FROM pg_temp.{}").format(sql.Identifier(token)).as_string(connection)) == ("0",), "辅助表被执行")
        _require(_snapshot(connection) == helper_before, "PREPARE 产生额外目录差量")
        evidence.append(TreeEvidence(EvidenceStage.ASSIGNMENT, request.environment.backend_pid, request.environment.transaction_id,
            capture.statement_sha256, function_oid, request.source_sha256, bridge_parse + bridge_rewrite))
        category = "jsonb-literal" if request.abi.result.oid == 3802 else ("integer-array" if request.abi.result.oid in _ARRAY_ELEMENTS else "scalar")
        coverage = tuple(NodeCoverage(kind, span,
            ("parse.trees[1]" + ("." + path if path else ""),
             "rewrite.trees[1][0]" + ("." + path if path else ""),
             "assignment.trees[1].fields.rtable[1].fields.subquery" + ("." + path if path else "")), None)
            for kind, span, path in nodes)
        result = BodyAnalysisResult(True, "00000", None, "闭域完整证明；未接入安装分派", coverage, tuple(evidence),
            ReturnConversionEvidence(category, True, "PG16.14 assignment/implicit/-1；单列非 collatable 同型或 int4→int8（含数组元素）", conversions, tuple(evidence)))
    finally:
        if registry is not None:
            registry.invalidate_subtransaction()
        connection.execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(token)))
        connection.execute(sql.SQL("RELEASE SAVEPOINT {}").format(sql.Identifier(token)))
        exists = _row(connection, sql.SQL("SELECT count(*)::text FROM pg_prepared_statements WHERE name={}").format(sql.Literal(token)).as_string(connection))[0]
        if exists != "0":
            connection.execute(sql.SQL("DEALLOCATE {}").format(sql.Identifier(token)))
        _require(_snapshot(connection) == before, "回滚后目录差量非零")
    _environment(connection, request, predecessors)
    return result
