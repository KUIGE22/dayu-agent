"""在独占 PG16 上验证 M3 真正的 owner/verifier/app 边界与原 Q60 原子动作。"""

from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from secrets import token_urlsafe
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from dayu.cli.workspace_migrations.human_sessions import upgrade_human_session_schema
from dayu.investment.domain.human_session import HumanDecisionAction, VerifiedHumanSessionV1
from dayu.investment.storage import postgres_human_sessions as repository_module
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.postgres_human_sessions import (
    PostgresHumanDecisionRepository, PostgresHumanSessionVerifierRepository, PostgresHumanSubjectMappingRepository,
)
from tests.integration.investment.m3_trusted_human_session_fixture import (
    M3Fixture, m3_fixture as m3_fixture, provision_session,
)

pytestmark = pytest.mark.integration

_TABLES = ("dayu_human_session_v1.sessions", "dayu_human_session_v1.decisions",
           "dayu_shadow_execution.published_brief_acknowledgements_v1", "dayu_shadow_execution.human_review_actions")


def _counts(fixture: M3Fixture) -> tuple[int, ...]:
    """参数为独占场景；返回原会话及三处业务行数；查询或类型失配抛异常。"""
    with fixture.admin.connect() as connection:
        return tuple(int(connection.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one()) for table in _TABLES)


def _drift(verified: VerifiedHumanSessionV1, field: str) -> VerifiedHumanSessionV1:
    """参数为原事实和漂移字段；返回严格类型仍合法的错绑事实；未知字段抛断言。"""
    target = verified.challenge.target
    match field:
        case "session":
            return replace(verified, session_id=uuid4())
        case "subject":
            return replace(verified, subject_binding=sha256(b"different subject").digest())
        case "issuer":
            return replace(verified, authority_id=uuid4())
        case "tenant":
            target = replace(target, tenant_id=uuid4())
        case "operation":
            target = replace(target, operation_id=uuid4())
        case "input":
            target = replace(target, brief_input_id=uuid4())
        case "input_version":
            target = replace(target, brief_input_version=target.brief_input_version + 1)
        case "input_hash":
            target = replace(target, brief_input_sha256=sha256(b"wrong input").hexdigest())
        case "brief":
            target = replace(target, brief_id=uuid4())
        case "brief_version":
            target = replace(target, brief_version=target.brief_version + 1)
        case "brief_hash":
            target = replace(target, brief_sha256=sha256(b"wrong brief").hexdigest())
        case "action":
            return replace(verified, challenge=replace(verified.challenge, action=HumanDecisionAction.DEFER))
        case "challenge":
            return replace(verified, challenge=replace(verified.challenge, challenge_id=uuid4()))
        case _:
            raise AssertionError(field)
    return replace(verified, challenge=replace(verified.challenge, target=target))


@pytest.mark.parametrize("field", ["session", "subject", "issuer", "tenant", "operation", "input", "input_version",
                                  "input_hash", "brief", "brief_version", "brief_hash", "action", "challenge"])
def test_m3_drift_rejected_without_business_writes(m3_fixture: M3Fixture, field: str) -> None:
    """参数为真实场景及单个错绑字段；验证拒绝且四处计数不变；失配抛断言。"""
    verified, _ = provision_session(m3_fixture)
    before = _counts(m3_fixture)
    wrong = _drift(verified, field)
    if field in {"subject", "issuer"}:
        with pytest.raises(HumanSessionRepositoryError, match="^M3_WRITE_DENIED$"):
            PostgresHumanSessionVerifierRepository(m3_fixture.verifier).register(wrong)
    else:
        with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
            PostgresHumanDecisionRepository(m3_fixture.app).record(wrong, m3_fixture.bearer)
    assert _counts(m3_fixture) == before


