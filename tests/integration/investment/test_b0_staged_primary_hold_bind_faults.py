"""在独占 PostgreSQL 验证 PRIMARY HOLD 与绑定的原生故障、权限和凭据传输。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from json import loads
from queue import Queue
from subprocess import run
from time import monotonic, sleep
from typing import Literal
from uuid import UUID, uuid4
import logging
import re

import pytest
from psycopg import Connection as PsycopgConnection, Error as PsycopgError
from psycopg.errors import Diagnostic
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from dayu.investment.domain.jobs import JobLeaseLostError
from dayu.investment.domain.primary_hold_bind import (
    PrimaryHoldBindCommitUnknownError,
    PrimaryHoldBindIdentityConflictError,
    PrimaryHoldBindPredecessorError,
    PrimaryHoldBindResultV1,
)
from dayu.investment.domain.agent_jobs import encode_static_plan_body_v1
from dayu.investment.storage import postgres_primary_hold_bind as storage
from tests.integration.investment import test_b0_staged_primary_hold_bind as native
from tests.integration.investment import conftest as native_fixture
from utils.shadow_primary_hold_bind_assets import load_primary_hold_bind_installation

pytestmark = pytest.mark.integration
_CUTS = (
    (native._HOLD, "INSERT"),
    (native._EFFECT, "INSERT"),
    (native._ACCOUNT, "UPDATE"),
    (native._INVOCATION, "INSERT"),
    (native._EVENT, "INSERT"),
)
_CUT_FUNCTION = "dayu_platform._synthetic_primary_bind_cut_v1"
_CUT_TRIGGER = "zz_synthetic_primary_bind_cut_v1"
_CUT_PREFIX = "synthetic_primary_bind_reached_cut_"
_BIND_CALL = "dayu_platform.bind_staged_primary_with_hold_v1"
_BIND_SIGNATURE = _BIND_CALL + "(uuid,uuid,uuid,bigint,bytea,uuid,bytea)"
_WAIT = text("""
    SELECT s.query
    FROM pg_catalog.pg_stat_activity s
    WHERE s.pid=:waiter AND s.datname=pg_catalog.current_database()
      AND s.backend_type='client backend' AND s.wait_event_type='Lock'
      AND pg_catalog.pg_blocking_pids(s.pid)=ARRAY[CAST(:holder AS integer)]
      AND EXISTS (SELECT 1 FROM pg_catalog.pg_locks l
          WHERE l.pid=s.pid AND l.locktype='tuple'
            AND l.relation='dayu_platform.quant_experiment_units'::pg_catalog.regclass
            AND format('(%s,%s)',l.page,l.tuple)=:ctid)
