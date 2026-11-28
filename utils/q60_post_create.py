"""Q60 真实创建后守卫：读取实际身份与目录，校验函数原文/属性/依赖，失败由原根事务回滚。"""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from psycopg.pq import TransactionStatus
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_install_order as order
from utils.check_q60_acl_resolution import _split
from utils import q60_pg16_ast as native_ast

_DEFAULT_COST = 100.0
_DEFAULT_SET_ROWS = 1000.0
_SCALAR_INPUT_TYPES = frozenset(("smallint", "integer", "bigint", "boolean", "text",
    "pg_catalog.int2", "pg_catalog.int4", "pg_catalog.int8", "pg_catalog.bool", "pg_catalog.text"))
_BODY = re.compile(rb"\bAS\s+(\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$)(.*?)\1\s*;\s*$", re.S | re.I)
_SET = re.compile(r"\bSET\s+([A-Za-z_][A-Za-z_0-9]*)\s*(?:=|TO)\s*(.*?)(?=\bSET\s+|$)", re.S | re.I)
_SNAPSHOT = """WITH ns AS (
 SELECT oid FROM pg_catalog.pg_namespace WHERE nspname !~ '^pg_' AND nspname<>'information_schema'
), rels AS (SELECT oid FROM pg_catalog.pg_class WHERE relnamespace IN(SELECT oid FROM ns))
SELECT pg_catalog.jsonb_build_object(
 'namespaces',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(n) ORDER BY n.oid) FROM pg_catalog.pg_namespace n WHERE n.oid IN(SELECT oid FROM ns)),
 'relations',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(c) ORDER BY c.oid) FROM pg_catalog.pg_class c WHERE c.oid IN(SELECT oid FROM rels)),
 'columns',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(a) ORDER BY a.attrelid,a.attnum) FROM pg_catalog.pg_attribute a WHERE a.attrelid IN(SELECT oid FROM rels)),
 'defaults',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(a) ORDER BY a.oid) FROM pg_catalog.pg_attrdef a WHERE a.adrelid IN(SELECT oid FROM rels)),
 'constraints',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(c) ORDER BY c.oid) FROM pg_catalog.pg_constraint c WHERE c.connamespace IN(SELECT oid FROM ns)),
 'indexes',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(i) ORDER BY i.indexrelid) FROM pg_catalog.pg_index i WHERE i.indrelid IN(SELECT oid FROM rels)),
 'types',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(t) ORDER BY t.oid) FROM pg_catalog.pg_type t WHERE t.typnamespace IN(SELECT oid FROM ns)),
 'routines',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(p) ORDER BY p.oid) FROM pg_catalog.pg_proc p WHERE p.pronamespace IN(SELECT oid FROM ns)),
 'policies',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(p) ORDER BY p.oid) FROM pg_catalog.pg_policy p WHERE p.polrelid IN(SELECT oid FROM rels)),
 'triggers',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(t) ORDER BY t.oid) FROM pg_catalog.pg_trigger t WHERE t.tgrelid IN(SELECT oid FROM rels)),
 'rules',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(r) ORDER BY r.oid) FROM pg_catalog.pg_rewrite r WHERE r.ev_class IN(SELECT oid FROM rels)),
 'roles',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(r) ORDER BY r.oid) FROM pg_catalog.pg_roles r),
 'members',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(m) ORDER BY m.roleid,m.member,m.grantor) FROM pg_catalog.pg_auth_members m),
 'default_acl',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(a) ORDER BY a.oid) FROM pg_catalog.pg_default_acl a),
 'event_triggers',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(t) ORDER BY t.oid) FROM pg_catalog.pg_event_trigger t),
 'extensions',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(e) ORDER BY e.oid) FROM pg_catalog.pg_extension e),
 'languages',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(l) ORDER BY l.oid) FROM pg_catalog.pg_language l),
 'operators',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(o) ORDER BY o.oid) FROM pg_catalog.pg_operator o WHERE o.oprnamespace IN(SELECT oid FROM ns)),
 'collations',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(c) ORDER BY c.oid) FROM pg_catalog.pg_collation c WHERE c.collnamespace IN(SELECT oid FROM ns)),
 'dependencies',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(d) ORDER BY d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,d.refobjsubid,d.deptype)
  FROM pg_catalog.pg_depend d WHERE (d.classid='pg_catalog.pg_proc'::regclass AND d.objid IN(SELECT oid FROM pg_catalog.pg_proc WHERE pronamespace IN(SELECT oid FROM ns)))
  OR (d.classid='pg_catalog.pg_class'::regclass AND d.objid IN(SELECT oid FROM rels))),
 'shared_dependencies',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(d) ORDER BY d.dbid,d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,d.deptype)
  FROM pg_catalog.pg_shdepend d WHERE d.dbid=(SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database())),
 'head',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(v) ORDER BY v.version_num) FROM public.alembic_version v),
 'm3_head',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(v) ORDER BY v.version_num) FROM dayu_human_session_v1.alembic_version v),
 'history',(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(h) ORDER BY h.receipt_id) FROM public.dayu_migration_authority_receipts_v1 h)
)::text"""