@pytest.mark.parametrize("mapping", [False, True])
def test_m3_revocation_wins_waiting_action(m3_fixture: M3Fixture, mapping: bool) -> None:
    """参数为真实场景和撤销类别；等待动作必须重读已提交撤销且零业务写；超时或失配抛断言。"""
    verified, subject = provision_session(m3_fixture)
    before = _counts(m3_fixture)
    tenant = verified.challenge.target.tenant_id
    function = "revoke_mapping" if mapping else "revoke_session"
    identity = subject.mapping_id if mapping else verified.session_id
    engine = m3_fixture.admin if mapping else m3_fixture.verifier
    with engine.connect() as connection, ThreadPoolExecutor(max_workers=1) as pool:
        connection.begin()
        connection.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})
        connection.execute(text(f"SELECT dayu_human_session_v1.{function}(:tenant,:identity,:audit)"),
                           {"tenant": tenant, "identity": identity, "audit": sha256(b"race revocation").digest()})
        future = pool.submit(PostgresHumanDecisionRepository(m3_fixture.app).record, verified, m3_fixture.bearer)
        deadline = monotonic() + 5
        try:
            with m3_fixture.admin.connect() as observer:
                while not observer.exec_driver_sql("""SELECT EXISTS(SELECT FROM pg_stat_activity
                    WHERE wait_event='advisory' AND position('dayu_human_session_v1.record_decision' IN query)>0)""").scalar_one():
                    assert monotonic() < deadline, "M3 action did not reach revocation lock"
                    observer.rollback()
                    sleep(0.01)
        finally:
            connection.commit()
        with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
            future.result(timeout=5)
    assert _counts(m3_fixture) == before


@pytest.mark.parametrize("role", ["dayu_platform_app", "dayu_platform_system_executor", "dayu_human_session_verifier"])
def test_m3_runtime_direct_table_write_denied(m3_fixture: M3Fixture, role: str) -> None:
    """参数为真实场景与现有运行角色；验证未授表写和 owner 入口；权限漂移抛断言。"""
    with m3_fixture.admin.connect() as connection:
        connection.begin()
        connection.exec_driver_sql(f"SET LOCAL ROLE {role}")
        with pytest.raises(DBAPIError, match="permission denied"):
            connection.exec_driver_sql("DELETE FROM dayu_human_session_v1.subject_mappings")
        connection.rollback()
        assert not connection.exec_driver_sql(f"""SELECT has_function_privilege('{role}',
            'dayu_human_session_v1.provision_subject(uuid,uuid,uuid,bytea,uuid,bytea)','EXECUTE')""").scalar_one()


def test_m3_other_authorized_actor_cannot_use_original_session(m3_fixture: M3Fixture) -> None:
    """参数为真实场景；同租户第二合法主体仍不可使用原会话，四处零写；失配抛断言。"""
    verified, _ = provision_session(m3_fixture)
    actor, token, grant = uuid4(), uuid4(), uuid4()
    bearer = token_urlsafe(32).encode()
    parameters = {"tenant": m3_fixture.target.tenant_id, "actor": actor, "token": token,
                  "grant": grant, "original": m3_fixture.actor_id, "hash": sha256(bearer).hexdigest(),
                  "subject": f"synthetic-m3-actor-{actor.hex}"}
    with m3_fixture.admin.begin() as connection:
        connection.execute(text("""INSERT INTO dayu_platform.users(id,tenant_id,subject,display_name,status)
            VALUES(:actor,:tenant,:subject,'Synthetic M3 alternate actor','active')"""), parameters)
        connection.execute(text("""INSERT INTO dayu_platform.api_tokens(id,tenant_id,user_id,name,token_hash,status,expires_at)
            VALUES(:token,:tenant,:actor,'Synthetic M3 bearer',:hash,'active',clock_timestamp()+interval '1 hour')"""), parameters)
        connection.execute(text("""INSERT INTO dayu_platform.user_roles(id,tenant_id,user_id,role_id)
            SELECT :grant,tenant_id,:actor,role_id FROM dayu_platform.user_roles
            WHERE tenant_id=:tenant AND user_id=:original LIMIT 1"""), parameters)
    before = _counts(m3_fixture)
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        PostgresHumanDecisionRepository(m3_fixture.app).record(verified, bearer)
    assert _counts(m3_fixture) == before


