"""Q60 CHECK 的有界核心绑定前检；仅读目录，不执行源表达式或安装见证。"""

import hashlib
import json
from collections.abc import Mapping

from pglast.parser import ParseError
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from utils import q60_pg16_ast as ast
from utils import q60_pg_node_tree as native

CORE_DIGEST_KEY = "pg_core_bindings_sha256"
PARSE_ENV_KEY = "check_parse_environment"
_CORE = "pg_catalog"
_ENV_NAMES = (
    "DateStyle", "IntervalStyle", "TimeZone", "standard_conforming_strings",
    "client_encoding", "transform_null_equals", "server_version_num",
)
_FUNCTION_ARITIES = {"convert_to": 2, "octet_length": 1, "div": 2, "char_length": 1, "extract": 2}
_OPERATORS = frozenset({"~", "=", ">=", ">", "<>", "<=", "*", "+", "-", "<", "%"})
_IO_FIELDS = ("typinput", "typoutput", "typreceive", "typsend", "typmodin", "typmodout", "typanalyze", "typsubscript")
_SAFE_BASE_NAMES = frozenset({
    "uuid", "int8", "int4", "int2", "bool", "bytea", "text", "date", "timestamptz", "oid",
    "bpchar", "varchar", "numeric", "name", "interval", "json", "jsonb",
})
_PARENT_IDENTITY = ("oid", "relname", "relnamespace", "relowner", "relkind", "relpersistence", "relispartition", "reltype")
_RAW_TAGS = frozenset({
    "A_Const", "ColumnRef", "TypeCast", "FuncCall", "A_Expr", "BoolExpr", "NullTest",
    "BooleanTest", "CaseExpr", "CaseWhen", "CoalesceExpr", "A_ArrayExpr", "CollateClause",
    "List", "String", "Integer", "Float", "Boolean",
})


def _row_json(alias: str, regprocs: tuple[str, ...] = ()) -> str:
    """参数为内部固定别名及 regproc 字段；返回路径无关 JSON SQL；不接受外部 SQL。"""
    expression = f"pg_catalog.to_jsonb({alias})"
    if regprocs:
        entries = ",".join(f"'{field}',{alias}.{field}::pg_catalog.oid::pg_catalog.text" for field in regprocs)
        expression += f" OPERATOR(pg_catalog.||) pg_catalog.jsonb_build_object({entries})"
    return expression


def _core_rows(table: str, alias: str, namespace_field: str, regprocs: tuple[str, ...] = ()) -> str:
    """参数为固定核心表配置；返回按 OID 排序的 JSON 查询；无数据库副作用。"""
    return (
        f"(SELECT COALESCE(pg_catalog.jsonb_agg({_row_json(alias, regprocs)} ORDER BY {alias}.oid),"
        f"'[]'::pg_catalog.jsonb) FROM pg_catalog.{table} {alias} JOIN pg_catalog.pg_namespace n "
        f"ON n.oid OPERATOR(pg_catalog.=) {alias}.{namespace_field} "
        "WHERE n.nspname OPERATOR(pg_catalog.=) 'pg_catalog')"
    )


