"""Q60 原始普通表 CREATE 的有界验后核验；不安装诊断父链，不提交事务或修改源 SQL。"""

from dataclasses import dataclass
from hashlib import sha256
import json
import re

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_install_order as order
from utils import q60_post_create as guard
from utils.q60_check_binding_catalog import read_core_binding_digest, read_parse_environment
from utils.check_q60_acl_resolution import _split
from utils.q60_pg16_ast import array, parse_statement, record

_VAR_HEADER_BYTES = 4
_NUMERIC_SCALE_BITS = 16
_NUMERIC_MAX_PRECISION = 1000
_PLAIN_TYPES = frozenset(("uuid", "bigint", "integer", "smallint", "boolean", "bytea", "text", "date", "timestamptz", "oid"))


@dataclass(frozen=True)
class ColumnSource:
    """源表列名称、原生类型、修饰符和非空约束，不含预测的 OID。"""

    name: str
    type_name: str
    type_modifier: int
    not_null: bool


@dataclass(frozen=True)
class TableSource:
    """有界普通表原 DDL；列与复合约束由 PG16 AST 完整限定。"""

    name: str
    columns: tuple[ColumnSource, ...]
    has_complex_semantics: bool = False


_COLUMN_FIELDS = frozenset(("colname", "typeName", "inhcount", "is_local", "is_not_null", "is_from_type",
    "storage", "storage_name", "compression", "raw_default", "cooked_default", "identity", "identitySequence",
    "generated", "collClause", "collOid", "constraints", "fdwoptions", "location"))
_COLUMN_CONSTRAINTS = frozenset(("CONSTR_NULL", "CONSTR_NOTNULL", "CONSTR_DEFAULT", "CONSTR_CHECK",
    "CONSTR_UNIQUE", "CONSTR_PRIMARY", "CONSTR_FOREIGN", "CONSTR_GENERATED"))
_TABLE_CONSTRAINTS = frozenset(("CONSTR_CHECK", "CONSTR_UNIQUE", "CONSTR_PRIMARY", "CONSTR_FOREIGN"))