""")


@contextmanager
def _prepared(
    monkeypatch: pytest.MonkeyPatch, *, observe_full_query: bool = False,
) -> Iterator[tuple[native.b1_pilot._Owned, native._ApprovedCase, str]]:
    """在安装候选前建立真实 typed B1、O18 和受信审批前像。

    Args:
        monkeypatch：隔离原 fixture 的安装配置。
        observe_full_query：是否在独占 Postgres 扩大可观察语句长度。
    Returns:
        隔离数据库、已核准输入及 B1 目录摘要。
    Raises:
        AssertionError 或 DBAPIError：原生输入或冻结目录不符。
    """
    with monkeypatch.context() as boot:
        if observe_full_query:
            original = native_fixture._run_docker

            def start_with_full_query(args: list[str], postgres_password: str | None = None) -> str:
                """只为当前候选自己的固定镜像追加查询观察配置。

                Args:
                    args：原 Docker 调用固定参数。
                    postgres_password：可选的原 fixture 环境参数。
                Returns:
                    原 Docker 命令的标准输出。
                Raises:
                    PlatformIntegrationError：原 Docker 命令失败。
                """
                if args[0] == "run" and args[-1] == native_fixture.POSTGRES_16_14_IMAGE:
                    args = [*args, "postgres", "-c", "track_activity_query_size=65536"]
                return original(args, postgres_password=postgres_password)

            boot.setattr(native_fixture, "_run_docker", start_with_full_query)
        with native.b1_pilot._owned_candidate(monkeypatch, install=False) as owned:
            if observe_full_query:
                with owned.admin.begin() as conn:
                    assert conn.exec_driver_sql(
                        "SELECT pg_catalog.pg_size_bytes(current_setting('track_activity_query_size'))"
                    ).scalar_one() == 65536
            native._isolate_logs(owned)
            portfolio, opening = native._ISSUER.genesis._parents_and_genesis(owned.admin)
            tenant = portfolio["tenant_id"]
            assert type(tenant) is UUID
            with native.o18._candidate_lane(owned.admin, owned.app, existing_tenant=tenant) as lane:
                native._ISSUER._install_predecessors(owned.admin)
                standalone = native.b1_pilot._directory(owned)
                native._ISSUER._install_issuer(owned.admin)
                unit = native._seed_unit(owned.admin, portfolio, opening, tenant)
                expected = dict(native.b1_pilot._DIRECTORY_EXPECTED)
                with monkeypatch.context() as directory:
                    directory.setattr(native.b1_pilot, "_DIRECTORY_EXPECTED", expected | native._COMPOSED_PINS)
                    with native.b1_pilot._pilot(owned) as pilot:
                        assert pilot.identity.directory_sha256 != standalone.directory_sha256
                        case = native._prepare_delivery(pilot, lane, unit, tenant)
                        yield owned, case, pilot.identity.directory_sha256


@contextmanager
def _ready(
    monkeypatch: pytest.MonkeyPatch, *, observe_full_query: bool = False,
) -> Iterator[tuple[native.b1_pilot._Owned, Engine, native._ApprovedCase]]:
    """在已批准的原前像上安装候选并重新核对 B1 目录。

    Args:
        monkeypatch：隔离测试过程使用的替换上下文。
        observe_full_query：是否完整观察真实绑定 SELECT 文本。
    Returns:
        独占数据库、专用 Engine 和已核准的原始输入。
    Raises:
        AssertionError 或 DBAPIError：安装、目录或原生前驱不符。
    """
    with _prepared(monkeypatch, observe_full_query=observe_full_query) as (owned, case, directory_sha):
        with native._installed(owned.admin, case.delivery) as engine:
            assert native.b1_pilot._directory(owned).directory_sha256 == directory_sha
            yield owned, engine, case


def _bind(engine: Engine, case: native._ApprovedCase) -> PrimaryHoldBindResultV1:
    """以已批准的原领取和静态计划调用唯一绑定入口。

    Args:
        engine：本用例准入的实际专用 Psycopg Engine。
        case：完整且预先核准的原始用例。
    Returns:
        原绑定或同一绑定的精确回读。
    Raises:
        PrimaryHoldBindError：准入、事务或绑定证据不符。
    """
    store = storage.PostgresPrimaryHoldBindStore(engine, (case.delivery,))
    return store.bind(native.o18._scope(case.delivery.tenant_id), case.claim.lease,
                      correlation=case.correlation, static_plan=case.static_plan)


def _install_cut_function(admin: Engine) -> None:
    """安装只用于本隔离测试的原生失败切入函数。

    Args:
        admin：当前候选独占的管理员 Engine。
    Returns:
        无。
    Raises:
        DBAPIError：合成故障函数无法完整安装。
    """
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_CUT_FUNCTION}() RETURNS trigger
            LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $cut$
            BEGIN
                RAISE NOTICE '{_CUT_PREFIX}%', TG_TABLE_NAME;
                RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
            END
            $cut$;
        """, execution_options=native._ARCHIVE._NO_PARAMETERS)
        conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {_CUT_FUNCTION}() FROM PUBLIC")


@contextmanager
def _cut(admin: Engine, table: str, operation: str) -> Iterator[None]:
    """在已装候选的指定写边末端触发合成错误并清理。

    Args:
        admin：当前独占数据库的管理员 Engine。
        table：冻结写集合中的关系名。
        operation：关系的固定 INSERT 或 UPDATE 动作。
    Returns:
        仅在本次调用期间有效的原生故障上下文。
    Raises:
        AssertionError 或 DBAPIError：切入取值或安装清理不符。
    """
    assert (table, operation) in _CUTS
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE TRIGGER {_CUT_TRIGGER} AFTER {operation} ON dayu_platform.{table}
            FOR EACH ROW EXECUTE FUNCTION {_CUT_FUNCTION}()
        """)
    try:
        yield
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP TRIGGER {_CUT_TRIGGER} ON dayu_platform.{table}")


def test_primary_hold_bind_all_native_cuts_and_precommit_disconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证五个写入切口和提交前断开后五表及补集完整恢复。

    Args:
        monkeypatch：只给本合成 fixture 安装提交前断开故障。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：故障未实际到达或持久前像不一致。
    """
    with _ready(monkeypatch) as (owned, engine, case):
        prior = native.o18._snapshot(owned.admin)
        catalog = native._ISSUER._catalog(owned.admin)
        observed: list[str] = []
        observed_drivers: set[int] = set()

        def notice(diagnostic: Diagnostic) -> None:
            """保存原生触发器明确发出的固定到达标记。

            Args:
                diagnostic：来自本原生连接的临时诊断。
            Returns:
                无。
            Raises:
                无。
            """
            label = diagnostic.message_primary
            if isinstance(label, str) and label.startswith(_CUT_PREFIX):
                observed.append(label)

        def checkout(driver: PsycopgConnection, _record: ConnectionPoolEntry, _proxy: PoolProxiedConnection) -> None:
            """记录探针本次获得的实际后端，供独立证据断言。

            Args:
                driver：真实 Psycopg 物理驱动连接。
                _record：SQLAlchemy 池的连接记录。
                _proxy：本次获取的原池代理。
            Returns:
                无。
            Raises:
                无。
            """
            if id(driver) not in observed_drivers:
                driver.add_notice_handler(notice)
                observed_drivers.add(id(driver))

        _install_cut_function(owned.admin)
        event.listen(engine.pool, "checkout", checkout)
        try:
            for table, operation in _CUTS:
                before_count = len(observed)
                with _cut(owned.admin, table, operation):
                    with pytest.raises(PrimaryHoldBindPredecessorError):
                        _bind(engine, case)
                assert observed[before_count:] == [_CUT_PREFIX + table]
                assert native.o18._snapshot(owned.admin) == prior
                print(f"native_bind_cut reached_after_{operation.lower()} {table} rollback_exact")
        finally:
            event.remove(engine.pool, "checkout", checkout)
            with owned.admin.begin() as conn:
                conn.exec_driver_sql(f"DROP FUNCTION {_CUT_FUNCTION}()")
        assert native._ISSUER._catalog(owned.admin) == catalog

        def disconnect_before_commit(proxy: PoolProxiedConnection) -> None:
            """在 SQLAlchemy 发送 COMMIT 之前断开当前后端。

            Args:
                proxy：本次拥有事务的原 SQLAlchemy 池代理。
            Returns:
                无。
            Raises:
                OSError：受控的提交前物理断开。
            """
            driver = proxy.driver_connection
            assert isinstance(driver, PsycopgConnection)
            driver.close()
            raise OSError("synthetic disconnect before COMMIT submission")

        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", disconnect_before_commit)
            with pytest.raises(PrimaryHoldBindCommitUnknownError):
                _bind(engine, case)
        assert native.o18._snapshot(owned.admin) == prior
        assert _bind(engine, case).result_kind == "BOUND"
        assert native._changed(prior, native.o18._snapshot(owned.admin)) == native._BIND_WRITE_SET
        print("native_bind_precommit_disconnect rollback_exact one_fresh_retry")


