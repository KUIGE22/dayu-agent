"""F0 持久迁移回执载体的显式 bootstrap 与精确读回。"""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_catalog import (
    CarrierCatalog,
    read_authority_carrier_catalog,
)
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness,
    assert_migration_lock,
)

_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_RELATION = "public.dayu_migration_authority_receipts_v1"
_UINT64 = re.compile(r"[1-9][0-9]{0,19}")
_MAX_UINT64 = 2**64 - 1
_MARKER = "dayu.schema-authority/bootstrap-carrier/v1"
_F0_REVISION = "0010_agent_run_outcomes"
_F0_MARKER = "dayu.schema-authority/0010-created/v1"
_BRANCHES = (
    ("BOOTSTRAP_PROVISION", "CARRIER", "BOOTSTRAP_AUTHORITY_V1", _RELATION, _MARKER),
    ("BASELINE_CAPTURE", "BASELINE_0008", _F0_REVISION, "0008_candidate_intake", _F0_MARKER),
    ("OBJECT_CREATE", "FUNCTION_OWNER", _F0_REVISION, "dayu_platform_function_owner", _F0_MARKER),
    ("OBJECT_CREATE", "SYSTEM_EXECUTOR", _F0_REVISION, "dayu_platform_system_executor", _F0_MARKER),
    ("REVISION_INSTALL", "REVISION_0010", _F0_REVISION, _F0_REVISION, _F0_MARKER),
    ("REVISION_RETIRE", "REVISION_0010", _F0_REVISION, _F0_REVISION, _F0_MARKER),
)
_SQL_BRANCHES = ",\n            ".join(
    "(" + ", ".join(f"'{value}'" for value in branch) + ")" for branch in _BRANCHES
)
_DDL = f"""
CREATE TABLE {_RELATION} (
    receipt_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    prior_receipt_id uuid,
    receipt_kind text NOT NULL,
    cluster_system_identifier text NOT NULL,
    database_oid oid NOT NULL,
    creator_role_oid oid NOT NULL,
    database_name text NOT NULL,
    creator_role_name text NOT NULL,
    creator_backend_pid integer NOT NULL,
    creator_top_xid8 text NOT NULL,
    creator_revision text NOT NULL,
    marker text NOT NULL,
    object_kind text NOT NULL,
    object_oid oid NOT NULL,
    object_name text NOT NULL,
    before_catalog jsonb,
    after_catalog jsonb NOT NULL,
    recorded_at timestamp with time zone NOT NULL DEFAULT pg_catalog.transaction_timestamp(),
    CONSTRAINT pk_migration_authority_receipts PRIMARY KEY (receipt_id),
    CONSTRAINT uq_migration_authority_operation UNIQUE (operation_id, receipt_kind, object_kind, object_name),
    CONSTRAINT fk_migration_authority_prior FOREIGN KEY (prior_receipt_id)
        REFERENCES {_RELATION} (receipt_id) ON DELETE RESTRICT,
    CONSTRAINT ck_migration_authority_tuple CHECK (
        (receipt_kind COLLATE pg_catalog."C", object_kind COLLATE pg_catalog."C",
         creator_revision COLLATE pg_catalog."C", object_name COLLATE pg_catalog."C",
         marker COLLATE pg_catalog."C") IN (
            {_SQL_BRANCHES}
        )
    ),
    CONSTRAINT ck_migration_authority_oid CHECK (
        database_oid <> 0::oid AND creator_role_oid <> 0::oid AND object_oid <> 0::oid
        AND (object_kind NOT IN ('BASELINE_0008','REVISION_0010') OR object_oid = database_oid)
    ),
    CONSTRAINT ck_migration_authority_names CHECK (database_name <> '' AND creator_role_name <> ''),
    CONSTRAINT ck_migration_authority_pid CHECK (creator_backend_pid > 0),
    CONSTRAINT ck_migration_authority_numbers CHECK (
        cluster_system_identifier COLLATE pg_catalog."C" ~ '^[1-9][0-9]{{0,19}}$'
        AND creator_top_xid8 COLLATE pg_catalog."C" ~ '^[1-9][0-9]{{0,19}}$'
        AND (pg_catalog.length(cluster_system_identifier) < 20
             OR cluster_system_identifier COLLATE pg_catalog."C" <= '18446744073709551615')
        AND (pg_catalog.length(creator_top_xid8) < 20
             OR creator_top_xid8 COLLATE pg_catalog."C" <= '18446744073709551615')
    ),
    CONSTRAINT ck_migration_authority_prior_shape CHECK (
        (receipt_kind = 'BOOTSTRAP_PROVISION') = (prior_receipt_id IS NULL)
        AND prior_receipt_id IS DISTINCT FROM receipt_id
    ),
    CONSTRAINT ck_migration_authority_catalog_shape CHECK (
        pg_catalog.jsonb_typeof(after_catalog) = 'object'
        AND ((receipt_kind IN ('BOOTSTRAP_PROVISION', 'OBJECT_CREATE')) = (before_catalog IS NULL))
        AND (before_catalog IS NULL OR pg_catalog.jsonb_typeof(before_catalog) = 'object')
        AND (receipt_kind <> 'BASELINE_CAPTURE' OR before_catalog = after_catalog)
    )
)
"""
_DDL_SHA256 = sha256(_DDL.encode()).hexdigest()
_DATABASE_IDENTITY = """
SELECT sys.system_identifier::text, d.oid, d.datname::text, r.oid, r.rolname::text
FROM pg_catalog.pg_control_system() AS sys
JOIN pg_catalog.pg_database AS d ON d.datname = pg_catalog.current_database()
JOIN pg_catalog.pg_roles AS r ON r.rolname = current_user
WHERE r.rolsuper AND current_user = session_user
  AND pg_catalog.current_setting('server_version_num') = '160014'
  AND pg_catalog.current_setting('transaction_read_only') = 'off'
  AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
  AND pg_catalog.current_setting('session_replication_role') = 'origin'
"""
_PROVISION_PREFLIGHT = f"""
SELECT pg_catalog.to_regclass('{_RELATION}') IS NULL
   AND NOT EXISTS (
       SELECT 1 FROM pg_catalog.pg_roles
       WHERE rolname IN ('dayu_platform_function_owner', 'dayu_platform_system_executor')
   )
   AND NOT EXISTS (
       SELECT 1 FROM pg_catalog.pg_default_acl AS d
       CROSS JOIN LATERAL pg_catalog.aclexplode(d.defaclacl) AS g
       WHERE d.defaclrole = :owner_oid AND d.defaclobjtype = 'r'
         AND (d.defaclnamespace = 0 OR d.defaclnamespace = 'public'::regnamespace)
         AND g.grantee <> :owner_oid
   )
"""
_INSERT = f"""
INSERT INTO {_RELATION} (
    receipt_id, operation_id, receipt_kind, cluster_system_identifier, database_oid,
    creator_role_oid, database_name, creator_role_name, creator_backend_pid,
    creator_top_xid8, creator_revision, marker, object_kind, object_oid, object_name, after_catalog
) VALUES (
    :receipt_id, :operation_id, 'BOOTSTRAP_PROVISION', :system_identifier, :database_oid,
    :creator_role_oid, :database_name, :creator_role_name, :backend_pid, :top_xid8,
    'BOOTSTRAP_AUTHORITY_V1', '{_MARKER}', 'CARRIER', :relation_oid, '{_RELATION}', CAST(:catalog AS jsonb)
)
"""
_SELECT_PROVISION = f"""
SELECT receipt_id, operation_id, prior_receipt_id, receipt_kind, cluster_system_identifier,
       database_oid, creator_role_oid, database_name, creator_role_name, creator_backend_pid,
       creator_top_xid8, creator_revision, marker, object_kind, object_oid, object_name,
       before_catalog, after_catalog
FROM {_RELATION}
LIMIT 2
"""
_EXPECTED_COLUMNS = (
    ("receipt_id", 2950, True),
    ("operation_id", 2950, True),
    ("prior_receipt_id", 2950, False),
    ("receipt_kind", 25, True),
    ("cluster_system_identifier", 25, True),
    ("database_oid", 26, True),
    ("creator_role_oid", 26, True),
    ("database_name", 25, True),
    ("creator_role_name", 25, True),
    ("creator_backend_pid", 23, True),
    ("creator_top_xid8", 25, True),
    ("creator_revision", 25, True),
    ("marker", 25, True),
    ("object_kind", 25, True),
    ("object_oid", 26, True),
    ("object_name", 25, True),
    ("before_catalog", 3802, False),
    ("after_catalog", 3802, True),
    ("recorded_at", 1184, True),
)
_EXPECTED_CONSTRAINTS = {
    "pk_migration_authority_receipts": "p",
    "uq_migration_authority_operation": "u",
    "fk_migration_authority_prior": "f",
    "ck_migration_authority_tuple": "c",
    "ck_migration_authority_oid": "c",
    "ck_migration_authority_names": "c",
    "ck_migration_authority_pid": "c",
    "ck_migration_authority_numbers": "c",
    "ck_migration_authority_prior_shape": "c",
    "ck_migration_authority_catalog_shape": "c",
}
_EXPECTED_INDEXES = {
    ("pk_migration_authority_receipts", True),
    ("uq_migration_authority_operation", False),
}
# 固定 DDL 在 PG16.14、仅 pg_catalog 搜索路径下的定义顺序。
_EXPECTED_CONSTRAINT_DEFINITIONS_SHA = "47184c34a36adb182460419c9d256479a856da6bdbffdd779e8a0e7541b0c59c"
_EXPECTED_INDEX_DEFINITIONS_SHA = "738324456ef2e4740e87c4a85a4f2caf6a4042da869f5194fe50fbe8d3445bbb"
_SEARCH_PATH = "SELECT pg_catalog.current_setting('search_path')"
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")
_TABLE_PRIVILEGES = {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"}


@dataclass(frozen=True, slots=True)
class CarrierIdentity:
    """Bootstrap 提交回读与外部信任锚所需的非密身份。"""

    receipt_id: UUID
    operation_id: UUID
    cluster_system_identifier: str
    database_oid: int
    database_name: str
    creator_role_oid: int
    creator_role_name: str
    relation_oid: int
    rowtype_oid: int
    creator_backend_pid: int
    creator_top_xid8: str
    technical_ddl_sha256: str
    provision_catalog_sha256: str


def _database_identity(connection: Connection, lock: MigrationLockWitness) -> tuple[str, int, str, int, str]:
    """读取与锁见证匹配的 bootstrap 身份。

    Args:
        connection: 当前持锁迁移连接。
        lock: 当前事务的全局锁见证。

    Returns:
        集群、数据库 OID/名称及 bootstrap 角色 OID/名称。

    Raises:
        PlatformMigrationAdmissionError: 锁或身份不符。
        DBAPIError: PostgreSQL 读取失败。
    """

    assert_migration_lock(connection, lock)
    row = connection.exec_driver_sql(_DATABASE_IDENTITY).one_or_none()
    if row is None:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    system_id, database_oid, database_name, role_oid, role_name = row
    if (
        type(system_id) is not str or _UINT64.fullmatch(system_id) is None or int(system_id) > _MAX_UINT64
        or type(database_oid) is not int or database_oid != lock.database_oid
        or type(role_oid) is not int or not 0 < role_oid < 2**32
        or type(database_name) is not str or not database_name
        or type(role_name) is not str or not role_name
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return system_id, database_oid, database_name, role_oid, role_name


def _carrier_catalog(connection: Connection, role_oid: int) -> CarrierCatalog:
    """核对固定 PG16 技术结构和仅 bootstrap owner 权限。

    Args:
        connection: 当前持锁迁移连接。
        role_oid: 已准入的 bootstrap OID。

    Returns:
        闭合的技术目录记录。

    Raises:
        PlatformMigrationAdmissionError: 任一物理或权限差异。
        DBAPIError: PostgreSQL 读取失败。
    """

    search_path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog"})
    try:
        catalog = read_authority_carrier_catalog(connection)
    except PlatformMigrationAdmissionError:
        connection.execute(_SET_SEARCH_PATH, {"path": search_path})
        raise
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    columns = catalog["columns"]
    constraints = catalog["constraints"]
    indexes = catalog["indexes"]
    acl = catalog["effective_table_acl"]
    constraint_definitions = [(c["name"], c["definition"]) for c in constraints]
    index_definitions = [(i["name"], i["definition"]) for i in indexes]
    if (
        catalog["owner_oid"] != role_oid or catalog["rls_enabled"] or catalog["rls_forced"]
        or catalog["triggers"] or catalog["policies"] or catalog["effective_column_acl"]
        or any(c["acl_raw"] is not None or c["typmod"] != -1 for c in columns)
        or tuple((c["name"], c["type_oid"], c["not_null"]) for c in columns) != _EXPECTED_COLUMNS
        or [c["attnum"] for c in columns] != list(range(1, 20))
        or [c["default_sql"] for c in columns] != [None] * 18 + ["transaction_timestamp()"]
        or len(constraints) != len(_EXPECTED_CONSTRAINTS)
        or {c["name"]: c["kind"] for c in constraints} != _EXPECTED_CONSTRAINTS
        or sha256(json.dumps(constraint_definitions, separators=(",", ":")).encode()).hexdigest()
           != _EXPECTED_CONSTRAINT_DEFINITIONS_SHA
        or any(not c["validated"] or c["deferrable"] or c["deferred"] for c in constraints)
        or {
            (c["name"], c["referenced_relation_oid"], c["backing_index_name"])
            for c in constraints if c["kind"] != "c"
        } != {
            ("pk_migration_authority_receipts", 0, "pk_migration_authority_receipts"),
            ("uq_migration_authority_operation", 0, "uq_migration_authority_operation"),
            ("fk_migration_authority_prior", catalog["relation_oid"], "pk_migration_authority_receipts"),
        }
        or len(indexes) != len(_EXPECTED_INDEXES)
        or {(i["name"], i["primary"]) for i in indexes} != _EXPECTED_INDEXES
        or sha256(json.dumps(index_definitions, separators=(",", ":")).encode()).hexdigest()
           != _EXPECTED_INDEX_DEFINITIONS_SHA
        or any(not (i["unique"] and i["valid"] and i["ready"] and i["live"])
               or i["nulls_not_distinct"] for i in indexes)
        or len(acl) != len(_TABLE_PRIVILEGES)
        or {g["privilege"] for g in acl} != _TABLE_PRIVILEGES
        or any(g["grantor_oid"] != role_oid or g["grantee_oid"] != role_oid or g["grantable"] for g in acl)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return catalog


def provision_migration_authority_carrier(
    connection: Connection, lock: MigrationLockWitness,
) -> CarrierIdentity:
    """独立控制面在当前事务创建 carrier 和首条持久回执。

    Args:
        connection: 同一真实 bootstrap 根事务。
        lock: 已取得的 P10A 排他事务锁。

    Returns:
        当前事务已读回的身份。调用方须确认提交后才能发布外部信任锚。

    Raises:
        PlatformMigrationAdmissionError: 身份、预留名称或默认 ACL 不符。
        DBAPIError: PostgreSQL 操作失败，调用方负责根事务终态。
    """

    system_id, database_oid, database_name, role_oid, role_name = _database_identity(connection, lock)
    if connection.execute(text(_PROVISION_PREFLIGHT), {"owner_oid": role_oid}).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    search_path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog"})
    connection.exec_driver_sql(_DDL)
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    catalog = _carrier_catalog(connection, role_oid)
    catalog_bytes = json.dumps(catalog, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    identity = CarrierIdentity(
        uuid4(), uuid4(), system_id, database_oid, database_name, role_oid, role_name,
        catalog["relation_oid"], catalog["rowtype_oid"], lock.backend_pid, lock.top_xid8,
        _DDL_SHA256, sha256(catalog_bytes).hexdigest(),
    )
    connection.execute(text(_INSERT), {
        "receipt_id": identity.receipt_id, "operation_id": identity.operation_id,
        "system_identifier": system_id, "database_oid": database_oid, "database_name": database_name,
        "creator_role_oid": role_oid, "creator_role_name": role_name, "backend_pid": lock.backend_pid,
        "top_xid8": lock.top_xid8, "relation_oid": identity.relation_oid,
        "catalog": catalog_bytes.decode("ascii"),
    })
    read_migration_authority_carrier(connection, lock, identity)
    return identity


def read_migration_authority_carrier(
    connection: Connection, lock: MigrationLockWitness, expected: CarrierIdentity,
) -> None:
    """以已绑定身份验证 bootstrap carrier 和唯一初始回执。

    Args:
        connection: 当前 bootstrap 根事务。
        lock: 当前事务锁见证。
        expected: 调用方持有的 provision 可信身份。

    Returns:
        无。成功表示当前库的 bootstrap 前沿吻合。

    Raises:
        PlatformMigrationAdmissionError: 实际目录或回执不符。
        DBAPIError: PostgreSQL 读取失败。
    """
    catalog_bytes = _read_locked_authority_catalog(connection, lock, expected)
    rows = connection.exec_driver_sql(_SELECT_PROVISION).fetchmany(2)
    if len(rows) != 1 or tuple(rows[0][:-1]) != (
        expected.receipt_id, expected.operation_id, None, "BOOTSTRAP_PROVISION",
        expected.cluster_system_identifier, expected.database_oid, expected.creator_role_oid,
        expected.database_name, expected.creator_role_name, expected.creator_backend_pid,
        expected.creator_top_xid8, "BOOTSTRAP_AUTHORITY_V1", _MARKER, "CARRIER",
        expected.relation_oid, _RELATION, None,
    ) or json.dumps(rows[0][-1], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode() != catalog_bytes:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)


def _read_locked_authority_catalog(
    connection: Connection, lock: MigrationLockWitness, expected: CarrierIdentity,
) -> bytes:
    """验证锚绑定的实际技术目录并保留回执表锁。

    Args:
        connection: 当前 bootstrap 根事务。
        lock: 当前事务锁见证。
        expected: 已绑定的外部 provision 可信身份。

    Returns:
        实际技术目录的规范字节。

    Raises:
        PlatformMigrationAdmissionError: 实际目录或锚身份不符。
        DBAPIError: PostgreSQL 读取或锁定失败。
    """

    database = _database_identity(connection, lock)
    if database != (
        expected.cluster_system_identifier, expected.database_oid, expected.database_name,
        expected.creator_role_oid, expected.creator_role_name,
    ) or expected.technical_ddl_sha256 != _DDL_SHA256:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    relation_oid = connection.exec_driver_sql(f"""
        SELECT c.oid FROM pg_catalog.pg_class AS c
        WHERE c.oid = pg_catalog.to_regclass('{_RELATION}')
          AND c.relkind = 'r' AND c.relpersistence = 'p' AND NOT c.relispartition
    """).scalar_one_or_none()
    if relation_oid != expected.relation_oid:
        raise PlatformMigrationAdmissionError(_CONFLICT)

    # 目录与回执分语句读取，外层事务内阻止并发写入与结构变更。
    connection.exec_driver_sql(f"LOCK TABLE ONLY {_RELATION} IN SHARE ROW EXCLUSIVE MODE")
    catalog = _carrier_catalog(connection, expected.creator_role_oid)
    catalog_bytes = json.dumps(catalog, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    if (
        (catalog["relation_oid"], catalog["rowtype_oid"]) != (expected.relation_oid, expected.rowtype_oid)
        or sha256(catalog_bytes).hexdigest() != expected.provision_catalog_sha256
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return catalog_bytes
