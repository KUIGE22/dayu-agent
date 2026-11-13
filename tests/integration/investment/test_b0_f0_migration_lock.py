"""在隔离 PostgreSQL 验证数据库迁移事务锁的真实争用和身份。"""

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from tests.integration.investment.conftest import _alembic_config
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_BUSY = "MIGRATION_RUN_ALREADY_ACTIVE"
_IDENTITY_INVALID = "MIGRATION_LOCK_IDENTITY_INVALID"
_DRIVER_NOT_IDLE = "MIGRATION_DRIVER_NOT_IDLE"
_KEYS = "1145133397::integer,1296648018::integer"
_ACTUAL_LOCKS = text("""
    SELECT l.mode::text
    FROM pg_catalog.pg_locks AS l
    JOIN pg_catalog.pg_database AS d ON d.oid = l.database
    WHERE d.datname = pg_catalog.current_database() AND l.pid = :pid
      AND l.locktype = 'advisory' AND l.classid = 1145133397::oid
      AND l.objid = 1296648018::oid AND l.objsubid = 2 AND l.granted
""")


def _actual_lock_modes(connection: Connection, backend_pid: int) -> list[str]:
    """在观察连接核对指定后端持有的迁移键锁。

    Args:
        connection: 指向同一隔离数据库的观察连接。
        backend_pid: 实际持锁后端的进程标识。

    Returns:
        已获授的锁模式列表。

    Raises:
        DBAPIError: 目录查询失败时传播。
    """

    return [str(mode) for mode in connection.execute(_ACTUAL_LOCKS, {"pid": backend_pid}).scalars()]


def _deny_sql(
    connection: Connection, cursor: DBAPICursor, statement: str,
    parameters: SqlParameters, context: ExecutionContext, executemany: bool,
) -> None:
    """禁止无真实外层事务的测试连接发出 SQL。

    Args:
        connection: 被观察的 SQLAlchemy 连接。
        cursor: 即将执行语句的游标。
        statement: 即将执行的 SQL。
        parameters: SQL 参数。
        context: SQLAlchemy 执行上下文。
        executemany: 是否为批量操作。

    Returns:
        无。

    Raises:
        Failed: 观察到不应执行的 SQL。
    """

    del connection, cursor, statement, parameters, context, executemany
    pytest.fail("migration lock admission emitted SQL in driver AUTOCOMMIT")


def test_migration_lock_contends_and_releases_on_rollback(original_pg: Engine) -> None:
    """验证不同实际连接的争用、回滚释放和完整事务内的见证。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 锁状态、连接身份、争用或释放不符。
    """

    with original_pg.connect() as owner, original_pg.connect() as contender:
        with owner.begin() as owner_transaction:
            witness = acquire_migration_lock(owner)
            assert tuple(owner.exec_driver_sql("""
                SELECT pg_catalog.pg_backend_pid(), d.oid, pg_catalog.pg_current_xact_id()::text
                FROM pg_catalog.pg_database AS d WHERE d.datname = pg_catalog.current_database()
            """).one()) == (witness.backend_pid, witness.database_oid, witness.top_xid8)
            assert_migration_lock(owner, witness)

            with contender.begin() as contender_transaction:
                assert contender.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != (
                    witness.backend_pid
                )
                assert _actual_lock_modes(contender, witness.backend_pid) == ["ExclusiveLock"]
                with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_BUSY}$"):
                    acquire_migration_lock(contender)
                assert _actual_lock_modes(contender, witness.backend_pid) == ["ExclusiveLock"]
                contender_transaction.rollback()

            assert_migration_lock(owner, witness)
            owner_transaction.rollback()

        with contender.begin() as retry_transaction:
            assert _actual_lock_modes(contender, witness.backend_pid) == []
            retry = acquire_migration_lock(contender)
            assert retry.backend_pid != witness.backend_pid
            assert retry.database_oid == witness.database_oid
            assert retry.top_xid8 != witness.top_xid8
            assert_migration_lock(contender, retry)
            retry_transaction.rollback()


