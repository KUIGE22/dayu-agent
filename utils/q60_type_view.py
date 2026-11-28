"""Q60 复合类型和有界视图的原 DDL 创建后验收；不执行 CREATE、不提交或自愈目录。"""

from dataclasses import dataclass
from hashlib import sha256
import re

from psycopg.pq import TransactionStatus
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_post_create as guard
from utils import q60_table_post_create as tableguard

_CLASS = "1259"
_TYPE = "1247"
_RULE = "2618"
_NAMESPACE = "2615"
_ROLE = "1260"
_BOOTSTRAP_SUPERUSER = "10"
_VAR_HEADER = 4
_NUMERIC_SCALE_BITS = 16
_MAX_PRECISION = 1000
_MAX_CHARACTER_WIDTH = 10485760
_IDENTIFIER = re.compile(r"[a-z_][a-z_0-9]*")
_LEXEME = re.compile(r"\s+|--[^\n]*|/\*|\"(?:\"\"|[^\"])*\"|'(?:''|[^'])*'|::|[A-Za-z_][A-Za-z_0-9]*|[0-9]+|[().,;=\[\]]")
_ALIASES = {"integer": "int4", "int": "int4", "bigint": "int8", "smallint": "int2",
            "boolean": "bool", "character": "bpchar", "char": "bpchar", "decimal": "numeric"}
_BUILTINS = frozenset(("uuid", "text", "bytea", "bool", "int2", "int4", "int8", "numeric", "bpchar",
                       "varchar", "date", "timestamp", "timestamptz", "json", "jsonb", "oid", "float4", "float8"))
_IDENTITIES = {"relations": ("oid",), "types": ("oid",), "columns": ("attrelid", "attnum"), "rules": ("oid",)}
_DEPENDENCIES = frozenset(("dependencies", "all_dependencies", "shared_dependencies"))
_TEXT_COMPARISON_TYPES = frozenset(("text", "varchar"))


@dataclass(frozen=True)
class Token:
    """保留字面量内容及标识符身份的 token，不复用丢失 literal 的安装顺序词法结果。"""

    kind: str
    value: str


@dataclass(frozen=True)
class Field:
    """源复合字段的有序名称、限定类型、typmod 和一维数组标记。"""

    name: str
    type_name: str
    modifier: int
    array: bool


@dataclass(frozen=True)
class TypeSource:
    """独立原 CREATE TYPE 的复合属性；不从刚创建的实际类型推导期望值。"""

    name: str
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class ViewSource:
    """有界视图语义，含输出顺序、关系别名、等值连接、文本过滤及安全屏障。"""

    name: str
    relations: tuple[tuple[str, str], ...]
    projections: tuple[tuple[str, str, str], ...]
    equalities: tuple[tuple[str, str, str, str], ...]
    predicate: tuple[str, str, str] | None
    security_barrier: bool


def _lex(source: bytes) -> tuple[Token, ...]:
    """参数为原 SQL；返回保留 literal 的完整 token；不支持或不闭合区域抛 ValueError。"""
    text = source.decode("utf-8")
    result: list[Token] = []
    position = 0
    while position < len(text):
        match = _LEXEME.match(text, position)
        if match is None:
            raise ValueError("Q60_TYPE_VIEW_LEXEME_UNSUPPORTED")
        value = match[0]
        position = match.end()
        if value.isspace() or value.startswith("--"):
            continue
        if value == "/*":
            depth = 1
            while position < len(text) and depth:
                if text.startswith("/*", position):
                    depth += 1
                    position += 2
                elif text.startswith("*/", position):
                    depth -= 1
                    position += 2
                else:
                    position += 1
            if depth:
                raise ValueError("Q60_TYPE_VIEW_COMMENT_UNCLOSED")
            continue
        if value.startswith("'"):
            if "\\" in value or "\x00" in value:
                raise ValueError("Q60_TYPE_VIEW_LITERAL_UNSUPPORTED")
            result.append(Token("literal", value[1:-1].replace("''", "'")))
        elif value.startswith('"'):
            identifier = value[1:-1].replace('""', '"')
            if _IDENTIFIER.fullmatch(identifier) is None:
                raise ValueError("Q60_TYPE_VIEW_IDENTIFIER_UNSUPPORTED")
            result.append(Token("identifier", identifier))
        else:
            result.append(Token("identifier" if value[0].isalpha() or value[0] == "_" else "symbol", value.lower()))
    return tuple(result)


def _values(parts: tuple[Token, ...]) -> tuple[str, ...]:
    """参数为 token；返回不含 literal 的语法值；字面量出现在标识符语法内抛 ValueError。"""
    if any(part.kind == "literal" for part in parts):
        raise ValueError("Q60_TYPE_VIEW_LITERAL_POSITION_UNSUPPORTED")
    return tuple(part.value for part in parts)


def _name(parts: tuple[Token, ...], position: int) -> tuple[str, int]:
    """参数为 token 和起点；返回必须显式 schema 限定的名称及终点；不合法抛 ValueError。"""
    selected = parts[position:position + 3]
    if len(selected) != 3 or selected[0].kind != "identifier" or selected[1].value != "." or selected[2].kind != "identifier":
        raise ValueError("Q60_TYPE_VIEW_QUALIFIED_NAME_REQUIRED")
    return selected[0].value + "." + selected[2].value, position + 3


