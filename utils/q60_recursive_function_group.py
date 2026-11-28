"""同根创建原生PL互递归函数组；逐函数验证有限TABLE ABI，仅推迟组内存在性，不签发正式安装许可。"""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from psycopg.pq import TransactionStatus
from pglast.parser import parse_plpgsql_json, scan
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import audit_q60_function_bodies as audit
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as ast
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils.build_q60_formal_inputs import read_source, sql_spans

_ROOT = Path(__file__).resolve().parents[1]
_ORIGINAL = "../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql"
_ORIGINAL_SHA = "2bc27aecf3083e29ea7ca04e3241c7861d59d604330d858d9aacd4ebd554bc6e"
_ORIGINAL_BYTES = 3_434_331
_ORIGINAL_PINS = (
    ("a000:s1413", 1_899_623, 1_910_694, "486967b927700d490a715ee3f3c644ccdf84a42d02a547191d7346743d7e561f"),
    ("a000:s1686", 2_155_883, 2_162_246, "e0a6e0eb2052659c0e92dec98fd42c205cd95ff0246238120c585e25cd040ea4"),
    ("a000:s1766", 2_234_110, 2_237_745, "dea2a34bec41458cb8674106a6730ff090e3a05323011ae41356424a3a4f565b"),
)
_ORIGINAL_NAMES = frozenset(("artifact_pg_retained_bytes_v1", "reference_pg_retained_bytes_v1", "tree_pg_retained_node_v1"))
_ABI_TYPES = frozenset(("json", "int4", "int8", "text", "bytea"))
_DEFAULT_COST = 100.0
_DEFAULT_SET_ROWS = 1000.0
_PL_NATIVE_TYPE_ALIASES = {'pg_catalog."boolean"': "pg_catalog.bool", 'pg_catalog."integer"': "pg_catalog.int4"}
_GROUP_MINIMUM = 2
_DEPENDENCY_KEYS = frozenset(("dependencies", "shared_dependencies", "all_dependencies"))
_FORBIDDEN_PL = frozenset(("PLpgSQL_stmt_dynexecute", "PLpgSQL_stmt_dynfors", "PLpgSQL_stmt_call",
    "PLpgSQL_stmt_commit", "PLpgSQL_stmt_rollback", "PLpgSQL_stmt_open", "PLpgSQL_stmt_fetch"))


@dataclass(frozen=True)
class RecursiveFunctionSource:
    """一份调用者独立冻结的CREATE原字节、来源身份、精确签名及SHA；不含属主或授权变更。"""

    source_id: str
    source: bytes
    signature: str
    source_sha256: str