def _enable_probe_logs(owned: native.b1_pilot._Owned, engine: Engine) -> None:
    """只为本用例新建的专用 LOGIN 打开真实服务器语句及错误日志。

    Args:
        owned：隔离数据库资源所有权证据。
        engine：本用例用于绑定的专用 Engine。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：目标脱离隔离范围或日志配置失败。
    """
    login, database = engine.url.username, engine.url.database
    assert isinstance(login, str) and login.startswith(native._BIND_LOGIN_PREFIX)
    assert isinstance(database, str) and database.startswith("dayu_shadow_v6_")
    assert engine.url.host == owned.admin.url.host == "127.0.0.1" and database == owned.admin.url.database
    quote = owned.admin.dialect.identifier_preparer.quote_identifier
    with owned.admin.begin() as conn:
        conn.exec_driver_sql(f"ALTER ROLE {quote(login)} IN DATABASE {quote(database)} SET log_statement='all'")
        conn.exec_driver_sql(f"ALTER ROLE {quote(login)} IN DATABASE {quote(database)} SET log_min_error_statement='error'")
    engine.dispose()


def _owned_logs(owned: native.b1_pilot._Owned) -> bytes:
    """读取已验证归属的 PostgreSQL 容器日志供进程内扫描。

    Args:
        owned：启动本容器的独占 fixture。
    Returns:
        由实际 Docker stdout 和 stderr 拼接的内存日志。
    Raises:
        pytest.fail：容器归属不一致或无法获得日志。
    """
    name = owned.cluster.container_name
    template = '{{ index .Config.Labels "' + native_fixture._LABEL_KEY + '" }}'
    identity = run(["docker", "inspect", "--format", template, name], capture_output=True, check=False, timeout=5)
    if identity.returncode or identity.stdout.strip() != owned.cluster.owner_label.encode():
        pytest.fail("fixture log owner verification failed", pytrace=False)
    stream = run(["docker", "logs", name], capture_output=True, check=False, timeout=5)
    if stream.returncode:
        pytest.fail("fixture server log unavailable", pytrace=False)
    return stream.stdout + b"\n" + stream.stderr