def _ast_text(value: JsonValue) -> str:
    """参数为原生 String 节点的标量；返回文本；形状错误抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_TABLE_AST_TEXT_REQUIRED")
    return value


def _ast_names(value: JsonValue) -> tuple[str, ...]:
    """参数为原生名称列表；返回名称分量；非 String 列表抛 ValueError。"""
    return tuple(_ast_text(record(record(item)["String"])["sval"]) for item in array(value))


def _compile_complex_table(source: bytes) -> TableSource:
    """参数为单条 CREATE TABLE；返回 AST 限定的复合表语义；任何未列明节点抛 ValueError。"""
    create = record(parse_statement(source)["CreateStmt"])
    if set(create) - {"relation", "tableElts", "oncommit"} or create.get("oncommit", "ONCOMMIT_NOOP") != "ONCOMMIT_NOOP":
        raise ValueError("Q60_TABLE_CREATE_FEATURE_UNSUPPORTED")
    relation = record(create["relation"])
    if set(relation) - {"schemaname", "relname", "inh", "relpersistence", "location"} or relation.get("relpersistence") != "p":
        raise ValueError("Q60_TABLE_RELATION_UNSUPPORTED")
    name = _ast_text(relation["schemaname"]) + "." + _ast_text(relation["relname"])
    columns: list[ColumnSource] = []
    table_constraints = 0
    for element in array(create["tableElts"]):
        wrapper = record(element)
        if "ColumnDef" in wrapper:
            column = record(wrapper["ColumnDef"])
            if set(column) - _COLUMN_FIELDS or column.get("is_local", True) is not True:
                raise ValueError("Q60_TABLE_COLUMN_FEATURE_UNSUPPORTED")
            declarations = [record(record(item)["Constraint"]) for item in array(column.get("constraints", []))]
            if any(_ast_text(item["contype"]) not in _COLUMN_CONSTRAINTS for item in declarations):
                raise ValueError("Q60_TABLE_COLUMN_CONSTRAINT_UNSUPPORTED")
            column_name = _ast_text(column["colname"])
            if any(existing.name == column_name for existing in columns):
                raise ValueError("Q60_TABLE_DUPLICATE_COLUMN")
            columns.append(ColumnSource(column_name, "ast_bound", -1,
                any(item["contype"] in ("CONSTR_NOTNULL", "CONSTR_PRIMARY") for item in declarations)))
        elif "Constraint" in wrapper:
            constraint = record(wrapper["Constraint"])
            if _ast_text(constraint["contype"]) not in _TABLE_CONSTRAINTS:
                raise ValueError("Q60_TABLE_CONSTRAINT_UNSUPPORTED")
            table_constraints += 1
        else:
            raise ValueError("Q60_TABLE_ELEMENT_UNSUPPORTED")
    if not columns or table_constraints == 0:
        raise ValueError("Q60_TABLE_COMPLEX_SEMANTICS_REQUIRED")
    return TableSource(name, tuple(columns), True)


def compile_table_source(source: bytes) -> TableSource:
    """参数为单条固定 CREATE TABLE 原文；返回独立列语义；未支持的语法或类型抛 ValueError。"""
    try:
        statement = parse_statement(source)
        if "CreateStmt" in statement:
            create = record(statement["CreateStmt"])
            elements = array(create.get("tableElts", []))
            if any("Constraint" in record(item) or len(array(record(record(item).get("ColumnDef", {})).get("constraints", []))) > 1
                   for item in elements):
                return _compile_complex_table(source)
    except (KeyError, ValueError):
        pass
    parts = order.tokens(source)
    name, position = order._name(parts, 2)
    if (parts[:2] != ("create", "table") or position >= len(parts) or parts[position] != "(" or parts[-2:] != (")", ";") or
        parts.count(";") != 1 or name.count(".") != 1):
        raise ValueError("Q60_TABLE_SOURCE_UNSUPPORTED")
    columns: list[ColumnSource] = []
    for definition in _split(parts[position + 1:-2]):
        if not definition or re.fullmatch(r"[a-z_][a-z_0-9]*", definition[0]) is None:
            raise ValueError("Q60_TABLE_COLUMN_UNSUPPORTED")
        not_null = definition[-2:] == ("not", "null")
        if not not_null and definition[-1:] != ("null",):
            raise ValueError("Q60_TABLE_COLUMN_UNSUPPORTED")
        type_name = "".join(definition[1:-2] if not_null else definition[1:-1])
        modifier = -1
        sized = re.fullmatch(r"(char|varchar)\(([0-9]+)\)", type_name)
        numeric = re.fullmatch(r"numeric\(([0-9]+),([0-9]+)\)", type_name)
        if sized:
            if int(sized[2]) <= 0:
                raise ValueError("Q60_TABLE_COLUMN_UNSUPPORTED")
            modifier = int(sized[2]) + _VAR_HEADER_BYTES
            type_name = "bpchar" if sized[1] == "char" else "varchar"
        elif numeric:
            precision, scale = int(numeric[1]), int(numeric[2])
            if not 0 <= scale <= precision <= _NUMERIC_MAX_PRECISION or precision == 0:
                raise ValueError("Q60_TABLE_COLUMN_UNSUPPORTED")
            modifier = (precision << _NUMERIC_SCALE_BITS) + scale + _VAR_HEADER_BYTES
            type_name = "numeric"
        elif type_name not in _PLAIN_TYPES:
            raise ValueError("Q60_TABLE_COLUMN_UNSUPPORTED")
        if any(column.name == definition[0] for column in columns):
            raise ValueError("Q60_TABLE_DUPLICATE_COLUMN")
        columns.append(ColumnSource(definition[0], type_name, modifier, not_null))
    if not columns:
        raise ValueError("Q60_TABLE_COLUMNS_REQUIRED")
    return TableSource(name, tuple(columns))


def _quote_identifier(value: str) -> str:
    """参数为标识符；返回可安全直接用于见证 DDL 的引用文本；空值或 NUL 抛 ValueError。"""
    if not value or "\x00" in value:
        raise ValueError("Q60_TABLE_IDENTIFIER_INVALID")
    return '"' + value.replace('"', '""') + '"'


def _semantic_snapshot(connection: Connection, identity: str) -> dict[str, JsonValue]:
    """参数为真实表 OID；返回列/default/generated、约束、索引与依赖的去身份语义；查询失败传播。"""
    relation = connection.exec_driver_sql("""SELECT c.relkind,c.relpersistence,c.relowner::regrole::text,c.relacl,
        c.relrowsecurity,c.relforcerowsecurity,c.reloptions,c.relispartition,c.relpartbound,c.reloftype::text,
        c.reltablespace::text,c.relreplident,c.relhasindex,c.relhasrules,c.relhastriggers
        FROM pg_catalog.pg_class c WHERE c.oid=%s::oid""", (identity,)).one()
    columns = connection.exec_driver_sql("""SELECT a.attnum,a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull,
        a.attidentity,a.attgenerated,CASE WHEN a.attcollation=0 THEN NULL ELSE a.attcollation::regcollation::text END,
        pg_catalog.pg_get_expr(d.adbin,d.adrelid,false)
        FROM pg_catalog.pg_attribute a LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
        WHERE a.attrelid=%s::oid AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum""", (identity,)).all()
    constraints = connection.exec_driver_sql("""SELECT contype,condeferrable,condeferred,convalidated,connoinherit,
        pg_catalog.pg_get_constraintdef(oid,false) FROM pg_catalog.pg_constraint WHERE conrelid=%s::oid
        ORDER BY contype,pg_catalog.pg_get_constraintdef(oid,false)""", (identity,)).all()
    indexes = connection.exec_driver_sql("""SELECT i.indisunique,i.indisprimary,i.indisexclusion,i.indimmediate,
        i.indisvalid,i.indisready,i.indislive,i.indnullsnotdistinct,i.indnkeyatts,i.indnatts,
        pg_catalog.pg_get_expr(i.indexprs,i.indrelid,false),pg_catalog.pg_get_expr(i.indpred,i.indrelid,false),
        ARRAY(SELECT a.attname FROM unnest(i.indkey) WITH ORDINALITY k(attnum,n)
              LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum ORDER BY k.n)
        FROM pg_catalog.pg_index i WHERE i.indrelid=%s::oid ORDER BY i.indisprimary DESC,i.indisunique DESC,i.indexrelid""", (identity,)).all()
    dependencies = connection.exec_driver_sql("""SELECT d.classid::regclass::text,d.objsubid,d.refclassid::regclass::text,d.refobjsubid,d.deptype,
        CASE WHEN d.refclassid='pg_catalog.pg_class'::regclass AND d.refobjid=%s::oid THEN 'self'
             ELSE d.refclassid::regclass::text||':'||d.refobjid::text END
        FROM pg_catalog.pg_depend d WHERE (d.classid='pg_catalog.pg_class'::regclass AND d.objid=%s::oid)
           OR (d.classid='pg_catalog.pg_constraint'::regclass AND d.objid IN
              (SELECT oid FROM pg_catalog.pg_constraint WHERE conrelid=%s::oid))
        ORDER BY 1,2,3,4,5,6""", (identity, identity, identity)).all()
    return {"relation": list(relation), "columns": [list(row) for row in columns], "constraints": [list(row) for row in constraints],
        "indexes": [list(row) for row in indexes], "dependencies": [list(row) for row in dependencies]}


def _witness_source(source: bytes, specification: TableSource, witness_name: str) -> bytes:
    """参数为原 DDL、原表身份与唯一见证名；返回仅替换创建目标的见证 DDL；不唯一抛 ValueError。"""
    namespace, relation = specification.name.split(".")
    pattern = re.compile(rb"(?i)(\bCREATE\s+TABLE\s+)" + re.escape(namespace.encode()) + rb"\." + re.escape(relation.encode()) + rb"\b")
    replacement = rb"\1" + namespace.encode() + b"." + witness_name.encode()
    result, count = pattern.subn(replacement, source, count=1)
    if count != 1:
        raise ValueError("Q60_TABLE_WITNESS_TARGET_REQUIRED")
    return result


def capture_table_catalog(connection: Connection, witness: MigrationLockWitness) -> dict[str, JsonValue]:
    """参数为同根连接及原锁；返回含 TOAST 与完整依赖的目录前像；查询/锁失败传播原异常。"""
    catalog = guard.capture_catalog(connection, witness)
    catalog["pg_core_bindings_sha256"] = read_core_binding_digest(connection)
    catalog["check_parse_environment"] = read_parse_environment(connection)
    queries = {
        "all_dependencies": "SELECT jsonb_agg(to_jsonb(d) ORDER BY d.classid,d.objid,d.objsubid,d.refclassid,d.refobjid,d.refobjsubid,d.deptype)::text FROM pg_catalog.pg_depend d",
        "toast_relations": "SELECT jsonb_agg(to_jsonb(c) ORDER BY c.oid)::text FROM pg_catalog.pg_class c WHERE c.relnamespace='pg_toast'::regnamespace",
        "toast_columns": "SELECT jsonb_agg(to_jsonb(a) ORDER BY a.attrelid,a.attnum)::text FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid WHERE c.relnamespace='pg_toast'::regnamespace",
        "toast_indexes": "SELECT jsonb_agg(to_jsonb(i) ORDER BY i.indexrelid)::text FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid WHERE c.relnamespace='pg_toast'::regnamespace",
    }
    for key, query in queries.items():
        raw: JsonValue = connection.exec_driver_sql(query).scalar_one()
        if raw is None:
            catalog[key] = None
        elif isinstance(raw, str):
            catalog[key] = json.loads(raw)
        else:
            raise ValueError("Q60_TABLE_CATALOG_SHAPE")
    assert_migration_lock(connection, witness)
    return catalog


def _new_rows(connection: Connection, before: dict[str, JsonValue], after: dict[str, JsonValue],
              key: str, identity: tuple[str, ...]) -> list[dict[str, JsonValue]]:
    """参数为连接、实际前后像、集合键和复合身份列；返回新增行；重复身份、旧行漂移或消失抛 PG 拒绝。"""
    old = {tuple(row[field] for field in identity): row for row in guard._entries(before, key)}
    rows = guard._entries(after, key)
    current = {tuple(row[field] for field in identity): row for row in rows}
    if len(current) != len(rows) or any(current.get(key) != value for key, value in old.items()):
        guard._deny(connection, "55000", "Q60_TABLE_OLD_CATALOG_CHANGED:" + key)
    return [row for row in rows if tuple(row[field] for field in identity) not in old]


def _expect(connection: Connection, actual: dict[str, JsonValue], expected: dict[str, JsonValue], label: str) -> None:
    """参数为实际行、源语义属性及身份；返回无；任何属性漂移抛含属性名的 PG 拒绝。"""
    for key, value in expected.items():
        if actual.get(key) != value:
            guard._deny(connection, "55000", "Q60_TABLE_SOURCE_MISMATCH:" + label + ":" + key)


def _verify_complex_table(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                          source: bytes, specification: TableSource) -> dict[str, JsonValue]:
    """参数为原根、前像、原 DDL 与 AST 语义；返回复合表全量目录证据；任何单字段漂移以 PG 异常拒绝。"""
    after = capture_table_catalog(connection, witness)
    actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (specification.name,)).scalar_one()
    if not isinstance(actual, str):
        guard._deny(connection, "42P01", "Q60_TABLE_IDENTITY_MISMATCH")
    assert isinstance(actual, str)
    old_relation_ids = {guard._oid(row) for row in guard._entries(before, "relations")}
    relations = [row for row in guard._entries(after, "relations") if guard._oid(row) not in old_relation_ids]
    relation = next((row for row in relations if row["oid"] == actual), None)
    if relation is None or relation["relkind"] != "r" or relation["relpersistence"] != "p":
        guard._deny(connection, "55000", "Q60_TABLE_OBJECT_SET_MISMATCH")
    assert relation is not None
    index_relation_ids = {str(row[0]) for row in connection.exec_driver_sql(
        "SELECT indexrelid::text FROM pg_catalog.pg_index WHERE indrelid=%s::oid", (actual,)).all()}
    expected_relation_ids = {actual, *index_relation_ids}
    if {guard._oid(row) for row in relations} != expected_relation_ids:
        guard._deny(connection, "55000", "Q60_TABLE_OBJECT_SET_MISMATCH")
    namespace, _ = specification.name.split(".")
    witness_name = "_q60_table_expected_" + sha256(source).hexdigest()[:24]
    if connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)", (namespace + "." + witness_name,)).scalar_one() is not None:
        guard._deny(connection, "42P07", "Q60_TABLE_WITNESS_NAME_CONFLICT")
    actual_semantics = _semantic_snapshot(connection, actual)
    witness_sql = _witness_source(source, specification, witness_name)
    connection.exec_driver_sql(witness_sql.decode(), execution_options={"no_parameters": True})
    intermediate = capture_table_catalog(connection, witness)
    witness_oid: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::text", (namespace + "." + witness_name,)).scalar_one()
    if not isinstance(witness_oid, str):
        guard._deny(connection, "55000", "Q60_TABLE_WITNESS_IDENTITY_MISMATCH")
    assert isinstance(witness_oid, str)
    expected_semantics = _semantic_snapshot(connection, witness_oid)
    connection.exec_driver_sql("DROP TABLE " + _quote_identifier(namespace) + "." + _quote_identifier(witness_name) + " RESTRICT",
                               execution_options={"no_parameters": True})
    restored = capture_table_catalog(connection, witness)
    if restored != after:
        guard._deny(connection, "55000", "Q60_TABLE_WITNESS_CATALOG_NOT_RESTORED")
    if actual_semantics != expected_semantics:
        guard._deny(connection, "55000", "Q60_TABLE_SOURCE_SEMANTICS_MISMATCH")
    if len(actual_semantics["columns"] if isinstance(actual_semantics["columns"], list) else []) != len(specification.columns):
        guard._deny(connection, "55000", "Q60_TABLE_COLUMN_COUNT_MISMATCH")
    added_constraints = _new_rows(connection, before, after, "constraints", ("oid",))
    added_defaults = _new_rows(connection, before, after, "defaults", ("oid",))
    added_indexes = _new_rows(connection, before, after, "indexes", ("indexrelid",))
    added_triggers = _new_rows(connection, before, after, "triggers", ("oid",))
    added_types = _new_rows(connection, before, after, "types", ("oid",))
    if any(row["conrelid"] != actual for row in added_constraints) or any(row["adrelid"] != actual for row in added_defaults):
        guard._deny(connection, "55000", "Q60_TABLE_CHILD_OBJECT_OWNERSHIP_MISMATCH")
    if {guard._oid(row, "indexrelid") for row in added_indexes} != index_relation_ids or any(row["indrelid"] != actual for row in added_indexes):
        guard._deny(connection, "55000", "Q60_TABLE_INDEX_CLOSURE_MISMATCH")
    constraint_ids = {guard._oid(row) for row in added_constraints}
    if any(row["tgconstraint"] not in constraint_ids or row["tgisinternal"] is not True for row in added_triggers):
        guard._deny(connection, "55000", "Q60_TABLE_TRIGGER_CLOSURE_MISMATCH")
    row_type = guard._oid(relation, "reltype")
    row_type_row = next((row for row in added_types if row["oid"] == row_type), None)
    if row_type_row is None or {guard._oid(row) for row in added_types} != {row_type, guard._oid(row_type_row, "typarray")}:
        guard._deny(connection, "55000", "Q60_TABLE_TYPE_CLOSURE_MISMATCH")
    toast_relations = _new_rows(connection, before, after, "toast_relations", ("oid",))
    toast_value = relation["reltoastrelid"]
    if not isinstance(toast_value, str):
        raise ValueError("Q60_TABLE_TOAST_IDENTITY_INVALID")
    toast_oid = toast_value
    expected_toast_ids = set() if toast_oid == "0" else {toast_oid}
    actual_toast_table_ids = {guard._oid(row) for row in toast_relations if row["relkind"] == "t"}
    actual_toast_index_ids = {guard._oid(row) for row in toast_relations if row["relkind"] == "i"}
    if actual_toast_table_ids != expected_toast_ids or len(actual_toast_index_ids) != len(expected_toast_ids):
        guard._deny(connection, "55000", "Q60_TABLE_TOAST_CLOSURE_MISMATCH")
    toast_indexes = _new_rows(connection, before, after, "toast_indexes", ("indexrelid",))
    if {guard._oid(row, "indexrelid") for row in toast_indexes} != actual_toast_index_ids or any(row["indrelid"] != toast_oid for row in toast_indexes):
        guard._deny(connection, "55000", "Q60_TABLE_TOAST_INDEX_MISMATCH")
    owned_relations = expected_relation_ids | actual_toast_table_ids | actual_toast_index_ids
    current_relations = {guard._oid(row): row for row in guard._entries(after, "relations")}
    trigger_relation_ids = {guard._oid(row, "tgrelid") for row in added_triggers}
    for old in guard._entries(before, "relations"):
        expected_old = dict(old)
        if guard._oid(old) in trigger_relation_ids:
            expected_old["relhastriggers"] = True
        if current_relations.get(guard._oid(old)) != expected_old:
            guard._deny(connection, "55000", "Q60_TABLE_OLD_RELATION_CHANGED")
    old_columns = {(row["attrelid"], row["attnum"]): row for row in guard._entries(before, "columns")}
    current_columns = {(row["attrelid"], row["attnum"]): row for row in guard._entries(after, "columns")}
    if any(current_columns.get(identity) != row for identity, row in old_columns.items()):
        guard._deny(connection, "55000", "Q60_TABLE_OLD_COLUMN_CHANGED")
    added_columns = [row for identity, row in current_columns.items() if identity not in old_columns]
    if any(row["attrelid"] not in expected_relation_ids for row in added_columns):
        guard._deny(connection, "55000", "Q60_TABLE_COLUMN_CLOSURE_MISMATCH")
    owned_objects = {("1259", identity) for identity in owned_relations}
    owned_objects.update(("2606", guard._oid(row)) for row in added_constraints)
    owned_objects.update(("2604", guard._oid(row)) for row in added_defaults)
    owned_objects.update(("2620", guard._oid(row)) for row in added_triggers)
    owned_objects.update(("1247", guard._oid(row)) for row in added_types)
    for key in before:
        if key in ("dependencies", "all_dependencies", "shared_dependencies"):
            filtered = [row for row in guard._entries(after, key) if (row["classid"], row["objid"]) not in owned_objects]
            if filtered != guard._entries(before, key):
                guard._deny(connection, "55000", "Q60_TABLE_UNEXPECTED_DEPENDENCY_MUTATION")
        elif key not in {"relations", "types", "columns", "defaults", "constraints", "indexes", "triggers",
                          "toast_relations", "toast_columns", "toast_indexes", "dependencies", "all_dependencies", "shared_dependencies"} and before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_TABLE_UNEXPECTED_CATALOG_MUTATION:" + key)
    assert_migration_lock(connection, witness)
    constraint_rows: list[JsonValue] = list(added_constraints)
    default_rows: list[JsonValue] = list(added_defaults)
    index_rows: list[JsonValue] = list(added_indexes)
    trigger_rows: list[JsonValue] = list(added_triggers)
    return {"validation_status": "ran", "result": "pass", "classid": "pg_catalog.pg_class", "oid": int(actual),
        "source_object": specification.name, "catalog_row": relation, "catalog": after,
        "column_semantics": actual_semantics["columns"], "constraint_semantics": actual_semantics["constraints"],
        "index_semantics": actual_semantics["indexes"], "dependency_semantics": actual_semantics["dependencies"],
        "constraint_rows": constraint_rows, "default_rows": default_rows, "index_rows": index_rows,
        "internal_triggers": trigger_rows, "witness": {"name": witness_name, "oid": witness_oid,
            "dropped": True, "catalog_restored": True, "counts_as_installation_step": False},
        "exact_object_delta": True, "source_semantics_match": True,
        "body": {"validation_status": "ran", "result": "not_applicable", "reason": "table semantics checked by independent witness"}}


def verify_created_table(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                         source: bytes) -> dict[str, JsonValue]:
    """参数为原根锁、创建前像与独立原 DDL；返回真实对象/列及比对结果；多/少/漂移/未支持即 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    specification = compile_table_source(source)
    if specification.has_complex_semantics:
        return _verify_complex_table(connection, witness, before, source, specification)
    after = capture_table_catalog(connection, witness)
    relations = _new_rows(connection, before, after, "relations", ("oid",))
    if len(relations) != 1:
        guard._deny(connection, "55000", "Q60_TABLE_OBJECT_SET_MISMATCH")
    relation = relations[0]
    identity = guard._oid(relation)
    actual: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::bigint", (specification.name,)).scalar_one()
    if actual is None or str(actual) != identity:
        guard._deny(connection, "55000", "Q60_TABLE_IDENTITY_MISMATCH")
    namespace, name = specification.name.split(".")
    owner: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_roles WHERE rolname=current_user").scalar_one()
    owner_name: JsonValue = connection.exec_driver_sql("SELECT current_user::text").scalar_one()
    namespace_oid: JsonValue = connection.exec_driver_sql("SELECT oid::text FROM pg_catalog.pg_namespace WHERE nspname=%s", (namespace,)).scalar_one()
    _expect(connection, relation, {"relname": name, "relnamespace": namespace_oid, "relowner": owner,
        "relkind": "r", "relpersistence": "p", "relrowsecurity": False, "relforcerowsecurity": False,
        "relispartition": False, "relpartbound": None, "reloptions": None, "relacl": None,
        "relhasindex": False, "relhasrules": False, "relhastriggers": False, "relhassubclass": False,
        "reloftype": "0", "reltablespace": "0", "relreplident": "d"}, specification.name)
    types = _new_rows(connection, before, after, "types", ("oid",))
    row_type = next((row for row in types if row["oid"] == relation["reltype"]), None)
    if len(types) != 2 or row_type is None:
        guard._deny(connection, "55000", "Q60_TABLE_ROW_TYPE_SET_MISMATCH")
    assert row_type is not None
    array_type = next((row for row in types if row["oid"] == row_type["typarray"]), None)
    if array_type is None:
        guard._deny(connection, "55000", "Q60_TABLE_ROW_TYPE_SET_MISMATCH")
    assert array_type is not None
    _expect(connection, row_type, {"typname": name, "typnamespace": namespace_oid, "typowner": owner,
        "typrelid": identity, "typtype": "c", "typacl": None}, "row_type")
    _expect(connection, array_type, {"typname": "_" + name, "typnamespace": namespace_oid, "typowner": owner,
        "typelem": row_type["oid"], "typrelid": "0", "typtype": "b", "typacl": None}, "array_type")
    columns = _new_rows(connection, before, after, "columns", ("attrelid", "attnum"))
    if any(row["attrelid"] != identity for row in columns):
        guard._deny(connection, "55000", "Q60_TABLE_UNEXPECTED_COLUMNS")
    user_columns = [row for row in columns if type(row["attnum"]) is int and row["attnum"] > 0]
    if len(user_columns) != len(specification.columns):
        guard._deny(connection, "55000", "Q60_TABLE_COLUMN_COUNT_MISMATCH")
    for number, (column, observed) in enumerate(zip(specification.columns, user_columns, strict=True), 1):
        type_row = connection.exec_driver_sql("SELECT t.oid::text,t.typcollation::text FROM pg_catalog.pg_type t WHERE t.oid=pg_catalog.to_regtype(%s) AND t.typnamespace='pg_catalog'::regnamespace", (column.type_name,)).one()
        type_oid: JsonValue = type_row[0]
        collation: JsonValue = type_row[1]
        _expect(connection, observed, {"attname": column.name, "attnum": number, "atttypid": type_oid,
            "atttypmod": column.type_modifier, "attnotnull": column.not_null, "attcollation": collation,
            "attisdropped": False, "atthasdef": False, "attidentity": "", "attgenerated": "",
            "attinhcount": 0, "attislocal": True, "attacl": None, "attoptions": None,
            "attfdwoptions": None, "attmissingval": None, "atthasmissing": False}, column.name)
    toast = _new_rows(connection, before, after, "toast_relations", ("oid",))
    toast_oid = relation["reltoastrelid"]
    toast_ids = {guard._oid(row) for row in toast}
    if toast_oid == "0":
        if toast:
            guard._deny(connection, "55000", "Q60_TABLE_TOAST_SET_MISMATCH")
    elif len(toast) != 2 or toast_oid not in toast_ids or sorted(order.text_value(row["relkind"]) for row in toast) != ["i", "t"]:
        guard._deny(connection, "55000", "Q60_TABLE_TOAST_SET_MISMATCH")
    for row in toast:
        _expect(connection, row, {"relowner": owner, "relacl": None, "relpersistence": "p"}, "toast")
    toast_columns = _new_rows(connection, before, after, "toast_columns", ("attrelid", "attnum"))
    if any(row["attrelid"] not in toast_ids for row in toast_columns):
        guard._deny(connection, "55000", "Q60_TABLE_UNEXPECTED_TOAST_COLUMNS")
    toast_indexes = _new_rows(connection, before, after, "toast_indexes", ("indexrelid",))
    if len(toast_indexes) != (1 if toast else 0) or any(row["indrelid"] != toast_oid or row["indexrelid"] not in toast_ids or row["indisunique"] is not True for row in toast_indexes):
        guard._deny(connection, "55000", "Q60_TABLE_TOAST_INDEX_MISMATCH")
    identities = {("1259", value) for value in (identity, *toast_ids)} | {("1247", guard._oid(row)) for row in types}
    allowed = {"relations", "types", "columns", "toast_relations", "toast_columns", "toast_indexes",
        "dependencies", "all_dependencies", "shared_dependencies"}
    for key in before:
        if key in ("dependencies", "all_dependencies", "shared_dependencies"):
            filtered = [row for row in guard._entries(after, key) if (row["classid"], row["objid"]) not in identities]
            if filtered != guard._entries(before, key):
                guard._deny(connection, "55000", "Q60_TABLE_UNEXPECTED_DEPENDENCY_MUTATION")
        elif key not in allowed and before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_TABLE_UNEXPECTED_CATALOG_MUTATION:" + key)
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "classid": "pg_catalog.pg_class", "oid": actual,
        "owner": owner, "owner_name": owner_name, "source_object": specification.name, "catalog_row": relation,
        "column_rows": [row for row in user_columns], "row_type_rows": [row for row in types],
        "toast_rows": [row for row in toast], "exact_object_delta": True, "source_semantics_match": True, "catalog": after,
        "body": {"validation_status": "ran", "result": "not_applicable", "reason": "plain CREATE TABLE has no function body"}}
