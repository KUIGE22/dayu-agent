"""固定37条控制原件的白名单执行/阻断；原生证明14条install只读断言，不收养缺失前驱。"""

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from pglast.parser import parse_plpgsql_json
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_install_order as order
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils import audit_q60_unparsed_surgery as surgery
from utils.build_q60_formal_inputs import read_source
from utils.q60_pg16_ast import array, parse_statement, record

_ROOT = Path(__file__).resolve().parents[1]
_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v1.json"
_POLICY_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_INSTALL_PINS = {
    "a066:s0001": "e0ec1af57e8c6e045f66417bd578205a6c3b4685b55dcfe76ca1473ea6e0b9ed",
    "a067:s0001": "c9c8850b240936562aef698ca2c9f9dbe8270f9f737ec09c3084a6e1913a241d",
    "a069:s0001": "0623b26f3268dada9d086bbfe6e93a423849568e23041ba75c585e44d9eb06ca",
    "a072:s0015": "1506fc5a5dfe276c4ae16cedb6142e8b9fe5fda9e9a8adc21c0507ef1699fa24",
    "a076:s0001": "c191bc756c2f781c771cb46b41ab6077618a7720b840b8cfeaa62f7160f56853",
    "a077:s0001": "df4fb99f9ac368f67036df68fcbed704bdccd1b086d3b510c5dd7cfaed3125c6",
    "a078:s0001": "c093cb99793d8ceb16a4bc7e0a0a7db381a219fc120996d91667b188ef6f14f3",
    "a114:s0001": "c77bc8ce67eb86dc4e2b3ac1d09d2be31430ebaf7ba546603d18db8d79b3ef27",
    "a122:s0001": "43c857faba52ed8c30f681237a6838ef9d0efe5254914bf7c9da4660a5ff8eb4",
    "a123:s0001": "d1da8fcc8bf4d83fb851650b3a29f00fe7b19b87107cda12ca01f475df84ba7d",
    "a124:s0001": "ca6b84fbdd0634121cd4e7347a5ef4e8b53acb0c3d7a11b9c47084cd6b57107e",
    "a127:s0001": "2aea6af426c312d466b1647fcab23e02b94d78f465d2eba17b6afa6fb4b8e17b",
    "a129:s0001": "edb0b59d0f3a07286f03c7283a48c02d99c89b71f94b2eceba379b26ef85646e",
    "a140:s0001": "5449a4c4f0e4b30af0e0b6fa0080110450b755b525bf7d38467547ca33261d06",
}
_PINS = {
    **_INSTALL_PINS,
    "a028:s0001": "629c71f7f4e6f0dd9e89066d1d9f51eb970cbdb188f2d4dc4e9f5c432cd74dac",
    "a083:s0001": "94cf6c1623247e2528ff0b8b640fbfdaf23e6047051b0c66d258a2a311a9237f",
    "a086:s0001": "1ccfcc6bf806116a8ef3ef00782d5a0fee5b719fa459e544a04bb0ba5ead1b2b",
    "a087:s0001": "9ef0b59e641d4d35a78236e5ba3d0f3e994a0efb27ff2bd08c6efcb72750dab0",
    "a087:s0004": "d091675ba41709ab58d07903cb725f75a079b15f3c94e8cdada1c332b0b9ed29",
    "a086:s0032": "1b4724fe161d53d90493c66387b9578036bd6c7fe7a5a6954153895dad067385",
    "a097:s0001": "7eab72081f8070d3c761f9e2210f071ce3f4bc5c0b7cbe4a4bc7c724f8798a07",
    "a097:s0030": "c7c457521b20bd7d0ebcc799745c3f6e67ef2bebaa1835ae6d794134aff47b47",
    "a100:s0003": "aeeb9c574430075156224e25a5b2d1c531e943999e42cba047dd05db4f5ef1fe",
    "a102:s0008": "6df40d62906ce57debc74ea492419943f1455d356ab198f5cc4bac723bc6d13e",
    "a105:s0001": "f069255099375a657b98c36760a3ac08480a7b7f0bc5479c13056c5e89eca05c",
    "a108:s0001": "652044c4cc5ad66583d258d7d6b0c313d85a79c93c3768c16e336632f44458ae",
    "a112:s0001": "8150e38ce831d4606216bf548dd7fe6a6008573e24795ff8c5995f2cdce2052a",
    "a113:s0001": "3403faa69e6a9d3242aab14fe12220c187797556219bf2cd943a3782f0b57cb0",
    "a113:s0030": "ab80a922ab297ce58c1330b008870b622485265fc23ae39e2a2deac29e45b3d9",
    "a114:s0002": "c710e2f2893f707f3fdece1c75787e7bff21dd1dfc68e51c6115e91a107f0846",
    "a114:s0018": "85a2ee0e5224403315589ff86811c94c6a720cc5223e577dee3e768e3ee74be9",
    "a120:s0001": "3a4aac89f19d57b687dc3d47d11a373588338f2d757bbf33f2e07fe33b00af87",
    "a123:s0002": "25bbc1ac3a99101b577bb3dc7130fa7e5b252f746f63846dec48b1dbdad22b99",
    "a124:s0002": "e9821da49dc80b6d43528b67d0916a14086c5980bc2714d9957fb7fb5c613bc6",
    "a127:s0002": "425fe28f9d15587b1fa47ca770f0286180a0eb9c0996b7ba4242653eb0e6b8fc",
    "a132:s0001": "c6ab9e066b21491a95058221c07b93ed9aa4bdd7a1bc8949ec939036188cf8fc",
    "a132:s0002": "1459689fda751b64b0feaee30c068b3a27fa2f48d27fa7bf623b6078d63b4b98",
}
_ROLE_FIELDS = {"canlogin": "rolcanlogin", "inherit": "rolinherit", "superuser": "rolsuper",
    "createdb": "rolcreatedb", "createrole": "rolcreaterole", "isreplication": "rolreplication", "bypassrls": "rolbypassrls"}
