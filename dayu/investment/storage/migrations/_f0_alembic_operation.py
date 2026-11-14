"""在 Alembic 的根事务内协调候选 0010 DDL、版本 CAS 与迁移回执。"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from alembic.runtime.migration import MigrationContext, MigrationInfo
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_install_authority import (
    F0InstallAuthorityWitness,
    bind_f0_install_authority,
    write_f0_install_authority,
)
from dayu.investment.storage.migrations._f0_inverse_ddl import apply_f0_inverse_ddl
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import prepare_f0_first_upgrade_attempt
from dayu.investment.storage.migrations._f0_retire_authority import (
    F0RetirementWitness,
    prepare_f0_retirement,
    write_f0_retirement,
)
from dayu.investment.storage.migrations._f0_upgrade_ddl import F0UpgradeDdlWitness, apply_f0_upgrade_ddl
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"


@dataclass(slots=True)
class F0AlembicOperation:
    """持有当前目标、源和根锁，在原生 Alembic CAS 后封存同一操作。"""

    connection: Connection
    lock: MigrationLockWitness
    anchor: Path
    operation_id: UUID
    target: str
    sources: F0MigrationAttemptSources
    _installed: tuple[F0InstallAuthorityWitness, F0UpgradeDdlWitness] | None = field(default=None, init=False)
    _retiring: F0RetirementWitness | None = field(default=None, init=False)
    _finished: bool = field(default=False, init=False)

    def upgrade(self) -> None:
        """在候选版本 CAS 前持久化 UP 尝试并安装原组件，任何失败传播给根事务。"""
        if self.target != _F0_REVISION or self._installed is not None or self._finished:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        attempt = prepare_f0_first_upgrade_attempt(
            self.connection, self.lock, self.anchor, self.operation_id, self.sources,
        )
        baseline = capture_f0_baseline_receipt(self.connection, self.lock)
        authority = bind_f0_install_authority(self.connection, self.lock, self.anchor, attempt, baseline)
        staged = apply_f0_upgrade_ddl(self.connection, self.lock, authority)
        self._installed = authority, staged

    def downgrade(self) -> None:
        """在 CAS 前持久化 DOWN 尝试并执行物理逆迁移，任何失败传播给根事务。"""
        if self.target != _PREDECESSOR or self._retiring is not None or self._finished:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        self._retiring = prepare_f0_retirement(
            self.connection, self.lock, self.anchor, self.operation_id, self.sources, self.sources,
        )
        apply_f0_inverse_ddl(
            self.connection, self.lock, anchor_path=self.anchor,
            installed_operation_id=self._retiring.history[-1].operation_id, source_hashes=self.sources,
        )

    def after_version_apply(
        self, *, ctx: MigrationContext, step: MigrationInfo, heads: Collection[str],
        run_args: Mapping[str, F0AlembicOperation],
    ) -> None:
        """在 Alembic 已更新版本行后写回执并核对真实目标。"""
        if (
            self._finished or ctx.connection is not self.connection or run_args.get("f0") is not self
            or step.is_stamp or step.up_revision_id != _F0_REVISION or set(heads) != {self.target}
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        assert_migration_lock(self.connection, self.lock)
        if step.is_upgrade and self._installed is not None:
            authority, staged = self._installed
            write_f0_install_authority(self.connection, self.lock, authority, staged.b1_private, staged.outcome_private)
        elif not step.is_upgrade and self._retiring is not None:
            write_f0_retirement(self.connection, self.lock, self._retiring)
        else:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        self._finished = True

    def require_finished(self) -> None:
        """拒绝未经过实际迁移脚本和 CAS 后回执的异常返回。"""
        if not self._finished:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        assert_migration_lock(self.connection, self.lock)
