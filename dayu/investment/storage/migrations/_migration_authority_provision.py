"""显式 bootstrap 提交与外部迁移信任锚的绑定。"""

import json
import os
import re
from pathlib import Path
from uuid import UUID

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_anchor import open_authority_anchor
from dayu.investment.storage.migrations._migration_authority_carrier import (
    CarrierIdentity,
    provision_migration_authority_carrier,
    read_migration_authority_carrier,
)
from dayu.investment.storage.migrations._migration_authority_history import (
    AuthorityReceipt,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness,
    acquire_migration_lock,
    assert_migration_lock,
    require_idle_migration_connection,
)

_ANCHOR_REQUIRED = "MIGRATION_AUTHORITY_ANCHOR_REQUIRED"
_IDENTITY_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_SCHEMA_VERSION = 1
_MARKER = "dayu.schema-authority/bootstrap-carrier/v1"
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_DECIMAL_UINT64 = re.compile(r"[1-9][0-9]{0,19}")


def _encode_anchor(identity: CarrierIdentity, operator_euid: int) -> bytes:
    """按固定字段与字节形式编码已提交的 bootstrap 身份。

    Args:
        identity: 当前事务创建并读回的 carrier 身份。
        operator_euid: 执行 provision 的有效系统 UID。

    Returns:
        规范 ASCII JSON 加一个换行符。

    Raises:
        ValueError: JSON 编码失败时传播。
    """

    record = {
        "schema": _SCHEMA_VERSION,
        "marker": _MARKER,
        "operator_euid": operator_euid,
        "receipt_id": str(identity.receipt_id),
        "operation_id": str(identity.operation_id),
        "cluster_system_identifier": identity.cluster_system_identifier,
        "database_oid": identity.database_oid,
        "database_name": identity.database_name,
        "creator_role_oid": identity.creator_role_oid,
        "creator_role_name": identity.creator_role_name,
        "relation_oid": identity.relation_oid,
        "rowtype_oid": identity.rowtype_oid,
        "creator_backend_pid": identity.creator_backend_pid,
        "creator_top_xid8": identity.creator_top_xid8,
        "technical_ddl_sha256": identity.technical_ddl_sha256,
        "provision_catalog_sha256": identity.provision_catalog_sha256,
    }
    return (json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _decode_anchor(payload: bytes, operator_euid: int) -> CarrierIdentity:
    """读取闭合的 anchor 记录，并逐字校验规范字节和执行 UID。

    Args:
        payload: 安全文件读取后的有界字节。
        operator_euid: 当前执行进程的有效系统 UID。

    Returns:
        用于重新读取 carrier 和首条回执的可信身份。

    Raises:
        PlatformMigrationAdmissionError: 字段、类型、内容或 UID 不符合合同。
    """

    try:
        data = json.loads(payload.decode("ascii"))
        if not isinstance(data, dict):
            raise ValueError
        if (
            type(data.get("schema")) is not int or data["schema"] != _SCHEMA_VERSION
            or type(data.get("operator_euid")) is not int or data["operator_euid"] != operator_euid
            or data.get("marker") != _MARKER
        ):
            raise ValueError
        oids = ("database_oid", "creator_role_oid", "relation_oid", "rowtype_oid", "creator_backend_pid")
        if any(type(data.get(key)) is not int or not 0 < data[key] < 2**32 for key in oids):
            raise ValueError
        names = ("database_name", "creator_role_name")
        if any(type(data.get(key)) is not str or not data[key] or "\x00" in data[key] for key in names):
            raise ValueError
        numbers = ("cluster_system_identifier", "creator_top_xid8")
        if any(type(data.get(key)) is not str or _DECIMAL_UINT64.fullmatch(data[key]) is None
               or int(data[key]) >= 2**64 for key in numbers):
            raise ValueError
        hashes = ("technical_ddl_sha256", "provision_catalog_sha256")
        if any(type(data.get(key)) is not str or _HEX_SHA256.fullmatch(data[key]) is None for key in hashes):
            raise ValueError
        if type(data.get("receipt_id")) is not str or type(data.get("operation_id")) is not str:
            raise ValueError
        identity = CarrierIdentity(
            UUID(data["receipt_id"]), UUID(data["operation_id"]), data["cluster_system_identifier"],
            data["database_oid"], data["database_name"], data["creator_role_oid"], data["creator_role_name"],
            data["relation_oid"], data["rowtype_oid"], data["creator_backend_pid"], data["creator_top_xid8"],
            data["technical_ddl_sha256"], data["provision_catalog_sha256"],
        )
        if _encode_anchor(identity, operator_euid) != payload:
            raise ValueError
    except (ValueError, RecursionError):
        raise PlatformMigrationAdmissionError(_ANCHOR_REQUIRED) from None
    return identity


def provision_migration_authority(connection: Connection, anchor_path: Path) -> CarrierIdentity:
    """使用调用方连接显式 provision，只在确认提交后发布 anchor。

    Args:
        connection: 调用方持有的空闲 psycopg SQLAlchemy 连接。
        anchor_path: operator 控制的绝对 anchor 路径。

    Returns:
        已提交且已发布 anchor 的 carrier 身份。

    Raises:
        PlatformMigrationAdmissionError: 连接、路径、锁、权限或回执不符。
        DBAPIError: PostgreSQL 操作或提交失败时传播。提交结果未知时不发布。
    """

    driver = require_idle_migration_connection(connection)
    operator_euid = os.geteuid()
    with open_authority_anchor(anchor_path) as anchor:
        anchor.ensure_absent()
        with connection.begin():
            if connection.invalidated or connection.connection.driver_connection is not driver:
                raise PlatformMigrationAdmissionError("MIGRATION_LOCK_IDENTITY_INVALID")
            lock = acquire_migration_lock(connection)
            if connection.exec_driver_sql("SHOW fsync").scalar_one() != "on":
                raise PlatformMigrationAdmissionError(_IDENTITY_CONFLICT)
            # 仅在 fsync 已开启时要求 PostgreSQL 同步提交。
            connection.exec_driver_sql("SET LOCAL synchronous_commit = on")
            identity = provision_migration_authority_carrier(connection, lock)
            payload = _encode_anchor(identity, operator_euid)
            assert_migration_lock(connection, lock)
        if os.geteuid() != operator_euid:
            raise PlatformMigrationAdmissionError(_ANCHOR_REQUIRED)
        anchor.publish(payload)
    return identity


def _read_anchor_identity(anchor_path: Path) -> CarrierIdentity:
    """读取 anchor_path 的规范锚身份。文件、内容或 UID 不符时拒绝。"""
    operator_euid = os.geteuid()
    with open_authority_anchor(anchor_path) as anchor:
        return _decode_anchor(anchor.read(), operator_euid)


def read_migration_authority_anchor(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
) -> CarrierIdentity:
    """安全读取 operator anchor，并在持锁根事务内核对其真实首条回执。

    Args:
        connection: 已取得迁移锁的 bootstrap 根事务连接。
        lock: 当前事务的实际锁见证。
        anchor_path: operator 配置的绝对 anchor 路径。

    Returns:
        经过当前数据库精确回读的 carrier 身份。

    Raises:
        PlatformMigrationAdmissionError: 路径、UID、身份或目录不符。
        DBAPIError: PostgreSQL 读取失败时传播。
    """

    identity = _read_anchor_identity(anchor_path)
    read_migration_authority_carrier(connection, lock, identity)
    return identity


def read_migration_authority_anchor_history(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
) -> tuple[AuthorityReceipt, ...]:
    """在当前迁移锁和实际连接上读取外部锚所绑定的完整已提交历史。

    Args:
        connection: 已持有全局迁移锁的 bootstrap 连接。
        lock: 同一根事务的锁见证。
        anchor_path: operator 控制的绝对锚路径。

    Returns:
        从 P 起始的闭合回执历史，含当前前沿。

    Raises:
        PlatformMigrationAdmissionError: 锚文件、目录、历史或当前角色不符。
        DBAPIError: 数据库校验失败时传播。
    """
    return read_locked_migration_authority_history(connection, lock, _read_anchor_identity(anchor_path))
