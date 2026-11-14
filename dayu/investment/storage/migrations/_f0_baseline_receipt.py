"""捕获经锁定和原字面目录核验的 B5 初次安装基线。"""

from dataclasses import dataclass, field
from hashlib import sha256
import json

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import F0ArcSlots, read_f0_arc_slots
from dayu.investment.storage.migrations._f0_baseline import F0BaselineRelations, read_f0_baseline
from dayu.investment.storage.migrations._f0_baseline_acl import F0BaselineGrant, F0BaselineTableACL
from dayu.investment.storage.migrations._f0_baseline_keys import F0BaselineConstraint, F0BaselineIndex
from dayu.investment.storage.migrations._f0_baseline_relations import F0BaselineColumn, F0BaselineRelation
from dayu.investment.storage.migrations._f0_baseline_routines import F0BaselineRoutine
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from dayu.investment.storage.migrations._migration_authority_roles import assert_migration_authority_roles_absent
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_ARC = "agent_run_correlations"
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")
_ARC_ACL_JSON = text("""
SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(CAST(raw AS pg_catalog.aclitem[])) ORDER BY ordinal)
FROM pg_catalog.unnest(CAST(:acls AS pg_catalog.text[])) WITH ORDINALITY AS acl(raw, ordinal)
""")


@dataclass(frozen=True, slots=True)
class F0BaselineReceipt:
    """同库 B 候选目录的规范字节；before 和 after 使用同一份目录。"""

    database_oid: int
    catalog_bytes: bytes
    catalog_sha256: str
    _baseline: F0BaselineRelations = field(repr=False, compare=False)
    _arc: F0ArcSlots = field(repr=False, compare=False)
    _lock: MigrationLockWitness = field(repr=False, compare=False)


def _grants(grants: tuple[F0BaselineGrant, ...]) -> list[JsonValue]:
    """参数为已核有序授权。返回授权对象数组，无额外异常。"""
    return [
        {"grantor_oid": g.grantor_oid, "grantee_oid": g.grantee_oid,
         "privilege": g.privilege, "grantable": g.grantable}
        for g in grants
    ]


def _table_acl(acl: F0BaselineTableACL) -> dict[str, JsonValue]:
    """参数为已核表 ACL。返回原始 ACL 与逐列有效授权的目录对象，无额外异常。"""
    return {
        "raw_acl": acl.raw_acl, "grants": _grants(acl.grants),
        "columns": [
            {"number": c.number, "name": c.name, "grants": _grants(c.grants)}
            for c in acl.columns
        ],
        "attribute_acls": [
            {"number": a.number, "name": a.name, "raw_acl": a.raw_acl}
            for a in acl.attribute_acls
        ],
    }


def _column(column: F0BaselineColumn) -> dict[str, JsonValue]:
    """参数为已核物理列。返回列号、类型和默认值等目录字段，无额外异常。"""
    return {
        "number": column.number, "name": column.name, "type_oid": column.type_oid,
        "type_modifier": column.type_modifier, "collation_oid": column.collation_oid,
        "formatted_type": column.formatted_type, "not_null": column.not_null, "default_sql": column.default_sql,
    }


def _constraint(key: F0BaselineConstraint) -> dict[str, JsonValue]:
    """参数为已核约束。返回定义、索引及 RI 触发器原始 OID，无额外异常。"""
    return {
        "name": key.name, "kind": key.kind, "definition": key.definition, "oid": key.oid,
        "referenced_relation_oid": key.referenced_relation_oid, "index_oid": key.index_oid,
        "ri_trigger_oids": list(key.ri_trigger_oids),
    }


def _index(index: F0BaselineIndex) -> dict[str, JsonValue]:
    """参数为已核索引。返回名称、定义与原始 OID，无额外异常。"""
    return {"name": index.name, "definition": index.definition, "oid": index.oid}


def _relation(table: F0BaselineRelation) -> dict[str, JsonValue]:
    """参数为已核物理表。返回表及其有序子目录对象，无额外异常。"""
    return {
        "name": table.name, "relation_oid": table.relation_oid, "rowtype_oid": table.rowtype_oid,
        "owner_oid": table.owner_oid, "rls_enabled": table.rls_enabled, "rls_forced": table.rls_forced,
        "columns": [_column(column) for column in table.columns],
        "constraints": [_constraint(key) for key in table.constraints],
        "indexes": [_index(index) for index in table.indexes],
        "policies": [
            {"name": p.name, "oid": p.oid, "role_oid": p.role_oid, "command": p.command,
             "permissive": p.permissive, "using_sql": p.using_sql, "check_sql": p.check_sql}
            for p in table.policies
        ],
        "triggers": [
            {"oid": t.oid, "name": t.name, "routine_oid": t.routine_oid,
             "routine_name": t.routine_name, "event_mask": t.event_mask}
            for t in table.triggers
        ],
        "acl": _table_acl(table.acl),
    }