_ACK_ROLE = "dayu_published_brief_ack_owner"
_SURGERY = {
    "a102:s0008": ("trigger_create_and_enable_always", "7 original P1 relations; _immutable_request_v1; no explicit LOCK statement"),
    "a108:s0001": ("pg_proc_clone", "_read_brief_threshold_observations_v1 -> _read_brief_scalar_threshold_observations_v2"),
    "a114:s0018": ("trigger_drop_create_attach", "2 Q68 relations, drop2/create8 triggers; legacy and v2 exact guard bindings"),
}
_READ_FUNCTIONS = frozenset(("_assert_brief_ledger_gate_profile_v1", "_assert_eligible_brief_pause_profile_v2",
    "_assert_threshold_brief_pause_profile_v3", "_assert_p09_brief_pause_profile_v4",
    "_eligible_brief_pause_registry_manifest_v2", "_threshold_brief_pause_registry_manifest_v3", "_p09_brief_pause_registry_manifest_v4"))
_READ_BUILTINS = frozenset(("convert_to", "current_setting", "encode", "has_function_privilege", "sha256", "to_regprocedure", "to_regclass", "count"))
_READ_RELATIONS = frozenset(("pg_proc", "pg_trigger", "pg_roles"))
_READ_TABLE_COLUMNS = {"quant_artifacts": "schema_name", "human_decision_brief_inputs": "brief_input_version"}
_READ_SQL_TAGS = frozenset(("SelectStmt", "A_ArrayExpr", "A_Const", "A_Expr", "A_Star", "BoolExpr", "ColumnRef",
    "FuncCall", "JoinExpr", "List", "NullTest", "RangeSubselect", "RangeVar", "ResTarget", "SQLValueFunction",
    "String", "SubLink", "TypeCast", "RowExpr"))
_READ_PL_TAGS = frozenset(("PLpgSQL_stmt_block", "PLpgSQL_stmt_if", "PLpgSQL_stmt_raise", "PLpgSQL_stmt_return",
                         "PLpgSQL_stmt_execsql", "PLpgSQL_stmt_fors"))


@dataclass(frozen=True)
class ControlSource:
    """独立SHA白名单与原生SQL/PLpgSQL节点确定的控制原件，不从DO标签猜效果。"""

    identity: str
    digest: str
    kind: str
    role: str | None
    native: dict[str, JsonValue]


@dataclass
class _ReadFrame:
    """有限只读过程的标量与原目录行局部变量；不保存可执行SQL或推断的新对象。"""

    scalars: dict[str, JsonValue]
    records: dict[str, tuple[str, JsonValue]]


def _text(value: JsonValue) -> str:
    """参数为JSON标量；返回严格文本；形状错误抛ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_CONTROL_TEXT_REQUIRED")
    return value


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为原生String节点列表；返回名称序列；形状错误抛ValueError。"""
    return tuple(_text(record(record(item)["String"])["sval"]) for item in array(value))


def _plpgsql(source: bytes) -> dict[str, JsonValue]:
    """参数为固定DO或CREATE FUNCTION原文；返回PG16原生过程树；多函数或解析错误抛异常。"""
    value: JsonValue = json.loads(parse_plpgsql_json(source.decode()))
    values = array(value)
    if len(values) != 1:
        raise ValueError("Q60_CONTROL_PLPGSQL_SINGLE_REQUIRED")
    return record(record(values[0])["PLpgSQL_function"])


def _walk(value: JsonValue, key: str) -> list[JsonValue]:
    """参数为原生树与节点键；返回全部精确节点内容；无预期异常，不根据源标签或字符串存在性分类。"""
    result: list[JsonValue] = []
    if isinstance(value, dict):
        if key in value:
            result.append(value[key])
        for child in value.values():
            result.extend(_walk(child, key))
    elif isinstance(value, list):
        for child in value:
            result.extend(_walk(child, key))
    return result


def _role_source(node: dict[str, JsonValue]) -> str:
    """参数为原生CREATE ROLE；返回七个属性均显式false的角色名；成员/密码/额外选项或重复属性抛ValueError。"""
    if set(node) != {"stmt_type", "role", "options"} or node["stmt_type"] != "ROLESTMT_ROLE":
        raise ValueError("Q60_CONTROL_ROLE_SOURCE_UNSUPPORTED")
    names: set[str] = set()
    for item in array(node["options"]):
        option = record(record(item)["DefElem"])
        name = _text(option["defname"])
        if name in names or name not in _ROLE_FIELDS or record(record(option["arg"])["Boolean"]).get("boolval", False) is not False:
            raise ValueError("Q60_CONTROL_ROLE_ATTRIBUTES_REQUIRED")
        names.add(name)
    if names != _ROLE_FIELDS.keys():
        raise ValueError("Q60_CONTROL_ROLE_ATTRIBUTES_REQUIRED")
    return _text(node["role"])


def inspect_control_source(source: bytes) -> ControlSource:
    """参数为选中原字节；返回独立白名单身份和实际AST分类；漂移/未知源或未审形态抛ValueError。"""
    digest = sha256(source).hexdigest()
    matches = [identity for identity, expected in _PINS.items() if digest == expected]
    if len(matches) != 1:
        raise ValueError("Q60_CONTROL_SOURCE_NOT_ALLOWLISTED")
    identity = matches[0]
    native = parse_statement(source)
    if set(native) == {"CreateRoleStmt"}:
        return ControlSource(identity, digest, "role_create", _role_source(record(native["CreateRoleStmt"])), native)
    if set(native) == {"CreateExtensionStmt"}:
        if record(native["CreateExtensionStmt"])["extname"] != "uuid-ossp":
            raise ValueError("Q60_CONTROL_EXTENSION_UNEXPECTED")
        return ControlSource(identity, digest, "extension_authority_blocked", None, native)
    if set(native) == {"SelectStmt"}:
        return ControlSource(identity, digest, "assertion_select", None, native)
    if set(native) != {"DoStmt"}:
        raise ValueError("Q60_CONTROL_NATIVE_KIND_UNSUPPORTED")
    if identity in _INSTALL_PINS:
        _install_models()
        return ControlSource(identity, digest, "assertion_install_do", None, native)
    procedure = _plpgsql(source)
    if _walk(procedure, "PLpgSQL_stmt_dynexecute"):
        if identity not in _SURGERY:
            raise ValueError("Q60_CONTROL_UNREGISTERED_DYNAMIC_SQL")
        return ControlSource(identity, digest, "directory_surgery_handoff", None, native)
    statements = _walk(procedure, "PLpgSQL_stmt_execsql")
    if statements:
        if len(statements) != 1:
            raise ValueError("Q60_CONTROL_SQL_STATEMENT_UNSUPPORTED")
        sql = _text(record(record(record(statements[0])["sqlstmt"])["PLpgSQL_expr"])["query"])
        role = _role_source(record(parse_statement(sql.encode())["CreateRoleStmt"]))
        if role != _ACK_ROLE:
            raise ValueError("Q60_CONTROL_ACK_ROLE_UNEXPECTED")
        return ControlSource(identity, digest, "ack_role_create_if_absent", role, native)
    body = array(record(record(procedure["action"])["PLpgSQL_stmt_block"])["body"])
    if any(set(record(item)) - {"PLpgSQL_stmt_if", "PLpgSQL_stmt_perform", "PLpgSQL_stmt_return"} for item in body):
        raise ValueError("Q60_CONTROL_ASSERTION_CONTROL_FLOW_UNSUPPORTED")
    return ControlSource(identity, digest, "assertion_do", None, native)


