"""在 Alembic 的根事务内协调候选 0010 DDL、版本 CAS 与迁移回执。"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from alembic.runtime.migration import MigrationContext, MigrationInfo
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import _SOURCES
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_empty_start import capture_f0_empty_bridge, read_f0_empty_version_creation
from dayu.investment.storage.migrations._f0_install_authority import (
    F0InstallAuthorityWitness,
    bind_f0_install_authority,
    write_f0_install_authority,
)
from dayu.investment.storage.migrations._f0_inverse_ddl import apply_f0_inverse_ddl
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _DOWN_TARGETS, _LOWER_RETAINED, F0MigrationAttempt, F0MigrationAttemptSources,
)
from dayu.investment.storage.migrations._f0_migration_preimage import read_f0_migration_preimage
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import (
    prepare_f0_empty_upgrade_attempt,
    prepare_f0_retained_upgrade_attempt,
    prepare_f0_upgrade_attempt,
)
from dayu.investment.storage.migrations._f0_retire_authority import (
    F0RetirementBoundary,
    F0RetirementWitness,
    capture_f0_retirement_boundary,
    capture_f0_retirement_evidence_boundary,
    prepare_f0_retirement,
    write_f0_retirement,
)
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _RETAINED
from dayu.investment.storage.migrations._f0_reup_0006 import capture_f0_reup_0006_bridge, capture_f0_reup_evidence
from dayu.investment.storage.migrations._f0_reup_0007 import capture_f0_reup_bridge
from dayu.investment.storage.migrations._f0_upgrade_ddl import F0UpgradeDdlWitness, apply_f0_upgrade_ddl
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import AuthorityReceipt
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_CURRENT: ContextVar[F0AlembicOperation | None] = ContextVar("dayu_f0_alembic_operation", default=None)


@contextmanager
def f0_alembic_operation(operation: F0AlembicOperation) -> Iterator[None]:
    """在同一 Alembic 根事务中提供当前候选操作，离开时总是清理。"""
    if _CURRENT.get() is not None:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(operation.connection, operation.lock)
    token = _CURRENT.set(operation)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def current_f0_alembic_operation(connection: Connection | None) -> F0AlembicOperation | None:
    """只有绑定当前物理连接及根事务的候选回调能取到操作。"""
    operation = _CURRENT.get()
    if operation is not None:
        if connection is not operation.connection:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        assert_migration_lock(operation.connection, operation.lock)
    return operation


@dataclass(slots=True)
class F0AlembicOperation:
    """持有当前目标、源和根锁，在原生 Alembic CAS 后封存同一操作。"""

    connection: Connection
    lock: MigrationLockWitness
    anchor: Path
    operation_id: UUID
    target: str
    sources: F0MigrationAttemptSources
    installed_sources: F0MigrationAttemptSources | None = None
    retained_start: AuthorityReceipt | None = None
    retained_head: str | None = None
    empty_start: bool = False
    _start: F0MigrationAttempt | None = field(default=None, init=False)
    _bridge: F0BaselineReceipt | None = field(default=None, init=False)
    _recreated_evidence: bytes | None = field(default=None, init=False)
    _history_steps: int = field(default=0, init=False)
    _empty_version_oid: int | None = field(default=None, init=False)
    _installed: tuple[F0InstallAuthorityWitness, F0UpgradeDdlWitness] | None = field(default=None, init=False)
    _retiring: F0RetirementWitness | None = field(default=None, init=False)
    _boundary: F0RetirementBoundary | None = field(default=None, init=False)
    _retirement_target_applied: bool = field(default=False, init=False)
    _finished: bool = field(default=False, init=False)

    def prepare_start(self) -> None:
        """在运行冻结历史脚本之前同步 EMPTY 或 0007 的原尝试。"""
        if self.retained_start is None and not self.empty_start:
            return
        if self.target != _F0_REVISION or self._start is not None:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if self.empty_start:
            if self.retained_start is not None:
                raise PlatformMigrationAdmissionError(_CONFLICT)
            self._start = prepare_f0_empty_upgrade_attempt(
                self.connection, self.lock, self.anchor, self.operation_id, self.sources,
            )
            return
        if self.retained_start is None or self.retained_head not in {_RETAINED, _LOWER_RETAINED}:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        self._start = prepare_f0_retained_upgrade_attempt(
            self.connection, self.lock, self.anchor, self.operation_id, self.sources, expected_head=self.retained_head,
        )
        if self._start.trusted_prior_receipt_id != self.retained_start.receipt_id:
            raise PlatformMigrationAdmissionError(_CONFLICT)

    def upgrade(self) -> None:
        """在候选版本 CAS 前持久化 UP 尝试并安装原组件，任何失败传播给根事务。"""
        if self.target != _F0_REVISION or self._installed is not None or self._finished:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if self.retained_start is None and not self.empty_start:
            attempt, baseline = prepare_f0_upgrade_attempt(
                self.connection, self.lock, self.anchor, self.operation_id, self.sources, allow_retired=True,
            )
        elif self._start is not None and self._bridge is not None:
            attempt, baseline = self._start, self._bridge
        else:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        authority = bind_f0_install_authority(self.connection, self.lock, self.anchor, attempt, baseline)
        staged = apply_f0_upgrade_ddl(self.connection, self.lock, authority)
        self._installed = authority, staged

    def downgrade(self) -> None:
        """在 CAS 前持久化 DOWN 尝试并执行物理逆迁移，任何失败传播给根事务。"""
        if self.target not in _DOWN_TARGETS or self._retiring is not None or self._finished or self.installed_sources is None:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        self._retiring = prepare_f0_retirement(
            self.connection, self.lock, self.anchor, self.operation_id, self.installed_sources, self.sources,
            resolved_target=self.target,
        )
        apply_f0_inverse_ddl(
            self.connection, self.lock, anchor_path=self.anchor,
            installed_operation_id=self._retiring.history[-1].operation_id, source_hashes=self.installed_sources,
        )

    def after_version_apply(
        self, *, ctx: MigrationContext, step: MigrationInfo, heads: Collection[str],
    ) -> None:
        """在 Alembic 已更新版本行后写回执并核对真实目标。"""
        if self._finished or current_f0_alembic_operation(ctx.connection) is not self or step.is_stamp:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if self.empty_start and self._history_steps < len(_SOURCES):
            self._after_empty_history(step, heads)
            return
        if (
            step.is_upgrade and self.retained_head == _LOWER_RETAINED and step.up_revision_id == _RETAINED
            and step.down_revision_ids == (_LOWER_RETAINED,) and set(heads) == {_RETAINED}
        ):
            if (
                self.retained_start is None or self._start is None or self._recreated_evidence is not None
                or read_f0_migration_preimage(self.connection, self.lock, expected_head=_RETAINED)
                   != self._start.authority_preimage
            ):
                raise PlatformMigrationAdmissionError(_CONFLICT)
            self._recreated_evidence = capture_f0_reup_evidence(
                self.connection, self.lock, self._start.start_catalog_bytes, self.retained_start,
            )
            return
        if (
            step.is_upgrade and step.up_revision_id == _PREDECESSOR and step.down_revision_ids == (_RETAINED,)
            and set(heads) == {_PREDECESSOR}
        ):
            if self.retained_start is None or self._start is None or self._bridge is not None:
                raise PlatformMigrationAdmissionError(_CONFLICT)
            if self.retained_head == _LOWER_RETAINED:
                if self._recreated_evidence is None:
                    raise PlatformMigrationAdmissionError(_CONFLICT)
                self._bridge = capture_f0_reup_0006_bridge(
                    self.connection, self.lock, self._start.start_catalog_bytes, self.retained_start,
                    self._recreated_evidence,
                )
            else:
                self._bridge = capture_f0_reup_bridge(
                    self.connection, self.lock, self._start.start_catalog_bytes, self.retained_start,
                )
            return
        if step.is_upgrade and self._installed is not None and step.up_revision_id == _F0_REVISION and set(heads) == {self.target}:
            authority, staged = self._installed
            write_f0_install_authority(self.connection, self.lock, authority, staged.b1_private, staged.outcome_private)
            self._finished = True
            return
        if step.is_upgrade or self._retiring is None or self._retirement_target_applied:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if (
            step.up_revision_id == _F0_REVISION and step.down_revision_ids == (_PREDECESSOR,)
            and set(heads) == {_PREDECESSOR} and self._boundary is None
        ):
            if self.target == _PREDECESSOR:
                write_f0_retirement(self.connection, self.lock, self._retiring)
                self._finished = True
            else:
                self._boundary = capture_f0_retirement_boundary(self.connection, self.lock, self._retiring)
            return
        if (
            step.up_revision_id == _PREDECESSOR and self._boundary is not None
            and step.down_revision_ids == (_RETAINED,) and set(heads) == {_RETAINED}
        ):
            if self.target == _RETAINED:
                self._retirement_target_applied = True
                return
            if self.target == _LOWER_RETAINED:
                self._boundary = capture_f0_retirement_evidence_boundary(
                    self.connection, self.lock, self._retiring, self._boundary,
                )
                return
        if (
            self.target == _LOWER_RETAINED and self._boundary is not None
            and self._boundary.evidence_catalog_bytes is not None and step.up_revision_id == _RETAINED
            and step.down_revision_ids == (_LOWER_RETAINED,) and set(heads) == {_LOWER_RETAINED}
        ):
            self._retirement_target_applied = True
            return
        raise PlatformMigrationAdmissionError(_CONFLICT)

    def _after_empty_history(self, step: MigrationInfo, heads: Collection[str]) -> None:
        """逐步核对空库历史升级的真实 Alembic CAS，在 0008 读取原生 B。"""
        source = _SOURCES[self._history_steps]
        if (
            self._start is None or self._bridge is not None or not step.is_upgrade
            or step.up_revision_id != source.revision or set(heads) != {source.revision}
            or step.down_revision_ids != (() if source.down_revision is None else (source.down_revision,))
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if self._history_steps == 0:
            self._empty_version_oid = read_f0_empty_version_creation(self.connection, self.lock)
        self._history_steps += 1
        if self._history_steps == len(_SOURCES):
            self._bridge = capture_f0_empty_bridge(self.connection, self.lock, self._start.start_catalog_bytes)
            if self._bridge._baseline.version.relation_oid != self._empty_version_oid:
                raise PlatformMigrationAdmissionError(_CONFLICT)

    def require_finished(self) -> None:
        """拒绝未经过实际迁移脚本和 CAS 后回执的异常返回。"""
        if self._retirement_target_applied and self._retiring is not None and self._boundary is not None:
            write_f0_retirement(self.connection, self.lock, self._retiring, boundary=self._boundary)
            self._finished = True
        if not self._finished:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        assert_migration_lock(self.connection, self.lock)
