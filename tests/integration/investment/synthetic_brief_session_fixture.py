"""通过隔离签发登录验收 Q60 确认的合成会话绑定。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import digest
from pathlib import Path
from queue import Queue
from secrets import token_bytes, token_urlsafe
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.postgres_published_briefs import (
    BriefDecisionAction,
    BriefKey,
    PostgresPublishedBriefs,
    PostgresSyntheticBriefSessionIssuer,
    PublishedBrief,
    PublishedBriefError,
    SyntheticBriefSessionEvidence,
)
from dayu.services.investment_brief_review import SyntheticBriefProviderTrust, SyntheticBriefReviewService, _verify_claim
from tests.integration.investment import test_b0_f0_predecessor_lineage as locks
from tests.integration.investment import test_b0_human_brief_eligible_pause as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.synthetic_brief_process_recovery import verify_decision_process_recovery

_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/synthetic-brief-session.sql"
_PIN = "8f1205ca5b6d94dbe26c92ce1f874f307a3ffa4b513013b1852b5dfe38c388ed"
_READ_SOURCE = _SOURCE.with_name("synthetic-brief-session-read.sql")
_READ_PIN = "b6ddd2a3360e35d211964c6f88d60750a7d6efa5a6efff801be68cd64a1a5e06"
_DECISION_SOURCE = _SOURCE.with_name("synthetic-brief-decisions.sql")
_DECISION_PIN = "5ca60289fd0da13fa9eb22318a418d2d817e07f0d7debdf05b3a6913581a6b28"
_ISSUER = "dayu_synthetic_brief_session_issuer"
_ISSUE = text("""
    SELECT s.* FROM dayu_shadow_execution.issue_synthetic_brief_session_v1(
        :tenant,:approval,:issuer,:audience,CAST(:subject AS char(64)),:session,:operation,:brief_id,
        :brief_version,CAST(:brief_sha256 AS char(64)),CAST(:claim_sha AS char(64)),:expires) s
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
    SELECT s.session_id,a.actor_id,a.operation_id,a.brief_sha256,x.token_id,proof.review_sha256,p.claim_sha256
    FROM dayu_shadow_execution.synthetic_brief_session_acks_v1 s
    JOIN dayu_shadow_execution.published_brief_acknowledgements_v1 a USING (tenant_id,actor_id,operation_id)
    JOIN dayu_shadow_execution.human_review_actions x USING (tenant_id,actor_id,operation_id)
    JOIN dayu_shadow_execution.synthetic_brief_sessions_v1 p USING (tenant_id,session_id,actor_id,operation_id)
    JOIN dayu_shadow_execution.synthetic_brief_subjects_v1 proof USING (tenant_id,approval_id,actor_id)
    WHERE s.tenant_id=:tenant AND s.session_id IN (:session,:signed_session)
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


def _lose_first_commit_response(engine: Engine, patch: pytest.MonkeyPatch) -> list[int]:
    """对一个引擎仅丢失首次成功提交的响应。

    Args:
        engine: 要验证的实际签发或应用引擎。
        patch: 只在当前操作内生效的补丁。
    Returns:
        实际提交所用后端的 PID 列表。
    Raises:
        AssertionError: 实际驱动类型失配。
    """
    commit = engine.dialect.do_commit
    backends: list[int] = []

    def lose_response(connection: PoolProxiedConnection) -> None:
        """完成真实提交，记录后端并丢失第一个响应。"""
        commit(connection)
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backends.append(driver.info.backend_pid)
        if len(backends) == 1:
            raise OSError("synthetic signed-provider response lost")

    patch.setattr(engine.dialect, "do_commit", lose_response)
    return backends


def _other_actor_bearer(admin: Engine, approved: Row) -> bytes:
    """为隔离用例建立同租户、同应用角色但不同主体的凭据。

    Args:
        admin: 合成库管理连接。
        approved: 原已授权应用主体的定位。
    Returns:
        仅供隔离测试传输的随机凭据。
    Raises:
        AssertionError: 无法复制对应的原合成角色授权。
    """
    bearer = token_urlsafe(32).encode()
    params = {**approved, "other": uuid4(), "other_token": uuid4(), "user_role": uuid4(),
              "token_digest": sha256(bearer).hexdigest()}
    with admin.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(text("""
            INSERT INTO dayu_platform.users (id,tenant_id,subject,display_name,status)
            VALUES (:other,:tenant,'synthetic-different-review-subject','Synthetic different reviewer','active')
        """), params)
        assert conn.execute(text("""
            INSERT INTO dayu_platform.user_roles (id,tenant_id,user_id,role_id)
            SELECT :user_role,tenant_id,:other,role_id FROM dayu_platform.user_roles
            WHERE (tenant_id,user_id)=(:tenant,:actor)
        """), params).rowcount == 1
        conn.execute(text("""
            INSERT INTO dayu_platform.api_tokens (id,tenant_id,user_id,name,token_hash,status,expires_at)
            VALUES (:other_token,:tenant,:other,'Synthetic different bearer',:token_digest,
                'active',clock_timestamp()+interval '10 minutes')
        """), params)
    return bearer