@dataclass(frozen=True)
class FunctionSource:
    """源 DDL 的可验证函数语义；不含预测 OID 或数据库采样期望值。"""

    signature: str
    body: str
    header: str
    language: str
    result: str
    returns_set: bool
    security_definer: bool
    strict: bool
    volatility: str
    parallel: str
    cost: float
    rows: float
    argument_names: tuple[str, ...] | None
    leakproof: bool
    input_types: tuple[str, ...]
    table_columns: tuple[tuple[str, str], ...]


def _native_text(value: JsonValue) -> str:
    """参数为 PG16 原生 AST 文本节点值；返回文本；形状错误抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_POST_CREATE_NATIVE_TEXT_REQUIRED")
    return value


def _native_type_name(value: JsonValue) -> str:
    """参数为 PG16 TypeName；返回可交给 to_regtype 的无 typmod 类型名；未知形状抛 ValueError。

    pg_proc 不保存函数返回类型的 typmod；因此这里保留原生解析后的基类型/数组维度，
    不伪造一个目录中并不存在的返回 typmod 字段。
    """
    node = native_ast.record(value)
    if node.get("pct_type"):
        raise ValueError("Q60_POST_CREATE_RETURN_PERCENT_TYPE_UNSUPPORTED")
    names = tuple(_native_text(native_ast.record(native_ast.record(item)["String"])["sval"])
        for item in native_ast.array(node.get("names", [])))
    if not names:
        raise ValueError("Q60_POST_CREATE_RETURN_TYPE_REQUIRED")
    bounds = native_ast.array(node.get("arrayBounds", []))
    for bound in bounds:
        integer = native_ast.record(native_ast.record(bound)["Integer"]).get("ival")
        if integer != -1:
            raise ValueError("Q60_POST_CREATE_RETURN_ARRAY_BOUND_UNSUPPORTED")
    return ".".join(names) + "[]" * len(bounds)


def _native_function_abi(source: bytes) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """参数为单条 CREATE FUNCTION；返回输入类型与 TABLE 输出列；模式/缺名/默认值抛 ValueError。"""
    tree = native_ast.parse_statement(source)
    if set(tree) != {"CreateFunctionStmt"}:
        raise ValueError("Q60_POST_CREATE_NATIVE_FUNCTION_REQUIRED")
    node = native_ast.record(tree["CreateFunctionStmt"])
    if node.get("replace") or node.get("is_procedure") or node.get("sql_body"):
        raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
    inputs: list[str] = []
    outputs: list[tuple[str, str]] = []
    for value in native_ast.array(node.get("parameters", [])):
        parameter = native_ast.record(native_ast.record(value)["FunctionParameter"])
        if parameter.get("defexpr") is not None:
            raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
        mode = parameter.get("mode")
        type_name = _native_type_name(parameter["argType"])
        if mode in ("FUNC_PARAM_DEFAULT", "FUNC_PARAM_IN"):
            inputs.append(type_name)
        elif mode == "FUNC_PARAM_TABLE":
            name = _native_text(parameter.get("name"))
            if not name:
                raise ValueError("Q60_POST_CREATE_TABLE_COLUMN_NAME_REQUIRED")
            outputs.append((name, type_name))
        else:
            raise ValueError("Q60_POST_CREATE_PARAMETER_MODE_UNSUPPORTED")
    return tuple(inputs), tuple(outputs)


@dataclass(frozen=True)
class CreatedFunction:
    """实际创建后读出的类/OID及已完成检查摘要；不是 F0 I 或正式安装回执。"""

    class_name: str
    oid: int
    source_sha256: str
    catalog_sha256: str
    dependency_count: int


def _deny(connection: Connection, code: str, message: str) -> None:
    """参数为原连接、SQLSTATE及错误文本；无正常返回；产生真实 PG 异常并要求调用方全根回滚。"""
    if re.fullmatch(r"[A-Z0-9]{5}", code) is None or "$q60_failure$" in message or "\x00" in message:
        raise ValueError("Q60_POST_CREATE_DIAGNOSTIC_INVALID")
    literal = message.replace("'", "''")
    connection.exec_driver_sql(f"DO $q60_failure$ BEGIN RAISE EXCEPTION USING ERRCODE='{code}',MESSAGE='{literal}'; END $q60_failure$;",
                               execution_options={"no_parameters": True})
    raise AssertionError("PostgreSQL must reject the failed postcondition")


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """参数为实际 JSON；返回对象；类型错误抛 ValueError。"""
    if not isinstance(value, dict):
        raise ValueError("Q60_POST_CREATE_CATALOG_SHAPE")
    return value


def _entries(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为目录与集合键；返回行列表，SQL空集合转空列表；错误形状抛 ValueError。"""
    return [] if document[key] is None else order.rows(document, key)


