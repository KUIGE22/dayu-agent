"""隔离 PostgreSQL 上验证实际 Alembic 候选迁移、CAS 与确认恢复。"""

from argparse import Namespace
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from sqlalchemy import Connection, create_engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations import _f0_parent_security, _f0_upgrade_ddl
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_arc_slots import read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_correlation_v2 import F0CorrelationV2InstalledWitness
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import (
    _SELECT as _SELECT_AUTHORITY_RECEIPTS,
    read_locked_migration_authority_history,
)
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_ACK_LOSS = "synthetic Alembic COMMIT acknowledgement loss"
_DAG = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_ANCHOR = "^MIGRATION_AUTHORITY_ANCHOR_REQUIRED$"
_POLICY_OID = """
SELECT oid FROM pg_catalog.pg_policy
WHERE polrelid = 'dayu_platform.organizations'::regclass AND polname = 'f0_parent_owner_lock_only_v1'
"""
_POLICY_ALTER = "ALTER POLICY f0_parent_owner_lock_only_v1 ON dayu_platform.organizations "
_ORG_LOCK = """
SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_locks
    WHERE pid = %s AND relation = 'dayu_platform.organizations'::regclass
      AND locktype = 'relation' AND granted AND mode = 'AccessShareLock'
)
"""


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


def _omit_parent_lock_projection(witness: F0CorrelationV2InstalledWitness) -> dict[str, JsonValue]:
    """模拟加载的回执方法丢弃四项策略投影；不改磁盘源码。"""
    return {"b1": {"database_oid": witness.database_oid}}


