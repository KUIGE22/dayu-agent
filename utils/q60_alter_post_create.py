"""Q60 固定非ACL ALTER的受保护执行与全目录验后核验；不修改既有根前驱对象或签发安装成功。"""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from pglast.parser import ParseError
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_install_order as order
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils.build_q60_formal_inputs import read_source
from utils.q60_pg16_ast import array, parse_statement, record

_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v1.json"
_POLICY_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_CLASS = "1259"
_TYPE = "1247"
_PROC = "1255"
_NAMESPACE = "2615"
_TRIGGER = "2620"
_ROLE = "1260"
_BOOTSTRAP = "10"
_PUBLIC = "0"
_OWNER_KEYS = {"relations": "relowner", "toast_relations": "relowner", "types": "typowner",
               "routines": "proowner", "namespaces": "nspowner"}
_ACL_KEYS = {"relations": "relacl", "toast_relations": "relacl", "types": "typacl",
             "routines": "proacl", "namespaces": "nspacl", "columns": "attacl"}
_CLASSES = {"relations": _CLASS, "toast_relations": _CLASS, "types": _TYPE,
            "routines": _PROC, "namespaces": _NAMESPACE, "triggers": _TRIGGER, "columns": _CLASS}
_OPERATIONS = {"AT_ChangeOwner": "owner", "AT_EnableRowSecurity": "enable_rls",
               "AT_ForceRowSecurity": "force_rls", "AT_EnableAlwaysTrig": "trigger_always"}


@dataclass(frozen=True)
class AlterSource:
    """原生AST独立声明的对象身份、动作和角色，不含预测OID或实库采样期望。"""

    kind: str
    name: str
    operation: str
    role_kind: str | None
    role_name: str | None
    trigger: str | None


@dataclass(frozen=True)
class Target:
    """源限定名绑定到本步前像中的真实目录行。"""

    key: str
    classid: str
    oid: str
    row: dict[str, JsonValue]
    relation: dict[str, JsonValue] | None


@dataclass(frozen=True)
class Change:
    """从源动作和原前像独立推导的唯一行差量；ACL仅按原权限的owner替换计算。"""

    key: str
    row: dict[str, JsonValue]
    field: str
    value: JsonValue
    old_owner: str | None
    new_owner: str | None


def _text(value: JsonValue) -> str:
    """参数为JSON标量；返回严格字符串；形状不符抛ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_ALTER_TEXT_REQUIRED")
    return value


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为原生String列表；返回保留大小写的分量；形状不符抛ValueError。"""
    return tuple(_text(record(record(item)["String"])["sval"]) for item in array(value))


def _quoted(name: str) -> str:
    """参数为原标识符；返回双引号SQL名；NUL抛ValueError。"""
    if "\x00" in name:
        raise ValueError("Q60_ALTER_IDENTIFIER_INVALID")
    return '"' + name.replace('"', '""') + '"'


def _name(names: tuple[str, ...]) -> str:
    """参数为名称分量；返回精确限定名；空或超过schema限定层数抛ValueError。"""
    if not 1 <= len(names) <= 2:
        raise ValueError("Q60_ALTER_NAME_UNSUPPORTED")
    return ".".join(_quoted(value) for value in names)


def _type_name(value: JsonValue) -> str:
    """参数为原生函数参数TypeName；返回不含typmod的函数身份类型SQL；非常量修饰符/setof/复杂数组抛ValueError。"""
    node = record(value)
    if set(node) - {"names", "typemod", "location", "arrayBounds", "typmods"}:
        raise ValueError("Q60_ALTER_ARGUMENT_TYPE_UNSUPPORTED")
    for modifier in array(node.get("typmods", [])):
        constant = record(record(modifier)["A_Const"])
        if "ival" not in constant or type(record(constant["ival"]).get("ival", 0)) is not int:
            raise ValueError("Q60_ALTER_ARGUMENT_MODIFIER_UNSUPPORTED")
    name = _name(_strings(node["names"]))
    bounds = array(node.get("arrayBounds", []))
    if len(bounds) > 1:
        raise ValueError("Q60_ALTER_ARGUMENT_ARRAY_UNSUPPORTED")
    if bounds and record(record(bounds[0])["Integer"]).get("ival") != -1:
        raise ValueError("Q60_ALTER_ARGUMENT_ARRAY_UNSUPPORTED")
    return name + ("[]" if bounds else "")


