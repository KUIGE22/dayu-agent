"""M3 正式端到端：真实 TLS/签名、独立 verifier/app、全量原证据不变量和跨进程只读核验。"""

from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_urlsafe
import subprocess
import sys
from time import sleep
from uuid import uuid4
from uuid import UUID

import pytest
from psycopg import Connection as PgConnection, Error as PgError, sql
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.human_session import HumanDecisionAction, HumanDecisionTargetV1, VerifiedHumanSessionV1
from dayu.investment.domain.human_session import human_decision_challenge_sha256_v1
from dayu.investment.domain.human_decision import HumanDecisionReceiptV1
from dayu.investment.storage import postgres_human_sessions as repository_module
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError, HumanSubjectMappingV1
from dayu.investment.storage.postgres_human_sessions import PostgresHumanSessionVerifierRepository, PostgresHumanSubjectMappingRepository
from dayu.investment.storage.human_session_runtime import HumanSessionRuntimeAdmissionError
from dayu.services._human_decision_preparation import PreparedHumanDecisionRuntime
from dayu.services.human_session_authority import HumanSessionAuthorityError
from dayu.services.oidc_human_session_authority import oidc_subject_binding_v1
from dayu.services.startup_preparation import prepare_human_decision_runtime
from tests.integration.investment.m3_trusted_human_session_fixture import M3Fixture, m3_fixture as m3_fixture
from tests.integration.investment.m3_state_invariants import (
    _ALLOWED_WRITES, _EXCLUDED_SCHEMAS, assert_original_state_unchanged, install_original_write_guard, snapshot_original_state,
)
from tests.integration.investment.m3_test_oidc_provider import TestOidcProvider as LocalIdp, test_oidc_provider as local_idp
from tests.integration.investment.m3_readback_process import _encode as encode_readback_scalar

pytestmark = pytest.mark.integration
E2E = tuple[M3Fixture, LocalIdp, PreparedHumanDecisionRuntime]
_DECISION_STATE_TABLES = (
    "dayu_human_session_v1.subject_mappings", "dayu_human_session_v1.mapping_revocations",
    "dayu_human_session_v1.sessions", "dayu_human_session_v1.session_revocations", "dayu_human_session_v1.decisions",
    "dayu_shadow_execution.human_review_actions", "dayu_shadow_execution.published_brief_acknowledgements_v1",
)


def _decision_state(admin: Engine) -> dict[str, tuple[bytes, ...]]:
    """参数为管理引擎；返回五张 M3 及两张原动作表的全行 wire 字节；错型抛断言，不改数据。"""
    result: dict[str, tuple[bytes, ...]] = {}
    with admin.connect() as connection:
        for name in _DECISION_STATE_TABLES:
            rows = connection.exec_driver_sql(f"SELECT pg_catalog.record_send(stored) FROM {name} AS stored").scalars().all()
            assert all(type(row) is bytes for row in rows)
            result[name] = tuple(sorted(rows))
    return result


def _wrong_target(target: HumanDecisionTargetV1, field: str) -> HumanDecisionTargetV1:
    """参数为真实目标与漂移字段；返回合法值类型但不存在的完整目标；未知字段抛断言。"""
    if field == "brief":
        return replace(target, brief_id=uuid4())
    if field == "brief_version":
        return replace(target, brief_version=target.brief_version + 1)
    if field == "brief_hash":
        return replace(target, brief_sha256=sha256(b"drifted published brief").hexdigest())
    if field == "input":
        return replace(target, brief_input_id=uuid4())
    if field == "input_version":
        return replace(target, brief_input_version=target.brief_input_version + 1)
    assert field == "input_hash"
    return replace(target, brief_input_sha256=sha256(b"drifted original brief input").hexdigest())


