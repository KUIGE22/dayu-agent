"""先固定 SELL 来源，再由原账本和 O15 形成可卖合成批次。"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from json import dumps, loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.execution_math import (
    ExecutionPrice,
    FeeComponent,
    FeeRate,
    FeeSchedule,
    cumulative_fee,
    sell_fee_cash_ceiling,
)
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import JobClaim
from dayu.investment.storage._shadow_execution_issue import issue_shadow_execution_request
from dayu.investment.storage._shadow_execution_runtime import execute_claimed_shadow_request
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import o15_admission_history as old_admission
from tests.integration.investment import o15_fill_history as old_fill
from tests.integration.investment import test_b0_common_forward_missing as outcome_policy
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_o44_reservation_runtime as cases
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as opening_funding
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_staged_sell_admission_resources as sell
from tests.integration.investment import test_b0_staged_sell_fill_plan as preparation
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_NOTIONAL_RATE = FeeRate(1, 100)
_QUANTITY_RATE = FeeRate(3, 2)


@dataclass(frozen=True, slots=True)
class FreshSellFillFixture:
    """真实 SELL 领取，以及独立验证过的合成前史和配置键。"""

    params: Row
    scope: TenantScope
    claim: JobClaim
    store: PostgresJobStore
    risk: Row
    prior_obligation: Row
    config_sha256: str
    expected_fee_minor: int
    fee_ceiling_minor: int


@dataclass(frozen=True, slots=True)
class _Sources:
    """同一合成窗口的完整工件键与最终策略内容。"""

    config_doc: dict[str, JsonValue]
    approvals: list[JsonValue]
    market: dict[str, JsonValue]
    calendar: dict[str, JsonValue]
    policy_bytes: bytes
    fee_sha256: str
    fee_projection: bytes


def _unit_policy(
    conn: Connection, tenant: UUID, knowledge: dict[str, JsonValue], quote: dict[str, JsonValue],
) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """以原单位政策格式构造本 SELL 窗口工件及其实际权重父项。"""
    schema = "investment.execution-unit-policy-manifest"
    weights = sources._artifact(conn, tenant, "investment.strategy-weight-source", b'{"fixture":"SELL weights"}')
    instrument = quote["instrument"]
    calendar, timezone = knowledge["calendar"], knowledge["timezone_material"]
    assert isinstance(instrument, dict) and isinstance(instrument["source"], dict)
    assert isinstance(calendar, dict) and isinstance(timezone, dict)
    roster: list[JsonValue] = [
        {**identity, "ordinal": ordinal, "role": role}
        for ordinal, (role, identity) in enumerate((
            ("STRATEGY_WEIGHTS", weights), ("INSTRUMENT", instrument["source"]),
            ("CALENDAR", calendar), ("TIMEZONE_MATERIAL", timezone),
        ))
    ]
    profile: dict[str, JsonValue] = {
        "profile_name": "SEALED_EXECUTION_POLICY_V1", "profile_version": 1,
        "profile_binding_sha256": "7" * 64, "producer_configuration_sha256": "8" * 64,
    }
    payload: dict[str, JsonValue] = {
        "header": {"schema": market._schema(schema), "tenant_id": str(tenant), "profile": profile},
        "knowledge": knowledge, "currency_unit": quote["currency_unit"], "strategy_weights_source": weights,
        "unit_policies": [{
            "ordinal": 0, "security_id": quote["security_id"], "historical_instrument": instrument,
            "execution_instrument": instrument, "currency_unit": quote["currency_unit"],
            "quantity_unit": quote["quantity_unit"], "lot_size": 1,
            "execution_limits": {"maximum_target_quantity": 100, "maximum_incremental_buy_quantity": 100,
                                 "maximum_incremental_buy_cash_minor": 10000, "maximum_fill_quantity_per_event": 100},
        }],
        "sources": sources._source_set(tenant, schema, roster),
    }
    prefix = {**market._schema(schema), "profile_name": profile["profile_name"], "profile_version": 1}
    digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\x00".join((
        codec._canonical(prefix),
        codec._canonical({"logical_document": payload, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    artifact_id = uuid4()
    receipt = codec._canonical({
        "receipt_schema": {"name": market._RECEIPT, "version": 1}, "tenant_id": str(tenant),
        "artifact": {**market._schema(schema), "artifact_id": str(artifact_id), "artifact_version": 1,
                     "artifact_content_sha256": digest, "media_type": "application/json", "content_mode": "INLINE"},
        "producer": {"producer_id": str(uuid4()), **profile}, "issued_at": market._CUT, "source_refs": roster,
        "authentication": {"kind": "INTERNAL_PRODUCER", "authority_route": "fixture.reviewed-unit-policy",
                           "authority_binding_sha256": "9" * 64, "execution_schema_name": "fixture.synthetic-execution",
                           "execution_schema_version": 1, "execution_bytes_base64": "e30="},
    })
    identity = sources._artifact(conn, tenant, schema, codec._canonical(payload),
                                 content_sha=digest, receipt=receipt, artifact=artifact_id)
    return weights, identity


def _make_sources(
    conn: Connection, tenant: UUID, security: UUID, window: UUID, fixed_minor: int, slippage_ppm: int,
) -> _Sources:
    """先准备 SELL 源字节，实际 SELL 裁决会在旧 BUY 结算后创建。"""
    now = o15._database_clock(conn)
    assert now >= sources._STAMP
    calendar = sources._artifact(conn, tenant, sources._CALENDAR_SCHEMA, codec._canonical({
        "schema": "investment.shadow-market-calendar.v1", "timezone": "UTC",
        "days": [{"market_date": stamp.date().isoformat(), "open_pg_us": codec._epoch_microseconds(stamp)}
                 for stamp in (sources._STAMP, now + timedelta(days=1))],
    }))
    instrument = sources._artifact(conn, tenant, sources._INSTRUMENT_SCHEMA, b'{"fixture":"SELL instrument"}')
    timezone = sources._artifact(conn, tenant, sources._TIMEZONE_SCHEMA, b'{"fixture":"UTC"}')
    scope: Row = {"tenant_id": tenant, "security_id": security, "execution_window_id": window}
    price_source, knowledge, quote, _ = sources._market_artifact(conn, tenant, scope, instrument, calendar, timezone)
    trading, carrier, _ = sources._tradability_artifact(conn, tenant, scope, knowledge, tradable=True)
    weights, unit = _unit_policy(conn, tenant, knowledge, quote)
    config_doc, _ = config._config(tenant, [price_source, trading, calendar])
    source_window = knowledge["window"]
    assert isinstance(source_window, dict)
    config_doc["window"] = {**source_window, "knowledge_cutoff": market._CUT}
    sell_fees: list[JsonValue] = []
    if fixed_minor:
        sell_fees.append({
            "component_key": "commission",
            "notional_rate": {"numerator": _NOTIONAL_RATE.numerator, "denominator": _NOTIONAL_RATE.denominator},
            "quantity_rate": {"numerator": _QUANTITY_RATE.numerator, "denominator": _QUANTITY_RATE.denominator},
            "fixed_minor": fixed_minor,
            "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
        })
    projection: dict[str, JsonValue] = {
        "buy_fees": [], "sell_fees": sell_fees, "slippage_ppm": slippage_ppm,
        "currency_unit": quote["currency_unit"], "fee_method": "CUMULATIVE_AFFINE_CEILING_V1",
        "unit_policy_manifest": unit,
    }
    fee_projection = codec._canonical(projection)
    fee_sha = codec._domain_hash("DAYU_FEE_TAX_SLIPPAGE_POLICY_V1", fee_projection)
    policy_bytes = codec._canonical({
        **dict.fromkeys(old_fill._POLICY_KEYS), **projection, "header": {"tenant_id": str(tenant)},
        "fee_tax_slippage_sha256": fee_sha, "reference_max_age_microseconds": 2_000_000,
        "unit_policy_count": 1, "unit_policy_manifest_root_sha256": unit["artifact_content_sha256"],
    })
    return _Sources(config_doc, [price_source, trading, calendar, instrument, timezone, carrier, weights, unit],
                    price_source, calendar, policy_bytes, fee_sha, fee_projection)


_BUY_POLICY = text("""
    SELECT p.policy_bytes,p.fee_tax_slippage_sha256,dayu_platform.fee_policy_projection_json_v1(p),
           dayu_platform.fee_cumulative_v1(p,'BUY',2,274)
    FROM dayu_platform.quant_experiment_units u JOIN dayu_platform.quant_policy_snapshots p
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
""")


def _old_buy_resources(conn: Connection, effect: Row, fill: Row, admission: old_admission.AdmissionHistory) -> None:
    """在原子前史中按原哈希和 CAS 形状生成完整 Q16、Q18 成交后像。"""
    cash, reservation = admission.cash, admission.reservation
    cash_new: Row = {
        **cash, **old_admission.effect_lineage(effect, "last_"),
        "balance_minor": int(str(cash["balance_minor"])) - int(str(fill["notional_minor"])),
        "reserved_minor": int(str(cash["reserved_minor"])) - int(str(fill["notional_minor"])),
        "ledger_cursor": int(str(cash["ledger_cursor"])) + 1, "row_version": int(str(cash["row_version"])) + 1,
    }
    reservation_new: Row = {
        **reservation, **old_admission.effect_lineage(effect, "last_"),
        "filled_amount": reservation["initial_amount"], "remaining_amount": 0,
        "closed_at": fill["occurred_at"], "state": "CONSUMED", "row_version": int(str(reservation["row_version"])) + 1,
    }
    resources = (
        ("shadow_cash_accounts", "cash_account_id", cash, cash_new,
         "dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(r)", ("balance_minor", "reserved_minor", "ledger_cursor")),
        ("shadow_reservations", "reservation_id", reservation, reservation_new,
         "dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_RESERVATION_FULL_PROJECTION_V1',"
         "convert_to(dayu_platform._economic_q018_hash_json_v1_internal(r),'UTF8'))",
         ("filled_amount", "remaining_amount", "closed_at", "state")),
    )
    for table, key, before, after, hash_sql, changed in resources:
        fields = (*old_admission.effect_lineage(effect, "last_"), *changed, "row_version", "projection_sha256")
        assignments = ", ".join(f"{field}=r.{field}" for field in fields if field != "projection_sha256")
        result = conn.execute(text(f"""
            UPDATE dayu_platform.{table} t SET {assignments}, projection_sha256={hash_sql}
            FROM jsonb_populate_record(NULL::dayu_platform.{table},CAST(:after AS jsonb)) r
            WHERE (t.tenant_id,t.{key},t.row_version)=(r.tenant_id,r.{key},:version)
            RETURNING t.{key}
        """), {"after": dumps(after, default=str), "version": before["row_version"]}).scalar_one()
        assert result == before[key]


def _old_buy(
    admin: Engine, portfolio: Row, security: UUID, source: _Sources, monkeypatch: pytest.MonkeyPatch,
) -> Row:
    """用原 O44、O14 和 O15 构造较早的原生合成经济链，保留新 SELL 策略。"""
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        opened, opening_anchor = economic._advance(conn, portfolio, economic._OPENING)
        with monkeypatch.context() as patch:
            identifiers = iter((uuid4(), security, uuid4()))
            patch.setattr(economic, "uuid4", lambda: next(identifiers))
            opening_lot = economic._lot(conn, opened)
        cash = old_admission.seed_cash(conn, opened)
        seed_opening_cash_ledger(conn, opening_anchor, cash)
        opening_funding._seed_opening_position(conn, opening_anchor, opened)
        risk = cases.seed_risk_chain(conn, opened, opening_lot, side="BUY")
        authority = economic._append(conn, opened, o15._ADMISSION)
        recorded = old_admission.seed_admission_history(
            conn, opened, risk, authority, opening_lot, operation=o15._ADMISSION, cash=cash, ledger_as_owner=True,
        )
        admitted = genesis._cas_head(conn, opened, authority)
        assert admitted is not None

        def read_retained_policy(owner_conn: Connection, fill: Row) -> str:
            """旧 BUY 原 R19 消费已存在的策略，不写 Q09。"""
            policy, digest, projected, buy_fee = owner_conn.execute(_BUY_POLICY, fill).one()
            assert (policy, digest, projected.encode(), buy_fee) == (
                source.policy_bytes, source.fee_sha256, source.fee_projection, 0,
            )
            return source.fee_sha256

        with monkeypatch.context() as patch:
            patch.setattr(old_fill, "_seed_zero_fee_policy", read_retained_policy)
            patch.setattr(old_fill, "_advance_resources", _old_buy_resources)
            obligation, _, _ = o15.seed_fill_obligation(
                conn, admitted, risk, opening_lot, recorded.admission, recorded, ledger_as_owner=True,
            )
    with admin.begin() as conn:
        o15._settle(conn, obligation)
    with admin.begin() as conn:
        o15._assert_committed_settlement(conn, obligation)
    return obligation


def seed_fresh_sell_fill_fixture(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *,
    profile: str, fixed_minor: int = 0, slippage_ppm: int = 0,
    install_after_buy: Callable[[Engine], str] | None = None, pre_admit: bool = True,
    atomic_issue: bool = False, return_window_seconds: Callable[[Connection], int] | None = None,
) -> FreshSellFillFixture:
    """从合成前史生成真实 SELL 领取，可在发布前安装新配置或保留待准入状态。"""
    component = FeeComponent("commission", _NOTIONAL_RATE, _QUANTITY_RATE, fixed_minor, 0, None)
    schedule = FeeSchedule("USD", (component,) if fixed_minor else ())
    price = ExecutionPrice(sell._PRICE, "USD")
    expected_fee = cumulative_fee(schedule, sell._QUANTITY, sell._QUANTITY * sell._PRICE)
    fee_ceiling = sell_fee_cash_ceiling(schedule, sell._QUANTITY, price, slippage_ppm)
    security, window = uuid4(), uuid4()
    build_source: list[_Sources] = []
    insert_policy, insert_phase, seed_unit = phase._insert_policy, phase._insert, cases._unit_scope

    def insert_final_policy(conn: Connection, tenant: SqlScalar) -> Row:
        """构造最终策略再走原夹具首次插入，原封存行无需随后改写。"""
        assert isinstance(tenant, UUID)
        source = _make_sources(conn, tenant, security, window, fixed_minor, slippage_ppm)

        def insert_policy_row(connection: Connection, table: str, row: Row) -> None:
            """将完整 R19 投影交给原夹具唯一的 Q09 INSERT。"""
            assert table == phase._POLICY and row["state"] == "SEALED"
            retained = source
            if return_window_seconds is not None:
                row = {**row, "return_window_seconds": return_window_seconds(connection)}
                policy_document = loads(source.policy_bytes)
                policy_document.update({name: row[name] for name in outcome_policy._POLICY_NAMES})
                retained = replace(source, policy_bytes=codec._canonical(policy_document))
            insert_phase(connection, table, {**row, "policy_bytes": retained.policy_bytes,
                                             "fee_tax_slippage_sha256": retained.fee_sha256})
            build_source.append(retained)

        with monkeypatch.context() as patch:
            patch.setattr(phase, "_insert", insert_policy_row)
            return insert_policy(conn, tenant)

    with monkeypatch.context() as patch:
        patch.setattr(phase, "_insert_policy", insert_final_policy)
        portfolio, _ = economic._genesis(admin)
    source, = build_source
    obligation = _old_buy(admin, portfolio, security, source, monkeypatch)
    if install_after_buy is not None:
        profile = install_after_buy(admin)
    tenant = portfolio["tenant_id"]
    assert isinstance(tenant, UUID)
    def insert_sell_slot(conn: Connection, table: str, row: Row) -> None:
        """把已封存窗口放入实测持仓产生的原生 SELL 决策槽。"""
        insert_phase(conn, table, {**row, "execution_window_id": window} if table == phase._SLOTS else row)

    def seed_sell_unit(conn: Connection, portfolio: Row, lot: Row) -> tuple[Row, Row]:
        """将实际写入的决策窗口继续传递给原 C0 夹具。"""
        with monkeypatch.context() as patch:
            patch.setattr(phase, "_insert", insert_sell_slot)
            scope, policy = seed_unit(conn, portfolio, lot)
        return {**scope, "execution_window_id": window}, policy

    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        current, _, acquired_lot, lot_proof = sell._source_rows(conn, obligation)
        assert acquired_lot["creation_origin"] == "EXECUTION" and acquired_lot["settled_quantity"] == sell._QUANTITY
        assert lot_proof["economic_commit_ordinal"] == current["head_economic_commit_ordinal"] == 4
        total = conn.execute(text(f"""
            SELECT sum(t.settled_quantity) FROM dayu_platform.shadow_position_lots t
            WHERE {sell._SCOPE} AND t.security_id=:security_id
        """), obligation).scalar_one()
        assert total == 10 + sell._QUANTITY
        with monkeypatch.context() as patch:
            patch.setattr(cases, "_unit_scope", seed_sell_unit)
            risk = sell._seed_sell_risk(conn, current, acquired_lot, int(total), fee_ceiling, monkeypatch)
        assert risk["execution_window_id"] == window
        sources._bind_snapshot_sources(conn, risk, source.market, source.calendar)
        risk["proposal_sha256"] = c0._seal_fixture(conn, risk)
    producer = source.config_doc["producer"]
    assert isinstance(producer, dict)
    document = {**source.config_doc, "producer": {**producer, "body_sha256": profile}}
    config_sha = preparation._publish(admin, tenant, profile, document, source.approvals, monkeypatch)
    params, _ = v6._seed_request(admin, retained_proposal=risk, enqueue_job=not atomic_issue)
    worker = "synthetic-sell-fresh-source"
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    if atomic_issue:
        request, proposal, version, digest, bearer = (
            params[key] for key in ("request", "proposal", "proposal_version", "proposal_sha", "bearer")
        )
        assert isinstance(request, UUID) and isinstance(proposal, UUID) and isinstance(version, int)
        assert isinstance(digest, str) and isinstance(bearer, bytes)
        issued = issue_shadow_execution_request(
            store, scope, request_id=request, proposal_id=proposal, proposal_version=version,
            proposal_sha256=digest, raw_bearer=bearer,
        )
        assert issued.request_id == request and not issued.replayed
        params["job"] = issued.job.job_id
    else:
        with app.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    claim = store.claim(scope, worker)
    assert claim is not None and claim.job_id == params["job"]
    if pre_admit:
        admitted = execute_claimed_shadow_request(store, scope, claim)
        assert not admitted.replayed
        assert [ref["economic_commit_ordinal"] for ref in loads(admitted.document.canonical_bytes)["effects"]] == [5]
    args = {**risk, **params, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token}
    return FreshSellFillFixture(args, scope, claim, store, risk, obligation, config_sha, expected_fee, fee_ceiling)