def _verify_decisions(
    app: Engine, issuer: Engine, trust: SyntheticBriefProviderTrust,
    target: PublishedBrief, bearer: bytes, claims: dict[str, JsonValue], monkeypatch: pytest.MonkeyPatch,
    *, alternate: PublishedBrief | None = None,
) -> dict[UUID, tuple[BriefDecisionAction, SyntheticBriefSessionEvidence]]:
    """验证三种签名动作从原应用授权落盘并支持只读核验。

    Args:
        app: 原应用连接。
        issuer: 独立合成签发连接。
        trust: 已授权合成提供者配置。
        target: 已发布同一 Q60。
        bearer: 原应用主体凭据。
        claims: 用于衍生每个合成动作的完整签名声明模板。
        monkeypatch: 对实际提交丢弃各自的回执。
        alternate: 同一主体有权读取的另一成本截面简报。
    Returns:
        按操作键索引的原人工动作与已持久化的会话证据。
    Raises:
        AssertionError: 动作、权限、回滚或重放与预期失配。
    """
    briefs = PostgresPublishedBriefs(app)
    signer = PostgresSyntheticBriefSessionIssuer(issuer)
    service = SyntheticBriefReviewService(trust, signer, briefs)
    prefix = b"dayu.synthetic-brief-provider.v1\0"
    decisions: dict[UUID, tuple[BriefDecisionAction, SyntheticBriefSessionEvidence]] = {}
    for decision in BriefDecisionAction:
        session, operation = uuid4(), uuid4()
        raw = canonical_json_bytes({**claims, "session": str(session), "operation": str(operation), "action": decision.value})
        signature = digest(trust.key, prefix + raw, "sha256")
        wrong = BriefDecisionAction.REJECT if decision is BriefDecisionAction.DEFER else BriefDecisionAction.DEFER
        with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_PROVIDER_DENIED"):
            service.record_decision(target, operation, bearer, wrong, raw, signature)
        with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_PROVIDER_DENIED"):
            service.acknowledge(target, operation, bearer, raw, signature)
        if alternate is not None:
            with pytest.raises(PublishedBriefError, match="^SYNTHETIC_BRIEF_PROVIDER_DENIED$"):
                service.record_decision(alternate, operation, bearer, decision, raw, signature)

        if decision is BriefDecisionAction.ACCEPT_SHADOW_RECOMMENDATION:
            signer.issue(_verify_claim(trust, raw, signature, target, operation, decision=decision))
            with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_DECISION_REQUIRED"):
                briefs.acknowledge(target, operation, bearer)
            with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_DECISION_REQUIRED"):
                briefs.acknowledge_session(target, operation, bearer, session)
            with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_DECISION_DENIED"):
                briefs.record_decision(target, operation, bearer, session, wrong)
            with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND"):
                briefs.read_session_evidence(target, operation, bearer)

        with monkeypatch.context() as patch:
            issuer_backends = _lose_first_commit_response(issuer, patch)
            app_backends = _lose_first_commit_response(app, patch)
            receipt = service.record_decision(target, operation, bearer, decision, raw, signature)
        assert len(set(issuer_backends)) == len(issuer_backends) == 2
        assert len(set(app_backends)) == len(app_backends) == 2
        assert receipt == service.record_decision(target, operation, bearer, decision, raw, signature)
        assert briefs.read_decision(target, operation, bearer) is decision
        retained = briefs.read_session_evidence(target, operation, bearer)
        assert (retained.receipt, retained.session_id, retained.claim_sha256) == (
            receipt, session, sha256(prefix + raw + signature).hexdigest(),
        )
        if alternate is not None:
            with pytest.raises(PublishedBriefError, match="^SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND$"):
                briefs.read_decision(alternate, operation, bearer)
            with pytest.raises(PublishedBriefError, match="^SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND$"):
                briefs.read_session_evidence(alternate, operation, bearer)
        decisions[operation] = (decision, retained)
    assert briefs.read(target.tenant_id, target.input_key, bearer) == target
    return decisions


