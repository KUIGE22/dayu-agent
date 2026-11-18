"""以原 JobService 和 PlatformWorker 验证合成研究续接。"""

import asyncio
from collections.abc import Iterator
from json import loads
from os import defpath, environ
from pathlib import Path
from signal import SIGTERM
from subprocess import DEVNULL, STDOUT, CompletedProcess, Popen, TimeoutExpired, run
from sys import executable
from time import monotonic, sleep
from typing import Literal, Never
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.contracts.agent_execution import SinkKeyInputV1, validate_run_outcome_sink_receipt_v1
from dayu.host.process_intake import ProcessIntakeGate
from dayu.host.worker import PlatformWorker
from dayu.investment.config import PlatformQueueMode, PlatformQueueSettings
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import (
    SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR,
    JobCancellationRequest,
    JobCorrelationInvariantError,
    JobExecutionRequest,
    JobRepositoryFailureError,
)
from dayu.investment.storage.db import PlatformMigrationAdmissionError, create_platform_session_factory
from dayu.investment.storage.migrations._f0_parent_security import read_f0_parent_lock_only_ddl
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.postgres_research_assessments import PostgresResearchAssessments, ResearchAssessmentWriteError
from dayu.services.job_service import JobExecutionRegistry, JobHandlerRegistry, JobService, JobServiceRuntimeAdapters
from dayu.services.run_outcome_sink import AgentRunOutcomeSink
from dayu.services.shadow_research_continuation import ShadowResearchContinuationHandler, ShadowResearchContinuationSource
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.conftest import (
    PlatformCluster, _cleanup_cluster, _create_database, _drop_database, _start_cluster, create_temporary_login,
)
from tests.integration.investment import test_b0_staged_assessment_rejection as assessment
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import (
    Row, enqueue_research_claim, reserve_research_claim, seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import _assume_app_role
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from utils import install_shadow_research_staging as staging

pytestmark = pytest.mark.integration


class _NoHostRuns:
    """续接 Job 的 Host 读接口。"""

    def get_run(self, run_id: str) -> None:
        """续接仅消费持久 C1，无关联 Host 运行。"""
        return None


def _research_job_service(app: Engine, executor: Engine) -> JobService:
    """为隔离测试构造同一套 JobService 注册与持久来源。装配失配时抛异常。"""
    descriptor = SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR
    descriptors = JobHandlerRegistry()
    descriptors.register_descriptor(descriptor)
    executions = JobExecutionRegistry(descriptors)
    repository = PostgresResearchAssessments(executor)
    executions.register_handler(descriptor, ShadowResearchContinuationHandler(repository))
    executions.seal()
    descriptors.seal()
    return JobService(
        job_store=PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True),
        descriptor_registry=descriptors,
        host_run_reader=_NoHostRuns(), execution_registry=executions,
        runtime_adapters=JobServiceRuntimeAdapters(pending_job_source=ShadowResearchContinuationSource(repository)),
    )


def _read_continuation_receipts(admin: Engine, tenant: UUID, source: UUID) -> tuple[Row, ...]:
    """读回原 Job 对应的续接终态回执。连接或结果异常时传播异常。"""
    with admin.begin() as observer:
        return tuple(dict(row) for row in observer.execute(text("""
            SELECT j.id AS continuation_job_id,r.outcome,r.result_bytes
            FROM dayu_platform.job_attempt_receipts r
            JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
            JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
            WHERE (j.tenant_id,d.job_type,j.idempotency_key)
                =(:tenant,'investment.shadow.research.continue.v1',:key)
            ORDER BY r.finalized_at
        """), {"tenant": tenant, "key": f"shadow-research-continuation:{source}"}).mappings())


async def _wait_for_completed_continuation(worker: PlatformWorker, admin: Engine, tenant: UUID, source: UUID) -> Row:
    """运行原 Worker 并等待自动发现的终态。超时或重复成功回执时抛断言。"""
    task = asyncio.create_task(worker.run())
    receipts: tuple[Row, ...] = ()
    try:
        async with asyncio.timeout(45):
            while not task.done():
                receipts = await asyncio.to_thread(_read_continuation_receipts, admin, tenant, source)
                if any(row["outcome"] == "succeeded" for row in receipts):
                    break
                await asyncio.sleep(0.05)
    finally:
        worker.request_stop()
        assert await asyncio.wait_for(task, timeout=30) == 0
    successes = [row for row in receipts if row["outcome"] == "succeeded"]
    assert len(successes) == 1 and isinstance(raw := successes[0]["result_bytes"], bytes)
    return loads(raw)