def _role(value: JsonValue) -> tuple[str, str | None]:
    """参数为原生RoleSpec；返回角色种类和显式名称；其它角色表达式抛ValueError。"""
    node = record(value)
    if set(node) - {"roletype", "rolename", "location"}:
        raise ValueError("Q60_ALTER_ROLE_UNSUPPORTED")
    kind = _text(node["roletype"])
    if kind not in ("ROLESPEC_CSTRING", "ROLESPEC_CURRENT_USER", "ROLESPEC_CURRENT_ROLE", "ROLESPEC_SESSION_USER"):
        raise ValueError("Q60_ALTER_ROLE_UNSUPPORTED")
    return kind, _text(node["rolename"]) if kind == "ROLESPEC_CSTRING" else None


def compile_alter_source(source: bytes) -> AlterSource:
    """参数为唯一固定ALTER；返回独立动作语义；不支持的变更、DDL或多命令抛ValueError/原生解析异常。"""
    statement = parse_statement(source)
    if set(statement) == {"AlterTableStmt"}:
        node = record(statement["AlterTableStmt"])
        object_type = node.get("objtype")
        if set(node) - {"relation", "cmds", "objtype"} or object_type not in ("OBJECT_TABLE", "OBJECT_VIEW"):
            raise ValueError("Q60_ALTER_TABLE_UNSUPPORTED")
        relation = record(node["relation"])
        if set(relation) - {"schemaname", "relname", "inh", "relpersistence", "location"} or relation.get("relpersistence") != "p":
            raise ValueError("Q60_ALTER_RELATION_UNSUPPORTED")
        name = _name((_text(relation["schemaname"]), _text(relation["relname"])))
        commands = array(node["cmds"])
        if len(commands) != 1:
            raise ValueError("Q60_ALTER_SINGLE_COMMAND_REQUIRED")
        command = record(record(commands[0])["AlterTableCmd"])
        if set(command) - {"subtype", "newowner", "name", "behavior"} or command.get("subtype") not in _OPERATIONS:
            raise ValueError("Q60_ALTER_TABLE_ACTION_UNSUPPORTED")
        operation = _OPERATIONS[_text(command["subtype"])]
        if object_type == "OBJECT_VIEW" and operation != "owner":
            raise ValueError("Q60_ALTER_VIEW_ACTION_UNSUPPORTED")
        role_kind, role_name = _role(command["newowner"]) if operation == "owner" else (None, None)
        return AlterSource("view" if object_type == "OBJECT_VIEW" else "table", name, operation, role_kind, role_name,
                           _text(command["name"]) if operation == "trigger_always" else None)
    if set(statement) != {"AlterOwnerStmt"}:
        raise ValueError("Q60_ALTER_STATEMENT_UNSUPPORTED")
    node = record(statement["AlterOwnerStmt"])
    if set(node) != {"objectType", "object", "newowner"}:
        raise ValueError("Q60_ALTER_OWNER_FIELDS_UNSUPPORTED")
    kind = _text(node["objectType"])
    target = record(node["object"])
    if kind == "OBJECT_FUNCTION":
        function = record(target["ObjectWithArgs"])
        if set(function) - {"objname", "objargs", "objfuncargs"}:
            raise ValueError("Q60_ALTER_FUNCTION_SIGNATURE_UNSUPPORTED")
        name = _name(_strings(function["objname"]))
        if len(_strings(function["objname"])) != 2:
            raise ValueError("Q60_ALTER_FUNCTION_SCHEMA_REQUIRED")
        for parameter in array(function.get("objfuncargs", [])):
            argument = record(record(parameter)["FunctionParameter"])
            if set(argument) - {"name", "argType", "mode"} or argument.get("mode") not in ("FUNC_PARAM_DEFAULT", "FUNC_PARAM_IN"):
                raise ValueError("Q60_ALTER_FUNCTION_ARGUMENT_MODE_UNSUPPORTED")
        name += "(" + ",".join(_type_name(record(argument)["TypeName"]) for argument in array(function.get("objargs", []))) + ")"
        object_kind = "function"
    elif kind == "OBJECT_TYPE":
        names = _strings(record(target["List"])["items"])
        if len(names) != 2:
            raise ValueError("Q60_ALTER_TYPE_SCHEMA_REQUIRED")
        name, object_kind = _name(names), "type"
    elif kind == "OBJECT_SCHEMA":
        name, object_kind = _quoted(_text(record(target["String"])["sval"])), "schema"
    else:
        raise ValueError("Q60_ALTER_OWNER_KIND_UNSUPPORTED")
    role_kind, role_name = _role(node["newowner"])
    return AlterSource(object_kind, name, "owner", role_kind, role_name, None)