def _verify_signed_provider(
    admin: Engine, app: Engine, issuer: Engine, approved: Row, monkeypatch: pytest.MonkeyPatch,
    *, successor: PublishedBrief | None,
) -> tuple[UUID, UUID, str]:
    """验证合成提供者声明经服务端验签并通过原应用入口恢复。

    Args:
        admin: 隔离合成库管理引擎。
        app: 原应用引擎。
        issuer: 实际独立签发登录。
        approved: 已审批映射和原精确 Q60。
        monkeypatch: 注入指定应用 COMMIT 的响应故障。
        successor: 可选的同一实验后继成本截面简报。
    Returns:
        已持久化的会话、操作和证据摘要。
    Raises:
        AssertionError: 验签、原生读取或确认结果失配。
    """
    tenant, approval_id, issuer_id, bearer = (approved[k] for k in ("tenant", "approval", "issuer", "bearer"))
    assert isinstance(tenant, UUID) and isinstance(approval_id, UUID) and isinstance(issuer_id, UUID)
    assert isinstance(bearer, bytes)
    input_id, version, source_sha = (approved[k] for k in ("brief_input_id", "brief_input_version", "brief_input_sha256"))
    assert isinstance(input_id, UUID) and isinstance(version, int) and isinstance(source_sha, str)
    briefs = PostgresPublishedBriefs(app)
    target = briefs.read(tenant, BriefKey(input_id, version, source_sha), bearer)
    key = token_bytes(32)
    trust = SyntheticBriefProviderTrust(issuer_id, approval_id, key)
    service = SyntheticBriefReviewService(trust, PostgresSyntheticBriefSessionIssuer(issuer), briefs)
    session_id, operation = uuid4(), uuid4()
    now_seconds = int(datetime.now(UTC).timestamp())
    assert isinstance(subject := approved["subject"], str)
    claims: dict[str, JsonValue] = {
        "issuer": str(issuer_id), "audience": "dayu-shadow-brief", "subject_sha256": subject,
        "tenant": str(tenant), "session": str(session_id), "operation": str(operation),
        "brief": str(target.brief_key.id), "brief_version": target.brief_key.version,
        "brief_sha256": target.brief_key.sha256, "action": "ACKNOWLEDGE",
        "issued_at": now_seconds, "expires_at": now_seconds + 120,
    }
    prefix = b"dayu.synthetic-brief-provider.v1\0"
    raw = canonical_json_bytes(claims)
    signature = digest(key, prefix + raw, "sha256")
    duplicate = raw[:-1] + b',"action":"ACKNOWLEDGE"}'
    invalid_claims = [raw + b" ", duplicate]
    for change in (
        {"issuer": str(uuid4())}, {"tenant": str(uuid4())}, {"audience": "another-audience"},
        {"operation": str(uuid4())}, {"brief_sha256": "0" * 64},
        {"expires_at": now_seconds}, {"issued_at": now_seconds + 30},
    ):
        invalid_claims.append(canonical_json_bytes({**claims, **change}))
    invalid_proofs = [(raw, bytes(len(signature)))]
    invalid_proofs.extend((value, digest(key, prefix + value, "sha256")) for value in invalid_claims)
    for bad_raw, bad_signature in invalid_proofs:
        with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_PROVIDER_DENIED"):
            service.acknowledge(target, operation, bearer, bad_raw, bad_signature)
    with monkeypatch.context() as patch:
        issuer_backends = _lose_first_commit_response(issuer, patch)
        app_backends = _lose_first_commit_response(app, patch)
        receipt = service.acknowledge(target, operation, bearer, raw, signature)
    assert len(issuer_backends) == 2 and issuer_backends[0] != issuer_backends[1]
    assert len(app_backends) == 2 and app_backends[0] != app_backends[1]
    assert receipt == service.acknowledge(target, operation, bearer, raw, signature)
    assert (receipt.operation_id, receipt.actor_id, receipt.brief_key) == (operation, approved["actor"], target.brief_key)
    changed = canonical_json_bytes({**claims, "issued_at": now_seconds - 1})
    with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_SESSION_CONFLICT"):
        service.acknowledge(target, operation, bearer, changed, digest(key, prefix + changed, "sha256"))
    claim_hash = sha256(prefix + raw + signature).hexdigest()
    history = briefs.read_session_evidence(target, operation, bearer)
    assert (history.receipt, history.session_id, history.approval_id, history.issuer_id,
            history.claim_sha256, history.review_sha256, history.revoked_at) == (
        receipt, session_id, approval_id, issuer_id, claim_hash, approved["review"], None,
    )
    assert isinstance(bare_operation := approved["bare_operation"], UUID)
    for locator in (uuid4(), bare_operation):
        with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND"):
            briefs.read_session_evidence(target, locator, bearer)
    wrong_brief = replace(target, brief_key=replace(target.brief_key, sha256="0" * 64))
    with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND"):
        briefs.read_session_evidence(wrong_brief, operation, bearer)
    with pytest.raises(PublishedBriefError, match="SHADOW_AUTHORIZATION_DENIED"):
        briefs.read_session_evidence(replace(target, tenant_id=uuid4()), operation, bearer)
    other_bearer = _other_actor_bearer(admin, approved)
    assert briefs.read(tenant, target.input_key, other_bearer) == target
    with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND"):
        briefs.read_session_evidence(target, operation, other_bearer)
    with issuer.begin() as conn:
        v6._tenant(conn, approved)
        revoked = conn.execute(_REVOKE, {**approved, "session": session_id}).scalar_one()
        assert isinstance(revoked, datetime)
    with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_SESSION_DENIED"):
        briefs.acknowledge_session(target, operation, bearer, session_id)
    assert briefs.read_session_evidence(target, operation, bearer) == replace(history, revoked_at=revoked)
    with pytest.raises(PublishedBriefError, match="SYNTHETIC_BRIEF_DECISION_NOT_FOUND"):
        briefs.read_decision(target, operation, bearer)
    previous = _verify_decisions(app, issuer, trust, target, bearer, claims, monkeypatch, alternate=successor)
    if successor is not None:
        assert successor.tenant_id == tenant and successor.input_key != target.input_key
        assert briefs.read(tenant, successor.input_key, bearer) == successor
        updated: dict[str, JsonValue] = {
            **claims, "brief": str(successor.brief_key.id), "brief_version": successor.brief_key.version,
            "brief_sha256": successor.brief_key.sha256,
        }
        _verify_decisions(app, issuer, trust, successor, bearer, updated, monkeypatch, alternate=target)
        assert isinstance(actor := approved["actor"], UUID)
        verify_decision_process_recovery(admin, app, issuer, trust, successor, bearer, updated, actor)
        app.dispose()
        for previous_operation, (decision, evidence) in previous.items():
            assert briefs.read_decision(target, previous_operation, bearer) is decision
            assert briefs.read_session_evidence(target, previous_operation, bearer) == evidence
    return session_id, operation, claim_hash