def run_research_continuation_job(admin: Engine, app: Engine, executor: Engine, keys: Row) -> Row:
    """通过原公共服务自动入队并完成续接。超时或父链不一致时抛断言。"""
    tenant, source = keys["tenant_id"], keys["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-research-worker").to_scope()
    return asyncio.run(_wait_for_completed_continuation(
        PlatformWorker(
            gateway=_research_job_service(app, executor), scope=scope, worker_id="synthetic-research-worker",
            intake_gate=ProcessIntakeGate(), settings=PlatformQueueSettings(mode=PlatformQueueMode.POSTGRES_POLLING),
        ),
        admin, tenant, source,
    ))


@pytest.mark.parametrize("rejected", [False, True], ids=["accepted", "citation-rejected"])
def test_worker_consumes_committed_research_and_records_completion(
    shadow_v6_pg: tuple[Engine, Engine], rejected: bool,
) -> None:
    """通过实际入队、领取、处理与终态回执验证两条分支。身份或持久效果失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = assessment.commit_research_source(
            admin, app, executor, unit, payload_case="citation-digest" if rejected else "valid-assessment",
        )
        tenant, source = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(source, UUID)
        assert not _read_continuation_receipts(admin, tenant, source)
        completed = run_research_continuation_job(admin, app, executor, keys)
        assert run_research_continuation_job(admin, app, executor, keys) == completed
    with admin.begin() as observer:
        assert observer.execute(text("""
            SELECT state FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant,:source)
        """), {"tenant": tenant, "source": source}).scalar_one() == "leased"
        stored = observer.execute(text("""
            SELECT r.result_id,r.result_version,r.result_sha256,b.binding_id,b.binding_sha256,
                   b.assessment_execution_evidence_id,b.evidence_sha256,b.failure_code
            FROM dayu_platform.agent_research_invocations i
            JOIN dayu_platform.agent_research_invocation_results r USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            JOIN dayu_platform.unit_primary_treatment_bindings b USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            WHERE (i.tenant_id,i.job_run_id)=(:tenant,:source)
        """), {"tenant": tenant, "source": source}).one()
    assert stored.failure_code == ("assessment_citation_invalid" if rejected else None)
    assert completed == {
        "source_job_id": str(source),
        "result_id": str(stored.result_id), "result_version": stored.result_version, "result_sha256": stored.result_sha256,
        "binding_id": str(stored.binding_id), "binding_sha256": stored.binding_sha256,
        "assessment_execution_evidence_id": str(stored.assessment_execution_evidence_id),
        "evidence_sha256": stored.evidence_sha256, "rejection_code": stored.failure_code,
    }


def test_research_continuation_rejects_wrong_source_and_stops_after_own_cancellation(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用实际领取验证源身份和 Q31 提交后的续接取消。原绑定或父链失配时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = assessment.commit_research_source(admin, app, executor, unit, payload_case="valid-assessment")
        tenant, source = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(source, UUID)
        scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-research-worker").to_scope()
        store = PostgresJobStore(create_platform_session_factory(app), research_continuation_only=True)
        claim = _research_job_service(app, executor).claim(scope, "synthetic-research-worker")
        assert claim is not None
        request = JobExecutionRequest(
            claim.tenant_id, claim.definition_id, claim.job_id, claim.attempt_id,
            claim.attempt_number, claim.descriptor, claim.payload, claim.deadline_at,
        )
        repo = PostgresResearchAssessments(executor)
        with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_WRITE_INVALID"):
            repo.process_committed_job(scope, uuid4(), continuation_claim=request)
        original_commit = executor.dialect.do_commit
        cancelled = False

        def cancel_after_projection(connection: PoolProxiedConnection) -> None:
            """在 Q31 实际提交后，经独立应用事务取消续接。"""
            nonlocal cancelled
            original_commit(connection)
            if not cancelled:
                cancelled = True
                store.cancel(scope, JobCancellationRequest(claim.job_id, "synthetic continuation cancellation"))

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", cancel_after_projection)
            with pytest.raises(ResearchAssessmentWriteError, match="RESEARCH_ASSESSMENT_ACCEPT_INVALID"):
                repo.process_committed_job(scope, source, continuation_claim=request)
        assert cancelled
    with admin.begin() as observer:
        assert observer.execute(text("""
            SELECT
              (SELECT count(*) FROM dayu_platform.agent_research_invocation_results WHERE tenant_id=:tenant),
              (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant)
        """), {"tenant": tenant}).one() == (1, 0)


def test_research_worker_recovers_lost_o01_and_enqueue_acknowledgements(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """两次真实提交后断开连接，从原生 O01 和唯一入队记录恢复。异常或父链错接时抛断言。"""
    admin, app = shadow_v6_pg
    _, _, unit, _, _ = research._seed_assessment_parents(admin, open_portfolio=None)
    assessment._install_rejection_fixture(admin)
    scope, source_claim = enqueue_research_claim(admin, app, unit)
    arc = reserve_research_claim(app, scope, source_claim)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    tenant, source = invocation["tenant_id"], invocation["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    envelope, _ = research._typed_outcome(arc, invocation, b"{}")
    identity = SinkKeyInputV1(1, tenant, source, envelope.correlation_id, envelope.reserved_host_run_id)
    sink = AgentRunOutcomeSink(PostgresJobStore(create_platform_session_factory(app)), scope, source_claim.lease, identity)
    assert asyncio.run(sink.readback(envelope.sink_key_sha256)) is None
    with pytest.raises(ValueError, match="AGENT_OUTCOME_SINK_SCOPE_MISMATCH"):
        asyncio.run(sink.readback("0" * 64))
    original_commit = app.dialect.do_commit
    lost_pids: list[int] = []
    successful_pids: list[int] = []
    discard_limit = 1

    def lose_committed_ack(connection: PoolProxiedConnection) -> None:
        """让 PostgreSQL 完成提交，然后关闭当前物理连接。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        original_commit(connection)
        if len(lost_pids) == discard_limit:
            successful_pids.append(pid)
            return
        driver.close()
        lost_pids.append(pid)
        raise OSError("synthetic continuation acknowledgement loss")

    with system.staged_system_engine(admin) as executor:
        repository = PostgresResearchAssessments(executor)
        assert repository.pending_continuations(scope) == ()
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", lose_committed_ack)
            received = asyncio.run(sink.commit(envelope))
        assert len(lost_pids) == len(successful_pids) == 1 and lost_pids[0] != successful_pids[0]
        with admin.begin() as observer:
            raw, digest, commit_us = observer.execute(text("""
                SELECT envelope_bytes,envelope_sha256,(extract(epoch FROM committed_at)*1000000)::bigint
                FROM dayu_platform.agent_run_outcome_commits WHERE tenant_id=:tenant AND job_run_id=:job
            """), {"tenant": tenant, "job": source}).one()
        assert (raw, digest) == (envelope.canonical_envelope_bytes, envelope.envelope_sha256)
        validate_run_outcome_sink_receipt_v1(received, envelope, expected_committed_at_utc_us=commit_us)
        assert asyncio.run(sink.readback(envelope.sink_key_sha256)) == received
        assert asyncio.run(sink.commit(envelope)) == received
        alternate, _ = research._typed_outcome(arc, invocation, b'{"alternate":true}')
        with pytest.raises(JobCorrelationInvariantError):
            asyncio.run(sink.commit(alternate))
        app.dispose()
        source_request, = ShadowResearchContinuationSource(repository).pending_requests(scope)
        queued = text("""
            SELECT j.id,j.state,j.original_available_at,j.deadline_at FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
            WHERE (j.tenant_id,d.job_type,j.idempotency_key)=(:tenant,:kind,:key)
        """)
        params = {"tenant": tenant, "kind": SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR.job_type,
                  "key": source_request.idempotency_key}
        with admin.begin() as reader:
            assert reader.execute(queued, params).one_or_none() is None
        service = _research_job_service(app, executor)
        discard_limit = 2
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", lose_committed_ack)
            with pytest.raises(JobRepositoryFailureError):
                service.claim(scope, "synthetic-research-worker")
        app.dispose()
        assert len(lost_pids) == 2 and lost_pids[0] != lost_pids[1]
        assert repository.pending_continuations(scope) == ()
        with admin.begin() as reader:
            first = reader.execute(queued, params).one()
        retry = _research_job_service(app, executor).enqueue(scope, source_request)
        assert retry.idempotency_reused and retry.job_id == first.id
        assert (first.state, first.original_available_at, first.deadline_at) == (
            "ready", source_request.available_at, source_request.deadline_at,
        )
        assert PostgresJobStore(create_platform_session_factory(app)).claim(scope, "unconfigured-research-worker") is None
        completed = run_research_continuation_job(admin, app, executor, {"tenant_id": tenant, "job_run_id": source})
        assert completed["rejection_code"] == "assessment_schema_invalid"
        with admin.begin() as reader:
            final = reader.execute(queued, params).one()
        assert (final.id, final.state) == (first.id, "succeeded")