def _read_tree(tree: JsonValue) -> tuple[set[str], set[tuple[str, str]]]:
    """参数为固定原生读查询/表达式；返回封闭内建callee与读关系；写入、锁、未知函数/类型/运算符均拒绝。"""
    calls: set[str] = set()
    relations: set[tuple[str, str]] = set()
    for _path, tag, node in surgery._walk(tree):
        if tag not in _READ_SQL_TAGS:
            raise ValueError("Q60_CONTROL_READ_SQL_NODE_UNSUPPORTED:" + tag)
        if tag == "SelectStmt" and any(key in node for key in ("intoClause", "lockingClause", "withClause")):
            raise ValueError("Q60_CONTROL_READ_QUERY_EFFECT_UNSUPPORTED")
        if tag == "FuncCall":
            names = _strings(node["funcname"])
            if names[-1] not in _READ_BUILTINS or names not in ((names[-1],), ("pg_catalog", names[-1])):
                raise ValueError("Q60_CONTROL_READ_CALLEE_NOT_CLOSED")
            calls.add(names[-1])
        elif tag == "RangeVar":
            schema, name = node.get("schemaname", "pg_catalog"), _text(node["relname"])
            if not (schema == "pg_catalog" and name in _READ_RELATIONS or schema == "dayu_platform" and name in _READ_TABLE_COLUMNS):
                raise ValueError("Q60_CONTROL_READ_RELATION_NOT_CLOSED")
            relations.add((_text(schema), name))
        elif tag == "TypeCast":
            names = _strings(record(node["typeName"])["names"])
            if names[-1] not in ("regrole", "regclass", "regprocedure") or names not in ((names[-1],), ("pg_catalog", names[-1])):
                raise ValueError("Q60_CONTROL_READ_CAST_UNSUPPORTED")
        elif tag == "A_Expr":
            if _strings(node["name"]) not in (("=",), ("<>",), ("@>",), ("||",)):
                raise ValueError("Q60_CONTROL_READ_OPERATOR_UNSUPPORTED")
        elif tag == "SQLValueFunction" and node["op"] not in ("SVFOP_CURRENT_USER", "SVFOP_SESSION_USER"):
            raise ValueError("Q60_CONTROL_READ_SESSION_VALUE_UNSUPPORTED")
    return calls, relations


@lru_cache(maxsize=1)
def _install_models() -> dict[str, dict[str, JsonValue]]:
    """参数无；返回固定模型中独立钉住的14份逐节点只读证明；数量/摘要/控制流/查询/闭包漂移即拒绝。"""
    models: dict[str, dict[str, JsonValue]] = {}
    for value in array(surgery.build_inventory(_ROOT)["entries"]):
        model = record(value)
        if model["classification"] != "assertion_only_syntax":
            continue
        identity = _text(model["id"])
        if _INSTALL_PINS.get(identity) != model["statement_sha256"]:
            raise ValueError("Q60_CONTROL_INSTALL_MODEL_PIN_MISMATCH")
        if model["dynamic_operations"] or model["unmodeled"] or model["direct_pg_proc_updates"]:
            raise ValueError("Q60_CONTROL_INSTALL_MODEL_EFFECT_UNPROVEN")
        for _path, tag, node in surgery._walk(model["native_plpgsql_ast"]):
            if tag.startswith("PLpgSQL_stmt_") and tag not in _READ_PL_TAGS:
                raise ValueError("Q60_CONTROL_READ_PROCEDURE_NODE_UNSUPPORTED:" + tag)
            if tag == "PLpgSQL_stmt_block" and "exceptions" in node:
                raise ValueError("Q60_CONTROL_READ_EXCEPTION_HANDLER_FORBIDDEN")
            if tag == "PLpgSQL_stmt_if":
                branch = array(node["then_body"])
                if len(branch) != 1 or set(record(branch[0])) != {"PLpgSQL_stmt_raise"} or node.get("else_body") or node.get("elsif_list"):
                    raise ValueError("Q60_CONTROL_READ_FAILURE_BRANCH_UNSUPPORTED")
        for query in array(model["queries"]):
            _read_tree(record(query)["native_ast"])
        models[identity] = model
    if models.keys() != _INSTALL_PINS.keys():
        raise ValueError("Q60_CONTROL_INSTALL_MODEL_INCOMPLETE")
    return models


