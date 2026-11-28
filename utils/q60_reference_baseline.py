"""在原根锁及真实0010/I、M3准入下只读捕获dayu对象引用基线；不是安装器或签名权威。"""

from collections import Counter

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils.q60_object_reference_edges import _unique_key

_PLATFORM_HEAD = "0010_agent_run_outcomes"
_M3_HEAD = "0009_human_sessions"
_PREFIX = "dayu_"
_CATALOG_NAMES = ("pg_namespace", "pg_authid", "pg_class", "pg_type", "pg_proc", "pg_trigger", "pg_policy", "pg_constraint", "pg_collation", "pg_operator")
_KINDS = ("schema", "role", "relation", "index", "type", "function", "function_name", "trigger", "policy", "constraint", "primary_key", "unique_key", "collation", "operator")
_TYPES = """SELECT t.oid::bigint AS oid,n.nspname::text AS namespace,t.typname::text AS typname,
 t.typowner::bigint AS owner,t.typtype::text AS typtype,t.typrelid::bigint AS typrelid,
 t.typelem::bigint AS typelem,t.typarray::bigint AS typarray,t.typisdefined,
 CASE WHEN element.oid IS NOT NULL THEN element_ns.nspname||'.'||element.typname||'[]'
      ELSE n.nspname||'.'||t.typname END AS canonical
 FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace
 LEFT JOIN pg_catalog.pg_type element ON element.oid=t.typelem AND element.typarray=t.oid
 LEFT JOIN pg_catalog.pg_namespace element_ns ON element_ns.oid=element.typnamespace"""
_SCHEMAS = """SELECT n.oid::bigint AS oid,n.nspname::text AS name,n.nspowner::bigint AS owner
 FROM pg_catalog.pg_namespace n WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_ROLES = """SELECT r.oid::bigint AS oid,r.rolname::text AS name,r.rolsuper,r.rolinherit,r.rolcreaterole,
 r.rolcreatedb,r.rolcanlogin,r.rolreplication,r.rolbypassrls
 FROM pg_catalog.pg_roles r WHERE pg_catalog.starts_with(r.rolname,'dayu_')"""
_RELATIONS = """SELECT c.oid::bigint AS oid,n.nspname||'.'||c.relname AS name,c.relowner::bigint AS owner,
 c.relkind::text AS relkind,c.reltype::bigint AS reltype,c.relrowsecurity,c.relforcerowsecurity,c.relispartition
 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_FUNCTIONS = """SELECT p.oid::bigint AS oid,n.nspname||'.'||p.proname AS name,p.proowner::bigint AS owner,
 p.prokind::text AS prokind,p.pronargs::integer AS pronargs,p.prorettype::bigint AS prorettype,p.proretset,
 ARRAY(SELECT value::bigint FROM pg_catalog.unnest(p.proargtypes) WITH ORDINALITY AS args(value,position)
       ORDER BY position) AS input_type_oids
 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_TRIGGERS = """SELECT t.oid::bigint AS oid,n.nspname||'.'||c.relname||'.'||t.tgname AS name,
 c.relowner::bigint AS owner,t.tgrelid::bigint AS relation_oid,t.tgfoid::bigint AS function_oid,
 t.tgenabled::text AS enabled,t.tgisinternal,t.tgconstraint::bigint AS constraint_oid,t.tgdeferrable,t.tginitdeferred
 FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
 JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_POLICIES = """SELECT p.oid::bigint AS oid,n.nspname||'.'||c.relname||'.'||p.polname AS name,
 c.relowner::bigint AS owner,p.polrelid::bigint AS relation_oid,p.polcmd::text AS command,p.polpermissive,
 ARRAY(SELECT value::bigint FROM pg_catalog.unnest(p.polroles) AS roles(value)) AS role_oids
 FROM pg_catalog.pg_policy p JOIN pg_catalog.pg_class c ON c.oid=p.polrelid
 JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_CONSTRAINTS = """SELECT k.oid::bigint AS oid,n.nspname||'.'||COALESCE(c.relname,t.typname)||'.'||k.conname AS name,
 COALESCE(c.relowner,t.typowner)::bigint AS owner,k.contype::text AS contype,k.conrelid::bigint AS relation_oid,
 k.contypid::bigint AS type_oid,k.conindid::bigint AS index_oid,k.condeferrable,k.condeferred,k.convalidated
 FROM pg_catalog.pg_constraint k JOIN pg_catalog.pg_namespace n ON n.oid=k.connamespace
 LEFT JOIN pg_catalog.pg_class c ON c.oid=k.conrelid LEFT JOIN pg_catalog.pg_type t ON t.oid=k.contypid
 WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_KEYS = """SELECT i.indexrelid::bigint AS oid,n.nspname||'.'||c.relname AS name,index_relation.relowner::bigint AS owner,
 c.relowner::bigint AS relation_owner,
 c.oid::bigint AS relation_oid,i.indisprimary,i.indisunique,i.indimmediate,i.indisvalid,i.indisready,i.indislive,
 k.oid::bigint AS primary_constraint_oid,
 ARRAY(SELECT a.attname::text FROM pg_catalog.unnest(i.indkey) WITH ORDINALITY AS keys(number,position)
       JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=keys.number
       WHERE keys.position<=i.indnkeyatts ORDER BY keys.position) AS columns
 FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid=i.indrelid
 JOIN pg_catalog.pg_class index_relation ON index_relation.oid=i.indexrelid
 JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 LEFT JOIN pg_catalog.pg_constraint k ON k.conindid=i.indexrelid AND k.contype='p' AND NOT k.condeferrable
 WHERE pg_catalog.starts_with(n.nspname,'dayu_') AND i.indisunique AND i.indimmediate
 AND i.indisvalid AND i.indisready AND i.indislive AND i.indpred IS NULL AND i.indexprs IS NULL
 AND i.indnkeyatts>0 AND NOT EXISTS(SELECT FROM pg_catalog.pg_constraint d
     WHERE d.conindid=i.indexrelid AND d.contype IN ('p','u') AND d.condeferrable)
 AND NOT EXISTS(SELECT FROM pg_catalog.unnest(i.indkey) WITH ORDINALITY AS keys(number,position)
     LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=keys.number
     WHERE keys.position<=i.indnkeyatts AND (keys.number<=0 OR a.attname IS NULL OR a.attisdropped))"""