def _research_cli_args(workspace: Path, tenant: UUID) -> list[str]:
    """构造测试隔离 Worker 的原 CLI 入参。无外部 I/O。"""
    return [executable, "-m", "dayu", "platform", "worker", "--tenant-id", str(tenant),
            "--queue", "shadow-research", "--base", str(workspace)]


def _research_cli_env(app: Engine, system_url: URL) -> dict[str, str]:
    """仅传入测试启动所需环境，不继承其他平台凭据。DSN 仅置于进程环境。"""
    return {
        "PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
        "DAYU_PLATFORM_ENABLED": "1", "DAYU_PLATFORM_PROFILE": "integration",
        "DAYU_PLATFORM_POSTGRES_DSN": app.url.render_as_string(hide_password=False),
        "DAYU_SHADOW_RESEARCH_SYSTEM_DSN": system_url.render_as_string(hide_password=False),
    }


def run_research_cli_continuation_job(admin: Engine, app: Engine, executor: Engine, keys: Row, workspace: Path) -> Row:
    """从真实 CLI 自动完成续接，返回独立读取的回执。进程、信号或回执失配时抛断言。"""
    tenant, source = keys["tenant_id"], keys["job_run_id"]
    assert isinstance(tenant, UUID) and isinstance(source, UUID)
    workspace.mkdir(parents=True, exist_ok=True)
    output = workspace / "research-worker.log"
    with output.open("w", encoding="utf-8") as log:
        process = Popen(
            _research_cli_args(workspace, tenant), stdin=DEVNULL, stdout=log, stderr=STDOUT,
            env=_research_cli_env(app, executor.url), text=True,
        )
        completed: tuple[Row, ...] = ()
        until = monotonic() + 45
        try:
            while process.poll() is None and monotonic() < until:
                completed = _read_continuation_receipts(admin, tenant, source)
                if completed:
                    break
                sleep(0.05)
        finally:
            if process.poll() is None:
                process.send_signal(SIGTERM)
            try:
                exit_code = process.wait(timeout=20)
            except TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
    assert exit_code == 0, output.read_text()
    assert len(completed) == 1 and completed[0]["outcome"] == "succeeded", output.read_text()
    raw = completed[0]["result_bytes"]
    assert isinstance(raw, bytes)
    result: Row = loads(raw)
    assert result["source_job_id"] == str(source)
    return result