@lru_cache(maxsize=1)
def _policy_sources() -> tuple[dict[str, bytes], dict[str, dict[str, JsonValue]]]:
    """参数无；返回独立固定v1全部原件及选中37步引用；任意整件/selector/SHA漂移抛ValueError/OSError。"""
    raw = (_ROOT / _POLICY).read_bytes()
    if sha256(raw).hexdigest() != _POLICY_SHA:
        raise ValueError("Q60_CONTROL_POLICY_PIN_MISMATCH")
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict):
        raise ValueError("Q60_CONTROL_POLICY_SHAPE")
    cache: dict[str, bytes] = {}
    pins: dict[str, tuple[int, str]] = {}
    units: dict[str, bytes] = {}
    references: dict[str, dict[str, JsonValue]] = {}
    for step in order.rows(document, "steps"):
        reference = record(step["source_reference"])
        if reference.get("source") is None or reference.get("selector") is None:
            continue
        path = _text(reference["source"])
        if path not in cache:
            cache[path] = read_source(_ROOT, _ROOT.parent, path)
            pins[path] = len(cache[path]), sha256(cache[path]).hexdigest()
        if pins[path] != (reference["asset_bytes"], reference["asset_sha256"]):
            raise ValueError("Q60_CONTROL_ASSET_PIN_MISMATCH")
        start, end = array(reference["selector"])
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(cache[path]):
            raise ValueError("Q60_CONTROL_SELECTOR_INVALID")
        source = cache[path][start:end]
        if sha256(source).hexdigest() != reference["sha256"]:
            raise ValueError("Q60_CONTROL_STATEMENT_PIN_MISMATCH")
        identity = _text(step["id"])
        units[identity] = source
        if identity in _PINS:
            if sha256(source).hexdigest() != _PINS[identity]:
                raise ValueError("Q60_CONTROL_ALLOWLIST_PIN_MISMATCH")
            references[identity] = reference
    if references.keys() != _PINS.keys():
        raise ValueError("Q60_CONTROL_ALLOWLIST_INCOMPLETE")
    return units, references


def selected_control_sources() -> dict[str, bytes]:
    """参数无；返回经整件/单元双pin的37份原文；缺件或漂移抛ValueError/OSError，不自动刷新白名单。"""
    units, _ = _policy_sources()
    return {identity: units[identity] for identity in _PINS}


def inventory_unparsed_controls() -> dict[str, JsonValue]:
    """参数无；返回37份原生分类、真实前驱与手术移交；不访问PG，不把缺闭包标ready。"""
    units, references = _policy_sources()
    counts: dict[str, JsonValue] = {}
    entries: list[JsonValue] = []
    for identity in _PINS:
        item = inspect_control_source(units[identity])
        count = counts.get(item.kind, 0)
        assert type(count) is int
        counts[item.kind] = count + 1
        entry: dict[str, JsonValue] = {"id": identity, "sha256": item.digest, "kind": item.kind, "role": item.role,
            "source_reference": references[identity], "installable": False}
        if identity in _SURGERY:
            effect, targets = _SURGERY[identity]
            entry.update({"handoff_owner": "Mendel_directory_surgery", "actual_effect": effect, "targets": targets})
        if item.kind == "extension_authority_blocked":
            entry["blocked_reason"] = "uuid-ossp version/control/member/object/owner authority not frozen; do not install"
        if item.kind in ("assertion_do", "assertion_select", "assertion_install_do"):
            entry["required_invariants"] = "native IF failure predicates must actually be false; pinned callee body/owner/config/ACL and manifest closure; original guard hashes, trigger topology and FK validation"
            entry["predecessor_source_authority"] = "fixed v1 source_reference and original CREATE/guard/trigger/FK units; never bootstrap or substitute objects"
        if item.kind == "assertion_install_do":
            model = _install_models()[identity]
            entry["native_read_proof"] = {"classification": model["classification"], "queries": model["queries"],
                "finite_loops": model["finite_loops"], "source_object_lookups": model["source_object_lookups"],
                "user_callees": [], "runtime_validation_status": "not_run"}
        if item.kind == "ack_role_create_if_absent":
            entry["blocked_if_existing"] = "original M3 ACK role needs separate genuine-lineage admission; this handler never adopts even a seven-false existing role"
        entries.append(entry)
    return {"count": len(entries), "counts": counts, "entries": entries, "installable": False, "sql_executed": False}


def _role_postcheck(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue], role: str) -> dict[str, JsonValue]:
    """参数为前后完整目录及源角色；返回唯一新增实际角色；七false/默认属性/无member/其它目录任一漂移即55000。"""
    added = tables._new_rows(connection, before, after, "roles", ("oid",))
    if len(added) != 1:
        guard._deny(connection, "55000", "Q60_CONTROL_ROLE_OBJECT_SET_MISMATCH")
    row = added[0]
    expected: dict[str, JsonValue] = {"oid": row["oid"], "rolname": role, "rolconnlimit": -1, "rolpassword": "********",
        "rolvaliduntil": None, "rolconfig": None, **{field: False for field in _ROLE_FIELDS.values()}}
    if row != expected:
        guard._deny(connection, "55000", "Q60_CONTROL_ROLE_ATTRIBUTES_MISMATCH")
    for key in before:
        if key != "roles" and before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_CONTROL_UNDECLARED_CATALOG_CHANGE:" + key)
    if any(row["oid"] in (member["roleid"], member["member"]) for member in guard._entries(after, "members")):
        guard._deny(connection, "55000", "Q60_CONTROL_ROLE_MEMBERSHIP_FORBIDDEN")
    return row


@lru_cache(maxsize=None)
def _read_function_source(name: str) -> bytes:
    """参数为封闭只读断言/manifest名称；返回固定原CREATE字节；未知名称、缺件或重定义抛ValueError。"""
    if name not in _READ_FUNCTIONS:
        raise ValueError("Q60_CONTROL_READ_CALL_NOT_DECLARED:" + name)
    units, _ = _policy_sources()
    matches: list[bytes] = []
    for source in units.values():
        if name.encode() not in source or b"CREATE FUNCTION" not in source[:300]:
            continue
        statement = parse_statement(source)
        if "CreateFunctionStmt" in statement and _strings(record(statement["CreateFunctionStmt"])["funcname"]) == ("dayu_platform", name):
            matches.append(source)
    if len(matches) != 1:
        raise ValueError("Q60_CONTROL_READ_SOURCE_MISSING_OR_REDEFINED:" + name)
    return matches[0]


