"""验证 Q32 所有者从实际 O01 原字节导入并在 ACK 丢失后精确重放。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg import Error as PgError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import PoolProxiedConnection

from dayu.contracts.agent_execution import (
    NativeDocumentV1,
    OutcomeIdentityV1,
    ProviderLifecycleStateV1,
    build_result_envelope_v1,
    encode_run_provider_receipt_v1,
    parse_receipt_set_v1,
    parse_run_outcome_envelope_v1,
)
from dayu.investment.domain.agent_assessment import AssessmentDecisionV1
from dayu.investment.storage._provider_lifecycle_receipts import (
    ProviderLifecycleSourceError,
    _INSERT_COLUMNS,
    _LIFECYCLE_PROJECTION,
    _IMPORT,
    import_success_provider_lifecycle_receipts,
)
from tests.integration.investment import o28_research_parent as research_parent
from tests.integration.investment import test_b0_native_assessment_lineage as assessment
from tests.integration.investment.test_b0_native_assessment_lineage import AssessmentChain, seed_assessment_chain
from tests.integration.investment.test_b0_provider_operation_c1_compat import _install_candidate, _install_legacy
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration

_AUTHORITY_SHA256 = sha256(b"synthetic.consumed.arc").hexdigest()
_CONFLICT = "PROVIDER_LIFECYCLE_SOURCE_CONFLICT"
_Scope = tuple[UUID, UUID, int, str]
_READ_PHYSICAL = text("""
    SELECT r.*,r.xmin::text AS physical_xmin,r.ctid::text AS physical_ctid
    FROM dayu_platform.model_provider_request_receipts r
    WHERE tenant_id=:tenant AND invocation_id=:invocation
    ORDER BY request_ordinal,lifecycle_ordinal
""")
_READ = text("""
    SELECT lifecycle_ordinal, host_lifecycle_state, raw_receipt_bytes, receipt_sha256, authority_fingerprint,
           host_manifest_root_sha256, provider_operation_identity_sha256, usage_classification
    FROM dayu_platform.model_provider_request_receipts
    WHERE tenant_id=:tenant AND invocation_id=:invocation ORDER BY lifecycle_ordinal