def _assert_sealed_chain(fixture: M3Fixture) -> None:
    """参数为原已发布目标；显式串接同一 Q53/Q68/Q69/Q60 并断言原封存闭包；失配抛断言。"""
    target = fixture.target
    with fixture.admin.begin() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert connection.execute(text("""SELECT q.snapshot_state='SEALED' AND q.row_version=2
            AND i.state='SEALED' AND i.row_version=1 AND b.review_status='REVIEW_REQUIRED'
            AND NOT(b.executable OR b.live_activation_allowed OR b.writes_broker)
            AND octet_length(b.brief_bytes)>0
            AND EXISTS(SELECT FROM dayu_platform.human_decision_brief_precedence_traces t
              WHERE(t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256)
                =(i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
                AND t.matched AND t.precedence_ordinal=b.matched_precedence_ordinal
                AND t.trace_sha256=b.matched_trace_sha256)
            FROM dayu_platform.human_decision_briefs b
            JOIN dayu_platform.human_decision_brief_inputs i USING(tenant_id,brief_input_id,brief_input_version,brief_input_sha256)
            JOIN dayu_platform.common_outcome_snapshots q
              ON(q.tenant_id,q.outcome_snapshot_id,q.outcome_snapshot_version,q.outcome_snapshot_sha256)
                =(i.tenant_id,i.outcome_snapshot_id,i.outcome_snapshot_version,i.outcome_snapshot_sha256)
            WHERE(b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,b.brief_id,b.brief_version,b.brief_sha256)
              =(:tenant,:input,:input_version,:input_hash,:brief,:brief_version,:brief_hash)"""),
            {"tenant": target.tenant_id, "input": target.brief_input_id, "input_version": target.brief_input_version,
             "input_hash": target.brief_input_sha256, "brief": target.brief_id, "brief_version": target.brief_version,
             "brief_hash": target.brief_sha256}).scalar_one() is True


@pytest.fixture(scope="module")
def e2e(m3_fixture: M3Fixture, tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest) -> Iterator[E2E]:
    """参数为真实封存 Q53/Q68/Q69/Q60 与私有目录；产出正式装配的真人 Service；失败传播异常。"""
    directory = tmp_path_factory.mktemp("m3-real-tls") / "idp"
    with local_idp(directory) as (provider, ca), pytest.MonkeyPatch.context() as patch:
        patch.setenv("SSL_CERT_FILE", str(ca))
        patch.setenv("NO_PROXY", "localhost,127.0.0.1")
        environment = provider.environment(m3_fixture.app.url.render_as_string(hide_password=False),
                                           m3_fixture.verifier.url.render_as_string(hide_password=False))
        try:
            runtime = prepare_human_decision_runtime(environment)
        except RuntimeError as failure:
            cause: BaseException | None = failure
            diagnosis: list[str] = []
            while cause is not None:
                if isinstance(cause, HumanSessionRuntimeAdmissionError):
                    diagnosis.append(str(cause))
                elif isinstance(cause, DBAPIError) and isinstance(cause.orig, PgError):
                    diagnosis.append(f"{cause.orig.sqlstate}:{cause.orig.diag.message_primary}")
                else:
                    diagnosis.append(type(cause).__name__)
                cause = cause.__context__
            raise AssertionError("M3 startup rejected: " + " / ".join(diagnosis)) from None
        try:
            _assert_sealed_chain(m3_fixture)
            install_original_write_guard(m3_fixture.admin)
            initial = snapshot_original_state(m3_fixture.admin)
            yield m3_fixture, provider, runtime
            final = snapshot_original_state(m3_fixture.admin)
            assert_original_state_unchanged(initial, final)
            if request.session.testsfailed:
                print("M3-S5 NOT ACCEPTED: test failure; original-state invariants are not suite acceptance")
                return
            artifact = Path("workspace/tmp") / f"m3-s5-invariants-{uuid4().hex}.json"
            report = {
                "accepted": True,
                "allowed_original_action_tables": sorted(_ALLOWED_WRITES), "excluded_new_schemas": _EXCLUDED_SCHEMAS,
                "original_tables": {name: {"rows": len(rows), "before_sha256": sha256(b"".join(rows)).hexdigest(),
                                             "after_sha256": sha256(b"".join(final.tables[name])).hexdigest()}
                                    for name, rows in initial.tables.items()},
                "original_writers_before": {name: sha256(body).hexdigest() for name, body in initial.writers.items()},
                "original_writers_after": {name: sha256(body).hexdigest() for name, body in final.writers.items()},
                "original_sequences_before": dict(initial.sequences), "original_sequences_after": dict(final.sequences),
                "evidence_before": dict(initial.evidence_sha256), "evidence_after": dict(final.evidence_sha256),
                "evidence_dependency_groups": dict(initial.evidence_groups),
                "broker_funds_order_inventory": initial.trading_tables, "forbidden_write_attempts": final.forbidden_write_attempts,
            }
            artifact.write_text(json.dumps(report, indent=2, sort_keys=True))
            print(f"M3-S5 INVARIANTS PASS: tables={len(final.tables)} writers={len(final.writers)} "
                  f"evidence={len(final.evidence_sha256)} forbidden_writes=0 artifact={artifact}")
        finally:
            runtime.close()
            runtime.close()