def _dayu_calls(statement: dict[str, JsonValue]) -> set[str]:
    """参数为原生SQL树；返回显式dayu零参调用；未支持的dayu调用形态抛ValueError。"""
    result: set[str] = set()
    for value in _walk(statement, "FuncCall"):
        call = record(value)
        names = _strings(call["funcname"])
        if names and names[0].startswith("dayu_"):
            if len(names) != 2 or names[0] != "dayu_platform" or call.get("args"):
                raise ValueError("Q60_CONTROL_READ_CALL_BINDING_UNSUPPORTED")
            result.add(names[1])
    return result


def _read_function_proof(connection: Connection, before: dict[str, JsonValue], name: str, bootstrap_owner: bool,
                         seen: set[str]) -> list[JsonValue]:
    """参数为固定零参只读callee及前像；返回源body/owner/config/ACL与闭合manifest证明；缺件/漂移即拒绝。"""
    if name in seen:
        return []
    seen.add(name)
    source = _read_function_source(name)
    specification = guard.compile_function_source(source)
    oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", ("dayu_platform." + name + "()",)).scalar_one()
    rows = [row for row in guard._entries(before, "routines") if row["oid"] == oid]
    if len(rows) != 1:
        guard._deny(connection, "42883", "Q60_CONTROL_PREDECESSOR_FUNCTION_MISSING:" + name)
    row = rows[0]
    owner_name: JsonValue = connection.exec_driver_sql("SELECT current_user::text").scalar_one() if bootstrap_owner else "dayu_platform_function_owner"
    owners = [role for role in guard._entries(before, "roles") if role["rolname"] == owner_name]
    if len(owners) != 1:
        guard._deny(connection, "42704", "Q60_CONTROL_PREDECESSOR_OWNER_MISSING")
    language: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_language WHERE lanname=%s", (specification.language,)).scalar_one()
    result_type: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regtype(%s)::oid::text", (specification.result,)).scalar_one()
    tables._expect(connection, row, {"prosrc": specification.body, "proowner": owners[0]["oid"], "prolang": language,
        "prorettype": result_type, "pronargs": 0, "proargtypes": [], "prokind": "f", "prosecdef": False,
        "provolatile": specification.volatility, "proconfig": guard._configs(connection, specification),
        "proretset": False, "proargdefaults": None, "prosqlbody": None}, name)
    if bootstrap_owner:
        if row["proacl"] is not None:
            guard._deny(connection, "55000", "Q60_CONTROL_ASSERTION_CREATE_PHASE_ACL_MISMATCH")
    elif connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_proc p CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a WHERE p.oid=%s::oid AND (a.grantee<>p.proowner OR a.is_grantable))", (oid,)).scalar_one() is True:
        guard._deny(connection, "55000", "Q60_CONTROL_ASSERTION_PRIVATE_ACL_MISMATCH")
    proof: list[JsonValue] = [{"function": "dayu_platform." + name + "()", "oid": int(guard._oid(row)),
        "source_sha256": sha256(source).hexdigest(), "prosrc_sha256": sha256(specification.body.encode()).hexdigest(), "catalog_row": row}]
    queries: list[str] = []
    if specification.language == "plpgsql":
        procedure = _plpgsql(source)
        body = array(record(record(procedure["action"])["PLpgSQL_stmt_block"])["body"])
        if any(set(record(item)) - {"PLpgSQL_stmt_if", "PLpgSQL_stmt_return"} for item in body):
            raise ValueError("Q60_CONTROL_ASSERTION_CALLEE_FLOW_UNSUPPORTED")
        queries.extend(_text(record(record(record(item)["cond"])["PLpgSQL_expr"])["query"]) for item in _walk(procedure, "PLpgSQL_stmt_if"))
    elif specification.language == "sql":
        queries.append(specification.body)
    else:
        raise ValueError("Q60_CONTROL_ASSERTION_CALLEE_LANGUAGE_UNSUPPORTED")
    for query in queries:
        statement = parse_statement((query if specification.language == "sql" else "SELECT (" + query + ")").encode())
        if set(statement) != {"SelectStmt"}:
            raise ValueError("Q60_CONTROL_ASSERTION_CALLEE_NOT_READONLY")
        for child in _dayu_calls(statement):
            proof.extend(_read_function_proof(connection, before, child, False, seen))
    return proof


def _assertion_plan(connection: Connection, before: dict[str, JsonValue], source: bytes, item: ControlSource) -> tuple[list[str], list[JsonValue]]:
    """参数为已白名单化断言；返回原生IF失败条件及实际callee证明；未知绑定/缺闭包即拒绝，不造原件。"""
    proof: list[JsonValue] = []
    conditions: list[str] = []
    if item.kind == "assertion_select":
        calls = _dayu_calls(item.native)
        if calls != {"_assert_brief_ledger_gate_profile_v1"}:
            raise ValueError("Q60_CONTROL_SELECT_TARGET_UNSUPPORTED")
        for name in calls:
            proof.extend(_read_function_proof(connection, before, name, True, set()))
            procedure = _plpgsql(_read_function_source(name))
            conditions.extend(_text(record(record(record(condition)["cond"])["PLpgSQL_expr"])["query"])
                              for condition in _walk(procedure, "PLpgSQL_stmt_if"))
        if not conditions:
            raise ValueError("Q60_CONTROL_SELECT_ACTUAL_INVARIANT_REQUIRED")
        return conditions, proof
    procedure = _plpgsql(source)
    guard_oid: JsonValue = None
    for datum in array(procedure["datums"]):
        variable = record(datum).get("PLpgSQL_var")
        if isinstance(variable, dict) and variable.get("refname") == "guard_oid":
            query = _text(record(record(variable["default_val"])["PLpgSQL_expr"])["query"])
            guard_oid = connection.exec_driver_sql("SELECT (" + query + ")::oid::text", execution_options={"no_parameters": True}).scalar_one()
            if guard_oid is None:
                guard._deny(connection, "42704", "Q60_CONTROL_PREDECESSOR_GUARD_MISSING:_guard_bounded_brief_rows_v1")
    for perform in _walk(procedure, "PLpgSQL_stmt_perform"):
        query = _text(record(record(record(perform)["expr"])["PLpgSQL_expr"])["query"])
        calls = _dayu_calls(parse_statement(query.encode()))
        if len(calls) != 1:
            raise ValueError("Q60_CONTROL_PERFORM_TARGET_UNSUPPORTED")
        for name in calls:
            proof.extend(_read_function_proof(connection, before, name, False, set()))
    for condition in _walk(procedure, "PLpgSQL_stmt_if"):
        node = record(condition)
        if len(array(node["then_body"])) != 1 or "PLpgSQL_stmt_raise" not in record(array(node["then_body"])[0]):
            raise ValueError("Q60_CONTROL_ASSERTION_FAILURE_BRANCH_UNSUPPORTED")
        query = _text(record(record(node["cond"])["PLpgSQL_expr"])["query"])
        if guard_oid is not None:
            query = re.sub(r"\bguard_oid\b", _text(guard_oid), query)
        if set(parse_statement(("SELECT (" + query + ")").encode())) != {"SelectStmt"}:
            raise ValueError("Q60_CONTROL_ASSERTION_CONDITION_UNSUPPORTED")
        conditions.append(query)
    if not conditions:
        raise ValueError("Q60_CONTROL_ASSERTION_INVARIANT_REQUIRED")
    return conditions, proof


