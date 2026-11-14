"""真实合成 ADMISSION 后以同一受限领取提交 FILL 并核对 ACK 恢复。"""

from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID

import pytest
from psycopg import Error
from sqlalchemy import Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import JobLeaseHandle
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_admission_deployment_pin as deployment
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_pre_e as pre_e
from tests.integration.investment import test_b0_buy_fill_t1_plan as t1
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment import test_b0_staged_o14_t1_parent as staged_o14
from tests.integration.investment import test_b0_staged_o15_t1_obligation as staged_o15
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_RETAINED = "dayu_shadow_execution.buy_fill_replay_v1"
_BRIDGE = "dayu_shadow_execution._fixture_execute_buy_fill"
_PRIVATE = "dayu_shadow_execution._execute_locked_buy_fill_v1"
_CALL = text(f"SELECT {_BRIDGE}({preflight._ARGS})")
_ACK = "synthetic FILL commit acknowledgement loss"
_ABORT = "SYNTHETIC_FILL_AFTER_CAS_ABORT"
_FILES = (
    (t1._PLAN, t1._PIN),
    (admission._PLAN / "buy-fill-ledger-plan.sql", "1bd89cbe54649684ef63ca333bd8fd56edbb6bc5c4a8f2e75edce330a677201e"),
    (admission._PLAN / "buy-fill-t1-detached.sql", "4f240f251ba43a3ae1bcfc7a52030d3ecc8d8f8e86bd9fc24a7a609303bde2f3"),
    (
        admission._PLAN / "buy-fill-native-transitions.sql",
        "fcac29c1bd5d35416f1235eb3790793959349cb93ce83a00d64a7c59fea1b025",
    ),
    (
        admission._PLAN / "buy-fill-child-manifest.sql",
        "7bddf01500bc7b6256ad6d6237693d6e5ee59f3b389143d2a478c1e85a124d9d",
    ),
    (admission._PLAN / "buy-fill-write.sql", "d055665c37cfbfdf7c2cb1ec1befd0b79a076d512050d2e57d4479b8601771ab"),
)
_TABLES = (
    *admission._TABLES,
    _RETAINED,
    "dayu_platform.shadow_fills",
    "dayu_platform.shadow_fee_accruals",
    "dayu_platform.shadow_settlement_obligations",
    "dayu_platform.shadow_settlement_obligation_events",
    "dayu_platform.settlement_knowledge_commits",
    "dayu_platform.settlement_knowledge_heads",
)


