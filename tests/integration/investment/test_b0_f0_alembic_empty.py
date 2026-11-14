"""隔离 PostgreSQL 验收锚定空库经原八份迁移到候选 0010。"""

from collections.abc import Iterator
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_empty_start import _CATALOG, _EMPTY
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster, _cleanup_cluster, _start_cluster
from tests.integration.investment.test_b0_f0_alembic_retire_0007 import _STATES
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_FAULT = "synthetic EMPTY migration fault"
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"
_ABSENT = """
SELECT pg_catalog.to_regclass('public.alembic_version') IS NULL,
       pg_catalog.to_regnamespace('dayu_platform') IS NULL,
       NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname IN (
           'dayu_platform_app', 'dayu_platform_audit', 'dayu_platform_function_owner', 'dayu_platform_system_executor'
       ))
"""


@pytest.fixture
def empty_cluster() -> Iterator[PlatformCluster]:
    """启动全新的隔离 PG16，退出时按本用例拥有者清理。"""
    cluster = _start_cluster()
    try:
        yield cluster
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


@pytest.mark.parametrize("committed", (True, False), ids=("after-commit", "after-0008"))
def test_candidate_upgrade_from_empty(
    empty_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """验证真实 DDL/CAS 前的尝试、同根锁和独立提交恢复。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    operation = uuid4()
    attempt_path = directory / "attempts" / f"{operation}.json"
    engine = create_engine(empty_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": writer, _OPERATION: operation})
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection
            attempt_bytes: list[bytes] = []
            identities: list[tuple[int, str]] = []

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """让数据库真实提交，再从写者连接模拟确认丢失。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError(_FAULT)

            def observe_boundary(
                connection: Connection, cursor: DBAPICursor, statement: str,
                parameters: SqlParameters, context: ExecutionContext, executemany: bool,
            ) -> None:
                """在版本表及候选对象首次写入前核对原像和可见性。"""
                del cursor, parameters, context, executemany
                sql = statement.lstrip()
                if sql.startswith("CREATE TABLE public.alembic_version"):
                    attempt_bytes.append(attempt_path.read_bytes())
                    attempt = loads(attempt_bytes[0])
                    assert attempt["admitted_start_state"] == {"head": _EMPTY, "version_table_present": False}
                    assert attempt["trusted_prior_receipt_id"] == str(carrier.receipt_id)
                    assert all(not rows for rows in attempt["authority_preimage"].values())
                elif sql.startswith("CREATE OR REPLACE FUNCTION dayu_platform.job_leases_single_release()"):
                    assert connection.exec_driver_sql("SELECT version_num FROM ONLY public.alembic_version").scalar_one() == _PREDECESSOR
                    with observer.begin():
                        assert tuple(observer.exec_driver_sql(_ABSENT).one()) == (True, True, True)
                    if not committed:
                        raise OSError(_FAULT)
                else:
                    return
                pid, xid = connection.exec_driver_sql(
                    "SELECT pg_catalog.pg_backend_pid(), pg_catalog.pg_current_xact_id()::pg_catalog.text"
                ).one()
                identities.append((pid, xid))

            event.listen(writer, "before_cursor_execute", observe_boundary)
            try:
                with monkeypatch.context() as patch:
                    if committed:
                        patch.setattr(engine.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=f"^{_FAULT}$"):
                        command.upgrade(config, _F0_REVISION)
            finally:
                event.remove(writer, "before_cursor_execute", observe_boundary)
            assert len(attempt_bytes) == 1 and attempt_path.read_bytes() == attempt_bytes[0]
            assert len(set(identities)) == 1 and len(identities) == (2 if committed else 1)
            if committed:
                writer.invalidate()
            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _RECONCILE: operation,
            })
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.upgrade(readback, _F0_REVISION)
                assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
                del readback.attributes[_RECONCILE]
                command.current(readback)
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            with observer.begin():
                history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in history) == tuple("PBFEI" if committed else "P")
                if committed:
                    assert {(row.backend_pid, row.top_xid8) for row in history[1:]} == {identities[0]}
                    assert loads(history[-1].after_catalog)["attempt_sha256"] == sha256(attempt_bytes[0]).hexdigest()
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_F0_REVISION, True, True, 2)
                else:
                    assert tuple(observer.exec_driver_sql(_ABSENT).one()) == (True, True, True)
    finally:
        engine.dispose()


def test_candidate_empty_refuses_preexisting_empty_version_table(
    empty_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """即使版本表无行，空库路由也拒绝已有表且不创建 attempt。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    engine = create_engine(empty_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer:
            provision_migration_authority(writer, anchor)
            with writer.begin():
                writer.exec_driver_sql("CREATE TABLE public.alembic_version (version_num varchar(32) PRIMARY KEY)")
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: uuid4(),
            })
            event.listen(writer, "before_cursor_execute", _reject_ddl)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    command.upgrade(config, _F0_REVISION)
            finally:
                event.remove(writer, "before_cursor_execute", _reject_ddl)
            assert not (directory / "attempts").exists()
            with writer.begin():
                assert tuple(writer.exec_driver_sql(_ABSENT).one()) == (False, True, True)
                assert writer.exec_driver_sql("SELECT count(*) FROM ONLY public.alembic_version").scalar_one() == 0
    finally:
        engine.dispose()


def test_candidate_empty_refuses_version_table_created_after_preflight(
    empty_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """另一个连接越过协作锁创建版本表时，本根事务回滚到 P。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    operation = uuid4()
    engine = create_engine(empty_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as other:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: operation,
            })
            foreign_oids: list[int] = []

            def add_foreign_version_table(
                connection: Connection, cursor: DBAPICursor, statement: str,
                parameters: SqlParameters, context: ExecutionContext, executemany: bool,
            ) -> None:
                """在 EMPTY 查询快照结束后抢先创建外部版本表。"""
                del connection, cursor, parameters, context, executemany
                if statement != _CATALOG:
                    return
                with other.begin():
                    other.exec_driver_sql("CREATE TABLE public.alembic_version (version_num varchar(32) PRIMARY KEY)")
                    oid = other.exec_driver_sql(
                        "SELECT 'public.alembic_version'::pg_catalog.regclass::pg_catalog.oid::pg_catalog.int8"
                    ).scalar_one()
                    foreign_oids.append(oid)

            event.listen(writer, "after_cursor_execute", add_foreign_version_table)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    command.upgrade(config, _F0_REVISION)
            finally:
                event.remove(writer, "after_cursor_execute", add_foreign_version_table)
            assert len(foreign_oids) == 1
            assert (directory / "attempts" / f"{operation}.json").is_file()
            with other.begin():
                history = read_locked_migration_authority_history(other, acquire_migration_lock(other), carrier)
                assert tuple(row.node for row in history) == ("P",)
                assert tuple(other.exec_driver_sql(_ABSENT).one()) == (False, True, True)
                assert other.exec_driver_sql("SELECT count(*) FROM ONLY public.alembic_version").scalar_one() == 0
                assert other.exec_driver_sql(
                    "SELECT 'public.alembic_version'::pg_catalog.regclass::pg_catalog.oid::pg_catalog.int8"
                ).scalar_one() == foreign_oids[0]
    finally:
        engine.dispose()