def _oid(row: dict[str, JsonValue], key: str = "oid") -> str:
    """参数为 PG JSON 行及 OID 键；返回 PG 原生十进制文本；非 OID 形状抛 ValueError。"""
    value = row[key]
    if not isinstance(value, str) or re.fullmatch(r"[1-9][0-9]*", value) is None:
        raise ValueError("Q60_POST_CREATE_OID_INVALID")
    return value


def capture_catalog(connection: Connection, witness: MigrationLockWitness) -> dict[str, JsonValue]:
    """参数为真实原根事务和锁；返回目录/权限/头/历史投影；准入或读取失败抛原异常。"""
    assert_migration_lock(connection, witness)
    path: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    if not isinstance(path, str):
        raise ValueError("Q60_POST_CREATE_PATH_INVALID")
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog',true)")
    try:
        raw: JsonValue = connection.exec_driver_sql(_SNAPSHOT, execution_options={"no_parameters": True}).scalar_one()
    finally:
        if witness._driver.info.transaction_status is TransactionStatus.INTRANS:
            connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (path,))
    if not isinstance(raw, str):
        raise ValueError("Q60_POST_CREATE_CATALOG_SHAPE")
    result: JsonValue = json.loads(raw)
    assert_migration_lock(connection, witness)
    return _record(result)


def compile_function_source(source: bytes) -> FunctionSource:
    """参数为原始单条 CREATE FUNCTION；返回语义约束，不查询依赖；未支持语法抛 ValueError。"""
    parts = order.tokens(source)
    unit = order.Unit("source", "source.sql", 0, len(source), source, "candidate")
    description = order.describe(unit)
    body_match = _BODY.search(source)
    if parts[:2] != ("create", "function") or parts.count(";") != 1 or description.kind != "function" or body_match is None:
        raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
    header = source[:body_match.start()].decode()
    header_parts = order.tokens(header.encode())
    if any(token in header_parts for token in ("default", "variadic", "inout", "out", "window", "support", "transform")):
        raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
    language = re.search(r"\bLANGUAGE\s+(sql|plpgsql)\b", header, re.I)
    returns = re.search(r"\bRETURNS\s+(.*?)(?=\bLANGUAGE\b|\bIMMUTABLE\b|\bSTABLE\b|\bVOLATILE\b|\bSECURITY\b|\bSET\b)", header, re.S | re.I)
    if language is None or returns is None:
        raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
    input_types, table_columns = _native_function_abi(source)
    result_declaration = " ".join(returns[1].split())
    returns_set = result_declaration.lower().startswith("setof ") or bool(table_columns)
    if table_columns:
        if not result_declaration.lower().startswith("table"):
            raise ValueError("Q60_POST_CREATE_TABLE_ABI_MISMATCH")
        if len(table_columns) > 1:
            result = "pg_catalog.record"
        else:
            _, result = next(iter(table_columns))
    else:
        result = result_declaration[len("setof "):] if result_declaration.lower().startswith("setof ") else result_declaration
        result = order._argument_type(list(order.tokens(result.encode())), False)
        if not result:
            raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
    volatility = "i" if "immutable" in header_parts else "s" if "stable" in header_parts else "v"
    parallel_match = re.search(r"\bPARALLEL\s+(SAFE|UNSAFE|RESTRICTED)\b", header, re.I)
    parallel = {"safe": "s", "unsafe": "u", "restricted": "r"}[parallel_match[1].lower()] if parallel_match else "u"
    cost = re.search(r"\bCOST\s+([0-9.]+)", header, re.I)
    rows = re.search(r"\bROWS\s+([0-9.]+)", header, re.I)
    first = header_parts.index("(")
    depth = 1
    end = first + 1
    while depth:
        depth += (header_parts[end] == "(") - (header_parts[end] == ")")
        end += 1
    arguments = header_parts[first + 1:end - 1]
    names: list[str] = []
    for group in _split(arguments) if arguments else ():
        if not group:
            raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
        values = list(group[1:]) if group[0] == "in" else list(group)
        if not values:
            raise ValueError("Q60_POST_CREATE_SOURCE_UNSUPPORTED")
        named = len(values) > 1 and values[1] not in (".", "(", "[", "with", "without", "varying", "precision")
        names.append(values[0] if named else "")
    return FunctionSource(description.target, body_match[2].decode(), header, language[1].lower(), result,
        returns_set, bool(re.search(r"\bSECURITY\s+DEFINER\b", header, re.I)),
        "strict" in header_parts or bool(re.search(r"\bRETURNS\s+NULL\s+ON\s+NULL\s+INPUT\b", header, re.I)),
        volatility, parallel, float(cost[1]) if cost else _DEFAULT_COST,
        float(rows[1]) if rows else _DEFAULT_SET_ROWS if returns_set else 0.0, tuple(names) if any(names) else None,
        "leakproof" in header_parts and not bool(re.search(r"\bNOT\s+LEAKPROOF\b", header, re.I)),
        input_types, table_columns)