def _target(connection: Connection, before: dict[str, JsonValue], source: AlterSource) -> Target:
    """参数为连接、原前像和源身份；返回真实目标目录；目标缺失/种类不符产生PG拒绝。"""
    if source.kind in ("table", "view", "function", "type"):
        resolver = {"table": "to_regclass", "view": "to_regclass", "function": "to_regprocedure", "type": "to_regtype"}[source.kind]
        identity: JsonValue = connection.exec_driver_sql("SELECT pg_catalog." + resolver + "(%s)::oid::text", (source.name,)).scalar_one()
        key, classid = {"table": ("relations", _CLASS), "view": ("relations", _CLASS),
                        "function": ("routines", _PROC), "type": ("types", _TYPE)}[source.kind]
        rows = [row for row in guard._entries(before, key) if row["oid"] == identity]
    else:
        identity = connection.exec_driver_sql("SELECT pg_catalog.to_regnamespace(%s)::oid::text", (source.name,)).scalar_one()
        key, classid = "namespaces", _NAMESPACE
        rows = [row for row in guard._entries(before, key) if row["oid"] == identity]
    if len(rows) != 1:
        guard._deny(connection, "42704", "Q60_ALTER_TARGET_MISSING:" + source.name)
    row = rows[0]
    if source.kind == "table" and row["relkind"] not in ("r", "v"):
        guard._deny(connection, "0A000", "Q60_ALTER_RELATION_KIND_UNSUPPORTED")
    if source.kind == "view" and row["relkind"] != "v":
        guard._deny(connection, "0A000", "Q60_ALTER_VIEW_KIND_UNSUPPORTED")
    if source.kind == "function" and row["prokind"] != "f":
        guard._deny(connection, "0A000", "Q60_ALTER_FUNCTION_KIND_UNSUPPORTED")
    if source.operation == "trigger_always":
        triggers = [entry for entry in guard._entries(before, "triggers") if entry["tgrelid"] == row["oid"] and entry["tgname"] == source.trigger]
        if len(triggers) != 1:
            guard._deny(connection, "42704", "Q60_ALTER_TRIGGER_MISSING")
        return Target("triggers", _TRIGGER, guard._oid(triggers[0]), triggers[0], row)
    return Target(key, classid, guard._oid(row), row, None)


def _owner(connection: Connection, before: dict[str, JsonValue], source: AlterSource) -> str:
    """参数为连接/前像/角色声明；返回实际存在的独立角色OID；缺失角色产生真实42704。"""
    if source.role_kind in ("ROLESPEC_CURRENT_USER", "ROLESPEC_CURRENT_ROLE"):
        name: JsonValue = connection.exec_driver_sql("SELECT current_user::text").scalar_one()
    elif source.role_kind == "ROLESPEC_SESSION_USER":
        name = connection.exec_driver_sql("SELECT session_user::text").scalar_one()
    else:
        name = source.role_name
    roles = [row for row in guard._entries(before, "roles") if row["rolname"] == name]
    if len(roles) != 1:
        guard._deny(connection, "42704", "Q60_ALTER_OWNER_ROLE_MISSING:" + str(name))
    return guard._oid(roles[0])


