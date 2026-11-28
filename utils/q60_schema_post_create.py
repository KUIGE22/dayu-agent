"""校验单条 CREATE SCHEMA 的源语义、有效属主和完整目录差量。"""

from dataclasses import dataclass
from hashlib import sha256
import json

from pglast.parser import ParseError, scan
from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import q60_pg16_ast as pgast
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables

_CLASS = "pg_catalog.pg_namespace"
_UNSUPPORTED = "Q60_SCHEMA_SOURCE_UNSUPPORTED"
_COMMENTS = frozenset(("C_COMMENT", "SQL_COMMENT"))
_ASCII_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
# PostgreSQL 16 IsPinnedObject 对 pg_authid 使用 FirstUnpinnedObjectId。
_FIRST_UNPINNED_OID = 12000
_SHARED_IDENTITY = ("dbid", "classid", "objid", "objsubid", "refclassid", "refobjid", "deptype")
_ROLE_SQL = """SELECT r.oid::bigint, r.rolname::text,
    'pg_catalog.pg_namespace'::pg_catalog.regclass::pg_catalog.oid::text,
    'pg_catalog.pg_authid'::pg_catalog.regclass::pg_catalog.oid::text
    FROM pg_catalog.pg_roles r WHERE r.rolname = current_user"""
_SCOPE_SQL = """SELECT pg_catalog.jsonb_build_object(
    'namespaces', (SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(n) ORDER BY n.oid)
        FROM pg_catalog.pg_namespace n),
    'comments', (SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(d) ORDER BY d.objoid, d.classoid, d.objsubid)
        FROM pg_catalog.pg_description d),
    'security_labels', (SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(l)
        ORDER BY l.objoid, l.classoid, l.objsubid, l.provider) FROM pg_catalog.pg_seclabel l)
)::text"""


@dataclass(frozen=True, slots=True)
class PreparedSchemaCreate:
    """原根前像、原文标识和从有效角色推导出的 namespace 期望。"""

    witness: MigrationLockWitness
    name: str
    source_sha256: str
    owner_oid: int
    owner_name: str
    namespace_class_oid: str
    authid_class_oid: str
    scope_before: dict[str, JsonValue]


def compile_schema_source(source: bytes) -> str:
    """参数为固定 SQL 原字节；返回 PG 解析的 schema 名；非法编码或未支持语法抛 ValueError。"""
    try:
        sql = source.decode()
        if "\x00" in sql:
            raise ValueError(_UNSUPPORTED)
        tree = pgast.parse_statement(source)
        tokens = [token for token in scan(sql) if token.name not in _COMMENTS]
    except (ParseError, ValueError) as error:
        raise ValueError(_UNSUPPORTED) from error

    if (set(tree) != {"CreateSchemaStmt"} or len(tokens) != 4
            or (tokens[0].name, tokens[1].name, tokens[-1].name) != ("CREATE", "SCHEMA", "ASCII_59")
            or tokens[2].name == "UIDENT"):
        raise ValueError(_UNSUPPORTED)
    node = pgast.record(tree["CreateSchemaStmt"])
    name = node.get("schemaname")
    if set(node) != {"schemaname"} or not isinstance(name, str) or not name:
        raise ValueError(_UNSUPPORTED)
    # 原生解析器会截断超长名字。对照原 token，防止把截断后的名字纳入源契约。
    token = sql[tokens[2].start:tokens[2].end + 1]
    spelling = token[1:-1].replace('""', '"') if token.startswith('"') else token.translate(_ASCII_FOLD)
    if name != spelling or name.startswith("pg_") or name == "information_schema":
        raise ValueError(_UNSUPPORTED)
    return name


def _capture_scope(connection: Connection) -> dict[str, JsonValue]:
    """参数为原根连接；返回全部 namespace、注释和安全标签；目录形状错或 PG 错误传播。"""
    raw: JsonValue = connection.exec_driver_sql(_SCOPE_SQL).scalar_one()
    if not isinstance(raw, str):
        raise ValueError("Q60_SCHEMA_CATALOG_SHAPE")
    return pgast.record(json.loads(raw))