def _configs(connection: Connection, specification: FunctionSource) -> list[JsonValue] | None:
    """参数为连接及源属性；返回按源语序规范化的 PG 配置；未知表达式抛 ValueError。"""
    result: list[JsonValue] = []
    for setting in _SET.finditer(specification.header):
        name = setting[1]
        value = setting[2].strip()
        canonical: JsonValue = connection.exec_driver_sql("SELECT name FROM pg_catalog.pg_settings WHERE pg_catalog.lower(name)=pg_catalog.lower(%s)", (name,)).scalar_one_or_none()
        if not isinstance(canonical, str):
            raise ValueError("Q60_POST_CREATE_CONFIG_UNSUPPORTED")
        if value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        if canonical == "search_path":
            identifiers = [part.strip() for part in value.split(",")]
            if any(re.fullmatch(r"[a-z_][a-z_0-9]*", part) is None for part in identifiers):
                raise ValueError("Q60_POST_CREATE_CONFIG_UNSUPPORTED")
            value = ", ".join(identifiers)
        result.append(canonical + "=" + value)
    return result or None


def _assert_catalog_delta(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                          specification: FunctionSource) -> tuple[dict[str, JsonValue], int]:
    """参数为实际前后像和源语义；返回唯一新函数及实际 OID；额外/缺少/替换对象抛 PG 异常。"""
    old = {_oid(row): row for row in _entries(before, "routines")}
    current_rows = _entries(after, "routines")
    current = {_oid(row): row for row in current_rows}
    added = current.keys() - old.keys()
    if len(current) != len(current_rows) or len(added) != 1 or any(current.get(identity) != row for identity, row in old.items()):
        _deny(connection, "55000", "Q60_POST_CREATE_OBJECT_SET_MISMATCH")
    actual_oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::bigint", (specification.signature,)).scalar_one()
    if type(actual_oid) is not int or str(actual_oid) not in added:
        _deny(connection, "55000", "Q60_POST_CREATE_IDENTITY_MISMATCH")
    assert type(actual_oid) is int
    for key in before:
        if key == "routines":
            continue
        if key in ("dependencies", "shared_dependencies"):
            baseline = _entries(before, key)
            filtered = [row for row in _entries(after, key) if not (
                row["classid"] == "1255" and row["objid"] == str(actual_oid))]
            if filtered != baseline:
                _deny(connection, "55000", "Q60_POST_CREATE_UNEXPECTED_DEPENDENCY_MUTATION")
        elif after.get(key) != before[key]:
            _deny(connection, "55000", "Q60_POST_CREATE_UNEXPECTED_CATALOG_MUTATION:" + key)
    return current[str(actual_oid)], actual_oid