class _TransportLogProbe(logging.Handler):
    """仅在隔离进程内缓存应用日志供凭据检查。"""

    def __init__(self) -> None:
        """初始化仅驻内存的日志处理器。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        """捕获一项日志且不将内容发往测试报告。

        Args:
            record：来自实际 SQLAlchemy Engine 的日志。
        Returns:
            无。
        Raises:
            ValueError：原日志记录无法安全构造消息。
        """
        self.messages.append(record.getMessage())


@contextmanager
def _application_logs(level: int) -> Iterator[list[str]]:
    """在指定级别捕获实际日志，退出时恢复原处理器和传播设置。

    Args:
        level：仅本隔离场景使用的日志级别。
    Returns:
        本次操作的进程内应用日志条目。
    Raises:
        无。
    """
    logger = logging.getLogger("sqlalchemy.engine")
    previous_level, previous_handlers, previous_propagation = logger.level, logger.handlers[:], logger.propagate
    probe = _TransportLogProbe()
    logger.handlers[:] = [probe]
    logger.propagate = False
    logger.setLevel(level)
    try:
        yield probe.messages
    finally:
        logger.setLevel(previous_level)
        logger.handlers[:] = previous_handlers
        logger.propagate = previous_propagation
        probe.close()


def _assert_clean(evidence: bytes, token: bytes, *, channel: str, witness: str) -> None:
    """对实际输出检测原始字节和 bytea 十六进制，失败只记录固定类别。

    Args:
        evidence：当前独立观察通道的内容。
        token：仅限合成测试的凭据或冒充凭据。
        channel：固定的日志或查询通道标签。
        witness：固定的凭据类别标签。
    Returns:
        无。
    Raises:
        pytest.fail：检测到凭据原文或 bytea 十六进制。
    """
    if token in evidence:
        pytest.fail(f"synthetic credential observed channel={channel} witness={witness} form=raw", pytrace=False)
    if token.hex().encode() in evidence.lower():
        pytest.fail(f"synthetic credential observed channel={channel} witness={witness} form=hex", pytrace=False)


def _backend(conn: Connection) -> int:
    """读取当前实际 PostgreSQL 连接的后端 PID。

    Args:
        conn：当前持有事务的实际连接。
    Returns:
        当前后端的正整型 PID。
    Raises:
        AssertionError 或 DBAPIError：实际连接身份不可验证。
    """
    pid = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
    assert type(pid) is int
    return pid


def _observe_tuple(admin: Engine, *, holder: int, waiter: int, ctid: str, canary: bytes) -> None:
    """由独立观察者确认准确的阻塞后端、物理行和服务端绑定语句。

    Args:
        admin：用于读取进程统计的隔离管理员 Engine。
        holder：持有 Q12 KEY SHARE 锁的实际 PID。
        waiter：独立绑定连接真实 PID。
        ctid：锁住的 Q12 原生行坐标。
        canary：仅在独占场景使用的合成原领取凭据。
    Returns:
        无。
    Raises:
        pytest.fail 或 DBAPIError：等待、查询占位或保密边界不符合预期。
    """
    limit = monotonic() + 10
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
        while monotonic() < limit:
            query = observer.execute(_WAIT, {"holder": holder, "waiter": waiter, "ctid": ctid}).scalar_one_or_none()
            if query is not None:
                if _BIND_CALL not in query or set(re.findall(r"\$[1-7]\b", query)) != {f"${i}" for i in range(1, 8)}:
                    pytest.fail("actual blocked statement lacks seven server bind markers", pytrace=False)
                _assert_clean(query.encode(), canary, channel="pg_stat_activity", witness="retained_raw")
                return
            sleep(0.025)
    pytest.fail("exact tuple and blocking backend were not observed", pytrace=False)


def _lower_args(case: native._ApprovedCase, tenant: UUID) -> dict[str, bytes | int | UUID]:
    """为无权角色负例构造不含真实领取凭据的绑定参数。

    Args:
        case：用例原目标身份及静态计划。
        tenant：测试传给数据库的明确租户参数。
    Returns:
        有类型约束的 SQL 参数映射。
    Raises:
        ValueError：原静态计划编码不合法。
    """
    return {
        "tenant_id": tenant, "job_run_id": case.claim.job_id, "original_attempt_id": case.claim.attempt_id,
        "lease_fence": case.claim.lease.fence, "lease_token_bytes": b"0" * 64,
        "correlation_id": case.correlation.id, "static_plan_body": encode_static_plan_body_v1(case.static_plan),
    }


def _assert_denied(conn: Connection, case: native._ApprovedCase, tenant: UUID) -> None:
    """直接到达真实 SQL，确认无权的角色或租户被拒绝。

    Args:
        conn：有实际身份的独占连接。
        case：用例原目标身份及静态计划。
        tenant：待拒绝的目标租户。
    Returns:
        无。
    Raises:
        AssertionError：下层调用未返回原 PostgreSQL 42501。
    """
    with pytest.raises(DBAPIError) as denied:
        conn.execute(storage._BIND_ENTRY, _lower_args(case, tenant)).mappings().one()
    assert isinstance(denied.value.orig, PsycopgError) and denied.value.orig.sqlstate == "42501"


def test_primary_hold_bind_native_server_bound_log_canary(monkeypatch: pytest.MonkeyPatch) -> None:
    """独立确认 Q12 真实锁等待、服务端参数绑定和成功及失败时的凭据保护。

    Args:
        monkeypatch：限定本原生探针的拥有者启动和验证行为。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：任一锁、权限或真实日志证据缺失。
    """
    with _ready(monkeypatch, observe_full_query=True) as (owned, engine, case):
        tenant = case.delivery.tenant_id
        _enable_probe_logs(owned, engine)
        prior = native.o18._snapshot(owned.admin)
        canary = case.claim.lease.raw_token.encode("ascii")
        digest = sha256(canary).hexdigest()
        assert digest == case.arc["original_invocation_attempt_token_sha256"]

        with owned.app.begin() as conn:
            assert conn.execute(text("SELECT pg_catalog.has_function_privilege(:fn,'EXECUTE')"),
                                {"fn": _BIND_SIGNATURE}).scalar_one() is False
            _assert_denied(conn, case, tenant)
        with engine.begin() as conn:
            storage._prepare_connection(conn, tenant)
            _assert_denied(conn, case, uuid4())
        assert native.o18._snapshot(owned.admin) == prior

        pids: Queue[int] = Queue()
        def checkout(driver: PsycopgConnection, _record: ConnectionPoolEntry, _proxy: PoolProxiedConnection) -> None:
            """记录探针本次获得的实际后端，供独立证据断言。

            Args:
                driver：真实 Psycopg 物理驱动连接。
                _record：SQLAlchemy 池的连接记录。
                _proxy：本次获取的原池代理。
            Returns:
                无。
            Raises:
                无。
            """
            pids.put(driver.info.backend_pid)

        store = storage.PostgresPrimaryHoldBindStore(engine, (case.delivery,))
        used_digest = replace(case.claim.lease, raw_token=digest)
        event.listen(engine.pool, "checkout", checkout)
        try:
            with _application_logs(logging.DEBUG) as denied_logs:
                with pytest.raises(JobLeaseLostError) as rejected:
                    store.bind(native.o18._scope(tenant), used_digest,
                               correlation=case.correlation, static_plan=case.static_plan)
                digest_pid = pids.get(timeout=3)
                with pytest.raises(JobLeaseLostError) as rejected_raw:
                    store.bind(native.o18._scope(tenant), case.claim.lease,
                               correlation=replace(case.correlation, id=uuid4()), static_plan=case.static_plan)
                raw_pid = pids.get(timeout=3)
            assert native.o18._snapshot(owned.admin) == prior
            # 成功调用用 INFO 观测发送 SQL，避免 DEBUG 枚举合法返回行的持久摘要。
            with _application_logs(logging.INFO) as success_logs:
                where = " AND ".join(f"{key}=:{key}" for key in native._PHASE._UNIT_KEY)
                with ThreadPoolExecutor(max_workers=1) as worker:
                    with owned.admin.begin() as holder:
                        holder_pid = _backend(holder)
                        # KEY SHARE 只与要求的 FOR UPDATE 冲突，允许 FOR SHARE。
                        ctid = holder.execute(text(f"""
                            SELECT p.ctid::text FROM dayu_platform.quant_experiment_units p
                            WHERE {where} FOR KEY SHARE OF p
                        """), case.unit).scalar_one()
                        granted = worker.submit(_bind, engine, case)
                        waiter_pid = pids.get(timeout=5)
                        assert waiter_pid != holder_pid
                        _observe_tuple(owned.admin, holder=holder_pid, waiter=waiter_pid, ctid=ctid, canary=canary)
                    assert granted.result(timeout=10).result_kind == "BOUND"
        finally:
            event.remove(engine.pool, "checkout", checkout)

        observations = (
            ("adapter_error_digest", str(rejected.value)),
            ("adapter_error_raw", str(rejected_raw.value)),
            ("adapter_denied_debug", "\n".join(denied_logs)),
            ("adapter_success_info", "\n".join(success_logs)),
        )
        for label, contents in observations:
            _assert_clean(contents.encode(), canary, channel=label, witness="retained_raw")
            _assert_clean(contents.encode(), digest.encode(), channel=label, witness="rejected_digest")
        for messages in (denied_logs, success_logs):
            if not any(_BIND_CALL in message for message in messages) or not any(
                "SQL parameters hidden" in message for message in messages
            ):
                pytest.fail("actual adapter statement redaction evidence unavailable", pytrace=False)
        until = monotonic() + 5
        while True:
            logs = _owned_logs(owned)
            _assert_clean(logs, canary, channel="postgres_server", witness="retained_raw")
            _assert_clean(logs, digest.encode(), channel="postgres_server", witness="rejected_digest")
            lines = logs.splitlines()
            errors = [
                (index, line) for index, line in enumerate(lines)
                if b"ERROR:" in line and b"JOB_LEASE_LOST" in line
                and any(f"[{pid}]".encode() in line for pid in (digest_pid, raw_pid))
            ]
            if len(errors) == 2 and all(
                f"[{pid}]".encode() in entry[1] for pid, entry in zip((digest_pid, raw_pid), errors, strict=True)
            ):
                positive = [
                    (index, line) for index, line in enumerate(lines)
                    if index > errors[-1][0] and f"[{waiter_pid}]".encode() in line
                    and b"execute " in line and _BIND_CALL.encode() in line and b"$5" in line
                ]
                if len(positive) == 1 and any(
                    f"[{waiter_pid}]".encode() in line and b"COMMIT" in line
                    for line in lines[positive[0][0]+1:]
                ):
                    break
            if monotonic() >= until:
                pytest.fail("positive or negative server statement evidence unavailable", pytrace=False)
            sleep(0.05)
        assert native._changed(prior, native.o18._snapshot(owned.admin)) == native._BIND_WRITE_SET
        print("native_bind_q12_keyshare_conflict exact_tuple server_markers_1_to_7")
        print("native_bind_transport server_success_and_rejection logs_token_and_digest_absent app_acl_wrong_tenant_digest_and_raw_wrong_correlation_denied")


def _disable_event_parent_insert_check(conn: Connection) -> None:
    """禁用原生 Q30 外键 INSERT 检查触发器并保持原外键定义。

    Args:
        conn：本隔离库中拥有故障注入事务的实际管理员连接。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：触发器身份、原外键定义或隔离 DDL 不符。
    """
    query = text("""
        SELECT t.tgname::text, t.tgenabled::text, t.tgtype,
               c.oid, c.convalidated, c.condeferrable, c.condeferred, c.confmatchtype::text,
               pg_catalog.pg_get_constraintdef(c.oid,false)
        FROM pg_catalog.pg_trigger t
        JOIN pg_catalog.pg_constraint c ON c.oid=t.tgconstraint AND c.conrelid=t.tgrelid
        JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
        WHERE t.tgrelid='dayu_platform.agent_research_invocation_events'::pg_catalog.regclass
          AND c.conname='fk_invocation_event_parent' AND c.contype='f' AND t.tgisinternal
          AND p.pronamespace='pg_catalog'::pg_catalog.regnamespace AND p.proname='RI_FKey_check_ins'
          AND t.tgtype=5
    """)
    prior = tuple(conn.execute(query).one())
    name, mode, trigger_type, _, valid, can_defer, deferred, match, _ = prior
    assert isinstance(name, str) and re.fullmatch(r"RI_ConstraintTrigger_c_[0-9]+", name)
    assert (mode, trigger_type, valid, can_defer, deferred, match) == ("O", 5, True, False, False, "f")
    quoted = conn.dialect.identifier_preparer.quote_identifier(name)
    conn.exec_driver_sql(f"ALTER TABLE dayu_platform.agent_research_invocation_events DISABLE TRIGGER {quoted}")
    after = tuple(conn.execute(query).one())
    assert after == (prior[0], "D", *prior[2:])


def test_primary_hold_bind_rejects_original_acl_and_rls_installer_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证原授权、策略或外键执行漂移在安装事务内原子拒绝。

    Args:
        monkeypatch：隔离本用例的 fixture 组合和前驱。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：漂移未被拒绝或事务回滚不完整。
    """
    with _prepared(monkeypatch) as (owned, case, directory_sha):
        baseline = native._ISSUER._catalog(owned.admin)
        before = native.o18._snapshot(owned.admin)
        owners_sql = load_primary_hold_bind_installation((case.delivery,)).owners_sql
        mutations = (
            ("old_app_table_insert",
             "GRANT INSERT ON dayu_platform.agent_research_invocations TO dayu_platform_app"),
            ("old_app_column_update",
             "GRANT UPDATE (row_version) ON dayu_platform.agent_research_invocations TO dayu_platform_app"),
            ("old_named_rls",
             "ALTER POLICY tenant_isolation ON dayu_platform.agent_research_invocations USING (true) WITH CHECK (true)"),
            ("original_q30_insert_ri_disabled", None),
        )
        for label, mutation in mutations:
            with pytest.raises(DBAPIError) as failure, owned.admin.begin() as conn:
                if mutation is None:
                    _disable_event_parent_insert_check(conn)
                else:
                    conn.exec_driver_sql(mutation)
                conn.exec_driver_sql(owners_sql, execution_options=native._ARCHIVE._NO_PARAMETERS)
            original = failure.value.orig
            assert isinstance(original, PsycopgError) and original.sqlstate == "55000"
            assert original.diag.message_primary in {
                "PRIMARY_HOLD_BIND_INSTALL_PREDECESSOR_INVALID", "PRIMARY_HOLD_BIND_INSTALL_ACL_INVALID",
            }
            assert native._ISSUER._catalog(owned.admin) == baseline
            assert native.o18._snapshot(owned.admin) == before
            print(f"native_bind_installer {label} rejected rollback_exact")
        with native._installed(owned.admin, case.delivery) as engine:
            assert native.b1_pilot._directory(owned).directory_sha256 == directory_sha
            assert _bind(engine, case).result_kind == "BOUND"


