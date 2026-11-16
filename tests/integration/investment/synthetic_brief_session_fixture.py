"""通过隔离签发登录验收 Q60 确认的合成会话绑定。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_f0_predecessor_lineage as locks
from tests.integration.investment import test_b0_human_brief_eligible_pause as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row

_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/synthetic-brief-session.sql"
_PIN = "fdfc7be2ef41f27cb66867ec4ed978b327d15cdc2b6aee478f1e9c79f3c8febd"
_ISSUER = "dayu_synthetic_brief_session_issuer"
_ISSUE = text("""
    SELECT s.* FROM dayu_shadow_execution.issue_synthetic_brief_session_v1(
        :tenant,:approval,:issuer,:audience,CAST(:subject AS char(64)),:session,:operation,:brief_id,
        :brief_version,CAST(:brief_sha256 AS char(64)),:expires) s
""")
_REVOKE = text("""
    SELECT dayu_shadow_execution.revoke_synthetic_brief_session_v1(
        :tenant,:approval,:issuer,:audience,CAST(:subject AS char(64)),:session)
""")
_ACK = text("""
    SELECT a.* FROM dayu_shadow_execution.record_synthetic_session_brief_ack_v1(
        :tenant,:session,:operation,:brief_id,:brief_version,CAST(:brief_sha256 AS char(64)),:bearer) a
""")
_APPROVE = text("""
    INSERT INTO dayu_shadow_execution.synthetic_brief_subjects_v1 (
        tenant_id,approval_id,issuer_id,issuer_login,issuer_login_oid,audience,subject_sha256,actor_id,review_sha256,
        valid_from,valid_until
    ) SELECT :tenant,:approval,:issuer,r.rolname,r.oid,:audience,:subject,:actor,:review,
        clock_timestamp(),:expires+interval '1 minute'
    FROM pg_roles r WHERE r.rolname=:issuer_login
""")
_READ = text("""
    SELECT s.session_id,a.actor_id,a.operation_id,a.brief_sha256,x.token_id,proof.review_sha256
    FROM dayu_shadow_execution.synthetic_brief_session_acks_v1 s
    JOIN dayu_shadow_execution.published_brief_acknowledgements_v1 a USING (tenant_id,actor_id,operation_id)
    JOIN dayu_shadow_execution.human_review_actions x USING (tenant_id,actor_id,operation_id)
    JOIN dayu_shadow_execution.synthetic_brief_sessions_v1 p USING (tenant_id,session_id,actor_id,operation_id)
    JOIN dayu_shadow_execution.synthetic_brief_subjects_v1 proof USING (tenant_id,approval_id,actor_id)
    WHERE s.tenant_id=:tenant
