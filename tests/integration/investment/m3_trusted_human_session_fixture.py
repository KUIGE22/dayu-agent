"""复用真实原 Q60 发布及应用授权的隔离 M3 夹具，不直插 M3 映射。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from functools import partial
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PgConnection, Error as PgError, sql
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.cli.workspace_migrations.human_sessions import upgrade_human_session_schema
from dayu.investment.domain.human_session import (
    HumanDecisionAction, HumanDecisionChallengeV1, HumanDecisionTargetV1, VerifiedHumanSessionV1,
)
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError, HumanSubjectMappingV1
from dayu.investment.storage.postgres_human_sessions import (
    PostgresHumanSessionVerifierRepository, PostgresHumanSubjectMappingRepository,
)
from tests.integration.investment import test_b0_brief_precedence_publication as publication
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as native
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.conftest import run_alembic_upgrade

_DIAGNOSTIC_ANCHOR = b"-- parent-001 four real existing parent tables"
_DIAGNOSTIC_SUFFIX_SHA256 = "edf349a5aadc8ebfc6fa23711038fd30e6d0ed7bec505a121ad4b2d300e7754c"


class _CapturePublication:
    """只收集原发布夹具的末端输入，不运行旧 synthetic 会话路径。"""

    def __init__(self) -> None:
        """参数无；初始化空收集结果，返回无，无预期异常。"""
        self.rows: tuple[Row, Row] | None = None

    def capture(self, admin: Engine, app: Engine, published: Row, actor: Row, monkeypatch: pytest.MonkeyPatch) -> None:
        """参数为原 fixture 交付的引擎、Q60、主体和补丁；保存末端事实，无返回或预期异常。"""
        self.rows = published, actor


@dataclass(frozen=True)
class M3Fixture:
    """原生 Q60、真实 app 与独立 verifier 的隔离测试边界。"""

    admin: Engine
    app: Engine
    verifier: Engine
    target: HumanDecisionTargetV1
    actor_id: UUID
    bearer: bytes


def _verifier_login(admin: Engine, tenant: UUID) -> Engine:
    """只为本容器新建的 M3 verifier 设置一次性凭据，不修改既有角色 ACL。

    Args:
        admin: 本 fixture 创建的独占 PostgreSQL 管理引擎。
        tenant: 本次原生 Q60 租户。
    Returns:
        每次使用新物理连接的独立 verifier 引擎。
    Raises:
        AssertionError: 管理连接并非实际 psycopg。
        DBAPIError: 测试角色凭据无法设置。
    """
    credential = token_urlsafe(32)
    with admin.begin() as conn:
        driver = conn.connection.driver_connection
        assert isinstance(driver, PgConnection)
        with driver.cursor() as cursor:
            cursor.execute(sql.SQL("ALTER ROLE dayu_human_session_verifier PASSWORD {}").format(sql.Literal(credential)))
    return create_engine(admin.url.set(username="dayu_human_session_verifier", password=credential),
                         hide_parameters=True, poolclass=NullPool,
                         connect_args={"options": f"-c app.tenant_id={tenant}"})


def _uuid(row: Row, name: str) -> UUID:
    """参数为原生行与字段名；返回精确 UUID；类型失配抛断言。"""
    value = row[name]
    assert type(value) is UUID
    return value


def _integer(row: Row, name: str) -> int:
    """参数为原生行与字段名；返回精确整数；类型失配抛断言。"""
    value = row[name]
    assert type(value) is int
    return value


def _text(row: Row, name: str) -> str:
    """参数为原生行与字段名；返回原文本；类型失配抛断言。"""
    value = row[name]
    assert type(value) is str
    return value


def _m3_function_identity(admin: Engine) -> tuple[tuple[int, str], ...]:
    """参数为管理引擎；返回 M3 函数 OID 与原插入事务身份；类型失配抛断言，不替代函数体校验。"""
    with admin.connect() as connection:
        rows = connection.exec_driver_sql("SELECT oid::bigint,xmin::text FROM pg_proc "
                                          "WHERE pronamespace='dayu_human_session_v1'::regnamespace ORDER BY oid").all()
    result: list[tuple[int, str]] = []
    for routine_oid, transaction in rows:
        assert type(routine_oid) is int and type(transaction) is str
        result.append((routine_oid, transaction))
    return tuple(result)


def _install_m3_before_q60_fixture_sources(admin: Engine, bootstrap: bytes, *, created: list[tuple[int, str]]) -> None:
    """参数为独占库及原生夹具源；实际八迁移后先装 M3，再装隔离 Q60 业务父链；缺件或校验失败抛异常。

    此父链仅供真实原生 Q60 行为测试，不作为正式安装或 F0 共存证明；正式安装另由独立测试覆盖。
    """
    run_alembic_upgrade(admin.url.render_as_string(hide_password=False))
    with admin.begin() as connection:
        upgrade_human_session_schema(connection)
        assert connection.exec_driver_sql("SELECT to_regclass('dayu_platform.human_decision_briefs')").scalar_one() is None
        with pytest.raises(DBAPIError) as refused, connection.begin_nested():
            connection.exec_driver_sql("SELECT dayu_human_session_v1.require_q60()")
        assert isinstance(refused.value.orig, PgError)
        assert refused.value.orig.diag.message_primary == "M3_Q60_NOT_INSTALLED"
    created.extend(_m3_function_identity(admin))
    assert bootstrap.count(_DIAGNOSTIC_ANCHOR) == 1
    suffix = bootstrap[bootstrap.index(_DIAGNOSTIC_ANCHOR):]
    assert sha256(suffix).hexdigest() == _DIAGNOSTIC_SUFFIX_SHA256
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("BEGIN;\n" + suffix.decode(), execution_options={"no_parameters": True})


@pytest.fixture(scope="module")
def m3_fixture() -> Iterator[M3Fixture]:
    """创建独占 PG16，真实发布 Q60，再通过正式扩展 revision 安装 M3。

    Args:
        无。
    Returns:
        产出带原授权的隔离场景，退出时清理本模块创建的全部资源。
    Raises:
        AssertionError: 原发布、身份或 migration 验证失败。
        DBAPIError: 原生夹具或新迁移拒绝。
    """
    candidate = native.pins._pinned(native._CANDIDATE, native._CANDIDATE_SHA)
    created: list[tuple[int, str]] = []
    install = partial(_install_m3_before_q60_fixture_sources, created=created)
    with contextmanager(native._shadow_v6_database)(candidate, install_platform=install) as (admin, app), pytest.MonkeyPatch.context() as patch:
        captured = _CapturePublication()
        patch.setattr(publication, "verify_synthetic_session_ack", captured.capture)
        publication.test_native_precedence_publication_and_application_ack(
            (admin, app), patch, 1, 0, 1, 3, "PROMOTE_MORE_SHADOW", None,
        )
        assert captured.rows is not None
        published, actor = captured.rows
        target = HumanDecisionTargetV1(
            _uuid(published, "tenant_id"), _uuid(published, "brief_input_id"),
            _integer(published, "brief_input_version"), _text(published, "brief_input_sha256"),
            _uuid(published, "brief_id"), _integer(published, "brief_version"), _text(published, "brief_sha256"), uuid4(),
        )
        assert created and _m3_function_identity(admin) == tuple(created)
        verifier = _verifier_login(admin, target.tenant_id)
        bearer = actor["bearer"]
        assert type(bearer) is bytes
        try:
            yield M3Fixture(admin, app, verifier, target, _uuid(actor, "actor"), bearer)
        finally:
            verifier.dispose()


def provision_session(
    fixture: M3Fixture, action: HumanDecisionAction = HumanDecisionAction.REJECT,
) -> tuple[VerifiedHumanSessionV1, HumanSubjectMappingV1]:
    """通过 owner 与真实独立 verifier 入口预置映射和原会话，不直插 M3 表。

    Args:
        fixture: 原 Q60 与原应用授权。
        action: 本次闭集 shadow 动作。
    Returns:
        已登记的验证事实与 owner 原映射。
    Raises:
        HumanSessionRepositoryError: 实际预置或 verifier 登记被拒绝。
    """
    with fixture.admin.connect() as clock_connection:
        observed = clock_connection.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert type(observed) is datetime
    now = observed.astimezone(UTC)
    challenge = HumanDecisionChallengeV1(replace(fixture.target, operation_id=uuid4()), action, uuid4(),
                                        now - timedelta(seconds=1), now + timedelta(minutes=4))
    verified = VerifiedHumanSessionV1(uuid4(), 1, sha256(uuid4().bytes).digest(), uuid4(),
                                     now - timedelta(seconds=2), now, now + timedelta(minutes=3),
                                     sha256(b"synthetic independent verifier evidence").digest(), challenge)
    mapping = HumanSubjectMappingV1(challenge.target.tenant_id, uuid4(), verified.authority_id,
                                    verified.subject_binding, fixture.actor_id, sha256(b"owner approved mapping").digest())
    PostgresHumanSubjectMappingRepository(fixture.admin).provision(mapping)
    try:
        PostgresHumanSessionVerifierRepository(fixture.verifier).register(verified)
    except HumanSessionRepositoryError as error:
        cause = error.__context__
        if isinstance(cause, DBAPIError) and isinstance(cause.orig, PgError):
            with fixture.admin.connect() as diagnosis:
                clocks = diagnosis.execute(text("SELECT clock_timestamp()-:verified"), {"verified": verified.verified_at}).scalar_one()
                brief = diagnosis.execute(text("""SELECT review_status,executable,live_activation_allowed,writes_broker
                    FROM dayu_platform.human_decision_briefs WHERE tenant_id=:tenant AND brief_id=:brief"""),
                    {"tenant": challenge.target.tenant_id, "brief": challenge.target.brief_id}).all()
            raise AssertionError(
                f"M3 verifier refused: {cause.orig.sqlstate}: {cause.orig.diag.message_primary}; "
                f"{cause.orig.diag.context}; database-minus-verifier={clocks}; brief={brief}"
            ) from None
        raise
    return verified, mapping
