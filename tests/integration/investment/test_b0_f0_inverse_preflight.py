"""在原 0008 和隔离 F0 物理对象上验证 B5 的空表准入。"""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue

import pytest
from psycopg.errors import LockNotAvailable
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_inverse_preflight import assert_f0_inverse_data_empty
from dayu.investment.storage.migrations._f0_outcome_schema import install_f0_outcome_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_outcome_schema import _INSERT
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _await_f0_lock_wait,
    _seed,
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)

pytestmark = pytest.mark.integration

_TABLES = ("job_runs", "job_attempts", "job_leases", "agent_run_correlations", "agent_run_outcome_commits")
_LOCK_WAIT_SECONDS = 5
_DATA_PRESENT = "^MIGRATION_INVERSE_DATA_PRESENT$"
_LOCKS = text("""
SELECT c.relname::text, l.granted
FROM pg_catalog.pg_locks AS l
JOIN pg_catalog.pg_class AS c ON c.oid = l.relation
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'dayu_platform' AND l.pid = :pid AND l.mode = 'ShareRowExclusiveLock'
""")


def _install_inverse_tables(connection: Connection) -> None:
    """使用隔离 F0 安装器及实际关联外键。

    Args:
        connection: 已启动根事务的隔离 0008 引导连接。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: F0 组件安装前驱不匹配。
    """
    install_f0_correlation_schema(connection)
    connection.exec_driver_sql(
        "CREATE ROLE dayu_platform_function_owner NOLOGIN NOINHERIT NOSUPERUSER "
        "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
    )
    connection.exec_driver_sql("GRANT USAGE ON SCHEMA dayu_platform TO dayu_platform_function_owner")
    install_f0_outcome_schema(connection)


def _rows(connection: Connection) -> str:
    """记录本测试合成数据、相关表身份和原迁移头。

    Args:
        connection: 隔离数据库连接。

    Returns:
        固定顺序的表数据、OID 和迁移头 JSON。

    Raises:
        AssertionError: PostgreSQL 未返回预期文本。
    """
    table_projections = [
        f"(SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(t) ORDER BY pg_catalog.to_jsonb(t)) "
        f"FROM dayu_platform.{table} AS t)"
        for table in _TABLES
    ]
    table_projections.extend(f"'dayu_platform.{table}'::pg_catalog.regclass::oid" for table in _TABLES)
    table_projections.append("(SELECT version_num FROM public.alembic_version)")
    result = connection.exec_driver_sql(
        "SELECT pg_catalog.jsonb_build_array(" + ", ".join(table_projections) + ")::text"
    ).scalar_one()
    assert isinstance(result, str)
    return result


def test_empty_inverse_holds_five_locks_and_retains_other_job_data(committed_case_pg: Engine) -> None:
    """验证有历史 Job 但两表为空的回退门和真实锁寿命。

    Args:
        committed_case_pg: 测试独占的原 0008 引擎。

    Returns:
        无。

    Raises:
        AssertionError: 门未保留数据或五表锁状态不符。
    """
    with committed_case_pg.begin() as seed:
        _seed(seed, (_Correlation("host_succeeded", released=True),))
        seed.exec_driver_sql("DELETE FROM dayu_platform.agent_run_correlations")
        _install_inverse_tables(seed)

    with committed_case_pg.begin() as migration, committed_case_pg.connect() as observer:
        assert migration.exec_driver_sql("SELECT count(*) FROM dayu_platform.job_leases").scalar_one() == 1
        before = _rows(migration)
        lock = acquire_migration_lock(migration)
        assert_f0_inverse_data_empty(migration, lock)
        assert set(observer.execute(_LOCKS, {"pid": lock.backend_pid})) == {(table, True) for table in _TABLES}
        for table in _TABLES:
            with pytest.raises(OperationalError) as rejected, observer.begin_nested():
                observer.exec_driver_sql(f"LOCK TABLE dayu_platform.{table} IN ROW EXCLUSIVE MODE NOWAIT")
            assert isinstance(rejected.value.orig, LockNotAvailable)
        assert _rows(migration) == before

    with committed_case_pg.begin() as observer:
        assert observer.execute(_LOCKS, {"pid": lock.backend_pid}).all() == []
        assert _rows(observer) == before


@pytest.mark.parametrize("population", ("legacy-correlation", "native-outcome", "orphan-outcome"))
def test_nonempty_inverse_checks_unfiltered_tables(original_pg: Engine, population: str) -> None:
    """验证任意原始 F0 行都拒绝回退且保留合成数据。

    Args:
        original_pg: 测试独占的原 0008 引擎。
        population: 历史关联、完整 outcome 或隔离孤儿 outcome。

    Returns:
        无。

    Raises:
        AssertionError: 拒绝码、夹具或数据库状态不匹配。
    """
    with original_pg.connect() as migration, migration.begin() as transaction:
        correlation = (
            _Correlation("host_succeeded", released=True)
            if population == "legacy-correlation" else _Correlation("reserved")
        )
        _seed(migration, (correlation,))
        _install_inverse_tables(migration)
        if population == "legacy-correlation":
            assert migration.exec_driver_sql("""
                SELECT send_authority_state, invocation_authority_slot_active, send_authority_id
                FROM dayu_platform.agent_run_correlations
            """).one() == ("LEGACY_READBACK_ONLY", False, None)
        else:
            assert migration.execute(_INSERT, {"correlation_override": None, "attempt_override": None}).scalar_one()
        if population == "orphan-outcome":
            # 仅此负例注入孤儿，以便在真实 FK 存在时单独命中 Q01 拒绝分支。
            migration.exec_driver_sql("SET LOCAL session_replication_role = replica")
            migration.exec_driver_sql("DELETE FROM dayu_platform.agent_run_correlations")
            migration.exec_driver_sql("SET LOCAL session_replication_role = origin")
            assert migration.exec_driver_sql("SELECT count(*) FROM dayu_platform.agent_run_correlations").scalar_one() == 0

        before = _rows(migration)
        with pytest.raises(PlatformMigrationAdmissionError, match=_DATA_PRESENT):
            assert_f0_inverse_data_empty(migration, acquire_migration_lock(migration))
        assert _rows(migration) == before
        transaction.rollback()