def _text(value: JsonValue) -> str:
    """参数为原生JSON标量；返回严格文本；形状不符抛ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_GROUP_TEXT_REQUIRED")
    return value


def _names(value: JsonValue) -> tuple[str, ...]:
    """参数为原生String数组；返回保持大小写的名字；形状错误抛ValueError。"""
    return tuple(_text(ast.record(ast.record(item)["String"])["sval"]) for item in ast.array(value))


def _type_name(value: JsonValue) -> str:
    """参数为原生TypeName；返回有限内建标量/一维数组名；域、typmod、多态、用户类型或未知ABI抛ValueError。"""
    node = ast.record(value)
    names = _names(node["names"])
    if len(names) == 1:
        names = ("pg_catalog", names[0])
    if len(names) != 2 or names[0] != "pg_catalog" or names[1] not in _ABI_TYPES:
        raise ValueError("Q60_GROUP_ABI_TYPE_UNSUPPORTED")
    if node.get("pct_type") or node.get("typmods"):
        raise ValueError("Q60_GROUP_ABI_TYPMOD_UNSUPPORTED")
    bounds = ast.array(node.get("arrayBounds", []))
    if bounds and (len(bounds) != 1 or ast.record(ast.record(bounds[0])["Integer"])["ival"] != -1):
        raise ValueError("Q60_GROUP_ABI_ARRAY_UNSUPPORTED")
    return ".".join(names) + ("[]" if bounds else "")


def _native(source: bytes) -> dict[str, JsonValue]:
    """参数为唯一CREATE原字节；返回非替换函数声明；OR REPLACE、过程或额外SQL抛ValueError。"""
    tree = ast.parse_statement(source)
    if set(tree) != {"CreateFunctionStmt"}:
        raise ValueError("Q60_GROUP_CREATE_FUNCTION_REQUIRED")
    node = ast.record(tree["CreateFunctionStmt"])
    if node.get("replace") or node.get("is_procedure") or node.get("sql_body"):
        raise ValueError("Q60_GROUP_REPLACEMENT_OR_PROCEDURE_FORBIDDEN")
    return node


def _signature(node: dict[str, JsonValue]) -> str:
    """参数为原生有限函数ABI；返回源独立精确输入签名；命名空间、默认参数或参数模式不支持抛ValueError。"""
    names = _names(node["funcname"])
    if len(names) != 2 or names[0] != "dayu_platform":
        raise ValueError("Q60_GROUP_QUALIFIED_PLATFORM_NAME_REQUIRED")
    inputs: list[str] = []
    for value in ast.array(node.get("parameters", [])):
        parameter = ast.record(ast.record(value)["FunctionParameter"])
        if parameter.get("defexpr") is not None:
            raise ValueError("Q60_GROUP_DEFAULT_ARGUMENT_FORBIDDEN")
        if parameter["mode"] in ("FUNC_PARAM_DEFAULT", "FUNC_PARAM_IN"):
            inputs.append(_type_name(parameter["argType"]))
        elif parameter["mode"] != "FUNC_PARAM_TABLE":
            raise ValueError("Q60_GROUP_PARAMETER_MODE_UNSUPPORTED")
    return ".".join(names) + "(" + ",".join(inputs) + ")"


def original_recursive_function_group() -> tuple[RecursiveFunctionSource, ...]:
    """参数无；返回395原件的三个独立钉住成员，含第三个tree；原件/selector/SHA漂移抛ValueError/OSError。"""
    raw = read_source(_ROOT, _ROOT.parent, _ORIGINAL)
    if len(raw) != _ORIGINAL_BYTES or sha256(raw).hexdigest() != _ORIGINAL_SHA:
        raise ValueError("Q60_GROUP_ORIGINAL_ASSET_DRIFT")
    result: list[RecursiveFunctionSource] = []
    for identity, start, end, digest in _ORIGINAL_PINS:
        source = raw[start:end]
        if sha256(source).hexdigest() != digest:
            raise ValueError("Q60_GROUP_ORIGINAL_SELECTOR_DRIFT")
        result.append(RecursiveFunctionSource(identity, source, _signature(_native(source)), digest))
    return tuple(result)


def original_external_bindings() -> dict[str, tuple[str, ...]]:
    """参数无；返回固定395真正CREATE声明的外部签名，不把ALTER OWNER当重复定义；漂移/解析错误传播。"""
    raw = read_source(_ROOT, _ROOT.parent, _ORIGINAL)
    if len(raw) != _ORIGINAL_BYTES or sha256(raw).hexdigest() != _ORIGINAL_SHA:
        raise ValueError("Q60_GROUP_ORIGINAL_ASSET_DRIFT")
    signatures: dict[str, set[str]] = {}
    for span in sql_spans(raw):
        source = raw[span.start:span.end]
        tree = ast.parse_statement(source)
        if "CreateFunctionStmt" not in tree:
            continue
        node = ast.record(tree["CreateFunctionStmt"])
        if node.get("replace"):
            continue
        description = order.describe(order.Unit("original", _ORIGINAL, span.start, span.end, source, "original"))
        name = ".".join(_names(node["funcname"]))
        if description.target in signatures.get(name, set()):
            raise ValueError("Q60_GROUP_DUPLICATE_ORIGINAL_DEFINITION")
        signatures.setdefault(name, set()).add(description.target)
    return {name: tuple(sorted(values)) for name, values in signatures.items()}


def _number(value: JsonValue) -> float:
    """参数为原生代价/行数常量；返回有限正数；未知节点或非正值抛ValueError。"""
    node = ast.record(value)
    if "Integer" in node:
        integer = ast.record(node["Integer"]).get("ival", 0)
        if type(integer) is not int:
            raise ValueError("Q60_GROUP_NUMERIC_OPTION_REQUIRED")
        result = float(integer)
    elif "Float" in node:
        result = float(_text(ast.record(node["Float"])["fval"]))
    else:
        raise ValueError("Q60_GROUP_NUMERIC_OPTION_UNSUPPORTED")
    if not 0 < result < float("inf"):
        raise ValueError("Q60_GROUP_NUMERIC_OPTION_INVALID")
    return result


def _options(connection: Connection, node: dict[str, JsonValue], returns_set: bool) -> dict[str, JsonValue]:
    """参数为源声明及返回集合标记；返回完全源驱动pro属性；未知/重复选项、FROM CURRENT或表达式SET抛ValueError。"""
    expected: dict[str, JsonValue] = {"provolatile": "v", "proparallel": "u", "proisstrict": False,
        "prosecdef": False, "proleakproof": False, "procost": _DEFAULT_COST,
        "prorows": _DEFAULT_SET_ROWS if returns_set else 0.0}
    seen: set[str] = set()
    configs: list[JsonValue] = []
    for value in ast.array(node["options"]):
        option = ast.record(ast.record(value)["DefElem"])
        name, argument = _text(option["defname"]), option["arg"]
        if name != "set" and name in seen:
            raise ValueError("Q60_GROUP_DUPLICATE_OPTION")
        seen.add(name)
        if name == "as":
            bodies = _names(ast.record(ast.record(argument)["List"])["items"])
            if len(bodies) != 1:
                raise ValueError("Q60_GROUP_SINGLE_BODY_REQUIRED")
            expected["prosrc"] = bodies[0]
        elif name == "language":
            if _text(ast.record(ast.record(argument)["String"])["sval"]) != "plpgsql":
                raise ValueError("Q60_GROUP_NATIVE_PL_REQUIRED")
        elif name in ("security", "strict", "leakproof"):
            field = {"security": "prosecdef", "strict": "proisstrict", "leakproof": "proleakproof"}[name]
            expected[field] = ast.record(ast.record(argument)["Boolean"]).get("boolval", False)
        elif name in ("volatility", "parallel"):
            text = _text(ast.record(ast.record(argument)["String"])["sval"])
            field = "provolatile" if name == "volatility" else "proparallel"
            options = {"immutable": "i", "stable": "s", "volatile": "v"} if name == "volatility" else {"safe": "s", "unsafe": "u", "restricted": "r"}
            expected[field] = options[text]
        elif name in ("cost", "rows"):
            if name == "rows" and not returns_set:
                raise ValueError("Q60_GROUP_SCALAR_ROWS_FORBIDDEN")
            expected["procost" if name == "cost" else "prorows"] = _number(argument)
        elif name == "set":
            setting = ast.record(ast.record(argument)["VariableSetStmt"])
            if setting["kind"] != "VAR_SET_VALUE" or setting.get("is_local"):
                raise ValueError("Q60_GROUP_CONFIG_UNSUPPORTED")
            canonical: JsonValue = connection.exec_driver_sql("SELECT name FROM pg_catalog.pg_settings WHERE lower(name)=lower(%s)", (_text(setting["name"]),)).scalar_one_or_none()
            if not isinstance(canonical, str):
                raise ValueError("Q60_GROUP_CONFIG_NAME_UNSUPPORTED")
            values = [_text(ast.record(ast.record(ast.record(item)["A_Const"])["sval"])["sval"]) for item in ast.array(setting["args"])]
            if any(isinstance(item, str) and item.split("=", 1)[0] == canonical for item in configs):
                raise ValueError("Q60_GROUP_DUPLICATE_CONFIG")
            configs.append(canonical + "=" + ", ".join(values))
        else:
            raise ValueError("Q60_GROUP_OPTION_UNSUPPORTED:" + name)
    if not {"as", "language"} <= seen:
        raise ValueError("Q60_GROUP_LANGUAGE_BODY_REQUIRED")
    expected["proconfig"] = configs or None
    return expected


def _source_expectations(connection: Connection, member: RecursiveFunctionSource) -> dict[str, JsonValue]:
    """参数为独立源pin；返回包括TABLE模式/全部OID的完整pg_proc期望，不查询新对象；未知ABI/源签名漂移抛ValueError。"""
    node = _native(member.source)
    if _signature(node) != member.signature:
        raise ValueError("Q60_GROUP_SOURCE_SIGNATURE_MISMATCH")
    names = _names(node["funcname"])
    input_types: list[JsonValue] = []
    all_types: list[JsonValue] = []
    modes: list[JsonValue] = []
    argument_names: list[JsonValue] = []
    output_types: list[JsonValue] = []
    for value in ast.array(node.get("parameters", [])):
        parameter = ast.record(ast.record(value)["FunctionParameter"])
        type_oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid::text", (_type_name(parameter["argType"]),)).scalar_one()
        if not isinstance(type_oid, str):
            raise ValueError("Q60_GROUP_ABI_TYPE_MISSING")
        argument_names.append(_text(parameter.get("name")))
        all_types.append(type_oid)
        table = parameter["mode"] == "FUNC_PARAM_TABLE"
        modes.append("t" if table else "i")
        (output_types if table else input_types).append(type_oid)
    returns_set = bool(output_types) or ast.record(node["returnType"]).get("setof", False) is True
    if output_types:
        result: JsonValue = connection.exec_driver_sql("SELECT 'pg_catalog.record'::regtype::oid::text").scalar_one() if len(output_types) > 1 else output_types[0]
    else:
        result = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid::text", (_type_name(node["returnType"]),)).scalar_one()
    expected = _options(connection, node, returns_set)
    owner: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_roles WHERE rolname=session_user").scalar_one()
    namespace: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regnamespace(%s)::oid::text", (names[0],)).scalar_one()
    language: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_language WHERE lanname='plpgsql'").scalar_one()
    no_support: JsonValue = connection.exec_driver_sql("SELECT 0::oid::regproc::text").scalar_one()
    expected.update({"proname": names[1], "pronamespace": namespace, "proowner": owner, "prolang": language,
        "prokind": "f", "proretset": returns_set, "prorettype": result, "pronargs": len(input_types),
        "proargtypes": input_types, "proallargtypes": all_types if output_types else None,
        "proargmodes": modes if output_types else None, "proargnames": argument_names or None,
        "provariadic": "0", "prosupport": no_support, "pronargdefaults": 0, "proargdefaults": None,
        "protrftypes": None, "probin": None, "prosqlbody": None, "proacl": None})
    return expected


def _body_calls(source: bytes) -> tuple[dict[str, JsonValue], tuple[tuple[str, int], ...]]:
    """参数为原PL函数；返回全fragment原生审计和callee名字/参数数；动态/事务/写入/未解析fragment均拒绝。"""
    report = audit.audit_statement(source)
    body = ast.record(report["body"])
    if body["native_plpgsql_status"] != "parsed":
        raise ValueError("Q60_GROUP_NATIVE_BODY_UNPARSED")
    if _FORBIDDEN_PL.intersection(ast.record(body["native_plpgsql_nodes"])):
        raise ValueError("Q60_GROUP_DYNAMIC_OR_TRANSACTION_UNSUPPORTED")
    calls: set[tuple[str, int]] = set()
    for value in ast.array(body["sql_fragments"]):
        fragment = ast.record(value)
        if fragment["parse_status"] != "parsed":
            raise ValueError("Q60_GROUP_FRAGMENT_UNPARSED")
        sql = ast.record(fragment["sql"])
        if sql["dml_nodes"] or sql["ddl_dcl_nodes"] or sql["other_statement_nodes"]:
            raise ValueError("Q60_GROUP_BODY_WRITE_UNSUPPORTED")
        for value in ast.array(sql["calls"]):
            call = ast.record(value)
            parts = tuple(_text(part) for part in ast.array(call["name_parts"]))
            if len(parts) != 2 or parts[0] not in ("dayu_platform", "pg_catalog") or call["named_arguments"] or call["variadic"] or call["star"]:
                raise ValueError("Q60_GROUP_CALL_FORM_UNSUPPORTED")
            count = call["argument_count"]
            if type(count) is not int:
                raise ValueError("Q60_GROUP_CALL_ARITY_INVALID")
            calls.add((".".join(parts), count))
        if sql["relations"]:
            raise ValueError("Q60_GROUP_RELATION_BINDING_UNSUPPORTED")
    return report, tuple(sorted(calls))


def _body_types(source: bytes, report: dict[str, JsonValue]) -> tuple[str, ...]:
    """参数为原PL及原生审计；返回局部变量/每个cast的全部外部类型；动态RETURN QUERY、未知类型绑定或模式抛ValueError。"""
    native: JsonValue = json.loads(parse_plpgsql_json(source.decode()))
    types: set[str] = set()
    for _path, tag, node in audit._nodes(native):
        if tag.startswith("PLpgSQL_stmt_") and node.get("dynquery") is not None:
            raise ValueError("Q60_GROUP_DYNAMIC_RETURN_QUERY_UNSUPPORTED")
        if tag == "PLpgSQL_type":
            name = _text(node["typname"])
            types.add(_PL_NATIVE_TYPE_ALIASES.get(name, name))
    for value in ast.array(ast.record(report["body"])["sql_fragments"]):
        fragment = ast.record(value)
        query, mode = _text(fragment["query"]), fragment["parse_mode"]
        if mode in (3, 4, 5):
            assignments = [token for token in scan(query) if token.name in ("COLON_EQUALS", "ASCII_61")]
            if not assignments:
                raise ValueError("Q60_GROUP_ASSIGNMENT_PARSE_UNSUPPORTED")
            query = query[assignments[0].end + 1:]
        tree = ast.parse_statement((query if mode == 0 else "SELECT " + query).encode())
        for _path, tag, node in audit._nodes(tree):
            if tag == "TypeCast":
                kind = ast.record(node["typeName"])
                names = _names(kind["names"])
                if len(names) == 1:
                    names = ("pg_catalog", names[0])
                if len(names) != 2 or names[0] not in ("pg_catalog", "dayu_platform") or kind.get("pct_type"):
                    raise ValueError("Q60_GROUP_BODY_TYPE_BINDING_UNSUPPORTED")
                types.add(".".join(names) + ("[]" if kind.get("arrayBounds") else ""))
    return tuple(sorted(types))


def _require_connected(connection: Connection, graph: dict[str, set[str]]) -> None:
    """参数为源callee形成的组内图；返回无；缺成员、非单SCC或只有一成员均PG拒绝，不把pair冒充三原件组。"""
    if len(graph) < _GROUP_MINIMUM:
        guard._deny(connection, "0A000", "Q60_GROUP_MULTIPLE_RECURSIVE_MEMBERS_REQUIRED")
    for root in graph:
        visited: set[str] = set()
        pending = [root]
        while pending:
            name = pending.pop()
            if name not in visited:
                visited.add(name)
                pending.extend(graph[name] - visited)
        if visited != graph.keys():
            guard._deny(connection, "0A000", "Q60_GROUP_NOT_ONE_COMPLETE_SCC")


def _presence_before(connection: Connection, members: tuple[RecursiveFunctionSource, ...],
                     expectations: tuple[dict[str, JsonValue], ...],
                     bindings: Mapping[str, tuple[str, ...]]) -> tuple[list[JsonValue], dict[str, set[str]]]:
    """参数为源组、独立ABI期望及外部签名；返回实际外部存在性证明/组内图；组外缺失42883、未声明绑定0A000。"""
    grouped = {member.signature.split("(", 1)[0]: (member, expected) for member, expected in zip(members, expectations, strict=True)}
    if len(grouped) != len(members):
        guard._deny(connection, "0A000", "Q60_GROUP_SAME_NAME_OVERLOAD_UNSUPPORTED")
    graph: dict[str, set[str]] = {name: set() for name in grouped}
    proofs: list[JsonValue] = []
    calls_by_name: dict[str, tuple[tuple[str, int], ...]] = {}
    for member in members:
        report, calls = _body_calls(member.source)
        name = member.signature.split("(", 1)[0]
        calls_by_name[name] = calls
        for callee, count in calls:
            if callee in grouped:
                if grouped[callee][1]["pronargs"] != count:
                    guard._deny(connection, "0A000", "Q60_GROUP_CALL_ARITY_MISMATCH:" + callee)
                graph[name].add(callee)
        for kind in _body_types(member.source, report):
            if kind.endswith("%ROWTYPE"):
                relation = kind.removesuffix("%ROWTYPE")
                exists = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s) IS NOT NULL", (relation,)).scalar_one()
            else:
                exists = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s) IS NOT NULL", (kind,)).scalar_one()
            if exists is not True:
                guard._deny(connection, "42704", "Q60_GROUP_EXTERNAL_TYPE_MISSING:" + kind)
    # 先证明全部成员的原生正文成环，再查组外缺件，不能因首个缺件漏核第三个成员。
    _require_connected(connection, graph)
    for calls in calls_by_name.values():
        for callee, _count in calls:
            if callee in grouped:
                continue
            if callee.startswith("pg_catalog."):
                builtin_rows: JsonValue = connection.exec_driver_sql("SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='pg_catalog' AND p.proname=%s", (callee.split(".", 1)[1],)).scalar_one()
                if not isinstance(builtin_rows, list) or not builtin_rows:
                    guard._deny(connection, "42883", "Q60_GROUP_BUILTIN_MISSING:" + callee)
                proofs.append({"name": callee, "presence": "pass", "presence_scope": "qualified_name_candidates_only",
                               "catalog_rows": builtin_rows, "overload_resolution": "not_proven"})
                continue
            candidates = bindings.get(callee, ())
            if len(candidates) != 1 or candidates[0].split("(", 1)[0] != callee:
                guard._deny(connection, "0A000", "Q60_GROUP_EXTERNAL_BINDING_REQUIRED:" + callee)
            signature = candidates[0]
            oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", (signature,)).scalar_one()
            if oid is None:
                guard._deny(connection, "42883", "Q60_GROUP_EXTERNAL_MISSING:" + signature)
            actual: JsonValue = connection.exec_driver_sql("SELECT to_jsonb(p) FROM pg_catalog.pg_proc p WHERE p.oid=%s::oid", (oid,)).scalar_one()
            proofs.append({"signature": signature, "oid": oid, "catalog_row": actual,
                           "presence": "pass", "overload_resolution": "not_proven", "body_runtime": "not_run"})
    return proofs, graph


def _verify_member(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                   member: RecursiveFunctionSource, expected: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为逐步前像、原件和独立ABI；返回完整后像/真实新增函数行；全部pro字段/旧目录/隐式差集不符55000。"""
    after = tables.capture_table_catalog(connection, witness)
    added = tables._new_rows(connection, before, after, "routines", ("oid",))
    if len(added) != 1:
        guard._deny(connection, "55000", "Q60_GROUP_EXACT_FUNCTION_DELTA_MISMATCH")
    row = added[0]
    oid = guard._oid(row)
    actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", (member.signature,)).scalar_one()
    if actual != oid or row != {"oid": oid, **expected}:
        differences = sorted(key for key in row.keys() | expected.keys() if key != "oid" and row.get(key) != expected.get(key))
        guard._deny(connection, "55000", "Q60_GROUP_SOURCE_OR_ABI_MISMATCH:" + member.source_id + ":" + ",".join(differences))
    classid: JsonValue = connection.exec_driver_sql("SELECT 'pg_catalog.pg_proc'::regclass::oid::text").scalar_one()
    # 有限ABI只含PG固定内建类型，新PL函数的普通依赖只能是语言与声明schema。
    expected_dependencies: list[JsonValue] = []
    for catalog, target in (("pg_catalog.pg_language", expected["prolang"]), ("pg_catalog.pg_namespace", expected["pronamespace"])):
        reference_class: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (catalog,)).scalar_one()
        expected_dependencies.append({"classid": classid, "objid": oid, "objsubid": 0, "refclassid": reference_class,
            "refobjid": target, "refobjsubid": 0, "deptype": "n"})
    actual_dependencies: list[JsonValue] = [value for value in guard._entries(after, "all_dependencies") if value["classid"] == classid and value["objid"] == oid]
    if sorted(json.dumps(value, sort_keys=True) for value in actual_dependencies) != sorted(json.dumps(value, sort_keys=True) for value in expected_dependencies):
        guard._deny(connection, "55000", "Q60_GROUP_NEW_FUNCTION_DEPENDENCIES_MISMATCH")
    for key in before:
        if key == "routines":
            continue
        if key in _DEPENDENCY_KEYS:
            remainder = [value for value in guard._entries(after, key) if not (value["classid"] == classid and value["objid"] == oid)]
            if remainder != guard._entries(before, key):
                guard._deny(connection, "55000", "Q60_GROUP_UNDECLARED_DEPENDENCY_CHANGE:" + key)
        elif before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_GROUP_UNDECLARED_CATALOG_CHANGE:" + key)
    return after, row


