"""用原公开执行入口验证新旧 BUY 部署配置、真实账本和确认丢失恢复。"""

from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobCompletion, JobLeaseHandle, parse_canonical_document
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_admission_deployment_pin as deployment
from tests.integration.investment import test_b0_buy_admission_fill_combined as combined
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = admission._PLAN / "buy-combined-deployment-pin.sql"
_PIN = "e8b24745629bcff85a15be12b95465229933d7a8f35fd0c77e181a6a11d89989"
_COMBINED_BODY_SHA = "7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517"
_INVALID = "SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID"
_LEAF = "dayu_shadow_execution._buy_fill_state_root_v1(text,jsonb,json)"
_DISPATCH = "dayu_shadow_execution._dispatch_deployed_buy_producer_v1(uuid,uuid,uuid,uuid,bigint)"
_ACK = "synthetic public combined BUY commit acknowledgement loss"
_EXECUTE = text(
    f"SELECT pg_catalog.to_jsonb(p)-'prosrc' FROM pg_catalog.pg_proc p WHERE p.oid='{deployment._EXECUTE}'::regprocedure"
)
_CLAIM = text("""
    SELECT job_run_id,id,fence,claimed_at,lease_expires_at
    FROM dayu_platform.job_attempts WHERE (tenant_id,id)=(:tenant,:attempt)
""")


def _install(admin: Engine) -> None:
    """安装公开部署路由，确认原 v6 入口身份及权限未变。"""
    combined._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            """
            DO $fixture$
            DECLARE entry regprocedure;
            BEGIN
                FOR entry IN SELECT p.oid::regprocedure FROM pg_catalog.pg_proc p
                    WHERE p.pronamespace='dayu_shadow_execution'::regnamespace
                      AND pg_catalog.starts_with(p.proname::text,'_fixture_') LOOP
                    EXECUTE pg_catalog.format('DROP FUNCTION %s',entry);
                END LOOP;
            END;
            $fixture$;
        """,
            execution_options=archive._NO_PARAMETERS,
        )
        original = conn.execute(_EXECUTE).scalar_one()
        conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(_EXECUTE).scalar_one() == original
        assert not conn.execute(
            text("SELECT pg_catalog.has_function_privilege('dayu_platform_app',:signature,'EXECUTE')"),
            {"signature": f"{combined._PRIVATE}(uuid,uuid,uuid,uuid,bigint)"},
        ).scalar_one()


def _lease(conn: Connection, claim: Row) -> JobLeaseHandle:
    """从真实当前 attempt 构造同一领取句柄，保留私有 token。"""
    attempt = conn.execute(_CLAIM, claim).mappings().one()
    raw = claim["lease_token"]
    assert isinstance(raw, str)
    return JobLeaseHandle(
        TenantId(str(claim["tenant"])),
        attempt["job_run_id"],
        attempt["id"],
        attempt["fence"],
        raw,
        attempt["claimed_at"],
        attempt["lease_expires_at"],
    )


