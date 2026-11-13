"""核对原 0008 的 schema、表、列和默认授权。"""

from dataclasses import dataclass

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl_expected import _APP_TABLE_EXTRAS, _APP_UPDATE_COLUMNS

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_MAX_OID = 2**32 - 1
_OWNER_TABLE_PRIVILEGES = ("DELETE", "INSERT", "REFERENCES", "SELECT", "TRIGGER", "TRUNCATE", "UPDATE")
_OWNER_SCHEMA_PRIVILEGES = ("CREATE", "USAGE")
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"

TABLE_ACL_SQL = """
pg_catalog.jsonb_build_array(
    c.relacl IS NULL,
    COALESCE((
        SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
            g.grantor::bigint, g.grantee::bigint, g.privilege_type, g.is_grantable
        ))
        FROM pg_catalog.aclexplode(c.relacl) AS g
    ), '[]'::jsonb),
    COALESCE((
        SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
            a.attnum, a.attname::text,
            COALESCE((
                SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
                    g.grantor::bigint, g.grantee::bigint, g.privilege_type, g.is_grantable
                ))
                FROM pg_catalog.aclexplode(a.attacl) AS g
            ), '[]'::jsonb)
        ) ORDER BY a.attnum)
        FROM pg_catalog.pg_attribute AS a
        WHERE a.attrelid = c.oid AND a.attacl IS NOT NULL
    ), '[]'::jsonb)
)
"""

RUNTIME_ROLES_SQL = """
COALESCE((
        SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
            r.rolname::text, r.oid::bigint,
            NOT (r.rolsuper OR r.rolcanlogin OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication)
            AND r.rolinherit AND r.rolconnlimit = -1 AND r.rolvaliduntil IS NULL
            AND r.rolbypassrls = (r.rolname = 'dayu_platform_audit')
            AND r.rolconfig IS NULL
            AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_db_role_setting AS setting WHERE setting.setrole = r.oid),
            NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_auth_members AS m
                WHERE r.oid IN (m.roleid, m.member, m.grantor)
            )
        ) ORDER BY r.rolname COLLATE pg_catalog."C")
        FROM pg_catalog.pg_roles AS r
        WHERE r.rolname IN ('dayu_platform_app', 'dayu_platform_audit')
), '[]'::jsonb)
"""

SCHEMA_ACL_SQL = f"""
pg_catalog.jsonb_build_array(
    n.oid::bigint, n.nspowner::bigint, n.nspacl IS NULL,
    COALESCE((
        SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
            g.grantor::bigint, g.grantee::bigint, g.privilege_type, g.is_grantable
        ))
        FROM pg_catalog.aclexplode(n.nspacl) AS g
    ), '[]'::jsonb),
    NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_default_acl AS d
        WHERE d.defaclnamespace = n.oid
           OR (d.defaclnamespace = 0::oid AND d.defaclrole = bootstrap.oid)
    ),
    {RUNTIME_ROLES_SQL}
)
"""


@dataclass(frozen=True, slots=True)
class F0BaselineGrant:
    """实际授权的 grantor、grantee 和权限。"""

    grantor_oid: int
    grantee_oid: int
    privilege: str
    grantable: bool


@dataclass(frozen=True, slots=True)
class F0BaselineColumnACL:
    """原表中显式授予权限的列，保留实际列号。"""

    number: int
    name: str
    grants: tuple[F0BaselineGrant, ...]


@dataclass(frozen=True, slots=True)
class F0BaselineTableACL:
    """已校验的表授权和列授权。"""

    grants: tuple[F0BaselineGrant, ...]
    columns: tuple[F0BaselineColumnACL, ...]


@dataclass(frozen=True, slots=True)
class F0BaselineSchemaACL:
    """schema、owner、app 和 audit 角色及显式 schema 授权。"""

    oid: int
    owner_oid: int
    app_oid: int
    audit_oid: int
    grants: tuple[F0BaselineGrant, ...]


def _oid(value: JsonValue) -> int:
    """读取 value 的实际正 OID，类型或边界不符时拒绝。"""
    if type(value) is not int or not 0 < value <= _MAX_OID:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return value


def _grants(
    raw: JsonValue, owner: int, expected: tuple[tuple[int, str], ...],
) -> tuple[F0BaselineGrant, ...]:
    """核对 raw 的闭合授权集合和 owner grantor。返回实际有序授权，漂移时拒绝。"""
    if not isinstance(raw, list) or len(raw) != len(expected):
        raise PlatformMigrationAdmissionError(_DRIFT)
    actual: list[F0BaselineGrant] = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 4:
            raise PlatformMigrationAdmissionError(_DRIFT)
        grantor, grantee, privilege, grantable = row
        if _oid(grantor) != owner or type(privilege) is not str or grantable is not False:
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual.append(F0BaselineGrant(owner, _oid(grantee), privilege, False))
    if sorted((item.grantee_oid, item.privilege) for item in actual) != sorted(expected):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return tuple(sorted(actual, key=_grant_key))