@pytest.fixture
def empty_research_pg() -> Iterator[tuple[PlatformCluster, Engine, str]]:
    """新建单库 PostgreSQL 容器。产出集群、管理引擎和库名，资源错误时抛异常。"""
    cluster = _start_cluster()
    try:
        database = f"dayu_shadow_research_{cluster.suffix}".replace("-", "")
        _create_database(cluster.bootstrap_dsn, database)
        admin = create_engine(cluster.dsn_for_database(database, "postgres"), hide_parameters=True)
        try:
            yield cluster, admin, database
        finally:
            admin.dispose()
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _archive_root() -> Path:
    """返回集成测试共同的固定归档父目录。无须预读环境凭据。"""
    if configured := environ.get(archive._ARCHIVE_ROOT_ENV):
        return Path(configured).expanduser()
    return Path(__file__).resolve().parents[4]


def _run_installer(admin: Engine, database: str, archive_root: Path) -> CompletedProcess[str]:
    """通过显式空库与归档路径运行安装命令。返回子进程状态，超时时抛异常。"""
    return run(
        [executable, "-m", "utils.install_shadow_research_staging",
         "--database", database, "--archive-root", str(archive_root)],
        stdin=DEVNULL, capture_output=True, text=True, timeout=60,
        env={"PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
             "DAYU_SHADOW_RESEARCH_INSTALL_DSN": admin.url.render_as_string(hide_password=False)},
    )