""")


def _identity(chain: AssessmentChain) -> _Scope:
    """从合成评估结果取得精确 Q29 主体和租户。"""
    tenant, invocation, version, intent = (chain.result[key] for key in (
        "tenant_id", "invocation_id", "invocation_version", "intent_sha256",
    ))
    assert isinstance(tenant, UUID) and isinstance(invocation, UUID)
    assert isinstance(version, int) and isinstance(intent, str)
    return tenant, invocation, version, intent


def _set_app(conn: Connection, tenant: UUID) -> None:
    """参数为连接和租户；以应用身份注入 GUC，无返回；数据库拒绝时传播异常。"""
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
    conn.execute(text("SELECT pg_catalog.set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})


def _retain_consumed_fixture(conn: Connection, tenant: UUID, invocation: UUID) -> None:
    """按真实物理形状补合成 ARC 已消费后像及 Q29 完整外键。"""
    assert conn.execute(text("""
        UPDATE dayu_platform.agent_run_correlations a
        SET send_authority_state='ISSUED', send_authority_id=:authority,
            send_authority_fence=a.original_invocation_attempt_fence, send_authority_issued_at=transaction_timestamp(),
            send_authority_expires_at=transaction_timestamp()+interval '5 minutes',
            send_authority_request_fingerprint=:request, send_authority_fingerprint=:fingerprint,
            sink_key_sha256=i.sink_key_sha256
        FROM dayu_platform.agent_research_invocations i
        WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation AND a.tenant_id=i.tenant_id AND a.id=i.correlation_id
          AND a.send_authority_state='UNISSUED'
    """), {"tenant": tenant, "invocation": invocation, "authority": uuid4(), "request": "a" * 64,
           "fingerprint": _AUTHORITY_SHA256}).rowcount == 1
    assert conn.execute(text("""
        UPDATE dayu_platform.agent_run_correlations a SET send_authority_state='CONSUMED'
        FROM dayu_platform.agent_research_invocations i
        WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation AND a.tenant_id=i.tenant_id AND a.id=i.correlation_id
          AND a.send_authority_state='ISSUED' AND a.send_authority_fingerprint=:fingerprint
    """), {"tenant": tenant, "invocation": invocation, "fingerprint": _AUTHORITY_SHA256}).rowcount == 1
    assert conn.execute(text("""
        UPDATE dayu_platform.agent_research_invocations i
        SET send_authority_id=a.send_authority_id, send_authority_fence=a.send_authority_fence,
            send_authority_issued_at=a.send_authority_issued_at, send_authority_expires_at=a.send_authority_expires_at,
            send_authority_request_fingerprint=a.send_authority_request_fingerprint,
            send_authority_fingerprint=a.send_authority_fingerprint, authority_sink_key_sha256=a.sink_key_sha256,
            start_dispatch_version=a.start_dispatch_version, state='SEND_AUTHORITY_CONSUMED', row_version=2
        FROM dayu_platform.agent_run_correlations a
        WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation AND a.tenant_id=i.tenant_id AND a.id=i.correlation_id
    """), {"tenant": tenant, "invocation": invocation}).rowcount == 1


def test_p09_committed_ack_loss_replays_across_connections(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """覆盖未签发、错误租户、真实 ACK 丢失、精确历史与已存字节漂移。"""
    admin, app = shadow_v6_pg
    chain = seed_assessment_chain(admin, app, AssessmentDecisionV1.SUPPORT)
    tenant, invocation, version, intent = _identity(chain)
    with admin.begin() as conn:
        _install_legacy(conn)
        _install_candidate(conn)
        _install_import(conn)
    with admin.begin() as conn:
        _set_app(conn, tenant)
        with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
            import_success_provider_lifecycle_receipts(conn, tenant, invocation, version, intent)
    with admin.begin() as conn:
        _retain_consumed_fixture(conn, tenant, invocation)

    params = {"tenant": tenant, "invocation": invocation}
    with app.connect() as writer, admin.connect() as observer:
        with writer.begin():
            _set_app(writer, tenant)
            imported = import_success_provider_lifecycle_receipts(writer, tenant, invocation, version, intent)
            assert imported.disposition == "INSERTED" and imported.lifecycle_count > 1
            assert observer.execute(_READ, {"tenant": tenant, "invocation": invocation}).all() == []
            observer.rollback()
            xid = writer.exec_driver_sql("SELECT pg_current_xact_id()::text").scalar_one()
            with pytest.raises(DBAPIError) as locked, observer.begin_nested():
                observer.execute(text("""SELECT invocation_id FROM dayu_platform.agent_research_invocations
                    WHERE tenant_id=:tenant AND invocation_id=:invocation FOR UPDATE NOWAIT"""), params)
            assert isinstance(locked.value.orig, PgError) and locked.value.orig.sqlstate == "55P03"
            assert writer.exec_driver_sql("SELECT pg_current_xact_id()::text").scalar_one() == xid
            observer.rollback()
            driver = writer.connection.driver_connection
            writer_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            original_commit = app.dialect.do_commit

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """原 PostgreSQL 提交成功后仅丢弃目标连接的 ACK。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError("synthetic Q32 import ACK loss")

            with monkeypatch.context() as patch:
                patch.setattr(app.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match="synthetic Q32 import ACK loss"):
                    writer.commit()
            writer.invalidate()
        with observer.begin():
            with observer.begin_nested() as lock_probe:
                assert observer.execute(text("""SELECT invocation_id FROM dayu_platform.agent_research_invocations
                    WHERE tenant_id=:tenant AND invocation_id=:invocation FOR UPDATE NOWAIT"""), params).scalar_one() == invocation
                assert observer.exec_driver_sql("SELECT pg_current_xact_id()::text").scalar_one() != xid
                # 探针锁只用于证明提交已释放；及时释放，避免阻塞随后独立 app 的真实重放。
                lock_probe.rollback()
            raw = observer.execute(text("""
                SELECT envelope_bytes FROM dayu_platform.agent_run_outcome_commits
                WHERE tenant_id=:tenant AND sink_key_sha256=:sink
            """), {"tenant": tenant, "sink": imported.sink_key_sha256}).scalar_one()
            envelope = parse_run_outcome_envelope_v1(raw)
            history = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
            physical_before = observer.execute(_READ_PHYSICAL, params).all()
            assert len(physical_before) == imported.lifecycle_count
            with app.begin() as replay_connection:
                _set_app(replay_connection, tenant)
                assert replay_connection.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != writer_pid
                replay = import_success_provider_lifecycle_receipts(replay_connection, tenant, invocation, version, intent)
            assert observer.execute(_READ_PHYSICAL, params).all() == physical_before
            assert replay.disposition == "REPLAYED" and replay.lifecycle_count == imported.lifecycle_count
            assert replay.envelope_sha256 == imported.envelope_sha256 == envelope.envelope_sha256
            classifications = ("NO_USAGE_YET", "NO_USAGE_YET", "NO_USAGE_YET", "USAGE_CANDIDATE", "TERMINAL_USAGE")
            assert observer.execute(_READ, {"tenant": tenant, "invocation": invocation}).all() == [
                (entry.lifecycle_ordinal, entry.receipt.lifecycle_state.value,
                 encode_run_provider_receipt_v1(entry.receipt), entry.receipt_sha256, _AUTHORITY_SHA256,
                 envelope.lifecycle_receipt_set_sha256, entry.provider_operation_identity_sha256, classification)
                for entry, classification in zip(history.entries, classifications, strict=True)
            ]