def test_primary_hold_bind_rejects_orphan_with_changed_subject_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证变更 subject 摘要的孤儿 Q27 拒绝首次绑定并保持持久前像。

    Args:
        monkeypatch：隔离本用例的真实原生安装。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：拒绝分类或独立快照不符。
    """
    with _ready(monkeypatch) as (owned, engine, case):
        delivery = case.delivery
        identity = native._hold_identity(delivery.tenant_id, delivery.job_run_id, case.correlation.id,
                                         native._decode_delivery(delivery))
        other_digest = sha256(b"synthetic orphan subject collision witness").hexdigest()
        assert other_digest != identity.subject_sha256
        with owned.admin.begin() as seed:
            native._B1._set_tenant(seed, delivery.tenant_id)
            account = seed.execute(text("""
                SELECT tenant_id,budget_account_id,budget_account_version,period_start,period_end,
                       currency,budget_policy_sha256,open_hold_minor,row_version
                FROM dayu_platform.model_budget_accounts WHERE tenant_id=:tenant
            """), {"tenant": delivery.tenant_id}).mappings().one()
            assert account["open_hold_minor"] == account["row_version"] == 0
            assert not seed.execute(text("""
                SELECT 1 FROM dayu_platform.model_budget_reservations WHERE tenant_id=:tenant
            """), {"tenant": delivery.tenant_id}).all()
            account_key = {key: account[key] for key in (
                "tenant_id", "budget_account_id", "budget_account_version", "period_start", "period_end",
                "currency", "budget_policy_sha256",
            )}
            native.o18._insert(seed, 3, {
                **account_key, "reservation_id": uuid4(),
                "reservation_fingerprint": sha256(b"synthetic orphan foreign reservation").hexdigest(),
                "budget_subject_id": identity.subject_id, "budget_subject_version": 1,
                "budget_subject_sha256": other_digest,
                "max_hold_minor": native._AMOUNT, "charged_minor": 0, "released_minor": 0,
                "state": "HOLD_COMMITTED", "row_version": 0,
                "created_at": seed.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one(),
                "settled_at": None,
            })
        before = native.o18._snapshot(owned.admin)
        assert len(before[native._HOLD]) == 1
        assert all(not before[table] for table in (native._EFFECT, native._INVOCATION, native._EVENT))
        with pytest.raises(PrimaryHoldBindIdentityConflictError):
            _bind(engine, case)
        assert native.o18._snapshot(owned.admin) == before
        print("native_bind_orphan changed_digest same_subject_v1 conflict_zero_new_facts")


_O19_CALL = text("""
    SELECT (r.budget_account).open_hold_minor, (r.budget_account).row_version,
           (r.reservation).reservation_id, (r.reservation).max_hold_minor,
           (r.hold_effect).effect_fingerprint, (r.hold_effect).amount_minor
    FROM dayu_platform.admit_model_budget_v1(
        pg_catalog.jsonb_populate_record(NULL::dayu_platform.model_budget_accounts, CAST(:account AS jsonb)),
        pg_catalog.jsonb_populate_record(NULL::dayu_platform.model_budget_reservations, CAST(:hold AS jsonb)),
        pg_catalog.jsonb_populate_record(NULL::dayu_platform.model_budget_effects, CAST(:effect AS jsonb)),
        CAST(:invocation_id AS uuid), CAST(:invocation_version AS bigint)
    ) r
