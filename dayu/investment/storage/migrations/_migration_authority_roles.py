"""读取 F0 函数 owner 与系统 executor 的非密角色来源目录。"""

from typing import Literal, TypeAlias, TypedDict

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_extension_scope import is_declared_f0_role_dependency

_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_MARKER = "dayu.schema-authority/0010-created/v1"
_UINT32_MAX = 2**32 - 1
_INT32_MAX = 2**31 - 1
_INT32_MIN = -(2**31)
_ROLE_NAMES = ("dayu_platform_function_owner", "dayu_platform_system_executor")
_ROLES_ABSENT = text("""
SELECT NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles
    WHERE rolname IN (:function_owner, :system_executor)
)
""")


def assert_migration_authority_roles_absent(connection: Connection) -> None:
    """要求 connection 所在集群尚无两种保留角色。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 至少一个保留名称已存在。
        DBAPIError: PostgreSQL 读取失败。
    """
    if connection.execute(_ROLES_ABSENT, dict(zip(
        ("function_owner", "system_executor"), _ROLE_NAMES, strict=True,
    ))).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
_PgCatalogValue: TypeAlias = str | int | bool | list[int] | None


class RoleMembership(TypedDict):
    """角色成员关系的固定目录结构。准入角色的此集合须为空。"""

    role_oid: int
    member_oid: int
    grantor_oid: int
    admin_option: bool
    inherit_option: bool
    set_option: bool


class LocalRoleDependency(TypedDict):
    """本库依赖对象的结构化标识。"""

    kind: Literal["relation", "column", "schema", "routine", "policy", "default_acl"]
    schema_name: str | None
    object_name: str
    parent_relation_oid: int | None
    parent_relation_name: str | None
    argument_type_oids: list[int] | None


class SharedRoleDependency(TypedDict):
    """共享依赖的原始目录身份及可安全解析的本库对象标识。"""

    database_oid: int
    class_oid: int
    object_oid: int
    object_subid: int
    referenced_class_oid: int
    referenced_object_oid: int
    dependency_type: str
    local_identity: LocalRoleDependency | None


class RoleCatalog(TypedDict):
    """供角色回执比较的闭合 PostgreSQL 角色目录。"""

    role_oid: int
    role_name: str
    can_login: bool
    inherits: bool
    superuser: bool
    can_create_database: bool
    can_create_role: bool
    replication: bool
    bypass_rls: bool
    connection_limit: int
    valid_until_is_null: bool
    role_config_is_null: bool
    marker: str
    memberships: list[RoleMembership]
    shared_dependencies: list[SharedRoleDependency]