def execute_verified_recursive_function_group(connection: Connection, witness: MigrationLockWitness,
        before: dict[str, JsonValue], members: tuple[RecursiveFunctionSource, ...],
        external_bindings: Mapping[str, tuple[str, ...]]) -> dict[str, JsonValue]:
    """参数为原同根锁/完整前像/原字节签名独立pin元组/外部签名；返回ABI与存在性验收，不证明重载或正文运行。

    每CREATE恰一次，立即完整字段验后；只延后组内callee存在性。任何源、ABI、外部缺件或目录漂移产生PG拒绝，调用方必须整根回滚。
    不执行正文，不修改OWNER/GRANT；退出活跃根前恢复原check_function_bodies。installable恒false。
    """
    assert_migration_lock(connection, witness)
    if not members or len({member.signature for member in members}) != len(members) or len({member.source_id for member in members}) != len(members):
        guard._deny(connection, "55000", "Q60_GROUP_DUPLICATE_OR_EMPTY_INPUT")
    if connection.exec_driver_sql("SELECT current_user=session_user AND current_setting('role')='none' AND pg_my_temp_schema()=0 AND (current_schemas(true))[1]='pg_catalog' AND EXISTS(SELECT FROM pg_roles WHERE rolname=session_user AND rolsuper)").scalar_one() is not True:
        guard._deny(connection, "42501", "Q60_GROUP_BOOTSTRAP_IDENTITY_REQUIRED")
    if tables.capture_table_catalog(connection, witness) != before:
        guard._deny(connection, "55000", "Q60_GROUP_STALE_BEFORE")
    for member in members:
        if sha256(member.source).hexdigest() != member.source_sha256:
            guard._deny(connection, "55000", "Q60_GROUP_SOURCE_PIN_MISMATCH:" + member.source_id)
        if connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s) IS NOT NULL", (member.signature,)).scalar_one() is not False:
            guard._deny(connection, "42501", "Q60_GROUP_EXISTING_FUNCTION_FORBIDDEN:" + member.signature)
    try:
        expectations = tuple(_source_expectations(connection, member) for member in members)
        originals = [member for member in members if _names(_native(member.source)["funcname"])[1] in _ORIGINAL_NAMES]
        if originals and tuple(members) != original_recursive_function_group():
            raise ValueError("Q60_GROUP_ORIGINAL_THREE_MEMBER_AUTHORITY_REQUIRED")
        external, graph = _presence_before(connection, members, expectations, external_bindings)
    except ValueError as error:
        guard._deny(connection, "0A000", str(error))
        raise AssertionError("unreachable")
    prior: JsonValue = connection.exec_driver_sql("SELECT current_setting('check_function_bodies')").scalar_one()
    if prior not in ("on", "off"):
        guard._deny(connection, "55000", "Q60_GROUP_CHECK_FUNCTION_BODIES_UNKNOWN")
    cursor = before
    checked: list[JsonValue] = []
    connection.exec_driver_sql("SET LOCAL check_function_bodies=off")
    try:
        for member, expected in zip(members, expectations, strict=True):
            connection.exec_driver_sql(member.source.decode(), execution_options={"no_parameters": True})
            cursor, row = _verify_member(connection, witness, cursor, member, expected)
            checked.append({"source_id": member.source_id, "signature": member.signature, "source_sha256": member.source_sha256,
                "classid": "pg_catalog.pg_proc", "oid": int(guard._oid(row)), "owner": row["proowner"], "catalog_row": row,
                "source_semantics_match": True, "exact_object_delta": True})
    finally:
        if witness._driver.info.transaction_status is TransactionStatus.INTRANS:
            connection.exec_driver_sql("SELECT pg_catalog.set_config('check_function_bodies',%s,true)", (prior,))
            if connection.exec_driver_sql("SELECT current_setting('check_function_bodies')").scalar_one() != prior:
                guard._deny(connection, "55000", "Q60_GROUP_SETTING_RESTORE_MISMATCH")
    for value in checked:
        entry = ast.record(value)
        if connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", (entry["signature"],)).scalar_one() != str(entry["oid"]):
            guard._deny(connection, "42883", "Q60_GROUP_FINAL_MEMBER_PRESENCE_MISSING")
    after = tables.capture_table_catalog(connection, witness)
    if after != cursor:
        guard._deny(connection, "55000", "Q60_GROUP_FINAL_CATALOG_CHANGED")
    assert_migration_lock(connection, witness)
    edges: dict[str, JsonValue] = {}
    for name, required in graph.items():
        children: list[JsonValue] = list(sorted(required))
        edges[name] = children
    presence: dict[str, JsonValue] = {"validation_status": "ran", "result": "pass", "member_count": len(members), "edges": edges}
    return {"validation_status": "ran", "result": "pass", "source_semantics_match": True, "exact_object_delta": True,
        "members": checked, "catalog": after, "check_function_bodies_restored": prior,
        "group_presence": presence,
        "external_presence": external, "overload_resolution": "not_proven", "body_runtime": "not_run", "installable": False,
        "body": {"validation_status": "not_run", "result": "not_proven", "reason": "native body parsed and exact signatures present; no callsite overload/type or business-body execution proof"}}