@pytest.fixture
def installed_research_pg(empty_research_pg: tuple[PlatformCluster, Engine, str]) -> Iterator[tuple[Engine, Engine]]:
    """以公开安装命令取得空库基线和受限应用连接。安装或重入状态失配时抛断言。"""
    cluster, admin, database = empty_research_pg
    archive_root = _archive_root()
    installed = _run_installer(admin, database, archive_root)
    assert installed.returncode == 0, installed.stderr
    assert installed.stdout == (
        "SHADOW_RESEARCH_STAGING_INSTALLED 951b384e0d23b41248453d0babd24ecef427967b0ebb1a0e590ef7c59bca2dac\n"
    )
    repeated = _run_installer(admin, database, archive_root)
    assert repeated.returncode == 2 and repeated.stdout == ""
    assert repeated.stderr == "目标必须是独占 PostgreSQL 16.14 的空库并使用管理登录\n"
    login = create_temporary_login(cluster, database, member_of="")
    with admin.begin() as conn:
        policies = conn.exec_driver_sql("""
            SELECT tablename, permissive, roles::text[], cmd, qual, with_check
            FROM pg_catalog.pg_policies
            WHERE schemaname = 'dayu_platform' AND policyname = 'f0_parent_owner_lock_only_v1'
            ORDER BY tablename
        """).all()
        assert policies == [
            (table, "RESTRICTIVE", ["dayu_platform_function_owner"], "UPDATE", "true", "false")
            for table in ("job_attempts", "job_leases", "job_runs", "organizations")
        ]
        assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.job_runs").scalar_one() == 0
        conn.exec_driver_sql(f'ALTER ROLE "{login.role}" NOINHERIT')
        conn.exec_driver_sql(f'GRANT dayu_platform_app TO "{login.role}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')
    app = create_engine(login.dsn, hide_parameters=True)
    event.listen(app, "begin", _assume_app_role)
    try:
        yield admin, app
    finally:
        app.dispose()


def _fail_after_install(conn: Connection) -> None:
    """先验证目录和权限已建立，再触发 SQL 失败。预期抛数据库异常。"""
    assert conn.exec_driver_sql(
        "SELECT to_regprocedure('dayu_platform.list_staged_research_continuations_v1(uuid,integer)') IS NOT NULL"
    ).scalar_one() is True
    conn.exec_driver_sql("SELECT 1/0")


def _drifted_parent_lock_only_ddl() -> tuple[str, ...]:
    """返回篡改末项的合成 SQL 元组。原 SQL 摘要失配时传播迁移准入异常。"""
    policies = read_f0_parent_lock_only_ddl()
    return (*policies[:-1], policies[-1].replace("WITH CHECK (false)", "WITH CHECK (true)"))


def _drift_guard_after_install(conn: Connection) -> None:
    """在安装事务内改动组织表守卫。策略缺失或改动失败时传播数据库异常。"""
    conn.exec_driver_sql("""
        ALTER POLICY f0_parent_owner_lock_only_v1 ON dayu_platform.organizations WITH CHECK (true)
    """)


def _unexpected_install_transaction() -> Never:
    """没有参数和返回值。安装 SQL 未通过摘要时尝试开事务即报错。"""
    pytest.fail("行锁策略摘要失配后尝试开启安装事务")