def _groups(parts: tuple[Token, ...]) -> tuple[tuple[Token, ...], ...]:
    """参数为括号内 token；返回顶层逗号分组；括号不平衡或空分组抛 ValueError。"""
    result: list[tuple[Token, ...]] = []
    start = depth = 0
    for index, part in enumerate(parts):
        if part.kind == "literal":
            continue
        depth += (part.value == "(") - (part.value == ")")
        if depth < 0:
            raise ValueError("Q60_TYPE_VIEW_PARENTHESES_UNSUPPORTED")
        if part.value == "," and depth == 0:
            result.append(parts[start:index])
            start = index + 1
    result.append(parts[start:])
    if depth or any(not group for group in result):
        raise ValueError("Q60_TYPE_VIEW_GROUP_UNSUPPORTED")
    return tuple(result)


def _field(parts: tuple[Token, ...]) -> Field:
    """参数为一条复合属性；返回源名和独立类型/typmod；约束、collation或未知语法抛 ValueError。"""
    values = _values(parts)
    if len(values) < 2 or _IDENTIFIER.fullmatch(values[0]) is None:
        raise ValueError("Q60_TYPE_FIELD_UNSUPPORTED")
    array = values[-2:] == ("[", "]")
    kind = values[1:-2] if array else values[1:]
    modifier = -1
    sized = re.fullmatch(r"(char|character|varchar|charactervarying)\(([0-9]+)\)", "".join(kind))
    numeric = re.fullmatch(r"(?:numeric|decimal)\(([0-9]+),([0-9]+)\)", "".join(kind))
    if sized:
        width = int(sized[2])
        if not 0 < width <= _MAX_CHARACTER_WIDTH:
            raise ValueError("Q60_TYPE_MODIFIER_UNSUPPORTED")
        name = "bpchar" if sized[1] in ("char", "character") else "varchar"
        modifier = width + _VAR_HEADER
    elif numeric:
        precision, scale = int(numeric[1]), int(numeric[2])
        if not 0 <= scale <= precision <= _MAX_PRECISION or not precision:
            raise ValueError("Q60_TYPE_MODIFIER_UNSUPPORTED")
        name = "numeric"
        modifier = (precision << _NUMERIC_SCALE_BITS) + scale + _VAR_HEADER
    elif len(kind) == 3 and kind[1] == "." and all(_IDENTIFIER.fullmatch(value) for value in (kind[0], kind[2])):
        name = ".".join((kind[0], kind[2]))
        if kind[0] == "pg_catalog":
            name = "pg_catalog." + _ALIASES.get(kind[2], kind[2])
    else:
        phrase = " ".join(kind)
        name = {"character varying": "varchar", "timestamp with time zone": "timestamptz",
                "timestamp without time zone": "timestamp", "double precision": "float8"}.get(phrase, _ALIASES.get(phrase, phrase))
        if name not in _BUILTINS:
            raise ValueError("Q60_TYPE_FIELD_TYPE_UNSUPPORTED")
    return Field(values[0], name if "." in name else "pg_catalog." + name, modifier, array)


def _compile_type(source: bytes) -> TypeSource:
    """参数为单条原 CREATE TYPE；返回复合语义；enum/domain/base/range或复杂属性抛 ValueError。"""
    parts = _lex(source)
    if _values(parts[:2]) != ("create", "type"):
        raise ValueError("Q60_TYPE_SOURCE_UNSUPPORTED")
    name, position = _name(parts, 2)
    if _values(parts[position:position + 2]) != ("as", "(") or _values(parts[-2:]) != (")", ";"):
        raise ValueError("Q60_TYPE_SOURCE_UNSUPPORTED")
    fields = tuple(_field(group) for group in _groups(parts[position + 2:-2]))
    if len({field.name for field in fields}) != len(fields):
        raise ValueError("Q60_TYPE_DUPLICATE_FIELD")
    return TypeSource(name, fields)


def _unparenthesized(parts: tuple[Token, ...]) -> tuple[Token, ...]:
    """参数为一个表达式；返回剥离完整外层括号后的 token；无预期异常，不消除内部运算。"""
    while len(parts) >= 2 and parts[0].value == "(" and parts[-1].value == ")":
        depth = 0
        closed_early = False
        for part in parts[:-1]:
            if part.kind != "literal":
                depth += (part.value == "(") - (part.value == ")")
                if depth == 0:
                    closed_early = True
                    break
        if closed_early:
            break
        parts = parts[1:-1]
    return parts


def _column(parts: tuple[Token, ...], alias: str, *, predicate: bool) -> str:
    """参数为列表达式、源别名及谓词位置；返回列名；投影cast、函数、表达式或错误别名抛 ValueError。"""
    if predicate and _values(parts[-2:]) == ("::", "text"):
        parts = parts[:-2]
    parts = _unparenthesized(parts)
    if len(parts) == 1 and parts[0].kind == "identifier":
        return parts[0].value
    name, end = _name(parts, 0)
    if end != len(parts) or name.split(".")[0] != alias:
        raise ValueError("Q60_VIEW_COLUMN_EXPRESSION_UNSUPPORTED")
    return name.split(".")[1]