@pytest.fixture(autouse=True)
def original_invariants(e2e: E2E) -> Iterator[None]:
    """参数为端到端场景；每个用例逐表逐字节比对并要求禁止写尝试为零；任何差异抛断言。"""
    fixture, _, _ = e2e
    before = snapshot_original_state(fixture.admin)
    yield
    assert_original_state_unchanged(before, snapshot_original_state(fixture.admin))


def _prepare(e2e: E2E, action: HumanDecisionAction = HumanDecisionAction.REJECT) -> VerifiedHumanSessionV1:
    """参数为场景与动作；经 owner 预置、真实 TLS/RSA 验证和独立 verifier 登记返回原事实；失败传播异常。"""
    fixture, provider, runtime = e2e
    challenge = runtime.service.challenge(replace(fixture.target, operation_id=uuid4()), action)
    subject = f"isolated-owner-{uuid4().hex}"
    mapping = HumanSubjectMappingV1(challenge.target.tenant_id, uuid4(), provider.authority,
                                    oidc_subject_binding_v1(provider.issuer, subject), fixture.actor_id, sha256(b"owner e2e approval").digest())
    PostgresHumanSubjectMappingRepository(fixture.admin).provision(mapping)
    token = provider.sign(challenge, subject)
    try:
        return runtime.service.verify(token, challenge)
    except HumanSessionRepositoryError as error:
        cause = error.__context__
        if isinstance(cause, DBAPIError) and isinstance(cause.orig, PgError):
            observed = None
            if isinstance(cause.params, dict) and type(cause.params.get("verified")) is datetime:
                with fixture.admin.connect() as diagnosis:
                    observed = diagnosis.execute(text("SELECT clock_timestamp()-:verified"), {"verified": cause.params["verified"]}).scalar_one()
            raise AssertionError(f"M3 e2e registration rejected: {cause.orig.sqlstate}: {cause.orig.diag.message_primary}; "
                                 f"{cause.orig.diag.context}; database-minus-verifier={observed}") from None
        raise