def _routine(routine: F0BaselineRoutine) -> dict[str, JsonValue]:
    """参数为已核原例程。返回签名、正文摘要、所有者和执行授权，无额外异常。"""
    return {
        "oid": routine.oid, "name": routine.name, "arguments": routine.arguments,
        "body_sha256": routine.body_sha256, "default_acl": routine.default_acl,
        "execute_grantees": list(routine.execute_grantees), "owner_oid": routine.owner_oid,
        "raw_acl": routine.raw_acl, "effective_grants": _grants(routine.effective_grants),
    }


def _assert_arc(connection: Connection, table: F0BaselineRelation, arc: F0ArcSlots) -> None:
    """参数为同事务连接、已核 ARC 表和物理槽。核验逐列身份和 ACL，无返回值，漂移时拒绝。"""
    if (
        (table.relation_oid, table.rowtype_oid) != (arc.relation_oid, arc.rowtype_oid)
        or tuple((a.number, a.name, a.type_oid, a.formatted, a.not_null, a.default) for a in arc.live())
        != tuple((c.number, c.name, c.type_oid, c.formatted_type, c.not_null, c.default_sql) for c in table.columns)
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    # 基线保留 ACL 数组文本，ARC 原列目录保留 JSON 数组。用 PostgreSQL 原生转换比较两份实际值。
    acls = table.acl.attribute_acls
    expected: JsonValue = connection.execute(_ARC_ACL_JSON, {"acls": [acl.raw_acl for acl in acls]}).scalar_one()
    live = arc.live()
    if not isinstance(expected, list) or len(expected) != len(acls) or len(acls) != len(live):
        raise PlatformMigrationAdmissionError(_DRIFT)
    for column, acl, acl_json in zip(live, acls, expected, strict=True):
        attribute: JsonValue = json.loads(column.raw)
        if not isinstance(attribute, dict) or (column.number, column.name, attribute.get("attacl")) != (
            acl.number, acl.name, acl_json,
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)


def _baseline_fields(baseline: F0BaselineRelations, database_oid: int) -> dict[str, JsonValue]:
    """将已核关系、授权、原源码和版本表编码为同一份目录投影。"""
    schema = baseline.schema_acl
    version = baseline.version
    return {
        "database_oid": database_oid,
        "sources": [
            {"revision": s.revision, "down_revision": s.down_revision, "size": s.size, "sha256": s.sha256}
            for s in baseline.sources
        ],
        "relations": [_relation(table) for table in baseline.relations],
        "routines": [_routine(routine) for routine in baseline.routines],
        "schema_acl": {
            "oid": schema.oid, "owner_oid": schema.owner_oid, "app_oid": schema.app_oid,
            "audit_oid": schema.audit_oid, "grants": _grants(schema.grants), "raw_acl": schema.raw_acl,
            "default_acls_absent": schema.default_acls_absent,
        },
        "version": {
            "head": version.head, "schema_oid": version.schema_oid, "schema_owner_oid": version.schema_owner_oid,
            "schema_raw_acl": version.schema_raw_acl, "relation_oid": version.relation_oid,
            "rowtype_oid": version.rowtype_oid, "owner_oid": version.owner_oid, "column": _column(version.column),
            "primary_key": _constraint(version.primary_key), "primary_index": _index(version.primary_index),
            "acl": _table_acl(version.acl),
        },
    }


def capture_f0_baseline_receipt(
    connection: Connection, lock: MigrationLockWitness, *, retired_arc: F0ArcSlots | None = None,
) -> F0BaselineReceipt:
    """在 U1 根事务读取原 0008 目录及 ARC 物理槽。

    Args:
        connection: 当前 bootstrap 连接，持有原全局迁移锁。
        lock: 绑定同一连接、数据库和顶层事务的见证。
        retired_arc: 已通过可信 R 回执核验的全部 ARC 槽。

    Returns:
        供 B 前像和后像共用的规范目录字节及摘要。

    Raises:
        PlatformMigrationAdmissionError: 锁、角色、源文件、原目录或数据谱系漂移。
        DBAPIError: PostgreSQL 读取或锁定失败。

    初装要求无墓碑；再安装要求实际目录与已核退休槽一致。
    """
    assert_migration_lock(connection, lock)
    assert_migration_authority_roles_absent(connection)
    assert_f0_predecessor_lineage(connection)
    baseline = read_f0_baseline(connection, lock, retired_arc=retired_arc is not None)
    search_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    arc = read_f0_arc_slots(connection, lock)
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    if (retired_arc is None and arc.live() != arc.attributes) or (retired_arc is not None and arc != retired_arc):
        raise PlatformMigrationAdmissionError(_DRIFT)
    _assert_arc(connection, next(table for table in baseline.relations if table.name == _ARC), arc)
    assert_migration_authority_roles_absent(connection)
    assert_migration_lock(connection, lock)

    raw = canonical_json_bytes({**_baseline_fields(baseline, lock.database_oid), **arc.receipt_fields()})
    return F0BaselineReceipt(lock.database_oid, raw, sha256(raw).hexdigest(), baseline, arc, lock)