@pytest.mark.parametrize(
    "setting",
    (
        "SET TRANSACTION READ ONLY",
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
        "SET LOCAL ROLE dayu_platform_app",
        "SET LOCAL session_replication_role = replica",
    ),
)
def test_inverse_rejects_wrong_session_before_relation_locks(original_pg: Engine, setting: str) -> None:
    """验证不合格会话在尝试持有任何 F0 表锁前被拒绝。

    Args:
        original_pg: 测试独占的原 0008 引擎。
        setting: 一个使事务不合格的真实 PostgreSQL 设置。

    Returns:
        无。

    Raises:
        AssertionError: 会话设置未被拒绝或已取得表锁。
    """
    with original_pg.begin() as migration:
        migration.exec_driver_sql(setting)
        lock = acquire_migration_lock(migration)
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"):
            assert_f0_inverse_data_empty(migration, lock)
        assert migration.execute(_LOCKS, {"pid": lock.backend_pid}).all() == []


def test_inverse_rejects_a_stale_migration_lock(original_pg: Engine) -> None:
    """在同一物理连接上拒绝上一根事务的全局锁见证。

    Args:
        original_pg: 测试独占的原 0008 引擎。

    Returns:
        无。

    Raises:
        AssertionError: 过期锁见证通过准入或已经持有表锁。
    """
    with original_pg.connect() as migration:
        with migration.begin():
            stale = acquire_migration_lock(migration)
        with migration.begin():
            current = acquire_migration_lock(migration)
            with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_LOCK_IDENTITY_INVALID$"):
                assert_f0_inverse_data_empty(migration, stale)
            assert migration.execute(_LOCKS, {"pid": current.backend_pid}).all() == []


def _run_inverse(engine: Engine, backends: Queue[int]) -> None:
    """从独立的根事务发起回退门检查，并发布真实 PID。

    Args:
        engine: 测试独占 PostgreSQL 引擎。
        backends: 传给观察连接的真实后端 PID 队列。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 检查发现不满足回退条件。
    """
    with engine.begin() as migration:
        migration.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        lock = acquire_migration_lock(migration)
        backends.put(lock.backend_pid)
        assert_f0_inverse_data_empty(migration, lock)


@pytest.mark.parametrize("commit", (True, False), ids=("writer-commit", "writer-rollback"))
def test_inverse_checks_new_snapshot_after_lock_wait(committed_case_pg: Engine, commit: bool) -> None:
    """证明等待首把锁后按 writer 提交或回滚状态读取新的快照。

    Args:
        committed_case_pg: 测试独占的原 0008 引擎。
        commit: 合成 writer 是否提交。

    Returns:
        无。

    Raises:
        AssertionError: 未观察到真实等待，或检查结果与 writer 终态不符。
    """
    with committed_case_pg.begin() as seed:
        _seed(seed, (_Correlation("reserved"),))
        _install_inverse_tables(seed)
        correlation = seed.exec_driver_sql("""
            DELETE FROM dayu_platform.agent_run_correlations AS c RETURNING pg_catalog.to_jsonb(c)::text
        """).scalar_one()
        assert isinstance(correlation, str)
    backends: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with committed_case_pg.connect() as writer, writer.begin() as transaction, committed_case_pg.connect() as observer:
            writer.exec_driver_sql("LOCK TABLE dayu_platform.job_runs IN ROW EXCLUSIVE MODE")
            # 重放合成原行，保留升级后的所有字段和原有 FK 检查。
            writer.execute(text("""
                INSERT INTO dayu_platform.agent_run_correlations
                SELECT c.* FROM pg_catalog.jsonb_populate_record(
                    NULL::dayu_platform.agent_run_correlations, CAST(:correlation AS jsonb)
                ) AS c
            """), {"correlation": correlation})
            writer_pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(writer_pid, int)
            waiting = pool.submit(_run_inverse, committed_case_pg, backends)
            waiting_pid = backends.get(timeout=_LOCK_WAIT_SECONDS)
            _await_f0_lock_wait(observer, waiting_pid, writer_pid)
            assert set(observer.execute(_LOCKS, {"pid": waiting_pid})) == {("job_runs", False)}
            assert observer.exec_driver_sql("SELECT count(*) FROM dayu_platform.agent_run_correlations").scalar_one() == 0
            if not commit:
                transaction.rollback()
        if commit:
            with pytest.raises(PlatformMigrationAdmissionError, match=_DATA_PRESENT):
                waiting.result(timeout=_LOCK_WAIT_SECONDS)
        else:
            waiting.result(timeout=_LOCK_WAIT_SECONDS)

    with committed_case_pg.begin() as observer:
        assert observer.execute(_LOCKS, {"pid": waiting_pid}).all() == []
        count = observer.exec_driver_sql("SELECT count(*) FROM dayu_platform.agent_run_correlations").scalar_one()
        assert count == int(commit)