def _literal(parts: tuple[Token, ...]) -> str:
    """参数为过滤值表达式；返回保留大小写/空白/转义单引号的原值；非纯文本或其它cast抛 ValueError。"""
    parts = _unparenthesized(parts)
    if len(parts) == 3 and _values(parts[1:]) == ("::", "text"):
        parts = parts[:1]
    if len(parts) != 1 or parts[0].kind != "literal":
        raise ValueError("Q60_VIEW_PREDICATE_LITERAL_REQUIRED")
    return parts[0].value


def _relation_alias(parts: tuple[Token, ...], position: int) -> tuple[tuple[str, str], int]:
    """参数为 FROM/JOIN 后 token 及起点；返回限定关系、必需别名及终点；形状不符抛 ValueError。"""
    relation, position = _name(parts, position)
    if parts[position:position + 1] == (Token("identifier", "as"),):
        position += 1
    if position >= len(parts) or parts[position].kind != "identifier":
        raise ValueError("Q60_VIEW_ALIAS_REQUIRED")
    return (relation, parts[position].value), position + 1


def _qualified_column(parts: tuple[Token, ...], default_alias: str | None = None) -> tuple[str, str]:
    """参数为列 token及可选唯一关系别名；返回别名和列名；非纯列引用抛 ValueError。"""
    if _values(parts[-2:]) == ("::", "text"):
        parts = parts[:-2]
    parts = _unparenthesized(parts)
    if len(parts) == 1 and parts[0].kind == "identifier" and default_alias is not None:
        return default_alias, parts[0].value
    if len(parts) != 3 or parts[0].kind != "identifier" or parts[1].value != "." or parts[2].kind != "identifier":
        raise ValueError("Q60_VIEW_COLUMN_EXPRESSION_UNSUPPORTED")
    return parts[0].value, parts[2].value


def _and_groups(parts: tuple[Token, ...]) -> tuple[tuple[Token, ...], ...]:
    """参数为连接条件 token；返回顶层 AND 分组；括号不平衡或空组抛 ValueError。"""
    result: list[tuple[Token, ...]] = []
    start = depth = 0
    for index, part in enumerate(parts):
        if part.kind != "literal":
            depth += (part.value == "(") - (part.value == ")")
        if depth < 0:
            raise ValueError("Q60_VIEW_JOIN_PARENTHESES_UNSUPPORTED")
        if depth == 0 and part == Token("identifier", "and"):
            result.append(parts[start:index])
            start = index + 1
    result.append(parts[start:])
    if depth or any(not group for group in result):
        raise ValueError("Q60_VIEW_JOIN_CONDITION_UNSUPPORTED")
    return tuple(result)


def _join_equalities(parts: tuple[Token, ...]) -> tuple[tuple[str, str, str, str], ...]:
    """参数为 ON 条件；返回标量或行构造器等值对；其它谓词抛 ValueError。"""
    parts = _unparenthesized(parts)
    equalities = [index for index, token in enumerate(parts) if token == Token("symbol", "=")]
    if len(equalities) == 1:
        equal_at = equalities[0]
        left, right = _unparenthesized(parts[:equal_at]), _unparenthesized(parts[equal_at + 1:])
        left_groups, right_groups = _groups(left), _groups(right)
        if len(left_groups) != len(right_groups):
            raise ValueError("Q60_VIEW_JOIN_ARITY_MISMATCH")
        return tuple((*_qualified_column(left_group), *_qualified_column(right_group))
                     for left_group, right_group in zip(left_groups, right_groups, strict=True))
    groups = _and_groups(parts)
    if len(groups) == 1:
        raise ValueError("Q60_VIEW_JOIN_CONDITION_UNSUPPORTED")
    result: list[tuple[str, str, str, str]] = []
    for group in groups:
        normalized = _unparenthesized(group)
        positions = [index for index, token in enumerate(normalized) if token == Token("symbol", "=")]
        if len(positions) != 1:
            raise ValueError("Q60_VIEW_JOIN_CONDITION_UNSUPPORTED")
        equal_at = positions[0]
        result.append((*_qualified_column(normalized[:equal_at]), *_qualified_column(normalized[equal_at + 1:])))
    return tuple(result)


