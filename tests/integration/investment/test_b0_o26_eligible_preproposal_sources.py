"""在 Q40/Q42 与请求尚未建立时核对合格 BUY 的原生开仓和行情。"""

from datetime import datetime, timedelta, timezone
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, LockNotAvailable
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_native_o08_buy_initial_parents as parents
from tests.integration.investment import test_b0_native_o08_protected_buy_execution as usd
from tests.integration.investment import test_b0_o44_reservation_runtime as original_scope
from tests.integration.investment import test_b0_shadow_fill_source_selection as approvals
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment.o08_genesis8_coinstall import GENESIS_VERIFY_SHA256, install_genesis8_for_protected_buy
from tests.integration.investment.o08_native_buy_execution_fixture import (
    NativeBuyMarket,
    _activate_buy_config,
    _read_economic_rows,
    _settlement_deadline_us,
    prepare_native_buy_market,
    prepare_native_buy_preproposal_scope,
)
from tests.integration.investment.o08_native_buy_policy_parents import attach_native_buy_policy_parents
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_o44_replay import _NO_PARAMETERS
from tests.integration.investment.test_b0_shadow_buy_claim_economic_inputs import seed_opening_for_portfolio
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_PINS = (
    ("o26-eligible-opening-source.sql", "169f8aa449698e777a61c08a88a8bd5c2ba28c9a21cd4d689249be9c98ec28d0"),
    ("o26-eligible-market-source.sql", "0b7f810d7df2163a54efd237a56ec0497b30433507ec0cc840f2499025cf2fb3"),
)
_OPENING = text("""
    SELECT to_jsonb(o.portfolio) AS portfolio,to_jsonb(o.cash) AS cash,to_jsonb(o.lots) AS lots,
           to_jsonb(o.genesis) AS genesis,to_jsonb(o.opening) AS opening,
           to_jsonb(o.transactions) AS transactions,to_jsonb(o.postings) AS postings,o.as_of_at
    FROM dayu_platform._read_o26_eligible_opening_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :arm_id,CAST(:arm_code AS varchar),:portfolio_id,CAST(:portfolio_version AS bigint),
        CAST(:portfolio_sha256 AS char(64))
    ) o
""")
_MARKET = text("""
    SELECT * FROM dayu_shadow_execution._read_o26_eligible_market_v1(
        :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:decision_slot_id,
        :baseline_allocation_batch_id,CAST(:baseline_version AS bigint),CAST(:baseline_sha256 AS char(64)),
        CAST(:baseline_line_ordinal AS integer),CAST(:baseline_line_sha256 AS char(64))
    )
""")
_SLOT = text("""
    SELECT decision_slot_id FROM dayu_platform.quant_decision_slots
    WHERE (tenant_id,unit_id,unit_version,unit_sha256,arm_id,arm_code)
        =(:tenant_id,:unit_id,:unit_version,:unit_sha256,:arm_id,:arm_code)
""")
_ABSENT = text("""
    SELECT (SELECT count(*) FROM dayu_platform.trade_proposals WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.risk_verdicts WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_shadow_execution.shadow_execution_requests WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant_id)
""")
_LOCK_PORTFOLIO = text("""
    SELECT portfolio_id FROM dayu_platform.shadow_portfolios
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        =(:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256) FOR UPDATE NOWAIT
""")
_ACTIVE = text("SELECT config_hash FROM dayu_fill_control.producer_config_v1 WHERE tenant_id=:tenant_id AND is_current")
_BASELINE_SEAL = text("""
    SELECT sealed_at FROM dayu_platform.baseline_allocation_batches
    WHERE (tenant_id,baseline_allocation_batch_id,baseline_version,baseline_sha256)
        =(:tenant_id,:baseline_allocation_batch_id,:baseline_version,:baseline_sha256)
""")
_DRIFT_CASH = text("""
    UPDATE dayu_platform.shadow_cash_accounts SET balance_minor=balance_minor+1
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        =(:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
    RETURNING balance_minor
""")
_DRIFT_LOT_TIME = text("""
    UPDATE dayu_platform.shadow_position_lots SET created_at=created_at+interval '1 day'
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        =(:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
    RETURNING lot_id
""")
_ECONOMIC = (
    "dayu_platform.shadow_portfolios", "dayu_platform.shadow_cash_accounts", "dayu_platform.shadow_position_lots",
    "dayu_platform.shadow_projection_receipts", "dayu_platform.shadow_ledger_transactions",
    "dayu_platform.shadow_ledger_postings",
)


