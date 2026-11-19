"""在隔离 PostgreSQL 核验原结算截止时间、原 Job 到期及来源身份。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from queue import Queue
from time import sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, TextClause, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import JobAttemptReceipt, JobClaim
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_f0_predecessor_lineage as locks
from tests.integration.investment import test_b0_o15_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_settlement_job_claim_admission as admission
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment import test_b0_staged_o15_t1_dispatch as dispatch
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = runtime._Row
_SourceSnapshot = dict[str, tuple[str, ...]]
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o15-deadline-proof.sql"
_PIN = "f33107157be3f70e00070ea8ef48660440aaf78316b32eac230d725531312cfc"
_SUCCESSOR_SQL = _SQL.with_name("staged-o15-deadline-visibility-successor.sql")
_SUCCESSOR_PIN = "d9708a3f9c5ead7f76249daca74da6628e6f18cd685a343de0b357a38806cbf0"
_SUCCESSOR_BODY_PIN = "867a208f0caea49d95ca90e367dd8130c6d7819216e23d09137c94e3278c4b34"
_INSTALL_CONFLICT = "O15_DEADLINE_VISIBILITY_INSTALL_CONFLICT"
_INVALID = "SETTLEMENT_DEADLINE_SOURCE_INVALID"
_ATTEMPT_TABLE = "dayu_platform.job_attempts"
_ATTEMPT_POLICY = f"staged_o15_attempt_scope_v1 ON {_ATTEMPT_TABLE}"
_OBSERVER = "dayu_platform.observe_settlement_deadline_v1(uuid,uuid,uuid,text)"
_PROC_DEFINITION = text("SELECT pg_get_functiondef(to_regprocedure(:signature))")
_OBSERVE = text("""
    SELECT * FROM dayu_platform.observe_settlement_deadline_v1(:tenant_id,:obligation_id,:job,:request_identity)
""")
_LOCK_CHECKPOINT = text("""
    SELECT checkpoint_id FROM dayu_platform.unit_arm_continuation_checkpoints
    WHERE (tenant_id,portfolio_id,unit_id,arm_code,execution_window_id)
        =(:tenant_id,:portfolio_id,:unit_id,:arm_code,:execution_window_id)
    FOR UPDATE
""")
_LOCK_JOB = text("""
    SELECT id FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant_id,:job) FOR UPDATE
""")
_PARENT_DRIFT = text("""
    UPDATE dayu_platform.job_runs SET available_at=original_available_at+interval '1 microsecond'
    WHERE (tenant_id,id)=(:tenant_id,:job) RETURNING id
""")
_CONFIRMATION_DRIFT = text("""
    UPDATE dayu_platform.shadow_settlement_obligation_events
    SET business_effective_at=business_effective_at-interval '1 microsecond'
    WHERE (tenant_id,obligation_id,event_kind)=(:tenant_id,:obligation_id,'ENQUEUE_CONFIRMED')
    RETURNING job_run_id