def test_public_admission_replay_keeps_its_bound_mode_after_combined_activation(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """旧配置绑定在新版本激活后仍重放原准入结果。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", deployment._BODY_SHA)
    claim, captures, old_config_sha = locked._issued_locked_capture(admin, app)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        original = conn.execute(admission._CALL, claim).scalar_one()
    assert original["replayed"] is False and len(original["effects"]) == len(original["transactions"]) == 1
    before = fill._snapshot(admin)
    assert not before[fill._RETAINED]

    tenant = claim["tenant"]
    document, identities = captures["document"], captures["identities"]
    assert isinstance(tenant, UUID) and isinstance(document, dict) and isinstance(identities, list)
    producer = document["producer"]
    assert isinstance(producer, dict)
    new_document = {**document, "producer": {**producer, "body_sha256": _COMBINED_BODY_SHA}}
    monkeypatch.setattr(config, "_BODY", _COMBINED_BODY_SHA)
    with binding._publisher_engine(admin) as (publisher, login):
        with admin.begin() as conn:
            candidate = binding._release(conn, tenant, login, new_document, version=2)
            assert isinstance(candidate["config_hash"], str) and candidate["config_hash"] != old_config_sha
            for identity in identities:
                assert isinstance(identity, dict)
                sources._approve(conn, tenant, candidate["config_hash"], identity)
            lease = _lease(conn, claim)
        with publisher.begin() as conn:
            binding._scope_publisher(conn, candidate)
            conn.execute(binding._PUBLISH, candidate).one()
            conn.execute(binding._ACTIVATE, binding._activate_params(candidate, expected=(1, 1, 1))).one()
    worker_scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-fill-source-selection").to_scope()
    PostgresJobStore(create_platform_session_factory(app)).heartbeat(worker_scope, lease)
    after_activation = fill._snapshot(admin)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(admission._CALL, claim).scalar_one() == {**original, "replayed": True}
    assert fill._snapshot(admin) == after_activation
    assert not after_activation[fill._RETAINED]
    with admin.connect() as conn:
        bound = conn.execute(
            text("""
            SELECT b.config_version,b.config_hash,c.is_current
            FROM dayu_fill_control.request_config_binding_v1 b
            JOIN dayu_fill_control.producer_config_v1 c
                USING (tenant_id,producer_rule_version,config_version,config_hash)
            WHERE (b.tenant_id,b.request_id)=(:tenant,:request)
        """),
            claim,
        ).one()
        assert bound == (1, old_config_sha, False)


def test_public_combined_buy_rejects_catalog_drift_and_replays_original_result_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """公开组合入口拒绝定义和权限漂移，保持原领取和规范结果。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", _COMBINED_BODY_SHA)
    with admin.connect() as conn:
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    due = stamp + timedelta(days=1)
    claim, _, _ = locked._issued_locked_capture(admin, app, next_open=due, source_callback=seed_buy_fill_unit_policy)
    tenant = claim["tenant"]
    assert isinstance(tenant, UUID)
    worker_scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-fill-source-selection").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    with admin.begin() as conn:
        lease = _lease(conn, claim)
        o15._seed_pending_job_definition(conn, tenant, UUID(int=1), due, due + timedelta(seconds=30))
        knowledge_scope = dict(
            conn.execute(
                text("""
            SELECT tenant_id,experiment_id,experiment_version,experiment_config_sha256
            FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
        """),
                claim,
            )
            .mappings()
            .one()
        )
        head, _ = o15.seed_settlement_knowledge_genesis(conn, knowledge_scope)
        o15._insert(conn, "settlement_knowledge_heads", head)
        original, body = deployment._source(conn, _LEAF)
        dispatcher, dispatcher_body = deployment._source(conn, _DISPATCH)
    before = fill._snapshot(admin)

    assert original.count(body) == 1
    assert dispatcher.count(dispatcher_body) == 1
    for change, restore in (
        (original.replace(body, body + "\n-- synthetic catalog drift\n"), original),
        (dispatcher.replace(dispatcher_body, dispatcher_body + "\n-- synthetic dispatcher drift\n"), dispatcher),
        (
            f"GRANT EXECUTE ON FUNCTION {_LEAF} TO dayu_platform_app",
            f"REVOKE EXECUTE ON FUNCTION {_LEAF} FROM dayu_platform_app",
        ),
        (
            f"ALTER TABLE {fill._RETAINED} NO FORCE ROW LEVEL SECURITY",
            f"ALTER TABLE {fill._RETAINED} FORCE ROW LEVEL SECURITY",
        ),
    ):
        lease = store.heartbeat(worker_scope, lease).claim.lease
        with admin.begin() as conn:
            conn.exec_driver_sql(change, execution_options=archive._NO_PARAMETERS)
        try:
            v6._assert_rejected(app, admission._CALL, claim, "55000", _INVALID)
            assert fill._snapshot(admin) == before
        finally:
            with admin.begin() as conn:
                conn.exec_driver_sql(restore, execution_options=archive._NO_PARAMETERS)

    token = claim["lease_token"]
    assert isinstance(token, str)
    wrong = ("1" if token[0] == "0" else "0") + token[1:]
    v6._assert_rejected(app, admission._CALL, {**claim, "lease_token": wrong}, "55000", "SHADOW_CLAIM_LOST")
    assert fill._snapshot(admin) == before
    lease = store.heartbeat(worker_scope, lease).claim.lease

    real_commit = app.dialect.do_commit
    with app.connect() as conn:
        writer = conn.connection.driver_connection

        def commit_then_drop_ack(connection: PoolProxiedConnection) -> None:
            """先提交公开入口实际事务，再向指定连接丢失确认。"""
            real_commit(connection)
            if connection.driver_connection is writer:
                raise OSError(_ACK)

        transaction = conn.begin()
        v6._tenant(conn, claim)
        result = conn.execute(admission._CALL, claim).scalar_one()
        assert result["replayed"] is False
        assert [entry["economic_commit_ordinal"] for entry in result["effects"]] == [2, 3]
        assert [
            (tx["economic_commit_ordinal"], tx["economic_transaction_ordinal"]) for tx in result["transactions"]
        ] == [
            (2, 0),
            (3, 0),
            (3, 1),
            (3, 2),
        ]
        raw = bytes.fromhex(result["result_bytes"].removeprefix("\\x"))
        payload = loads(raw)
        assert codec._canonical(payload) == raw and sha256(raw).hexdigest() == result["result_sha256"]
        assert payload["effects"] == result["effects"] and payload["transactions"] == result["transactions"]
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_drop_ack)
            with pytest.raises(OSError, match=_ACK):
                transaction.commit()
        conn.invalidate()
    app.dispose()

    lease = store.heartbeat(worker_scope, lease).claim.lease
    after = fill._snapshot(admin)
    assert len(after[admission._RETAINED]) == len(after[fill._RETAINED]) == 1
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.connection.driver_connection is not writer
        assert conn.execute(admission._CALL, claim).scalar_one() == {**result, "replayed": True}
    assert fill._snapshot(admin) == after

    lease = store.heartbeat(worker_scope, lease).claim.lease
    completion = JobCompletion(
        result=parse_canonical_document(
            raw.decode("utf-8"),
            schema_name="shadow_execution_result.v1",
            schema_version=1,
        )
    )
    receipt = store.complete(worker_scope, lease, completion)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result == completion.result
    assert receipt.attempt_id == lease.attempt_id and receipt.job_id == lease.job_id
    v6._assert_rejected(app, admission._CALL, claim, "55000", "SHADOW_CLAIM_LOST")
    assert fill._snapshot(admin) == after


def test_public_buy_rejects_approved_but_unregistered_producer_body(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """发布审批与部署身份分开，未知摘要无法进入经济写入。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", "f" * 64)
    claim, _, _ = locked._issued_locked_capture(admin, app)
    before = fill._snapshot(admin)
    v6._assert_rejected(app, admission._CALL, claim, "55000", _INVALID)
    assert fill._snapshot(admin) == before
