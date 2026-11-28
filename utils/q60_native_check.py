"""PG16 CHECK 的独立原文解析见证与有界目录验后；不把实际 conbin 自身作为期望或签发安装许可。"""

from dataclasses import dataclass
from hashlib import sha256
import json

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils.q60_check_binding_catalog import preflight_check_source, validate_native_bindings
from utils.q60_expression_columns import read_expression_columns
from utils.q60_pg_node_tree import native_tree_bindings, parse_node_tree
from utils.q60_pg16_ast import array, record

_PROBE_PREFIX = "_q60_native_expected_"
_PROBE_HASH_CHARACTERS = 32
_CONSTRAINT_CLASS = "2606"
_RELATION_CLASS = "1259"
_NAMESPACE_CLASS = "2615"
_CATALOG_CLASSES = {"pg_type": "1247", "pg_proc": "1255", "pg_operator": "2617", "pg_collation": "3456"}
_CANONICAL_PATH = "pg_catalog, pg_temp"


@dataclass(frozen=True)
class NativeCheckSource:
    """独立原件提供的目标与表达式；不包含实际反解内容，source_sha256 是完整原 SQL 的字节身份。"""

    parent_oid: str
    constraint_oid: str
    expression: str
    source_sha256: str


def _quote_identifier(name: str) -> str:
    """参数为实际目录标识符；返回安全双引号形式；空名或 NUL 抛 ValueError。"""
    if not name or "\x00" in name:
        raise ValueError("Q60_CHECK_IDENTIFIER_INVALID")
    return '"' + name.replace('"', '""') + '"'


def _qualified_parent(before: dict[str, JsonValue], parent: dict[str, JsonValue]) -> str:
    """参数为可信前像及父表；返回目录事实的限定表名；缺少命名空间或名称抛 ValueError。"""
    namespace = next((row for row in guard._entries(before, "namespaces") if row["oid"] == parent["relnamespace"]), None)
    if namespace is None or not isinstance(namespace["nspname"], str) or not isinstance(parent["relname"], str):
        raise ValueError("Q60_CHECK_PARENT_NAMESPACE_REQUIRED")
    return _quote_identifier(namespace["nspname"]) + "." + _quote_identifier(parent["relname"])


def _create_expected_constraint(connection: Connection, parent: str, name: str, expression: str) -> None:
    """参数为实际父表、唯一见证名和原表达式；ADD ONLY/NOT VALID 只供解析；任何 SQL 错误原样传播。"""
    connection.exec_driver_sql("ALTER TABLE ONLY " + parent + " ADD CONSTRAINT " + _quote_identifier(name) +
        " CHECK (" + expression + ") NOT VALID", execution_options={"no_parameters": True})


def _drop_expected_constraint(connection: Connection, parent: str, name: str) -> None:
    """参数为本次实际创建的见证身份；严格 DROP RESTRICT，不收养或级联；任何 SQL 错误原样传播。"""
    connection.exec_driver_sql("ALTER TABLE ONLY " + parent + " DROP CONSTRAINT " + _quote_identifier(name) + " RESTRICT",
                               execution_options={"no_parameters": True})


def _probe_dependencies(tree: dict[str, JsonValue], parent: dict[str, JsonValue]) -> set[tuple[str, str, int]]:
    """参数为独立 PG 树和父表；返回探针允许的新依赖闭包；未知绑定类别或 Var 形状抛 ValueError。"""
    bindings = native_tree_bindings(tree)
    allowed = {(_RELATION_CLASS, guard._oid(parent), 0), (_NAMESPACE_CLASS, guard._oid(parent, "relnamespace"), 0)}
    for value in array(bindings["vars"]):
        fields = record(record(value)["fields"])
        number = fields["varattno"]
        if type(number) is not int or number <= 0:
            raise ValueError("Q60_CHECK_VAR_ATTRIBUTE_REQUIRED")
        allowed.add((_RELATION_CLASS, guard._oid(parent), number))
    for value in array(bindings["oid_references"]):
        reference = record(value)
        catalog, identity = reference["catalog"], reference["oid"]
        if not isinstance(catalog, str) or catalog not in _CATALOG_CLASSES or type(identity) is not int:
            raise ValueError("Q60_CHECK_BINDING_CLASS_UNSUPPORTED")
        allowed.add((_CATALOG_CLASSES[catalog], str(identity), 0))
    return allowed