def _stage_preproposal(admin: Engine, patch: pytest.MonkeyPatch) -> tuple[Row, NativeBuyMarket]:
    """在隔离库封存原 O08，准备 Q22/Q23/Q65 夹具和真实开仓。父键或审核失败时抛异常。"""
    tenant = uuid4()
    buy._install(admin)
    with admin.begin() as conn:
        install_genesis8_for_protected_buy(conn)
        o02._install(conn, genesis_verifier_sha=GENESIS_VERIFY_SHA256)
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
            VALUES (:tenant,:slug,'Synthetic O26 source','active')
        """), {"tenant": tenant, "slug": f"o26-source-{tenant.hex}"})
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
    now = now.astimezone(timezone.utc)
    due = now + timedelta(minutes=2)
    cutoff = min(now.replace(microsecond=0) - timedelta(seconds=1),
                 due.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(seconds=1))
    policy, security, _ = usd._commit_policy(admin, tenant, cutoff, due, patch)
    market = prepare_native_buy_market(admin, policy)
    experiment, unit = attach_native_buy_policy_parents(admin, policy, security, market_quote=market.quote)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        portfolio, _, scope, stamp = prepare_native_buy_preproposal_scope(
            conn, policy, experiment, unit, market, slot_sha256=original_scope._DIGEST("o26-source-eligible-slot"),
        )
        lineage = {**portfolio, **scope}
        pkeys = {key: policy[key] for key in original_scope._POLICY_KEY}
        opening_time = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(opening_time, datetime) and stamp <= opening_time
        seed_opening_for_portfolio(conn, portfolio, balance=1000, opening_time=opening_time)
        baseline_time = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(baseline_time, datetime) and opening_time <= baseline_time
        with patch.context() as scoped:
            scoped.setattr(original_scope, "_STAMP", baseline_time)
            baseline, _, _ = original_scope._seed_baseline_and_treatment(conn, lineage, pkeys, side="BUY")
        keys = {**lineage, **baseline, "tenant": tenant, "decision_slot_id": conn.execute(_SLOT, lineage).scalar_one()}
        assert conn.execute(_ABSENT, keys).one() == (0, 0, 0, 0)
    approve = approvals._approve

    def approve_non_quote(conn: Connection, scoped_tenant: UUID, config: str, source: dict[str, JsonValue]) -> None:
        """在实际配置中暂缺报价批准，保留其余来源的同一审核规则。"""
        if source["artifact_id"] != market.quote_source["artifact_id"]:
            approve(conn, scoped_tenant, config, source)

    with patch.context() as scoped:
        scoped.setattr(approvals, "_approve", approve_non_quote)
        _activate_buy_config(admin, tenant, market, _settlement_deadline_us(policy), scoped)
    return keys, market


def _install_sources(conn: Connection) -> None:
    """安装两份固定的私有读取器。原 BUY 身份或源码失配时抛异常。"""
    assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
    before = parents._protected_routines(conn)
    for name, digest in _PINS:
        conn.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
    after = parents._protected_routines(conn)
    assert all(after.get(oid) == fingerprint for oid, fingerprint in before.items())
    assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA


def test_eligible_buy_sources_bind_native_opening_and_approved_market_before_proposal(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以原 owner 读取真实开仓和同窗批准报价，核对锁、外键及无写入，失配时抛异常。"""
    admin, app = shadow_v6_candidate_pg
    keys, market = _stage_preproposal(admin, monkeypatch)
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        _install_sources(conn)
        before = _read_economic_rows(conn, tenant, _ECONOMIC)
        active = conn.execute(_ACTIVE, keys).scalar_one()
        baseline_at = conn.execute(_BASELINE_SEAL, keys).scalar_one()
        assert isinstance(active, str)
    for endpoint, suffix in ((_OPENING, "opening"), (_MARKET, "market")):
        v6._assert_rejected(app, endpoint, keys, "42501", f"permission denied for function _read_o26_eligible_{suffix}_v1")

    with pytest.raises(DBAPIError) as no_approval, admin.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        owner.execute(_MARKET, keys).one()
    assert isinstance(failure := no_approval.value.orig, CheckViolation)
    assert failure.diag.message_primary == "SHADOW_FILL_SOURCE_APPROVAL_INVALID"
    with admin.begin() as reviewer:
        v6._tenant(reviewer, keys)
        approvals._approve(reviewer, tenant, active, market.quote_source)

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        opening = owner.execute(_OPENING, keys).mappings().one()
        quote = owner.execute(_MARKET, keys).mappings().one()
        assert (opening["portfolio"]["portfolio_id"], opening["portfolio"]["head_economic_commit_ordinal"]) == (
            str(keys["portfolio_id"]), 1,
        )
        assert (opening["cash"]["balance_minor"], opening["cash"]["reserved_minor"]) == (1000, 0)
        [lot] = opening["lots"]
        assert (lot["security_id"], lot["quantity"], lot["settled_quantity"]) == (str(market.security_id), 10, 10)
        assert [receipt["economic_commit_ordinal"] for receipt in (opening["genesis"], opening["opening"])] == [0, 1]
        assert opening["portfolio"]["head_economic_commit_sha256"] == opening["opening"]["economic_commit_sha256"]
        assert opening["as_of_at"] == datetime.fromisoformat(opening["opening"]["created_at"])
        assert opening["as_of_at"] <= baseline_at
        assert all(datetime.fromisoformat(row["created_at"]) <= opening["as_of_at"]
                   for row in (opening["portfolio"], opening["cash"], lot))
        assert [row["economic_transaction_ordinal"] for row in opening["transactions"]] == [0, 1]
        assert [row["posting_ordinal"] for row in opening["postings"]] == [0, 1, 0, 1]
        assert (quote["reference_price_minor"], quote["lot_size"], quote["config_hash"]) == (137, 1, active)
        assert quote["market_artifact"] == market.quote_source
        assert isinstance(market_bytes := market.quote["inline_bytes"], bytes)
        [expected_quote] = loads(market_bytes)["quotes"]
        assert quote["quote"] == expected_quote and quote["quote_raw_bytes"] == b'{"fixture":"official-close"}'
        assert quote["quote_event_at"] == datetime.fromisoformat(expected_quote["event_at"])

        with pytest.raises(DBAPIError) as blocked, admin.begin() as observer:
            observer.execute(_LOCK_PORTFOLIO, keys).one()
        assert isinstance(blocked.value.orig, LockNotAvailable)
        for query, modified in (
            (_OPENING, {"portfolio_sha256": "f" * 64}),
            (_MARKET, {"baseline_line_sha256": "f" * 64}),
        ):
            with pytest.raises(DBAPIError) as refused, owner.begin_nested():
                owner.execute(query, {**keys, **modified}).one()
            assert isinstance(refused.value.orig, CheckViolation)

    for drift_query, expected in ((_DRIFT_CASH, 1001), (_DRIFT_LOT_TIME, UUID(lot["lot_id"]))):
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as fixture:
            v6._tenant(fixture, keys)
            with pytest.raises(DBAPIError) as imbalanced, fixture.begin_nested():
                assert fixture.execute(drift_query, keys).scalar_one() == expected
                fixture.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                fixture.execute(_OPENING, keys).one()
            assert isinstance(drift := imbalanced.value.orig, CheckViolation)
            assert drift.diag.message_primary == "O26_ELIGIBLE_OPENING_SOURCE_INVALID"

    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.execute(_ABSENT, keys).one() == (0, 0, 0, 0)
        assert _read_economic_rows(observer, tenant, _ECONOMIC) == before
        assert observer.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