""")


def _issue(engine: Engine, intent: Row) -> Row:
    """提交合成发行方见证并返回数据库记录。

    Args:
        engine: 合成签发登录。
        intent: 独立审批、主体与动作的原键。
    Returns:
        有效期与完整 Q60 绑定。
    Raises:
        DBAPIError: 签发来源或目标未获授权。
    """
    with engine.begin() as conn:
        v6._tenant(conn, intent)
        return dict(conn.execute(_ISSUE, intent).mappings().one())


def _revoke_while_ack_waits(admin: Engine, issuer: Engine, app: Engine, intent: Row) -> None:
    """持有实际会话锁完成撤销，确认等待中的应用读取最新状态。

    Args:
        admin: 只读观察连接的管理引擎。
        issuer: 已审核的合成签发登录。
        app: 使用原应用角色的引擎。
        intent: 已签发但尚未消费的动作。
    Returns:
        无。
    Raises:
        AssertionError: 未发生真实锁等待或等待后发出了确认。
    """
    waiting: Queue[int] = Queue()

    def attempt() -> None:
        """从独立应用连接尝试确认，并报告用来核对锁等待的后端。"""
        with app.begin() as conn:
            v6._tenant(conn, intent)
            backend = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(backend, int)
            waiting.put(backend)
            conn.execute(_ACK, intent).one()

    with ThreadPoolExecutor(max_workers=1) as threads, issuer.connect() as revoker, admin.connect() as observer:
        with revoker.begin():
            v6._tenant(revoker, intent)
            blocker = revoker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(blocker, int)
            first = revoker.execute(_REVOKE, intent).scalar_one()
            assert isinstance(first, datetime) and revoker.execute(_REVOKE, intent).scalar_one() == first
            trial = threads.submit(attempt)
            locks._await_f0_lock_wait(observer, waiting.get(timeout=5), blocker)
        with pytest.raises(DBAPIError) as denied:
            trial.result(timeout=5)
        runtime._assert_rejection(denied.value, "42501", "SYNTHETIC_BRIEF_SESSION_DENIED")


def verify_synthetic_session_ack(
    admin: Engine, app: Engine, published: Row, actor: Row, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在同一个原生 Q60 上确认合成签发、真实响应丢失后的重放和拒绝语义。

    Args:
        admin: 隔离数据库管理连接。
        app: 原应用角色连接。
        published: 已真实提交的 Q60。
        actor: 预先完成原确认的合成主体。
        monkeypatch: 注入真实提交后的连接响应故障。
    Returns:
        无。
    Raises:
        AssertionError: 来源、权限、撤销或重放失配。
    """
    approved = {**published, **actor, "approval": uuid4(), "issuer": uuid4(), "session": uuid4(),
                "audience": "dayu-shadow-brief",
                "operation": uuid4(), "subject": sha256(b"synthetic identity subject").hexdigest(),
                "review": sha256(b"synthetic issuer reviewed mapping").hexdigest()}
    with admin.begin() as conn:
        v6._tenant(conn, approved)
        conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
    approved["expires"] = stamp + timedelta(minutes=5)

    v6._assert_rejected(app, _ISSUE, approved, "42501", "permission denied for function issue_synthetic_brief_session_v1")
    v6._assert_rejected(app, _ACK, approved, "42501", "SYNTHETIC_BRIEF_SESSION_DENIED")
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_ROLE", _ISSUER)
        with gate._reviewer(admin) as issuer, gate._reviewer(admin) as other:
            with issuer.begin() as conn:
                login = conn.exec_driver_sql("SELECT session_user").scalar_one()
                assert isinstance(login, str)
            with admin.begin() as conn:
                assert conn.execute(_APPROVE, {**approved, "issuer_login": login}).rowcount == 1
            v6._assert_rejected(other, _ISSUE, approved, "42501", "SYNTHETIC_BRIEF_ISSUER_DENIED")
            for change in ({"subject": "a" * 64}, {"issuer": uuid4()}, {"audience": "another-audience"}):
                v6._assert_rejected(issuer, _ISSUE, {**approved, **change}, "42501", "SYNTHETIC_BRIEF_ISSUER_DENIED")
            v6._assert_rejected(issuer, _ISSUE, {**approved, "brief_sha256": "f" * 64}, "23514", "SYNTHETIC_BRIEF_SESSION_INVALID")

            issued = _issue(issuer, approved)
            assert issued == _issue(issuer, approved)
            assert (issued["actor_id"], issued["brief_sha256"]) == (actor["actor"], published["brief_sha256"])
            for change in ({"operation": uuid4()}, {"session": uuid4()}, {"brief_sha256": "a" * 64}):
                v6._assert_rejected(app, _ACK, {**approved, **change}, "42501", "SYNTHETIC_BRIEF_SESSION_DENIED")
            v6._assert_rejected(app, _ACK, {**approved, "tenant": uuid4()}, "42501", "SHADOW_AUTHORIZATION_DENIED")
            with app.begin() as conn:
                v6._tenant(conn, approved)
                with conn.begin_nested() as trial:
                    assert conn.execute(_ACK, approved).one().operation_id == approved["operation"]
                    trial.rollback()
            with admin.begin() as conn:
                v6._tenant(conn, approved)
                assert conn.execute(_READ, approved).all() == []
            ack = publication._commit_replay(app, _ACK, approved, monkeypatch)
            assert (ack["actor_id"], ack["operation_id"], ack["brief_sha256"]) == (
                approved["actor"], approved["operation"], published["brief_sha256"],
            )

            existing = {**approved, "session": uuid4(), "operation": actor["operation"]}
            _issue(issuer, existing)
            v6._assert_rejected(app, _ACK, existing, "23505", "SYNTHETIC_BRIEF_SESSION_CONFLICT")

            revoked = {**approved, "session": uuid4(), "operation": uuid4()}
            _issue(issuer, revoked)
            v6._assert_rejected(other, _REVOKE, revoked, "42501", "SYNTHETIC_BRIEF_ISSUER_DENIED")
            _revoke_while_ack_waits(admin, issuer, app, revoked)
    with admin.begin() as conn:
        v6._tenant(conn, approved)
        assert conn.execute(_READ, approved).all() == [
            (approved["session"], approved["actor"], approved["operation"], published["brief_sha256"],
             approved["token"], approved["review"]),
        ]
        assert conn.execute(text("""
            SELECT count(*) FROM dayu_shadow_execution.human_review_actions
            WHERE tenant_id=:tenant AND operation_id=:operation
        """), revoked).scalar_one() == 0