@pytest.mark.parametrize("drift", ("upgrade-helper", "sql-tuple", "receipt-method"))
def test_alembic_candidate_rejects_replaced_loaded_helper(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drift: str,
) -> None:
    """磁盘固定且实际加载升级函数、SQL 或回执投影漂移，真实入口须于 DDL 前拒绝。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: uuid4(),
            })
            anchor_bytes = anchor.read_bytes()
            if drift == "upgrade-helper":
                monkeypatch.setattr(_f0_upgrade_ddl, "apply_f0_upgrade_ddl", _reject_ddl)
            elif drift == "sql-tuple":
                monkeypatch.setattr(_f0_parent_security, "_LOCK_ONLY_DDL", (
                    *_f0_parent_security._LOCK_ONLY_DDL,
                    "COMMENT ON TABLE dayu_platform.organizations IS 'synthetic drift';",
                ))
            else:
                monkeypatch.setattr(F0CorrelationV2InstalledWitness, "receipt_fields", _omit_parent_lock_projection)
            event.listen(writer, "before_cursor_execute", _reject_ddl)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                    command.upgrade(config, "head")
            finally:
                event.remove(writer, "before_cursor_execute", _reject_ddl)
            assert not (directory / "attempts").exists()
            assert anchor.read_bytes() == anchor_bytes
            with writer.begin():
                assert writer.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == _PREDECESSOR
                assert writer.exec_driver_sql(_POLICY_OID).scalar_one_or_none() is None
                assert writer.exec_driver_sql("""
                    SELECT pg_catalog.obj_description('dayu_platform.organizations'::regclass,'pg_class')
                """).scalar_one_or_none() != "synthetic drift"
                history = read_locked_migration_authority_history(writer, acquire_migration_lock(writer), carrier)
                assert tuple(row.node for row in history) == ("P",)
    finally:
        engine.dispose()


def test_alembic_committed_readback_holds_organization_policy_lock(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实提交后用两连接证明组织策略的双向锁冲突和已提交同 OID 漂移拒绝。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    operation = uuid4()
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: operation,
            })
            command.upgrade(config, _F0_REVISION)
            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _RECONCILE: operation,
            })
            attempt_path = directory / "attempts" / f"{operation}.json"
            before_bytes = (anchor.read_bytes(), attempt_path.read_bytes())
            with observer.begin():
                pid = observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                policy_oid = observer.exec_driver_sql(_POLICY_OID).scalar_one()
                history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in history) == tuple("PBFEI")
                receipt_query = _SELECT_AUTHORITY_RECEIPTS + " ORDER BY receipt_id"
                stored_receipts = observer.exec_driver_sql(receipt_query).all()
            mutations = ("WITH CHECK (true)", "TO dayu_platform_app")
            observed: list[str] = []

            def alter_after_definition(
                connection: Connection, cursor: DBAPICursor, statement: str,
                parameters: SqlParameters, context: ExecutionContext, executemany: bool,
            ) -> None:
                """目录定义 SELECT 已结束且回执尚未重算时检查原生锁，SQLSTATE 不符时抛断言。"""
                del connection, cursor, parameters, context, executemany
                if "pg_get_expr(p.polwithcheck" not in statement or "f0_parent_owner_lock_only_v1" not in statement:
                    return
                for mutation in mutations:
                    with writer.begin():
                        assert writer.exec_driver_sql(_ORG_LOCK, (pid,)).scalar_one() is True
                        writer.exec_driver_sql("SET LOCAL lock_timeout = '150ms'")
                        with pytest.raises(DBAPIError) as blocked, writer.begin_nested():
                            writer.exec_driver_sql(_POLICY_ALTER + mutation)
                        assert isinstance(blocked.value.orig, errors.LockNotAvailable)
                        assert blocked.value.orig.sqlstate == "55P03"
                    observed.append(mutation)

            event.listen(observer, "after_cursor_execute", alter_after_definition)
            try:
                command.upgrade(readback, _F0_REVISION)
            finally:
                event.remove(observer, "after_cursor_execute", alter_after_definition)
            assert readback.attributes[_RESULT] == "COMMITTED"
            assert observed == list(mutations)

            for mutation, restore, diagnostic in zip(
                mutations,
                ("WITH CHECK (false)", "TO dayu_platform_function_owner"),
                ("F0 parent security catalog drift", "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"),
                strict=True,
            ):
                with writer.begin() as in_flight:
                    writer.exec_driver_sql(_POLICY_ALTER + mutation)
                    with pytest.raises(DBAPIError) as blocked:
                        command.upgrade(readback, _F0_REVISION)
                    assert isinstance(blocked.value.orig, errors.LockNotAvailable)
                    assert blocked.value.orig.sqlstate == "55P03"
                    assert _RESULT not in readback.attributes
                    in_flight.rollback()
                command.upgrade(readback, _F0_REVISION)
                assert readback.attributes[_RESULT] == "COMMITTED"
                with writer.begin():
                    writer.exec_driver_sql(_POLICY_ALTER + mutation)
                    assert writer.exec_driver_sql(_POLICY_OID).scalar_one() == policy_oid
                with pytest.raises(
                    PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$",
                ) as rejected:
                    command.upgrade(readback, _F0_REVISION)
                assert str(rejected.value.__cause__) == diagnostic
                assert _RESULT not in readback.attributes
                with writer.begin():
                    writer.exec_driver_sql(_POLICY_ALTER + restore)
                command.upgrade(readback, _F0_REVISION)
                assert readback.attributes[_RESULT] == "COMMITTED"

            with writer.begin():
                writer.exec_driver_sql("DROP POLICY f0_parent_owner_lock_only_v1 ON dayu_platform.organizations RESTRICT")
                writer.exec_driver_sql(_f0_parent_security.read_f0_parent_lock_only_ddl()[0])
                assert writer.exec_driver_sql(_POLICY_OID).scalar_one() != policy_oid
            with pytest.raises(
                PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$",
            ):
                command.upgrade(readback, _F0_REVISION)
            assert _RESULT not in readback.attributes
            assert (anchor.read_bytes(), attempt_path.read_bytes()) == before_bytes
            with observer.begin():
                # 原始回执列仍可逐项比对，完整恢复入口已拒绝实际目录的 OID 漂移。
                assert observer.exec_driver_sql(receipt_query).all() == stored_receipts
    finally:
        engine.dispose()