_TYPE_ROWS = _core_rows("pg_type", "t", "typnamespace", _IO_FIELDS)
_PROC_ROWS = _core_rows("pg_proc", "p", "pronamespace", ("prosupport",))
_OPERATOR_ROWS = _core_rows("pg_operator", "o", "oprnamespace", ("oprcode", "oprrest", "oprjoin"))
_COLLATION_ROWS = _core_rows("pg_collation", "c", "collnamespace")
_CORE_SQL = "SELECT pg_catalog.jsonb_build_object(" + ",".join((
    "'namespace',(SELECT pg_catalog.to_jsonb(n) FROM pg_catalog.pg_namespace n WHERE n.nspname OPERATOR(pg_catalog.=) 'pg_catalog')",
    "'types'," + _TYPE_ROWS, "'procedures'," + _PROC_ROWS,
    "'operators'," + _OPERATOR_ROWS, "'collations'," + _COLLATION_ROWS,
    """'casts',(SELECT COALESCE(pg_catalog.jsonb_agg(pg_catalog.to_jsonb(c) ORDER BY c.oid),'[]'::pg_catalog.jsonb)
       FROM pg_catalog.pg_cast c JOIN pg_catalog.pg_type s ON s.oid OPERATOR(pg_catalog.=) c.castsource
       JOIN pg_catalog.pg_type t ON t.oid OPERATOR(pg_catalog.=) c.casttarget
       JOIN pg_catalog.pg_namespace sn ON sn.oid OPERATOR(pg_catalog.=) s.typnamespace
       JOIN pg_catalog.pg_namespace tn ON tn.oid OPERATOR(pg_catalog.=) t.typnamespace
       WHERE sn.nspname OPERATOR(pg_catalog.=) 'pg_catalog' AND tn.nspname OPERATOR(pg_catalog.=) 'pg_catalog')""",
    """'database_semantics',(SELECT pg_catalog.jsonb_build_object(
       'encoding',d.encoding,'datlocprovider',d.datlocprovider,'datcollate',d.datcollate,
       'datctype',d.datctype,'daticulocale',d.daticulocale,'daticurules',d.daticurules,
       'datcollversion',d.datcollversion) FROM pg_catalog.pg_database d
       WHERE d.datname OPERATOR(pg_catalog.=) pg_catalog.current_database())""",
)) + ")::pg_catalog.text"
_ENV_SQL = "SELECT pg_catalog.jsonb_build_object(" + ",".join(
    f"'{name}',pg_catalog.current_setting('{name}')" for name in _ENV_NAMES
) + ")::pg_catalog.text"


def _read_json(connection: Connection, sql: str, parameters: Mapping[str, int] | None = None) -> JsonValue:
    """参数为连接、固定 SELECT 及整数参数；返回 JSON；PG 原错误传播，形状错抛 ValueError。"""
    raw = connection.exec_driver_sql(sql, parameters or {}).scalar_one()
    if not isinstance(raw, str):
        raise ValueError("Q60_CHECK_JSON_TEXT_REQUIRED")
    value: JsonValue = json.loads(raw)
    return value


def _digest(value: JsonValue) -> str:
    """参数为目录 JSON；返回完整规范 JSON 的 SHA256；不可编码值抛 ValueError。"""
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def read_core_binding_digest(conn: Connection) -> str:
    """参数为连接；返回核心完整目录及数据库排序语义摘要；PG 错误原码传播。

    包含核心 namespace/type/proc/operator/collation 和两端均核心的 cast；不包含事务年龄、
    统计或物理位置。regproc 字段强制 OID，避免 search_path 改变字符串表现。
    """
    return _digest(_read_json(conn, _CORE_SQL))


def read_parse_environment(conn: Connection) -> dict[str, JsonValue]:
    """参数为连接；返回七项解析环境字符串，不含路径；PG 错误传播，形状错抛 ValueError。"""
    environment = ast.record(_read_json(conn, _ENV_SQL))
    if set(environment) != set(_ENV_NAMES) or not all(isinstance(value, str) for value in environment.values()):
        raise ValueError("Q60_CHECK_PARSE_ENVIRONMENT_INVALID")
    return environment


def _validate_path(value: JsonValue) -> None:
    """参数为 current_schemas(true) 列表；返回空；非核心加末尾临时路径抛 ValueError。"""
    schemas = ast.array(value)
    if schemas == [_CORE]:
        return
    if len(schemas) == 2 and schemas[0] == _CORE and isinstance(schemas[1], str):
        suffix = schemas[1].removeprefix("pg_temp_")
        if schemas[1].startswith("pg_temp_") and suffix.isascii() and suffix.isdecimal():
            return
    raise ValueError("Q60_CHECK_UNSAFE_SEARCH_PATH")


