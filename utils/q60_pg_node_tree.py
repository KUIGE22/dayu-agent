"""受限 PG16 conbin 结构解析与绑定引用盘点；仅删除位置字段，不推断 SQL 等价或目录权威。"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
import re
from typing import NoReturn

from dayu.investment.domain.evidence import JsonValue

_MAX_INPUT_BYTES = 1_048_576
_MAX_TOKENS = 250_000
_MAX_NODES = 20_000
_MAX_DEPTH = 64
_MAX_DATUM_BYTES = 131_072
_INT32_MIN = -(1 << 31)
_INT32_MAX = (1 << 31) - 1
_UINT32_MAX = (1 << 32) - 1
_SIGNED_CHAR_MIN = -128
_UNSIGNED_CHAR_MAX = 255
_DATUM_WORD_BYTES = frozenset((4, 8))
_BY_VALUE_LENGTHS = frozenset((1, 2, 4, 8))
_VARIABLE_STORAGE_LENGTHS = frozenset((-1, -2))
_INTEGER = re.compile(r"(?:0|-[1-9][0-9]*|[1-9][0-9]*)\Z", re.ASCII)
_TOKEN = re.compile(r"[{}()\[\]]|[^ \t\n{}()\[\]]+", re.ASCII)
_SEPARATORS = frozenset((" ", "\t", "\n"))


class _Kind(Enum):
    """声明字段的封闭词法/结构类别，不由观测到的目录自动扩张。"""

    OID = "oid"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    NODE = "node"
    OPTIONAL_NODE = "optional_node"
    NODE_LIST = "node_list"
    BITMAPSET = "bitmapset"
    DATUM = "datum"
    BOOL_OPERATOR = "bool_operator"
    COERCION_FORM = "coercion_form"
    NULL_TEST = "null_test"
    BOOLEAN_TEST = "boolean_test"


_OPERATOR_FIELDS: dict[str, _Kind] = {
    "opno": _Kind.OID, "opfuncid": _Kind.OID, "opresulttype": _Kind.OID,
    "opretset": _Kind.BOOLEAN, "opcollid": _Kind.OID, "inputcollid": _Kind.OID,
    "args": _Kind.NODE_LIST, "location": _Kind.INTEGER,
}
_FIELDS: Mapping[str, Mapping[str, _Kind]] = {
    "VAR": {"varno": _Kind.OID, "varattno": _Kind.INTEGER, "vartype": _Kind.OID,
        "vartypmod": _Kind.INTEGER, "varcollid": _Kind.OID, "varnullingrels": _Kind.BITMAPSET,
        "varlevelsup": _Kind.OID, "varnosyn": _Kind.OID, "varattnosyn": _Kind.INTEGER,
        "location": _Kind.INTEGER},
    "CONST": {"consttype": _Kind.OID, "consttypmod": _Kind.INTEGER, "constcollid": _Kind.OID,
        "constlen": _Kind.INTEGER, "constbyval": _Kind.BOOLEAN, "constisnull": _Kind.BOOLEAN,
        "location": _Kind.INTEGER, "constvalue": _Kind.DATUM},
    "OPEXPR": _OPERATOR_FIELDS,
    "DISTINCTEXPR": _OPERATOR_FIELDS,
    "FUNCEXPR": {"funcid": _Kind.OID, "funcresulttype": _Kind.OID, "funcretset": _Kind.BOOLEAN,
        "funcvariadic": _Kind.BOOLEAN, "funcformat": _Kind.COERCION_FORM, "funccollid": _Kind.OID,
        "inputcollid": _Kind.OID, "args": _Kind.NODE_LIST, "location": _Kind.INTEGER},
    "SCALARARRAYOPEXPR": {"opno": _Kind.OID, "opfuncid": _Kind.OID, "hashfuncid": _Kind.OID,
        "negfuncid": _Kind.OID, "useOr": _Kind.BOOLEAN, "inputcollid": _Kind.OID,
        "args": _Kind.NODE_LIST, "location": _Kind.INTEGER},
    "BOOLEXPR": {"boolop": _Kind.BOOL_OPERATOR, "args": _Kind.NODE_LIST, "location": _Kind.INTEGER},
    "NULLTEST": {"arg": _Kind.NODE, "nulltesttype": _Kind.NULL_TEST,
        "argisrow": _Kind.BOOLEAN, "location": _Kind.INTEGER},
    "BOOLEANTEST": {"arg": _Kind.NODE, "booltesttype": _Kind.BOOLEAN_TEST, "location": _Kind.INTEGER},
    "RELABELTYPE": {"arg": _Kind.NODE, "resulttype": _Kind.OID, "resulttypmod": _Kind.INTEGER,
        "resultcollid": _Kind.OID, "relabelformat": _Kind.COERCION_FORM, "location": _Kind.INTEGER},
    "ARRAYCOERCEEXPR": {"arg": _Kind.NODE, "elemexpr": _Kind.NODE, "resulttype": _Kind.OID,
        "resulttypmod": _Kind.INTEGER, "resultcollid": _Kind.OID,
        "coerceformat": _Kind.COERCION_FORM, "location": _Kind.INTEGER},
    "ARRAYEXPR": {"array_typeid": _Kind.OID, "array_collid": _Kind.OID, "element_typeid": _Kind.OID,
        "elements": _Kind.NODE_LIST, "multidims": _Kind.BOOLEAN, "location": _Kind.INTEGER},
    "CASEEXPR": {"casetype": _Kind.OID, "casecollid": _Kind.OID, "arg": _Kind.OPTIONAL_NODE,
        "args": _Kind.NODE_LIST, "defresult": _Kind.NODE, "location": _Kind.INTEGER},
    "CASEWHEN": {"expr": _Kind.NODE, "result": _Kind.NODE, "location": _Kind.INTEGER},
    "CASETESTEXPR": {"typeId": _Kind.OID, "typeMod": _Kind.INTEGER, "collation": _Kind.OID},
    "COLLATEEXPR": {"arg": _Kind.NODE, "collOid": _Kind.OID, "location": _Kind.INTEGER},
}
_ENUM_VALUES: Mapping[_Kind, frozenset[int]] = {
    _Kind.COERCION_FORM: frozenset((0, 1, 2, 3)),
    _Kind.NULL_TEST: frozenset((0, 1)),
    _Kind.BOOLEAN_TEST: frozenset((0, 1, 2, 3, 4, 5)),
}
_OID_FIELDS: Mapping[str, str] = {
    "vartype": "pg_type", "consttype": "pg_type", "opresulttype": "pg_type",
    "funcresulttype": "pg_type", "resulttype": "pg_type", "array_typeid": "pg_type",
    "element_typeid": "pg_type", "casetype": "pg_type", "typeId": "pg_type",
    "opno": "pg_operator", "opfuncid": "pg_proc", "funcid": "pg_proc",
    "hashfuncid": "pg_proc", "negfuncid": "pg_proc", "varcollid": "pg_collation",
    "constcollid": "pg_collation", "opcollid": "pg_collation", "inputcollid": "pg_collation",
    "funccollid": "pg_collation", "resultcollid": "pg_collation", "array_collid": "pg_collation",
    "casecollid": "pg_collation", "collation": "pg_collation", "collOid": "pg_collation",
}


@dataclass
class _Cursor:
    """保存有界 token 流及当前位置；只服务纯语法读取，不持连接或全局解析状态。"""

    tokens: tuple[str, ...]
    position: int = 0
    nodes: int = 0


def _deny(reason: str) -> NoReturn:
    """参数为稳定错误后缀；返回值不存在；始终抛 ValueError，拒绝未知或畸形输入。"""
    raise ValueError("Q60_PG_NODE_TREE_" + reason)


def _tokens(raw: str) -> tuple[str, ...]:
    """参数为原 conbin；返回有界 ASCII token；超限、NUL、未支持转义或控制字符抛 ValueError。"""
    if len(raw) > _MAX_INPUT_BYTES:
        _deny("INPUT_LIMIT")
    if not raw.isascii() or any(ord(character) < ord(" ") and character not in _SEPARATORS for character in raw):
        _deny("INVALID_CHARACTER")
    tokens: list[str] = []
    for match in _TOKEN.finditer(raw):
        if len(tokens) >= _MAX_TOKENS:
            _deny("TOKEN_LIMIT")
        token = match.group()
        if "\\" in token or '"' in token:
            _deny("UNSUPPORTED_TOKEN")
        tokens.append(token)
    return tuple(tokens)


def _peek(cursor: _Cursor) -> str:
    """参数为游标；返回下一 token 而不消费；流提前结束抛 ValueError。"""
    if cursor.position >= len(cursor.tokens):
        _deny("UNEXPECTED_END")
    return cursor.tokens[cursor.position]


def _take(cursor: _Cursor) -> str:
    """参数为游标；返回并消费下一 token；流提前结束抛 ValueError。"""
    token = _peek(cursor)
    cursor.position += 1
    return token


def _expect(cursor: _Cursor, expected: str) -> None:
    """参数为游标和所需语法 token；返回无；不匹配或提前结束抛 ValueError。"""
    if _take(cursor) != expected:
        _deny("INVALID_SYNTAX")


def _integer(cursor: _Cursor, minimum: int, maximum: int) -> int:
    """参数为游标及数值边界；返回精确整数；非原生整数词法或越界抛 ValueError。"""
    token = _take(cursor)
    if len(token) > len(str(_INT32_MIN)) or _INTEGER.fullmatch(token) is None:
        _deny("INVALID_INTEGER")
    value = int(token)
    if not minimum <= value <= maximum:
        _deny("INTEGER_RANGE")
    return value


def _datum(cursor: _Cursor) -> JsonValue:
    """参数为 CONST 值游标；返回 NULL 或原长度和全部有符号/无符号 char 数字；畸形/超限抛 ValueError。"""
    if _peek(cursor) == "<>":
        _take(cursor)
        return None
    length = _integer(cursor, 0, _MAX_DATUM_BYTES)
    _expect(cursor, "[")
    data: list[JsonValue] = []
    while _peek(cursor) != "]":
        if len(data) >= _MAX_DATUM_BYTES:
            _deny("DATUM_LIMIT")
        data.append(_integer(cursor, _SIGNED_CHAR_MIN, _UNSIGNED_CHAR_MAX))
    _take(cursor)
    return {"length": length, "bytes": data}


def _value(cursor: _Cursor, kind: _Kind, depth: int) -> JsonValue:
    """参数为游标、已声明字段类别和节点深度；返回结构值；未知词法/形状/深度抛 ValueError。"""
    if kind in (_Kind.OID, _Kind.INTEGER) or kind in _ENUM_VALUES:
        minimum, maximum = (0, _UINT32_MAX) if kind is _Kind.OID else (_INT32_MIN, _INT32_MAX)
        value = _integer(cursor, minimum, maximum)
        if kind in _ENUM_VALUES and value not in _ENUM_VALUES[kind]:
            _deny("UNKNOWN_ENUM")
        return value
    if kind is _Kind.BOOLEAN:
        token = _take(cursor)
        if token not in ("true", "false"):
            _deny("INVALID_BOOLEAN")
        return token == "true"
    if kind is _Kind.BOOL_OPERATOR:
        token = _take(cursor)
        if token not in ("and", "or", "not"):
            _deny("UNKNOWN_BOOL_OPERATOR")
        return token
    if kind is _Kind.DATUM:
        return _datum(cursor)
    if kind is _Kind.OPTIONAL_NODE and _peek(cursor) == "<>":
        _take(cursor)
        return None
    if kind in (_Kind.NODE, _Kind.OPTIONAL_NODE):
        return _node(cursor, depth + 1)
    if kind is _Kind.NODE_LIST and _peek(cursor) == "<>":
        _take(cursor)
        return None
    _expect(cursor, "(")
    values: list[JsonValue] = []
    if kind is _Kind.BITMAPSET:
        _expect(cursor, "b")
        while _peek(cursor) != ")":
            values.append(_integer(cursor, 0, _INT32_MAX))
        _take(cursor)
        return {"kind": "bitmapset", "members": values}
    while _peek(cursor) != ")":
        values.append(_node(cursor, depth + 1))
    _take(cursor)
    return values


def _const_shape(fields: dict[str, JsonValue]) -> None:
    """参数为已验字段类型的 CONST；返回无；NULL/长度/by-value Datum 信封不一致抛 ValueError。"""
    datum = fields["constvalue"]
    if fields["constisnull"] is True:
        if datum is not None:
            _deny("INVALID_NULL_DATUM")
        return
    if not isinstance(datum, dict) or set(datum) != {"length", "bytes"}:
        _deny("INVALID_DATUM")
    data = datum["bytes"]
    length, storage_length = datum["length"], fields["constlen"]
    if not isinstance(data, list) or type(length) is not int or type(storage_length) is not int:
        _deny("INVALID_DATUM")
    if fields["constbyval"] is True:
        if storage_length not in _BY_VALUE_LENGTHS or length != storage_length or len(data) not in _DATUM_WORD_BYTES or length > len(data):
            _deny("INVALID_BY_VALUE_DATUM")
    elif len(data) != length or storage_length not in _VARIABLE_STORAGE_LENGTHS and storage_length != length:
        _deny("INVALID_BY_REFERENCE_DATUM")


def _node(cursor: _Cursor, depth: int) -> dict[str, JsonValue]:
    """参数为游标及节点深度；返回仅去 location 的 tag/fields；未知节点/字段/重复/缺失/超限抛 ValueError。"""
    if depth > _MAX_DEPTH:
        _deny("DEPTH_LIMIT")
    if cursor.nodes >= _MAX_NODES:
        _deny("NODE_LIMIT")
    cursor.nodes += 1
    _expect(cursor, "{")
    tag = _take(cursor)
    schema = _FIELDS.get(tag)
    if schema is None:
        _deny("UNKNOWN_TAG:" + tag)
    fields: dict[str, JsonValue] = {}
    while _peek(cursor) != "}":
        label = _take(cursor)
        if not label.startswith(":") or label[1:] not in schema:
            _deny("UNKNOWN_FIELD:" + tag + ":" + label)
        name = label[1:]
        if name in fields:
            _deny("DUPLICATE_FIELD:" + tag + ":" + name)
        fields[name] = _value(cursor, schema[name], depth)
    _take(cursor)
    if set(fields) != set(schema):
        _deny("MISSING_FIELD:" + tag)
    if tag == "CONST":
        _const_shape(fields)
    fields.pop("location", None)
    return {"tag": tag, "fields": fields}


def parse_node_tree(raw: str) -> dict[str, JsonValue]:
    """参数为完整 PG16 CHECK conbin；返回 tag/fields JSON 树，仅去已定义 location；未知语义/畸形/超限抛 ValueError。

    CONST 的 constvalue 为 None 或 {length, bytes}；bitmapset 为 {kind, members}，与节点列表及 NULL 不混同。
    所有其余字段、子节点和列表顺序原样保留，不做常量舍入、隐式转换折叠或绑定权威判断；不访问数据库。
    """
    cursor = _Cursor(_tokens(raw))
    tree = _node(cursor, 0)
    if cursor.position != len(cursor.tokens):
        _deny("TRAILING_INPUT")
    return tree


def _binding_node(tree: dict[str, JsonValue]) -> tuple[str, dict[str, JsonValue]]:
    """参数为 parser 输出节点；返回 tag/fields；未知标签或调用者增删字段抛 ValueError。"""
    tag, fields = tree.get("tag"), tree.get("fields")
    if set(tree) != {"tag", "fields"} or not isinstance(tag, str) or tag not in _FIELDS or not isinstance(fields, dict):
        _deny("INVALID_BINDING_TREE")
    if set(fields) != set(_FIELDS[tag]) - {"location"}:
        _deny("INVALID_BINDING_FIELDS")
    return tag, fields


def _bindings(tree: dict[str, JsonValue], path: str, references: list[JsonValue], variables: list[JsonValue], depth: int) -> None:
    """参数为已解析树、路径和输出容器；累积每个 OID/VAR 原字段；被修改的形状/超深节点抛 ValueError。"""
    if depth > _MAX_DEPTH:
        _deny("DEPTH_LIMIT")
    tag, fields = _binding_node(tree)
    if tag == "VAR":
        variables.append({"path": path, "fields": dict(fields)})
    for name, value in fields.items():
        field_path = path + "/fields/" + name
        catalog = _OID_FIELDS.get(name)
        if catalog is not None:
            if type(value) is not int or not 0 <= value <= _UINT32_MAX:
                _deny("INVALID_BINDING_OID")
            if value:
                references.append({"path": field_path, "tag": tag, "field": name, "catalog": catalog, "oid": value})
        kind = _FIELDS[tag][name]
        if kind in (_Kind.NODE, _Kind.OPTIONAL_NODE) and value is not None:
            if not isinstance(value, dict):
                _deny("INVALID_BINDING_CHILD")
            _bindings(value, field_path, references, variables, depth + 1)
        elif kind is _Kind.NODE_LIST and value is not None:
            if not isinstance(value, list):
                _deny("INVALID_BINDING_LIST")
            for index, child in enumerate(value):
                if not isinstance(child, dict):
                    _deny("INVALID_BINDING_CHILD")
                _bindings(child, field_path + "/" + str(index), references, variables, depth + 1)


def native_tree_bindings(tree: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为 parse_node_tree 返回树；返回带路径的非零 OID 引用和完整 VAR；增删字段或坏 OID/子树抛 ValueError。

    oid_references 含 path/tag/field/catalog/oid；vars 含 path/fields。零 OID 仍留在原树，不充当有效引用。
    authority_verified 恒为 False；不去重引用、不核验目录主体/权限，不把引用存在当作可信绑定。
    """
    references: list[JsonValue] = []
    variables: list[JsonValue] = []
    _bindings(tree, "", references, variables, 0)
    return {"oid_references": references, "vars": variables, "authority_verified": False}
