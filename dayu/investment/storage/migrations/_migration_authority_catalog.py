"""读取迁移回执载体的闭合目录投影，供固定 oracle 和持久回执分别核对。"""

from collections.abc import Sequence
from typing import TypeAlias, TypedDict

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError

_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_UINT32_MAX = 2**32 - 1
_CatalogScalar: TypeAlias = str | int | bool | None
_CatalogValue: TypeAlias = _CatalogScalar | Sequence[_CatalogScalar]


class CarrierColumn(TypedDict):
    """载体的实际列定义及原始 ACL。"""

    name: str
    type_oid: int
    typmod: int
    attnum: int
    not_null: bool
    default_sql: str | None
    acl_raw: list[str] | None


class CarrierConstraint(TypedDict):
    """载体约束的固定目录字段。"""

    name: str
    kind: str
    definition: str
    validated: bool
    deferrable: bool
    deferred: bool
    referenced_relation_oid: int
    backing_index_name: str | None


class CarrierIndex(TypedDict):
    """载体索引的定义及状态。"""

    name: str
    definition: str
    primary: bool
    unique: bool
    valid: bool
    ready: bool
    live: bool
    nulls_not_distinct: bool


class CarrierGrant(TypedDict):
    """有效对象授权，PUBLIC 的 grantee OID 为零。"""

    grantor_oid: int
    grantee_oid: int
    privilege: str
    grantable: bool


class CarrierColumnGrant(CarrierGrant):
    """列级 ACL 的有效条目。"""

    attnum: int


class CarrierTrigger(TypedDict):
    """自引用外键的内部实现之外的触发器。"""

    name: str
    definition: str
    enabled: str


class CarrierPolicy(TypedDict):
    """载体策略的目录条目。"""

    name: str
    command: str
    permissive: bool
    role_oids: list[int]
    using_sql: str | None
    check_sql: str | None


class CarrierCatalog(TypedDict):
    """用于回执的载体目录快照，包含真实 OID 和 ACL 原值。"""

    relation_oid: int
    rowtype_oid: int
    owner_oid: int
    columns: list[CarrierColumn]
    constraints: list[CarrierConstraint]
    indexes: list[CarrierIndex]
    triggers: list[CarrierTrigger]
    policies: list[CarrierPolicy]
    table_acl_raw: list[str] | None
    effective_table_acl: list[CarrierGrant]
    effective_column_acl: list[CarrierColumnGrant]
    rls_enabled: bool
    rls_forced: bool