def assert_safe_check_path(conn: Connection) -> None:
    """参数为连接；只读断言核心优先且仅可追加临时路径；不安全抛 ValueError，PG 错误传播。"""
    _validate_path(_read_json(conn, "SELECT pg_catalog.to_jsonb(pg_catalog.current_schemas(true))::pg_catalog.text"))


def _assert_facts(protected: dict[str, JsonValue], before: dict[str, JsonValue], digest: str, environment: dict[str, JsonValue]) -> None:
    """参数为双可信快照及当前事实；返回空；缺失、漂移或非 PG16 安全环境抛 ValueError。"""
    if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
        raise ValueError("Q60_CHECK_CORE_DIGEST_INVALID")
    for snapshot in (protected, before):
        if snapshot.get(CORE_DIGEST_KEY) != digest:
            raise ValueError("Q60_CHECK_CORE_BINDING_DRIFT")
        if snapshot.get(PARSE_ENV_KEY) != environment:
            raise ValueError("Q60_CHECK_PARSE_ENVIRONMENT_DRIFT")
    version = environment.get("server_version_num")
    if not isinstance(version, str) or not version.isascii() or not version.isdecimal() or not 160000 <= int(version) < 170000:
        raise ValueError("Q60_CHECK_PG16_REQUIRED")
    if environment.get("client_encoding") != "UTF8" or environment.get("standard_conforming_strings") != "on":
        raise ValueError("Q60_CHECK_UNSAFE_PARSE_ENVIRONMENT")


def _oid(value: JsonValue) -> int:
    """参数为目录 OID；返回非负整数；布尔值或非法表示抛 ValueError。"""
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    raise ValueError("Q60_CHECK_OID_REQUIRED")


