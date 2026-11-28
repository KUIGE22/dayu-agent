"""在 F0 候选升级的原 0008 根事务内持久化尝试。"""

from dataclasses import replace
import os
from pathlib import Path
from typing import Literal
from uuid import UUID

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt, capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_empty_start import _EMPTY, _EMPTY_PREIMAGE, read_f0_empty_start
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _LOWER_RETAINED,
    F0MigrationAttempt,
    F0MigrationAttemptSources,
    new_f0_migration_attempt,
    read_f0_migration_attempt,
    write_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_migration_preimage import read_f0_migration_preimage
from dayu.investment.storage.migrations._f0_retired_endpoint import capture_f0_reup_baseline
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _RETAINED
from dayu.investment.storage.migrations._f0_reup_0006 import read_f0_reup_0006_start
from dayu.investment.storage.migrations._f0_reup_0007 import read_f0_reup_start
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import (
    AuthorityReceipt,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"
_TARGET = "0010_agent_run_outcomes"


def read_f0_upgrade_baseline(
    connection: Connection, lock: MigrationLockWitness, carrier: CarrierIdentity, terminal: AuthorityReceipt,
) -> F0BaselineReceipt:
    """在 P 或已核 R 前沿读取精确 B，禁止把未知墓碑作为迁移原像。"""
    if terminal.node == "P" and terminal.receipt_id == carrier.receipt_id:
        return capture_f0_baseline_receipt(connection, lock)
    if terminal.node != "R":
        raise PlatformMigrationAdmissionError(_CONFLICT)
    retired = read_f0_retired_arc(connection, lock, carrier)
    if retired.receipt_id != terminal.receipt_id:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return capture_f0_reup_baseline(connection, lock, retired, terminal.after_catalog)


def prepare_f0_upgrade_attempt(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path, operation_id: UUID,
    source_hashes: F0MigrationAttemptSources, *, allow_retired: bool = False,
) -> tuple[F0MigrationAttempt, F0BaselineReceipt]:
    """在 P 或已核退休 R 后持久化新尝试，返回同根 B 见证。"""
    carrier = _read_anchor_identity(anchor_path)
    history = read_locked_migration_authority_history(connection, lock, carrier)
    terminal = history[-1]
    if (terminal.node != "P" and not (allow_retired and terminal.node == "R")) or any(
        row.operation_id == operation_id for row in history
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    baseline = read_f0_upgrade_baseline(connection, lock, carrier, terminal)
    preimage = read_f0_migration_preimage(connection, lock)
    attempt = new_f0_migration_attempt(operation_id, carrier, terminal.receipt_id, source_hashes, baseline, preimage)
    assert_migration_lock(connection, lock)
    write_f0_migration_attempt(anchor_path, attempt)
    assert_migration_lock(connection, lock)
    return replace(attempt, _lock=lock), baseline


def prepare_f0_first_upgrade_attempt(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
    operation_id: UUID, source_hashes: F0MigrationAttemptSources,
) -> F0MigrationAttempt:
    """从已提交 P 和锁定的原 0008 落盘首次升级的尝试。

    Args:
        connection: 当前已准入的 PostgreSQL 根事务连接。
        lock: 同连接数据库和顶层事务的实际迁移锁。
        anchor_path: bootstrap 完成后由同 UID 发布的信任锚。
        operation_id: 本次请求的唯一标识。
        source_hashes: 调用方已核对的候选迁移源码和目录规则摘要。

    Returns:
        已完整写入并同步的不可变尝试。调用方可继续候选安装。

    Raises:
        PlatformMigrationAdmissionError: 锚、已提交前沿、原目录或尝试文件冲突。
        DBAPIError: PostgreSQL 读取或锁定失败。
    """
    attempt, _ = prepare_f0_upgrade_attempt(connection, lock, anchor_path, operation_id, source_hashes)
    return attempt


def prepare_f0_retained_upgrade_attempt(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
    operation_id: UUID, source_hashes: F0MigrationAttemptSources,
    *, expected_head: str = _RETAINED,
) -> F0MigrationAttempt:
    """在执行原 DDL 之前持久化同根 0006 或 0007 原像。"""
    carrier = _read_anchor_identity(anchor_path)
    history = read_locked_migration_authority_history(connection, lock, carrier)
    terminal = history[-1]
    if (
        expected_head not in {_RETAINED, _LOWER_RETAINED} or terminal.node != "R"
        or any(row.operation_id == operation_id for row in history)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    reader = read_f0_reup_0006_start if expected_head == _LOWER_RETAINED else read_f0_reup_start
    start = reader(connection, lock, carrier, terminal)
    preimage = read_f0_migration_preimage(connection, lock, expected_head=expected_head)
    attempt = F0MigrationAttempt(
        operation_id, carrier, terminal.receipt_id, source_hashes, start, preimage,
        os.geteuid(), upgrade_start_head=expected_head, _lock=lock,
    )
    write_f0_migration_attempt(anchor_path, attempt)
    assert_migration_lock(connection, lock)
    return attempt


def prepare_f0_empty_upgrade_attempt(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
    operation_id: UUID, source_hashes: F0MigrationAttemptSources,
) -> F0MigrationAttempt:
    """在版本表和业务 schema 都不存在时，先同步锚定 P 的空库原像。"""
    carrier = _read_anchor_identity(anchor_path)
    history = read_locked_migration_authority_history(connection, lock, carrier)
    terminal = history[-1]
    if terminal.node != "P" or operation_id == terminal.operation_id:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    start = read_f0_empty_start(connection, lock, carrier)
    attempt = F0MigrationAttempt(
        operation_id, carrier, terminal.receipt_id, source_hashes, start, _EMPTY_PREIMAGE,
        os.geteuid(), upgrade_start_head=_EMPTY, _lock=lock,
    )
    write_f0_migration_attempt(anchor_path, attempt)
    assert_migration_lock(connection, lock)
    return attempt


def require_f0_first_upgrade_retry_preimage(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
    operation_id: UUID, source_hashes: F0MigrationAttemptSources,
) -> Literal["NOT_COMMITTED_RETRY_ALLOWED"]:
    """核对升级原像与已提交 P 或 R 前沿，判定是否可以开启新尝试。

    Args:
        connection: 供恢复读回的 PostgreSQL 根事务连接。
        lock: 当前物理连接和顶层事务的迁移锁。
        anchor_path: 预先已提交的同 UID 信任锚。
        operation_id: 正在恢复的旧尝试 UUID。
        source_hashes: 原请求精确的候选源码和目录规则摘要。

    Returns:
        原 0008 的完整原像与可信前沿都一致时返回允许新操作的状态。

    Raises:
        PlatformMigrationAdmissionError: 尝试、前沿、原像或锁无法支持该状态。
        DBAPIError: PostgreSQL 读取或锁定失败。
    """
    carrier = _read_anchor_identity(anchor_path)
    attempt = read_f0_migration_attempt(
        anchor_path, operation_id, resolved_target=_TARGET, carrier=carrier, source_hashes=source_hashes,
    )
    history = read_locked_migration_authority_history(connection, lock, carrier)
    terminal = history[-1]
    if terminal.receipt_id != attempt.trusted_prior_receipt_id:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    try:
        if attempt.upgrade_start_head == _EMPTY:
            start = read_f0_empty_start(connection, lock, carrier)
            preimage = _EMPTY_PREIMAGE
        else:
            if attempt.upgrade_start_head == _LOWER_RETAINED:
                start = read_f0_reup_0006_start(connection, lock, carrier, terminal)
            elif attempt.upgrade_start_head == _RETAINED:
                start = read_f0_reup_start(connection, lock, carrier, terminal)
            else:
                start = read_f0_upgrade_baseline(connection, lock, carrier, terminal).catalog_bytes
            preimage = read_f0_migration_preimage(connection, lock, expected_head=attempt.upgrade_start_head)
    except PlatformMigrationAdmissionError as exc:
        raise PlatformMigrationAdmissionError(_CONFLICT) from exc
    if start != attempt.start_catalog_bytes or preimage != attempt.authority_preimage:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
    return "NOT_COMMITTED_RETRY_ALLOWED"