def _assert_function_semantics(connection: Connection, row: dict[str, JsonValue], specification: FunctionSource) -> None:
    """参数为实际目录行和源语义；返回无；正文、属主、权限或属性不符抛真实 PG 异常。"""
    owner: JsonValue = connection.exec_driver_sql("SELECT oid::bigint FROM pg_catalog.pg_roles WHERE rolname=session_user").scalar_one()
    result_name = specification.result
    if "." not in result_name:
        result_name = "pg_catalog." + result_name
    result: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid::bigint", (result_name,)).scalar_one()
    language: JsonValue = connection.exec_driver_sql("SELECT oid::bigint FROM pg_catalog.pg_language WHERE lanname=%s", (specification.language,)).scalar_one()
    input_oids: list[JsonValue] = []
    for name in specification.input_types:
        input_oid: JsonValue = connection.exec_driver_sql(
            "SELECT pg_catalog.to_regtype(%s)::oid::text", (name,)).scalar_one()
        if not isinstance(input_oid, str):
            raise ValueError("Q60_POST_CREATE_INPUT_TYPE_MISSING")
        input_oids.append(input_oid)
    output_oids: list[JsonValue] = []
    for _, type_name in specification.table_columns:
        output_oid: JsonValue = connection.exec_driver_sql(
            "SELECT pg_catalog.to_regtype(%s)::oid::text", (type_name,)).scalar_one()
        if not isinstance(output_oid, str):
            raise ValueError("Q60_POST_CREATE_OUTPUT_TYPE_MISSING")
        output_oids.append(output_oid)
    table_names: list[JsonValue] = [name for name, _ in specification.table_columns]
    all_names: list[JsonValue] = ([name for name in specification.argument_names] if specification.argument_names else
        [""] * len(specification.input_types)) + table_names
    scalar_names: list[JsonValue] | None = None
    if specification.argument_names:
        scalar_names = []
        scalar_names.extend(specification.argument_names)
    argument_modes: list[JsonValue] | None = None
    if specification.table_columns:
        argument_modes = []
        argument_modes.extend("i" for _ in input_oids)
        argument_modes.extend("t" for _ in output_oids)
    expected: dict[str, JsonValue] = {"prosrc": specification.body, "proowner": str(owner),
        "prorettype": str(result), "prolang": str(language), "prosecdef": specification.security_definer,
        "proisstrict": specification.strict, "provolatile": specification.volatility, "proparallel": specification.parallel,
        "proretset": specification.returns_set, "prokind": "f", "procost": specification.cost, "prorows": specification.rows,
        "proargnames": all_names if specification.table_columns else scalar_names,
        "proleakproof": specification.leakproof, "probin": None, "protrftypes": None,
        "proconfig": _configs(connection, specification), "proargdefaults": None, "pronargdefaults": 0,
        "provariadic": "0", "proallargtypes": input_oids + output_oids if specification.table_columns else None,
        "proargmodes": argument_modes,
        "prosqlbody": None}
    for key, value in expected.items():
        if row.get(key) != value:
            _deny(connection, "55000", "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:" + key)
    if row["proacl"] is not None:
        _deny(connection, "55000", "Q60_POST_CREATE_DEFAULT_ACL_MISMATCH")
    if connection.exec_driver_sql("SELECT prosupport::oid::bigint FROM pg_catalog.pg_proc WHERE oid=%s", (int(_oid(row)),)).scalar_one() != 0:
        _deny(connection, "55000", "Q60_POST_CREATE_SOURCE_SEMANTICS_MISMATCH:prosupport")


def sql_body_nodes(body: str) -> tuple[tuple[str, dict[str, JsonValue]], ...]:
    """参数为 SQL 正文；返回 PG16 AST 的真实节点及字段；非法或多语句正文抛解析异常。

    WHERE、JOIN/USING 和 CTE 是语法字段；RowExpr 不是调用，EXTRACT 由 PG 规范为 FuncCall。
    此处只分类，不将原始语法树误当作已完成类型推导的查询树。
    """
    pending: list[JsonValue] = [native_ast.parse_statement(body.encode())]
    result: list[tuple[str, dict[str, JsonValue]]] = []
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(reversed(value))
        elif isinstance(value, dict):
            for key, child in value.items():
                if isinstance(child, dict):
                    if key == "typeName":
                        result.append(("TypeName", child))
                    elif key[:1].isupper():
                        result.append((key, child))
                pending.append(child)
    return tuple(result)


def _ast_names(value: JsonValue) -> tuple[str, ...]:
    """参数为 AST String 列表；返回精确保留大小写的名字；节点形状错误抛 ValueError。"""
    return tuple(_native_text(native_ast.record(native_ast.record(item)["String"])["sval"])
                 for item in native_ast.array(value))


def _quoted_name(names: tuple[str, ...]) -> str:
    """参数为 AST 标识符各段；返回目录输入用引用名；空名抛 ValueError。"""
    if not names:
        raise ValueError("Q60_BODY_AST_NAME_REQUIRED")
    return ".".join('"' + name.replace('"', '""') + '"' for name in names)