@pytest.mark.parametrize(("mode", "suffix"), (
    pytest.param("ExclusiveLock", "", id="session-exclusive"),
    pytest.param("ShareLock", "_shared", id="session-shared"),
))
def test_migration_lock_rejects_own_session_lock_without_unlock(
    original_pg: Engine, mode: str, suffix: str,
) -> None:
    """验证同一后端的外部 session 锁导致准入失败且由测试原主释放。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。
        mode: 原主获取的锁模式。
        suffix: 固定 PostgreSQL advisory 函数名称后缀。

    Returns:
        无。

    Raises:
        AssertionError: 外部锁被忽略、释放或由迁移重入。
    """

    with original_pg.connect() as owner, original_pg.connect() as observer:
        with owner.begin():
            backend_pid = int(owner.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one())
            assert owner.exec_driver_sql(
                f"SELECT pg_catalog.pg_try_advisory_lock{suffix}({_KEYS})",
            ).scalar_one() is True
        try:
            with owner.begin() as transaction:
                assert _actual_lock_modes(observer, backend_pid) == [mode]
                with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_IDENTITY_INVALID}$"):
                    acquire_migration_lock(owner)
                assert _actual_lock_modes(observer, backend_pid) == [mode]
                transaction.rollback()
        finally:
            with owner.begin():
                released = owner.exec_driver_sql(
                    f"SELECT pg_catalog.pg_advisory_unlock{suffix}({_KEYS})",
                ).scalar_one()
        assert released is True
        assert _actual_lock_modes(observer, backend_pid) == []


def test_migration_lock_rejects_stale_transaction_witness(original_pg: Engine) -> None:
    """在同一物理连接复用时验证旧 XID 见证不能通过新事务的复核。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 新旧事务未隔离或旧见证被接受。
    """

    with original_pg.connect() as owner:
        with owner.begin() as first_transaction:
            previous = acquire_migration_lock(owner)
            with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_IDENTITY_INVALID}$"):
                acquire_migration_lock(owner)
            assert_migration_lock(owner, previous)
            first_transaction.rollback()

        with owner.begin() as second_transaction:
            fresh = acquire_migration_lock(owner)
            assert fresh.backend_pid == previous.backend_pid
            assert fresh.database_oid == previous.database_oid
            assert fresh.top_xid8 != previous.top_xid8
            with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_IDENTITY_INVALID}$"):
                assert_migration_lock(owner, previous)
            assert_migration_lock(owner, fresh)
            second_transaction.rollback()


def test_migration_lock_rejects_real_autocommit_before_sql(original_pg: Engine) -> None:
    """验证 SQLAlchemy 有外层上下文时仍拒绝驱动 AUTOCOMMIT。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 无真实事务的连接发出 SQL 或得到锁见证。
    """

    with original_pg.connect().execution_options(isolation_level="AUTOCOMMIT") as owner:
        with owner.begin():
            assert owner.in_transaction()
            # 驱动 AUTOCOMMIT 下事后无锁不能证明未曾尝试取锁。
            event.listen(owner, "before_cursor_execute", _deny_sql)
            try:
                with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_DRIVER_NOT_IDLE}$"):
                    acquire_migration_lock(owner)
            finally:
                event.remove(owner, "before_cursor_execute", _deny_sql)

def test_alembic_supplied_connection_holds_lock_and_retains_ownership(original_pg: Engine) -> None:
    """正常 Alembic 入口使用调用方连接，且争用时保留其所有权。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 争用诊断、连接所有权或迁移终态异常。
    """

    config = _alembic_config()
    with original_pg.connect() as blocker, original_pg.connect() as supplied:
        original_driver = supplied.connection.driver_connection
        config.attributes["connection"] = supplied
        with blocker.begin() as transaction:
            blocker_witness = acquire_migration_lock(blocker)
            with pytest.raises(PlatformMigrationAdmissionError, match=f"^{_BUSY}$"):
                command.upgrade(config, "head")
            assert_migration_lock(blocker, blocker_witness)
            assert not supplied.closed and not supplied.in_transaction()
            assert supplied.connection.driver_connection is original_driver
            transaction.rollback()

        command.upgrade(config, "head")
        assert not supplied.closed and not supplied.in_transaction()
        assert supplied.connection.driver_connection is original_driver
        assert supplied.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
            "0008_candidate_intake"
        )


