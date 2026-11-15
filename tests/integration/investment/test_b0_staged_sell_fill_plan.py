"""验证 SELL 成交规划的原生资金拒绝和已准入型行组件。"""

from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import loads
from pathlib import Path
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._shadow_execution_runtime import execute_claimed_shadow_request
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import o15_admission_history as opening
from tests.integration.investment import o15_fill_history as fee
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as funding
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment import test_b0_staged_sell_admission_commit as commit
from tests.integration.investment import test_b0_staged_sell_admission_job as admission
from tests.integration.investment import test_b0_staged_sell_admission_resources as resources
from tests.integration.investment.buy_fill_economic_fixture import _POLICY, seed_buy_fill_unit_policy
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PINS = (
    ("sell-fill-source.sql", "f938d46a913f36bf4ea4d397d069508cc7900fcac9300a43f8e23f5702d0ff44"),
    ("sell-fill-native-leaves.sql", "1af8c406e8cad67001d2ba36175e91b66fceece453a206a77acd6d9cd8aa3464"),
    ("sell-fill-ledger-plan.sql", "a3c7db7d9bdba6bcac1f2180023ec8367a50d2c31dbf5f6b6f9bb0f3bd1101f5"),
    ("sell-fill-locked-plan.sql", "dabdc26d8c39d2ce0d5af89001517ee2ed0bace56b73ac7a15229039afdb141c"),
    ("sell-fill-candidate.sql", "0238757c078fb3a25f7a4335e0fd7229e5da4ffd6dc3b33b44018df2da8f85fc"),
)
_WORKER = "synthetic-sell-fill-plan"
_BRIDGE = "dayu_shadow_execution._fixture_plan_original_sell_fill"
_SIGNATURE = "(uuid,uuid,uuid,uuid,bigint,text)"
_PLAN = text(f"""
    SELECT {_BRIDGE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token)
""")
_DIRECT = text("""
    SELECT 1 FROM dayu_shadow_execution._plan_sell_fill_candidate_v1(
        :tenant,:request,:job,:attempt,CAST(:fence AS bigint))
""")
_FUNDING_SCHEMA = "investment.shadow-funding-snapshot"
_S4 = Path(__file__).resolve().parents[3].parent / "full88-retained-five-G02-S4-native-validation-20261024"
_S4_PIN = "56013a2a200965783109af060d735d99fea1c1f72ae7b35261e84c137bc84f02"


def _install(admin: Engine) -> str:
    """装入两条真实准入路由以及仅限本测试的原令牌观察入口。"""
    buy._install_lanes(admin)
    with admin.begin() as conn:
        profile = admission._install(conn)
        for filename, pin in _PINS:
            staged._install_candidate(conn, filename, pin)
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{_SIGNATURE} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $body$
            DECLARE exact_plan jsonb;
            BEGIN
                PERFORM dayu_shadow_execution._check_execution_claim_v1_internal($1,$2,$3,$4,$5,$6,true);
                SELECT pg_catalog.to_jsonb(p) INTO STRICT exact_plan
                FROM dayu_shadow_execution._plan_sell_fill_candidate_v1($1,$2,$3,$4,$5) p;
                RETURN exact_plan;
            END;
            $body$;
            ALTER FUNCTION {_BRIDGE}{_SIGNATURE} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{_SIGNATURE} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{_SIGNATURE} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)
    return profile


def _opening(conn: Connection, portfolio: Row) -> tuple[Row, Row, Row]:
    """在同一事务用原 O44 写 OPENING 头和 LOT 观察，再推进 Q15。"""
    lot = economic._lot(conn, portfolio)
    portfolio = _bind_synthetic_funding(conn, portfolio, lot)
    anchor = economic._append(conn, portfolio, economic._OPENING)
    observed = economic._append(conn, portfolio, economic._OPENING, subject_kind="LOT", subject_id=lot["lot_id"])
    assert observed["observed_projection_sha256"] == lot["projection_sha256"]
    assert observed["economic_commit_sha256"] == anchor["economic_commit_sha256"]
    opened = genesis._cas_head(conn, portfolio, anchor)
    assert opened is not None
    cash = opening.seed_cash(conn, opened)
    seed_opening_cash_ledger(conn, anchor, cash)
    funding._seed_opening_position(conn, anchor, opened)
    return opened, cash, lot


