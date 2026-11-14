"""用原公开 execute 验证合成首笔 BUY 全量准入、回滚和提交确认丢失恢复。"""

from hashlib import sha256
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_admission_effect_carrier as carrier
from tests.integration.investment import test_b0_buy_admission_pre_e as pre_e
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_admission_intent as ledger
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_buy_reservation_hashes as reservation
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.admission_projection_recipe_coinstall import (
    install_admission_projection_recipe_after_fill_config,
)
from tests.integration.investment.buy_admission_reservation_assertions import assert_buy_admission_reservation_chain
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PLAN = locked.funding._PLAN
_FILES = (
    (reservation._SQL, reservation._SQL_SHA),
    (ledger._LEDGER_SOURCE, ledger._LEDGER_SHA),
    (carrier._PATH, carrier._SHA),
    (_PLAN / "buy-admission-reservation-rows.sql", "64361ae74810a2a9d97193217604f3c9b4e36e31d43c7d2a36d5342b3e9c7319"),
    (_PLAN / "buy-admission-order.sql", "713a564b58a3bb3546a2f28c54ea7e25d24297673d6b36020a59b1b7dd0ced4d"),
    (_PLAN / "buy-admission-replay.sql", "9b37e14dd0c70d9edc4952dafe9290b241b58ef8342b670aba69e1f45040c889"),
    (_PLAN / "buy-admission-child-manifest.sql", "130cd97434bcef68c51dacd995ad6aeccbb4fd2ed522fc80c71a40425c394f7a"),
    (_PLAN / "buy-admission-owner-checkpoint.sql", "97a01fb08bb3dd35f5040076d3ec3dee42f13f7a43d150e42ddbf6069ff7dd66"),
    (_PLAN / "buy-admission-write.sql", "b05f65fab44875db27f488c14fe8231de4ed9365c2539725a0e4a5f1d22e07f7"),
)
_CALL = text("""
    SELECT to_jsonb(r) FROM dayu_shadow_execution.execute_request_v1(
        :tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token) AS r
""")
_RETAINED = "dayu_shadow_execution.buy_admission_replay_v1"
_ACK = "synthetic BUY admission COMMIT acknowledgement loss"
_LATE = "SYNTHETIC_BUY_ADMISSION_LATE_ROLLBACK"
_TABLES = (
    "dayu_platform.shadow_portfolios",
    "dayu_platform.shadow_cash_accounts",
    "dayu_platform.shadow_position_lots",
    "dayu_platform.shadow_projection_receipts",
    "dayu_platform.execution_effect_bundles",
    "dayu_platform.shadow_reservations",
    "dayu_platform.shadow_admission_receipts",
    "dayu_platform.shadow_admission_reservation_memberships",
    "dayu_platform.shadow_orders",
    "dayu_platform.shadow_order_events",
    "dayu_platform.shadow_ledger_transactions",
    "dayu_platform.shadow_ledger_postings",
    "dayu_platform.unit_arm_continuation_checkpoints",
    "dayu_platform.quant_artifacts",
    _RETAINED,
)


def _install(admin: Engine) -> None:
    """安装锁后前像、冻结 009 以及候选 producer，保留原公开 execute 的定义。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
    Returns:
        无。
    Raises:
        AssertionError: 冻结摘要或原公开入口漂移。
        DBAPIError: 安装 DDL 失败。
    """
    pre_e._install(admin)
    definition = text("""
        SELECT pg_get_functiondef('dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure)
    """)
    with admin.begin() as conn:
        original = conn.execute(definition).scalar_one()
        install_admission_projection_recipe_after_fill_config(conn)
        for path, digest in _FILES:
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(definition).scalar_one() == original


def _snapshot(admin: Engine) -> dict[str, tuple[str, ...]]:
    """读取隔离库的完整受影响人口，读取失败时传播数据库异常。"""
    with admin.connect() as conn:
        return {
            name: tuple(conn.exec_driver_sql(f"SELECT to_jsonb(t)::text FROM {name} t ORDER BY 1").scalars())
            for name in _TABLES
        }