def _install(admin: Engine) -> None:
    """安装隔离 FILL 及原 staged O14/O15，SHA 或权限漂移时抛异常。"""
    pre_e._install(admin)
    staged_o14.install_staged_o14_fixture(admin)
    staged_o15._install(admin)
    with admin.begin() as conn:
        for path, pin in _FILES:
            conn.exec_driver_sql(codec._pinned(path, pin).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(
            f"""
            GRANT UPDATE (head_knowledge_commit_ordinal,head_knowledge_manifest_root_sha256,
                          head_knowledge_commit_sha256,row_version,updated_at)
                ON dayu_platform.settlement_knowledge_heads TO {v6._OWNER};
            GRANT UPDATE (row_version) ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT INSERT ON dayu_platform.settlement_knowledge_commits,dayu_platform.shadow_settlement_obligation_events
                TO {v6._OWNER};
            GRANT UPDATE (event_sha256) ON dayu_platform.shadow_settlement_obligation_events TO {v6._OWNER};
            CREATE FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $$
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1($1,$2,$3,$4,$5,$6);
                PERFORM dayu_shadow_execution._assert_deployed_buy_producer_v1($1,$2);
                RETURN pg_catalog.to_jsonb({_PRIVATE}($1,$2,$3,$4,$5));
            END;
            $$;
            ALTER FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} TO dayu_platform_app;
        """,
            execution_options=archive._NO_PARAMETERS,
        )


def _snapshot(admin: Engine) -> dict[str, tuple[str, ...]]:
    """以独立连接读取实际相关人口，读失败时传播数据库异常。"""
    with admin.connect() as conn:
        return {
            name: tuple(conn.exec_driver_sql(f"SELECT to_jsonb(t)::text FROM {name} t ORDER BY 1").scalars())
            for name in _TABLES
        }


def test_first_native_buy_fill_is_atomic_and_replays_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实提交完整合成 FILL，验证末段回滚和独立连接重放。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", deployment._BODY_SHA)
    with admin.begin() as conn:
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    due = stamp + timedelta(days=1)
    claim, _, _ = locked._issued_locked_capture(admin, app, next_open=due, source_callback=seed_buy_fill_unit_policy)
    tenant_id = TenantId(str(claim["tenant"]))
    scope = Principal(tenant_id=tenant_id, user_id="synthetic-fill-source-selection").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(admission._CALL, claim).scalar_one()["replayed"] is False
    with admin.begin() as conn:
        v6._tenant(conn, claim)
        attempt = (
            conn.execute(
                text("""
            SELECT job_run_id,id,fence,claimed_at,lease_expires_at
            FROM dayu_platform.job_attempts WHERE (tenant_id,id)=(:tenant,:attempt)
        """),
                claim,
            )
            .mappings()
            .one()
        )
        raw_token = claim["lease_token"]
        assert isinstance(raw_token, str)
        lease = JobLeaseHandle(
            tenant_id,
            attempt["job_run_id"],
            attempt["id"],
            attempt["fence"],
            raw_token,
            attempt["claimed_at"],
            attempt["lease_expires_at"],
        )
        o15._seed_pending_job_definition(conn, claim["tenant"], UUID(int=1), due, due + timedelta(seconds=30))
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
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION dayu_shadow_execution._fixture_fail_fill_retain() RETURNS trigger LANGUAGE plpgsql
            AS $$BEGIN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='{_ABORT}'; END;$$;
            CREATE TRIGGER fixture_fail_fill_retain BEFORE INSERT ON {_RETAINED}
            FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._fixture_fail_fill_retain();
        """,
            execution_options=archive._NO_PARAMETERS,
        )
    before = _snapshot(admin)
    with pytest.raises(DBAPIError) as failed, app.begin() as conn:
        v6._tenant(conn, claim)
        conn.execute(_CALL, claim).one()
    error = failed.value.orig
    assert isinstance(error, Error)
    assert (error.sqlstate, error.diag.message_primary) == ("23514", _ABORT), error.diag.context
    assert _snapshot(admin) == before
    with admin.begin() as conn:
        conn.exec_driver_sql(f"DROP TRIGGER fixture_fail_fill_retain ON {_RETAINED}")
    lease = store.heartbeat(scope, lease).claim.lease

    real_commit = app.dialect.do_commit
    with app.connect() as conn:
        writer = conn.connection.driver_connection

        def commit_then_drop_ack(connection: PoolProxiedConnection) -> None:
            """先完成真实提交，再只对首连接抛确认丢失。"""
            real_commit(connection)
            if connection.driver_connection is writer:
                raise OSError(_ACK)

        tx = conn.begin()
        v6._tenant(conn, claim)
        result = conn.execute(_CALL, claim).scalar_one()
        assert result["replayed"] is False and len(result["transactions"]) == 3
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_drop_ack)
            with pytest.raises(OSError, match=_ACK):
                tx.commit()
        conn.invalidate()
    app.dispose()
    lease = store.heartbeat(scope, lease).claim.lease
    after = _snapshot(admin)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.connection.driver_connection is not writer
        assert conn.execute(_CALL, claim).scalar_one() == {**result, "replayed": True}
    assert _snapshot(admin) == after
    with admin.begin() as conn:
        row = (
            conn.execute(
                text(f"""
            SELECT (r.result).result_bytes AS result_bytes,(r.economic_anchor).economic_commit_ordinal AS ordinal,
                   (r.lot_observation).subject_kind AS subject,c.balance_minor,c.reserved_minor,o.state,
                   a.state AS reservation_state,q.state AS checkpoint_state,s.obligation_id,s.economic_state,s.original_available_at
            FROM {_RETAINED} r
            JOIN dayu_platform.shadow_cash_accounts c ON c.tenant_id=r.tenant_id
            JOIN dayu_platform.shadow_orders o ON o.tenant_id=r.tenant_id
            JOIN dayu_platform.shadow_reservations a ON a.tenant_id=r.tenant_id
            JOIN dayu_platform.unit_arm_continuation_checkpoints q ON q.tenant_id=r.tenant_id
            JOIN dayu_platform.shadow_settlement_obligations s ON s.tenant_id=r.tenant_id
            WHERE (r.tenant_id,r.request_id)=(:tenant,:request)
        """),
                claim,
            )
            .mappings()
            .one()
        )
        assert sha256(row["result_bytes"]).hexdigest() == result["result_sha256"]
        assert (row["ordinal"], row["subject"], row["balance_minor"], row["reserved_minor"]) == (3, "LOT", 726, 0)
        assert (row["state"], row["reservation_state"], row["checkpoint_state"], row["economic_state"]) == (
            "FILLED",
            "CONSUMED",
            "FILLED_SETTLEMENT_PENDING",
            "PENDING_T1",
        )
        assert row["original_available_at"] == due
        staged_o15._assert_pending_commit(conn, {"tenant_id": claim["tenant"], "obligation_id": row["obligation_id"]})

    for table, column, predicate, value in (
        ("shadow_order_events", "event_bytes", "event_kind='FILLED'", b"synthetic changed event bytes"),
        ("shadow_settlement_obligation_events", "deadline_at", "event_kind='CREATED'", due + timedelta(seconds=10)),
    ):
        with admin.begin() as conn:
            original = conn.execute(
                text(f"""
                SELECT {column} FROM dayu_platform.{table} WHERE tenant_id=:tenant AND {predicate}
            """),
                claim,
            ).scalar_one()
            change = text(f"UPDATE dayu_platform.{table} SET {column}=:value WHERE tenant_id=:tenant AND {predicate}")
            conn.execute(change, {"tenant": claim["tenant"], "value": value})
        try:
            lease = store.heartbeat(scope, lease).claim.lease
            changed = _snapshot(admin)
            assert changed != after
            with pytest.raises(DBAPIError) as drift, app.begin() as conn:
                v6._tenant(conn, claim)
                conn.execute(_CALL, claim).one()
            error = drift.value.orig
            assert isinstance(error, Error)
            assert (error.sqlstate, error.diag.message_primary) == ("23514", "SHADOW_BUY_FILL_WRITE_INVALID")
            assert _snapshot(admin) == changed
        finally:
            with admin.begin() as conn:
                conn.execute(change, {"tenant": claim["tenant"], "value": original})
    assert _snapshot(admin) == after