def _inner_document(template: dict[str, JsonValue], fields: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """沿用原 S4 schema 与语义绑定，重新计算当前合成内层字节。"""
    raw = codec._canonical({"schema": template["schema"], **fields})
    return {**template, "canonical_bytes_base64": b64encode(raw).decode(), "byte_length": len(raw),
            "raw_sha256": sha256(raw).hexdigest()}


def _bind_synthetic_funding(conn: Connection, portfolio: Row, lot: Row) -> Row:
    """用原编解码器的合成资金工件通过结构校验，保留来源授权缺失。"""
    template = loads(codec._pinned(_S4 / "independent-walker-fixtures.json", _S4_PIN))
    row = template["funding_row"]
    body = loads(bytes.fromhex(row["content_bytes_hex"]))
    receipt = loads(bytes.fromhex(row["producer_receipt_bytes_hex"]))
    tenant = portfolio["tenant_id"]
    assert isinstance(tenant, UUID)
    cash_item = {"funding_ordinal": 0, "currency_unit": {"currency": "USD", "minor_unit_exponent": 2},
                 "balance_minor": 1000}
    lot_item = {**body["lot_lines"][0], "security_id": str(lot["security_id"]), "currency_unit": cash_item["currency_unit"],
                "quantity_unit": {"security_id": str(lot["security_id"]), "unit_name": "share", "integer_unit_multiplier": 1},
                "quantity": int(str(lot["quantity"])), "settled_quantity": int(str(lot["settled_quantity"])),
                "unit_cost_minor": int(str(lot["unit_cost_minor"])), "acquired_market_date": str(lot["acquired_market_date"])}
    lot_template = lot_item.pop("creation_facts")
    body["header"]["tenant_id"] = str(tenant)
    body["funding_declaration"] = _inner_document(body["funding_declaration"], {
        "tenant_id": str(tenant), "mode": "AUTHORIZED_SIMULATION_ROOT", "cash_items": [cash_item], "lot_items": [lot_item],
    })
    body["cash_lines"] = [{**cash_item, "creation_facts": _inner_document(
        body["cash_lines"][0]["creation_facts"], {"item": cash_item},
    )}]
    body["lot_lines"] = [{**lot_item, "creation_facts": _inner_document(lot_template, {"item": lot_item})}]
    body["sources"] = sources._source_set(tenant, _FUNDING_SCHEMA, [])
    for family in ("cash", "lot"):
        body[f"{family}_count"] = 1
        body[f"{family}_root_sha256"] = codec._domain_hash(f"DAYU_SHADOW_FUNDING_{family.upper()}_ITEMS_V1",
            codec._canonical({"tenant_id": str(tenant), "scope": {"tenant_id": str(tenant)},
                              "declared_count": 1, "items": body[f"{family}_lines"]}))
    prefix = {**body["header"]["schema"], "profile_name": "SHADOW_FUNDING_V1", "profile_version": 1}
    digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\x00".join((
        codec._canonical(prefix),
        codec._canonical({"logical_document": body, "storage": {"kind": "INLINE"}, "source_refs": []}),
    )))
    artifact = uuid4()
    receipt["tenant_id"] = str(tenant)
    receipt["artifact"].update(artifact_id=str(artifact), artifact_content_sha256=digest)
    sources._artifact(conn, tenant, _FUNDING_SCHEMA, codec._canonical(body),
                      content_sha=digest, receipt=codec._canonical(receipt), artifact=artifact)
    return dict(conn.execute(text("""
        UPDATE dayu_platform.shadow_portfolios
        SET funding_artifact_id=:artifact,funding_artifact_content_sha256=:digest
        WHERE (tenant_id,portfolio_id,portfolio_version) = (:tenant_id,:portfolio_id,:portfolio_version)
        RETURNING *
    """), {**portfolio, "artifact": artifact, "digest": digest}).mappings().one())