@pytest.mark.parametrize("statement", ["UPDATE dayu_human_session_v1.subject_mappings SET actor_id=actor_id",
                                      "DELETE FROM dayu_human_session_v1.subject_mappings",
                                      "TRUNCATE dayu_human_session_v1.decisions"])
def test_m3_immutable_even_replica(m3_fixture: M3Fixture, statement: str) -> None:
    """参数为真实场景与破坏性 SQL；验证 ALWAYS 在 replica 下仍拒绝；失配抛断言。"""
    provision_session(m3_fixture)
    before = _counts(m3_fixture)
    with m3_fixture.admin.connect() as connection:
        connection.begin()
        connection.exec_driver_sql("SET LOCAL session_replication_role=replica")
        with pytest.raises(DBAPIError, match="M3_IMMUTABLE"):
            connection.exec_driver_sql(statement)
        connection.rollback()
    assert _counts(m3_fixture) == before


def test_m3_real_commit_ack_loss_recovers_original(m3_fixture: M3Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为真实场景与提交故障注入；实际提交后丢 ACK 仅换连接读回原动作；失配抛断言。"""
    verified, _ = provision_session(m3_fixture)
    original = Connection.commit
    commits: list[Connection] = []
    configured: list[Connection] = []
    configure = repository_module._configure

    def track_configure(connection: Connection, tenant: UUID, *, application: bool, read_only: bool = False) -> None:
        """参数为仓储事务配置；记录原连接并执行真实配置，无返回，数据库拒绝时传播异常。"""
        configured.append(connection)
        configure(connection, tenant, application=application, read_only=read_only)

    def commit_then_lose_ack(connection: Connection) -> None:
        """参数为真实 app 连接；提交首次事务后抛传输异常，无正常首次返回。"""
        original(connection)
        commits.append(connection)
        if len(commits) == 1:
            raise OSError("synthetic lost ACK")

    monkeypatch.setattr(repository_module.Connection, "commit", commit_then_lose_ack)
    monkeypatch.setattr(repository_module, "_configure", track_configure)
    store = PostgresHumanDecisionRepository(m3_fixture.app)
    result = store.record(verified, m3_fixture.bearer)
    assert result.session_id == verified.session_id and len(commits) == 1
    assert len(configured) == 2 and configured[0] is not configured[1]
    monkeypatch.undo()
    assert store.read(verified.challenge, m3_fixture.bearer) == result


@pytest.mark.parametrize(("statement", "code"), [
    ("GRANT CREATE ON SCHEMA dayu_human_session_v1 TO dayu_platform_app", "M3_SCHEMA_AUTHORITY_MISMATCH"),
    ("ALTER ROLE dayu_human_session_verifier INHERIT", "M3_VERIFIER_AUTHORITY_MISMATCH"),
    ("ALTER ROLE dayu_published_brief_ack_owner LOGIN", "M3_OWNER_AUTHORITY_MISMATCH"),
    ("ALTER TABLE dayu_human_session_v1.sessions DISABLE ROW LEVEL SECURITY", "M3_TABLE_AUTHORITY_MISMATCH"),
    ("GRANT EXECUTE ON FUNCTION dayu_human_session_v1.require_context(uuid,boolean) TO PUBLIC", "M3_ROUTINE_AUTHORITY_MISMATCH"),
])
def test_m3_repeat_rejects_actual_catalog_drift(m3_fixture: M3Fixture, statement: str, code: str) -> None:
    """参数为隔离场景、目录漂移与预期错误；验证重复准入拒绝且回滚漂移；失配抛断言。"""
    with m3_fixture.admin.connect() as connection:
        connection.begin()
        connection.exec_driver_sql(statement)
        with pytest.raises(PlatformMigrationAdmissionError, match=f"^{code}$"):
            require_human_session_schema(connection, acquire_migration_lock(connection))
        connection.rollback()


@pytest.mark.parametrize("action", list(HumanDecisionAction))
def test_m3_real_mapping_verifier_app_and_exact_replay(m3_fixture: M3Fixture, action: HumanDecisionAction) -> None:
    """参数为原生场景与三动作；验证原子确认、精确重放和动作漂移拒绝；失配抛断言。"""
    verified, _ = provision_session(m3_fixture, action)
    store = PostgresHumanDecisionRepository(m3_fixture.app)
    recorded = store.record(verified, m3_fixture.bearer)
    assert recorded.action is action and recorded.actor_id == m3_fixture.actor_id
    assert recorded.session_id == verified.session_id
    assert store.record(verified, m3_fixture.bearer) == recorded
    assert store.read(verified.challenge, m3_fixture.bearer) == recorded
    wrong = HumanDecisionAction.DEFER if action is not HumanDecisionAction.DEFER else HumanDecisionAction.REJECT
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        store.record(replace(verified, challenge=replace(verified.challenge, action=wrong)), m3_fixture.bearer)


def test_m3_revocation_before_action_and_historical_readback(m3_fixture: M3Fixture) -> None:
    """参数为原生场景；验证撤销阻止新动作但不删已提交历史；失配抛断言。"""
    verifier = PostgresHumanSessionVerifierRepository(m3_fixture.verifier)
    mapping_store = PostgresHumanSubjectMappingRepository(m3_fixture.admin)
    store = PostgresHumanDecisionRepository(m3_fixture.app)
    first, mapping = provision_session(m3_fixture)
    verifier.revoke(first.challenge.target.tenant_id, first.session_id, sha256(b"revoke session").digest())
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        store.record(first, m3_fixture.bearer)
    second, second_mapping = provision_session(m3_fixture)
    recorded = store.record(second, m3_fixture.bearer)
    verifier.revoke(second.challenge.target.tenant_id, second.session_id, sha256(b"after decision").digest())
    mapping_store.revoke(second.challenge.target.tenant_id, second_mapping.mapping_id, sha256(b"revoke mapping").digest())
    retained = store.read(second.challenge, m3_fixture.bearer)
    assert retained.session_id == recorded.session_id
    assert retained.session_revoked_at is not None and retained.mapping_revoked_at is not None
    third, third_mapping = provision_session(m3_fixture)
    mapping_store.revoke(third.challenge.target.tenant_id, third_mapping.mapping_id, sha256(b"mapping first").digest())
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        store.record(third, m3_fixture.bearer)
    assert mapping.mapping_id != third_mapping.mapping_id


def test_m3_alembic_repeat_preserves_old_acl_and_private_table_guards(m3_fixture: M3Fixture) -> None:
    """参数为原生场景；验证重复迁移不放宽旧 ACL、新表 FORCE RLS 与 ALWAYS；失配抛断言。"""
    acl = text("""SELECT n.nspname,c.relname,c.relacl::text FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname IN('dayu_platform','dayu_shadow_execution') ORDER BY 1,2""")
    with m3_fixture.admin.begin() as conn:
        before = conn.execute(acl).all()
        upgrade_human_session_schema(conn)
        assert conn.execute(acl).all() == before
        assert conn.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0008_candidate_intake"
        assert conn.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalar_one() == "0009_human_sessions"
        assert conn.exec_driver_sql("""SELECT count(*) FROM pg_class
            WHERE relnamespace='dayu_human_session_v1'::regnamespace AND relkind='r'
              AND relrowsecurity AND relforcerowsecurity""").scalar_one() == 5
        assert conn.exec_driver_sql("""SELECT count(*) FROM pg_trigger
            WHERE tgrelid IN(SELECT oid FROM pg_class WHERE relnamespace='dayu_human_session_v1'::regnamespace)
              AND NOT tgisinternal AND tgenabled='A'""").scalar_one() == 10