def _rows(snapshot: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为快照及字段；返回目录行，空目录接受 null；缺字段或非法形状抛 ValueError。"""
    if key not in snapshot:
        raise ValueError("Q60_CHECK_CATALOG_FIELD_REQUIRED:" + key)
    value = snapshot[key]
    return [] if value is None else [ast.record(item) for item in ast.array(value)]


def _safe_type(type_oid: int, types: Mapping[int, dict[str, JsonValue]], procedures: frozenset[int], visited: frozenset[int] = frozenset()) -> None:
    """参数为类型及核心目录闭包；验证有界安全 base 或其真实数组；动态对象输入等越界抛 ValueError。"""
    row = types.get(type_oid)
    if row is None or type_oid in visited or row.get("typtype") != "b" or row.get("typisdefined") is not True or _oid(row.get("typrelid")) != 0:
        raise ValueError("Q60_CHECK_UNSAFE_TYPE:" + str(type_oid))
    for field in _IO_FIELDS:
        function_oid = _oid(row.get(field))
        if (field in {"typinput", "typoutput"} and function_oid == 0) or (function_oid and function_oid not in procedures):
            raise ValueError("Q60_CHECK_NONCORE_TYPE_IO")
    element_oid = _oid(row.get("typelem"))
    if row.get("typname") in _SAFE_BASE_NAMES:
        if element_oid:
            element = types.get(element_oid)
            if row.get("typname") != "name" or element is None or element.get("typname") != "char":
                raise ValueError("Q60_CHECK_NONARRAY_ELEMENT_TYPE")
        return
    if element_oid:
        element = types.get(element_oid)
        if element is None or _oid(element.get("typarray")) != type_oid:
            raise ValueError("Q60_CHECK_NONARRAY_ELEMENT_TYPE")
        _safe_type(element_oid, types, procedures, visited | {type_oid})
        return
    raise ValueError("Q60_CHECK_BASE_TYPE_NOT_ALLOWED:" + str(row.get("typname")))


def _names(value: JsonValue) -> tuple[str, ...]:
    """参数为原生 String 节点列表；返回精确保留大小写的名字；非法节点抛 ValueError。"""
    names: list[str] = []
    for item in ast.array(value):
        name = ast.record(ast.record(item).get("String")).get("sval")
        if not isinstance(name, str):
            raise ValueError("Q60_CHECK_NAME_REQUIRED")
        names.append(name)
    return tuple(names)


def _core_name(value: JsonValue) -> str:
    """参数为原生标识符；返回裸名或显式核心名；非核心限定抛 ValueError。"""
    names = _names(value)
    if len(names) == 1:
        return names[0]
    if len(names) == 2 and names[0] == _CORE:
        return names[1]
    raise ValueError("Q60_CHECK_NONCORE_QUALIFICATION")


def _validate_source_node(value: JsonValue, types: Mapping[int, dict[str, JsonValue]], procedures: frozenset[int], columns: frozenset[str], parent_names: tuple[str, str], collations: frozenset[str], evidence: dict[str, JsonValue]) -> None:
    """参数为原生树及可信目录；检查所有显式绑定源；越界抛 ValueError，未知树形由后续原生绑定器拒绝。"""
    if isinstance(value, list):
        for item in value:
            _validate_source_node(item, types, procedures, columns, parent_names, collations, evidence)
        return
    if not isinstance(value, dict):
        return
    for tag, content in value.items():
        if tag[:1].isupper() and tag not in _RAW_TAGS:
            raise ValueError("Q60_CHECK_RAW_NODE_NOT_ALLOWED:" + tag)
        if tag in {"FuncCall", "A_Expr", "TypeCast", "CollateClause", "ColumnRef"}:
            body = ast.record(content)
            if tag == "FuncCall":
                name = _core_name(body.get("funcname"))
                arguments = ast.array(body.get("args", []))
                if name not in _FUNCTION_ARITIES or len(arguments) != _FUNCTION_ARITIES[name]:
                    raise ValueError("Q60_CHECK_FUNCTION_NOT_ALLOWED:" + name)
                if any(body.get(field) for field in ("agg_order", "agg_filter", "over", "agg_star", "agg_distinct", "agg_within_group", "func_variadic")):
                    raise ValueError("Q60_CHECK_FUNCTION_DECORATION")
                ast.array(evidence["functions"]).append(name)
            elif tag == "A_Expr":
                name = _core_name(body.get("name"))
                kind = body.get("kind")
                if kind in {"AEXPR_BETWEEN", "AEXPR_NOT_BETWEEN", "AEXPR_BETWEEN_SYM", "AEXPR_NOT_BETWEEN_SYM"}:
                    if name != "BETWEEN":
                        raise ValueError("Q60_CHECK_BETWEEN_INVALID")
                elif name not in _OPERATORS:
                    raise ValueError("Q60_CHECK_OPERATOR_NOT_ALLOWED:" + name)
                ast.array(evidence["operators"]).append(name)
            elif tag == "TypeCast":
                type_name = ast.record(body.get("typeName"))
                name = _core_name(type_name.get("names"))
                matches = [row for row in types.values() if row.get("typname") == name]
                if len(matches) != 1 or type_name.get("setof") or type_name.get("pct_type"):
                    raise ValueError("Q60_CHECK_SOURCE_TYPE_NOT_FOUND:" + name)
                matched = matches[0]
                _safe_type(_oid(matched.get("oid")), types, procedures)
                if type_name.get("arrayBounds"):
                    _safe_type(_oid(matched.get("typarray")), types, procedures)
                ast.array(evidence["types"]).append(name)
            elif tag == "CollateClause":
                name = _core_name(body.get("collname"))
                if name not in collations:
                    raise ValueError("Q60_CHECK_NONCORE_COLLATION")
            else:
                names = _names(body.get("fields"))
                if not names or names[-1] not in columns or (len(names) > 1 and names[:-1] not in {(parent_names[1],), parent_names}):
                    raise ValueError("Q60_CHECK_COLUMN_NOT_BOUND")
        _validate_source_node(content, types, procedures, columns, parent_names, collations, evidence)


def preflight_check_source(conn: Connection, protected: dict[str, JsonValue], before: dict[str, JsonValue], parent: dict[str, JsonValue], expr: str) -> dict[str, JsonValue]:
    """参数为连接、原 I 根快照、DDL 前快照、父表行及原表达式；返回只读前检证据。

    要求核心事实双锚一致、新普通永久无继承父表、安全核心类型及五函数源闭包；不执行表达式。
    目录或源越界抛 ValueError；PG 错误原码传播。成功不是原生树绑定或安装验收。
    """
    assert_safe_check_path(conn)
    core = ast.record(_read_json(conn, _CORE_SQL))
    digest = _digest(core)
    environment = read_parse_environment(conn)
    _assert_facts(protected, before, digest, environment)
    parent_oid = _oid(parent.get("oid"))
    if not parent_oid or any(_oid(row.get("oid")) == parent_oid for row in _rows(protected, "relations")):
        raise ValueError("Q60_CHECK_PROTECTED_PARENT")
    trusted = [row for row in _rows(before, "relations") if _oid(row.get("oid")) == parent_oid]
    if len(trusted) != 1 or trusted[0] != parent:
        raise ValueError("Q60_CHECK_PARENT_NOT_TRUSTED")
    actual = ast.record(_read_json(conn, "SELECT pg_catalog.to_jsonb(c)::pg_catalog.text FROM pg_catalog.pg_class c WHERE c.oid OPERATOR(pg_catalog.=) %(oid)s", {"oid": parent_oid}))
    if any(actual.get(field) != parent.get(field) for field in _PARENT_IDENTITY) or actual.get("relkind") != "r" or actual.get("relpersistence") != "p" or actual.get("relispartition") is not False:
        raise ValueError("Q60_CHECK_PARENT_NOT_ORDINARY_PERMANENT")
    unsafe = _read_json(conn, """SELECT pg_catalog.jsonb_build_object(
       'events',EXISTS(SELECT FROM pg_catalog.pg_event_trigger WHERE evtenabled OPERATOR(pg_catalog.<>) 'D'),
       'inheritance',EXISTS(SELECT FROM pg_catalog.pg_inherits WHERE inhrelid OPERATOR(pg_catalog.=) %(oid)s OR inhparent OPERATOR(pg_catalog.=) %(oid)s))::pg_catalog.text""", {"oid": parent_oid})
    if ast.record(unsafe) != {"events": False, "inheritance": False}:
        raise ValueError("Q60_CHECK_EVENT_OR_INHERITANCE_NOT_ALLOWED")
    current_columns = ast.array(_read_json(conn, "SELECT COALESCE(pg_catalog.jsonb_agg(pg_catalog.to_jsonb(a) ORDER BY a.attnum),'[]'::pg_catalog.jsonb)::pg_catalog.text FROM pg_catalog.pg_attribute a WHERE a.attrelid OPERATOR(pg_catalog.=) %(oid)s", {"oid": parent_oid}))
    expected_columns = [row for row in _rows(before, "columns") if _oid(row.get("attrelid")) == parent_oid]
    expected_columns.sort(key=lambda row: int(str(row["attnum"])))
    if current_columns != expected_columns:
        raise ValueError("Q60_CHECK_PARENT_COLUMN_DRIFT")
    types = {_oid(row.get("oid")): row for row in _rows(core, "types")}
    procedures = frozenset(_oid(row.get("oid")) for row in _rows(core, "procedures"))
    collation_oids = frozenset(_oid(row.get("oid")) for row in _rows(core, "collations"))
    live_columns: set[str] = set()
    for column in expected_columns:
        if int(str(column["attnum"])) > 0 and column.get("attisdropped") is False:
            _safe_type(_oid(column.get("atttypid")), types, procedures)
            if _oid(column.get("attcollation")) not in collation_oids | {0}:
                raise ValueError("Q60_CHECK_NONCORE_COLUMN_COLLATION")
            name = column.get("attname")
            if not isinstance(name, str):
                raise ValueError("Q60_CHECK_COLUMN_NAME_REQUIRED")
            live_columns.add(name)
    namespaces = _rows(before, "namespaces")
    schema_names = [row.get("nspname") for row in namespaces if row.get("oid") == parent.get("relnamespace")]
    relation_name = parent.get("relname")
    if len(schema_names) != 1 or not isinstance(schema_names[0], str) or not isinstance(relation_name, str):
        raise ValueError("Q60_CHECK_PARENT_NAMESPACE_REQUIRED")
    evidence: dict[str, JsonValue] = {"functions": [], "operators": [], "types": []}
    try:
        tree = ast.expression_tree(expr)
    except ParseError as error:
        raise ValueError("Q60_CHECK_SOURCE_PARSE_FAILED") from error
    collations = frozenset(str(row["collname"]) for row in _rows(core, "collations"))
    _validate_source_node(tree, types, procedures, frozenset(live_columns), (schema_names[0], relation_name), collations, evidence)
    evidence.update({CORE_DIGEST_KEY: digest, PARSE_ENV_KEY: environment, "parent_oid": parent_oid,
                     "source_sha256": hashlib.sha256(expr.encode("utf-8")).hexdigest(),
                     "source_preflight_passed": True, "native_bindings_verified": False,
                     "sql_executed_read_only": True, "installable": False})
    return evidence


def _validate_native_catalog(tree: dict[str, JsonValue], bindings: dict[str, JsonValue], core: dict[str, JsonValue], columns: list[dict[str, JsonValue]]) -> None:
    """参数为严格原生树、引用清单、已锚定核心目录及可信父列；返回空；非核心绑定或 VAR 漂移抛 ValueError。"""
    types = {_oid(row.get("oid")): row for row in _rows(core, "types")}
    catalog_oids = {
        "pg_type": frozenset(types),
        "pg_proc": frozenset(_oid(row.get("oid")) for row in _rows(core, "procedures")),
        "pg_operator": frozenset(_oid(row.get("oid")) for row in _rows(core, "operators")),
        "pg_collation": frozenset(_oid(row.get("oid")) for row in _rows(core, "collations")),
    }
    unique_types: set[int] = set()
    for reference in _rows(bindings, "oid_references"):
        catalog = reference.get("catalog")
        oid = _oid(reference.get("oid"))
        if not isinstance(catalog, str) or catalog not in catalog_oids or oid not in catalog_oids[catalog]:
            raise ValueError("Q60_CHECK_NATIVE_NONCORE_BINDING:" + str(reference.get("path")))
        if catalog == "pg_type":
            unique_types.add(oid)
    for type_oid in sorted(unique_types):
        _safe_type(type_oid, types, catalog_oids["pg_proc"])
    parent_columns = {
        int(str(column["attnum"])): column for column in columns
        if int(str(column["attnum"])) > 0 and column.get("attisdropped") is False
    }
    for variable in _rows(bindings, "vars"):
        fields = ast.record(variable.get("fields"))
        attnum = fields.get("varattno")
        if type(attnum) is not int or attnum <= 0 or attnum not in parent_columns:
            raise ValueError("Q60_CHECK_NATIVE_VAR_ATTRIBUTE")
        column = parent_columns[attnum]
        if (any(type(fields.get(field)) is not int for field in ("varno", "varnosyn", "varlevelsup", "varattnosyn", "vartype", "vartypmod", "varcollid"))
                or fields.get("varno") != 1 or fields.get("varnosyn") != 1
                or fields.get("varlevelsup") != 0 or fields.get("varattnosyn") != attnum
                or fields.get("varnullingrels") != {"kind": "bitmapset", "members": []}
                or fields.get("vartype") != _oid(column.get("atttypid"))
                or fields.get("vartypmod") != column.get("atttypmod")
                or fields.get("varcollid") != _oid(column.get("attcollation"))):
            raise ValueError("Q60_CHECK_NATIVE_VAR_BINDING_DRIFT")
    operators = {_oid(row.get("oid")): row for row in _rows(core, "operators")}
    _validate_native_nodes(tree, types, operators)


def _validate_native_nodes(tree: dict[str, JsonValue], types: Mapping[int, dict[str, JsonValue]], operators: Mapping[int, dict[str, JsonValue]]) -> None:
    """参数为严格节点及核心类型/运算符；递归检查必需 OID、实现关联和 CONST ABI；不一致抛 ValueError。"""
    fields = ast.record(tree.get("fields"))
    for field, value in fields.items():
        catalog = native._OID_FIELDS.get(field)
        if catalog in {"pg_type", "pg_operator"} and _oid(value) == 0:
            raise ValueError("Q60_CHECK_NATIVE_REQUIRED_OID_ZERO")
    if "funcid" in fields and _oid(fields["funcid"]) == 0:
        raise ValueError("Q60_CHECK_NATIVE_REQUIRED_OID_ZERO")
    if "opno" in fields:
        operator = operators.get(_oid(fields["opno"]))
        if operator is None or _oid(fields.get("opfuncid")) != _oid(operator.get("oprcode")):
            raise ValueError("Q60_CHECK_NATIVE_OPERATOR_IMPLEMENTATION")
    if tree.get("tag") == "CONST":
        row = types.get(_oid(fields.get("consttype")))
        if row is None or fields.get("constlen") != row.get("typlen") or fields.get("constbyval") != row.get("typbyval"):
            raise ValueError("Q60_CHECK_NATIVE_CONST_ABI_DRIFT")
    for value in fields.values():
        if isinstance(value, dict) and "tag" in value:
            _validate_native_nodes(value, types, operators)
        elif isinstance(value, list):
            for child in value:
                if isinstance(child, dict) and "tag" in child:
                    _validate_native_nodes(child, types, operators)


def validate_native_bindings(conn: Connection, protected: dict[str, JsonValue], before: dict[str, JsonValue], parent: dict[str, JsonValue], tree: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为连接、双可信快照、父表及 Parfit 原生树；返回逐引用核心绑定证据。

    只读核对双锚摘要、解析环境、每个类型/过程/运算符/排序 OID 及父列 VAR；
    不执行正文、不证明 actual/source 等价或安装完成。越界抛 ValueError，PG 错误原码传播。
    """
    assert_safe_check_path(conn)
    core = ast.record(_read_json(conn, _CORE_SQL))
    digest = _digest(core)
    environment = read_parse_environment(conn)
    _assert_facts(protected, before, digest, environment)
    parent_oid = _oid(parent.get("oid"))
    if not parent_oid or any(_oid(row.get("oid")) == parent_oid for row in _rows(protected, "relations")):
        raise ValueError("Q60_CHECK_PROTECTED_PARENT")
    trusted = [row for row in _rows(before, "relations") if _oid(row.get("oid")) == parent_oid]
    if trusted != [parent]:
        raise ValueError("Q60_CHECK_PARENT_NOT_TRUSTED")
    bindings = native.native_tree_bindings(tree)
    columns = [row for row in _rows(before, "columns") if _oid(row.get("attrelid")) == parent_oid]
    _validate_native_catalog(tree, bindings, core, columns)
    return {"native_bindings_verified": True, "authority_verified": True,
            "oid_references": bindings["oid_references"], "vars": bindings["vars"],
            CORE_DIGEST_KEY: digest, PARSE_ENV_KEY: environment, "parent_oid": parent_oid,
            "sql_executed_read_only": True, "installable": False}