def _changes(connection: Connection, before: dict[str, JsonValue], source: AlterSource, target: Target) -> list[Change]:
    """参数为源语义和原目录目标；返回只允许的行/属性差量及隐式owner传播；未知对象关系产生PG拒绝。"""
    if source.operation != "owner":
        field = {"enable_rls": "relrowsecurity", "force_rls": "relforcerowsecurity", "trigger_always": "tgenabled"}[source.operation]
        return [Change(target.key, target.row, field, "A" if source.operation == "trigger_always" else True, None, None)]
    new_owner = _owner(connection, before, source)
    old_owner = _text(target.row[_OWNER_KEYS[target.key]])
    affected: dict[tuple[str, str], dict[str, JsonValue]] = {(target.key, target.oid): target.row}
    if source.kind == "table":
        relation_ids = {target.oid}
        relation_ids.update(_text(row["indexrelid"]) for row in guard._entries(before, "indexes") if row["indrelid"] == target.oid)
        for row in guard._entries(before, "relations"):
            if row["oid"] in relation_ids:
                affected[("relations", guard._oid(row))] = row
        toast = _text(target.row["reltoastrelid"])
        toast_ids = {toast}
        toast_ids.update(_text(row["indexrelid"]) for row in guard._entries(before, "toast_indexes") if row["indrelid"] == toast)
        for row in guard._entries(before, "toast_relations"):
            if row["oid"] in toast_ids:
                affected[("toast_relations", guard._oid(row))] = row
        type_ids = {_text(target.row["reltype"])}
    elif source.kind == "view":
        type_ids = {_text(target.row["reltype"])}
    elif source.kind == "type":
        if target.row["typtype"] != "c":
            guard._deny(connection, "0A000", "Q60_ALTER_TYPE_KIND_UNSUPPORTED")
        relations = [row for row in guard._entries(before, "relations") if row["oid"] == target.row["typrelid"]]
        if len(relations) != 1 or relations[0]["relkind"] != "c":
            guard._deny(connection, "0A000", "Q60_ALTER_STANDALONE_COMPOSITE_REQUIRED")
        affected[("relations", guard._oid(relations[0]))] = relations[0]
        type_ids = {target.oid}
    else:
        type_ids = set()
    type_ids.update(_text(row["typarray"]) for row in guard._entries(before, "types") if row["oid"] in type_ids)
    for row in guard._entries(before, "types"):
        if row["oid"] in type_ids:
            affected[("types", guard._oid(row))] = row
    result = [Change(key, row, _OWNER_KEYS[key], new_owner, old_owner, new_owner) for (key, _), row in affected.items()]
    if source.kind in ("table", "view"):
        result.extend(Change("columns", row, "attacl", row["attacl"], old_owner, new_owner)
                      for row in guard._entries(before, "columns") if row["attrelid"] == target.oid and row["attacl"] is not None)
    return result


def _identity(key: str, row: dict[str, JsonValue]) -> tuple[JsonValue, ...]:
    """参数为目录键及原行；返回复合行身份；缺失字段抛KeyError。"""
    return (row["attrelid"], row["attnum"]) if key == "columns" else (row["oid"],)


