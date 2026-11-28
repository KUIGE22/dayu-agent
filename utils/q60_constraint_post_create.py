"""Q60 表约束的创建后核验：独立解析原 DDL，核对真实约束、隐式索引/触发器及目录差集。"""

from dataclasses import dataclass
from hashlib import sha256
import re

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_install_order as order
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils.q60_check_binding_catalog import preflight_check_source
from utils.q60_native_check import NativeCheckSource, verify_native_check
from utils.q60_sql_expression import sql_tokens

_ACTIONS = {"NO ACTION": "a", "RESTRICT": "r", "CASCADE": "c", "SET NULL": "n", "SET DEFAULT": "d"}


@dataclass(frozen=True)
class ConstraintSource:
    """原约束语义；所有身份来自源名称，OID 只能在执行后读取。"""

    relation: str
    name: str
    kind: str
    columns: tuple[str, ...]
    reference: str | None
    reference_columns: tuple[str, ...]
    check: str | None
    deferrable: bool
    deferred: bool
    validated: bool
    no_inherit: bool
    update_action: str
    delete_action: str
    match: str


def _column_list(parts: tuple[str, ...], start: int) -> tuple[tuple[str, ...], int]:
    """参数为 token 与左括号位置；返回简单列清单及下一位置；表达式/修饰符或不闭合抛 ValueError。"""
    if parts[start:start + 1] != ("(",):
        raise ValueError("Q60_CONSTRAINT_COLUMNS_UNSUPPORTED")
    end = parts.index(")", start)
    values = parts[start + 1:end]
    if not values or any(token != "," if index % 2 else re.fullmatch(r"[a-z_][a-z_0-9]*", token) is None for index, token in enumerate(values)):
        raise ValueError("Q60_CONSTRAINT_COLUMNS_UNSUPPORTED")
    return values[::2], end + 1


def compile_constraint_source(source: bytes) -> ConstraintSource:
    """参数为原 ALTER TABLE ADD CONSTRAINT；返回完整有界约束语义；未知尾部或类型抛 ValueError。"""
    text = re.sub(r"(?m)^\s*--[^\n]*(?:\n|$)", "", source.decode()).strip()
    if not text.endswith(";"):
        raise ValueError("Q60_CONSTRAINT_SOURCE_UNSUPPORTED")
    parts = sql_tokens(text[:-1])
    if parts[:2] != ("alter", "table"):
        raise ValueError("Q60_CONSTRAINT_SOURCE_UNSUPPORTED")
    relation, position = order._name(parts, 3 if parts[2:3] == ("only",) else 2)
    if parts[position:position + 2] != ("add", "constraint"):
        raise ValueError("Q60_CONSTRAINT_SOURCE_UNSUPPORTED")
    name = parts[position + 2]
    position += 3
    columns: tuple[str, ...] = ()
    reference_columns: tuple[str, ...] = ()
    reference: str | None = None
    check: str | None = None
    update_action, delete_action, match = "a", "a", "s"
    if parts[position:position + 2] == ("primary", "key"):
        kind = "p"
        columns, position = _column_list(parts, position + 2)
    elif parts[position:position + 1] == ("unique",):
        kind = "u"
        columns, position = _column_list(parts, position + 1)
    elif parts[position:position + 2] == ("foreign", "key"):
        kind = "f"
        columns, position = _column_list(parts, position + 2)
        if parts[position:position + 1] != ("references",):
            raise ValueError("Q60_CONSTRAINT_REFERENCE_REQUIRED")
        reference, position = order._name(parts, position + 1)
        reference_columns, position = _column_list(parts, position)
        if parts[position:position + 1] == ("match",):
            match = {"full": "f", "simple": "s"}[parts[position + 1]]
            position += 2
        while parts[position:position + 1] == ("on",):
            event = parts[position + 1]
            position += 2
            action = parts[position].upper()
            position += 1
            if action in ("NO", "SET"):
                action += " " + parts[position].upper()
                position += 1
            if event == "update":
                update_action = _ACTIONS[action]
            elif event == "delete":
                delete_action = _ACTIONS[action]
            else:
                raise ValueError("Q60_CONSTRAINT_ACTION_UNSUPPORTED")
    elif parts[position:position + 1] == ("check",):
        kind = "c"
        found = re.search(r"\bCHECK\s*\((.*)\)\s*((?:NO\s+INHERIT\s*)?(?:NOT\s+VALID\s*)?);$", text, re.I | re.S)
        if found is None:
            raise ValueError("Q60_CONSTRAINT_CHECK_UNSUPPORTED")
        check = found[1]
        suffix = sql_tokens(found[2])
        parts, position = suffix, 0
    else:
        raise ValueError("Q60_CONSTRAINT_KIND_UNSUPPORTED")
    suffix = parts[position:]
    deferrable = "deferrable" in suffix and suffix[:2] != ("not", "deferrable")
    deferred = ("initially", "deferred") == suffix[-2:]
    validated = ("not", "valid") != suffix[-2:]
    no_inherit = kind != "c" or ("no", "inherit") == suffix[:2]
    allowed = ((), ("not", "deferrable"), ("deferrable",), ("deferrable", "initially", "immediate"),
        ("deferrable", "initially", "deferred"), ("not", "valid"), ("no", "inherit"), ("no", "inherit", "not", "valid"))
    if suffix not in allowed or kind in ("p", "u") and not validated:
        raise ValueError("Q60_CONSTRAINT_SUFFIX_UNSUPPORTED")
    return ConstraintSource(relation, name, kind, columns, reference, reference_columns, check,
        deferrable, deferred, validated, no_inherit, update_action, delete_action, match)