_COLLATIONS = """SELECT c.oid::bigint AS oid,n.nspname||'.'||c.collname AS name,c.collowner::bigint AS owner,
 c.collprovider::text AS provider,c.collisdeterministic,c.collencoding
 FROM pg_catalog.pg_collation c JOIN pg_catalog.pg_namespace n ON n.oid=c.collnamespace
 WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""
_OPERATORS = """SELECT o.oid::bigint AS oid,n.nspname||'.'||o.oprname AS name,o.oprowner::bigint AS owner,
 o.oprleft::bigint AS left_type_oid,o.oprright::bigint AS right_type_oid,o.oprresult::bigint AS result_type_oid,
 o.oprcode::oid::bigint AS function_oid
 FROM pg_catalog.pg_operator o JOIN pg_catalog.pg_namespace n ON n.oid=o.oprnamespace
 WHERE pg_catalog.starts_with(n.nspname,'dayu_')"""


def _text(value: JsonValue) -> str:
    """参数为目录值；返回严格文本；非文本抛准入异常，不猜测身份。"""
    if not isinstance(value, str):
        raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_TEXT_INVALID")
    return value


def _oid(value: JsonValue) -> int:
    """参数为实际OID；返回正整数；零、布尔或其它形状抛准入异常。"""
    if type(value) is not int or value <= 0:
        raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_OID_INVALID")
    return value


def _rows(connection: Connection, query: str) -> list[dict[str, JsonValue]]:
    """参数为实际连接及固定SELECT；返回JSON目录行；查询失败或目录形状异常传播，不执行写入。"""
    result: list[dict[str, JsonValue]] = []
    for value in connection.exec_driver_sql("SELECT pg_catalog.to_jsonb(q60_row) FROM (" + query + ") AS q60_row").scalars():
        row: JsonValue = value
        if not isinstance(row, dict):
            raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_ROW_INVALID")
        result.append(row)
    return result


def _entry(kind: str, name: str, row: dict[str, JsonValue], classid: int) -> dict[str, JsonValue]:
    """参数为严格类别/规范名、实际目录行及目录classid；返回含真实OID/owner及元数据的引用，不伪造权限或安装状态。"""
    owner = row.get("owner")
    return {"kind": kind, "name": name, "oid": _oid(row["oid"]), "classid": classid,
            "owner": _oid(owner) if owner is not None else None, "catalog": row}


def _read_types(connection: Connection) -> dict[int, dict[str, JsonValue]]:
    """参数为同根连接；返回实际pg_type OID到元数据及规范名；真数组由元素typarray反向对应，不猜_uuid/OID。"""
    return {_oid(row["oid"]): row for row in _rows(connection, _TYPES)}


def _function_entries(row: dict[str, JsonValue], types: dict[int, dict[str, JsonValue]], classid: int) -> list[dict[str, JsonValue]]:
    """参数为真实pg_proc行、实际类型映射及classid；返回精确输入签名与名字别名；未见输入类型或坏参数向量抛准入异常。"""
    arguments = row["input_type_oids"]
    if not isinstance(arguments, list) or row["pronargs"] != len(arguments):
        raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_ARGUMENT_VECTOR_INVALID")
    names: list[str] = []
    for value in arguments:
        oid = _oid(value)
        if oid not in types:
            raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_ARGUMENT_TYPE_MISSING")
        names.append(_text(types[oid]["canonical"]))
    name = _text(row["name"])
    kind = {"f": "function", "w": "function", "p": "procedure", "a": "aggregate"}.get(_text(row["prokind"]), "unknown_routine")
    result = [_entry(kind, name + "(" + ",".join(names) + ")", row, classid)]
    if kind == "function":
        result.append(_entry("function_name", name, row, classid))
    return result


def capture_reference_baseline(connection: Connection, witness: MigrationLockWitness) -> dict[str, JsonValue]:
    """参数为持原迁移锁的同一根连接及见证；返回真实dayu对象基线与只读/严格I标志，不是安装或signed authority。

    原锁、0010/M30009、严格M3/真实I或目录形状不符抛PlatformMigrationAdmissionError；实际SELECT失败传播DBAPIError。
    不获取替代锁、不安装、不写目录、不读取凭据；严格I原协议另持权威/父表/版本表锁，故传递调用不保证只有SELECT。
    只读标志表示无持久写；名字存在性不等于重载、ACL或正文执行已验。
    """
    assert_migration_lock(connection, witness)
    platform: JsonValue = connection.exec_driver_sql("SELECT array_agg(version_num::text ORDER BY version_num) FROM public.alembic_version").scalar_one()
    m3: JsonValue = connection.exec_driver_sql("SELECT array_agg(version_num::text ORDER BY version_num) FROM dayu_human_session_v1.alembic_version").scalar_one()
    if platform != [_PLATFORM_HEAD] or m3 != [_M3_HEAD]:
        raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_REAL_I_HEAD_REQUIRED")
    require_human_session_schema(connection, witness)
    catalog_rows = _rows(connection, "SELECT c.oid::bigint AS oid,c.relname::text AS name FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='pg_catalog'")
    catalogs = {_text(row["name"]): _oid(row["oid"]) for row in catalog_rows}
    if not set(_CATALOG_NAMES) <= catalogs.keys():
        raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_CATALOG_CLASS_MISSING")
    objects: list[JsonValue] = []
    selections = (("schema", "pg_namespace", _SCHEMAS), ("role", "pg_authid", _ROLES),
        ("trigger", "pg_trigger", _TRIGGERS), ("policy", "pg_policy", _POLICIES),
        ("constraint", "pg_constraint", _CONSTRAINTS), ("collation", "pg_collation", _COLLATIONS), ("operator", "pg_operator", _OPERATORS))
    for kind, catalog, query in selections:
        objects.extend(_entry(kind, _text(row["name"]), row, catalogs[catalog]) for row in _rows(connection, query))
    for row in _rows(connection, _RELATIONS):
        kind = "index" if row["relkind"] in ("i", "I") else "relation"
        objects.append(_entry(kind, _text(row["name"]), row, catalogs["pg_class"]))
    types = _read_types(connection)
    for row in types.values():
        if _text(row["namespace"]).startswith(_PREFIX):
            objects.append(_entry("type", _text(row["canonical"]), row, catalogs["pg_type"]))
    for row in _rows(connection, _FUNCTIONS):
        objects.extend(_function_entries(row, types, catalogs["pg_proc"]))
    for row in _rows(connection, _KEYS):
        values = row["columns"]
        if not isinstance(values, list) or not values:
            raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_KEY_COLUMNS_INVALID")
        columns = tuple(_text(value) for value in values)
        relation = _text(row["name"])
        # INCLUDE列不属于FK唯一性证明；SQL只返回indnkeyatts内的真实键列。
        key = _unique_key(relation, columns)
        objects.append(_entry(key.kind, key.name, row, catalogs["pg_class"]))
        if row["indisprimary"] is True and row["primary_constraint_oid"] is not None:
            primary = {**row, "oid": row["primary_constraint_oid"], "owner": row["relation_owner"]}
            objects.append(_entry("primary_key", relation, primary, catalogs["pg_constraint"]))
    objects.sort(key=_sort_key)
    counts: dict[str, JsonValue] = {kind: 0 for kind in _KINDS}
    observed = Counter(_text(_record(value)["kind"]) for value in objects)
    counts.update(observed)
    assert_migration_lock(connection, witness)
    return {"format": "DAYU_Q60_REFERENCE_BASELINE_V1", "objects": objects, "counts": counts,
        "database_access": True, "sql_executed_read_only": True, "strict_I_verified": True,
        "only_select_in_module": True, "only_select_transitively": False, "original_authority_lock_required": True,
        "read_only_semantics": "catalog_reads_and_original_strict_I_locks_without_persistent_writes",
        "platform_head": _PLATFORM_HEAD, "m3_head": _M3_HEAD, "schema_prefix": _PREFIX, "role_prefix": _PREFIX,
        "installed_by_this_tool": False, "signed_authority": False, "reference_presence_only": True}


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """参数为对象JSON；返回严格记录；非记录抛准入异常。"""
    if not isinstance(value, dict):
        raise PlatformMigrationAdmissionError("Q60_REFERENCE_BASELINE_OBJECT_INVALID")
    return value


def _sort_key(value: JsonValue) -> tuple[str, str, int]:
    """参数为实际引用对象；返回稳定类别/规范名/OID排序键；形状异常抛准入异常。"""
    row = _record(value)
    return _text(row["kind"]), _text(row["name"]), _oid(row["oid"])
