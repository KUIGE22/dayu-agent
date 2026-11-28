"""只读核对首次 F0 候选升级的持久尝试及已提交结果。"""

from pathlib import Path
from typing import Literal
from uuid import UUID

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_empty_start import _EMPTY, assert_f0_empty_bridge
from dayu.investment.storage.migrations._f0_install_authority import f0_install_catalog_bytes
from dayu.investment.storage.migrations._f0_installed_receipt import reread_f0_installed_receipt_evidence
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _LOWER_RETAINED, F0MigrationAttemptSources, read_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import require_f0_first_upgrade_retry_preimage
from dayu.investment.storage.migrations._f0_retired_endpoint import retired_baseline_bytes
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _RETAINED
from dayu.investment.storage.migrations._f0_reup_0006 import assert_f0_reup_0006_install
from dayu.investment.storage.migrations._f0_reup_0007 import assert_f0_reup_bridge
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION, CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import (
    AuthorityReceipt,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"


def _verify_f0_first_install(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path, carrier: CarrierIdentity,
    operation_id: UUID, source_hashes: F0MigrationAttemptSources, history: tuple[AuthorityReceipt, ...],
) -> None:
    """核对最新 P/R→B/F/E/I 与实际候选目录及持久升级请求。"""
    if len(history) < 5 or tuple(row.node for row in history[-4:]) != ("B", "F", "E", "I"):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    prior, baseline, owner, executor, installed = history[-5:]
    attempt = read_f0_migration_attempt(
        anchor_path, operation_id, resolved_target=_F0_REVISION, carrier=carrier, source_hashes=source_hashes,
    )
    if (
        prior.node not in {"P", "R"} or prior.receipt_id != attempt.trusted_prior_receipt_id
        or any(row.operation_id != operation_id for row in history[-4:])
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    from_earlier_head = attempt.upgrade_start_head in (_EMPTY, _RETAINED, _LOWER_RETAINED)
    if attempt.upgrade_start_head == _EMPTY:
        if prior.node != "P":
            raise PlatformMigrationAdmissionError(_CONFLICT)
        assert_f0_empty_bridge(attempt.start_catalog_bytes, baseline.after_catalog)
    elif attempt.upgrade_start_head == _RETAINED:
        assert_f0_reup_bridge(attempt.start_catalog_bytes, baseline.after_catalog, prior)
    elif attempt.upgrade_start_head == _LOWER_RETAINED:
        assert_f0_reup_0006_install(attempt.start_catalog_bytes, baseline.after_catalog, prior)
    elif (
        baseline.after_catalog != attempt.start_catalog_bytes
        or (prior.node == "R" and baseline.after_catalog != retired_baseline_bytes(prior.after_catalog))
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    evidence = reread_f0_installed_receipt_evidence(
        connection, lock, baseline.after_catalog, owner.object_oid, executor.object_oid,
    )
    if (
        evidence.function_owner_catalog_bytes != owner.after_catalog
        or evidence.executor_catalog_bytes != executor.after_catalog
        or f0_install_catalog_bytes(
            attempt, evidence, baseline.after_catalog if from_earlier_head else None,
        ) != installed.after_catalog
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)


def reconcile_f0_first_upgrade(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path, operation_id: UUID,
    source_hashes: F0MigrationAttemptSources, *, allow_previous_alembic: bool = False,
) -> Literal["COMMITTED", "NOT_COMMITTED_RETRY_ALLOWED"]:
    """使用原操作 UUID 重新核对候选 0010 或完整原 0008。

    Args:
        connection: 与原写者独立的 PostgreSQL 根事务连接。
        lock: 此事务的实际迁移锁。
        anchor_path: 预先发布的同 UID 信任锚。
        operation_id: 原请求的操作标识。
        source_hashes: 当前可核对的原请求候选源码和规则摘要。
        allow_previous_alembic: 允许读回唯一冻结前代的候选 Alembic 请求。

    Returns:
        已提交或允许发起新操作。恢复不执行 DDL 或更改回执。

    Raises:
        PlatformMigrationAdmissionError: 锚、操作、前沿或实库不匹配。
        DBAPIError: PostgreSQL 核对失败。
    """
    carrier = _read_anchor_identity(anchor_path)
    try:
        if allow_previous_alembic:
            attempt = read_f0_migration_attempt(
                anchor_path, operation_id, resolved_target=_F0_REVISION, carrier=carrier, source_hashes=source_hashes,
                allow_previous_alembic=True,
            )
            source_hashes = attempt.source_hashes
        history = read_locked_migration_authority_history(connection, lock, carrier)
        if history[-1].node in {"P", "R"}:
            return require_f0_first_upgrade_retry_preimage(connection, lock, anchor_path, operation_id, source_hashes)
        _verify_f0_first_install(connection, lock, anchor_path, carrier, operation_id, source_hashes, history)
    except PlatformMigrationAdmissionError as exc:
        if str(exc) == _CONFLICT:
            raise
        raise PlatformMigrationAdmissionError(_CONFLICT) from exc
    return "COMMITTED"