def _relation(connection: Connection, catalog: dict[str, JsonValue], name: str) -> dict[str, JsonValue]:
    """参数为连接、实际目录与源关系名；返回实际原表行；缺失/非普通表抛 PG 拒绝。"""
    identity: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (name,)).scalar_one()
    row = next((row for row in guard._entries(catalog, "relations") if row["oid"] == identity), None)
    if row is None or row["relkind"] != "r":
        guard._deny(connection, "42P01", "Q60_CONSTRAINT_PARENT_REQUIRED:" + name)
    assert row is not None
    return row


def _column_numbers(connection: Connection, catalog: dict[str, JsonValue], relation: JsonValue,
                    names: tuple[str, ...]) -> list[JsonValue]:
    """参数为实际目录、父 OID 和源列名；返回原 attnum；不存在或重复列抛 PG 拒绝。"""
    values = {order.text_value(row["attname"]): row["attnum"] for row in guard._entries(catalog, "columns") if row["attrelid"] == relation}
    if any(name not in values for name in names) or len(set(names)) != len(names):
        guard._deny(connection, "42703", "Q60_CONSTRAINT_COLUMN_REQUIRED")
    return [values[name] for name in names]




def _verify_index(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
                   specification: ConstraintSource, row: dict[str, JsonValue], parent: dict[str, JsonValue]) -> set[str]:
    """参数为源语义及约束前后像；返回确切新增隐式索引身份；数量/键/唯一性/属主漂移抛 PG 拒绝。"""
    old = {guard._oid(value) for value in guard._entries(before, "relations")}
    added = [value for value in guard._entries(after, "relations") if guard._oid(value) not in old]
    indexes = tables._new_rows(connection, before, after, "indexes", ("indexrelid",))
    expected_count = 1 if specification.kind in ("p", "u") else 0
    if len(added) != expected_count or len(indexes) != expected_count:
        guard._deny(connection, "55000", "Q60_CONSTRAINT_IMPLICIT_INDEX_SET_MISMATCH")
    if not indexes:
        return set()
    index, index_relation = indexes[0], added[0]
    tables._expect(connection, index_relation, {"oid": row["conindid"], "relname": specification.name,
        "relowner": parent["relowner"], "relnamespace": parent["relnamespace"], "relkind": "i", "relacl": None}, "implicit_index")
    tables._expect(connection, index, {"indexrelid": row["conindid"], "indrelid": parent["oid"],
        "indisunique": True, "indisprimary": specification.kind == "p", "indisvalid": True,
        "indisready": True, "indislive": True, "indimmediate": not specification.deferrable,
        "indnkeyatts": len(specification.columns), "indnatts": len(specification.columns),
        "indnullsnotdistinct": False, "indexprs": None, "indpred": None}, "implicit_index")
    keys = index["indkey"]
    if not isinstance(keys, list) or keys != row["conkey"]:
        guard._deny(connection, "55000", "Q60_CONSTRAINT_IMPLICIT_INDEX_KEYS_MISMATCH")
    return {guard._oid(index_relation)}