def verify_body_dependencies(connection: Connection, specification: FunctionSource,
                             bindings: Mapping[str, tuple[str, ...]]) -> int:
    """参数为连接、源函数与冻结签名图；返回完整验后的依赖数；缺失或语义未覆盖以 PG 拒绝。

    SQL 使用 PG16 AST，目录探测只来自真实调用、类型和关系节点。调用点重载/隐式转换、
    CTE 作用域及查询关系绑定尚无完整证明，因此这些正文即使目录存在也必须以 0A000 拒绝。
    仅无外部绑定的闭合标量子集可通过；实际 CREATE 的目录差量仍由上层独立核对。
    """
    if specification.language != "sql":
        return _verify_plpgsql_dependencies(connection, specification, bindings)
    nodes = sql_body_nodes(specification.body)
    ctes = {_native_text(node["ctename"]) for kind, node in nodes if kind == "CommonTableExpr"}
    requires_binding = False
    for kind, node in nodes:
        if kind == "FuncCall":
            names = _ast_names(node["funcname"])
            if not names:
                raise ValueError("Q60_BODY_AST_NAME_REQUIRED")
            routine_name = names[-1]
            name = ".".join(names)
            signatures = bindings.get(name, ())
            if len(names) > 1 and names[0] != "pg_catalog":
                if len(signatures) != 1:
                    _deny(connection, "0A000", "Q60_BODY_BINDING_AMBIGUOUS_OR_UNDECLARED:" + name)
                signature = signatures[0]
                if signature.split("(", 1)[0] != name:
                    _deny(connection, "55000", "Q60_BODY_BINDING_SOURCE_MISMATCH:" + name)
                if connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid", (signature,)).scalar_one() is None:
                    _deny(connection, "42883", "Q60_BODY_DEPENDENCY_MISSING:" + signature)
            else:
                # 存在性仅提供缺失诊断，绝不是调用点绑定成功的证明。
                exists = connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_proc p "
                    "JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace "
                    "WHERE n.nspname='pg_catalog' AND p.proname=%s)", (routine_name,)).scalar_one()
                if exists is not True:
                    _deny(connection, "42883", "Q60_BODY_CATALOG_ROUTINE_MISSING:" + name)
            requires_binding = True
        elif kind == "TypeName":
            names = _ast_names(node.get("names", []))
            if not names:
                raise ValueError("Q60_BODY_AST_NAME_REQUIRED")
            type_base_name = names[-1]
            if type_base_name in ("regclass", "regtype", "regprocedure"):
                _deny(connection, "0A000", "Q60_BODY_DYNAMIC_OBJECT_NAME_REQUIRES_VERIFIER")
            name = _quoted_name(names) + "[]" * len(native_ast.array(node.get("arrayBounds", [])))
            resolved = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid", (name,)).scalar_one()
            # NULL 本身不足以证明缺类型；直接目录行与可见性提供独立存在性证据。
            schema = names[-2] if len(names) > 1 else None
            exists = connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_type t "
                "JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace WHERE t.typname=%s "
                "AND ((%s::text IS NULL AND pg_catalog.pg_type_is_visible(t.oid)) OR n.nspname=%s))",
                (type_base_name, schema, schema)).scalar_one()
            if resolved is None and exists is False:
                _deny(connection, "42704", "Q60_BODY_CAST_TYPE_MISSING:" + name)
            requires_binding = True
        elif kind == "RangeVar":
            name = _native_text(node["relname"])
            schema = node.get("schemaname")
            if schema is None and name in ctes:
                requires_binding = True
                continue
            if not isinstance(schema, str):
                _deny(connection, "0A000", "Q60_BODY_UNQUALIFIED_RELATION_REQUIRES_VERIFIER:" + name)
            assert isinstance(schema, str)
            qualified = _quoted_name((schema, name))
            if connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid", (qualified,)).scalar_one() is None:
                _deny(connection, "42P01", "Q60_BODY_RELATION_OR_TYPE_MISSING:" + qualified)
            requires_binding = True
    if requires_binding:
        _deny(connection, "0A000", "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED")
    _verify_closed_scalar_body(connection, specification, order.tokens(specification.body.encode()))
    return 0