# 以同一语句读取两种角色和全库共享依赖。配置、COMMENT 及成员关系只检查布尔条件。
# PostgreSQL 16 的 pg_roles.rolconfig 仅覆盖全局角色设置，另核数据库特定行缺席。
_ROLE_CATALOG = text("""
WITH current_db AS (
    SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()
), targets AS (
    SELECT r.oid, r.rolname, r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb,
           r.rolcreaterole, r.rolreplication, r.rolbypassrls, r.rolconnlimit,
           r.rolvaliduntil IS NULL AS valid_until_is_null, r.rolconfig IS NULL AS role_config_is_null,
           NOT EXISTS (SELECT 1 FROM pg_catalog.pg_db_role_setting AS s
                       WHERE s.setrole=r.oid AND s.setdatabase<>0::oid) AS db_settings_absent,
           pg_catalog.shobj_description(r.oid, 'pg_authid') COLLATE pg_catalog."C" = :marker AS exact_marker,
           NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members AS m
                       WHERE m.roleid=r.oid OR m.member=r.oid OR m.grantor=r.oid) AS membership_absent
    FROM pg_catalog.pg_roles AS r
    WHERE r.rolname IN ('dayu_platform_function_owner', 'dayu_platform_system_executor')
)
SELECT r.oid, r.rolname::text, r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb,
       r.rolcreaterole, r.rolreplication, r.rolbypassrls, r.rolconnlimit,
       r.valid_until_is_null, r.role_config_is_null, r.db_settings_absent, r.exact_marker, r.membership_absent,
       d.dbid, d.classid, d.objid, d.objsubid, d.refclassid, d.refobjid, d.deptype::text,
       CASE WHEN c.oid IS NOT NULL AND d.objsubid=0 THEN 'relation'
            WHEN a.attnum IS NOT NULL THEN 'column'
            WHEN ns.oid IS NOT NULL THEN 'schema'
            WHEN p.oid IS NOT NULL THEN 'routine'
            WHEN policy.oid IS NOT NULL AND parent.oid IS NOT NULL THEN 'policy'
            WHEN defacl.oid IS NOT NULL THEN 'default_acl' END,
       COALESCE(cns.nspname::text, ns.nspname::text, pns.nspname::text, parentns.nspname::text, dns.nspname::text),
       COALESCE(a.attname::text, c.relname::text, ns.nspname::text,
                p.proname::text, policy.polname::text, defacl.defaclobjtype::text),
       CASE WHEN a.attnum IS NOT NULL THEN c.oid ELSE parent.oid END,
       CASE WHEN a.attnum IS NOT NULL THEN c.relname::text ELSE parent.relname::text END,
       p.proargtypes::oid[]
FROM targets AS r CROSS JOIN current_db AS db
LEFT JOIN pg_catalog.pg_shdepend AS d
  ON d.refclassid='pg_catalog.pg_authid'::regclass AND d.refobjid=r.oid
LEFT JOIN pg_catalog.pg_class AS c
  ON d.dbid=db.oid AND d.classid='pg_catalog.pg_class'::regclass AND c.oid=d.objid
LEFT JOIN pg_catalog.pg_namespace AS cns ON cns.oid=c.relnamespace
LEFT JOIN pg_catalog.pg_attribute AS a
  ON a.attrelid=c.oid AND a.attnum=d.objsubid AND NOT a.attisdropped
LEFT JOIN pg_catalog.pg_namespace AS ns
  ON d.dbid=db.oid AND d.classid='pg_catalog.pg_namespace'::regclass AND ns.oid=d.objid AND d.objsubid=0
LEFT JOIN pg_catalog.pg_proc AS p
  ON d.dbid=db.oid AND d.classid='pg_catalog.pg_proc'::regclass AND p.oid=d.objid AND d.objsubid=0
LEFT JOIN pg_catalog.pg_namespace AS pns ON pns.oid=p.pronamespace
LEFT JOIN pg_catalog.pg_policy AS policy
  ON d.dbid=db.oid AND d.classid='pg_catalog.pg_policy'::regclass AND policy.oid=d.objid AND d.objsubid=0
LEFT JOIN pg_catalog.pg_class AS parent ON parent.oid=policy.polrelid
LEFT JOIN pg_catalog.pg_namespace AS parentns ON parentns.oid=parent.relnamespace
LEFT JOIN pg_catalog.pg_default_acl AS defacl
  ON d.dbid=db.oid AND d.classid='pg_catalog.pg_default_acl'::regclass AND defacl.oid=d.objid AND d.objsubid=0
LEFT JOIN pg_catalog.pg_namespace AS dns ON dns.oid=defacl.defaclnamespace
ORDER BY r.rolname COLLATE pg_catalog."C", d.dbid, d.classid, d.objid, d.objsubid, d.refclassid, d.refobjid,
         d.deptype::text COLLATE pg_catalog."C"
""")


def _oid(value: _PgCatalogValue, *, zero_allowed: bool = False) -> int:
    """读取 PostgreSQL 原生 OID。

    Args:
        value: 目录标量。
        zero_allowed: 该字段是否允许零哨兵。

    Returns:
        有界的实际 OID。

    Raises:
        PlatformMigrationAdmissionError: 类型或范围不符。
    """
    if type(value) is not int or not (0 if zero_allowed else 1) <= value <= _UINT32_MAX:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _name(value: _PgCatalogValue) -> str:
    """读取非空目录标识。

    Args:
        value: 目录标量。

    Returns:
        原生目录标识字符串。

    Raises:
        PlatformMigrationAdmissionError: 标识类型、长度或内容不符。
    """
    if type(value) is not str or not value or "\x00" in value:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _local_identity(fields: tuple[_PgCatalogValue, ...]) -> LocalRoleDependency | None:
    """只解析本库的已知目录对象。未知对象保留原始共享依赖身份。

    Args:
        fields: 有序目录身份列。

    Returns:
        结构化本库对象，未知或非本库时为空。

    Raises:
        PlatformMigrationAdmissionError: 已知对象字段组合不符。
    """
    kind, schema, name, parent_oid, parent_name, arguments = fields
    if kind is None:
        return None
    if kind not in ("relation", "column", "schema", "routine", "policy", "default_acl"):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if (kind in ("column", "policy")) != (parent_oid is not None and parent_name is not None):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if (kind == "routine") != (arguments is not None):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    argument_type_oids: list[int] | None = None
    if arguments is not None:
        if not isinstance(arguments, list):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        argument_type_oids = [_oid(value) for value in arguments]
    if kind != "default_acl" and schema is None:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return {
        "kind": kind,
        "schema_name": _name(schema) if schema is not None else None,
        "object_name": _name(name),
        "parent_relation_oid": _oid(parent_oid) if parent_oid is not None else None,
        "parent_relation_name": _name(parent_name) if parent_name is not None else None,
        "argument_type_oids": argument_type_oids,
    }