def preflight_created_constraint(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                                  source: bytes, *, protected: dict[str, JsonValue]) -> None:
    """参数为原锁、已验证前像、钉住原件及独立原 I 保护面；在实际 CHECK 前拒不安全解析；未知/漂移抛 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = compile_constraint_source(source)
        if specification.kind != "c" or specification.check is None:
            raise ValueError("Q60_CHECK_SOURCE_REQUIRED")
        parent = _relation(connection, before, specification.relation)
        preflight_check_source(connection, protected, before, parent, specification.check)
    except ValueError as error:
        guard._deny(connection, "0A000", str(error))


def verify_created_constraint(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                              source: bytes, *, protected: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为原锁、创建前像、固定原 DDL 及独立原 I 保护面；返回真实约束/原生树及目录核验；未知/漂移抛 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        specification = compile_constraint_source(source)
    except (ValueError, KeyError, IndexError) as error:
        guard._deny(connection, "0A000", "Q60_CONSTRAINT_SOURCE_UNSUPPORTED:" + str(error))
        raise AssertionError("unreachable")
    parent = _relation(connection, before, specification.relation)
    after = tables.capture_table_catalog(connection, witness)
    added = tables._new_rows(connection, before, after, "constraints", ("oid",))
    if len(added) != 1:
        guard._deny(connection, "55000", "Q60_CONSTRAINT_OBJECT_SET_MISMATCH")
    row = added[0]
    keys = _column_numbers(connection, before, parent["oid"], specification.columns)
    expected: dict[str, JsonValue] = {"conname": specification.name, "connamespace": parent["relnamespace"],
        "conrelid": parent["oid"], "contype": specification.kind, "condeferrable": specification.deferrable,
        "condeferred": specification.deferred, "convalidated": specification.validated, "conislocal": True,
        "coninhcount": 0, "connoinherit": specification.no_inherit, "contypid": "0", "conparentid": "0"}
    if specification.kind != "c":
        expected["conkey"] = keys
        expected["conbin"] = None
    if specification.kind == "f":
        assert specification.reference is not None
        referenced = _relation(connection, before, specification.reference)
        expected.update({"confrelid": referenced["oid"], "confkey": _column_numbers(connection, before, referenced["oid"], specification.reference_columns),
            "confmatchtype": specification.match, "confupdtype": specification.update_action, "confdeltype": specification.delete_action})
    tables._expect(connection, row, expected, specification.name)
    expression: JsonValue = None
    if specification.kind == "c":
        assert specification.check is not None
        try:
            expression = verify_native_check(connection, witness, protected, before, after,
                NativeCheckSource(guard._oid(parent), guard._oid(row), specification.check, sha256(source).hexdigest()))
        except ValueError as error:
            guard._deny(connection, "0A000", str(error))
    index_ids = _verify_index(connection, before, after, specification, row, parent)
    triggers = tables._new_rows(connection, before, after, "triggers", ("oid",))
    if len(triggers) != (4 if specification.kind == "f" else 0) or any(trigger["tgconstraint"] != row["oid"] or trigger["tgisinternal"] is not True for trigger in triggers):
        guard._deny(connection, "55000", "Q60_CONSTRAINT_INTERNAL_TRIGGER_SET_MISMATCH")
    changed_relations = {guard._oid(parent)}
    if specification.kind == "f":
        changed_relations.add(guard._oid(row, "confrelid"))
    current_relations = {guard._oid(value): value for value in guard._entries(after, "relations")}
    for old in guard._entries(before, "relations"):
        expected_relation = dict(old)
        if old["oid"] == parent["oid"] and index_ids:
            expected_relation["relhasindex"] = True
        if old["oid"] == parent["oid"] and specification.kind == "c":
            checks = old["relchecks"]
            assert type(checks) is int
            expected_relation["relchecks"] = checks + 1
        if old["oid"] in changed_relations and triggers:
            expected_relation["relhastriggers"] = True
        if current_relations.get(guard._oid(old)) != expected_relation:
            guard._deny(connection, "55000", "Q60_CONSTRAINT_OLD_RELATION_CHANGED")
    current_columns = {(value["attrelid"], value["attnum"]): value for value in guard._entries(after, "columns")}
    for old in guard._entries(before, "columns"):
        expected_column = dict(old)
        if specification.kind == "p" and old["attrelid"] == parent["oid"] and old["attnum"] in keys:
            expected_column["attnotnull"] = True
        if current_columns.get((old["attrelid"], old["attnum"])) != expected_column:
            guard._deny(connection, "55000", "Q60_CONSTRAINT_OLD_COLUMN_CHANGED")
    original_column_keys = {(old["attrelid"], old["attnum"]) for old in guard._entries(before, "columns")}
    new_columns = [value for key, value in current_columns.items() if key not in original_column_keys]
    if any(value["attrelid"] not in index_ids for value in new_columns) or len(new_columns) != len(specification.columns) * len(index_ids):
        guard._deny(connection, "55000", "Q60_CONSTRAINT_UNEXPECTED_INDEX_COLUMNS")
    identities = {("2606", guard._oid(row)), *[("1259", identity) for identity in index_ids], *[("2620", guard._oid(trigger)) for trigger in triggers]}
    allowed = {"constraints", "relations", "indexes", "columns", "triggers", "dependencies", "all_dependencies", "shared_dependencies"}
    for key in before:
        if key in ("dependencies", "all_dependencies", "shared_dependencies"):
            filtered = [value for value in guard._entries(after, key) if (value["classid"], value["objid"]) not in identities]
            if filtered != guard._entries(before, key):
                guard._deny(connection, "55000", "Q60_CONSTRAINT_UNEXPECTED_DEPENDENCY_MUTATION")
        elif key not in allowed and before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_CONSTRAINT_UNEXPECTED_CATALOG_MUTATION:" + key)
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "classid": "pg_catalog.pg_constraint", "oid": int(guard._oid(row)),
        "owner": parent["relowner"], "owner_basis": "parent_relation_owner", "catalog_row": row,
        "check_expression": expression,
        "catalog": after,
        "implicit_index_oids": [identity for identity in sorted(index_ids)], "internal_triggers": [trigger for trigger in triggers],
        "source_semantics_match": True, "exact_object_delta": True,
        "body": {"validation_status": "ran", "result": "not_applicable", "reason": "constraint expression checked in catalog verifier; no function body"}}