def _install_read_proof(connection: Connection, model: dict[str, JsonValue]) -> list[JsonValue]:
    """参数为实际连接和逐节点只读模型；返回实际callee OID/owner/目录与引用；非内建绑定/RLS/规则或读列漂移即PG拒绝。"""
    schemas: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.current_schemas(true)::text[]").scalar_one()
    if not isinstance(schemas, list) or not schemas or schemas[0] != "pg_catalog":
        guard._deny(connection, "0A000", "Q60_CONTROL_READ_SEARCH_PATH_UNPROVEN")
    calls: set[str] = set()
    relations: set[tuple[str, str]] = set()
    signatures: set[str] = set()
    for value in array(model["queries"]):
        tree = record(value)["native_ast"]
        query_calls, query_relations = _read_tree(tree)
        calls.update(query_calls)
        relations.update(query_relations)
        for _path, tag, node in surgery._walk(tree):
            if tag == "A_Const" and "sval" in node:
                literal = _text(record(node["sval"])["sval"])
                if literal.startswith("dayu_") and "(" in literal:
                    signatures.add(literal)
    proof: list[JsonValue] = []
    shadowed: JsonValue = connection.exec_driver_sql("SELECT EXISTS(SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname<>'pg_catalog' AND n.nspname=ANY(pg_catalog.current_schemas(true)) AND p.proname=ANY(%s::text[]))", (sorted(calls),)).scalar_one()
    if shadowed is not False:
        guard._deny(connection, "0A000", "Q60_CONTROL_READ_OVERLOAD_BINDING_UNPROVEN")
    for name in sorted(calls):
        actual: JsonValue = connection.exec_driver_sql("SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace JOIN pg_catalog.pg_language l ON l.oid=p.prolang WHERE n.nspname='pg_catalog' AND p.proname=%s AND l.lanname IN ('internal','c') AND p.provolatile IN ('i','s') AND p.prokind IN ('f','a') AND NOT p.prosecdef", (name,)).scalar_one()
        if not isinstance(actual, list) or not actual:
            guard._deny(connection, "0A000", "Q60_CONTROL_BUILTIN_CALLEE_UNPROVEN:" + name)
        total: JsonValue = connection.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='pg_catalog' AND p.proname=%s", (name,)).scalar_one()
        if total != len(array(actual)):
            guard._deny(connection, "0A000", "Q60_CONTROL_BUILTIN_OVERLOAD_UNPROVEN:" + name)
        proof.append({"builtin": "pg_catalog." + name, "catalog_rows": actual, "closure": "native_builtin_no_user_callee"})
    for schema, name in sorted(relations):
        identity = schema + "." + name
        row: JsonValue = connection.exec_driver_sql("SELECT to_jsonb(c) FROM pg_catalog.pg_class c WHERE c.oid=pg_catalog.to_regclass(%s)", (identity,)).scalar_one_or_none()
        if not isinstance(row, dict):
            guard._deny(connection, "42P01", "Q60_CONTROL_READ_RELATION_MISSING:" + identity)
        relation_row = record(row)
        if schema == "pg_catalog":
            if connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)=pg_catalog.to_regclass(%s)", (name, identity)).scalar_one() is not True:
                guard._deny(connection, "0A000", "Q60_CONTROL_CATALOG_RELATION_SHADOWED")
        else:
            if relation_row["relkind"] != "r" or relation_row["relhasrules"] is not False or connection.exec_driver_sql("SELECT pg_catalog.row_security_active(%s::oid)", (relation_row["oid"],)).scalar_one() is not False:
                guard._deny(connection, "0A000", "Q60_CONTROL_READ_TABLE_EFFECT_UNPROVEN:" + identity)
            column = _READ_TABLE_COLUMNS[name]
            expected_type = _read_column_source(name, column)
            matches: JsonValue = connection.exec_driver_sql("SELECT a.atttypid=pg_catalog.to_regtype(%s)::oid FROM pg_catalog.pg_attribute a WHERE a.attrelid=%s::oid AND a.attname=%s AND NOT a.attisdropped", (expected_type, relation_row["oid"], column)).scalar_one_or_none()
            if matches is not True:
                guard._deny(connection, "0A000", "Q60_CONTROL_READ_TABLE_COLUMN_UNPROVEN:" + identity)
        proof.append({"read_relation": identity, "catalog_row": row, "called": False})
    for signature in sorted(signatures):
        oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regprocedure(%s)::oid::text", (signature,)).scalar_one()
        row = connection.exec_driver_sql("SELECT to_jsonb(p) FROM pg_catalog.pg_proc p WHERE p.oid=%s::oid", (oid,)).scalar_one_or_none()
        proof.append({"referenced_regprocedure": signature, "oid": oid, "catalog_row": row, "called": False})
    for value in array(model["source_object_lookups"]):
        lookup = record(value)
        kind, target = _text(lookup["kind"]), lookup["value"]
        if not isinstance(target, str):
            continue
        catalogs = {"regrole": ("pg_roles", "to_regrole"), "regclass": ("pg_class", "to_regclass")}
        if kind in catalogs:
            catalog, function = catalogs[kind]
            actual = connection.exec_driver_sql("SELECT to_jsonb(r) FROM pg_catalog." + catalog + " r WHERE r.oid=pg_catalog." + function + "(%s)", (target,)).scalar_one_or_none()
            proof.append({"source_object_lookup": lookup, "catalog_row": actual, "called": False})
    return proof