def _policy_and_sources(
    conn: Connection, risk: Row, tenant: UUID, profile: str, fixed_minor: int,
) -> tuple[dict[str, JsonValue], list[JsonValue]]:
    """为同一 SELL 窗口配置原市场原文、合成许可证和 Q09 费用及数量政策。"""
    stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    document, identities = admission._sell_sources(conn, risk, tenant, profile, next_open=stamp + timedelta(days=1))
    market = identities[0]
    contents = conn.execute(text("""
        SELECT inline_bytes FROM dayu_platform.quant_artifacts
        WHERE (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
            = (:tenant_id,CAST(:artifact_id AS uuid),:artifact_version,:artifact_content_sha256)
    """), {**market, "tenant_id": tenant}).scalar_one()
    assert isinstance(contents, bytes)
    quote, = loads(contents)["quotes"]
    fee._seed_zero_fee_policy(conn, risk)
    retained: JsonValue = loads(conn.execute(_POLICY, risk).scalar_one())
    assert isinstance(retained, dict)
    retained["reference_max_age_microseconds"] = 2_000_000
    if fixed_minor:
        retained["sell_fees"] = [{
            "component_key": "commission", "notional_rate": {"numerator": 1, "denominator": 100},
            "quantity_rate": {"numerator": 3, "denominator": 2}, "fixed_minor": fixed_minor,
            "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
        }]
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire
        WHERE tenant_id=:tenant_id RETURNING policy_snapshot_id
    """), {"tenant_id": tenant, "wire": codec._canonical(retained)}).scalar_one() is not None
    captures: dict[str, JsonValue | bytes] = {"document": document, "identities": list(identities), "quote": quote}
    seed_buy_fill_unit_policy(conn, risk, captures)
    approved = captures["identities"]
    assert isinstance(approved, list)
    return document, approved


def _publish(
    admin: Engine, tenant: UUID, profile: str, document: dict[str, JsonValue], identities: list[JsonValue],
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    """由独立已授权发布者保存并激活首个 SELL 带费用执行配置。"""
    with monkeypatch.context() as patch:
        patch.setattr(config, "_BODY", profile)
        with binding._publisher_engine(admin) as (publisher, login):
            with admin.begin() as conn:
                release = binding._release(conn, tenant, login, document, version=1)
                digest = release["config_hash"]
                assert isinstance(digest, str)
                for identity in identities:
                    assert isinstance(identity, dict)
                    sources._approve(conn, tenant, digest, identity)
            with publisher.begin() as conn:
                binding._scope_publisher(conn, release)
                conn.execute(binding._PUBLISH, release).one()
                conn.execute(binding._ACTIVATE, binding._activate_params(release, expected=(None, None, None))).one()
    return digest


def _verify(
    plan: dict[str, JsonValue], cash: Row, lot: Row, config_sha: str, expected_fee: int,
    *, expected_prior: int, expected_pre_e: bytes,
) -> None:
    """按原类型核对 FILL、Q74 前驱、真实现金及份额候选和双边账本。"""
    effect, anchor, fill_row, fee_row, event = (plan[key] for key in ("effect_shell", "economic_anchor", "fill_row", "fee_row", "order_event"))
    assert isinstance(effect, dict) and isinstance(anchor, dict) and isinstance(fill_row, dict)
    assert (effect["effect_kind"], effect["effect_ordinal"], effect["expected_settlement_obligation_count"]) == ("FILL", 0, 0)
    assert effect["effect_bundle_sha256"] is None
    assert (anchor["economic_commit_ordinal"], anchor["subject_kind"], anchor["economic_operation_kind"]) == (
        expected_prior + 1, "ECONOMIC_COMMIT", "FILL",
    )
    assert anchor["prior_commit_ordinal"] == expected_prior
    assert fill_row["fill_side"] == "SELL" and fill_row["simulation_policy_sha256"] == config_sha
    assert (fill_row["quantity"], fill_row["price_minor"], fill_row["notional_minor"]) == (2, 137, 274)
    assert isinstance(fee_row, dict) and fee_row["incremental_fee_minor"] == expected_fee
    assert isinstance(event, dict) and (event["event_ordinal"], event["event_kind"]) == (2, "FILLED")

    entries, postings, deltas = (plan[key] for key in ("transaction_plan", "posting_rows", "reservation_deltas"))
    assert isinstance(entries, list) and isinstance(postings, list) and isinstance(deltas, list)
    rows = plan["transaction_rows"]
    assert isinstance(rows, list) and len(rows) == len(entries) and len(postings) == 2 * len(rows)
    roles = ("FILL_CASH_SELL", "FILL_POSITION_SELL") + (("FEE_ACCRUAL", "FEE_SETTLEMENT") if expected_fee else ())
    assert [entry["role"] for entry in entries if isinstance(entry, dict)] == list(roles)
    assert [(row["transaction_kind"], row["transaction_amount_minor"]) for row in rows if isinstance(row, dict)] == [
        ("FILL_CASH", 274), ("FILL_POSITION", 2),
    ] + ([("FEE_ACCRUAL", expected_fee), ("FEE_SETTLEMENT", expected_fee)] if expected_fee else [])
    for ordinal, tx in enumerate(rows):
        assert isinstance(tx, dict) and tx["economic_transaction_ordinal"] == ordinal
        assert tx["economic_commit_ordinal"] == expected_prior + 1
        debit, credit = postings[2 * ordinal:2 * ordinal + 2]
        assert isinstance(debit, dict) and isinstance(credit, dict)
        assert debit["posting_ordinal"] == 0 and credit["posting_ordinal"] == 1
        assert debit["debit"] == credit["credit"] == tx["transaction_amount_minor"]
        assert debit["credit"] == credit["debit"] == 0

    cash_after, lot_after, reservations = (plan[key] for key in ("cash_after", "lot_after", "reservations_after"))
    assert isinstance(cash_after, dict) and isinstance(lot_after, dict) and isinstance(reservations, list)
    assert cash_after["balance_minor"] == int(str(cash["balance_minor"])) + 274 - expected_fee
    assert cash_after["reserved_minor"] == lot_after["reserved_quantity"] == 0
    assert lot_after["quantity"] == lot["quantity"]
    assert lot_after["settled_quantity"] == int(str(lot["settled_quantity"])) - 2
    assert len(reservations) == len(deltas) == 1 + bool(expected_fee)
    for ordinal, (reservation, delta) in enumerate(zip(reservations, deltas, strict=True)):
        assert isinstance(reservation, dict) and isinstance(delta, dict) and isinstance(delta["basis"], dict)
        amount = 2 if ordinal == 0 else expected_fee
        assert (reservation["state"], reservation["remaining_amount"], reservation["filled_amount"],
                reservation["released_amount"], reservation["projection_sha256"]) == ("CONSUMED", 0, amount, 0, None)
        assert reservation["closed_at"] == fill_row["occurred_at"]
        assert (delta["member_ordinal"], delta["basis"]["consumed_delta"], delta["basis"]["released_delta"]) == (
            ordinal, str(amount), "0",
        )
    operation = plan["operation_bytes"]
    assert isinstance(operation, str) and operation.startswith("\\x")
    raw = bytes.fromhex(operation.removeprefix("\\x"))
    preimage = loads(raw)
    assert raw == expected_pre_e == codec._canonical(preimage)
    assert preimage[0] == "DAYU_STAGED_SELL_FILL_COMPONENT_V1"
    assert preimage[3] == anchor["economic_operation_key_sha256"] == effect["effect_key_sha256"]
    assert preimage[-5:] == ["2", "137", "274", str(expected_fee), "0"]
    assert anchor["economic_business_manifest_sha256"] == codec._domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", raw)


def test_original_funding_refusal_rolls_back_protected_sell_admission(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过原应用入口确认未获来源授权的合成资金不会形成 SELL 准入。"""
    admin, app = shadow_v6_candidate_pg
    profile = _install(admin)
    portfolio, _ = economic._genesis(admin)
    tenant = portfolio["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        opened, _, lot = _opening(conn, portfolio)
        current = lot["settled_quantity"]
        assert isinstance(current, (int, Decimal)) and current == 10
        risk = resources._seed_sell_risk(conn, opened, lot, int(current), 0, monkeypatch)
        c0._seal_fixture(conn, risk)
        document, identities = _policy_and_sources(conn, risk, tenant, profile, 0)
    _publish(admin, tenant, profile, document, identities, monkeypatch)
    params, _ = v6._seed_request(admin, retained_proposal=risk)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == params["job"]
    params = {**params, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token}
    before = resources._snapshot(admin, opened)
    assert not before["shadow_admission_receipts"] and not before["unit_arm_continuation_checkpoints"]
    v6._assert_rejected(app, _DIRECT, params, "42501", "permission denied for function _plan_sell_fill_candidate_v1")
    v6._assert_rejected(app, _PLAN, {**params, "lease_token": token_hex(32)}, "55000", "SHADOW_CLAIM_LOST")
    with pytest.raises(DBAPIError) as denied:
        with app.begin() as conn:
            v6._tenant(conn, params)
            conn.execute(v6._EXECUTE, params).one()
    cause = denied.value.orig
    assert isinstance(cause, PsycopgError) and cause.sqlstate == "23514"
    assert cause.diag.message_primary == "PG_RETAINED_RESOURCE_CLOSURE_INVALID"
    assert cause.diag.message_detail == (
        "FUNDING_SOURCE_AUTH_MISSING:investment.shadow-funding-snapshot:"
        "independent_fixed_producer_caller_config_context_authorization_bytes_unbound"
    )
    assert not admission._job_receipts(admin, params)
    assert resources._snapshot(admin, opened) == before


_COMPONENT_SOURCE = """
    SELECT e AS admission_effect,o AS order_before,p AS portfolio,c AS cash,l AS lot,policy,
        ARRAY(SELECT v FROM dayu_platform.shadow_order_events v
                  WHERE (v.tenant_id,v.order_id,v.order_version,v.order_sha256)
                      =(o.tenant_id,o.order_id,o.order_version,o.order_sha256) ORDER BY v.event_ordinal) AS order_events,
        ARRAY(SELECT m FROM dayu_platform.shadow_admission_reservation_memberships m
              WHERE (m.tenant_id,m.admission_id,m.reservation_manifest_root_sha256)
                  =(a.tenant_id,a.admission_id,a.reservation_manifest_root_sha256) ORDER BY m.membership_ordinal) AS members,
        ARRAY(SELECT r FROM dayu_platform.shadow_admission_reservation_memberships m
              JOIN dayu_platform.shadow_reservations r USING (tenant_id,reservation_id)
              WHERE (m.tenant_id,m.admission_id,m.reservation_manifest_root_sha256)
                  =(a.tenant_id,a.admission_id,a.reservation_manifest_root_sha256) ORDER BY m.membership_ordinal) AS reservations,
        CAST(market.quote->>'price_minor' AS numeric) AS price,
        market.market_event_snapshot_sha256,pg_catalog.clock_timestamp() AS occurred_at
    FROM dayu_platform.execution_effect_bundles e
    JOIN dayu_platform.shadow_admission_receipts a
        USING (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
    JOIN dayu_platform.shadow_orders o ON (o.tenant_id,o.admission_id,o.admission_effect_key_sha256)
        =(a.tenant_id,a.admission_id,e.effect_key_sha256)
    JOIN dayu_platform.shadow_portfolios p ON (
        p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
        p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
       =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
         e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
    JOIN dayu_platform.shadow_cash_accounts c ON (c.tenant_id,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
        =(p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
    JOIN dayu_platform.shadow_position_lots l ON (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
        =(p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
    JOIN dayu_platform.quant_experiments x ON (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        =(p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256)
    JOIN dayu_platform.quant_policy_snapshots policy ON (
        policy.tenant_id,policy.policy_snapshot_id,policy.policy_snapshot_version,policy.policy_snapshot_sha256)
        =(x.tenant_id,x.policy_snapshot_id,x.policy_snapshot_version,x.policy_snapshot_sha256)
    CROSS JOIN dayu_shadow_execution._resolve_shadow_sell_admission_market_v1(:tenant,:request) market
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version,:effect_bundle_sha256)
      AND (c.cash_account_id,l.lot_id,l.security_id)=(:cash_account_id,:lot_id,e.security_id)
      AND market.quote_raw_bytes IS NOT NULL
"""
_PROJECT_CALL = """dayu_shadow_execution._project_sell_fill_candidate_v1(
    s.admission_effect,s.order_before,s.order_events,s.portfolio,s.cash,s.lot,s.members,s.reservations,
    s.policy,CAST(:operation AS char(64)),:pre_e,s.price,s.market_event_snapshot_sha256,
    CAST(:config_hash AS char(64)),s.occurred_at)"""
_PROJECT = text(f"SELECT to_jsonb({_PROJECT_CALL}) FROM ({_COMPONENT_SOURCE}) s")


@dataclass(frozen=True)
class _RetainedComponent:
    """保留实际准入后的组件调用键和原生资源快照。"""

    conn: Connection
    params: Row
    cash: Row
    lot: Row
    config_sha: str
    expected_fee: int
    pre_e: bytes


@contextmanager
def _retained_sell_fill_component(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, fixed_minor: int,
    *, additional_sql: tuple[tuple[str, str], ...] = (), replay_before_component: bool = False,
) -> Iterator[_RetainedComponent]:
    """运行原 BUY/O15/SELL 准入，并确认借出的 owner 事务没有物化成交。"""
    monkeypatch.setattr(buy.settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(buy, "_seed_cut_source", partial(resources._seed_sell_policy, fixed_minor))
    profile = _install(admin)
    if additional_sql:
        with admin.begin() as conn:
            for filename, pin in additional_sql:
                staged._install_candidate(conn, filename, pin)
    obligation, original = buy._fill_buy(admin, app, monkeypatch)
    buy._settle_buy(admin, app, obligation, original)
    tenant = original["tenant"]
    assert isinstance(tenant, UUID)
    expected_fee = resources._fixed_fee(fixed_minor)
    with admin.begin() as conn:
        v6._tenant(conn, original)
        portfolio, _, lot, _ = resources._source_rows(conn, obligation)
        total = conn.execute(text(f"""
            SELECT sum(t.settled_quantity) FROM dayu_platform.shadow_position_lots t
            WHERE {resources._SCOPE} AND t.security_id=:security_id
        """), obligation).scalar_one()
        assert isinstance(total, Decimal) and total > resources._QUANTITY
        risk = resources._seed_sell_risk(conn, portfolio, lot, int(total), expected_fee, monkeypatch)
        proposal_sha = c0._seal_fixture(conn, risk)
        risk["proposal_sha256"] = proposal_sha
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        document, identities = admission._sell_sources(conn, risk, tenant, profile, next_open=stamp + timedelta(days=1))
    config_sha = admission._activate(admin, tenant, profile, document, identities, monkeypatch)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    sessions = create_platform_session_factory(app)
    params = admission._start_sell_job(app, PostgresJobStore(sessions), scope, original, risk)
    store = PostgresJobStore(sessions, shadow_execution_only=True)
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == params["job"]
    admitted = execute_claimed_shadow_request(store, scope, claim)
    assert not admitted.replayed
    assert [ref["economic_commit_ordinal"] for ref in loads(admitted.document.canonical_bytes)["effects"]] == [5]
    if replay_before_component:
        assert execute_claimed_shadow_request(store, scope, claim).document == admitted.document
    before = resources._snapshot(admin, obligation)
    with admin.begin() as conn:
        v6._tenant(conn, original)
        _, cash, lot, _ = resources._source_rows(conn, obligation)
        native, = commit._read_rows(conn, "execution_effect_bundles", risk, "effect_ordinal")
        order, = commit._read_rows(conn, "shadow_orders", risk, "order_version")
        operation = codec._domain_hash("DAYU_STAGED_SELL_FILL_OPERATION_V1", codec._canonical([
            str(native["effect_key_sha256"]), str(order["order_id"]), int(str(order["order_version"])),
            str(order["order_sha256"]), "FILL", 0,
        ]))
        pre_e = codec._canonical([
            "DAYU_STAGED_SELL_FILL_COMPONENT_V1", str(native["effect_bundle_sha256"]), config_sha, operation,
            "2", "137", "274", str(expected_fee), "0",
        ])
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        args: Row = {
            **params, **native, "cash_account_id": cash["cash_account_id"], "lot_id": lot["lot_id"],
            "operation": operation, "pre_e": pre_e, "config_hash": config_sha,
        }
        yield _RetainedComponent(conn, args, cash, lot, config_sha, expected_fee, pre_e)
    assert resources._snapshot(admin, obligation) == before
    if not replay_before_component:
        assert execute_claimed_shadow_request(store, scope, claim).document == admitted.document


@pytest.mark.parametrize("fixed_minor", (0, 3), ids=("zero-fee", "positive-fee"))
def test_sell_fill_components_use_retained_original_admission(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, fixed_minor: int,
) -> None:
    """从实际 BUY/O15 和原应用 SELL 准入计算已保留型行的只读成交组件。"""
    admin, app = shadow_v6_candidate_pg
    with _retained_sell_fill_component(admin, app, monkeypatch, fixed_minor) as source:
        planned = source.conn.execute(_PROJECT, source.params).scalar_one()
        assert isinstance(planned, dict)
        _verify(planned, source.cash, source.lot, source.config_sha, source.expected_fee,
                expected_prior=5, expected_pre_e=source.pre_e)