def _assert_native(conn: Connection, claim: Row, result: dict[str, JsonValue]) -> None:
    """用独立连接核对实际父链、原写入金额和持久结果，失配时抛断言。"""
    row = (
        conn.execute(
            text(f"""
        SELECT (retained.result).result_bytes AS result_bytes,retained.pre_e_bytes,
               (retained.anchor).projection_receipt_id AS anchor_id,e.execution_effect_bundle_id,e.effect_bundle_sha256,e.child_manifest_bytes,
               p.head_economic_commit_ordinal,p.head_economic_commit_sha256,c.reserved_minor,c.balance_minor,
               r.reservation_id,r.initial_amount,r.state AS reservation_state,m.reservation_projection_receipt_id,
               obs.subject_kind AS observation_kind,obs.economic_commit_sha256,ord.state AS order_state,
               tx.transaction_amount_minor,tx.transaction_fingerprint
        FROM {_RETAINED} retained
        JOIN dayu_platform.execution_effect_bundles e ON (e.tenant_id,e.execution_effect_bundle_id)
            =(retained.tenant_id,((retained.result).effects[1]).effect_id)
        JOIN dayu_platform.shadow_portfolios p ON (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
            =(e.tenant_id,e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
        JOIN dayu_platform.shadow_admission_receipts a ON (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version)
            =(e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
        JOIN dayu_platform.shadow_admission_reservation_memberships m ON (m.tenant_id,m.admission_id)=(a.tenant_id,a.admission_id)
        JOIN dayu_platform.shadow_reservations r ON (r.tenant_id,r.reservation_id)=(m.tenant_id,m.reservation_id)
        JOIN dayu_platform.shadow_cash_accounts c ON (c.tenant_id,c.cash_account_id)=(r.tenant_id,r.cash_account_id)
        JOIN dayu_platform.shadow_projection_receipts obs ON (obs.tenant_id,obs.projection_receipt_id,obs.projection_receipt_version)
            =(m.tenant_id,m.reservation_projection_receipt_id,m.reservation_projection_receipt_version)
        JOIN dayu_platform.shadow_orders ord ON (ord.tenant_id,ord.admission_id)=(a.tenant_id,a.admission_id)
        JOIN dayu_platform.shadow_ledger_transactions tx ON (tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version)
            =(retained.tenant_id,((retained.result).transactions[1]).ledger_transaction_id,1)
        WHERE (retained.tenant_id,retained.request_id)=(:tenant,:request)
    """),
            claim,
        )
        .mappings()
        .one()
    )
    assert (row["reservation_state"], row["observation_kind"], row["order_state"]) == (
        "HELD",
        "RESERVATION",
        "ACCEPTED",
    )
    assert (row["initial_amount"], row["reserved_minor"], row["balance_minor"], row["transaction_amount_minor"]) == (
        274,
        274,
        1000,
        274,
    )
    assert row["head_economic_commit_ordinal"] == 2
    assert row["head_economic_commit_sha256"] == row["economic_commit_sha256"]
    assert sha256(row["result_bytes"]).hexdigest() == result["result_sha256"]
    manifest = loads(row["child_manifest_bytes"])
    assert len(manifest["families"]) == 14
    assert manifest["families"]["reservation_deltas"][0]["detail"]["delta"]["after"]["row_version"] == 1
    assert [event["detail"]["event_kind"] for event in manifest["families"]["order_events"]] == ["CREATED", "ACCEPTED"]
    assert str(claim["lease_token"]).encode("ascii") not in row["pre_e_bytes"]
    tenant = claim["tenant"]
    assert isinstance(tenant, UUID)
    assert_buy_admission_reservation_chain(conn, tenant, row["execution_effect_bundle_id"])


def test_native_buy_admission_rolls_back_and_recovers_after_commit_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """首写失败必须整单回滚，成功后独立连接回读并按原入口重放。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    claim, _, _ = locked._issued_locked_capture(admin, app)
    before = _snapshot(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION dayu_shadow_execution._fixture_admission_late_failure() RETURNS trigger
            LANGUAGE plpgsql AS $$BEGIN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='{_LATE}'; END;$$;
            CREATE TRIGGER fixture_admission_late_failure BEFORE INSERT ON {_RETAINED}
            FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._fixture_admission_late_failure();
        """,
            execution_options=archive._NO_PARAMETERS,
        )
    v6._assert_rejected(app, _CALL, claim, "23514", _LATE)
    assert _snapshot(admin) == before
    with admin.begin() as conn:
        conn.exec_driver_sql(f"DROP TRIGGER fixture_admission_late_failure ON {_RETAINED}")
    original_commit = app.dialect.do_commit
    with app.connect() as conn:
        writer = conn.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """提交实际事务后，仅向原连接丢失合成确认。"""
            original_commit(connection)
            if connection.driver_connection is writer:
                raise OSError(_ACK)

        tx = conn.begin()
        v6._tenant(conn, claim)
        result = conn.execute(_CALL, claim).scalar_one()
        assert isinstance(result, dict) and result["replayed"] is False
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK}$"):
                tx.commit()
        conn.invalidate()
    app.dispose()
    after = _snapshot(admin)
    with admin.begin() as conn:
        _assert_native(conn, claim, result)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.connection.driver_connection is not writer
        assert conn.execute(_CALL, claim).scalar_one() == {**result, "replayed": True}
    assert _snapshot(admin) == after
    token = str(claim["lease_token"])
    wrong_token = ("1" if token[0] == "0" else "0") + token[1:]
    v6._assert_rejected(app, _CALL, {**claim, "lease_token": wrong_token}, "55000", "SHADOW_CLAIM_LOST")
    assert _snapshot(admin) == after

    # 模拟后续经济权威已推进。独立重放仍返回本次原生结果，且不会回退新头。
    with admin.begin() as conn:
        v6._tenant(conn, claim)
        portfolio = dict(
            conn.execute(
                text("""
            SELECT * FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
        """),
                claim,
            )
            .mappings()
            .one()
        )
        advanced = runtime._append(
            conn,
            portfolio,
            runtime._Operation("REVERSAL", 3),
            overrides={
                "operation_time": conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one(),
            },
        )
        assert genesis._cas_head(conn, portfolio, advanced) is not None
    later = _snapshot(admin)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(_CALL, claim).scalar_one() == {**result, "replayed": True}
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.exec_driver_sql(f"SELECT request_id FROM {_RETAINED}")
        runtime._assert_rejection(denied.value, "42501", "permission denied for table buy_admission_replay_v1")
    assert _snapshot(admin) == later

    # 原 G04 不读取事件载荷。候选重放还要求事件字节和历史链摘要匹配。
    with admin.begin() as conn:
        assert (
            conn.execute(
                text("""
            UPDATE dayu_platform.shadow_order_events SET event_bytes='{}'::bytea
            WHERE tenant_id=:tenant AND event_ordinal=0
        """),
                claim,
            ).rowcount
            == 1
        )
    damaged = _snapshot(admin)
    v6._assert_rejected(app, _CALL, claim, "23514", "SHADOW_BUY_ADMISSION_WRITE_INVALID")
    assert _snapshot(admin) == damaged