def _grant_key(grant: F0BaselineGrant) -> tuple[int, str]:
    """返回 grant 的确定性排序键，无异常。"""
    return grant.grantee_oid, grant.privilege


def read_f0_baseline_schema_acl(raw: JsonValue, owner_oid: int) -> F0BaselineSchemaACL:
    """核对 raw 中的 schema、原 app/audit 角色与默认 ACL。

    Args:
        raw: 同一目录语句的 schema 及角色投影。
        owner_oid: 已核原表及 bootstrap 的所有者。

    Returns:
        角色 OID 与 schema 授权。

    Raises:
        PlatformMigrationAdmissionError: 原始角色、成员关系或授权漂移。
    """
    if not isinstance(raw, list) or len(raw) != 6:
        raise PlatformMigrationAdmissionError(_DRIFT)
    oid, owner, uses_default, grants, defaults_absent, roles = raw
    if _oid(owner) != owner_oid or uses_default is not False or defaults_absent is not True:
        raise PlatformMigrationAdmissionError(_DRIFT)
    app, audit = read_f0_baseline_runtime_roles(roles)
    if len({owner_oid, app, audit}) != 3:
        raise PlatformMigrationAdmissionError(_DRIFT)
    expected = tuple((owner_oid, privilege) for privilege in _OWNER_SCHEMA_PRIVILEGES) + (
        (app, "USAGE"), (audit, "USAGE"),
    )
    return F0BaselineSchemaACL(_oid(oid), owner_oid, app, audit, _grants(grants, owner_oid, expected))


def read_f0_baseline_runtime_roles(roles: JsonValue) -> tuple[int, int]:
    """核对未配置外部成员的原 app/audit 角色。返回两个实际 OID，漂移时拒绝。"""
    if not isinstance(roles, list) or len(roles) != 2:
        raise PlatformMigrationAdmissionError(_DRIFT)
    role_oids: list[int] = []
    for name, row in zip((_APP, _AUDIT), roles, strict=True):
        if not isinstance(row, list) or len(row) != 4:
            raise PlatformMigrationAdmissionError(_DRIFT)
        actual_name, role_oid, exact_attributes, no_memberships = row
        if actual_name != name or exact_attributes is not True or no_memberships is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        role_oids.append(_oid(role_oid))
    app, audit = role_oids
    if app == audit:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return app, audit


def read_f0_baseline_table_acl(
    table: str, raw: JsonValue, schema: F0BaselineSchemaACL, column_names: tuple[str, ...],
) -> F0BaselineTableACL:
    """核对原 table 的表、列授权与同一快照 schema 中的角色。

    Args:
        table: 已核关系名。
        raw: 原始表和列 ACL 投影。
        schema: 同一快照通过核验的角色身份。
        column_names: 已核原始物理列序。

    Returns:
        已核且排序的实际权限。

    Raises:
        PlatformMigrationAdmissionError: 多余、缺失或越权的 ACL。
    """
    if not isinstance(raw, list) or len(raw) != 3:
        raise PlatformMigrationAdmissionError(_DRIFT)
    uses_default, grants, column_grants = raw
    expected_columns = _APP_UPDATE_COLUMNS.get(table, ())
    if uses_default is not False or not isinstance(column_grants, list) or len(column_grants) != len(expected_columns):
        raise PlatformMigrationAdmissionError(_DRIFT)
    expected = (
        tuple((schema.owner_oid, privilege) for privilege in _OWNER_TABLE_PRIVILEGES)
        + tuple((schema.app_oid, privilege) for privilege in ("SELECT", "INSERT", *_APP_TABLE_EXTRAS.get(table, ())))
        + ((schema.audit_oid, "SELECT"),)
    )
    columns: list[F0BaselineColumnACL] = []
    for row in column_grants:
        if not isinstance(row, list) or len(row) != 3:
            raise PlatformMigrationAdmissionError(_DRIFT)
        number, name, privileges = row
        if (
            type(number) is not int or not 0 < number <= len(column_names)
            or type(name) is not str or name != column_names[number - 1]
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        columns.append(F0BaselineColumnACL(number, name, _grants(
            privileges, schema.owner_oid, ((schema.app_oid, "UPDATE"),),
        )))
    if sorted(column.name for column in columns) != sorted(expected_columns):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return F0BaselineTableACL(_grants(grants, schema.owner_oid, expected), tuple(columns))