def _protected(connection: Connection, protected: dict[str, JsonValue], target: Target, changes: list[Change]) -> None:
    """参数为根初始目录、实际目标及传播差量；返回无；任何已有对象或守卫动作在DDL前以42501拒绝。"""
    for change in changes:
        identity = _identity(change.key, change.row)
        if any(_identity(change.key, row) == identity for row in guard._entries(protected, change.key)):
            guard._deny(connection, "42501", "Q60_ALTER_PROTECTED_OBJECT:" + change.key)
    if target.relation is not None and any(row["oid"] == target.relation["oid"] for row in guard._entries(protected, "relations")):
        guard._deny(connection, "42501", "Q60_ALTER_PROTECTED_GUARD")


def _acl_rights(connection: Connection, value: JsonValue) -> dict[tuple[str, str, str], bool]:
    """参数为前像/实际ACL；返回逐权限及grant-option的严格集合；不合法ACL形状抛ValueError。"""
    if value is None:
        return {}
    values = array(value)
    strings = [_text(item) for item in values]
    result: dict[tuple[str, str, str], bool] = {}
    for grantor, grantee, privilege, grantable in connection.exec_driver_sql("SELECT grantor::text,grantee::text,privilege_type::text,is_grantable FROM pg_catalog.aclexplode(%s::aclitem[])", (strings,)):
        if not isinstance(grantor, str) or not isinstance(grantee, str) or not isinstance(privilege, str) or type(grantable) is not bool:
            raise ValueError("Q60_ALTER_ACL_SHAPE")
        key = grantor, grantee, privilege
        result[key] = result.get(key, False) or grantable
    return result


def _acl_expected(connection: Connection, change: Change) -> dict[tuple[str, str, str], bool]:
    """参数为owner源差量和原ACL；返回独立owner替换/合并后的精确权限；ACL读取或类型失败传播异常。"""
    result: dict[tuple[str, str, str], bool] = {}
    for (grantor, grantee, privilege), grantable in _acl_rights(connection, change.row[_ACL_KEYS[change.key]]).items():
        key = change.new_owner if grantor == change.old_owner else grantor, change.new_owner if grantee == change.old_owner else grantee, privilege
        if key[0] is None or key[1] is None:
            raise ValueError("Q60_ALTER_ACL_OWNER_REQUIRED")
        normalized = key[0], key[1], privilege
        result[normalized] = result.get(normalized, False) or grantable
    return result


def _shared_expected(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue], target: Target,
                     changes: list[Change]) -> list[dict[str, JsonValue]]:
    """参数为原共享依赖和owner差量；返回独立owner/ACL引用后像；非owner动作保持完全不变，无预期异常。"""
    roots = [change for change in changes if change.key == target.key and change.row is target.row and change.old_owner != change.new_owner]
    if not roots:
        return guard._entries(before, "shared_dependencies")
    root = roots[0]
    acl_changes = [change for change in changes if change.key in _ACL_KEYS and change.row.get(_ACL_KEYS[change.key]) is not None]
    acl_objects = {(_CLASSES[change.key], _text(change.row["attrelid"]) if change.key == "columns" else guard._oid(change.row),
                    change.row["attnum"] if change.key == "columns" else 0): change for change in acl_changes}
    expected = [row for row in guard._entries(before, "shared_dependencies") if not (
        row["classid"] == target.classid and row["objid"] == target.oid and row["deptype"] == "o"
        or (row["classid"], row["objid"], row["objsubid"]) in acl_objects and row["deptype"] == "a")]
    base: dict[str, JsonValue] = {"dbid": str(witness.database_oid), "classid": target.classid, "objid": target.oid,
                                "objsubid": 0, "refclassid": _ROLE, "refobjid": root.new_owner, "deptype": "o"}
    if root.new_owner != _BOOTSTRAP:
        expected.append(base)
    for (classid, identity, subid), change in acl_objects.items():
        roles = {role for grantor, grantee, _ in _acl_expected(connection, change) for role in (grantor, grantee)}
        for role in sorted(roles - {_PUBLIC, _BOOTSTRAP, _text(change.new_owner)}):
            expected.append({"dbid": str(witness.database_oid), "classid": classid, "objid": identity,
                             "objsubid": subid, "refclassid": _ROLE, "refobjid": role, "deptype": "a"})
    return expected