_IMPORT_SQL = Path(__file__).resolve().parents[3] / "dayu/investment/storage/migrations/import_provider_lifecycle_receipts_v1.sql"
_O20_ASSETS = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_FUNCTION = "dayu_platform.import_provider_lifecycle_receipts_v1(uuid,uuid,bigint,bytea,jsonb)"


def _install_import(conn: Connection) -> None:
    """参数为临时实例管理连接；安装本迁移，无返回；安装错误直接传播。"""
    conn.exec_driver_sql(_IMPORT_SQL.read_text(), execution_options={"no_parameters": True})


def _fixture_identity(conn: Connection, role: str, login: str) -> None:
    """参数为借用连接、固定角色及实际夹具登录；切换调用身份，无返回；SQL 失败传播。

    O01 校验 SESSION_USER；仅 SET ROLE 会保留 postgres 身份并触发调用者拒绝。
    """
    conn.exec_driver_sql("SET LOCAL SESSION AUTHORIZATION DEFAULT")
    if role == "dayu_platform_app":
        quoted = conn.dialect.identifier_preparer.quote_identifier(login)
        conn.exec_driver_sql(f"SET LOCAL SESSION AUTHORIZATION {quoted}")
    conn.exec_driver_sql(f"SET LOCAL ROLE {role}")


def _physical(conn: Connection, scope: _Scope) -> list[research_parent.Row]:
    """参数为管理会话及精确键；以只读属主读取物理行并恢复角色；SQL 错误传播。"""
    with conn.begin_nested() as savepoint:
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        rows = [dict(row) for row in conn.execute(_READ_PHYSICAL, _params(scope)).mappings()]
        savepoint.rollback()
    return rows


@contextmanager
def _borrow_connection(conn: Connection) -> Iterator[Connection]:
    """参数为外层事务连接；借给合成源夹具读取，不关闭；数据库异常传播。"""
    conn.exec_driver_sql("SET LOCAL SESSION AUTHORIZATION DEFAULT")
    conn.exec_driver_sql("SET LOCAL ROLE NONE")
    yield conn


@contextmanager
def _borrow_transaction(conn: Connection, role: str, login: str) -> Iterator[Connection]:
    """参数为连接和受控角色；产出保存点连接，保留外层回滚；异常回滚保存点。"""
    assert role in ("NONE", "dayu_platform_app")
    with conn.begin_nested():
        _fixture_identity(conn, role, login)
        yield conn
        _fixture_identity(conn, "NONE", login)


def _transaction_sessions(conn: Connection, engine: Engine) -> sessionmaker[Session]:
    """参数为外层连接和夹具引擎；返回保存点会话工厂；SQL 失败传播异常。"""
    assert engine.url.username is not None
    _fixture_identity(conn, "dayu_platform_app", engine.url.username)
    return sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")


