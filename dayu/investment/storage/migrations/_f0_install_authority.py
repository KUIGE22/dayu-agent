"""首次 F0 候选升级的 B/F/E/I 回执，供同一根事务内部调用。"""

from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import (
    F0BaselineReceipt,
)
from dayu.investment.storage.migrations._f0_correlation_v2 import F0CorrelationV2PrivateWitness
from dayu.investment.storage.migrations._f0_empty_start import _EMPTY, capture_f0_empty_bridge
from dayu.investment.storage.migrations._f0_installed_receipt import (
    F0InstalledReceiptEvidence,
    capture_f0_installed_receipt_evidence,
)
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _LOWER_RETAINED,
    F0MigrationAttempt,
    _canonical,
    _wire,
    read_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_migration_preimage import read_f0_migration_preimage
from dayu.investment.storage.migrations._f0_outcome_catalog import F0OutcomeCatalog
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import read_f0_upgrade_baseline
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _RETAINED
from dayu.investment.storage.migrations._f0_reup_0006 import assert_f0_reup_0006_install
from dayu.investment.storage.migrations._f0_reup_0007 import capture_f0_reup_bridge
from dayu.investment.storage.migrations._migration_authority_carrier import (
    _BRANCHES,
    _F0_REVISION,
    _RELATION,
    CarrierIdentity,
    _read_locked_authority_catalog,
)
from dayu.investment.storage.migrations._migration_authority_history import (
    _SELECT,
    AuthorityReceipt,
    _read_receipt_graph,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_INSTALL_CONFLICT"
_INSTALL_BRANCHES = _BRANCHES[1:5]
_VALUES = ",\n    ".join(
    f"(:receipt_{n}, :operation_id, :prior_{n}, '{kind}', :system_identifier, :database_oid, "
    f":creator_role_oid, :database_name, :creator_role_name, :backend_pid, :top_xid8, "
    f"'{revision}', '{marker}', '{object_kind}', :oid_{n}, '{name}', "
    f"CAST(:before_{n} AS pg_catalog.jsonb), CAST(:after_{n} AS pg_catalog.jsonb))"
    for n, (kind, object_kind, revision, name, marker) in enumerate(_INSTALL_BRANCHES)
)
_INSERT = text(f"""
INSERT INTO {_RELATION} (
    receipt_id, operation_id, prior_receipt_id, receipt_kind, cluster_system_identifier, database_oid,
    creator_role_oid, database_name, creator_role_name, creator_backend_pid, creator_top_xid8,
    creator_revision, marker, object_kind, object_oid, object_name, before_catalog, after_catalog
) VALUES
    {_VALUES}
""")


@dataclass(frozen=True, slots=True)
class F0InstallAuthorityWitness:
    """第一条候选 DDL 前已核对的 P/R、持久尝试、原目录及根事务。"""

    attempt: F0MigrationAttempt
    baseline: F0BaselineReceipt
    history: tuple[AuthorityReceipt, ...]
    _anchor_path: Path = field(repr=False)
    _lock: MigrationLockWitness = field(repr=False, compare=False)


def _durable_attempt(anchor_path: Path, attempt: F0MigrationAttempt) -> CarrierIdentity:
    """重读外部锚和指定 UUID 文件，与当前尝试逐值比对。"""
    carrier = _read_anchor_identity(anchor_path)
    if carrier != attempt.carrier or read_f0_migration_attempt(
        anchor_path, attempt.operation_id, resolved_target=_F0_REVISION,
        carrier=carrier, source_hashes=attempt.source_hashes,
    ) != attempt:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return carrier


def bind_f0_install_authority(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path,
    attempt: F0MigrationAttempt, baseline: F0BaselineReceipt,
) -> F0InstallAuthorityWitness:
    """在原 0008 和候选 DDL 之间绑定 P/R 与已同步的升级尝试。

    Args:
        connection: 当前引导连接的 PostgreSQL 根事务。
        lock: 当前连接、数据库和顶层事务的全局锁。
        anchor_path: 同 UID 已发布的外部信任锚。
        attempt: 当前已持久化的首次升级尝试。
        baseline: 同根事务原 0008 的原生目录前像。

    Returns:
        与该根事务绑定的安装回执写入见证。

    Raises:
        PlatformMigrationAdmissionError: 持久尝试、目录、前沿或事务不符。
        DBAPIError: PostgreSQL 读取或锁定失败。
    """
    assert_migration_lock(connection, lock)
    if attempt._lock is not lock or baseline._lock is not lock or baseline.database_oid != lock.database_oid:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    carrier = _durable_attempt(anchor_path, attempt)
    history = read_locked_migration_authority_history(connection, lock, carrier)
    terminal = history[-1]
    if (
        terminal.node not in {"P", "R"} or terminal.receipt_id != attempt.trusted_prior_receipt_id
        or any(row.operation_id == attempt.operation_id for row in history)
        or read_f0_migration_preimage(connection, lock) != attempt.authority_preimage
        or connection.exec_driver_sql("SHOW fsync").scalar_one() != "on"
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if attempt.upgrade_start_head == _EMPTY:
        if terminal.node != "P" or capture_f0_empty_bridge(connection, lock, attempt.start_catalog_bytes) != baseline:
            raise PlatformMigrationAdmissionError(_CONFLICT)
    elif attempt.upgrade_start_head == _RETAINED:
        if capture_f0_reup_bridge(connection, lock, attempt.start_catalog_bytes, terminal) != baseline:
            raise PlatformMigrationAdmissionError(_CONFLICT)
    elif attempt.upgrade_start_head == _LOWER_RETAINED:
        assert_f0_reup_0006_install(attempt.start_catalog_bytes, baseline.catalog_bytes, terminal)
    elif (
        read_f0_upgrade_baseline(connection, lock, carrier, terminal) != baseline
        or baseline.catalog_bytes != attempt.start_catalog_bytes
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    connection.exec_driver_sql("SET LOCAL synchronous_commit = on")
    assert_migration_lock(connection, lock)
    return F0InstallAuthorityWitness(attempt, baseline, history, anchor_path, lock)


def f0_install_catalog_bytes(
    attempt: F0MigrationAttempt, evidence: F0InstalledReceiptEvidence, baseline_catalog: bytes | None = None,
) -> bytes:
    """将已核候选 0010 原生后像绑定到原始 attempt 和源码摘要。"""
    installed: JsonValue = json.loads(evidence.catalog_bytes)
    if (
        evidence.observed_head != _F0_REVISION or evidence.database_oid != attempt.carrier.database_oid
        or (attempt.upgrade_start_head in (_EMPTY, _RETAINED, _LOWER_RETAINED)) != (baseline_catalog is not None)
        or evidence.baseline_sha256 != sha256(
            attempt.start_catalog_bytes if baseline_catalog is None else baseline_catalog,
        ).hexdigest()
        or evidence.catalog_sha256 != sha256(evidence.catalog_bytes).hexdigest()
        or not isinstance(installed, dict) or installed.get("observed_alembic_head") != _F0_REVISION
        or installed.get("database_oid") != evidence.database_oid
        or installed.get("baseline_sha256") != evidence.baseline_sha256
        or "attempt_sha256" in installed or "sources" in installed
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return canonical_json_bytes({
        **installed,
        "attempt_sha256": sha256(_canonical(_wire(attempt))).hexdigest(),
        "sources": attempt.source_hashes.receipt_fields(),
    })


def _native_graph(connection: Connection, carrier: CarrierIdentity) -> tuple[AuthorityReceipt, ...]:
    """读取本根事务可见的原生图，保留已提交读者的 XID 排除规则。"""
    return _read_receipt_graph([dict(row) for row in connection.exec_driver_sql(_SELECT).mappings()], carrier)


def _install_receipts(
    lock: MigrationLockWitness, witness: F0InstallAuthorityWitness, evidence: F0InstalledReceiptEvidence,
    b1_private: F0CorrelationV2PrivateWitness,
) -> tuple[AuthorityReceipt, ...]:
    """构造与 P 相连的本事务四条原生回执。"""
    baseline = witness.baseline.catalog_bytes
    before_after = (
        (baseline, baseline, lock.database_oid),
        (None, evidence.function_owner_catalog_bytes, b1_private.function_owner_oid),
        (None, evidence.executor_catalog_bytes, b1_private.executor_oid),
        (baseline, f0_install_catalog_bytes(
            witness.attempt, evidence,
            baseline if witness.attempt.upgrade_start_head in (_EMPTY, _RETAINED, _LOWER_RETAINED) else None,
        ), lock.database_oid),
    )
    rows: list[AuthorityReceipt] = []
    prior = witness.history[-1].receipt_id
    for node, branch, (before, after, oid) in zip("BFEI", _INSTALL_BRANCHES, before_after, strict=True):
        receipt = AuthorityReceipt(
            node, uuid4(), witness.attempt.operation_id, prior, branch[0], branch[1], oid,
            lock.backend_pid, lock.top_xid8, before, after,
        )
        rows.append(receipt)
        prior = receipt.receipt_id
    return tuple(rows)


def write_f0_install_authority(
    connection: Connection, lock: MigrationLockWitness, witness: F0InstallAuthorityWitness,
    b1_private: F0CorrelationV2PrivateWitness, outcome_private: F0OutcomeCatalog,
) -> tuple[AuthorityReceipt, ...]:
    """在实际候选 0010 后像验收后追加 B/F/E/I，并在同一事务核对原生图。

    Args:
        connection: 执行本轮候选 DDL 和版本更新的原根事务连接。
        lock: 本轮原有全局迁移锁。
        witness: 本轮第一条 DDL 前绑定的可信 P、B 和尝试。
        b1_private: 同一事务 U6 的私有目录见证。
        outcome_private: 同一事务 U5 的私有 Q01/O01 目录。

    Returns:
        原生查询读回的四条本轮回执，仍属当前事务。

    Raises:
        PlatformMigrationAdmissionError: 版本、目录、文件、前沿或读回不符，须回滚根事务。
        DBAPIError: PostgreSQL 操作失败，须回滚根事务。
    """
    assert_migration_lock(connection, lock)
    if witness._lock is not lock or connection.exec_driver_sql("""
        SELECT pg_catalog.current_setting('fsync') = 'on'
           AND pg_catalog.current_setting('synchronous_commit') = 'on'
    """).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    attempt = witness.attempt
    carrier = _durable_attempt(witness._anchor_path, attempt)
    catalog = _read_locked_authority_catalog(connection, lock, carrier)
    if (
        witness.history[0].after_catalog != catalog
        or _native_graph(connection, carrier) != witness.history
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    evidence = capture_f0_installed_receipt_evidence(
        connection, lock, witness.baseline, b1_private, outcome_private, expected_head=_F0_REVISION,
    )
    if evidence._lock is not lock:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    rows = _install_receipts(lock, witness, evidence, b1_private)
    parameters: dict[str, UUID | str | int | None] = {
        "operation_id": attempt.operation_id,
        "system_identifier": carrier.cluster_system_identifier,
        "database_oid": lock.database_oid,
        "creator_role_oid": carrier.creator_role_oid,
        "database_name": carrier.database_name,
        "creator_role_name": carrier.creator_role_name,
        "backend_pid": lock.backend_pid,
        "top_xid8": lock.top_xid8,
    }
    for n, row in enumerate(rows):
        parameters.update({
            f"receipt_{n}": row.receipt_id,
            f"prior_{n}": row.prior_receipt_id,
            f"oid_{n}": row.object_oid,
            f"before_{n}": None if row.before_catalog is None else row.before_catalog.decode("ascii"),
            f"after_{n}": row.after_catalog.decode("ascii"),
        })
    connection.execute(_INSERT, parameters)
    history = _native_graph(connection, carrier)
    if history != (*witness.history, *rows):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
    return history[len(witness.history):]