@lru_cache(maxsize=None)
def _read_column_source(relation: str, column: str) -> str:
    """参数为固定读表及读列；返回独立原CREATE中的内建类型；缺件/重定义/非内建类型抛ValueError，不拿采样作期望。"""
    units, _ = _policy_sources()
    matches: list[str] = []
    for source in units.values():
        if relation.encode() not in source or b"CREATE TABLE" not in source[:300]:
            continue
        statement = parse_statement(source)
        if "CreateStmt" not in statement:
            continue
        create = record(statement["CreateStmt"])
        table = record(create["relation"])
        if table.get("schemaname") != "dayu_platform" or table["relname"] != relation:
            continue
        for element in array(create["tableElts"]):
            definition = record(record(element)["ColumnDef"])
            if definition["colname"] == column:
                names = _strings(record(definition["typeName"])["names"])
                if names[0] != "pg_catalog" or len(names) != 2:
                    raise ValueError("Q60_CONTROL_READ_COLUMN_BUILTIN_REQUIRED")
                matches.append(".".join(names))
    if len(matches) != 1:
        raise ValueError("Q60_CONTROL_READ_COLUMN_SOURCE_MISSING_OR_REDEFINED")
    return matches[0]


def _frame_from(frame: _ReadFrame) -> tuple[str, tuple[JsonValue, ...]]:
    """参数为源局部变量；返回显式有类型的只读FROM及绑定参数；非白名单标识符/行类型/标量抛ValueError。"""
    columns: list[str] = []
    parameters: list[JsonValue] = []
    for name, value in frame.scalars.items():
        if re.fullmatch(r"[a-z_][a-z_0-9]*", name) is None or not isinstance(value, (str, bool)):
            raise ValueError("Q60_CONTROL_READ_SCALAR_UNSUPPORTED")
        columns.append("%s::" + ("boolean" if isinstance(value, bool) else "text") + ' AS "' + name + '"')
        parameters.append(value)
    result = "(SELECT " + ",".join(columns) + ") AS q60_read_context"
    for name, (kind, value) in frame.records.items():
        if re.fullmatch(r"[a-z_][a-z_0-9]*", name) is None or kind not in ("pg_proc", "pg_trigger"):
            raise ValueError("Q60_CONTROL_READ_RECORD_UNSUPPORTED")
        result += " CROSS JOIN pg_catalog.json_populate_record(NULL::pg_catalog." + kind + ',%s::json) AS "' + name + '"'
        parameters.append(json.dumps(value if value is not None else {}))
    return result, tuple(parameters)


def _read_into(connection: Connection, node: dict[str, JsonValue], frame: _ReadFrame, proof: list[JsonValue]) -> None:
    """参数为原SELECT INTO、局部变量及证明列表；返回无并记录真实目录行/FOUND；非单目录行读取或严格行数不符拒绝。"""
    if node.get("into") is not True:
        raise ValueError("Q60_CONTROL_READ_INTO_REQUIRED")
    query = _text(record(record(node["sqlstmt"])["PLpgSQL_expr"])["query"])
    tree = parse_statement(query.encode())
    _calls, relations = _read_tree(tree)
    if len(relations) != 1:
        raise ValueError("Q60_CONTROL_READ_RECORD_RELATION_UNSUPPORTED")
    schema, kind = next(iter(relations))
    if schema != "pg_catalog" or kind not in ("pg_proc", "pg_trigger"):
        raise ValueError("Q60_CONTROL_READ_RECORD_TYPE_UNSUPPORTED")
    target = record(node["target"])
    if "PLpgSQL_rec" in target:
        name = _text(record(target["PLpgSQL_rec"])["refname"])
    else:
        fields = array(record(target["PLpgSQL_row"])["fields"])
        if len(fields) != 1:
            raise ValueError("Q60_CONTROL_READ_INTO_TARGET_UNSUPPORTED")
        name = _text(record(fields[0])["name"])
    context, parameters = _frame_from(frame)
    rows: list[JsonValue] = list(connection.exec_driver_sql("SELECT pg_catalog.to_jsonb(q60_row) FROM " + context + " CROSS JOIN LATERAL (" + query + ") AS q60_row", parameters).scalars())
    if len(rows) > 1 or node.get("strict") is True and not rows:
        guard._deny(connection, "55000", "Q60_CONTROL_READ_INTO_CARDINALITY_MISMATCH")
    frame.records[name] = kind, rows[0] if rows else None
    frame.scalars["found"] = bool(rows)
    proof.append({"source_read_query": query, "record_variable": name, "found": bool(rows), "actual_row": rows[0] if rows else None})