def preflight_schema_create(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                            source: bytes) -> PreparedSchemaCreate:
    """参数为原根、锁、完整基线与原文；返回执行前期望；语法、默认 ACL 或环境不在支持范围内以 PG 拒绝。"""
    assert_migration_lock(connection, witness)
    try:
        name = compile_schema_source(source)
    except ValueError as error:
        guard._deny(connection, "0A000", _UNSUPPORTED)
        raise AssertionError("unreachable") from error
    owner_oid, owner_name, namespace_oid, authid_oid = connection.exec_driver_sql(_ROLE_SQL).one()
    if (type(owner_oid) is not int or owner_oid <= 0 or not isinstance(owner_name, str)
            or not isinstance(namespace_oid, str) or not isinstance(authid_oid, str)):
        guard._deny(connection, "55000", "Q60_SCHEMA_OWNER_CONTEXT_INVALID")
    assert isinstance(owner_oid, int) and isinstance(owner_name, str)
    assert isinstance(namespace_oid, str) and isinstance(authid_oid, str)
    if any(row["defaclobjtype"] == "n" and row["defaclrole"] == str(owner_oid) and row["defaclnamespace"] == "0"
           for row in guard._entries(before, "default_acl")):
        guard._deny(connection, "0A000", "Q60_SCHEMA_CUSTOM_DEFAULT_ACL_UNSUPPORTED")
    # 目录快照覆盖已声明的对象。拒绝活动的事件触发器，避免附带执行超出该目录投影的写入。
    if any(row["evtenabled"] != "D" for row in guard._entries(before, "event_triggers")):
        guard._deny(connection, "0A000", "Q60_SCHEMA_EVENT_TRIGGER_UNSUPPORTED")
    scope = _capture_scope(connection)
    assert_migration_lock(connection, witness)
    return PreparedSchemaCreate(witness, name, sha256(source).hexdigest(), owner_oid, owner_name,
                                namespace_oid, authid_oid, scope)


def _verify_owner_dependency(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                             after: dict[str, JsonValue], prepared: PreparedSchemaCreate, oid: str) -> None:
    """参数为同根与真实目录、新 schema OID 和前检；返回无；共享依赖差量失配以 55000 拒绝。"""
    added = tables._new_rows(connection, before, after, "shared_dependencies", _SHARED_IDENTITY)
    expected: list[dict[str, JsonValue]] = []
    if prepared.owner_oid >= _FIRST_UNPINNED_OID:
        expected.append({"dbid": str(witness.database_oid), "classid": prepared.namespace_class_oid, "objid": oid,
            "objsubid": 0, "refclassid": prepared.authid_class_oid, "refobjid": str(prepared.owner_oid), "deptype": "o"})
    if added != expected:
        guard._deny(connection, "55000", "Q60_SCHEMA_SHARED_DEPENDENCY_DELTA_MISMATCH")


def verify_created_schema(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
                          prepared: PreparedSchemaCreate) -> dict[str, JsonValue]:
    """参数为原根锁、完整执行前目录及前检期望；返回实际后像；身份、权限或目录差量失配以 55000 拒绝。"""
    assert_migration_lock(connection, witness)
    if prepared.witness is not witness:
        guard._deny(connection, "55000", "Q60_SCHEMA_PREFLIGHT_WITNESS_MISMATCH")
    after = tables.capture_table_catalog(connection, witness)
    scope_after = _capture_scope(connection)
    added = tables._new_rows(connection, before, after, "namespaces", ("oid",))
    scope_added = tables._new_rows(connection, prepared.scope_before, scope_after, "namespaces", ("oid",))
    if len(added) != 1 or added != scope_added:
        guard._deny(connection, "55000", "Q60_SCHEMA_NAMESPACE_DELTA_MISMATCH")
    row = added[0]
    oid = guard._oid(row)
    expected = {"oid": oid, "nspname": prepared.name, "nspowner": str(prepared.owner_oid), "nspacl": None}
    if row != expected:
        guard._deny(connection, "55000", "Q60_SCHEMA_NAMESPACE_SEMANTICS_MISMATCH")

    # 普通空 schema 没有本地依赖。全 pg_depend 对照也覆盖入边、改写和丢失的旧边。
    if after["all_dependencies"] != before["all_dependencies"]:
        guard._deny(connection, "55000", "Q60_SCHEMA_PG_DEPEND_DELTA_MISMATCH")
    _verify_owner_dependency(connection, witness, before, after, prepared, oid)
    for key in sorted((before.keys() | after.keys()) - {"namespaces", "shared_dependencies", "all_dependencies"}):
        if key not in before or key not in after or before[key] != after[key]:
            guard._deny(connection, "55000", "Q60_SCHEMA_CATALOG_DELTA_MISMATCH:" + key)
    for key in ("comments", "security_labels"):
        if scope_after[key] != prepared.scope_before[key]:
            guard._deny(connection, "55000", "Q60_SCHEMA_CATALOG_DELTA_MISMATCH:" + key)
    assert_migration_lock(connection, witness)
    return {"validation_status": "ran", "result": "pass", "classid": _CLASS, "oid": int(oid),
        "owner": row["nspowner"], "owner_name": prepared.owner_name, "catalog_row": row,
        "source_sha256": prepared.source_sha256, "source_semantics_match": True, "exact_object_delta": True,
        "catalog": after, "body": {"validation_status": "ran", "result": "not_applicable"}}