def verify_synthetic_session_ack(
    admin: Engine, app: Engine, published: Row, actor: Row, monkeypatch: pytest.MonkeyPatch,
    *, successor: PublishedBrief | None = None,
) -> None:
    """在同一个原生 Q60 上确认合成签发、真实响应丢失后的重放和拒绝语义。

    Args:
        admin: 隔离数据库管理连接。
        app: 原应用角色连接。
        published: 已真实提交的 Q60。
        actor: 预先完成原确认的合成主体。
        monkeypatch: 注入真实提交后的连接响应故障。
        successor: 同一实验已发布的下一成本截面。提供时验证双方签名与历史。
    Returns:
        无。
    Raises:
        AssertionError: 来源、权限、撤销或重放失配。
    """
    approved = {**published, **actor, "approval": uuid4(), "issuer": uuid4(), "session": uuid4(),
                "audience": "dayu-shadow-brief",
                "operation": uuid4(), "bare_operation": actor["operation"], "subject": sha256(b"synthetic identity subject").hexdigest(),
                "review": sha256(b"synthetic issuer reviewed mapping").hexdigest(),
                "claim_sha": sha256(b"synthetic direct issuer claim").hexdigest()}
    with admin.begin() as conn:
        v6._tenant(conn, approved)
        for path, pin in ((_SOURCE, _PIN), (_READ_SOURCE, _READ_PIN), (_DECISION_SOURCE, _DECISION_PIN)):
            conn.exec_driver_sql(codec._pinned(path, pin).decode(), execution_options=archive._NO_PARAMETERS)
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
                assert conn.execute(_READ, {**approved, "signed_session": approved["session"]}).all() == []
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
            signed_id, signed_operation, signed_hash = _verify_signed_provider(
                admin, app, issuer, approved, monkeypatch, successor=successor,
            )
    with admin.begin() as conn:
        v6._tenant(conn, approved)
        assert set(conn.execute(_READ, {**approved, "signed_session": signed_id}).all()) == {
            (approved["session"], approved["actor"], approved["operation"], published["brief_sha256"],
             approved["token"], approved["review"], approved["claim_sha"]),
            (signed_id, approved["actor"], signed_operation, published["brief_sha256"],
             approved["token"], approved["review"], signed_hash),
        }
        assert conn.execute(text("""
            SELECT count(*) FROM dayu_shadow_execution.synthetic_brief_decisions_v1 WHERE tenant_id=:tenant
        """), approved).scalar_one() == (2 * len(BriefDecisionAction) + 1 if successor is not None else len(BriefDecisionAction))
        assert conn.execute(text("""
            SELECT count(*) FROM dayu_shadow_execution.human_review_actions
            WHERE tenant_id=:tenant AND operation_id=:operation
        """), revoked).scalar_one() == 0