def _verify_plpgsql_dependencies(connection: Connection, specification: FunctionSource,
                             bindings: Mapping[str, tuple[str, ...]]) -> int:
    """参数为已创建源函数和冻结图的重载签名；创建后查实际依赖；缺失/动态/歧义抛 PG 异常。"""
    parts = order.tokens(specification.body.encode())
    if "execute" in parts:
        _deny(connection, "0A000", "Q60_BODY_DYNAMIC_BINDING_REQUIRES_VERIFIER")
    if any(keyword in parts for keyword in ("create", "alter", "drop", "grant", "revoke", "truncate", "commit", "rollback", "call")):
        _deny(connection, "0A000", "Q60_BODY_DDL_OR_TRANSACTION_REQUIRES_VERIFIER")
    referenced: set[str] = set()
    calls_require_type_verifier = False
    for index in range(len(parts) - 3):
        if parts[index + 1] != "." or not (parts[index].startswith("dayu_") or parts[index] == "pg_catalog"):
            continue
        name = parts[index] + "." + parts[index + 2]
        if parts[index + 3] != "(" or (index > 0 and parts[index - 1] in ("into", "update", "table", "references")):
            exists = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s) IS NOT NULL OR pg_catalog.to_regtype(%s) IS NOT NULL", (name, name)).scalar_one()
            if exists is not True:
                _deny(connection, "42P01", "Q60_BODY_RELATION_OR_TYPE_MISSING:" + name)
            referenced.add(name)
            continue
        if parts[index] == "pg_catalog":
            exists = connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='pg_catalog' AND p.proname=%s)", (parts[index + 2],)).scalar_one()
            if exists is not True:
                _deny(connection, "42883", "Q60_BODY_CATALOG_ROUTINE_MISSING:" + name)
            referenced.add(name)
            calls_require_type_verifier = True
            continue
        signatures = bindings.get(name, ())
        if len(signatures) != 1:
            _deny(connection, "0A000", "Q60_BODY_BINDING_AMBIGUOUS_OR_UNDECLARED:" + name)
        signature = signatures[0]
        if signature.split("(", 1)[0] != name:
            _deny(connection, "55000", "Q60_BODY_BINDING_SOURCE_MISMATCH:" + name)
        actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::bigint", (signature,)).scalar_one()
        if actual is None:
            _deny(connection, "42883", "Q60_BODY_DEPENDENCY_MISSING:" + signature)
        referenced.add(signature)
        calls_require_type_verifier = True
    for index, token in enumerate(parts[:-1]):
        if token in ("from", "join", "into", "update"):
            calls_require_type_verifier = True
            next_token = parts[index + 1]
            if re.fullmatch(r"[a-z_][a-z_0-9]*", next_token) and parts[index + 2:index + 3] != (".",) and next_token not in ("select", "set", "of", "unnest"):
                _deny(connection, "0A000", "Q60_BODY_UNQUALIFIED_RELATION_REQUIRES_VERIFIER:" + next_token)
    for index in range(len(parts) - 2):
        if parts[index:index + 2] != (":", ":"):
            continue
        name = parts[index + 2]
        if parts[index + 3:index + 4] == (".",) and index + 4 < len(parts):
            name += "." + parts[index + 4]
        if name in ("regclass", "regtype", "regprocedure"):
            _deny(connection, "0A000", "Q60_BODY_DYNAMIC_OBJECT_NAME_REQUIRES_VERIFIER")
        if connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s) IS NOT NULL", (name,)).scalar_one() is not True:
            # 过程体尚未提供完整类型节点绑定；不能仅凭 NULL 宣称缺依赖。
            _deny(connection, "0A000", "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED")
    if "cast" in parts:
        calls_require_type_verifier = True
    if calls_require_type_verifier:
        _deny(connection, "0A000", "Q60_BODY_CALLSITE_TYPE_VERIFIER_REQUIRED")
    _verify_closed_scalar_body(connection, specification, parts)
    return len(referenced)


def _verify_closed_scalar_body(connection: Connection, specification: FunctionSource,
                               parts: tuple[str, ...]) -> None:
    """参数为连接、源语义和 token；返回无；完整标量语义不支持时在原根以 0A000 拒绝。"""
    try:
        assert_closed_scalar_body(specification, parts)
    except ValueError as error:
        _deny(connection, "0A000", str(error))


def assert_closed_scalar_body(specification: FunctionSource, parts: tuple[str, ...]) -> None:
    """参数为源语义及正文 token；返回无，仅接受无外部绑定标量子集；其余抛 ValueError。

    返回无；未支持的语句、运算符、类型或控制流必须补完整解析器，不能以未搜到函数调用冒充无依赖。
    """
    names = specification.argument_names
    if specification.language == "sql":
        parameters = frozenset(names or ())
        if (not parts or parts[0] != "select" or any(token in parts for token in
                ("from", "join", "into", "where", "with", "union", "insert", "update", "delete"))):
            raise ValueError("Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED")
        permitted = parameters | frozenset(("select", ",", ";", "+", "-", "*", "/", "null", "true", "false", "$literal$"))
        if any(token not in permitted and re.fullmatch(r"[0-9]+", token) is None for token in parts):
            raise ValueError("Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED")
        return
    parameter_types = specification.signature.split("(", 1)[1][:-1].split(",")
    if (specification.language != "plpgsql" or specification.returns_set or
        specification.result not in ("text", "pg_catalog.text") or names is None or len(names) != 1 or
        len(parameter_types) != 1 or parameter_types[0].strip() not in _SCALAR_INPUT_TYPES):
        raise ValueError("Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED")
    assert names is not None
    parameter = re.escape(names[0])
    grammar = (rf"begin (?:if {parameter} is null then return (?:\$literal\$|null) ; end if ; )?"
        rf"return {parameter} : : (?:pg_catalog \. )?text ; "
        r"(?:exception when data_exception then raise exception using errcode = \$literal\$ , "
        r"message = \$literal\$ ; )?end ;")
    if re.fullmatch(grammar, " ".join(parts)) is None:
        raise ValueError("Q60_BODY_COMPLETE_SEMANTICS_VERIFIER_REQUIRED")