def test_research_install_rejects_bad_source_and_rolls_back_late_failure(
    empty_research_pg: tuple[PlatformCluster, Engine, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从同一空库验证错库、摘要拒绝和真实后置错误回滚。遗留 schema 或角色时抛断言。"""
    cluster, admin, database = empty_research_pg
    archive_root = _archive_root()
    wrong_database = _run_installer(admin, "different_shadow_database", archive_root)
    assert wrong_database.returncode == 2 and wrong_database.stdout == ""
    assert wrong_database.stderr == "显式目标与专用安装 DSN 不一致\n"

    unrelated_db = "unrelated_shadow_database"
    _create_database(cluster.bootstrap_dsn, unrelated_db)
    try:
        shared_cluster = _run_installer(admin, database, archive_root)
        assert shared_cluster.returncode == 2 and shared_cluster.stdout == ""
        assert shared_cluster.stderr == "目标必须是独占 PostgreSQL 16.14 的空库并使用管理登录\n"
    finally:
        _drop_database(cluster.bootstrap_dsn, unrelated_db)

    archive_copy = tmp_path / archive._BOOTSTRAP
    archive_copy.parent.mkdir()
    archive_copy.write_text("SELECT 1;\n")
    changed = _run_installer(admin, database, tmp_path)
    assert changed.returncode == 2 and changed.stdout == ""
    assert changed.stderr == "SQL 摘要失配 bootstrap.sql\n"

    with monkeypatch.context() as patch:
        patch.setattr(staging, "read_f0_parent_lock_only_ddl", _drifted_parent_lock_only_ddl)
        patch.setattr(admin, "begin", _unexpected_install_transaction)
        with pytest.raises(staging.ShadowResearchInstallError, match="F0 父表行锁策略摘要失配"):
            staging.install_shadow_research_staging(admin, database, archive_root)
    with monkeypatch.context() as patch:
        patch.setattr(staging, "_verify_protected_routines", _fail_after_install)
        with pytest.raises(DBAPIError, match="division by zero"):
            staging.install_shadow_research_staging(admin, database, archive_root)
    with monkeypatch.context() as patch:
        patch.setattr(staging, "_verify_protected_routines", _drift_guard_after_install)
        with pytest.raises(PlatformMigrationAdmissionError, match="F0 parent security catalog drift"):
            staging.install_shadow_research_staging(admin, database, archive_root)
    admin.dispose()
    with admin.connect() as observer:
        assert observer.exec_driver_sql(
            "SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspname LIKE 'dayu%%'"
        ).scalar_one() == 0
        assert observer.exec_driver_sql(
            "SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname LIKE 'dayu_platform_%%'"
        ).scalar_one() == 0
        assert observer.exec_driver_sql(
            "SELECT count(*) FROM pg_catalog.pg_policy WHERE polname = 'f0_parent_owner_lock_only_v1'"
        ).scalar_one() == 0
    retry = _run_installer(admin, database, archive_root)
    assert retry.returncode == 0, retry.stderr


@pytest.mark.parametrize("payload_case", ["valid-assessment", "citation-digest"])
def test_cli_shadow_research_worker_starts_on_fresh_isolated_database(
    installed_research_pg: tuple[Engine, Engine], tmp_path: Path,
    payload_case: Literal["valid-assessment", "citation-digest"],
) -> None:
    """由空隔离库上的独立安装入口和真实 CLI 运行续接。启动、收据或关闭失配时抛断言。"""
    admin, app = installed_research_pg
    _, _, unit, _, _ = research._seed_installed_assessment_parents(admin, open_portfolio=None)
    with system.staged_system_engine(admin) as executor:
        keys, _, _, _, _ = assessment.commit_research_source(admin, app, executor, unit, payload_case=payload_case)
        tenant, source = keys["tenant_id"], keys["job_run_id"]
        assert isinstance(tenant, UUID) and isinstance(source, UUID)
        assert not _read_continuation_receipts(admin, tenant, source)
        result = run_research_cli_continuation_job(admin, app, executor, keys, tmp_path)
        assert result["rejection_code"] == ("assessment_citation_invalid" if payload_case == "citation-digest" else None)


def test_cli_shadow_research_worker_refuses_wrong_database_and_role(
    installed_research_pg: tuple[Engine, Engine], tmp_path: Path,
) -> None:
    """对不同数据库名和普通应用登录验证启动拒绝。状态或安全诊断失配时抛断言。"""
    admin, app = installed_research_pg
    _, _, unit, _, _ = research._seed_installed_assessment_parents(admin, open_portfolio=None)
    tenant = unit["tenant_id"]
    assert isinstance(tenant, UUID)
    with system.staged_system_engine(admin) as executor:
        for candidate in (executor.url.set(database="postgres"), app.url):
            rejected = run(
                _research_cli_args(tmp_path, tenant), stdin=DEVNULL, capture_output=True,
                text=True, env=_research_cli_env(app, candidate), timeout=15,
            )
            assert rejected.returncode == 2
            assert rejected.stdout == "" and rejected.stderr == "platform 配置或启动准入失败\n"