def _compile_view_query(name: str, parts: tuple[Token, ...], security: bool) -> ViewSource:
    """参数为视图名、SELECT token和屏障；返回独立投影/有界 JOIN/文本等值语义；其它语法抛 ValueError。"""
    if not parts or parts[0].value != "select" or parts[-1].value != ";":
        raise ValueError("Q60_VIEW_QUERY_UNSUPPORTED")
    from_positions = [index for index, token in enumerate(parts) if token.kind == "identifier" and token.value == "from"]
    if len(from_positions) != 1:
        raise ValueError("Q60_VIEW_SINGLE_RELATION_REQUIRED")
    from_at = from_positions[0]
    first, position = _relation_alias(parts, from_at + 1)
    relations = [first]
    projections: list[tuple[str, str, str]] = []
    for group in _groups(parts[1:from_at]):
        if len(group) >= 3 and group[-2].value == "as" and group[-1].kind == "identifier":
            output = group[-1].value
            alias, column = _qualified_column(group[:-2], first[1])
        else:
            alias, column = _qualified_column(group, first[1])
            output = column
        projections.append((alias, column, output))
    if len({output for _, _, output in projections}) != len(projections):
        raise ValueError("Q60_VIEW_DUPLICATE_OUTPUT")
    equalities: tuple[tuple[str, str, str, str], ...] = ()
    if position < len(parts) - 1 and parts[position] == Token("identifier", "join"):
        second, position = _relation_alias(parts, position + 1)
        relations.append(second)
        if position >= len(parts) or parts[position] != Token("identifier", "on"):
            raise ValueError("Q60_VIEW_JOIN_ON_REQUIRED")
        condition_end = next((index for index in range(position + 1, len(parts) - 1)
                              if parts[index] == Token("identifier", "where")), len(parts) - 1)
        equalities = _join_equalities(parts[position + 1:condition_end])
        position = condition_end
    predicate: tuple[str, str, str] | None = None
    if position < len(parts) - 1:
        if parts[position] != Token("identifier", "where"):
            raise ValueError("Q60_VIEW_COMPLEX_FROM_UNSUPPORTED")
        condition = _unparenthesized(parts[position + 1:-1])
        predicate_equalities = [index for index, token in enumerate(condition) if token == Token("symbol", "=")]
        if len(predicate_equalities) != 1:
            raise ValueError("Q60_VIEW_COMPLEX_PREDICATE_UNSUPPORTED")
        equal_at = predicate_equalities[0]
        predicate = (*_qualified_column(condition[:equal_at], first[1] if len(relations) == 1 else None),
                     _literal(condition[equal_at + 1:]))
    aliases = [alias for _, alias in relations]
    if len(set(aliases)) != len(aliases) or any(alias not in aliases for alias, _, _ in projections):
        raise ValueError("Q60_VIEW_RELATION_ALIAS_UNSUPPORTED")
    if any(left not in aliases or right not in aliases for left, _, right, _ in equalities):
        raise ValueError("Q60_VIEW_JOIN_ALIAS_UNSUPPORTED")
    if predicate is not None and predicate[0] not in aliases:
        raise ValueError("Q60_VIEW_PREDICATE_ALIAS_UNSUPPORTED")
    return ViewSource(name, tuple(relations), tuple(projections), equalities, predicate, security)


def _compile_view(source: bytes) -> ViewSource:
    """参数为单条 CREATE VIEW；返回完整支持子集的源语义；替换、选项、别名列表或复杂查询抛 ValueError。"""
    parts = _lex(source)
    if _values(parts[:2]) != ("create", "view"):
        raise ValueError("Q60_VIEW_SOURCE_UNSUPPORTED")
    name, position = _name(parts, 2)
    security = False
    if _values(parts[position:position + 6]) == ("with", "(", "security_barrier", "=", "true", ")"):
        security = True
        position += 6
    if parts[position:position + 1] != (Token("identifier", "as"),):
        raise ValueError("Q60_VIEW_OPTIONS_UNSUPPORTED")
    return _compile_view_query(name, parts[position + 1:], security)


def _expect(connection: Connection, row: dict[str, JsonValue], expected: dict[str, JsonValue], label: str) -> None:
    """参数为实际行、独立期望及标签；返回无；源属性漂移抛真实 PG 错误。"""
    for key, value in expected.items():
        if row.get(key) != value:
            guard._deny(connection, "55000", "Q60_TYPE_VIEW_SOURCE_MISMATCH:" + label + ":" + key)


def _context(connection: Connection, before: dict[str, JsonValue], name: str) -> tuple[str, str, str]:
    """参数为连接、原前像与限定名；返回前像namespace和当前owner身份；不安全准入抛 PG 拒绝。"""
    if connection.exec_driver_sql("SELECT current_user=session_user AND current_setting('role')='none' AND pg_my_temp_schema()=0 AND EXISTS(SELECT FROM pg_roles WHERE rolname=current_user AND rolsuper)").scalar_one() is not True:
        guard._deny(connection, "42501", "Q60_TYPE_VIEW_BOOTSTRAP_REQUIRED")
    namespace = name.split(".")[0]
    rows = [row for row in guard._entries(before, "namespaces") if row["nspname"] == namespace]
    if len(rows) != 1 or any(row["typtype"] == "e" for row in guard._entries(before, "types")):
        guard._deny(connection, "0A000", "Q60_TYPE_VIEW_BASELINE_UNSUPPORTED")
    owner_name: JsonValue = connection.exec_driver_sql("SELECT current_user::text").scalar_one()
    owners = [row for row in guard._entries(before, "roles") if row["rolname"] == owner_name]
    if len(owners) != 1 or not isinstance(owner_name, str):
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_OWNER_MISSING")
    assert isinstance(owner_name, str)
    return guard._oid(rows[0]), guard._oid(owners[0]), owner_name


