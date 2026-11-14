"""隔离 PostgreSQL 上验证实际 Alembic 候选迁移、CAS 与确认恢复。"""

from argparse import Namespace
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations import _f0_upgrade_ddl
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_arc_slots import read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl

pytestmark = pytest.mark.integration

_ACK_LOSS = "synthetic Alembic COMMIT acknowledgement loss"
_DAG = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_ANCHOR = "^MIGRATION_AUTHORITY_ANCHOR_REQUIRED$"


@pytest.mark.parametrize("committed", (True, False), ids=("up-after-commit", "up-before-commit"))
def test_alembic_candidate_upgrade_ack_loss(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """通过真实升级入口注入提交前后故障，从另一连接仅按原 UUID 恢复。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    operation = uuid4()
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: operation,
            })
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """只在当前写者的提交边界注入合成异常。"""
                if connection.driver_connection is not driver:
                    original_commit(connection)
                    return
                if committed:
                    original_commit(connection)
                raise OSError(_ACK_LOSS)

            with monkeypatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                    command.upgrade(config, "head")
            writer.invalidate()
            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": observer})
            readback.cmd_opts = Namespace(x=[f"{_RECONCILE}={operation}"])
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.upgrade(readback, _F0_REVISION)
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
            with observer.begin():
                history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in history) == (tuple("PBFEI") if committed else ("P",))
                if committed:
                    assert history[-1].operation_id == operation
    finally:
        engine.dispose()


@pytest.mark.parametrize("committed_down", (True, False), ids=("down-after-commit", "down-before-commit"))
def test_alembic_candidate_installs_retires_and_reconciles_exact_operation(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed_down: bool,
) -> None:
    """真实 Alembic 执行相邻迁移。独立连接验证版本、回执和提交前后确认。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": writer})
            install_op, retire_op = uuid4(), uuid4()
            config.cmd_opts = Namespace(x=[f"{_OPERATION}={install_op}"])
            command.upgrade(config, "head")
            assert not writer.in_transaction() and not writer.closed
            with observer.begin():
                history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in history) == ("P", "B", "F", "E", "I")
                assert history[-1].operation_id == install_op
                assert observer.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == _F0_REVISION
            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _RECONCILE: install_op,
            })
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.upgrade(readback, _F0_REVISION)
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            assert readback.attributes[_RESULT] == "COMMITTED"
            with monkeypatch.context() as patch:
                patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
                with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR):
                    command.upgrade(readback, _F0_REVISION)
            assert _RESULT not in readback.attributes
            config.cmd_opts = None
            command.current(config)
            command.upgrade(config, "head")
            config.attributes[_OPERATION] = retire_op
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """只改变当前写者的真实提交确认。"""
                if connection.driver_connection is not driver:
                    original_commit(connection)
                    return
                if committed_down:
                    original_commit(connection)
                raise OSError(_ACK_LOSS)

            with monkeypatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                    command.downgrade(config, _PREDECESSOR)
            writer.invalidate()
            readback.attributes[_RECONCILE] = retire_op
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.downgrade(readback, _PREDECESSOR)
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            assert readback.attributes[_RESULT] == ("COMMITTED" if committed_down else "NOT_COMMITTED_RETRY_ALLOWED")
            with observer.begin():
                lock = acquire_migration_lock(observer)
                recovered = read_locked_migration_authority_history(observer, lock, carrier)
                if committed_down:
                    assert recovered[:-1] == history and recovered[-1].operation_id == retire_op
                    assert recovered[-1].node == "R" and len(read_f0_retired_arc(observer, lock, carrier).catalog.live()) == 12
                else:
                    assert recovered == history
            del readback.attributes[_RECONCILE]
            command.current(readback)
    finally:
        engine.dispose()


def test_alembic_candidate_requires_exact_profile_anchor_and_request(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缺锚、非法目标、伪造版本和重复 UUID 均在候选 DDL 前拒绝。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer:
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": writer})
            event.listen(writer, "before_cursor_execute", _reject_ddl)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=_ANCHOR):
                    command.upgrade(config, "head")
            finally:
                event.remove(writer, "before_cursor_execute", _reject_ddl)
            provision_migration_authority(writer, anchor)
            monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
            operation = uuid4()
            event.listen(writer, "before_cursor_execute", _reject_ddl)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.upgrade(config, "head")
                config.attributes[_OPERATION] = operation
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.stamp(config, _F0_REVISION)
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.downgrade(config, "base")
                config.cmd_opts = Namespace(x=[f"{_OPERATION}={operation}"])
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.upgrade(config, "head")
                historical = Config(str(_ALEMBIC_INI), attributes={"connection": writer, _RECONCILE: operation})
                historical.set_main_option("script_location", str(_ALEMBIC_INI.parent / "dayu/investment/storage/migrations"))
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.downgrade(historical, "base")
            finally:
                event.remove(writer, "before_cursor_execute", _reject_ddl)
            assert not (directory / "attempts").exists()
            with writer.begin():
                assert writer.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == _PREDECESSOR
    finally:
        engine.dispose()


def test_alembic_candidate_rejects_replaced_loaded_helper(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """磁盘文件保持固定，但替换已加载升级函数，真实入口须在执行 DDL 前拒绝。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer:
            provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: uuid4(),
            })
            monkeypatch.setattr(_f0_upgrade_ddl, "apply_f0_upgrade_ddl", _reject_ddl)
            event.listen(writer, "before_cursor_execute", _reject_ddl)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.upgrade(config, "head")
            finally:
                event.remove(writer, "before_cursor_execute", _reject_ddl)
            assert not (directory / "attempts").exists()
    finally:
        engine.dispose()
