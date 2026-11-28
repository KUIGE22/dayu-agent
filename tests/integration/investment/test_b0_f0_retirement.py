"""在隔离 PostgreSQL 核对候选 F0 的原子回退和确认恢复。"""

from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_install_authority import bind_f0_install_authority
from dayu.investment.storage.migrations._f0_inverse_ddl import apply_f0_inverse_ddl
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import prepare_f0_first_upgrade_attempt
from dayu.investment.storage.migrations._f0_retire_authority import (
    prepare_f0_retirement,
    reconcile_f0_retirement,
    write_f0_retirement,
)
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_b0_f0_single_transaction import _install_components

pytestmark = pytest.mark.integration

_ACK_LOSS = "synthetic B5 COMMIT acknowledgement loss"
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"
_VERSION_CAS = "UPDATE ONLY public.alembic_version SET version_num=%s WHERE version_num=%s"


def _sources(direction: str) -> F0MigrationAttemptSources:
    """返回隔离夹具 direction 的四个固定源码身份，无额外异常。"""
    return F0MigrationAttemptSources(*(
        sha256(f"fixture {direction} {label}".encode()).hexdigest()
        for label in ("env", "callback", "oracle", "body")
    ))


@pytest.mark.parametrize("committed", (True, False), ids=("after-commit", "before-commit"))
def test_f0_retirement_replays_exact_committed_operation(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """在同根事务完成物理逆迁移和 R，按提交前后故障核对独立连接上的结果。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    install_op, retire_op, old_op = uuid4(), uuid4(), uuid4()
    install_sources, retire_sources = _sources("UP"), _sources("DOWN")
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            with writer.begin():
                lock = acquire_migration_lock(writer)
                baseline = capture_f0_baseline_receipt(writer, lock)
                attempt = prepare_f0_first_upgrade_attempt(writer, lock, anchor, install_op, install_sources)
                authority = bind_f0_install_authority(writer, lock, anchor, attempt, baseline)
                parents = _install_components(writer, lock, baseline, authority=authority)
            with writer.begin():
                prepare_f0_retirement(writer, acquire_migration_lock(writer), anchor, old_op, install_sources, retire_sources)
            with writer.begin():
                lock = acquire_migration_lock(writer)
                retirement = prepare_f0_retirement(writer, lock, anchor, retire_op, install_sources, retire_sources)
                arc = apply_f0_inverse_ddl(
                    writer, lock, anchor_path=anchor, installed_operation_id=install_op, source_hashes=install_sources,
                )
                assert [column.number for column in arc.attributes if column.dropped] == list(range(13, 27))
                assert writer.exec_driver_sql(_VERSION_CAS, (_PREDECESSOR, _F0_REVISION)).rowcount == 1
                retired = write_f0_retirement(writer, lock, retirement)
                assert retired.prior_receipt_id == retirement.history[-1].receipt_id
                assert retired.operation_id == retire_op and retired.top_xid8 == lock.top_xid8
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    write_f0_retirement(writer, lock, retirement)

                driver = writer.connection.driver_connection
                original_commit = engine.dialect.do_commit

                def lose_ack(connection: PoolProxiedConnection) -> None:
                    """仅在指定写者的提交边界注入失败。"""
                    if connection.driver_connection is not driver:
                        original_commit(connection)
                        return
                    if committed:
                        original_commit(connection)
                    raise OSError(_ACK_LOSS)

                with monkeypatch.context() as patch:
                    patch.setattr(engine.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                        writer.commit()
                writer.invalidate()

            with observer.begin():
                recovered = acquire_migration_lock(observer)
                assert recovered.backend_pid != lock.backend_pid and recovered.top_xid8 != lock.top_xid8
                event.listen(observer, "before_cursor_execute", _reject_ddl)
                try:
                    assert reconcile_f0_retirement(observer, recovered, anchor, retire_op, install_sources, retire_sources) == (
                        "COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED"
                    )
                finally:
                    event.remove(observer, "before_cursor_execute", _reject_ddl)
                history = read_locked_migration_authority_history(observer, recovered, carrier)
                assert history == ((*retirement.history, retired) if committed else retirement.history)
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    reconcile_f0_retirement(observer, recovered, anchor, retire_op, _sources("OTHER"), retire_sources)
                if committed:
                    assert read_f0_retired_arc(observer, recovered, carrier).catalog == arc
                    with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                        reconcile_f0_retirement(observer, recovered, anchor, old_op, install_sources, retire_sources)
                assert observer.exec_driver_sql(
                    "SELECT count(*) FROM dayu_platform.job_runs WHERE id=%s", (parents.job,),
                ).scalar_one() == 1

            if committed:
                with observer.begin():
                    observer.exec_driver_sql("GRANT UPDATE (ticker) ON dayu_platform.securities TO dayu_platform_audit")
            else:
                with observer.begin():
                    observer.exec_driver_sql("UPDATE dayu_platform.job_runs SET version=version+1 WHERE id=%s", (parents.job,))
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT), observer.begin():
                reconcile_f0_retirement(
                    observer, acquire_migration_lock(observer), anchor, retire_op, install_sources, retire_sources,
                )
    finally:
        engine.dispose()