def _delta(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue]) -> dict[str, list[dict[str, JsonValue]]]:
    """参数为原连接和完整前后像；返回四类新增行；所有旧行、集合或其它目录变化抛 PG 拒绝。"""
    if before.keys() != after.keys():
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_SNAPSHOT_KEYS_MISMATCH")
    result: dict[str, list[dict[str, JsonValue]]] = {}
    for key, identity in _IDENTITIES.items():
        result[key] = tableguard._new_rows(connection, before, after, key, identity)
    for key in before:
        if key not in _IDENTITIES and key not in _DEPENDENCIES and before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_TYPE_VIEW_OLD_CATALOG_CHANGED:" + key)
    return result


def _resolve_field(connection: Connection, before: dict[str, JsonValue], field: Field) -> tuple[str, str]:
    """参数为源字段和旧目录；返回独立绑定的类型OID/collation；新建自身、未知类型或依赖缺失抛 PG 拒绝。"""
    namespace, name = field.type_name.split(".")
    if namespace == "pg_catalog":
        if name not in _BUILTINS:
            guard._deny(connection, "0A000", "Q60_TYPE_FIELD_TYPE_UNSUPPORTED")
        record = connection.exec_driver_sql("SELECT t.oid::text,t.typarray::text,t.typcollation::text FROM pg_catalog.pg_type t WHERE t.typnamespace='pg_catalog'::regnamespace AND t.typname=%s", (name,)).one()
        type_oid: JsonValue = record[1] if field.array else record[0]
        collation: JsonValue = record[2]
    else:
        namespace_rows = [row for row in guard._entries(before, "namespaces") if row["nspname"] == namespace]
        if len(namespace_rows) != 1:
            guard._deny(connection, "42704", "Q60_TYPE_SOURCE_DEPENDENCY_MISSING")
        namespace_oid = guard._oid(namespace_rows[0])
        types = [row for row in guard._entries(before, "types") if row["typnamespace"] == namespace_oid and row["typname"] == name and row["typtype"] in ("b", "c")]
        if len(types) != 1:
            guard._deny(connection, "42704", "Q60_TYPE_SOURCE_DEPENDENCY_MISSING")
        type_oid = types[0]["typarray"] if field.array else types[0]["oid"]
        collation = types[0]["typcollation"]
    if not isinstance(type_oid, str) or type_oid == "0" or not isinstance(collation, str):
        guard._deny(connection, "55000", "Q60_TYPE_FIELD_BINDING_INVALID")
    assert isinstance(type_oid, str) and isinstance(collation, str)
    return type_oid, collation


def _row_types(connection: Connection, types: list[dict[str, JsonValue]], relation: dict[str, JsonValue],
               namespace: str, owner: str, name: str) -> tuple[str, str]:
    """参数为新增类型、关系及源身份；返回真实复合/数组OID；隐式对象集合或属性漂移抛 PG 拒绝。"""
    row = next((row for row in types if row["oid"] == relation["reltype"]), None)
    if len(types) != 2 or row is None:
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_IMPLICIT_TYPE_SET_MISMATCH")
    assert row is not None
    array = next((entry for entry in types if entry["oid"] == row["typarray"]), None)
    if array is None:
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_IMPLICIT_TYPE_SET_MISMATCH")
    assert array is not None
    _expect(connection, row, {"typname": name, "typnamespace": namespace, "typowner": owner, "typrelid": relation["oid"],
        "typtype": "c", "typcategory": "C", "typelem": "0", "typacl": None, "typnotnull": False,
        "typbasetype": "0", "typtypmod": -1, "typdefault": None, "typdefaultbin": None}, "composite")
    _expect(connection, array, {"typname": "_" + name, "typnamespace": namespace, "typowner": owner,
        "typrelid": "0", "typelem": row["oid"], "typtype": "b", "typcategory": "A", "typacl": None,
        "typbasetype": "0", "typnotnull": False}, "array")
    return guard._oid(row), guard._oid(array)


def _relation(connection: Connection, rows: list[dict[str, JsonValue]], name: str, namespace: str,
              owner: str, kind: str, columns: int, security: bool) -> dict[str, JsonValue]:
    """参数为新增关系与源属性；返回真实目录行；多对象、错误属主/种类/ACL/options抛 PG 拒绝。"""
    if len(rows) != 1:
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_RELATION_SET_MISMATCH")
    row = rows[0]
    _expect(connection, row, {"relname": name.split(".")[1], "relnamespace": namespace, "relowner": owner,
        "relkind": kind, "relpersistence": "p", "relacl": None, "reloptions": ["security_barrier=true"] if security else None,
        "relrowsecurity": False, "relforcerowsecurity": False, "relhasindex": False, "relhasrules": kind == "v",
        "relhastriggers": False, "relhassubclass": False, "relispartition": False, "relpartbound": None,
        "reltoastrelid": "0", "reloftype": "0", "reltablespace": "0", "relnatts": columns}, name)
    actual: JsonValue = connection.exec_driver_sql("SELECT to_regclass(%s)::oid::text", (name,)).scalar_one()
    if actual != row["oid"]:
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_IDENTITY_MISMATCH")
    return row