def _shared_dependency(fields: tuple[_PgCatalogValue, ...], role_oid: int) -> SharedRoleDependency | None:
    """解码角色所引用的全库依赖，保留未知目录种类供调用方拒绝。

    Args:
        fields: 有序共享依赖及本库身份列。
        role_oid: 当前目录行绑定的角色。

    Returns:
        实际共享依赖，外连接为空时返回空。

    Raises:
        PlatformMigrationAdmissionError: 依赖目录身份或字段类型不符。
    """
    database_oid, class_oid, object_oid, subid, refclass, refobject, kind, *local = fields
    if database_oid is None:
        if any(value is not None for value in fields):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        return None
    if type(subid) is not int or not _INT32_MIN <= subid <= _INT32_MAX:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    ref_object_oid = _oid(refobject)
    dependency_type = _name(kind)
    if ref_object_oid != role_oid or len(dependency_type) != 1:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return {
        "database_oid": _oid(database_oid, zero_allowed=True),
        "class_oid": _oid(class_oid),
        "object_oid": _oid(object_oid),
        "object_subid": subid,
        "referenced_class_oid": _oid(refclass),
        "referenced_object_oid": ref_object_oid,
        "dependency_type": dependency_type,
        "local_identity": _local_identity(tuple(local)),
    }


def read_migration_authority_roles(connection: Connection) -> tuple[RoleCatalog, RoleCatalog]:
    """读取满足 F0 原角色属性的两个角色，按 function owner、executor 顺序返回。

    Args:
        connection: 已取得全局迁移锁的原 PostgreSQL 根事务连接。

    Returns:
        两个实际角色的目录快照，含全库依赖和已知本库对象标识。

    Raises:
        PlatformMigrationAdmissionError: 角色缺失、属性、标记或成员关系不符。
        DBAPIError: PostgreSQL 读取失败。调用方负责迁移事务终态。
    """
    roles: dict[str, RoleCatalog] = {}
    rows = connection.execute(_ROLE_CATALOG, {"marker": _MARKER})
    for row in rows:
        values: tuple[_PgCatalogValue, ...] = tuple(row)
        role_oid = _oid(values[0])
        role_name = _name(values[1])
        if (
            role_name not in _ROLE_NAMES or any(flag is not False for flag in values[2:9])
            or type(values[9]) is not int or values[9] != -1 or any(flag is not True for flag in values[10:15])
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        existing = roles.get(role_name)
        if existing is None:
            catalog: RoleCatalog = {
                "role_oid": role_oid, "role_name": role_name, "can_login": False, "inherits": False,
                "superuser": False, "can_create_database": False, "can_create_role": False,
                "replication": False, "bypass_rls": False, "connection_limit": -1,
                "valid_until_is_null": True, "role_config_is_null": True, "marker": _MARKER,
                "memberships": [], "shared_dependencies": [],
            }
            roles[role_name] = catalog
        else:
            catalog = existing
            if catalog["role_oid"] != role_oid:
                raise PlatformMigrationAdmissionError(_CONFLICT)
        dependency = _shared_dependency(values[15:], role_oid)
        if dependency is not None and not is_declared_f0_role_dependency(
            connection, dependency["database_oid"], dependency["class_oid"],
            dependency["object_oid"], dependency["object_subid"],
        ):
            catalog["shared_dependencies"].append(dependency)
    function_owner, executor = (roles.get(name) for name in _ROLE_NAMES)
    if function_owner is None or executor is None or function_owner["role_oid"] == executor["role_oid"]:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return function_owner, executor
