"""在原 Main 0008 独占 PostgreSQL 库验证 F0 行谱系与锁寿命。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from queue import Queue
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from psycopg.errors import LockNotAvailable, NoActiveSqlTransaction
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from dayu.investment.storage.db import DEFAULT_ORGANIZATION_ID, PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from tests.integration.investment.conftest import _cleanup_cluster, _start_cluster, run_alembic_upgrade

pytestmark = pytest.mark.integration

_INVALID = "AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID"
_AMBIGUOUS = "AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS"
_HISTORY = ("host_succeeded", "host_failed", "host_cancelled", "host_unsettled")
_ACTIVE = ("reserved", "host_created", "host_running")
_TOKEN = "a" * 64
_LOCK_WAIT_SECONDS = 5


@dataclass(frozen=True)
class _Correlation:
    """合成谱系及单点偏离，全部数据通过原 0008 约束写入。"""

    state: str
    released: bool = False
    missing_lease: bool = False
    other_attempt_job: bool = False
    other_lease_job: bool = False
    wrong_fence: bool = False
    wrong_token: bool = False


@pytest.fixture(scope="module")
def original_pg() -> Iterator[Engine]:
    """为可回滚用例提供独占 PG16.14。

    Args:
        无。

    Yields:
        处于原 0008 的隔离 engine。

    Raises:
        PlatformIntegrationError: 临时集群启动或清理失败。
    """

    yield from _original_cluster()


@pytest.fixture
def committed_case_pg() -> Iterator[Engine]:
    """为提交历史行的并发用例提供独占 PG16.14。

    Args:
        无。

    Yields:
        处于原 0008 的隔离 engine。

    Raises:
        PlatformIntegrationError: 临时集群启动或清理失败。
    """

    yield from _original_cluster()


def _original_cluster() -> Iterator[Engine]:
    """启动本测试独占集群，运行原始 Alembic 链。

    Args:
        无。

    Yields:
        指向本测试独占集群的 SQLAlchemy engine。

    Raises:
        PlatformIntegrationError: 集群启动或清理失败。
    """

    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        run_alembic_upgrade(cluster.bootstrap_dsn)
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            assert conn.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                "0008_candidate_intake"
            )
        yield engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _seed(conn: Connection, correlations: tuple[_Correlation, ...]) -> None:
    """在一个合成 Job 上插入指定的旧 correlation 与父行。

    Args:
        conn: 临时数据库的测试事务。
        correlations: 每条 correlation 的状态和偏离方式。

    Returns:
        无。

    Raises:
        DBAPIError: 合成写入违反原 0008 约束时传播。
    """

    tenant = DEFAULT_ORGANIZATION_ID
    definition, job, other_job = (uuid4() for _ in range(3))
    conn.execute(text("""
        INSERT INTO dayu_platform.job_definitions
            (id, tenant_id, job_type, payload_schema_name, payload_schema_version,
             max_attempts, retry_base_seconds, retry_max_seconds, lease_duration_seconds, status)
        VALUES (:definition, :tenant, 'f0-preflight', 'f0.synthetic', 1, 12, 1, 2, 60, 'active')
    """), {"definition": definition, "tenant": tenant})
    conn.execute(text("""
        INSERT INTO dayu_platform.job_runs
            (id, tenant_id, definition_id, idempotency_key, request_fingerprint, payload_bytes,
             payload_sha256, state, available_at, deadline_at, current_attempt_number,
             original_available_at, request_payload_schema_name, request_payload_schema_version)
        VALUES (:job, :tenant, :definition, :key, :token, decode('7b7d', 'hex'), :token,
                'leased', '2020-01-01 00:00:00+00', '2020-01-01 01:00:00+00', 1,
                '2020-01-01 00:00:00+00', 'f0.synthetic', 1)
    """), [
        {"job": run, "tenant": tenant, "definition": definition, "key": run.hex, "token": _TOKEN}
        for run in (job, other_job)
    ])
    for fence, correlation in enumerate(correlations, 1):
        _seed_correlation(conn, job, other_job, fence, correlation)


def _seed_correlation(
    conn: Connection, job: UUID, other_job: UUID, fence: int, correlation: _Correlation,
) -> None:
    """插入合成 attempt、lease 和 correlation，保留原约束。

    Args:
        conn: 临时数据库的测试事务。
        job: correlation 所属 Job。
        other_job: 同租户的另一个 Job。
        fence: 合成 attempt 的 fence 和尝试序号。
        correlation: 指定合成偏离。

    Returns:
        无。

    Raises:
        DBAPIError: 任一合成写入失败时传播。
    """

    tenant = DEFAULT_ORGANIZATION_ID
    attempt = uuid4()
    identity = {"tenant": tenant, "attempt": attempt, "fence": fence, "token": _TOKEN}
    conn.execute(text("""
        INSERT INTO dayu_platform.job_attempts
            (id, tenant_id, job_run_id, attempt_number, worker_id, state, fence,
             lease_token_sha256, claimed_at, lease_expires_at)
        VALUES (:attempt, :tenant, :job, :fence, 'synthetic-worker', 'leased', :fence,
                :token, '2020-01-01 00:00:00+00', '2020-01-01 00:01:00+00')
    """), {**identity, "job": other_job if correlation.other_attempt_job else job})
    if not correlation.missing_lease:
        conn.execute(text("""
            INSERT INTO dayu_platform.job_leases
                (id, tenant_id, job_run_id, attempt_id, fence, token_sha256, acquired_at,
                 expires_at, released_at, release_reason)
            VALUES (:lease, :tenant, :job, :attempt, :fence, :token, '2020-01-01 00:00:00+00',
                    '2020-01-01 00:01:00+00',
                    CASE WHEN :released THEN TIMESTAMPTZ '2020-01-01 00:02:00+00' END,
                    CASE WHEN :released THEN 'lease_expired' END)
        """), {
            **identity, "lease": uuid4(), "job": other_job if correlation.other_lease_job else job,
            "fence": fence + 1 if correlation.wrong_fence else fence,
            "token": "b" * 64 if correlation.wrong_token else _TOKEN, "released": correlation.released,
        })
    conn.execute(text("""
        INSERT INTO dayu_platform.agent_run_correlations
            (id, tenant_id, job_run_id, attempt_id, idempotency_key, reserved_host_run_id, state)
        VALUES (:id, :tenant, :job, :attempt, :key, :host, :state)
    """), {
        **identity, "job": job, "id": uuid4(), "key": attempt.hex, "host": f"run_{attempt.hex}",
        "state": correlation.state,
    })


@pytest.mark.parametrize(
    ("correlations", "diagnostic"),
    [
        pytest.param((), None, id="empty"),
        pytest.param(tuple(_Correlation(s, released=True) for s in _HISTORY), None, id="terminal-history"),
        *(pytest.param((_Correlation(s),), None, id=f"unreleased-{s}") for s in _ACTIVE),
        pytest.param(
            (_Correlation("host_unsettled", released=True), _Correlation("host_running")),
            None, id="history-and-one-active",
        ),
        pytest.param(
            (_Correlation("reserved"), _Correlation("host_created")), _AMBIGUOUS, id="two-active",
        ),
        pytest.param((_Correlation("host_succeeded", missing_lease=True),), _INVALID, id="missing-history"),
        pytest.param((_Correlation("reserved", released=True),), _INVALID, id="released-active"),
        pytest.param((_Correlation("reserved", other_attempt_job=True),), _INVALID, id="cross-job-attempt"),
        pytest.param((_Correlation("reserved", other_lease_job=True),), _INVALID, id="cross-job-lease"),
        pytest.param((_Correlation("reserved", wrong_fence=True),), _INVALID, id="wrong-fence"),
        pytest.param((_Correlation("reserved", wrong_token=True),), _INVALID, id="wrong-token"),
    ],
)
def test_original_f0_lineage(
    original_pg: Engine, correlations: tuple[_Correlation, ...], diagnostic: str | None,
) -> None:
    """验证原有约束可表示的谱系与失败诊断。

    Args:
        original_pg: 独占的 0008 PostgreSQL engine。
        correlations: 测试事务内合成的旧 correlation。
        diagnostic: 精确错误消息，成功时为 None。

    Returns:
        无。

    Raises:
        AssertionError: 实际诊断与预期不一致。
    """

    with original_pg.connect() as conn, conn.begin() as transaction:
        _seed(conn, correlations)
        if diagnostic is None:
            assert_f0_predecessor_lineage(conn)
        else:
            with pytest.raises(PlatformMigrationAdmissionError) as exc:
                assert_f0_predecessor_lineage(conn)
            assert str(exc.value) == diagnostic
        transaction.rollback()


def test_f0_parent_locks_last_until_root_rollback(original_pg: Engine) -> None:
    """第二个连接在根事务回滚前不能锁任一前驱表。

    Args:
        original_pg: 独占的 0008 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 任一表锁缺失或根事务回滚后仍被持有。
    """

    parents = ("job_runs", "job_attempts", "job_leases", "agent_run_correlations")
    with original_pg.connect() as owner, original_pg.connect() as contender:
        with owner.begin() as transaction:
            assert_f0_predecessor_lineage(owner)
            for table in parents:
                with pytest.raises(OperationalError) as exc, contender.begin():
                    contender.exec_driver_sql(
                        f"LOCK TABLE dayu_platform.{table} IN ROW EXCLUSIVE MODE NOWAIT"
                    )
                assert isinstance(exc.value.orig, LockNotAvailable)
            transaction.rollback()
        with contender.begin():
            for table in parents:
                contender.exec_driver_sql(
                    f"LOCK TABLE dayu_platform.{table} IN ROW EXCLUSIVE MODE NOWAIT"
                )


def test_f0_rejects_autocommit(original_pg: Engine) -> None:
    """拒绝仅有 SQLAlchemy 根事务外观的 DBAPI 自动提交连接。

    Args:
        original_pg: 独占的 0008 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 自动提交连接没有被拒绝。
    """

    with original_pg.connect().execution_options(isolation_level="AUTOCOMMIT") as conn, conn.begin():
        with pytest.raises((PlatformMigrationAdmissionError, DBAPIError)) as exc:
            assert_f0_predecessor_lineage(conn)
        if isinstance(exc.value, PlatformMigrationAdmissionError):
            assert str(exc.value) == "F0 requires all predecessor locks in the migration transaction"
        else:
            assert isinstance(exc.value.orig, NoActiveSqlTransaction)

@pytest.mark.parametrize(
    "setting",
    (
        "SET TRANSACTION READ ONLY",
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
        "SET LOCAL ROLE dayu_platform_app",
    ),
    ids=("read-only", "repeatable-read", "rls-constrained-role"),
)
def test_f0_checks_server_transaction_before_lock(original_pg: Engine, setting: str) -> None:
    """不满足数据库事务条件时，在持锁前拒绝。

    Args:
        original_pg: 独占的 0008 PostgreSQL engine。
        setting: 要测试的会话事务或角色设置。

    Returns:
        无。

    Raises:
        AssertionError: 不合格会话进入了父表锁阶段。
    """

    with original_pg.begin() as conn:
        conn.exec_driver_sql(setting)
        with pytest.raises(PlatformMigrationAdmissionError) as exc:
            assert_f0_predecessor_lineage(conn)
        assert str(exc.value) == "F0 requires a read-write READ COMMITTED migration superuser transaction"
        assert conn.exec_driver_sql("""
            SELECT count(*) FROM pg_catalog.pg_locks
            WHERE pid = pg_backend_pid() AND mode = 'ShareRowExclusiveLock'
        """).scalar_one() == 0


def test_f0_requires_outer_transaction(original_pg: Engine) -> None:
    """缺少根事务或处于保存点时立即拒绝。

    Args:
        original_pg: 独占的 0008 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 缺根事务或保存点连接通过准入。
    """

    with original_pg.connect() as conn:
        with pytest.raises(PlatformMigrationAdmissionError, match="requires an outer migration transaction"):
            assert_f0_predecessor_lineage(conn)
        with conn.begin(), conn.begin_nested():
            with pytest.raises(PlatformMigrationAdmissionError, match="requires an outer migration transaction"):
                assert_f0_predecessor_lineage(conn)


def _run_waiting_f0(original_pg: Engine, backend: Queue[int]) -> None:
    """从独立会话公布 PID，再等待迁移锁和谱系结果。

    Args:
        original_pg: 独占的 0008 PostgreSQL engine。
        backend: 仅传递测试会话 PID 的队列。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 迁移检查拒绝时传播。
        AssertionError: 无法取得本测试的 PostgreSQL PID。
    """

    with original_pg.begin() as conn:
        pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        assert isinstance(pid, int)
        backend.put(pid)
        assert_f0_predecessor_lineage(conn)


def _await_f0_lock_wait(observer: Connection, waiting_pid: int, writer_pid: int) -> None:
    """核验迁移实际被当前测试 writer 阻塞。

    Args:
        observer: 独立的测试目录观察会话。
        waiting_pid: 迁移测试会话 PID。
        writer_pid: 持有旧表锁的测试会话 PID。

    Returns:
        无。

    Raises:
        AssertionError: 截止前未观察到真实的阻塞关系。
    """

    deadline = monotonic() + _LOCK_WAIT_SECONDS
    while monotonic() < deadline:
        if observer.execute(
            text("SELECT :writer = ANY(pg_catalog.pg_blocking_pids(:waiting))"),
            {"writer": writer_pid, "waiting": waiting_pid},
        ).scalar_one() is True:
            return
        sleep(0.02)
    pytest.fail("F0 did not wait for the synthetic predecessor writer")


def test_f0_observes_writer_commit_after_lock_wait(committed_case_pg: Engine) -> None:
    """验证等待旧写者提交后，谱系查询读取其刚提交的缺 lease 行。

    Args:
        committed_case_pg: 专供提交测试的独占 0008 engine。

    Returns:
        无。

    Raises:
        AssertionError: 未观察到真实锁等待，或迁移遗漏新提交的非法行。
    """

    backend: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with committed_case_pg.begin() as writer, committed_case_pg.connect() as observer:
            _seed(writer, (_Correlation("host_succeeded", missing_lease=True),))
            writer_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(writer_pid, int)
            result = pool.submit(_run_waiting_f0, committed_case_pg, backend)
            _await_f0_lock_wait(observer, backend.get(timeout=_LOCK_WAIT_SECONDS), writer_pid)
        with pytest.raises(PlatformMigrationAdmissionError) as exc:
            result.result(timeout=_LOCK_WAIT_SECONDS)
        assert str(exc.value) == _INVALID