def _columns(connection: Connection, rows: list[dict[str, JsonValue]], relation: str,
             fields: tuple[tuple[str, str, int, str, int], ...]) -> None:
    """参数为实际列、关系OID及源独立字段；返回无；额外/漏列或属性漂移抛 PG 拒绝。"""
    if len(rows) != len(fields):
        guard._deny(connection, "55000", "Q60_TYPE_VIEW_COLUMN_SET_MISMATCH")
    for number, (row, field) in enumerate(zip(rows, fields, strict=True), 1):
        name, type_oid, modifier, collation, dimensions = field
        _expect(connection, row, {"attrelid": relation, "attnum": number, "attname": name, "atttypid": type_oid,
            "atttypmod": modifier, "attcollation": collation, "attndims": dimensions, "attnotnull": False,
            "attisdropped": False, "atthasdef": False, "atthasmissing": False, "attmissingval": None,
            "attidentity": "", "attgenerated": "", "attinhcount": 0, "attislocal": True, "attacl": None,
            "attoptions": None, "attfdwoptions": None}, name)


def _dependency_key(row: dict[str, JsonValue]) -> tuple[str, str, int, str, str, int, str]:
    """参数为依赖行；返回严格复合身份；非目录形状抛 ValueError。"""
    classid, objid, subid = row["classid"], row["objid"], row["objsubid"]
    refclassid, refobjid, refsubid, kind = row["refclassid"], row["refobjid"], row.get("refobjsubid", 0), row["deptype"]
    if not all(isinstance(value, str) for value in (classid, objid, refclassid, refobjid, kind)) or type(subid) is not int or type(refsubid) is not int:
        raise ValueError("Q60_TYPE_VIEW_DEPENDENCY_SHAPE")
    assert isinstance(classid, str) and isinstance(objid, str) and isinstance(refclassid, str) and isinstance(refobjid, str) and isinstance(kind, str)
    return classid, objid, subid, refclassid, refobjid, refsubid, kind


def _dependencies(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                  identities: frozenset[tuple[str, str]], expected: frozenset[tuple[str, str, int, str, str, int, str]],
                  owner: str, owned: frozenset[tuple[str, str]]) -> list[dict[str, JsonValue]]:
    """参数为完整前后像、新身份和源绑定依赖全集；返回新依赖行；缺失/额外边或旧依赖漂移抛 PG 拒绝。"""
    result: list[dict[str, JsonValue]] = []
    for key in _DEPENDENCIES:
        rows = guard._entries(after, key)
        old = [row for row in rows if (str(row["classid"]), str(row["objid"])) not in identities]
        if old != guard._entries(before, key):
            guard._deny(connection, "55000", "Q60_TYPE_VIEW_OLD_DEPENDENCY_CHANGED:" + key)
        added = [row for row in rows if (str(row["classid"]), str(row["objid"])) in identities]
        keys = [_dependency_key(row) for row in added]
        if len(set(keys)) != len(keys):
            guard._deny(connection, "55000", "Q60_TYPE_VIEW_DUPLICATE_DEPENDENCY")
        if key == "all_dependencies":
            if set(keys) != expected:
                guard._deny(connection, "55000", "Q60_TYPE_VIEW_DEPENDENCY_SET_MISMATCH:missing="
                            + str(sorted(expected - set(keys))) + ":extra=" + str(sorted(set(keys) - expected)))
            result = added
        elif key == "shared_dependencies":
            expected_shared = set() if owner == _BOOTSTRAP_SUPERUSER else {
                (classid, identity, 0, _ROLE, owner, 0, "o") for classid, identity in owned
            }
            if set(keys) != expected_shared:
                guard._deny(connection, "55000", "Q60_TYPE_VIEW_OWNER_DEPENDENCY_MISMATCH")
    return result


def _base_dependencies(relation: str, row_type: str, array: str, namespace: str, composite: bool) -> set[tuple[str, str, int, str, str, int, str]]:
    """参数为实际新OID和源schema；返回固定依赖结构；无预期异常。

    独立复合类型拥有承载关系，普通视图拥有行类型，两者内部依赖方向相反，不以实库新增边当作期望集合。
    """
    internal = (_CLASS, relation, 0, _TYPE, row_type, 0, "i") if composite else (_TYPE, row_type, 0, _CLASS, relation, 0, "i")
    return {(_TYPE, array, 0, _TYPE, row_type, 0, "i"), internal,
            ((_TYPE if composite else _CLASS), row_type if composite else relation, 0, _NAMESPACE, namespace, 0, "n")}


def _result(connection: Connection, witness: MigrationLockWitness, source: bytes, row: dict[str, JsonValue],
            types: list[dict[str, JsonValue]], columns: list[dict[str, JsonValue]], owner_name: str,
            dependencies: list[dict[str, JsonValue]], class_name: str, identity: str) -> dict[str, JsonValue]:
    """参数为已验证源及真实目录；返回runner验收记录；最终根锁漂移传播原异常。"""
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "source_semantics_match": True, "exact_object_delta": True,
            "source_sha256": sha256(source).hexdigest(), "classid": class_name, "oid": int(identity), "owner": row["relowner"],
            "owner_name": owner_name, "catalog_row": row, "column_rows": [entry for entry in columns],
            "row_type_rows": [entry for entry in types], "dependency_rows": [entry for entry in dependencies]}