def _assert_read_only_process(fixture: M3Fixture, recorded: HumanDecisionReceiptV1) -> None:
    """参数为原回执和隔离 app；独立进程以强制只读连接核验全部原字段，无返回；差异抛断言。"""
    challenge, target = recorded.challenge, recorded.challenge.target
    handoff = {
        "application_dsn": fixture.app.url.render_as_string(hide_password=False), "bearer": b64encode(fixture.bearer).decode(),
        "tenant": str(target.tenant_id), "input": str(target.brief_input_id), "input_version": target.brief_input_version,
        "input_hash": target.brief_input_sha256, "brief": str(target.brief_id), "brief_version": target.brief_version,
        "brief_hash": target.brief_sha256, "operation": str(target.operation_id), "action": challenge.action.value,
        "challenge": str(challenge.challenge_id), "issued": challenge.issued_at.isoformat(), "expires": challenge.expires_at.isoformat(),
    }
    result = subprocess.run([sys.executable, "-m", "tests.integration.investment.m3_readback_process"],
                            input=json.dumps(handoff), capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, "Cross-process read-only verification failed"
    readback = json.loads(result.stdout)
    assert readback["read_only"] is True
    expected = asdict(recorded)
    expected.pop("challenge")
    expected["action"] = challenge.action.value
    expected["challenge_sha256"] = human_decision_challenge_sha256_v1(challenge).hex()
    assert readback["evidence"] == json.loads(json.dumps(expected, default=encode_readback_scalar))


@pytest.mark.parametrize("action", list(HumanDecisionAction))
def test_three_actions_exact_replay_cross_process_and_original_bytes(e2e: E2E, action: HumanDecisionAction) -> None:
    """参数为真实场景与三动作；验证原 Service、同键重放、跨进程只读和全部原表/writer/证据不变；失配抛断言。"""
    fixture, provider, runtime = e2e
    before = snapshot_original_state(fixture.admin)
    verified = _prepare(e2e, action)
    recorded = runtime.service.record(verified, fixture.bearer)
    assert runtime.service.record(verified, fixture.bearer) == recorded
    assert recorded.actor_id == fixture.actor_id and recorded.challenge.action is action
    _assert_read_only_process(fixture, recorded)
    assert provider.requests[-2:] == [("GET", "/jwks"), ("POST", "/assertion-status")]
    after = snapshot_original_state(fixture.admin)
    assert before.tables == after.tables
    assert before.writers == after.writers
    assert before.evidence_sha256 == after.evidence_sha256
    assert before.forbidden_write_attempts == after.forbidden_write_attempts == 0
    assert_original_state_unchanged(before, after)


@pytest.mark.parametrize("stage", ["register", "record"])
@pytest.mark.parametrize("field", ["brief", "brief_version", "brief_hash", "input", "input_version", "input_hash"])
def test_exact_target_missing_or_digest_drift_rejected_before_all_writes(e2e: E2E, stage: str, field: str) -> None:
    """参数为真实场景及入口/双tuple漂移；稳定拒绝且七表逐字节不变，失配抛断言，不靠FK证明。"""
    fixture, provider, runtime = e2e
    if stage == "record":
        original = _prepare(e2e)
        wrong = replace(original, challenge=replace(original.challenge, target=_wrong_target(original.challenge.target, field)))
        before = _decision_state(fixture.admin)
        with pytest.raises(HumanSessionRepositoryError) as refused:
            runtime.service.record(wrong, fixture.bearer)
    else:
        subject = f"target-check-owner-{uuid4().hex}"
        target = replace(fixture.target, operation_id=uuid4())
        PostgresHumanSubjectMappingRepository(fixture.admin).provision(HumanSubjectMappingV1(
            target.tenant_id, uuid4(), provider.authority, oidc_subject_binding_v1(provider.issuer, subject),
            fixture.actor_id, sha256(b"target-check owner approval").digest(),
        ))
        challenge = runtime.service.challenge(_wrong_target(target, field), HumanDecisionAction.REJECT)
        token = provider.sign(challenge, subject)
        before = _decision_state(fixture.admin)
        with pytest.raises(HumanSessionRepositoryError) as refused:
            runtime.service.verify(token, challenge)
    failure = refused.value.__context__
    assert isinstance(failure, DBAPIError) and isinstance(failure.orig, PgError)
    assert failure.orig.diag.message_primary == "M3_BRIEF_TARGET_MISMATCH"
    assert _decision_state(fixture.admin) == before


def test_q60_installed_later_allows_real_decision_without_m3_reinstall(e2e: E2E) -> None:
    """参数为先 M3 后原生 Q60 的场景；真实签名记录成功且可跨进程核验，安装函数身份由夹具前后核对；失配抛断言。"""
    fixture, _, runtime = e2e
    verified = _prepare(e2e)
    recorded = runtime.service.record(verified, fixture.bearer)
    _assert_read_only_process(fixture, recorded)
    with fixture.admin.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0008_candidate_intake"
        assert connection.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalar_one() == "0009_human_sessions"


@pytest.mark.parametrize("retry", ["same-assertion", "new-challenge", "expired-session"])
def test_reverify_pending_operation_remains_recordable(e2e: E2E, retry: str) -> None:
    """参数为重验路径；返回无，断言原断言幂等、新挑战替代及过期恢复均可提交；失配抛断言。"""
    fixture, provider, runtime = e2e
    subject = f"pending-owner-{uuid4().hex}"
    target = replace(fixture.target, operation_id=uuid4())
    PostgresHumanSubjectMappingRepository(fixture.admin).provision(HumanSubjectMappingV1(
        target.tenant_id, uuid4(), provider.authority, oidc_subject_binding_v1(provider.issuer, subject),
        fixture.actor_id, sha256(b"pending owner approval").digest(),
    ))
    challenge = runtime.service.challenge(target, HumanDecisionAction.REJECT)
    if retry == "expired-session":
        challenge = replace(challenge, expires_at=challenge.issued_at + timedelta(seconds=2))
    token = provider.sign(challenge, subject)
    first = runtime.service.verify(token, challenge)
    if retry == "same-assertion":
        second = runtime.service.verify(token, challenge)
        assert second == first
    else:
        if retry == "expired-session":
            sleep(max(0, (first.expires_at - datetime.now(UTC)).total_seconds()) + 0.1)
        challenge = runtime.service.challenge(target, HumanDecisionAction.REJECT)
        second = runtime.service.verify(provider.sign(challenge, subject), challenge)
        assert second.session_id != first.session_id
        with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
            runtime.service.record(first, fixture.bearer)
        with fixture.admin.connect() as connection:
            assert connection.execute(text("SELECT supersedes_session_id FROM dayu_human_session_v1.sessions "
                                           "WHERE tenant_id=:tenant AND session_id=:session"),
                                      {"tenant": target.tenant_id, "session": second.session_id}).scalar_one() == first.session_id
    recorded = runtime.service.record(second, fixture.bearer)
    assert runtime.service.record(second, fixture.bearer) == recorded
    _assert_read_only_process(fixture, recorded)


def test_new_process_recovers_and_records_persisted_fact_without_reverification(e2e: E2E) -> None:
    """参数为真实场景；返回无，断言新进程无内存见证仍可提交原持久事实，再跨进程只读核验；失配抛断言。"""
    fixture, provider, runtime = e2e
    verified = _prepare(e2e)
    challenge, target = verified.challenge, verified.challenge.target
    requests = list(provider.requests)
    handoff = {
        "environment": provider.environment(fixture.app.url.render_as_string(hide_password=False),
                                             fixture.verifier.url.render_as_string(hide_password=False)),
        "bearer": b64encode(fixture.bearer).decode(), "tenant": str(target.tenant_id), "input": str(target.brief_input_id),
        "input_version": target.brief_input_version, "input_hash": target.brief_input_sha256, "brief": str(target.brief_id),
        "brief_version": target.brief_version, "brief_hash": target.brief_sha256, "operation": str(target.operation_id),
        "action": challenge.action.value, "challenge": str(challenge.challenge_id), "issued": challenge.issued_at.isoformat(),
        "challenge_expires": challenge.expires_at.isoformat(), "authority": str(verified.authority_id),
        "policy": verified.policy_version, "subject": verified.subject_binding.hex(), "session": str(verified.session_id),
        "authenticated": verified.authenticated_at.isoformat(), "verified": verified.verified_at.isoformat(),
        "expires": verified.expires_at.isoformat(), "evidence": verified.evidence_reference.hex(),
    }
    result = subprocess.run([sys.executable, "-m", "tests.integration.investment.m3_restart_process"],
                            input=json.dumps(handoff), capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, "M3 isolated restart failed; private child output suppressed"
    assert json.loads(result.stdout) == {"session": str(verified.session_id), "action": challenge.action.value}
    assert provider.requests == requests
    _assert_read_only_process(fixture, runtime.service.read(challenge, fixture.bearer))


def test_same_assertion_reverse_verification_completion_returns_original_fact(e2e: E2E) -> None:
    """参数为真实场景；返回无，强制较晚核验先提交，较早核验后登记仍取同一持久事实；失配抛断言。"""
    fixture, _, runtime = e2e
    committed = _prepare(e2e)
    earlier = replace(committed, verified_at=committed.verified_at - timedelta(microseconds=1))
    assert earlier.challenge.issued_at <= earlier.verified_at < committed.verified_at
    confirmed = PostgresHumanSessionVerifierRepository(fixture.verifier).register(earlier)
    assert confirmed == committed
    recorded = runtime.service.record(confirmed, fixture.bearer)
    _assert_read_only_process(fixture, recorded)


def test_old_challenge_cannot_replace_newer_opposite_decision(e2e: E2E) -> None:
    """参数为真实场景；返回无，较新拒绝先登记后迟到旧接受必须拒绝且零追加，原拒绝仍可提交；失配抛断言。"""
    fixture, provider, runtime = e2e
    subject = f"out-of-order-owner-{uuid4().hex}"
    target = replace(fixture.target, operation_id=uuid4())
    PostgresHumanSubjectMappingRepository(fixture.admin).provision(HumanSubjectMappingV1(
        target.tenant_id, uuid4(), provider.authority, oidc_subject_binding_v1(provider.issuer, subject),
        fixture.actor_id, sha256(b"out of order owner approval").digest(),
    ))
    older = runtime.service.challenge(target, HumanDecisionAction.ACCEPT_SHADOW_RECOMMENDATION)
    older_token = provider.sign(older, subject)
    newer = runtime.service.challenge(target, HumanDecisionAction.REJECT)
    assert older.issued_at < newer.issued_at
    verified = runtime.service.verify(provider.sign(newer, subject), newer)
    with fixture.admin.connect() as connection:
        before = connection.exec_driver_sql("SELECT count(*) FROM dayu_human_session_v1.sessions").scalar_one()
    with pytest.raises(HumanSessionRepositoryError, match="^M3_WRITE_DENIED$"):
        runtime.service.verify(older_token, older)
    with fixture.admin.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM dayu_human_session_v1.sessions").scalar_one() == before
    recorded = runtime.service.record(verified, fixture.bearer)
    assert recorded.challenge.action is HumanDecisionAction.REJECT
    _assert_read_only_process(fixture, recorded)


@pytest.mark.parametrize("field", ["tenant", "operation", "action", "brief_hash", "subject", "authority", "policy", "evidence",
                                   "authenticated", "verified", "expires"])
def test_drift_and_cross_tenant_are_rejected_with_zero_original_writes(e2e: E2E, field: str) -> None:
    """参数为场景及错绑字段；真实已登记会话不能改租户/动作/目标，无返回；失配抛断言。"""
    fixture, _, runtime = e2e
    verified = _prepare(e2e)
    challenge = verified.challenge
    wrong = verified
    if field == "authenticated":
        wrong = replace(verified, authenticated_at=verified.authenticated_at + timedelta(seconds=1))
    elif field == "verified":
        wrong = replace(verified, verified_at=verified.verified_at + timedelta(microseconds=1))
    elif field == "expires":
        wrong = replace(verified, expires_at=verified.expires_at - timedelta(seconds=1))
    elif field == "subject":
        wrong = replace(verified, subject_binding=b"x" * 32)
    elif field == "authority":
        wrong = replace(verified, authority_id=uuid4())
    elif field == "policy":
        wrong = replace(verified, policy_version=2)
    elif field == "evidence":
        wrong = replace(verified, evidence_reference=b"x" * 32)
    elif field == "tenant":
        challenge = replace(challenge, target=replace(challenge.target, tenant_id=uuid4()))
    elif field == "operation":
        challenge = replace(challenge, target=replace(challenge.target, operation_id=uuid4()))
    elif field == "brief_hash":
        challenge = replace(challenge, target=replace(challenge.target, brief_sha256=sha256(b"wrong brief").hexdigest()))
    else:
        challenge = replace(challenge, action=HumanDecisionAction.DEFER)
    if field not in {"subject", "authority", "policy", "evidence", "authenticated", "verified", "expires"}:
        wrong = replace(verified, challenge=challenge)
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        runtime.service.record(wrong, fixture.bearer)


def test_actual_commit_unknown_recovers_original_without_reissuing_session(e2e: E2E, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为真实场景和提交故障；实际写入后丢 ACK，仅只读恢复原键，无新会话；失配抛断言。"""
    fixture, _, runtime = e2e
    verified = _prepare(e2e)
    original = Connection.commit
    commits: list[Connection] = []
    configure = repository_module._configure
    connections: list[tuple[Connection, int, bool]] = []

    def trace_original_connection(connection: Connection, tenant: UUID, *, application: bool, read_only: bool = False) -> None:
        """参数为真实配置；记录原后端与实际只读状态，再继续同一 SQL 流，无返回；数据库错误传播。"""
        configure(connection, tenant, application=application, read_only=read_only)
        pid = connection.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        assert type(pid) is int
        assert connection.exec_driver_sql("SHOW transaction_read_only").scalar_one() == ("on" if read_only else "off")
        connections.append((connection, pid, read_only))

    def lose_first_ack(connection: Connection) -> None:
        """参数为真实连接；实际 commit 后仅首次丢弃 ACK，无首次正常返回；后续正常返回。"""
        original(connection)
        commits.append(connection)
        if len(commits) == 1:
            raise OSError("M3 e2e lost commit acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(Connection, "commit", lose_first_ack)
        patch.setattr(repository_module, "_configure", trace_original_connection)
        recorded = runtime.service.record(verified, fixture.bearer)
    assert len(commits) == 1
    assert len(connections) == 2 and connections[0][0] is not connections[1][0]
    assert connections[0][1] != connections[1][1] and connections[1][2] is True
    assert runtime.service.read(verified.challenge, fixture.bearer) == recorded
    assert recorded.session_id == verified.session_id
    _assert_read_only_process(fixture, recorded)


@pytest.mark.parametrize("revoke_first", [True, False])
@pytest.mark.parametrize("kind", ["session", "mapping"])
def test_revocation_before_action_denies_after_action_retains_history(e2e: E2E, revoke_first: bool, kind: str) -> None:
    """参数为撤销先后；验证前撤销拒绝、后撤销只保留原历史，不改原账本；失配抛断言。"""
    fixture, _, runtime = e2e
    verified = _prepare(e2e)
    if revoke_first:
        _revoke(e2e, verified, kind)
        with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
            runtime.service.record(verified, fixture.bearer)
    else:
        recorded = runtime.service.record(verified, fixture.bearer)
        _revoke(e2e, verified, kind)
        retained = runtime.service.read(verified.challenge, fixture.bearer)
        assert retained.session_id == recorded.session_id and retained.recorded_at == recorded.recorded_at
        assert (retained.session_revoked_at is not None) if kind == "session" else (retained.mapping_revoked_at is not None)
        _assert_read_only_process(fixture, retained)


def _revoke(e2e: E2E, verified: VerifiedHumanSessionV1, kind: str) -> None:
    """参数为原事实和撤销类别；由原独立 verifier 或 owner 追加撤销，无返回；权限失败传播异常。"""
    fixture, _, _ = e2e
    tenant = verified.challenge.target.tenant_id
    audit = sha256(b"isolated e2e revocation audit").digest()
    if kind == "session":
        PostgresHumanSessionVerifierRepository(fixture.verifier).revoke(tenant, verified.session_id, audit)
    else:
        with fixture.admin.connect() as connection:
            mapping = connection.execute(text("SELECT mapping_id FROM dayu_human_session_v1.sessions WHERE tenant_id=:tenant AND session_id=:session"),
                                         {"tenant": tenant, "session": verified.session_id}).scalar_one()
        assert type(mapping) is UUID
        PostgresHumanSubjectMappingRepository(fixture.admin).revoke(tenant, mapping, audit)


def test_old_ordinary_acknowledgement_conflicts_with_new_human_action(e2e: E2E) -> None:
    """参数为真实场景；原普通确认占用同操作后，真人路径拒绝且原证据零写；失配抛断言。"""
    fixture, _, runtime = e2e
    verified = _prepare(e2e)
    target = verified.challenge.target
    with fixture.app.begin() as connection:
        connection.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(target.tenant_id)})
        connection.execute(text("""SELECT dayu_shadow_execution.record_published_brief_acknowledgement_v1(
            :tenant,:operation,:brief,CAST(:version AS bigint),CAST(:hash AS char(64)),:bearer)"""),
            {"tenant": target.tenant_id, "operation": target.operation_id, "brief": target.brief_id,
             "version": target.brief_version, "hash": target.brief_sha256, "bearer": fixture.bearer})
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        runtime.service.record(verified, fixture.bearer)


def test_idp_revoked_assertion_cannot_become_a_registered_session(e2e: E2E) -> None:
    """参数为真实 HTTPS 场景；IdP 当前撤销必须使登记之前失败，无返回；失配抛断言。"""
    fixture, provider, runtime = e2e
    challenge = runtime.service.challenge(replace(fixture.target, operation_id=uuid4()), HumanDecisionAction.REJECT)
    token = provider.sign(challenge, "revoked-unmapped-subject")
    provider.revoke(token)
    with pytest.raises(HumanSessionAuthorityError, match="^HUMAN_SESSION_OIDC_DENIED$"):
        runtime.service.verify(token, challenge)


def test_valid_signed_foreign_tenant_challenge_cannot_cross_owner_mapping(e2e: E2E) -> None:
    """参数为真实场景；有效签名仍不能把原主体映射用于外租户，真实 verifier 零新增会话；失配抛断言。"""
    fixture, provider, runtime = e2e
    subject = f"tenant-bound-owner-{uuid4().hex}"
    PostgresHumanSubjectMappingRepository(fixture.admin).provision(HumanSubjectMappingV1(
        fixture.target.tenant_id, uuid4(), provider.authority, oidc_subject_binding_v1(provider.issuer, subject),
        fixture.actor_id, sha256(b"original tenant owner approval").digest(),
    ))
    challenge = runtime.service.challenge(replace(fixture.target, tenant_id=uuid4(), operation_id=uuid4()), HumanDecisionAction.REJECT)
    token = provider.sign(challenge, subject)
    with fixture.admin.connect() as connection:
        before = connection.exec_driver_sql("SELECT count(*) FROM dayu_human_session_v1.sessions").scalar_one()
    with pytest.raises(HumanSessionRepositoryError, match="^M3_WRITE_DENIED$"):
        runtime.service.verify(token, challenge)
    with fixture.admin.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM dayu_human_session_v1.sessions").scalar_one() == before


@contextmanager
def _independent_login(fixture: M3Fixture, role: str) -> Iterator[Engine]:
    """参数为隔离库与既有角色；产出真正独立 LOGIN，退出时清理；不修改既有 ACL，失败传播异常。"""
    name, password = f"m3_test_{uuid4().hex}", token_urlsafe(32)
    with fixture.admin.begin() as connection:
        driver = connection.connection.driver_connection
        assert isinstance(driver, PgConnection)
        with driver.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(password)))
            cursor.execute(sql.SQL("GRANT {} TO {} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE").format(
                sql.Identifier(role), sql.Identifier(name)))
    engine = create_engine(fixture.admin.url.set(username=name, password=password), hide_parameters=True, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()
        with fixture.admin.begin() as connection:
            driver = connection.connection.driver_connection
            assert isinstance(driver, PgConnection)
            with driver.cursor() as cursor:
                cursor.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))


@pytest.mark.parametrize("role", ["dayu_platform_app", "dayu_platform_system_executor"])
def test_agent_app_and_system_cannot_directly_write_human_evidence(e2e: E2E, role: str) -> None:
    """参数为 Agent 所用 app 与 SYSTEM 角色；真正独立 LOGIN 再 SET ROLE 直写必须拒绝；失配抛断言。"""
    fixture, _, _ = e2e
    with _independent_login(fixture, role) as engine, engine.connect() as connection:
        connection.begin()
        connection.exec_driver_sql(f"SET LOCAL ROLE {role}")
        assert connection.exec_driver_sql("SELECT session_user<>current_user AND NOT rolsuper FROM pg_roles WHERE rolname=session_user").scalar_one() is True
        with pytest.raises(DBAPIError, match="permission denied"):
            connection.execute(text("""INSERT INTO dayu_human_session_v1.decisions
                (tenant_id,actor_id,operation_id,session_id,recorded_at) VALUES(:tenant,:actor,:operation,:session,clock_timestamp())"""),
                {"tenant": fixture.target.tenant_id, "actor": fixture.actor_id, "operation": uuid4(), "session": uuid4()})
        connection.rollback()
