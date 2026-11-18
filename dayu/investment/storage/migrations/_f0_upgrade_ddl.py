"""同一 PostgreSQL 根事务内安装已准入的 F0 候选。"""

from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_correlation_guard import install_f0_correlation_guard
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_correlation_v2 import (
    F0CorrelationV2PrivateWitness,
    finalize_f0_correlation_v2_acl,
    install_f0_correlation_v2_private,
)
from dayu.investment.storage.migrations._f0_install_authority import (
    F0InstallAuthorityWitness,
    bind_f0_install_authority,
)
from dayu.investment.storage.migrations._f0_installed_receipt import capture_f0_installed_receipt_evidence
from dayu.investment.storage.migrations._f0_lease_release_guard import install_f0_lease_release_guard
from dayu.investment.storage.migrations._f0_outcome_catalog import F0OutcomeCatalog, read_f0_outcome_catalog
from dayu.investment.storage.migrations._f0_outcome_schema import install_f0_outcome_schema
from dayu.investment.storage.migrations._f0_outcome_v1_sql import (
    _CREATE_OUTCOME_ROUTINES,
    _PRIVATE_OUTCOME_ACL,
    _RUNTIME_OUTCOME_ACL,
)
from dayu.investment.storage.migrations._f0_parent_security import (
    _OWNER,
    install_f0_parent_security,
    read_f0_parent_lock_only_ddl,
)
from dayu.investment.storage.migrations._migration_authority_roles import (
    _MARKER,
    _ROLE_NAMES,
    assert_migration_authority_roles_absent,
    read_migration_authority_roles,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_INSTALL_CONFLICT"
_OUTCOME_SQL_MISMATCH = "MIGRATION_DAG_ORACLE_MISMATCH"
_ROLE_FLAGS = "NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
_OUTCOME_SQL_DIGESTS = (
    "1bad0aa53ccfa39ceb6444ec87ceecdb7cc08b520d0be6dee596c12f6c72788f",
    "c7488db02a870111fa36068fe4227622dcdc46561820dd0aad3c3e5feebfc60f",
    "e26f8532f567ebd4c556671de22d8b0711f992488f721a346efd53d87b25691d",
)


@dataclass(frozen=True, slots=True)
class F0UpgradeDdlWitness:
    """绑定安装原根事务的 U5/U6 对象身份，供版本 CAS 后写入 B/F/E/I。"""

    b1_private: F0CorrelationV2PrivateWitness
    outcome_private: F0OutcomeCatalog


def _exec_outcome_sql(connection: Connection, statements: tuple[str, ...]) -> None:
    """在固定的类型解析路径执行经核验的封存 SQL，恢复事务原路径。"""
    path = connection.exec_driver_sql("SHOW search_path").scalar_one()
    connection.exec_driver_sql("SET LOCAL search_path = pg_catalog, pg_temp")
    for statement in statements:
        connection.exec_driver_sql(statement, execution_options={"no_parameters": True})
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path', %s, true)", (path,))


def apply_f0_upgrade_ddl(
    connection: Connection, lock: MigrationLockWitness, authority: F0InstallAuthorityWitness,
) -> F0UpgradeDdlWitness:
    """执行已持久化尝试的候选物理升级，核对授权后的完整目录。

    调用方在同一根事务由 Alembic 更新版本行，随后使用返回的对象证据写入 B/F/E/I。
    任何 PostgreSQL 或目录失败须由调用方整体回滚。
    """
    assert_migration_lock(connection, lock)
    sql = (_CREATE_OUTCOME_ROUTINES, _PRIVATE_OUTCOME_ACL, _RUNTIME_OUTCOME_ACL)
    if tuple(sha256(statement.encode("utf-8")).hexdigest() for statement in sql) != _OUTCOME_SQL_DIGESTS:
        raise PlatformMigrationAdmissionError(_OUTCOME_SQL_MISMATCH)
    parent_lock_ddl = read_f0_parent_lock_only_ddl()
    # 第一条 DDL 前重新读取已经同步的 P、尝试、原目录及数据前像。
    if authority != bind_f0_install_authority(
        connection, lock, authority._anchor_path, authority.attempt, authority.baseline,
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    install_f0_lease_release_guard(connection, lock)
    assert_migration_authority_roles_absent(connection)
    for role in _ROLE_NAMES:
        connection.exec_driver_sql(f"CREATE ROLE {role} {_ROLE_FLAGS}")
        connection.exec_driver_sql(f"COMMENT ON ROLE {role} IS '{_MARKER}'")
    owner, executor = read_migration_authority_roles(connection)
    if owner["shared_dependencies"] or executor["shared_dependencies"]:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA dayu_platform TO {_OWNER}")

    install_f0_correlation_schema(connection, retired_arc=authority.history[-1].node == "R")
    install_f0_correlation_guard(connection, lock)
    install_f0_outcome_schema(connection)
    _exec_outcome_sql(connection, sql[:2])
    owner_oid = owner["role_oid"]
    outcome_private = read_f0_outcome_catalog(connection, owner_oid, runtime_grants_applied=False)
    install_f0_parent_security(connection, defer_owner_grants=True, lock_only_ddl=parent_lock_ddl)
    b1_private = install_f0_correlation_v2_private(
        connection, lock, function_owner_oid=owner_oid, executor_oid=executor["role_oid"],
        outcome_installed=True, parent_grants_deferred=True,
    )
    finalize_f0_correlation_v2_acl(connection, lock, b1_private)
    _exec_outcome_sql(connection, sql[2:])
    capture_f0_installed_receipt_evidence(connection, lock, authority.baseline, b1_private, outcome_private)
    return F0UpgradeDdlWitness(b1_private, outcome_private)
