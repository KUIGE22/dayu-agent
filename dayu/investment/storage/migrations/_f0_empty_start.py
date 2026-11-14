"""核对锚定 P 的空库状态及原八份迁移完成后的 0008 边界。"""

from json import loads

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt, capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_migration_preimage import _COLUMNS, validate_f0_migration_preimage
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_EMPTY = "EMPTY"
_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"
_EMPTY_PREIMAGE = validate_f0_migration_preimage({table: [] for table in _COLUMNS})
_CATALOG = """
SELECT n.oid::pg_catalog.int8, n.nspowner::pg_catalog.int8, n.nspacl::pg_catalog.text
FROM pg_catalog.pg_namespace AS n
WHERE n.nspname = 'public'
  AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'dayu_platform')
  AND NOT EXISTS (
      SELECT 1 FROM pg_catalog.pg_class AS c
      JOIN pg_catalog.pg_namespace AS s ON s.oid = c.relnamespace
      WHERE c.relname = 'alembic_version' AND (s.oid = n.oid OR s.oid = pg_catalog.pg_my_temp_schema())
  )
  AND NOT EXISTS (
      SELECT 1 FROM pg_catalog.pg_roles
      WHERE rolname IN (
          'dayu_platform_app', 'dayu_platform_audit', 'dayu_platform_function_owner', 'dayu_platform_system_executor'
      )
  )
  AND NOT EXISTS (
      SELECT 1 FROM pg_catalog.pg_default_acl
      WHERE defaclrole = CAST(CURRENT_USER AS pg_catalog.regrole)::pg_catalog.oid
        AND defaclnamespace IN (0, n.oid)
  )
"""
_SEED = """
SELECT id::pg_catalog.text, slug, display_name, status, version
FROM ONLY dayu_platform.organizations
LIMIT 2
"""
_VERSION_CREATION = """
SELECT c.oid::pg_catalog.int8
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relname = 'alembic_version' AND c.relkind = 'r'
  AND c.xmin::pg_catalog.text::pg_catalog.int8 =
      pg_catalog.mod(CAST(:top_xid8 AS pg_catalog.numeric), 4294967296)
"""


def read_f0_empty_start(connection: Connection, lock: MigrationLockWitness, carrier: CarrierIdentity) -> bytes:
    """在已核 P 和物理根事务下证明版本表、平台 schema 和角色均未创建。"""
    assert_migration_lock(connection, lock)
    row = connection.exec_driver_sql(_CATALOG).one_or_none()
    if row is None or carrier.database_oid != lock.database_oid:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    schema, owner, acl = row
    assert_migration_lock(connection, lock)
    return canonical_json_bytes({
        "database_oid": lock.database_oid,
        "head": _EMPTY,
        "version_table_present": False,
        "platform_schema_present": False,
        "platform_roles": [],
        "public_schema": {"oid": schema, "owner_oid": owner, "raw_acl": acl},
    })


def assert_f0_empty_bridge(start_catalog: bytes, baseline_catalog: bytes) -> None:
    """核对 B 绑定同一个数据库和 public schema，且 ARC 首次安装没有墓碑。"""
    start: JsonValue = loads(start_catalog)
    baseline: JsonValue = loads(baseline_catalog)
    if not isinstance(start, dict) or not isinstance(baseline, dict):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    version, arc = baseline.get("version"), baseline.get("arc_slots")
    if (
        not isinstance(version, dict) or not isinstance(arc, dict)
        or version.get("head") != _PREDECESSOR or baseline.get("database_oid") != start.get("database_oid")
        or start.get("public_schema") != {
            "oid": version.get("schema_oid"), "owner_oid": version.get("schema_owner_oid"),
            "raw_acl": version.get("schema_raw_acl"),
        }
        or arc.get("max_attnum") != 12
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)


def read_f0_empty_version_creation(connection: Connection, lock: MigrationLockWitness) -> int:
    """从原生目录证明版本表由本顶层事务创建或写入其目录元组。"""
    assert_migration_lock(connection, lock)
    oid = connection.execute(text(_VERSION_CREATION), {"top_xid8": lock.top_xid8}).scalar_one_or_none()
    if type(oid) is not int or oid <= 0:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return oid


def capture_f0_empty_bridge(
    connection: Connection, lock: MigrationLockWitness, start_catalog: bytes,
) -> F0BaselineReceipt:
    """读回原 0008 完整目录及 0001 唯一默认组织，再进入候选 DDL。"""
    baseline = capture_f0_baseline_receipt(connection, lock)
    assert_f0_empty_bridge(start_catalog, baseline.catalog_bytes)
    if tuple(tuple(row) for row in connection.exec_driver_sql(_SEED)) != (
        ("00000000-0000-0000-0000-000000000001", "default", "default", "active", 1),
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return baseline
