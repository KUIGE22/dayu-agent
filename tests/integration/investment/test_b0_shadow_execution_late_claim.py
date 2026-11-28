"""用原六键执行入口验证私有五键 claim 在 Q15 等待后的复核。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from queue import Queue
from time import monotonic, sleep

import pytest
from psycopg import Error as PsycopgError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as inputs
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = inputs._PLAN / "shadow-execution-late-claim.sql"
_SHA = "8eafe607e420617552c5ac29aa2b8c4105758af837cce7b5043e71474b86686d"
_LATE = "dayu_shadow_execution._recheck_locked_execution_claim_v1"
_PRODUCER = "dayu_shadow_execution._produce_proposal_effects_v1"
_FIVE = "(uuid,uuid,uuid,uuid,bigint)"
_ARGS = ":tenant,:request,:job,:attempt,CAST(:fence AS bigint)"
_DIRECT = text(f"SELECT {_LATE}({_ARGS})")
_MARKER = "SYNTHETIC_LATE_CLAIM_PASSED"
_INSTALL_PRODUCER = f"""
CREATE FUNCTION {_PRODUCER}{_FIVE} RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $$
DECLARE
    admitted dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
BEGIN
    PERFORM p.portfolio_id
    FROM dayu_platform.shadow_portfolios p
    JOIN dayu_platform.trade_proposals q USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256
    )
    JOIN dayu_shadow_execution.shadow_execution_requests r USING (tenant_id,proposal_id,proposal_version,proposal_sha256)
    WHERE (r.tenant_id,r.request_id,r.job_run_id)=($1,$2,$3)
    FOR UPDATE OF p;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_Q15_MISSING';
    END IF;
    admitted:={_LATE}($1,$2,$3,$4,$5);
    IF (admitted.tenant_id,admitted.request_id,admitted.job_run_id) IS DISTINCT FROM ($1,$2,$3) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_LATE_CLAIM_WRONG_REQUEST';
    END IF;
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='{_MARKER}';
END
$$;
ALTER FUNCTION {_PRODUCER}{_FIVE} OWNER TO {v6._OWNER};
REVOKE ALL ON FUNCTION {_PRODUCER}{_FIVE} FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
"""
_LOCK_Q15 = text("""
    SELECT p.portfolio_id FROM dayu_platform.shadow_portfolios p
    JOIN dayu_platform.trade_proposals q USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256
    )
    WHERE (q.tenant_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
        = (:tenant,:proposal,:proposal_version,:proposal_sha)
    FOR UPDATE OF p
""")
_BLOCKING = text("SELECT :locker = ANY(pg_catalog.pg_blocking_pids(:waiting))")
_EXPIRED = text("SELECT pg_catalog.clock_timestamp()>=CAST(:expiry AS timestamptz)")


def _install(admin: Engine) -> None:
    """按冻结顺序装入原 preflight、候选五键复核和测试标记生产者。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
    Returns:
        无。
    Raises:
        AssertionError: 原函数正文、ACL 或候选摘要失配。
        DBAPIError: 安装失败。
    """
    preflight._install(admin)
    with admin.begin() as conn:
        original = conn.execute(text("""
            SELECT pg_catalog.pg_get_functiondef(
                'dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure)
        """)).scalar_one()
        conn.exec_driver_sql(codec._pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(text("""
            SELECT pg_catalog.pg_get_functiondef(
                'dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure)
        """)).scalar_one() == original
        assert conn.execute(text("""
            SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile,p.proretset,
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
            FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"signature": f"{_LATE}{_FIVE}"}).one() == (v6._OWNER, False, "v", False, [])
        conn.exec_driver_sql(_INSTALL_PRODUCER, execution_options=archive._NO_PARAMETERS)


def _shorten_claim(admin: Engine, params: Row) -> datetime:
    """在实际 execute 开始前设置短租约，保留原 Job/attempt 身份与时间约束。

    Args:
        admin: 隔离数据库管理引擎。
        params: 原领取绑定值。
    Returns:
        PostgreSQL 确定的实际过期时间。
    Raises:
        AssertionError: 原领取行或时间类型不符。
        DBAPIError: 数据库拒绝测试专用的时间变更。
    """
    with admin.begin() as conn:
        expiry = conn.execute(text("""
            UPDATE dayu_platform.job_attempts
            SET lease_expires_at=pg_catalog.clock_timestamp()+interval '3 seconds'
            WHERE (tenant_id,job_run_id,id,fence)=(:tenant,:job,:attempt,:fence)
              AND state='leased'
            RETURNING lease_expires_at
        """), params).scalar_one()
        assert isinstance(expiry, datetime)
        return expiry


def _wait_for_expiry(admin: Engine, expiry: datetime) -> None:
    """以另一个真实 PostgreSQL 时钟确认租约过期。

    Args:
        admin: 隔离数据库管理引擎。
        expiry: 原 attempt 持久截止时间。
    Returns:
        无。
    Raises:
        AssertionError: 在有界时间内未观察到数据库时钟越过截止时间。
        DBAPIError: 数据库时钟读取失败。
    """
    deadline = monotonic() + v6._LOCK_WAIT_SECONDS
    with admin.connect() as conn:
        while conn.execute(_EXPIRED, {"expiry": expiry}).scalar_one() is not True:
            assert monotonic() < deadline
            sleep(0.02)


@pytest.mark.parametrize("revoke", (True, False), ids=("actor-revoked", "lease-expired"))
def test_original_execute_rechecks_five_key_claim_after_real_q15_wait(
    shadow_v6_candidate_pg: tuple[Engine, Engine], revoke: bool,
) -> None:
    """通过真实 app Job 领取核对晚期撤权和过期边界，禁止伪造成功。

    Args:
        shadow_v6_candidate_pg: 原 v6 隔离管理和应用引擎。
        revoke: 等待时撤权，否则等同一真实租约过期。
    Returns:
        无。
    Raises:
        AssertionError: 原授权、等待状态或业务快照失配。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    params, permission = inputs._issued_claim(admin, app, 1000)
    try:
        v6._assert_rejected(app, _DIRECT, params, "42501",
                            "permission denied for function _recheck_locked_execution_claim_v1")
        token = str(params["lease_token"])
        wrong = ("1" if token.startswith("0") else "0") + token[1:]
        v6._assert_rejected(app, v6._EXECUTE, {**params, "lease_token": wrong}, "55000", "SHADOW_CLAIM_LOST")
        v6._assert_rejected(app, v6._EXECUTE, params, "55000", _MARKER)

        expiry = None if revoke else _shorten_claim(admin, params)
        before = v6._snapshot(admin)
        backends: Queue[int] = Queue()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with admin.begin() as locker, admin.connect() as observer:
                assert locker.execute(_LOCK_Q15, params).scalar_one() is not None
                locker_pid = locker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                result = pool.submit(inputs._funding_waiter, app, v6._EXECUTE, params, backends)
                pids = {"locker": locker_pid, "waiting": backends.get(timeout=v6._LOCK_WAIT_SECONDS)}
                deadline = monotonic() + v6._LOCK_WAIT_SECONDS
                while observer.execute(_BLOCKING, pids).scalar_one() is not True:
                    assert not result.done() and monotonic() < deadline, "execute 未等待实际 Q15 行锁"
                    sleep(0.02)
                if expiry is None:
                    v6._revoke_permission(admin, permission)
                else:
                    assert observer.execute(_EXPIRED, {"expiry": expiry}).scalar_one() is False
                    _wait_for_expiry(admin, expiry)
                assert observer.execute(_BLOCKING, pids).scalar_one() is True
            with pytest.raises(DBAPIError) as rejected:
                result.result(timeout=v6._LOCK_WAIT_SECONDS)
            expected = ("42501", "SHADOW_AUTHORIZATION_DENIED") if revoke else ("55000", "SHADOW_CLAIM_LOST")
            runtime._assert_rejection(rejected.value, *expected)
            cause = rejected.value.orig
            assert isinstance(cause, PsycopgError)
            assert "_recheck_locked_execution_claim_v1" in (cause.diag.context or "")
        assert v6._snapshot(admin) == before
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION {_PRODUCER}{_FIVE} RESTRICT")