@pytest.mark.parametrize(
    "changes", (
        pytest.param(("CREATE TEMP TABLE alembic_version (version_num text)",), id="shadowed-version"),
        pytest.param(("SET search_path TO pg_catalog",), id="missing-public-path"),
        pytest.param(("UPDATE public.alembic_version SET version_num = '0010_agent_run_outcomes'",), id="unadmitted-head"),
        pytest.param(("INSERT INTO public.alembic_version VALUES ('0007_strict_evidence')",), id="multiple-heads"),
        pytest.param(("DROP TABLE public.alembic_version", "CREATE VIEW public.alembic_version AS "
                      "SELECT '0008_candidate_intake'::varchar(32) AS version_num"), id="version-view"),
        pytest.param(("CREATE TABLE public.extra_versions () INHERITS (public.alembic_version)",), id="inherited-version"),
    ),
)
def test_alembic_rejects_unadmitted_current_version(committed_case_pg: Engine, changes: tuple[str, ...]) -> None:
    """在独占库制造版本或解析偏差，核对拒绝及连接归还。"""
    config = _alembic_config()
    with committed_case_pg.connect() as supplied:
        config.attributes["connection"] = supplied
        with supplied.begin():
            for statement in changes:
                supplied.exec_driver_sql(statement)
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"):
            command.upgrade(config, "head")
        assert not supplied.closed and not supplied.in_transaction()


@pytest.mark.parametrize("target", ("heads", "0010_agent_run_outcomes", "-1", "head@head"))
def test_alembic_rejects_unadmitted_resolved_target(original_pg: Engine, target: str) -> None:
    """参数为隔离引擎与请求版本。拒绝非单个原版本，失配时抛断言异常。"""
    config = _alembic_config()
    with original_pg.connect() as supplied:
        config.attributes["connection"] = supplied
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"):
            command.upgrade(config, target)
        assert not supplied.closed and not supplied.in_transaction()


def test_alembic_refuses_stamp_and_purge(original_pg: Engine) -> None:
    """参数为隔离引擎。核对 stamp 及 purge 均不改变原版本行，失配时抛断言异常。"""
    config = _alembic_config()
    with original_pg.connect() as supplied:
        config.attributes["connection"] = supplied
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"):
            command.stamp(config, ["0008_candidate_intake", "0007_strict_evidence"])
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"):
            command.stamp(config, "base", purge=True)
        assert not supplied.closed and not supplied.in_transaction()
        with supplied.begin():
            assert supplied.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() == [
                "0008_candidate_intake",
            ]


def test_alembic_refuses_alternate_revision_directory(original_pg: Engine, tmp_path: Path) -> None:
    """参数为隔离引擎和替代目录。拒绝外部版本来源，失配时抛断言异常。"""
    config = _alembic_config()
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", str(tmp_path))
    with original_pg.connect() as supplied:
        config.attributes["connection"] = supplied
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DAG_ORACLE_MISMATCH$"):
            command.upgrade(config, "head")
        assert not supplied.closed and not supplied.in_transaction()


@pytest.mark.parametrize("url", ("postgresql+psycopg://localhost:invalid/test", "postgresql://localhost/test"))
def test_alembic_rejects_unsupported_owned_url(
    monkeypatch: pytest.MonkeyPatch, url: str,
) -> None:
    """使用合成 URL 验证非明确 psycopg 格式在连接前拒绝。

    Args:
        monkeypatch: pytest 受控设置，测试结束后自动还原。
        url: 无凭据的合成 URL。

    Returns:
        无。

    Raises:
        AssertionError: URL 被接受或暴露底层解析异常。
    """

    monkeypatch.setenv("DAYU_PLATFORM_POSTGRES_DSN", url)
    with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DRIVER_UNSUPPORTED$") as exc:
        command.upgrade(_alembic_config(), "head")
    assert exc.value.__suppress_context__ or exc.value.__context__ is None