def _read_conditions(connection: Connection, body: list[JsonValue], frame: _ReadFrame,
                     invariants: list[JsonValue], proof: list[JsonValue]) -> None:
    """参数为已证明只读的源过程体与有限变量；返回无并逐IF/逐循环记录实际失败条件；非false/未知控制流立即PG拒绝。"""
    for item in body:
        statement = record(item)
        if "PLpgSQL_stmt_return" in statement:
            if statement["PLpgSQL_stmt_return"]:
                raise ValueError("Q60_CONTROL_READ_RETURN_VALUE_UNSUPPORTED")
        elif "PLpgSQL_stmt_if" in statement:
            node = record(statement["PLpgSQL_stmt_if"])
            query = _text(record(record(node["cond"])["PLpgSQL_expr"])["query"])
            context, parameters = _frame_from(frame)
            actual: JsonValue = connection.exec_driver_sql("SELECT (" + query + ")::boolean FROM " + context, parameters).scalar_one()
            if actual is not False:
                guard._deny(connection, "55000", "Q60_CONTROL_ASSERTION_INVARIANT_NOT_PROVEN")
            invariants.append({"source_failure_condition": query, "actual_failure_condition": actual,
                               "bindings": dict(frame.scalars), "result": "pass"})
        elif "PLpgSQL_stmt_execsql" in statement:
            _read_into(connection, record(statement["PLpgSQL_stmt_execsql"]), frame, proof)
        elif "PLpgSQL_stmt_fors" in statement:
            node = record(statement["PLpgSQL_stmt_fors"])
            query = _text(record(record(node["query"])["PLpgSQL_expr"])["query"])
            values = array(record(parse_statement(query.encode())["SelectStmt"])["valuesLists"])
            names = [_text(record(field)["name"]) for field in array(record(record(node["var"])["PLpgSQL_row"])["fields"])]
            for value in values:
                elements = array(record(record(value)["List"])["items"])
                if len(elements) != len(names):
                    raise ValueError("Q60_CONTROL_READ_LOOP_ARITY_MISMATCH")
                for name, element in zip(names, elements, strict=True):
                    scalar = surgery._evaluate(element, {})
                    if not isinstance(scalar, str):
                        raise ValueError("Q60_CONTROL_READ_LOOP_VALUE_UNSUPPORTED")
                    frame.scalars[name] = scalar
                _read_conditions(connection, array(node["body"]), frame, invariants, proof)
            frame.scalars["found"] = bool(values)
        else:
            raise ValueError("Q60_CONTROL_READ_STATEMENT_UNSUPPORTED")


def _install_invariants(connection: Connection, source: bytes, model: dict[str, JsonValue], proof: list[JsonValue]) -> list[JsonValue]:
    """参数为实际连接、已执行原件及只读模型；返回逐失败条件/有限绑定的真实证明；局部默认值或过程未支持即拒绝。"""
    scalars: dict[str, JsonValue] = {"found": False}
    for name, value in record(model["declaration_values"]).items():
        if not isinstance(value, str):
            raise ValueError("Q60_CONTROL_READ_DEFAULT_UNSUPPORTED")
        scalars[name] = value
    procedure = _plpgsql(source)
    invariants: list[JsonValue] = []
    _read_conditions(connection, array(record(record(procedure["action"])["PLpgSQL_stmt_block"])["body"]),
                     _ReadFrame(scalars, {}), invariants, proof)
    if not invariants:
        raise ValueError("Q60_CONTROL_READ_ACTUAL_INVARIANTS_REQUIRED")
    return invariants


def execute_verified_unparsed_control(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                                     source: bytes) -> dict[str, JsonValue]:
    """参数为原根锁、逐步前像和精确原字节；返回真实角色或断言不变量/完整后像；未知源/漂移/缺前驱/手术/扩展均PG拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        item = inspect_control_source(source)
    except ValueError as error:
        guard._deny(connection, "55000", str(error))
        raise AssertionError("unreachable")
    if item.kind == "directory_surgery_handoff":
        guard._deny(connection, "0A000", "Q60_CONTROL_DIRECTORY_SURGERY_REQUIRED:" + item.identity)
    if item.kind == "extension_authority_blocked":
        guard._deny(connection, "0A000", "Q60_CONTROL_EXTENSION_AUTHORITY_REQUIRED:uuid-ossp")
    conditions: list[str] = []
    proof: list[JsonValue] = []
    install_model: dict[str, JsonValue] | None = None
    install_read_before: list[JsonValue] = []
    if item.role is not None:
        if any(role["rolname"] == item.role for role in guard._entries(before, "roles")):
            guard._deny(connection, "42501", "Q60_CONTROL_EXISTING_ROLE_NOT_ADOPTABLE:" + item.role)
    elif item.kind == "assertion_install_do":
        try:
            install_model = _install_models()[item.identity]
            proof = _install_read_proof(connection, install_model)
            install_read_before = list(proof)
        except ValueError as error:
            guard._deny(connection, "0A000", "Q60_CONTROL_ASSERTION_CLOSURE_UNPROVEN:" + str(error))
    else:
        try:
            conditions, proof = _assertion_plan(connection, before, source, item)
        except ValueError as error:
            guard._deny(connection, "0A000", "Q60_CONTROL_ASSERTION_CLOSURE_UNPROVEN:" + str(error))
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    invariants: list[JsonValue] = []
    for query in conditions:
        actual: JsonValue = connection.exec_driver_sql("SELECT (" + query + ")::boolean", execution_options={"no_parameters": True}).scalar_one()
        if actual is not False:
            guard._deny(connection, "55000", "Q60_CONTROL_ASSERTION_INVARIANT_NOT_PROVEN")
        invariants.append({"source_failure_condition": query, "actual_failure_condition": actual, "result": "pass"})
    if install_model is not None:
        try:
            invariants = _install_invariants(connection, source, install_model, proof)
            if _install_read_proof(connection, install_model) != install_read_before:
                guard._deny(connection, "55000", "Q60_CONTROL_READ_BINDING_CATALOG_CHANGED")
        except ValueError as error:
            guard._deny(connection, "0A000", "Q60_CONTROL_ASSERTION_INVARIANT_UNSUPPORTED:" + str(error))
    after = tables.capture_table_catalog(connection, witness)
    role_row: dict[str, JsonValue] | None = None
    if item.role is not None:
        role_row = _role_postcheck(connection, before, after, item.role)
    elif after != before:
        guard._deny(connection, "55000", "Q60_CONTROL_ASSERTION_MUTATED_CATALOG")
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "source_semantics_match": True, "exact_object_delta": True,
        "source_id": item.identity, "source_sha256": item.digest, "kind": item.kind,
        "classid": "pg_catalog.pg_authid" if role_row else None, "oid": int(guard._oid(role_row)) if role_row else None,
        "catalog_row": role_row, "catalog": after, "invariants": invariants, "callee_proofs": proof,
        "body": {"validation_status": "ran", "result": "pass", "reason": "exact native source, role attributes or actual assertion conditions and pinned read callees verified"}}
