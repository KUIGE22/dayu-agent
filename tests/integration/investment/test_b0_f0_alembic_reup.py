"""隔离 PostgreSQL 上验证 R 后通过 Alembic 再安装并恢复提交确认。"""

from json import loads
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryFile
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_arc_slots import read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_migration_attempt import _PREVIOUS_ALEMBIC_SOURCES
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import (
    _read_anchor_identity,
    provision_migration_authority,
)
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import (
    _seed_pristine_parents,
    v2_cluster as v2_cluster,
)
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_b0_f0_single_transaction import _exercise_native_outcome

pytestmark = pytest.mark.integration

_ACK_LOSS = "synthetic re-up COMMIT acknowledgement loss"
_ADDED_SLOTS = """
SELECT a.attnum FROM pg_catalog.pg_attribute a
WHERE a.attrelid = 'dayu_platform.agent_run_correlations'::regclass
  AND a.attnum > 12 AND NOT a.attisdropped ORDER BY a.attnum
"""
_ARC_KEY = """
SELECT conkey FROM pg_catalog.pg_constraint
WHERE conrelid = 'dayu_platform.agent_run_correlations'::regclass AND conname = 'uq_arc_full_authority'
"""
_Q01_PARENT = """
SELECT confkey FROM pg_catalog.pg_constraint
WHERE conrelid = 'dayu_platform.agent_run_outcome_commits'::regclass AND conname = 'fk_generic_outcome_correlation'
"""


def _retire_using_previous_release(tmp_path: Path, v2_cluster: PlatformCluster, anchor: Path) -> None:
    """在同一隔离数据库用真实 f9658b9 进程生成旧版 R。"""
    root = _ALEMBIC_INI.parent
    previous = tmp_path / "f9658b9"
    previous.mkdir()
    with TemporaryFile() as archive:
        run(
            ["git", "archive", "f9658b9", "dayu", "alembic.ini"], cwd=root, stdout=archive, check=True,
        )
        archive.seek(0)
        run(["tar", "-xf", "-"], cwd=previous, stdin=archive, check=True)
    script = """
import sys
from uuid import uuid4
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from pathlib import Path

anchor, dsn = sys.stdin.read().splitlines()
engine = create_engine(dsn, hide_parameters=True)
with engine.connect() as connection:
    provision_migration_authority(connection, Path(anchor))
    config = Config('alembic.ini', ini_section='shadow_f0', attributes={'connection': connection})
    config.attributes['dayu_migration_operation'] = uuid4()
    command.upgrade(config, '0010_agent_run_outcomes')
    config.attributes['dayu_migration_operation'] = uuid4()
    command.downgrade(config, '0008_candidate_intake')
engine.dispose()
"""
    result = run(
        [sys.executable, "-B", "-c", script], input=f"{anchor}\n{v2_cluster.bootstrap_dsn}\n",
        cwd=previous, text=True, capture_output=True, check=False,
    )
    assert result.returncode == 0, "frozen predecessor migration failed"


def test_alembic_reup_admits_frozen_previous_release(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用真实前代 R 验证源升级，先读原 DOWN 回执再从它写入新 I。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    _retire_using_previous_release(tmp_path, v2_cluster, anchor)
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            with connection.begin():
                retired = read_locked_migration_authority_history(
                    connection, acquire_migration_lock(connection), _read_anchor_identity(anchor),
                )
                assert tuple(row.node for row in retired) == tuple("PBFEIR")
                catalog = loads(retired[-1].after_catalog)
                assert catalog["sources_at_retirement"] == _PREVIOUS_ALEMBIC_SOURCES.receipt_fields()
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": connection, _RECONCILE: retired[-1].operation_id,
            })
            command.downgrade(config, _PREDECESSOR)
            assert config.attributes[_RESULT] == "COMMITTED"
            del config.attributes[_RECONCILE]
            config.attributes[_OPERATION] = uuid4()
            command.upgrade(config, _F0_REVISION)
            with connection.begin():
                history = read_locked_migration_authority_history(
                    connection, acquire_migration_lock(connection), _read_anchor_identity(anchor),
                )
                assert history[:-4] == retired
                assert history[-4].prior_receipt_id == retired[-1].receipt_id
                assert tuple(connection.exec_driver_sql(_ADDED_SLOTS).scalars()) == tuple(range(27, 41))
            config.attributes[_OPERATION] = uuid4()
            command.downgrade(config, _PREDECESSOR)
            with connection.begin():
                connection.exec_driver_sql(
                    "ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN synthetic_wrong_slot integer"
                )
                connection.exec_driver_sql(
                    "ALTER TABLE dayu_platform.agent_run_correlations DROP COLUMN synthetic_wrong_slot RESTRICT"
                )
            rejected_op = uuid4()
            config.attributes[_OPERATION] = rejected_op
            event.listen(connection, "before_cursor_execute", _reject_ddl)
            try:
                with pytest.raises(
                    PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$",
                ):
                    command.upgrade(config, _F0_REVISION)
            finally:
                event.remove(connection, "before_cursor_execute", _reject_ddl)
            assert not (directory / "attempts" / f"{rejected_op}.json").exists()
    finally:
        engine.dispose()


