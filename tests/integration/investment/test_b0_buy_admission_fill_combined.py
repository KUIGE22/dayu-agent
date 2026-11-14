"""验证同一受限领取内的合成准入与成交及合并提交恢复。"""

from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Engine, PoolProxiedConnection, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import JobLeaseHandle
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_admission_deployment_pin as deployment
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_PATH = admission._PLAN / "buy-admission-fill-combined.sql"
_PIN = "e0acef1b2d36ca1e9208ca9fc447e9deedeac03eb8b710dc7bf90fea8d982d5c"
_PRIVATE = "dayu_shadow_execution._execute_locked_buy_admission_fill_v1"
_BRIDGE = "dayu_shadow_execution._fixture_execute_buy_admission_fill"
_CALL = text(f"SELECT {_BRIDGE}({preflight._ARGS})")
_ACK = "synthetic combined BUY commit acknowledgement loss"
_ABORT = "SYNTHETIC_COMBINED_BUY_RETENTION_ABORT"


def _install(admin: Engine) -> None:
    """安装私有组合函数及只用于隔离数据库的原鉴权桥。"""
    fill._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(codec._pinned(_PATH, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
            SET row_security=on SET TimeZone='UTC'
            AS $$
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1($1,$2,$3,$4,$5,$6);
                -- 此测试只使用已登记 ADMISSION 配置。组合入口尚未公开或独立登记。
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
        assert not conn.execute(
            text("SELECT pg_catalog.has_function_privilege('dayu_platform_app',:signature,'EXECUTE')"),
            {"signature": f"{_PRIVATE}(uuid,uuid,uuid,uuid,bigint)"},
        ).scalar_one()


def test_combined_buy_rolls_back_both_stages_and_recovers_same_claim_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """核对原 v6 合并结果、晚段失败全量回滚和真实提交确认丢失恢复。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", deployment._BODY_SHA)
    with admin.begin() as conn:
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    due = stamp + timedelta(days=1)
    claim, _, _ = locked._issued_locked_capture(admin, app, next_open=due, source_callback=seed_buy_fill_unit_policy)
    tenant_id = TenantId(str(claim["tenant"]))
    worker_scope = Principal(tenant_id=tenant_id, user_id="synthetic-fill-source-selection").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    with admin.begin() as conn:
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
        token = claim["lease_token"]
        assert isinstance(token, str)
        lease = JobLeaseHandle(
            tenant_id,
            attempt["job_run_id"],
            attempt["id"],
            attempt["fence"],
            token,
            attempt["claimed_at"],
            attempt["lease_expires_at"],
        )
        o15._seed_pending_job_definition(conn, claim["tenant"], UUID(int=1), due, due + timedelta(seconds=30))
        scope = dict(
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
        head, _ = o15.seed_settlement_knowledge_genesis(conn, scope)
        o15._insert(conn, "settlement_knowledge_heads", head)
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION dayu_shadow_execution._fixture_fail_combined_buy_retain() RETURNS trigger
            LANGUAGE plpgsql AS $$BEGIN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='{_ABORT}'; END;$$;
            CREATE TRIGGER fixture_fail_combined_buy_retain BEFORE INSERT ON {fill._RETAINED}
            FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._fixture_fail_combined_buy_retain();
        """,
            execution_options=archive._NO_PARAMETERS,
        )

    before = fill._snapshot(admin)
    assert not before[admission._RETAINED] and not before[fill._RETAINED]
    assert not before["dayu_platform.unit_arm_continuation_checkpoints"]
    v6._assert_rejected(app, _CALL, claim, "23514", _ABORT)
    assert fill._snapshot(admin) == before
    with admin.begin() as conn:
        conn.exec_driver_sql(f"DROP TRIGGER fixture_fail_combined_buy_retain ON {fill._RETAINED}")
    lease = store.heartbeat(worker_scope, lease).claim.lease

    real_commit = app.dialect.do_commit
    with app.connect() as conn:
        writer = conn.connection.driver_connection

        def commit_then_drop_ack(connection: PoolProxiedConnection) -> None:
            """先执行真实提交，仅对调用者丢失确认。"""
            real_commit(connection)
            if connection.driver_connection is writer:
                raise OSError(_ACK)

        transaction = conn.begin()
        v6._tenant(conn, claim)
        result = conn.execute(_CALL, claim).scalar_one()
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
        doc = loads(raw)
        assert codec._canonical(doc) == raw and sha256(raw).hexdigest() == result["result_sha256"]
        assert doc["schema_name"] == "shadow_execution_result.v1" and doc["schema_version"] == 1
        assert doc["effects"] == result["effects"] and doc["transactions"] == result["transactions"]
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_drop_ack)
            with pytest.raises(OSError, match=_ACK):
                transaction.commit()
        conn.invalidate()
    app.dispose()

    store.heartbeat(worker_scope, lease)
    after = fill._snapshot(admin)
    assert len(after[admission._RETAINED]) == len(after[fill._RETAINED]) == 1
    assert len(after["dayu_platform.shadow_settlement_obligations"]) == 1
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.connection.driver_connection is not writer
        assert conn.execute(_CALL, claim).scalar_one() == {**result, "replayed": True}
    assert fill._snapshot(admin) == after

    wrong = ("1" if token[0] == "0" else "0") + token[1:]
    v6._assert_rejected(app, _CALL, {**claim, "lease_token": wrong}, "55000", "SHADOW_CLAIM_LOST")
    assert fill._snapshot(admin) == after