_RELATION = text("""
SELECT c.oid, c.reltype, c.relowner, c.relrowsecurity, c.relforcerowsecurity,
       CASE WHEN c.relacl IS NULL THEN NULL ELSE ARRAY(
           SELECT item::text FROM pg_catalog.unnest(c.relacl) WITH ORDINALITY AS a(item, ordinal)
           ORDER BY ordinal
       ) END,
       c.relkind = 'r' AND c.relpersistence = 'p' AND am.amname = 'heap'
       AND c.reloptions IS NULL AND c.relreplident = 'd'
       AND NOT (c.relispartition OR c.relhassubclass OR c.relhasrules)
       AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_inherits AS i
                       WHERE i.inhrelid=c.oid OR i.inhparent=c.oid)
       AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint AS k
                       WHERE k.contype='f' AND k.confrelid=c.oid AND k.conrelid<>c.oid)
       AND ARRAY(
           SELECT CASE WHEN pn.nspname='pg_catalog' AND t.tgenabled='O'
                       AND NOT (t.tgdeferrable OR t.tginitdeferred)
                       AND k.conname='fk_migration_authority_prior' AND k.contype='f'
                       AND k.conrelid=c.oid AND k.confrelid=c.oid
                       AND t.tgconstrrelid=c.oid AND t.tgconstrindid=k.conindid
                       THEN p.proname::text || ':' || t.tgtype::text END
           FROM pg_catalog.pg_trigger AS t
           JOIN pg_catalog.pg_proc AS p ON p.oid=t.tgfoid
           JOIN pg_catalog.pg_namespace AS pn ON pn.oid=p.pronamespace
           LEFT JOIN pg_catalog.pg_constraint AS k ON k.oid=t.tgconstraint
           WHERE t.tgrelid=c.oid AND t.tgisinternal
           ORDER BY p.proname COLLATE pg_catalog."C"
       ) = ARRAY['RI_FKey_check_ins:5', 'RI_FKey_check_upd:17',
                 'RI_FKey_noaction_upd:17', 'RI_FKey_restrict_del:9']
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
LEFT JOIN pg_catalog.pg_am AS am ON am.oid=c.relam
WHERE n.nspname='public' AND c.relname='dayu_migration_authority_receipts_v1'
""")
_COLUMNS = text("""
SELECT a.attname::text, a.atttypid, a.atttypmod, a.attnum, a.attnotnull,
       pg_catalog.pg_get_expr(d.adbin, d.adrelid),
       CASE WHEN a.attacl IS NULL THEN NULL ELSE ARRAY(
           SELECT item::text FROM pg_catalog.unnest(a.attacl) WITH ORDINALITY AS x(item, ordinal)
           ORDER BY ordinal
       ) END,
       NOT a.attisdropped AND a.attidentity='' AND a.attgenerated='' AND NOT a.atthasmissing
       AND a.attislocal AND a.attinhcount=0 AND a.attcollation=t.typcollation
FROM pg_catalog.pg_attribute AS a
LEFT JOIN pg_catalog.pg_type AS t ON t.oid=a.atttypid
LEFT JOIN pg_catalog.pg_attrdef AS d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
WHERE a.attrelid=CAST(:relation_oid AS oid) AND a.attnum>0
ORDER BY a.attnum
""")
_CONSTRAINTS = text("""
SELECT c.conname::text, c.contype::text, pg_catalog.pg_get_constraintdef(c.oid),
       c.convalidated, c.condeferrable, c.condeferred, c.confrelid, i.relname::text
FROM pg_catalog.pg_constraint AS c
LEFT JOIN pg_catalog.pg_class AS i ON i.oid=c.conindid
WHERE c.conrelid=CAST(:relation_oid AS oid)
ORDER BY c.conname COLLATE pg_catalog."C"
""")
_INDEXES = text("""
SELECT c.relname::text, pg_catalog.pg_get_indexdef(i.indexrelid),
       i.indisprimary, i.indisunique, i.indisvalid, i.indisready, i.indislive, i.indnullsnotdistinct
FROM pg_catalog.pg_index AS i
JOIN pg_catalog.pg_class AS c ON c.oid=i.indexrelid
WHERE i.indrelid=CAST(:relation_oid AS oid)
ORDER BY c.relname COLLATE pg_catalog."C"
""")
_TRIGGERS = text("""
SELECT t.tgname::text, pg_catalog.pg_get_triggerdef(t.oid), t.tgenabled::text
FROM pg_catalog.pg_trigger AS t
WHERE t.tgrelid=CAST(:relation_oid AS oid) AND NOT t.tgisinternal
ORDER BY t.tgname COLLATE pg_catalog."C"
""")
_POLICIES = text("""
SELECT p.polname::text, p.polcmd::text, p.polpermissive, p.polroles,
       pg_catalog.pg_get_expr(p.polqual, p.polrelid), pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid)
FROM pg_catalog.pg_policy AS p
WHERE p.polrelid=CAST(:relation_oid AS oid)
ORDER BY p.polname COLLATE pg_catalog."C"
""")
_TABLE_GRANTS = text("""
SELECT g.grantor, g.grantee, g.privilege_type, g.is_grantable
FROM pg_catalog.pg_class AS c
CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(c.relacl, pg_catalog.acldefault('r', c.relowner))) AS g
WHERE c.oid=CAST(:relation_oid AS oid)
ORDER BY g.grantor, g.grantee, g.privilege_type COLLATE pg_catalog."C", g.is_grantable
""")
_COLUMN_GRANTS = text("""
SELECT a.attnum, g.grantor, g.grantee, g.privilege_type, g.is_grantable
FROM pg_catalog.pg_attribute AS a
CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) AS g
WHERE a.attrelid=CAST(:relation_oid AS oid) AND a.attnum>0 AND NOT a.attisdropped
ORDER BY a.attnum, g.grantor, g.grantee, g.privilege_type COLLATE pg_catalog."C", g.is_grantable
""")


def _integer(value: _CatalogValue) -> int:
    """读取原生整数目录值。"""
    if type(value) is not int:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _oid(value: _CatalogValue, *, zero_allowed: bool = False) -> int:
    """读取有界 PostgreSQL OID，按字段处理零哨兵。"""
    result = _integer(value)
    if not (0 if zero_allowed else 1) <= result <= _UINT32_MAX:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return result


def _bool(value: _CatalogValue) -> bool:
    """读取原生布尔目录值。"""
    if type(value) is not bool:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _str(value: _CatalogValue) -> str:
    """读取原生文本目录值。"""
    if type(value) is not str:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _optional_str(value: _CatalogValue) -> str | None:
    """保留 SQL NULL 与实际文本之间的区别。"""
    return None if value is None else _str(value)