@pytest.mark.parametrize("committed", (True, False), ids=("reup-after-commit", "reup-before-commit"))
def test_alembic_reup_replays_exact_r_frontier(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """验证同库真实 P→I→R→I、提交故障、槽位和角色来源。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    install_op, retire_op, reup_op = uuid4(), uuid4(), uuid4()
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": writer})
            config.attributes[_OPERATION] = install_op
            command.upgrade(config, _F0_REVISION)
            config.attributes[_OPERATION] = retire_op
            command.downgrade(config, _PREDECESSOR)
            with observer.begin():
                lock = acquire_migration_lock(observer)
                retired = read_locked_migration_authority_history(observer, lock, carrier)
                assert tuple(row.node for row in retired) == tuple("PBFEIR")
                assert len(read_f0_retired_arc(observer, lock, carrier).catalog.attributes) == 26
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """仅在再升级写者的实际提交边界模拟确认丢失。"""
                if connection.driver_connection is not driver:
                    original_commit(connection)
                    return
                if committed:
                    original_commit(connection)
                raise OSError(_ACK_LOSS)

            config.attributes[_OPERATION] = reup_op
            with monkeypatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                    command.upgrade(config, _F0_REVISION)
            writer.invalidate()
            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _RECONCILE: reup_op,
            })
            command.upgrade(readback, _F0_REVISION)
            assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
            with observer.begin():
                lock = acquire_migration_lock(observer)
                history = read_locked_migration_authority_history(observer, lock, carrier)
                if not committed:
                    assert history == retired
                    assert observer.exec_driver_sql(_ADDED_SLOTS).all() == []
                else:
                    assert history[:-4] == retired and tuple(row.node for row in history[-4:]) == tuple("BFEI")
                    assert history[-4].prior_receipt_id == retired[-1].receipt_id
                    assert {row.operation_id for row in history[-4:]} == {reup_op}
                    assert {row.object_oid for row in history[-3:-1]}.isdisjoint(
                        row.object_oid for row in retired if row.node in {"F", "E"}
                    )
                    assert tuple(observer.exec_driver_sql(_ADDED_SLOTS).scalars()) == tuple(range(27, 41))
                    assert observer.exec_driver_sql(_ARC_KEY).scalar_one() == [2, 3, 1, 6, 27, 28, 29]
                    assert observer.exec_driver_sql(_Q01_PARENT).scalar_one() == [2, 3, 1, 6, 27, 28, 29]
            readback.attributes[_RECONCILE] = install_op
            with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"):
                command.upgrade(readback, _F0_REVISION)
            del readback.attributes[_RECONCILE]
            if committed:
                # 稀疏槽先经第二次真实逆迁移再安装，随后用原 B1/O01 实际写入和独立读回。
                config.attributes["connection"] = observer
                config.attributes[_OPERATION] = uuid4()
                command.downgrade(config, _PREDECESSOR)
                with observer.begin():
                    slots = read_f0_retired_arc(observer, acquire_migration_lock(observer), carrier).catalog
                    assert len(slots.attributes) == 40 and len(slots.live()) == 12
                config.attributes[_OPERATION] = uuid4()
                command.upgrade(config, _F0_REVISION)
                with observer.begin():
                    assert tuple(observer.exec_driver_sql(_ADDED_SLOTS).scalars()) == tuple(range(41, 55))
                    parents = _seed_pristine_parents(observer)
                _exercise_native_outcome(v2_cluster, parents)
    finally:
        engine.dispose()