def _fingerprint(row: dict[str, JsonValue]) -> str:
    """参数为完整目录行；返回不丢字段的规范文本；非JSON值抛序列化异常。"""
    return json.dumps(row, sort_keys=True, separators=(",", ":"))


def _verify_after(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue], after: dict[str, JsonValue],
                  target: Target, changes: list[Change]) -> None:
    """参数为源推导差量及实际完整前后像；返回无；新增/消失/签名/正文/无关目录/权限漂移即55000拒绝。"""
    if before.keys() != after.keys():
        guard._deny(connection, "55000", "Q60_ALTER_SNAPSHOT_KEYS_CHANGED")
    grouped: dict[str, dict[tuple[JsonValue, ...], Change]] = {}
    for change in changes:
        grouped.setdefault(change.key, {})[_identity(change.key, change.row)] = change
    for key in before:
        if key == "shared_dependencies":
            expected_shared = _shared_expected(connection, witness, before, target, changes)
            if Counter(_fingerprint(row) for row in expected_shared) != Counter(_fingerprint(row) for row in guard._entries(after, key)):
                guard._deny(connection, "55000", "Q60_ALTER_SHARED_DEPENDENCY_MISMATCH")
        elif key not in grouped:
            if before[key] != after[key]:
                guard._deny(connection, "55000", "Q60_ALTER_UNDECLARED_CATALOG_CHANGE:" + key)
        else:
            original = guard._entries(before, key)
            observed = guard._entries(after, key)
            if len(original) != len(observed):
                guard._deny(connection, "55000", "Q60_ALTER_OBJECT_SET_CHANGED:" + key)
            actual = {_identity(key, row): row for row in observed}
            if len(actual) != len(observed):
                guard._deny(connection, "55000", "Q60_ALTER_DUPLICATE_IDENTITY")
            for old in original:
                identity = _identity(key, old)
                expected = dict(old)
                change = grouped[key].get(identity)
                row = actual.get(identity)
                if row is None:
                    guard._deny(connection, "55000", "Q60_ALTER_OBJECT_DISAPPEARED")
                assert row is not None
                if change is not None:
                    expected[change.field] = change.value
                    acl_field = _ACL_KEYS.get(key)
                    if acl_field and old.get(acl_field) is not None and change.old_owner != change.new_owner:
                        if _acl_rights(connection, row[acl_field]) != _acl_expected(connection, change):
                            guard._deny(connection, "55000", "Q60_ALTER_OWNER_ACL_MISMATCH")
                        expected.pop(acl_field)
                        row = {field: value for field, value in row.items() if field != acl_field}
                if row != expected:
                    guard._deny(connection, "55000", "Q60_ALTER_SOURCE_ATTRIBUTE_MISMATCH:" + key)