""")


def _o19_inputs(
    conn: Connection, case: native._ApprovedCase, amount: int,
) -> tuple[dict[str, str | int | UUID], tuple[UUID, str]]:
    """从实际 Q26 原行构造真私有 O19 所需的三个完整物理投影。

    Args:
        conn：已获准的原 root owner 事务。
        case：本轮真实原 Job、ARC 和预算审批。
        amount：当前合成探针的冻结正常额或零额。
    Returns:
        三个原生复合参数和独立重算的 reservation/effect 身份。
    Raises:
        AssertionError 或 DBAPIError：实际账户和批准前像不匹配。
    """
    delivery = case.delivery
    grant = replace(native._decode_delivery(delivery), hold_minor=amount)
    identity = native._hold_identity(delivery.tenant_id, delivery.job_run_id, case.correlation.id, grant)
    physical = conn.execute(text("""
        SELECT pg_catalog.row_to_json(a)::text, pg_catalog.clock_timestamp()::text
        FROM dayu_platform.model_budget_accounts a
        WHERE (a.tenant_id, a.budget_account_id, a.budget_account_version)=(:tenant,:account,:version)
    """), {"tenant": delivery.tenant_id, "account": grant.budget.budget_account_id,
           "version": grant.budget.budget_account_version}).one()
    account_raw, occurred = tuple(physical)
    assert type(account_raw) is str and type(occurred) is str
    account: dict[str, native.JsonValue] = loads(account_raw)
    assert account["state"] == "ACTIVE" and account["open_hold_minor"] == account["row_version"] == 0
    budget_fields = (
        "tenant_id", "budget_account_id", "budget_account_version", "period_start", "period_end", "currency",
        "budget_policy_sha256",
    )
    common: dict[str, native.JsonValue] = {
        **{key: account[key] for key in budget_fields},
        "reservation_id": str(identity.reservation.reservation_id),
        "reservation_fingerprint": identity.reservation.reservation_fingerprint,
        "budget_subject_id": str(identity.subject_id), "budget_subject_version": 1,
        "budget_subject_sha256": identity.subject_sha256, "created_at": occurred,
    }
    hold = {
        **common, "max_hold_minor": amount, "charged_minor": 0, "released_minor": 0,
        "state": "HOLD_COMMITTED", "row_version": 0, "settled_at": None,
    }
    effect = {
        **common, "effect_ordinal": 0, "effect_kind": "HOLD_COMMITTED", "amount_minor": amount,
        "effect_fingerprint": identity.effect_fingerprint, **dict.fromkeys(storage._RESOLUTION_SUFFIX),
    }
    return {
        "account": account_raw, "hold": native._json(hold).decode("utf-8"),
        "effect": native._json(effect).decode("utf-8"), "invocation_id": identity.invocation_id, "invocation_version": 1,
    }, (identity.reservation.reservation_id, identity.effect_fingerprint)


@pytest.mark.parametrize("splice", ("invocation_id", "invocation_version"))
def test_primary_hold_bind_private_o19_rejects_invocation_splice(
    monkeypatch: pytest.MonkeyPatch, splice: Literal["invocation_id", "invocation_version"],
) -> None:
    """证明私有 O19 独立验证真实投影的 invocation 前像后才允许写入。

    Args:
        monkeypatch：仅隔离真实 PostgreSQL fixture 的配置。
        splice：使用实际有效原复合投影时唯一改变的调用字段。
    Returns:
        无。
    Raises:
        AssertionError 或 DBAPIError：下层身份校验路径、零写或正向原生对照不符。
    """
    with _ready(monkeypatch) as (owned, _, case):
        before = native.o18._snapshot(owned.admin)
        observed_cut: list[str] = []

        def record_cut(diagnostic: Diagnostic) -> None:
            """捕捉 Q27 实际写切口的固定标记。

            Args:
                diagnostic：当前连接接收的原生诊断。
            Returns:
                无。
            Raises:
                无。
            """
            if diagnostic.message_primary == _CUT_PREFIX + native._HOLD:
                observed_cut.append(_CUT_PREFIX)

        _install_cut_function(owned.admin)
        try:
            with _cut(owned.admin, native._HOLD, "INSERT"):
                with owned.admin.begin() as conn:
                    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                    native._B1._set_tenant(conn, case.delivery.tenant_id)
                    assert conn.exec_driver_sql("""
                        SELECT current_user='dayu_platform_function_owner' AND current_user<>session_user
                               AND NOT (r.rolsuper OR r.rolbypassrls)
                        FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
                    """).scalar_one() is True
                    args, identity = _o19_inputs(conn, case, native._AMOUNT)
                    wrong = {**args, splice: uuid4() if splice == "invocation_id" else 2}
                    assert args[splice] != wrong[splice]
                    driver = conn.connection.driver_connection
                    assert isinstance(driver, PsycopgConnection)
                    driver.add_notice_handler(record_cut)
                    try:
                        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                            conn.execute(_O19_CALL, wrong).one()
                    finally:
                        driver.remove_notice_handler(record_cut)
                    original = denied.value.orig
                    assert isinstance(original, PsycopgError) and original.sqlstate == "P0001"
                    expected = (
                        "PRIMARY_HOLD_BIND_IDENTITY_CONFLICT" if splice == "invocation_id"
                        else "PRIMARY_HOLD_BIND_PREDECESSOR_INVALID"
                    )
                    assert original.diag.message_primary == expected and not observed_cut
            assert native.o18._snapshot(owned.admin) == before
        finally:
            with owned.admin.begin() as conn:
                conn.exec_driver_sql(f"DROP FUNCTION {_CUT_FUNCTION}()")

        with owned.admin.connect() as conn, conn.begin() as txn:
            conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            native._B1._set_tenant(conn, case.delivery.tenant_id)
            result = tuple(conn.execute(_O19_CALL, args).one())
            assert result == (native._AMOUNT, 1, identity[0], native._AMOUNT, identity[1], native._AMOUNT)
            txn.rollback()
        assert native.o18._snapshot(owned.admin) == before
        print(f"native_o19_splice {splice} exact_validation zero_write valid_typed_control")

        if splice == "invocation_version":
            with owned.admin.connect() as conn, conn.begin() as txn:
                conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                native._B1._set_tenant(conn, case.delivery.tenant_id)
                zero_args, zero_identity = _o19_inputs(conn, case, 0)
                result = tuple(conn.execute(_O19_CALL, zero_args).one())
                assert result == (0, 0, zero_identity[0], 0, zero_identity[1], 0)
                txn.rollback()
            assert native.o18._snapshot(owned.admin) == before
            print("native_o19_zero private_lower_only exact_facts no_account_cas")