def _insert_transaction_invocation(
    insert: Callable[[Connection, research_parent.Row], research_parent.Row],
    conn: Connection, row: research_parent.Row,
) -> research_parent.Row:
    """参数为原插入器、借用事务和源行；按固定事务时钟插入合成 Q29 并返回实存行；SQL 错误传播。

    合成创建时间固定在事务起点；O01 保留原 clock_timestamp 及原时序断言。
    """
    stamp = conn.exec_driver_sql("SELECT transaction_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    return insert(conn, {**row, "created_at": stamp})


def _seed_uncommitted_chain(
    conn: Connection, admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch,
    *, success: bool = True, with_response: bool = True,
) -> _Scope:
    """参数为事务、隔离引擎、补丁及成功形状；返回未提交源键；源链失败传播异常。

    仅建立 Q29/O01/Q31，避免下游评估父键阻止构造合法的非 USABLE 源。
    """
    login = app.url.username
    assert login is not None
    with monkeypatch.context() as patch:
        patch.setattr(admin, "begin", partial(_borrow_transaction, conn, "NONE", login))
        patch.setattr(admin, "connect", partial(_borrow_connection, conn))
        patch.setattr(app, "begin", partial(_borrow_transaction, conn, "dayu_platform_app", login))
        patch.setattr(research_parent, "create_platform_session_factory", partial(_transaction_sessions, conn))
        patch.setattr(research_parent, "insert_fixture_invocation",
                      partial(_insert_transaction_invocation, research_parent.insert_fixture_invocation))
        _, _, unit, _, _ = assessment._seed_assessment_parents(admin, open_portfolio=None)
        arc = research_parent.enqueue_and_reserve(admin, app, unit)
        _fixture_identity(conn, "NONE", login)
        context, _ = assessment._read_assessment_context(conn, unit)
        invocation = research_parent.seed_bound_research_invocation(conn, unit, arc)
        if success:
            raw = assessment._fixture_raw(context, AssessmentDecisionV1.SUPPORT)
            envelope, usage = assessment._typed_outcome(arc, invocation, raw)
            if not with_response:
                history = parse_receipt_set_v1(envelope.lifecycle_receipt_set_canonical_bytes)
                entries = tuple(replace(entry, lifecycle_ordinal=index) for index, entry in enumerate(
                    entry for entry in history.entries
                    if entry.receipt.lifecycle_state is not ProviderLifecycleStateV1.RESPONSE
                ))
                history = replace(history, entries=entries)
                tenant, job, correlation, attempt = (
                    arc["tenant_id"], arc["job_run_id"], arc["id"], arc["original_invocation_attempt_id"],
                )
                host, fence, token, sink = (
                    arc["reserved_host_run_id"], arc["original_invocation_attempt_fence"],
                    arc["original_invocation_attempt_token_sha256"], invocation["sink_key_sha256"],
                )
                assert isinstance(tenant, UUID) and isinstance(job, UUID) and isinstance(correlation, UUID)
                assert isinstance(attempt, UUID) and isinstance(host, str) and isinstance(fence, int)
                assert isinstance(token, str) and isinstance(sink, str)
                identity = OutcomeIdentityV1(tenant, job, correlation, host, sink, attempt, fence, token, attempt, fence, token)
                payload = NativeDocumentV1("AgentAssessmentV1", 1, raw, sha256(raw).hexdigest())
                envelope = build_result_envelope_v1(identity, envelope.terminal_ordinal, history, payload)
            research_parent.commit_generic_fixture(app, arc, envelope=envelope)
        else:
            usage = None
            research_parent.commit_generic_fixture(app, arc)
        _fixture_identity(conn, "NONE", login)
        result = research_parent.seed_invocation_result(conn, invocation, usage_observation_sha256=usage)
    _fixture_identity(conn, "NONE", login)
    tenant, invocation_id, version, intent = (result[key] for key in (
        "tenant_id", "invocation_id", "invocation_version", "intent_sha256",
    ))
    assert isinstance(tenant, UUID) and isinstance(invocation_id, UUID)
    assert isinstance(version, int) and isinstance(intent, str)
    return tenant, invocation_id, version, intent


def _params(scope: _Scope) -> dict[str, UUID | int | str | bytes]:
    """参数为四元精确键；返回函数及投影参数；非法摘要触发 ValueError。"""
    tenant, invocation, version, intent = scope
    return {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent,
            "intent_bytes": bytes.fromhex(intent)}


def _assert_sql_error(
    conn: Connection, scope: _Scope, state: str, message: str, *, detail: str | None = None, rows: str = "[]",
) -> None:
    """参数为连接、键及错误标识；实调 SQL 并验证保存点恢复；错误码失配抛断言。"""
    with pytest.raises(DBAPIError) as caught, conn.begin_nested():
        conn.execute(_IMPORT, {**_params(scope), "rows": rows})
    assert isinstance(caught.value.orig, PgError)
    assert caught.value.orig.sqlstate == state
    assert message in str(caught.value.orig)
    if detail is not None:
        assert caught.value.orig.diag.message_detail == detail
    assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1


def test_p14_p15_p16_function_and_write_privileges(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """参数为独占库；验证函数和列 ACL 的实际主体及两条 42501 行为；失配抛断言。"""
    admin, _ = shadow_v6_pg
    with admin.connect() as conn, conn.begin() as transaction:
        research_parent.install_fixture_research_routines(conn)
        _install_legacy(conn)
        _install_candidate(conn)
        _install_import(conn)
        owner, security, config = conn.execute(text("""
            SELECT r.rolname,p.prosecdef,p.proconfig FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner
            WHERE p.oid=CAST(:function AS regprocedure)
        """), {"function": _FUNCTION}).one()
        assert (owner, security) == ("dayu_platform_function_owner", True)
        assert set(config) == {"search_path=pg_catalog, dayu_platform", "row_security=on"}
        function_acl = conn.execute(text("""
            SELECT a.grantee::regrole::text,a.privilege_type FROM pg_proc p,
                   LATERAL aclexplode(p.proacl) a
            WHERE p.oid=CAST(:function AS regprocedure)
        """), {"function": _FUNCTION}).all()
        assert set(function_acl) == {(owner, "EXECUTE"), ("dayu_platform_app", "EXECUTE")}
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_audit")
        _assert_sql_error(conn, (uuid4(), uuid4(), 1, "a" * 64), "42501", "permission denied")
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        attributes = conn.execute(text("""
            SELECT rolcanlogin,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls,
                   (SELECT count(*) FROM pg_auth_members m WHERE m.roleid=r.oid OR m.member=r.oid)
            FROM pg_roles r WHERE rolname='dayu_platform_function_owner'
        """)).one()
        assert tuple(attributes) == (False,False,False,False,False,False,False,0)
        insert_acl = conn.execute(text("""
            SELECT attname,ARRAY(SELECT x.grantee::regrole::text FROM aclexplode(a.attacl) x
                                 WHERE x.privilege_type='INSERT' ORDER BY x.grantee)
            FROM pg_attribute a WHERE attrelid='dayu_platform.model_provider_request_receipts'::regclass
                AND attnum>0 AND NOT attisdropped ORDER BY attnum
        """)).all()
        assert len(insert_acl) == 21
        assert all(grantees == [owner] for _, grantees in insert_acl)
        assert conn.exec_driver_sql("""
            SELECT count(*) FROM pg_class c,LATERAL aclexplode(c.relacl) x
            WHERE c.oid='dayu_platform.model_provider_request_receipts'::regclass
              AND x.grantee='dayu_platform_app'::regrole
              AND x.privilege_type IN ('INSERT','UPDATE','DELETE','TRUNCATE')
        """).scalar_one() == 0
        _set_app(conn, uuid4())
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(text(f"""INSERT INTO dayu_platform.model_provider_request_receipts ({_INSERT_COLUMNS})
                VALUES (:tenant,:invocation,1,repeat('a',64),0,0,'SEND_INTENT','SEND_INTENT','NO_USAGE_YET',
                    1,repeat('a',64),repeat('a',64),repeat('a',64),repeat('a',64),repeat('a',64),
                    'NOT_OBSERVED',NULL,repeat('a',64),decode('01','hex'),repeat('a',64),clock_timestamp())"""),
                         {"tenant": uuid4(), "invocation": uuid4()})
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "42501"
        print(dumps({"P14_owner": owner, "P14_security_definer": security, "P14_config": config,
                     "P15_acl": [tuple(row) for row in function_acl], "P15_audit_sqlstate": "42501",
                     "P16_insert_acl": [tuple(row) for row in insert_acl], "P16_app_insert_sqlstate": denied.value.orig.sqlstate},
                    ensure_ascii=False))
        transaction.rollback()


def test_p01_to_p08_p10_p11_p13_p17_p18_rollback(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为独占库及补丁；未提交源链验证导入、重放、RLS、漂移和外层回滚；失配抛断言。"""
    admin, app = shadow_v6_pg
    with admin.connect() as conn, conn.begin() as transaction:
        scope = _seed_uncommitted_chain(conn, admin, app, monkeypatch)
        tenant, invocation, version, intent = scope
        _install_legacy(conn)
        _install_candidate(conn)
        _install_import(conn)
        _set_app(conn, tenant)
        _assert_sql_error(conn, scope, "55000", "Q32_SOURCE_INTEGRITY")
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        _retain_consumed_fixture(conn, tenant, invocation)
        _set_app(conn, uuid4())
        _assert_sql_error(conn, scope, "42501", "Q32_TENANT_MISMATCH")
        conn.exec_driver_sql("RESET app.tenant_id")
        _assert_sql_error(conn, scope, "42501", "Q32_TENANT_MISMATCH")
        _set_app(conn, tenant)
        assert _physical(conn, scope) == []
        # P5：安装后撤销唯一 INSERT 权限，函数必须传播真实 42501 且不留行。
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        conn.exec_driver_sql(f"REVOKE INSERT ({_INSERT_COLUMNS}) ON dayu_platform.model_provider_request_receipts FROM dayu_platform_function_owner")
        _set_app(conn, tenant)
        with pytest.raises(ProviderLifecycleSourceError) as denied:
            import_success_provider_lifecycle_receipts(conn, *scope)
        assert isinstance(denied.value.__cause__, DBAPIError)
        assert isinstance(denied.value.__cause__.orig, PgError)
        assert denied.value.__cause__.orig.sqlstate == "42501"
        assert _physical(conn, scope) == []
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        conn.exec_driver_sql(f"GRANT INSERT ({_INSERT_COLUMNS}) ON dayu_platform.model_provider_request_receipts TO dayu_platform_function_owner")
        _set_app(conn, tenant)
        conn.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant).upper()})
        imported = import_success_provider_lifecycle_receipts(conn, *scope)
        assert imported.disposition == "INSERTED"
        raw = conn.execute(_LIFECYCLE_PROJECTION, _params(scope)).mappings().one()["envelope_bytes"]
        history = parse_receipt_set_v1(parse_run_outcome_envelope_v1(raw).lifecycle_receipt_set_canonical_bytes)
        assert imported.lifecycle_count == len(history.entries) > 1
        before = _physical(conn, scope)
        assert len(before) == imported.lifecycle_count
        assert import_success_provider_lifecycle_receipts(conn, *scope).disposition == "REPLAYED"
        assert _physical(conn, scope) == before
        _assert_insert_subtransactions(conn, scope)
        _set_app(conn, uuid4())
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert conn.execute(_READ, _params(scope)).all() == []
        _set_app(conn, tenant)
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        with conn.begin_nested() as drift:
            conn.execute(text("""UPDATE dayu_platform.model_provider_request_receipts SET raw_receipt_bytes='\\x01'
                WHERE tenant_id=:tenant AND invocation_id=:invocation AND lifecycle_ordinal=0"""), _params(scope))
            physical = _physical(conn, scope)
            _set_app(conn, tenant)
            with pytest.raises(ProviderLifecycleSourceError):
                import_success_provider_lifecycle_receipts(conn, *scope)
            assert _physical(conn, scope) == physical
            drift.rollback()
        transaction.rollback()
    with admin.connect() as observer:
        assert observer.execute(_READ_PHYSICAL, _params(scope)).all() == []
        assert observer.exec_driver_sql("SELECT count(*) FROM dayu_platform.agent_research_invocations").scalar_one() == 0


def _assert_insert_subtransactions(conn: Connection, scope: _Scope) -> None:
    """参数为已导入源的事务和键；验证真实函数唯一冲突、摘要拒绝及回读漂移无部分写入；失配抛断言。"""
    before = _physical(conn, scope)
    with conn.begin_nested() as scratch:
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        payload = conn.execute(text("""SELECT jsonb_agg(to_jsonb(r) ORDER BY lifecycle_ordinal)::text
            FROM dayu_platform.model_provider_request_receipts r
            WHERE tenant_id=:tenant AND invocation_id=:invocation"""), _params(scope)).scalar_one()
        assert isinstance(payload, str)
        conn.execute(text("""DELETE FROM dayu_platform.model_provider_request_receipts
            WHERE tenant_id=:tenant AND invocation_id=:invocation"""), _params(scope))
        _set_app(conn, scope[0])
        xid = conn.exec_driver_sql("SELECT pg_current_xact_id()::text").scalar_one()
        # 先成功插入完整历史，再因重复末行发生唯一冲突，函数子事务必须撤销所有行。
        candidates = loads(payload)
        _assert_sql_error(conn, scope, "23505", "Q32_ROW_CONFLICT", rows=dumps([*candidates, candidates[-1]]))
        assert _physical(conn, scope) == []
        assert conn.exec_driver_sql("SELECT pg_current_xact_id()::text").scalar_one() == xid
        for projected in (
            candidates[:-1],
            [{**candidates[0], "usage_classification": "TERMINAL_USAGE"}, *candidates[1:]],
            [{**candidates[0], "host_manifest_root_sha256": "0" * 64}, *candidates[1:]],
            [{**candidates[0], "raw_receipt_bytes": "AAEAAQ=="}, *candidates[1:]],
        ):
            _assert_sql_error(conn, scope, "55000", "Q32_SOURCE_INTEGRITY", rows=dumps(projected))
            assert _physical(conn, scope) == []
        conn.exec_driver_sql("SET LOCAL ROLE NONE")
        conn.exec_driver_sql("""CREATE FUNCTION pg_temp.q32_test_readback_drift() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN NEW.occurred_at:=NEW.occurred_at+interval '1 microsecond';
            RETURN NEW; END $$;
            CREATE TRIGGER q32_test_readback_drift BEFORE INSERT ON dayu_platform.model_provider_request_receipts
            FOR EACH ROW EXECUTE FUNCTION pg_temp.q32_test_readback_drift()""")
        _set_app(conn, scope[0])
        _assert_sql_error(conn, scope, "55000", "Q32_READBACK_DRIFT", rows=payload)
        assert _physical(conn, scope) == []
        assert conn.exec_driver_sql("SELECT pg_current_xact_id()::text").scalar_one() == xid
        scratch.rollback()
    assert _physical(conn, scope) == before


@pytest.mark.parametrize("mode", ["REPEATABLE READ", "SERIALIZABLE", "READ ONLY", "replica"])
def test_p01_p19_transaction_modes(shadow_v6_pg: tuple[Engine, Engine], mode: str) -> None:
    """参数为临时实例与模式；实测 SQL 25001 且事务可回滚；失配抛断言。"""
    admin, _ = shadow_v6_pg
    with admin.begin() as conn:
        research_parent.install_fixture_research_routines(conn)
        _install_legacy(conn)
        _install_candidate(conn)
        _install_import(conn)
    scope = (uuid4(), uuid4(), 1, "a" * 64)
    with admin.connect() as conn, conn.begin() as transaction:
        if mode in ("REPEATABLE READ", "SERIALIZABLE", "READ ONLY"):
            conn.exec_driver_sql(f"SET TRANSACTION ISOLATION LEVEL {mode}" if mode != "READ ONLY" else "SET TRANSACTION READ ONLY")
        else:
            conn.exec_driver_sql("SET LOCAL session_replication_role=replica")
        _set_app(conn, scope[0])
        _assert_sql_error(conn, scope, "25001", "Q32_TX_MODE")
        transaction.rollback()


@pytest.mark.parametrize("with_response", [False, True], ids=["four-receipts", "five-receipts"])
def test_p10_variable_lifecycle_count(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, with_response: bool,
) -> None:
    """参数为隔离引擎、补丁和合法历史形状；验证四或五条原回执；失败抛断言。"""
    admin, app = shadow_v6_pg
    with admin.connect() as conn, conn.begin() as transaction:
        scope = _seed_uncommitted_chain(conn, admin, app, monkeypatch, with_response=with_response)
        _install_legacy(conn)
        _install_candidate(conn)
        _install_import(conn)
        _retain_consumed_fixture(conn, scope[0], scope[1])
        _set_app(conn, scope[0])
        source = conn.execute(_LIFECYCLE_PROJECTION, _params(scope)).mappings().one()
        history = parse_receipt_set_v1(parse_run_outcome_envelope_v1(source["envelope_bytes"]).lifecycle_receipt_set_canonical_bytes)
        imported = import_success_provider_lifecycle_receipts(conn, *scope)
        assert imported.lifecycle_count == len(history.entries) == (5 if with_response else 4)
        assert len(_physical(conn, scope)) == len(history.entries)
        transaction.rollback()


@pytest.mark.parametrize("failure", ["not-consumed", "not-result", "not-usable"])
def test_p04_p18_source_preconditions(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    """参数为隔离引擎、补丁及源反例；实调 SQL 拒绝并无残留；失配抛断言。"""
    admin, app = shadow_v6_pg
    with admin.connect() as conn, conn.begin() as transaction:
        scope = _seed_uncommitted_chain(conn, admin, app, monkeypatch, success=failure != "not-result")
        _install_legacy(conn)
        _install_candidate(conn)
        _install_import(conn)
        if failure != "not-consumed":
            _retain_consumed_fixture(conn, scope[0], scope[1])
        if failure == "not-usable":
            assert conn.execute(text("""UPDATE dayu_platform.agent_research_invocation_results
                SET consumption_disposition='AUDIT_ONLY_DEADLINE'
                WHERE tenant_id=:tenant AND invocation_id=:invocation"""), _params(scope)).rowcount == 1
        _set_app(conn, scope[0])
        _assert_sql_error(conn, scope, "55000", "Q32_SOURCE_INTEGRITY", detail="Q32_PRECONDITIONS")
        assert _physical(conn, scope) == []
        transaction.rollback()



def _install_binding_source(conn: Connection, scope: _Scope, *, install_reader: bool = True) -> None:
    """安装原消费表、可选受限读取函数及满足物理约束的合成绑定。

    Args:
        conn: 持有外层回滚边界的隔离 PostgreSQL 事务。
        scope: 合成调用的 tenant、invocation、version 与 intent 精确键。
        install_reader: 是否同时安装 O20 提供的 Q32 受限读取函数。
    Returns:
        无。
    Raises:
        DBAPIError: 任一 DDL、约束行或授权安装失败。

    使用原表的域、完整外键、摘要 CHECK 和 RLS；合成绑定不代表通过 Host 来源认证。
    """
    source = _O20_ASSETS / "staged-o20-consumed-send-intent-binding.sql"
    conn.exec_driver_sql("CREATE SCHEMA staged_o20_b1")
    conn.exec_driver_sql("CREATE ROLE staged_o20_job_recovery NOLOGIN NOINHERIT")
    conn.exec_driver_sql("CREATE ROLE staged_o20_host_relay NOLOGIN NOINHERIT")
    conn.exec_driver_sql(source.read_text().split("CREATE TRIGGER deny_change", 1)[0],
                         execution_options={"no_parameters": True})
    conn.exec_driver_sql("""GRANT SELECT ON dayu_platform.staged_o20_consumed_send_intent_bindings_v1
        TO dayu_platform_function_owner""")
    if install_reader:
        conn.exec_driver_sql(
            (_O20_ASSETS / "staged-o20-q32-binding-reader.sql").read_text(),
            execution_options={"no_parameters": True},
        )
    raw = conn.execute(_LIFECYCLE_PROJECTION, _params(scope)).mappings().one()["envelope_bytes"]
    history = parse_receipt_set_v1(parse_run_outcome_envelope_v1(raw).lifecycle_receipt_set_canonical_bytes)
    leaf = history.entries[0]
    event = b"synthetic Q32 direct-entry binding event"
    params = {**_params(scope), "event": event, "event_sha": sha256(event).hexdigest(),
              "leaf": encode_run_provider_receipt_v1(leaf.receipt), "leaf_sha": leaf.receipt_sha256}
    conn.execute(text("""INSERT INTO dayu_platform.agent_research_invocation_events
        VALUES (:tenant,:invocation,:version,:intent,2,'DISPATCHED',:event,:event_sha,clock_timestamp())"""), params)
    conn.execute(text("""INSERT INTO dayu_platform.staged_o20_consumed_send_intent_bindings_v1
        VALUES (:tenant,:invocation,:version,:intent,2,:event_sha,
                repeat('a',64),repeat('b',64),repeat('c',64),1,repeat('d',64),
                repeat('e',64),repeat('f',64),1,repeat('a',64),0,0,repeat('b',64),:leaf,:leaf_sha)"""), params)


@pytest.mark.parametrize("install_order", ["o20-q32", "q32-o20"])
def test_p12_o20_binding_refuses_direct_import(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, install_order: str,
) -> None:
    """验证两种安装顺序均收敛到受限函数读取边界。

    Args:
        shadow_v6_pg: 临时 PostgreSQL 的管理与应用引擎。
        monkeypatch: 让来源夹具复用当前事务的补丁工具。
        install_order: O20→Q32 或 Q32→O20 的安装顺序。
    Returns:
        无。
    Raises:
        AssertionError: ACL 不同、app 能直读表、已有绑定未回滚候选或连接失效。
    """
    admin, app = shadow_v6_pg
    with admin.connect() as conn, conn.begin() as transaction:
        scope = _seed_uncommitted_chain(conn, admin, app, monkeypatch)
        _install_legacy(conn)
        _install_candidate(conn)
        _retain_consumed_fixture(conn, scope[0], scope[1])
        if install_order == "o20-q32":
            _install_binding_source(conn, scope)
            _install_import(conn)
        else:
            _install_import(conn)
            _install_binding_source(conn, scope)
        _set_app(conn, scope[0])
        acl = conn.exec_driver_sql("""
            SELECT has_table_privilege('dayu_platform_app',
                       'dayu_platform.staged_o20_consumed_send_intent_bindings_v1','SELECT'),
                   has_any_column_privilege('dayu_platform_app',
                       'dayu_platform.staged_o20_consumed_send_intent_bindings_v1','SELECT'),
                   has_function_privilege('dayu_platform_app',
                       'dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)','EXECUTE')
        """).one()
        assert tuple(acl) == (False, False, True)
        reader = text("""SELECT * FROM dayu_o20_api.read_consumed_send_intent_binding_v1(
            :tenant,:invocation,:version,:intent)""")
        assert len(conn.execute(reader, _params(scope)).one()) == 17
        with pytest.raises(DBAPIError) as wrong_tenant, conn.begin_nested():
            conn.execute(reader, {**_params(scope), "tenant": uuid4()}).all()
        assert isinstance(wrong_tenant.value.orig, PgError) and wrong_tenant.value.orig.sqlstate == "42501"
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(text("""SELECT count(*)
                FROM dayu_platform.staged_o20_consumed_send_intent_bindings_v1
                WHERE tenant_id=:tenant AND invocation_id=:invocation"""), _params(scope)).scalar_one()
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "42501"
        with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
            import_success_provider_lifecycle_receipts(conn, *scope)
        assert _physical(conn, scope) == []
        assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1
        transaction.rollback()


@pytest.mark.parametrize("partial_install", ["table-only", "function-only"])
def test_p12_partial_o20_binding_install_fails_closed(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, partial_install: str,
) -> None:
    """验证表或函数单独存在时 Q32 导入 fail closed。

    Args:
        shadow_v6_pg: 临时 PostgreSQL 的管理与应用引擎。
        monkeypatch: 让来源夹具复用当前事务的补丁工具。
        partial_install: 要构造的 table-only 或 function-only 残缺形状。
    Returns:
        无。
    Raises:
        AssertionError: 残缺安装未拒绝、候选未回滚或连接不可继续使用。
    """
    admin, app = shadow_v6_pg
    with admin.connect() as conn, conn.begin() as transaction:
        scope = _seed_uncommitted_chain(conn, admin, app, monkeypatch)
        _install_legacy(conn)
        _install_candidate(conn)
        _retain_consumed_fixture(conn, scope[0], scope[1])
        _install_import(conn)
        if partial_install == "table-only":
            _install_binding_source(conn, scope, install_reader=False)
        else:
            conn.exec_driver_sql("CREATE SCHEMA dayu_o20_api")
            conn.exec_driver_sql("""CREATE FUNCTION dayu_o20_api.read_consumed_send_intent_binding_v1(
                uuid,uuid,bigint,text) RETURNS integer LANGUAGE sql AS 'SELECT 1'""")
        _set_app(conn, scope[0])
        with pytest.raises(ProviderLifecycleSourceError, match=_CONFLICT):
            import_success_provider_lifecycle_receipts(conn, *scope)
        assert _physical(conn, scope) == []
        assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1
        transaction.rollback()
