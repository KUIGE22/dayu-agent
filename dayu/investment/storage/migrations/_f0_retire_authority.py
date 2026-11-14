"""在已准入的候选 F0 回退事务中固定 DOWN 请求、追加 R 并恢复确认。"""

from dataclasses import dataclass, field
from hashlib import sha256
from json import loads
import os
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_install_authority import _native_graph
from dayu.investment.storage.migrations._f0_inverse_preflight import assert_f0_inverse_data_empty
from dayu.investment.storage.migrations._f0_migration_attempt import (
    F0MigrationAttempt,
    F0MigrationAttemptSources,
    _canonical,
    _wire,
    read_f0_migration_attempt,
    write_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_migration_preimage import read_f0_migration_preimage
from dayu.investment.storage.migrations._f0_reconcile_install import _verify_f0_first_install
from dayu.investment.storage.migrations._f0_retired_endpoint import read_f0_retired_endpoint
from dayu.investment.storage.migrations._migration_authority_carrier import (
    _BRANCHES,
    _F0_REVISION,
    _RELATION,
    CarrierIdentity,
    _read_locked_authority_catalog,
)
from dayu.investment.storage.migrations._migration_authority_history import (
    AuthorityReceipt,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"
_KIND, _OBJECT, _REVISION, _NAME, _MARKER = _BRANCHES[-1]
_INSERT = text(f"""
INSERT INTO {_RELATION} (
    receipt_id, operation_id, prior_receipt_id, receipt_kind, cluster_system_identifier, database_oid,
    creator_role_oid, database_name, creator_role_name, creator_backend_pid, creator_top_xid8,
    creator_revision, marker, object_kind, object_oid, object_name, before_catalog, after_catalog
) VALUES (
    :receipt, :operation, :prior, '{_KIND}', :system, :db_oid, :role_oid, :db, :role, :pid, :xid,
    '{_REVISION}', '{_MARKER}', '{_OBJECT}', :db_oid, '{_NAME}', CAST(:before AS jsonb), CAST(:after AS jsonb)
)
""")


@dataclass(frozen=True, slots=True)
class F0RetirementWitness:
    """首条回退 DDL 前同一根事务持久化的 DOWN 尝试与已提交安装谱系。"""

    attempt: F0MigrationAttempt
    history: tuple[AuthorityReceipt, ...]
    _anchor_path: Path = field(repr=False)
    _lock: MigrationLockWitness = field(repr=False, compare=False)


def _verify_current_install(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path, carrier: CarrierIdentity,
    history: tuple[AuthorityReceipt, ...], install_sources: F0MigrationAttemptSources,
) -> None:
    """以原 UP UUID 检查实库安装目录和空表条件；失配时拒绝回退。"""
    _verify_f0_first_install(connection, lock, anchor_path, carrier, history[-1].operation_id, install_sources, history)
    assert_f0_inverse_data_empty(connection, lock)


def prepare_f0_retirement(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path, operation_id: UUID,
    install_sources: F0MigrationAttemptSources, retire_sources: F0MigrationAttemptSources,
) -> F0RetirementWitness:
    """核对当前 I 和空表后，在任何回退 DDL 前持久化 DOWN 请求。

    connection 和 lock 须绑定同一可写根事务。anchor_path 是可信锚，operation_id
    是新 UUID，两组摘要分别绑定原升级和本次回退。返回仅本根事务可使用的见证。
    目录、前沿、文件或数据库不符时抛异常，调用方须回滚根事务。
    """
    carrier = _read_anchor_identity(anchor_path)
    history = read_locked_migration_authority_history(connection, lock, carrier)
    installed = history[-1]
    if any(row.operation_id == operation_id for row in history):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    _verify_current_install(connection, lock, anchor_path, carrier, history, install_sources)
    if connection.exec_driver_sql("SELECT pg_catalog.current_setting('fsync')").scalar_one() != "on":
        raise PlatformMigrationAdmissionError(_CONFLICT)
    connection.exec_driver_sql("SET LOCAL synchronous_commit = on")
    preimage = read_f0_migration_preimage(connection, lock, expected_head=_F0_REVISION)
    attempt = F0MigrationAttempt(
        operation_id, carrier, installed.receipt_id, retire_sources, installed.after_catalog,
        preimage, os.geteuid(), _PREDECESSOR,
    )
    write_f0_migration_attempt(anchor_path, attempt)
    assert_migration_lock(connection, lock)
    return F0RetirementWitness(attempt, history, anchor_path, lock)


def _retired_catalog(
    connection: Connection, lock: MigrationLockWitness, attempt: F0MigrationAttempt, installed: AuthorityReceipt,
) -> bytes:
    """用 I 的 B 原像和实际退休目录重建 R 后像，绑定 DOWN 文件摘要。"""
    if installed.before_catalog is None or (
        installed.node, installed.receipt_id, installed.after_catalog,
    ) != ("I", attempt.trusted_prior_receipt_id, attempt.start_catalog_bytes):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    endpoint = read_f0_retired_endpoint(connection, lock, installed.before_catalog, installed.after_catalog)
    fields: dict[str, JsonValue] = loads(endpoint)
    return canonical_json_bytes({
        **fields,
        "attempt_sha256": sha256(_canonical(_wire(attempt))).hexdigest(),
        "sources_at_retirement": attempt.source_hashes.receipt_fields(),
    })


def write_f0_retirement(
    connection: Connection, lock: MigrationLockWitness, witness: F0RetirementWitness,
) -> AuthorityReceipt:
    """在实际回退及版本 CAS 后追加 R，仍由同一根事务统一提交。

    connection 与 lock 必须是创建 witness 的根事务。返回已从原生图读回的 R。
    任一目录、前沿、尝试文件或原生写入不符时抛异常，调用方须回滚根事务。
    """
    assert_migration_lock(connection, lock)
    attempt = witness.attempt
    carrier = _read_anchor_identity(witness._anchor_path)
    installed = witness.history[-1]
    if (
        witness._lock is not lock or carrier != attempt.carrier
        or read_f0_migration_attempt(
            witness._anchor_path, attempt.operation_id, resolved_target=_PREDECESSOR,
            carrier=carrier, source_hashes=attempt.source_hashes,
        ) != attempt
        or connection.exec_driver_sql("""
            SELECT pg_catalog.current_setting('fsync') = 'on'
               AND pg_catalog.current_setting('synchronous_commit') = 'on'
        """).scalar_one() is not True
        or _read_locked_authority_catalog(connection, lock, carrier) != witness.history[0].after_catalog
        or _native_graph(connection, carrier) != witness.history
        or read_f0_migration_preimage(connection, lock) != attempt.authority_preimage
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    after = _retired_catalog(connection, lock, attempt, installed)
    receipt = AuthorityReceipt(
        "R", uuid4(), attempt.operation_id, installed.receipt_id, _KIND, _OBJECT,
        carrier.database_oid, lock.backend_pid, lock.top_xid8, installed.after_catalog, after,
    )
    connection.execute(_INSERT, {
        "receipt": receipt.receipt_id, "operation": receipt.operation_id, "prior": receipt.prior_receipt_id,
        "system": carrier.cluster_system_identifier, "db_oid": carrier.database_oid,
        "role_oid": carrier.creator_role_oid, "db": carrier.database_name, "role": carrier.creator_role_name,
        "pid": lock.backend_pid, "xid": lock.top_xid8,
        "before": installed.after_catalog.decode("utf-8"), "after": after.decode("utf-8"),
    })
    graph = _native_graph(connection, carrier)
    if graph != (*witness.history, receipt):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
    return graph[-1]


def reconcile_f0_retirement(
    connection: Connection, lock: MigrationLockWitness, anchor_path: Path, operation_id: UUID,
    install_sources: F0MigrationAttemptSources, retire_sources: F0MigrationAttemptSources,
) -> Literal["COMMITTED", "NOT_COMMITTED_RETRY_ALLOWED"]:
    """独立连接按原 DOWN UUID 判定同一回退，无 DDL 或回执写入。

    已提交时验证 R、原 I 及实际 0008 目录；未提交时要求原 I、空表和原像逐字节一致。
    connection 和 lock 属于独立根事务。任何其他前沿、文件或数据漂移均抛异常。
    """
    carrier = _read_anchor_identity(anchor_path)
    attempt = read_f0_migration_attempt(
        anchor_path, operation_id, resolved_target=_PREDECESSOR, carrier=carrier, source_hashes=retire_sources,
    )
    try:
        history = read_locked_migration_authority_history(connection, lock, carrier)
        terminal = history[-1]
        if terminal.node == "R" and terminal.operation_id == operation_id:
            installed = history[-2]
            original = read_f0_migration_attempt(
                anchor_path, installed.operation_id, resolved_target=_F0_REVISION,
                carrier=carrier, source_hashes=install_sources,
            )
            catalog: JsonValue = loads(installed.after_catalog)
            if (
                not isinstance(catalog, dict)
                or catalog.get("attempt_sha256") != sha256(_canonical(_wire(original))).hexdigest()
                or catalog.get("sources") != install_sources.receipt_fields()
                or _retired_catalog(connection, lock, attempt, installed) != terminal.after_catalog
            ):
                raise PlatformMigrationAdmissionError(_CONFLICT)
            return "COMMITTED"
        if (terminal.receipt_id, terminal.after_catalog) != (
            attempt.trusted_prior_receipt_id, attempt.start_catalog_bytes,
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        _verify_current_install(connection, lock, anchor_path, carrier, history, install_sources)
        if read_f0_migration_preimage(connection, lock, expected_head=_F0_REVISION) != attempt.authority_preimage:
            raise PlatformMigrationAdmissionError(_CONFLICT)
    except PlatformMigrationAdmissionError as exc:
        if str(exc) == _CONFLICT:
            raise
        raise PlatformMigrationAdmissionError(_CONFLICT) from exc
    return "NOT_COMMITTED_RETRY_ALLOWED"