def execute_verified_alter(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                           source: bytes, protected: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为原根锁、逐步前像、固定原ALTER及根初始保护像；执行并返回实际OID/owner/完整后像；保护旧对象42501，漂移55000，未知0A000。"""
    assert_migration_lock(connection, witness)
    try:
        specification = compile_alter_source(source)
        target = _target(connection, before, specification)
        _protected(connection, protected, target, [Change(target.key, target.row, "oid", target.oid, None, None)])
        changes = _changes(connection, before, specification, target)
        _protected(connection, protected, target, changes)
    except (ValueError, KeyError, IndexError, ParseError) as error:
        guard._deny(connection, "0A000", "Q60_ALTER_SOURCE_UNSUPPORTED:" + str(error))
        raise AssertionError("unreachable")
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    after = tables.capture_table_catalog(connection, witness)
    _verify_after(connection, witness, before, after, target, changes)
    actual = next(row for row in guard._entries(after, target.key) if guard._oid(row) == target.oid)
    owner = actual[_OWNER_KEYS[target.key]] if target.key in _OWNER_KEYS else target.relation["relowner"] if target.relation is not None else None
    body: dict[str, JsonValue] = {"validation_status": "ran", "result": "pass" if target.key == "routines" else "not_applicable",
        "reason": "full before/after catalog permits only the declared ALTER attributes; no body execution"}
    if target.key == "routines":
        body.update({"prosrc_unchanged": actual["prosrc"] == target.row["prosrc"], "proconfig_unchanged": actual["proconfig"] == target.row["proconfig"],
                     "signature_unchanged": actual["proargtypes"] == target.row["proargtypes"] and actual["prorettype"] == target.row["prorettype"]})
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "source_semantics_match": True, "exact_object_delta": True,
        "classid": "pg_catalog." + {"relations": "pg_class", "types": "pg_type", "routines": "pg_proc", "namespaces": "pg_namespace", "triggers": "pg_trigger"}[target.key],
        "oid": int(target.oid), "owner": owner, "catalog_row": actual, "catalog": after, "body": body,
        "operation": specification.operation, "source_object": specification.name, "source_sha256": sha256(source).hexdigest()}


def inventory_resolved_alters(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为工作树和归档根；返回固定v1全部resolved非ACL ALTER形态/源引用；任何源pin或未支持形态漂移即异常。"""
    raw = (root / _POLICY).read_bytes()
    if sha256(raw).hexdigest() != _POLICY_SHA:
        raise ValueError("Q60_ALTER_POLICY_PIN_MISMATCH")
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict):
        raise ValueError("Q60_ALTER_POLICY_SHAPE")
    cache: dict[str, bytes] = {}
    pins: dict[str, tuple[int, str]] = {}
    counts: Counter[str] = Counter()
    entries: list[JsonValue] = []
    for step in order.rows(document, "steps"):
        static_unresolved = bool(step["static_unresolved"])
        reference = record(step["source_reference"])
        if reference.get("source") is None or reference.get("selector") is None:
            continue
        path = _text(reference["source"])
        if path not in cache:
            cache[path] = read_source(root, archive_root, path)
            pins[path] = len(cache[path]), sha256(cache[path]).hexdigest()
        if pins[path] != (reference["asset_bytes"], reference["asset_sha256"]):
            raise ValueError("Q60_ALTER_ASSET_PIN_MISMATCH")
        start, end = array(reference["selector"])
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(cache[path]):
            raise ValueError("Q60_ALTER_SELECTOR_INVALID")
        source = cache[path][start:end]
        if sha256(source).hexdigest() != reference["sha256"]:
            raise ValueError("Q60_ALTER_STATEMENT_PIN_MISMATCH")
        statement = parse_statement(source)
        if static_unresolved:
            if "AlterTableStmt" not in statement:
                continue
            unresolved_node = record(statement["AlterTableStmt"])
            unresolved_commands = array(unresolved_node.get("cmds", []))
            if unresolved_node.get("objtype") != "OBJECT_VIEW" or len(unresolved_commands) != 1:
                continue
            unresolved_command = record(record(unresolved_commands[0])["AlterTableCmd"])
            if unresolved_command.get("subtype") != "AT_ChangeOwner":
                continue
        if "AlterOwnerStmt" not in statement and "AlterTableStmt" not in statement:
            if any(kind.startswith("Alter") for kind in statement):
                raise ValueError("Q60_ALTER_RESOLVED_FORM_NOT_REGISTERED:" + ",".join(statement))
            continue
        if "AlterTableStmt" in statement:
            commands = array(record(statement["AlterTableStmt"])["cmds"])
            if all(record(record(command)["AlterTableCmd"])["subtype"] == "AT_AddConstraint" for command in commands):
                continue
        specification = compile_alter_source(source)
        category = specification.kind + ":" + specification.operation
        counts[category] += 1
        entries.append({"id": step["id"], "category": category, "source_reference": reference})
    return {"policy_sha256": _POLICY_SHA, "count": len(entries), "counts": dict(counts), "entries": entries,
            "database_access": False, "installable": False}