def verify_created_type(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                        source: bytes) -> dict[str, JsonValue]:
    """参数为同根连接/锁、tableguard前像和原CREATE TYPE；返回真实OID/owner及验收结果；不支持或漂移抛PG拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = _compile_type(source)
        namespace, owner, owner_name = _context(connection, before, specification.name)
        after = tableguard.capture_table_catalog(connection, witness)
        delta = _delta(connection, before, after)
        relation = _relation(connection, delta["relations"], specification.name, namespace, owner, "c", len(specification.fields), False)
        relation_oid = guard._oid(relation)
        type_oid, array_oid = _row_types(connection, delta["types"], relation, namespace, owner, specification.name.split(".")[1])
        fields: list[tuple[str, str, int, str, int]] = []
        expected = _base_dependencies(relation_oid, type_oid, array_oid, namespace, True)
        for number, field in enumerate(specification.fields, 1):
            bound, collation = _resolve_field(connection, before, field)
            fields.append((field.name, bound, field.modifier, collation, int(field.array)))
            if not field.type_name.startswith("pg_catalog."):
                expected.add((_CLASS, relation_oid, number, _TYPE, bound, 0, "n"))
        _columns(connection, delta["columns"], relation_oid, tuple(fields))
        if delta["rules"]:
            guard._deny(connection, "55000", "Q60_TYPE_UNEXPECTED_RULES")
        identities = frozenset(((_CLASS, relation_oid), (_TYPE, type_oid), (_TYPE, array_oid)))
        dependencies = _dependencies(connection, before, after, identities, frozenset(expected), owner, frozenset(((_TYPE, type_oid),)))
        result = _result(connection, witness, source, relation, delta["types"], delta["columns"], owner_name,
                         dependencies, "pg_catalog.pg_type", type_oid)
        result["relation_oid"] = int(relation_oid)
        result["relation_row"] = relation
        result["catalog_row"] = next(row for row in delta["types"] if row["oid"] == type_oid)
        result["source_object"] = specification.name
        result["catalog"] = after
        return result
    except ValueError:
        guard._deny(connection, "0A000", "Q60_TYPE_SOURCE_SEMANTICS_UNSUPPORTED")
        raise AssertionError("unreachable")


def _view_fields(connection: Connection, before: dict[str, JsonValue], specification: ViewSource) -> tuple[tuple[tuple[str, str, int, str, int], ...], dict[str, str], dict[str, frozenset[int]]]:
    """参数为源视图与旧目录；返回独立绑定输出、别名OID和各表body列依赖；缺失/复杂类型抛PG拒绝。"""
    relation_oids: dict[str, str] = {}
    relation_columns: dict[str, dict[str, dict[str, JsonValue]]] = {}
    for qualified, alias in specification.relations:
        namespace, name = qualified.split(".")
        namespaces = [row for row in guard._entries(before, "namespaces") if row["nspname"] == namespace]
        if len(namespaces) != 1:
            guard._deny(connection, "42P01", "Q60_VIEW_SOURCE_RELATION_MISSING")
        relations = [row for row in guard._entries(before, "relations")
                     if row["relnamespace"] == namespaces[0]["oid"] and row["relname"] == name and row["relkind"] == "r"]
        if len(relations) != 1:
            guard._deny(connection, "42P01", "Q60_VIEW_SOURCE_RELATION_MISSING")
        relation = guard._oid(relations[0])
        relation_oids[alias] = relation
        relation_columns[alias] = {str(row["attname"]): row for row in guard._entries(before, "columns")
                                   if row["attrelid"] == relation and row["attisdropped"] is False
                                   and type(row["attnum"]) is int and row["attnum"] > 0}
    fields: list[tuple[str, str, int, str, int]] = []
    referenced: dict[str, set[int]] = {alias: set() for alias in relation_oids}
    for alias, column, output in specification.projections:
        columns = relation_columns[alias]
        if column not in columns:
            guard._deny(connection, "42703", "Q60_VIEW_SOURCE_COLUMN_MISSING")
        row = columns[column]
        type_oid, modifier, collation, dimensions, number = row["atttypid"], row["atttypmod"], row["attcollation"], row["attndims"], row["attnum"]
        if not isinstance(type_oid, str) or type(modifier) is not int or not isinstance(collation, str) or type(dimensions) is not int or type(number) is not int:
            raise ValueError("Q60_VIEW_SOURCE_COLUMN_SHAPE")
        fields.append((output, type_oid, modifier, collation, dimensions))
        referenced[alias].add(number)
    for left_alias, left_column, right_alias, right_column in specification.equalities:
        left = relation_columns[left_alias].get(left_column)
        right = relation_columns[right_alias].get(right_column)
        if left is None or right is None:
            guard._deny(connection, "42703", "Q60_VIEW_SOURCE_COLUMN_MISSING")
        assert left is not None and right is not None
        if (left["atttypid"], left["atttypmod"], left["attcollation"], left["attndims"]) != (
                right["atttypid"], right["atttypmod"], right["attcollation"], right["attndims"]):
            guard._deny(connection, "42804", "Q60_VIEW_JOIN_COLUMN_TYPE_MISMATCH")
        left_number, right_number = left["attnum"], right["attnum"]
        if type(left_number) is not int or type(right_number) is not int:
            raise ValueError("Q60_VIEW_SOURCE_COLUMN_SHAPE")
        referenced[left_alias].add(left_number)
        referenced[right_alias].add(right_number)
    if specification.predicate:
        alias, column, _ = specification.predicate
        columns = relation_columns[alias]
        if column not in columns:
            guard._deny(connection, "42703", "Q60_VIEW_SOURCE_COLUMN_MISSING")
        row = columns[column]
        kinds = connection.exec_driver_sql("SELECT t.typname::text FROM pg_catalog.pg_type t WHERE t.oid=%s::oid AND t.typnamespace='pg_catalog'::regnamespace", (str(row["atttypid"]),)).scalars().all()
        if len(kinds) != 1 or kinds[0] not in _TEXT_COMPARISON_TYPES:
            guard._deny(connection, "0A000", "Q60_VIEW_PREDICATE_TYPE_UNSUPPORTED")
        number = row["attnum"]
        assert type(number) is int
        referenced[alias].add(number)
    return tuple(fields), relation_oids, {alias: frozenset(numbers) for alias, numbers in referenced.items()}


def _view_definition(connection: Connection, witness: MigrationLockWitness, identity: str) -> bytes:
    """参数为实际视图OID；返回pg_catalog路径下实际query文本；读取或类型不符抛异常，恢复原search_path。"""
    path: JsonValue = connection.exec_driver_sql("SELECT current_setting('search_path')").scalar_one()
    if not isinstance(path, str):
        raise ValueError("Q60_VIEW_SEARCH_PATH_INVALID")
    connection.exec_driver_sql("SELECT set_config('search_path','pg_catalog',true)")
    try:
        result: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.pg_get_viewdef(%s::oid,true)", (identity,)).scalar_one()
        if not isinstance(result, str):
            raise ValueError("Q60_VIEW_QUERY_MISSING")
        return result.encode()
    finally:
        if witness._driver.info.transaction_status is TransactionStatus.INTRANS:
            connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (path,))


def verify_created_view(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                        source: bytes) -> dict[str, JsonValue]:
    """参数为同根连接/锁、tableguard前像和原CREATE VIEW；返回真实目录及query/body依赖验收；不支持或漂移抛PG拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = _compile_view(source)
        namespace, owner, owner_name = _context(connection, before, specification.name)
        fields, parents, referenced = _view_fields(connection, before, specification)
        after = tableguard.capture_table_catalog(connection, witness)
        delta = _delta(connection, before, after)
        relation = _relation(connection, delta["relations"], specification.name, namespace, owner, "v", len(fields), specification.security_barrier)
        identity = guard._oid(relation)
        row_type, array = _row_types(connection, delta["types"], relation, namespace, owner, specification.name.split(".")[1])
        _columns(connection, delta["columns"], identity, fields)
        actual = _compile_view_query(specification.name, _lex(_view_definition(connection, witness, identity)), specification.security_barrier)
        if actual != specification:
            guard._deny(connection, "55000", "Q60_VIEW_QUERY_SEMANTICS_MISMATCH")
        if len(delta["rules"]) != 1:
            guard._deny(connection, "55000", "Q60_VIEW_RULE_SET_MISMATCH")
        rule = delta["rules"][0]
        _expect(connection, rule, {"rulename": "_RETURN", "ev_class": identity, "ev_type": "1", "ev_enabled": "O", "is_instead": True, "ev_qual": "<>"}, "view_rule")
        rule_oid = guard._oid(rule)
        expected = _base_dependencies(identity, row_type, array, namespace, False)
        expected.add((_RULE, rule_oid, 0, _CLASS, identity, 0, "i"))
        expected.update((_RULE, rule_oid, 0, _CLASS, parents[alias], number, "n")
                        for alias, numbers in referenced.items() for number in numbers)
        identities = frozenset(((_CLASS, identity), (_TYPE, row_type), (_TYPE, array), (_RULE, rule_oid)))
        dependencies = _dependencies(connection, before, after, identities, frozenset(expected), owner, frozenset(((_CLASS, identity),)))
        result = _result(connection, witness, source, relation, delta["types"], delta["columns"], owner_name, dependencies, "pg_catalog.pg_class", identity)
        body: dict[str, JsonValue] = {"validation_status": "ran", "result": "pass", "source_semantics_match": True,
                          "parent_oids": {alias: int(identity) for alias, identity in parents.items()},
                          "column_numbers": {alias: [number for number in sorted(numbers)] for alias, numbers in referenced.items()},
                          "rule_oid": int(rule_oid)}
        if len(parents) == 1:
            alias = next(iter(parents))
            body["parent_oid"] = int(parents[alias])
            body["column_numbers"] = [number for number in sorted(referenced[alias])]
        result["body"] = body
        result["rule_rows"] = [rule]
        result["source_object"] = specification.name
        result["catalog"] = after
        return result
    except ValueError:
        guard._deny(connection, "0A000", "Q60_VIEW_SOURCE_SEMANTICS_UNSUPPORTED")
        raise AssertionError("unreachable")
