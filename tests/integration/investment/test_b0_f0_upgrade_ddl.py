"""在隔离 PG16.14 从原 0008 执行实际 F0 升级入口。"""

from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import DivisionByZero
from sqlalchemy import create_engine, event
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations import _f0_upgrade_ddl as upgrade
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_install_authority import (
    bind_f0_install_authority,
    write_f0_install_authority,
)
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import prepare_f0_first_upgrade_attempt
from dayu.investment.storage.migrations._f0_reconcile_install import reconcile_f0_first_upgrade
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import (
    _Parents,
    _seed_pristine_parents,
    v2_cluster as v2_cluster,
)
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_b0_f0_single_transaction import (
    _ENDPOINT_COUNTS,
    _PREDECESSOR,
    _exercise_native_outcome,
)

pytestmark = pytest.mark.integration

_SOURCES = F0MigrationAttemptSources(*(
    sha256(label.encode()).hexdigest() for label in ("fixture env", "product callback", "fixture oracle", "product sql")
))


@pytest.mark.parametrize("case", ("commit", "late-failure", "source-drift", "attempt-drift"))
def test_f0_product_upgrade_ddl(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    """覆盖真实提交、后置异常回滚和首次 DDL 前的封存输入拒绝。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    operation = uuid4()
    parents: _Parents | None = None
    bootstrap = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with bootstrap.connect() as installer, bootstrap.connect() as observer:
            provision_migration_authority(installer, anchor)
            with installer.begin() as transaction:
                lock = acquire_migration_lock(installer)
                baseline = capture_f0_baseline_receipt(installer, lock)
                attempt = prepare_f0_first_upgrade_attempt(installer, lock, anchor, operation, _SOURCES)
                authority = bind_f0_install_authority(installer, lock, anchor, attempt, baseline)
                if case in ("source-drift", "attempt-drift"):
                    path = directory / "attempts" / f"{operation}.json"
                    raw = path.read_bytes()
                    if case == "source-drift":
                        monkeypatch.setattr(upgrade, "_CREATE_OUTCOME_ROUTINES", "-- changed literal")
                    else:
                        path.write_bytes(raw + b" ")
                    event.listen(installer, "before_cursor_execute", _reject_ddl)
                    try:
                        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_"):
                            upgrade.apply_f0_upgrade_ddl(installer, lock, authority)
                    finally:
                        event.remove(installer, "before_cursor_execute", _reject_ddl)
                    if case == "attempt-drift":
                        path.write_bytes(raw)
                    transaction.rollback()
                else:
                    witness = upgrade.apply_f0_upgrade_ddl(installer, lock, authority)
                    assert tuple(installer.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (4, 2, True, 26)
                    assert installer.exec_driver_sql("SELECT version_num FROM ONLY public.alembic_version").scalar_one() == (
                        _PREDECESSOR
                    )
                    with observer.begin():
                        assert tuple(observer.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (0, 0, False, 12)
                    if case == "late-failure":
                        with pytest.raises(DBAPIError) as rejected:
                            installer.exec_driver_sql("SELECT 1 / 0")
                        assert isinstance(rejected.value.orig, DivisionByZero)
                        transaction.rollback()
                    else:
                        assert installer.exec_driver_sql(
                            "UPDATE ONLY public.alembic_version SET version_num=%s WHERE version_num=%s",
                            (_F0_REVISION, _PREDECESSOR),
                        ).rowcount == 1
                        receipts = write_f0_install_authority(
                            installer, lock, authority, witness.b1_private, witness.outcome_private,
                        )
                        assert tuple(receipt.node for receipt in receipts) == ("B", "F", "E", "I")
                        parents = _seed_pristine_parents(installer)
            with observer.begin():
                lock = acquire_migration_lock(observer)
                actual = reconcile_f0_first_upgrade(observer, lock, anchor, operation, _SOURCES)
                assert actual == ("COMMITTED" if case == "commit" else "NOT_COMMITTED_RETRY_ALLOWED")
                assert tuple(observer.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (
                    (4, 2, True, 26) if case == "commit" else (0, 0, False, 12)
                )
            if case == "commit":
                assert parents is not None
                _exercise_native_outcome(v2_cluster, parents)
    finally:
        bootstrap.dispose()