def _assert_probe_footprint(connection: Connection, before_probe: dict[str, JsonValue], added: dict[str, JsonValue],
                            parent: dict[str, JsonValue], name: str, tree: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为 ADD 前后像及独立解析树；返回唯一见证行；额外对象、属性或非闭合依赖立即 PG 拒绝。"""
    constraints = tables._new_rows(connection, before_probe, added, "constraints", ("oid",))
    if len(constraints) != 1:
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_OBJECT_SET_MISMATCH")
    probe = constraints[0]
    tables._expect(connection, probe, {"conname": name, "contype": "c", "conrelid": parent["oid"],
        "connamespace": parent["relnamespace"], "convalidated": False, "condeferrable": False,
        "condeferred": False, "conislocal": True, "coninhcount": 0, "connoinherit": False,
        "contypid": "0", "conparentid": "0"}, "native_check_witness")
    old_constraints = {guard._oid(row): row for row in guard._entries(before_probe, "constraints")}
    if {guard._oid(row): row for row in guard._entries(added, "constraints") if row["oid"] != probe["oid"]} != old_constraints:
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_OLD_CONSTRAINT_CHANGED")
    old_relations = {guard._oid(row): dict(row) for row in guard._entries(before_probe, "relations")}
    checks = old_relations[guard._oid(parent)]["relchecks"]
    assert type(checks) is int
    old_relations[guard._oid(parent)]["relchecks"] = checks + 1
    if {guard._oid(row): row for row in guard._entries(added, "relations")} != old_relations:
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_RELATION_DELTA_MISMATCH")
    allowed = _probe_dependencies(tree, parent)
    for key in before_probe:
        if key in ("constraints", "relations"):
            continue
        if key in ("dependencies", "all_dependencies"):
            dependencies = guard._entries(added, key)
            new = [row for row in dependencies if row["classid"] == _CONSTRAINT_CLASS and row["objid"] == probe["oid"]]
            if [row for row in dependencies if row not in new] != guard._entries(before_probe, key):
                guard._deny(connection, "55000", "Q60_CHECK_WITNESS_DEPENDENCY_MUTATION")
            if any((guard._oid(row, "refclassid"), guard._oid(row, "refobjid"), row["refobjsubid"]) not in allowed or
                   row["objsubid"] != 0 or row["deptype"] not in ("n", "a") for row in new):
                guard._deny(connection, "55000", "Q60_CHECK_WITNESS_DEPENDENCY_OUTSIDE_CLOSURE")
        elif before_probe[key] != added[key]:
            guard._deny(connection, "55000", "Q60_CHECK_WITNESS_UNEXPECTED_CATALOG_CHANGE:" + key)
    return probe


def _assert_native_equal(connection: Connection, expected: dict[str, JsonValue], actual: dict[str, JsonValue], name: str) -> None:
    """参数为两个独立 PG 原生树和原约束名；返回无；除位置外任一字段差异以稳定原语义拒绝码终止根。"""
    if expected != actual:
        print("Q60_CHECK_NATIVE_DIFFERENCE " + json.dumps({"constraint": name, "expected": expected, "actual": actual},
                                                         ensure_ascii=False, sort_keys=True), flush=True)
        guard._deny(connection, "55000", "Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:" + name)


def verify_native_check(connection: Connection, witness: MigrationLockWitness, protected: dict[str, JsonValue],
                        before: dict[str, JsonValue], after: dict[str, JsonValue], source: NativeCheckSource) -> dict[str, JsonValue]:
    """参数为原锁、独立原 I 保护面、实际前后像及原文表达式；返回无残留见证与绑定证据；任何未知/漂移传播拒绝并要求整根回滚。

    NOT VALID 仅免存量行扫描；先拒 event trigger 与不安全输入闭包。失败不在已中止事务恢复 GUC，避免掩盖原 SQLSTATE。
    """
    assert_migration_lock(connection, witness)
    parent = next((row for row in guard._entries(before, "relations") if row["oid"] == source.parent_oid), None)
    actual_row = next((row for row in guard._entries(after, "constraints") if row["oid"] == source.constraint_oid), None)
    if parent is None or actual_row is None or not isinstance(actual_row["conbin"], str):
        raise ValueError("Q60_CHECK_NATIVE_ACTUAL_REQUIRED")
    actual = parse_node_tree(actual_row["conbin"])
    preflight = preflight_check_source(connection, protected, before, parent, source.expression)
    actual_bindings = validate_native_bindings(connection, protected, before, parent, actual)
    name = _PROBE_PREFIX + sha256((source.source_sha256 + ":" + source.parent_oid).encode()).hexdigest()[:_PROBE_HASH_CHARACTERS]
    if any(row["conrelid"] == source.parent_oid and row["conname"] == name for row in guard._entries(after, "constraints")):
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_NAME_CONFLICT")
    qualified = _qualified_parent(before, parent)
    path: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    if not isinstance(path, str):
        raise ValueError("Q60_CHECK_SEARCH_PATH_REQUIRED")
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (_CANONICAL_PATH,))
    _create_expected_constraint(connection, qualified, name, source.expression)
    intermediate = tables.capture_table_catalog(connection, witness)
    added_rows = tables._new_rows(connection, after, intermediate, "constraints", ("oid",))
    if len(added_rows) != 1 or not isinstance(added_rows[0]["conbin"], str):
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_OBJECT_SET_MISMATCH")
    expected_text = added_rows[0]["conbin"]
    assert isinstance(expected_text, str)
    expected = parse_node_tree(expected_text)
    probe = _assert_probe_footprint(connection, after, intermediate, parent, name, expected)
    expected_bindings = validate_native_bindings(connection, protected, before, parent, expected)
    _drop_expected_constraint(connection, qualified, name)
    restored = tables.capture_table_catalog(connection, witness)
    if restored != after:
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_CATALOG_NOT_RESTORED")
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path',%s,true)", (path,))
    if connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one() != path:
        guard._deny(connection, "55000", "Q60_CHECK_WITNESS_PATH_NOT_RESTORED")
    constraint_name = actual_row["conname"]
    assert isinstance(constraint_name, str)
    _assert_native_equal(connection, expected, actual, constraint_name)
    definitions = connection.exec_driver_sql("SELECT pg_catalog.pg_get_expr(conbin,conrelid,false),pg_catalog.pg_get_constraintdef(oid,false) FROM pg_catalog.pg_constraint WHERE oid=%s::oid", (source.constraint_oid,)).one()
    columns = read_expression_columns(connection, int(source.parent_oid))
    column_types: list[JsonValue] = [{"column": column, "atttypid": value.type_oid, "atttypmod": value.type_modifier,
        "type_schema": value.type_schema, "type_name": value.type_name, "formatted_type": value.formatted_type}
        for column, value in columns.items()]
    return {"format": "Q60_NATIVE_CHECK_EVIDENCE_V1", "source_structure": expected, "actual_structure": actual,
        "source_conbin": probe["conbin"], "actual_conbin": actual_row["conbin"],
        "deparsed": definitions[0], "constraint_definition": definitions[1], "column_types": column_types,
        "actual_bindings": actual_bindings, "expected_bindings": expected_bindings, "preflight": preflight,
        "witness": {"name": name, "oid": probe["oid"], "not_valid": True, "dropped": True,
                    "catalog_restored": True, "source_sha256": source.source_sha256,
                    "counts_as_installation_step": False}, "acceptance_receipt": False}