""")
_VISIBILITY_REJECTED = ("55000", "SETTLEMENT_DEADLINE_VISIBILITY_UNAVAILABLE")
_VISIBILITY_DRIFTS = (
    f"CREATE POLICY fixture_extra_read ON {_ATTEMPT_TABLE} FOR SELECT TO {v6._OWNER} USING (false)",
    f"ALTER POLICY {_ATTEMPT_POLICY} USING (false)",
    f"ALTER POLICY {_ATTEMPT_POLICY} TO PUBLIC",
    f"ALTER POLICY tenant_isolation ON {_ATTEMPT_TABLE} TO dayu_platform_app",
    f"ALTER POLICY tenant_isolation ON {_ATTEMPT_TABLE} TO PUBLIC",
    f"ALTER POLICY tenant_isolation ON {_ATTEMPT_TABLE} WITH CHECK (false)",
    f"ALTER POLICY {_ATTEMPT_POLICY} WITH CHECK (true)",
    f"ALTER TABLE {_ATTEMPT_TABLE} NO FORCE ROW LEVEL SECURITY",
    f"ALTER TABLE {_ATTEMPT_TABLE} DISABLE ROW LEVEL SECURITY",
)
_NULL_RESTRICTIVE_CHECK = text(f"""
    DO $test$
    DECLARE predicate text;
    BEGIN
        SELECT pg_get_expr(polqual,polrelid) INTO STRICT predicate FROM pg_policy
        WHERE polrelid='{_ATTEMPT_TABLE}'::regclass AND polname='staged_o15_attempt_scope_v1';
        DROP POLICY {_ATTEMPT_POLICY};
        EXECUTE format('CREATE POLICY {_ATTEMPT_POLICY}
            AS RESTRICTIVE FOR ALL TO {v6._OWNER} USING (%s)', predicate);
    END;
    $test$
""")
_FAILURE_DRIFT = text("""
    UPDATE dayu_platform.job_runs SET safe_failure_code='retry_exhausted'
    WHERE (tenant_id,id)=(:tenant_id,:job) AND safe_failure_code='deadline_exceeded'
    RETURNING id
""")


def install_settlement_deadline_fixture(conn: Connection) -> None:
    """在隔离连接安装固定的原截止观察入口及 F0 共装后继。

    Args:
        conn: 已完成共装的隔离管理连接。

    Returns:
        无。

    Raises:
        AssertionError: 候选 SQL 摘要漂移。
        DBAPIError: PostgreSQL 拒绝装配。
    """
    for source, pin in ((_SQL, _PIN), (_SUCCESSOR_SQL, _SUCCESSOR_PIN)):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)


def _source_snapshot(admin: Engine, keys: _Row) -> _SourceSnapshot:
    """从独立连接读取经济、知识链和 Q77 的全部持久行。"""
    with admin.begin() as conn:
        source = runtime._snapshot(conn, keys)
        source["settlement_job_request_receipts"] = tuple(conn.execute(text("""
            SELECT row_to_json(r)::text FROM dayu_platform.settlement_job_request_receipts r
            WHERE r.tenant_id=:tenant_id ORDER BY 1
        """), keys).scalars())
    return source


def _observe(admin: Engine, system: Engine, keys: _Row) -> _Row:
    """以真实 SYSTEM 调用观测，并核对使用数据库当前采样。"""
    lower = settlement._clock(admin)
    with system.begin() as conn:
        v6._tenant(conn, keys)
        result: _Row = dict(conn.execute(_OBSERVE, keys).mappings().one())
    upper = settlement._clock(admin)
    assert isinstance(observed := result["observed_at"], datetime) and lower <= observed <= upper
    return result


def _observe_across_locked_deadline(admin: Engine, system: Engine, keys: _Row, deadline: datetime) -> _Row:
    """在截止前确认真实 Q48 阻塞，到达原截止后释放并读取取样。"""
    readers: Queue[int] = Queue()

    def observe() -> _Row:
        """在独立 SYSTEM 后端提交同一观察请求。"""
        with system.begin() as conn:
            v6._tenant(conn, keys)
            conn.exec_driver_sql("SET LOCAL statement_timeout='30s'")
            pid = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(pid, int)
            readers.put(pid)
            return dict(conn.execute(_OBSERVE, keys).mappings().one())

    with ThreadPoolExecutor(max_workers=1) as workers, admin.connect() as blocker, admin.connect() as witness:
        with blocker.begin():
            assert isinstance(blocker.execute(_LOCK_CHECKPOINT, keys).scalar_one(), UUID)
            holder_pid = blocker.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(holder_pid, int)
            future = workers.submit(observe)
            locks._await_f0_lock_wait(witness, readers.get(timeout=5), holder_pid)
            locked_at = blocker.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
            assert isinstance(locked_at, datetime) and locked_at < deadline
            release_bound = locked_at
            while release_bound < deadline:
                sleep(min((deadline - release_bound).total_seconds(), 1))
                release_bound = blocker.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
                assert isinstance(release_bound, datetime)
        result = future.result(timeout=10)
    assert isinstance(observed := result["observed_at"], datetime)
    assert deadline <= release_bound <= observed <= settlement._clock(admin)
    return result


def _assert_drift_rejected(
    admin: Engine, system: Engine, keys: _Row, drift: TextClause | tuple[TextClause, ...],
    expected: tuple[str, str] = ("23514", _INVALID),
) -> None:
    """在回滚事务中构造来源漂移并以实际 SYSTEM 会话验证拒绝。

    Args:
        admin: 隔离管理引擎。
        system: 独立 SYSTEM 引擎。
        keys: 当前结算 Job 和义务对应的合成绑定。
        drift: 在切换身份之前执行的目录或数据漂移语句。
        expected: 预期的 SQLSTATE 和原样错误消息。

    Returns:
        无。

    Raises:
        AssertionError: 未返回指定拒绝或漂移命中了其他 Job。
    """
    login = system.url.username
    assert login is not None
    quoted_login = admin.dialect.identifier_preparer.quote_identifier(login)
    with pytest.raises(DBAPIError) as rejected, admin.begin() as conn:
        for statement in drift if isinstance(drift, tuple) else (drift,):
            changed = conn.execute(statement, keys)
            if changed.returns_rows:
                assert changed.scalar_one() == keys["job"]
        conn.exec_driver_sql(f"SET LOCAL SESSION AUTHORIZATION {quoted_login}")
        v6._tenant(conn, keys)
        conn.execute(_OBSERVE, keys).one()
    o44._assert_rejection(rejected.value, *expected)


def _pre_coinstall_policies() -> tuple[tuple[TextClause, ...], ...]:
    """用原确认和分派 SQL 构造两条已知但未共装的权限目录。

    Args:
        无。

    Returns:
        各个负例在同一事务依次执行的目录语句。

    Raises:
        AssertionError: 来源摘要或策略片段身份漂移。
    """
    predecessor = codec._pinned(confirmation._SOURCE, confirmation._SHA).decode()
    dispatched = codec._pinned(dispatch._SOURCE, dispatch._SHA).decode()
    create_prefix = f"CREATE POLICY {_ATTEMPT_POLICY}\n"
    alter_prefix = f"ALTER POLICY {_ATTEMPT_POLICY} USING "
    assert predecessor.count(create_prefix) == dispatched.count(alter_prefix) == 1
    create = create_prefix + predecessor.split(create_prefix, 1)[1].split(";", 1)[0]
    alter = alter_prefix + dispatched.split(alter_prefix, 1)[1].split(";", 1)[0]
    confirmed = (text(f"DROP POLICY {_ATTEMPT_POLICY}"), text(create))
    standalone = (*confirmed, text(alter))
    pre_f0 = (*standalone, text(f"ALTER POLICY tenant_isolation ON {_ATTEMPT_TABLE} TO dayu_platform_app"))
    return confirmed, standalone, pre_f0


def _assert_successor_installation_rejects_drift(conn: Connection) -> None:
    """以可回滚子事务校验后继的安装身份和原观察器锚点。

    Args:
        conn: 已装配 F0 共装权限且未安装截止观察器的管理连接。

    Returns:
        无。

    Raises:
        AssertionError: 变更过的前驱、权限或身份未被拒绝。
        DBAPIError: 测试前置 SQL 执行失败。
    """
    successor = codec._pinned(_SUCCESSOR_SQL, _SUCCESSOR_PIN).decode()
    with pytest.raises(DBAPIError) as missing, conn.begin_nested():
        conn.exec_driver_sql(successor, execution_options=archive._NO_PARAMETERS)
    o44._assert_rejection(missing.value, "55000", _INSTALL_CONFLICT)
    with conn.begin_nested() as predecessor_fixture:
        conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        definition = conn.execute(_PROC_DEFINITION, {"signature": _OBSERVER}).scalar_one()
        assert isinstance(definition, str) and definition.count("\nDECLARE\n") == 1
        for statement in (
            f"SET LOCAL ROLE {v6._OWNER}",
            f"GRANT EXECUTE ON FUNCTION {_OBSERVER} TO PUBLIC",
            f"ALTER FUNCTION {_OBSERVER} SET row_security=off",
            definition.replace("\nDECLARE\n", "\n-- synthetic predecessor drift\nDECLARE\n"),
        ):
            with pytest.raises(DBAPIError) as drift, conn.begin_nested():
                conn.exec_driver_sql(statement, execution_options=archive._NO_PARAMETERS)
                conn.exec_driver_sql(successor, execution_options=archive._NO_PARAMETERS)
            o44._assert_rejection(drift.value, "55000", _INSTALL_CONFLICT)
        assert conn.execute(_PROC_DEFINITION, {"signature": _OBSERVER}).scalar_one() == definition
        predecessor_fixture.rollback()


def test_o15_deadline_observes_real_confirmed_job_and_native_sweep_without_mutation(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """观察同一未领取结算任务，区分原截止已到和原调度器完成到期处理。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    with admin.begin() as conn:
        job_security = conn.execute(v6._JOB_SECURITY).all()
        _assert_successor_installation_rejects_drift(conn)
        install_settlement_deadline_fixture(conn)
        assert conn.execute(v6._JOB_SECURITY).all() == job_security
        assert conn.execute(text("""
            SELECT encode(sha256(convert_to(prosrc,'UTF8')),'hex')
            FROM pg_catalog.pg_proc WHERE oid=to_regprocedure(:signature)
        """), {"signature": _OBSERVER}).scalar_one() == _SUCCESSOR_BODY_PIN
        successor = codec._pinned(_SUCCESSOR_SQL, _SUCCESSOR_PIN).decode()
        with pytest.raises(DBAPIError) as duplicate, conn.begin_nested():
            conn.exec_driver_sql(successor, execution_options=archive._NO_PARAMETERS)
        o44._assert_rejection(duplicate.value, "55000", _INSTALL_CONFLICT)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=15))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=8))
    unit, _ = execution._fill_buy(admin, app, monkeypatch)
    tenant, obligation, identity = (unit[key] for key in (
        "tenant_id", "obligation_id", "continuation_request_identity_sha256",
    ))
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    assert isinstance(available := unit["original_available_at"], datetime)
    assert isinstance(deadline := unit["deadline_at"], datetime)
    worker = settlement._SETTLEMENT_WORKER
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
    sessions = create_platform_session_factory(app)
    queued = enqueue_settlement_job(PostgresJobStore(sessions), scope, obligation, identity)
    keys = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    assert (queued.original_available_at, queued.deadline_at) == (available, deadline)
    v6._assert_rejected(app, _OBSERVE, keys, "42501", "permission denied for function observe_settlement_deadline_v1")

    with confirmation.staged_system_engine(admin) as system:
        v6._assert_rejected(system, _OBSERVE, keys, "23514", _INVALID)
        with system.begin() as conn:
            v6._tenant(conn, keys)
            q77 = dict(conn.execute(confirmation._CONFIRM, unit).mappings().one())
        with admin.begin() as conn:
            event_hash = conn.execute(text("""
                SELECT event_sha256 FROM dayu_platform.shadow_settlement_obligation_events
                WHERE (tenant_id,obligation_id,event_kind)=(:tenant_id,:obligation_id,'ENQUEUE_CONFIRMED')
            """), keys).scalar_one()
            assert conn.execute(admission._JOB_STATE, keys).one() == ("ready", 0, ["job_created"], 0, 0, 0)
        binding = {
            "obligation_id": obligation, "job_run_id": queued.job_id,
            "request_receipt_sha256": q77["request_receipt_sha256"], "confirmation_event_sha256": event_hash,
            "original_available_at": available, "deadline_at": deadline,
        }
        source_before = _source_snapshot(admin, keys)
        job_before = recovery._job_snapshot(admin, tenant)
        early = _observe(admin, system, keys)
        assert isinstance(early_at := early.pop("observed_at"), datetime) and early_at < deadline
        assert early == {**binding, "deadline_reached": False, "queue_deadline_recorded": False}

        for wrong in (
            {"obligation_id": uuid4()}, {"job": uuid4()}, {"request_identity": "0" * 64},
        ):
            v6._assert_rejected(system, _OBSERVE, {**keys, **wrong}, "23514", _INVALID)
        v6._assert_rejected(
            system, _OBSERVE, {**keys, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
        )
        with admin.begin() as blocker:
            assert blocker.execute(_LOCK_JOB, keys).scalar_one() == queued.job_id
            v6._assert_rejected(system, _OBSERVE, keys, "40001", "SETTLEMENT_DEADLINE_RETRY")
        _assert_drift_rejected(admin, system, keys, _PARENT_DRIFT)
        _assert_drift_rejected(admin, system, keys, _CONFIRMATION_DRIFT)
        for statement in _VISIBILITY_DRIFTS:
            _assert_drift_rejected(admin, system, keys, text(statement), _VISIBILITY_REJECTED)
        _assert_drift_rejected(admin, system, keys, _NULL_RESTRICTIVE_CHECK, _VISIBILITY_REJECTED)
        for profile_drift in _pre_coinstall_policies():
            _assert_drift_rejected(admin, system, keys, profile_drift, _VISIBILITY_REJECTED)

        expired = _observe_across_locked_deadline(admin, system, keys, deadline)
        assert isinstance(expired_at := expired.pop("observed_at"), datetime) and expired_at >= deadline
        assert expired == {**binding, "deadline_reached": True, "queue_deadline_recorded": False}
        assert _source_snapshot(admin, keys) == source_before
        assert recovery._job_snapshot(admin, tenant) == job_before

        qualified = PostgresJobStore(sessions, settlement_only=True)
        assert qualified.claim(scope, worker) is None
        with admin.begin() as conn:
            assert conn.execute(admission._JOB_STATE, keys).one() == (
                "failed", 0, ["job_created", "job_deadline_exceeded"], 0, 0, 0,
            )
        job_finalized = recovery._job_snapshot(admin, tenant)
        finalized = _observe(admin, system, keys)
        assert isinstance(finalized_at := finalized.pop("observed_at"), datetime) and finalized_at >= expired_at
        assert finalized == {**binding, "deadline_reached": True, "queue_deadline_recorded": True}
        _assert_drift_rejected(admin, system, keys, _FAILURE_DRIFT)
        assert _source_snapshot(admin, keys) == source_before
        assert recovery._job_snapshot(admin, tenant) == job_finalized


def test_o15_deadline_rejects_an_already_settled_native_obligation(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原 worker 已确认结算后，截止观察拒绝已结义务并保留原账本。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    with admin.begin() as conn:
        install_settlement_deadline_fixture(conn)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=15))
    unit, claim_keys = execution._fill_buy(admin, app, monkeypatch)
    run_settlement = execution.execute_claimed_settlement

    def observe_claim_before_settlement(store: PostgresJobStore, scope: TenantScope, claim: JobClaim) -> JobAttemptReceipt:
        """在实际结算领取与原 handler 间观测已持久化 attempt。

        Args:
            store: 运行原 handler 的受限仓储。
            scope: 实际领取时的租户。
            claim: 已持久化的结算领取。

        Returns:
            原 handler 返回的回执。

        Raises:
            AssertionError: attempt 不可见或已领取义务未被观察器拒绝。
        """
        claimed_keys = {
            **unit, "tenant": unit["tenant_id"], "job": claim.job_id, "attempt": claim.attempt_id,
            "request_identity": unit["continuation_request_identity_sha256"],
        }
        before = _source_snapshot(admin, claimed_keys)
        with admin.begin() as conn:
            v6._tenant(conn, claimed_keys)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(text("""
                SELECT id FROM dayu_platform.job_attempts
                WHERE (tenant_id,job_run_id,id)=(:tenant_id,:job,:attempt)
            """), claimed_keys).scalar_one() == claim.attempt_id
        with confirmation.staged_system_engine(admin) as system:
            v6._assert_rejected(system, _OBSERVE, claimed_keys, "23514", _INVALID)
        assert _source_snapshot(admin, claimed_keys) == before
        return run_settlement(store, scope, claim)

    with monkeypatch.context() as patch:
        patch.setattr(execution, "execute_claimed_settlement", observe_claim_before_settlement)
        execution._settle_buy(admin, app, unit, claim_keys)
    tenant = unit["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        runtime._assert_committed_settlement(conn, unit)
        job = conn.execute(text("""
            SELECT continuation_job_run_id FROM dayu_platform.shadow_settlement_obligations
            WHERE (tenant_id,obligation_id,economic_state)=(:tenant_id,:obligation_id,'SETTLED')
        """), unit).scalar_one()
    assert isinstance(job, UUID)
    keys = {**unit, "tenant": tenant, "job": job, "request_identity": unit["continuation_request_identity_sha256"]}
    source_before = _source_snapshot(admin, keys)
    job_before = recovery._job_snapshot(admin, tenant)
    with confirmation.staged_system_engine(admin) as system:
        v6._assert_rejected(system, _OBSERVE, keys, "23514", _INVALID)
    assert _source_snapshot(admin, keys) == source_before
    assert recovery._job_snapshot(admin, tenant) == job_before