def _raw_acl(value: _CatalogValue) -> list[str] | None:
    """保留原 ACL 数组顺序及 NULL，与有效授权分开记录。"""
    if value is None:
        return None
    if not isinstance(value, list):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    items: Sequence[_CatalogScalar] = value
    return [_str(item) for item in items]


def _role_oids(value: _CatalogValue) -> list[int]:
    """读取策略的角色 OID 数组，保留 PUBLIC 的零值。"""
    if not isinstance(value, list):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    items: Sequence[_CatalogScalar] = value
    return [_oid(item, zero_allowed=True) for item in items]


def read_authority_carrier_catalog(connection: Connection) -> CarrierCatalog:
    """在调用方已准入的迁移连接上，读取载体的有序目录和权限。

    Args:
        connection: 持全局迁移锁，且已固定 deparse search_path 的根事务连接。

    Returns:
        用于与固定目录和原始回执独立比较的闭合快照。

    Raises:
        PlatformMigrationAdmissionError: 载体种类或目录字段不能作为该快照读取。
        DBAPIError: 读取失败时传播。调用方负责事务终态。
    """
    relations = connection.execute(_RELATION).fetchmany(2)
    if len(relations) != 1 or relations[0][6] is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    relation = relations[0]
    relation_oid = _oid(relation[0])
    params = {"relation_oid": relation_oid}

    columns: list[CarrierColumn] = []
    for name, type_oid, typmod, attnum, not_null, default_sql, acl, admissible in connection.execute(_COLUMNS, params):
        if admissible is not True:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        columns.append({
            "name": _str(name), "type_oid": _oid(type_oid), "typmod": _integer(typmod),
            "attnum": _integer(attnum), "not_null": _bool(not_null), "default_sql": _optional_str(default_sql),
            "acl_raw": _raw_acl(acl),
        })
    constraints: list[CarrierConstraint] = [
        {
            "name": _str(name), "kind": _str(kind), "definition": _str(definition), "validated": _bool(validated),
            "deferrable": _bool(deferrable), "deferred": _bool(deferred),
            "referenced_relation_oid": _oid(referenced, zero_allowed=True),
            "backing_index_name": _optional_str(backing_index),
        }
        for name, kind, definition, validated, deferrable, deferred, referenced, backing_index
        in connection.execute(_CONSTRAINTS, params)
    ]
    indexes: list[CarrierIndex] = [
        {
            "name": _str(name), "definition": _str(definition), "primary": _bool(primary), "unique": _bool(unique),
            "valid": _bool(valid), "ready": _bool(ready), "live": _bool(live),
            "nulls_not_distinct": _bool(nulls_not_distinct),
        }
        for name, definition, primary, unique, valid, ready, live, nulls_not_distinct
        in connection.execute(_INDEXES, params)
    ]
    triggers: list[CarrierTrigger] = [
        {"name": _str(name), "definition": _str(definition), "enabled": _str(enabled)}
        for name, definition, enabled in connection.execute(_TRIGGERS, params)
    ]
    policies: list[CarrierPolicy] = [
        {
            "name": _str(name), "command": _str(command), "permissive": _bool(permissive),
            "role_oids": _role_oids(role_oids), "using_sql": _optional_str(using_sql),
            "check_sql": _optional_str(check_sql),
        }
        for name, command, permissive, role_oids, using_sql, check_sql in connection.execute(_POLICIES, params)
    ]
    table_grants: list[CarrierGrant] = [
        {
            "grantor_oid": _oid(grantor), "grantee_oid": _oid(grantee, zero_allowed=True),
            "privilege": _str(privilege), "grantable": _bool(grantable),
        }
        for grantor, grantee, privilege, grantable in connection.execute(_TABLE_GRANTS, params)
    ]
    column_grants: list[CarrierColumnGrant] = [
        {
            "attnum": _integer(attnum), "grantor_oid": _oid(grantor),
            "grantee_oid": _oid(grantee, zero_allowed=True), "privilege": _str(privilege),
            "grantable": _bool(grantable),
        }
        for attnum, grantor, grantee, privilege, grantable in connection.execute(_COLUMN_GRANTS, params)
    ]
    return {
        "relation_oid": relation_oid,
        "rowtype_oid": _oid(relation[1]),
        "owner_oid": _oid(relation[2]),
        "columns": columns,
        "constraints": constraints,
        "indexes": indexes,
        "triggers": triggers,
        "policies": policies,
        "table_acl_raw": _raw_acl(relation[5]),
        "effective_table_acl": table_grants,
        "effective_column_acl": column_grants,
        "rls_enabled": _bool(relation[3]),
        "rls_forced": _bool(relation[4]),
    }
