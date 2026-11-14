"""解析候选 Alembic 的闭集请求并核对当前迁移前沿。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from json import loads
from pathlib import Path
from uuid import UUID

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_operation import F0AlembicOperation
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_empty_start import read_f0_empty_start
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _DOWN_TARGETS,
    _LOWER_RETAINED,
    F0MigrationAttemptSources,
    known_f0_alembic_sources,
    read_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_reconcile_install import _verify_f0_first_install, reconcile_f0_first_upgrade
from dayu.investment.storage.migrations._f0_retire_authority import reconcile_f0_retirement
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _RETAINED
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION, CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import (
    AuthorityReceipt,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness

_DAG = "MIGRATION_DAG_ORACLE_MISMATCH"
_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_OPERATION = "dayu_migration_operation"
_RECONCILE = "dayu_reconcile_operation"
_RESULT = "dayu_migration_result"
_TARGETS = _DOWN_TARGETS | {_F0_REVISION}


@dataclass(frozen=True, slots=True)
class F0AlembicRequest:
    """闭集参数，区分正常 UUID 和独立确认恢复。"""

    operation: UUID | None
    reconciliation: UUID | None


def read_f0_alembic_request(attributes: Mapping[str, str | UUID | None], arguments: Sequence[str]) -> F0AlembicRequest:
    """读取两个受控 x 参数或程序属性，重复、混用和非规范 UUID 均拒绝。"""
    resolved: dict[str, UUID] = {}
    try:
        for argument in arguments:
            name, equal, raw = argument.partition("=")
            if name not in {_OPERATION, _RECONCILE} or not equal or name in resolved:
                raise ValueError
            value = UUID(raw)
            if str(value) != raw:
                raise ValueError
            resolved[name] = value
        for name in (_OPERATION, _RECONCILE):
            if name in attributes:
                attribute = attributes[name]
                if type(attribute) is not UUID or name in resolved:
                    raise ValueError
                resolved[name] = attribute
        if len(resolved) > 1:
            raise ValueError
    except ValueError:
        raise PlatformMigrationAdmissionError(_DAG) from None
    return F0AlembicRequest(resolved.get(_OPERATION), resolved.get(_RECONCILE))


def _assert_current(
    connection: Connection, lock: MigrationLockWitness, anchor: Path, carrier: CarrierIdentity,
    history: tuple[AuthorityReceipt, ...], head: str, sources: F0MigrationAttemptSources,
) -> None:
    """按实际版本和前沿核对可见目录，漂移时拒绝 NOOP 或查询。"""
    terminal = history[-1]
    if head == _F0_REVISION:
        _verify_f0_first_install(
            connection, lock, anchor, carrier, terminal.operation_id, _installed_sources(terminal, sources), history,
        )
    elif terminal.node == "R":
        retirement = loads(terminal.after_catalog)
        if not isinstance(retirement, dict) or retirement.get("resolved_target") != head:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if reconcile_f0_retirement(
            connection, lock, anchor, terminal.operation_id, _installed_sources(history[-2], sources),
            _receipt_sources(terminal, "sources_at_retirement", sources), resolved_target=head,
        ) != "COMMITTED":
            raise PlatformMigrationAdmissionError(_CONFLICT)
    elif head == _PREDECESSOR and terminal.node == "P":
        capture_f0_baseline_receipt(connection, lock)
    else:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def _receipt_sources(
    receipt: AuthorityReceipt, field: str, sources: F0MigrationAttemptSources,
) -> F0MigrationAttemptSources:
    """从已绑定回执选择当前或冻结前代来源，禁止任意四摘要。"""
    catalog = loads(receipt.after_catalog)
    if not isinstance(catalog, dict):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return known_f0_alembic_sources(catalog.get(field), sources)


def _installed_sources(receipt: AuthorityReceipt, sources: F0MigrationAttemptSources) -> F0MigrationAttemptSources:
    """选择当前端点的已知安装来源。"""
    if receipt.node != "I":
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return _receipt_sources(receipt, "sources", sources)


def prepare_f0_alembic_operation(
    connection: Connection, lock: MigrationLockWitness, anchor: Path, carrier: CarrierIdentity,
    history: tuple[AuthorityReceipt, ...], heads: tuple[str, ...], target: str | None,
    request: F0AlembicRequest, sources: F0MigrationAttemptSources,
) -> F0AlembicOperation | None:
    """准入候选 0010 安装、受支持的回退和实际端点核对。"""
    if not heads:
        if history[-1].node != "P" or (target is not None and target != _F0_REVISION):
            raise PlatformMigrationAdmissionError(_DAG)
        if target is None:
            if request.operation is not None:
                raise PlatformMigrationAdmissionError(_DAG)
            read_f0_empty_start(connection, lock, carrier)
            return None
        if request.operation is None:
            raise PlatformMigrationAdmissionError(_DAG)
        return F0AlembicOperation(connection, lock, anchor, request.operation, target, sources, empty_start=True)
    if len(heads) != 1 or heads[0] not in _TARGETS or (target is not None and target not in _TARGETS):
        raise PlatformMigrationAdmissionError(_DAG)
    head = heads[0]
    if target is None or target == head:
        if request.operation is not None:
            raise PlatformMigrationAdmissionError(_DAG)
        _assert_current(connection, lock, anchor, carrier, history, head, sources)
        return None
    if request.operation is None:
        raise PlatformMigrationAdmissionError(_DAG)
    if (head in {_RETAINED, _LOWER_RETAINED} and target != _F0_REVISION) or (
        target in {_RETAINED, _LOWER_RETAINED} and head != _F0_REVISION
    ):
        raise PlatformMigrationAdmissionError(_DAG)
    if (head, history[-1].node) not in {
        (_LOWER_RETAINED, "R"), (_RETAINED, "R"), (_PREDECESSOR, "P"), (_PREDECESSOR, "R"), (_F0_REVISION, "I"),
    }:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if history[-1].node == "R":
        _assert_current(connection, lock, anchor, carrier, history, head, sources)
    installed_sources = _installed_sources(history[-1], sources) if head == _F0_REVISION else None
    return F0AlembicOperation(
        connection, lock, anchor, request.operation, target, sources, installed_sources,
        retained_start=history[-1] if head in {_RETAINED, _LOWER_RETAINED} else None,
        retained_head=head if head in {_RETAINED, _LOWER_RETAINED} else None,
    )


def reconcile_f0_alembic_operation(
    connection: Connection, lock: MigrationLockWitness, anchor: Path, target: str | None,
    operation: UUID, sources: F0MigrationAttemptSources,
) -> str:
    """通过实际 resolved target 选择已持久化 UP/DOWN，不执行 Alembic 迁移步骤。"""
    if target == _F0_REVISION:
        return reconcile_f0_first_upgrade(connection, lock, anchor, operation, sources, allow_previous_alembic=True)
    if target is not None and target in _DOWN_TARGETS:
        carrier = _read_anchor_identity(anchor)
        history = read_locked_migration_authority_history(connection, lock, carrier)
        terminal = history[-1]
        installed = history[-2] if terminal.node == "R" else terminal
        attempt = read_f0_migration_attempt(
            anchor, operation, resolved_target=target, carrier=carrier, source_hashes=sources,
            allow_previous_alembic=True,
        )
        return reconcile_f0_retirement(
            connection, lock, anchor, operation, _installed_sources(installed, sources), attempt.source_hashes,
            resolved_target=target,
        )
    raise PlatformMigrationAdmissionError(_DAG)