def verify_created_function(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
        source: bytes, bindings: Mapping[str, tuple[str, ...]]) -> CreatedFunction:
    """参数为原根锁、创建前像及固定源/图；创建后立即核验；任何拒绝须由调用方整根回滚。"""
    assert_migration_lock(connection, witness)
    try:
        specification = compile_function_source(source)
        after = capture_catalog(connection, witness)
        row, actual_oid = _assert_catalog_delta(connection, before, after, specification)
        _assert_function_semantics(connection, row, specification)
        checked = verify_body_dependencies(connection, specification, bindings)
    except ValueError:
        _deny(connection, "0A000", "Q60_POST_CREATE_SOURCE_SEMANTICS_UNSUPPORTED")
        raise AssertionError("unreachable")
    assert_migration_lock(connection, witness)
    return CreatedFunction("pg_catalog.pg_proc", actual_oid, sha256(source).hexdigest(),
        sha256(json.dumps(after, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), checked)


def execute_checked_function_create(connection: Connection, witness: MigrationLockWitness, source: bytes,
        source_sha256: str, bindings: Mapping[str, tuple[str, ...]]) -> CreatedFunction:
    """参数为真实根事务、原件独立摘要和冻结图；执行后强制验收；不提交，失败交原根回滚。"""
    assert_migration_lock(connection, witness)
    if sha256(source).hexdigest() != source_sha256:
        _deny(connection, "55000", "Q60_POST_CREATE_SOURCE_BYTES_DRIFT")
    if connection.exec_driver_sql("SELECT current_user=session_user AND pg_catalog.current_setting('role')='none' AND pg_catalog.pg_my_temp_schema()=0 AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)").scalar_one() is not True:
        _deny(connection, "42501", "Q60_POST_CREATE_BOOTSTRAP_REQUIRED")
    path: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    if not isinstance(path, str):
        _deny(connection, "55000", "Q60_POST_CREATE_PATH_INVALID")
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog',true)")
    try:
        try:
            compile_function_source(source)
        except ValueError:
            _deny(connection, "0A000", "Q60_POST_CREATE_HANDLER_REQUIRED")
        before = capture_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        return verify_created_function(connection, witness, before, source, bindings)
    finally:
        if witness._driver.info.transaction_status is TransactionStatus.INTRANS:
            connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (path,))


def execute_policy_function_create(connection: Connection, witness: MigrationLockWitness,
        step: dict[str, JsonValue], source: bytes, bindings: Mapping[str, tuple[str, ...]]) -> CreatedFunction:
    """参数为创建阶段策略的原步骤/原件/图；执行首个函数的强制检查；缺判据或未支持前驱即 PG 拒绝。

    此入口只接纳真实 I 前沿后的首创建切片，不冒充完整安装器；其它对象 handler 未注册时 fail closed。
    """
    assert_migration_lock(connection, witness)
    if step.get("static_unresolved") != [] or step.get("object_type") != "function":
        _deny(connection, "0A000", "Q60_EXECUTION_STATIC_OR_HANDLER_BLOCKED")
    if step.get("requires") != ["external:original-0010-real-I-and-M3-0009"]:
        _deny(connection, "0A000", "Q60_EXECUTION_PREDECESSOR_HANDLER_REQUIRED")
    required_before = {"original_migration_lock", "single_root_transaction", "pinned_source_semantics", "exact_predecessors",
        "required_runtime_handlers", "exact_catalog_expectation", "catalog_before_image", "complete_body_dependency_contract"}
    required_after = {"immediate_step_post_check", "exact_catalog_attributes", "oid_pair_identity", "exact_object_delta",
        "roles_targets_and_acl", "resolve_all_body_dependencies"}
    before, after = step.get("before_execution"), step.get("after_execution")
    if not isinstance(before, list) or not isinstance(after, list):
        _deny(connection, "55000", "Q60_EXECUTION_REQUIRED_CHECKS_MISSING")
    assert isinstance(before, list) and isinstance(after, list)
    if set(order.text_value(value) for value in before) != required_before or set(order.text_value(value) for value in after) != required_after:
        _deny(connection, "55000", "Q60_EXECUTION_REQUIRED_CHECKS_MISSING")
    reference = step.get("source_reference")
    if not isinstance(reference, dict) or not isinstance(reference.get("sha256"), str):
        _deny(connection, "55000", "Q60_EXECUTION_SOURCE_REFERENCE_MISSING")
    assert isinstance(reference, dict)
    require_human_session_schema(connection, witness)
    if connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() != ["0010_agent_run_outcomes"]:
        _deny(connection, "55000", "Q60_EXECUTION_REAL_I_FRONTIER_REQUIRED")
    return execute_checked_function_create(connection, witness, source, order.text_value(reference["sha256"]), bindings)
