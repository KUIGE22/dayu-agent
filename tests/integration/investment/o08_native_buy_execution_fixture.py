"""构造由原生封存 Q09 驱动的隔离合成 BUY 领取与首笔执行。"""

from base64 import b64decode
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobCompletion, parse_canonical_document
from dayu.investment.storage._shadow_execution_issue import issue_shadow_execution_request
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import o08_native_buy_policy_parents as parents
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement_chain
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as funding
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment.o16_opening_map_fixture import OpeningLot, OpeningResourceIds, stage_typed_opening_map
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.shadow_execution_cli_fixture import run_shadow_execution_cli

_PG_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)
_MARKET_DOCUMENT = sources.market._market_document
_ACK_LOSS = "synthetic O08-native BUY commit acknowledgement loss"

_CLI_EFFECT_REFERENCES = text("""
    SELECT e.effect_kind,e.economic_commit_ordinal,r.economic_operation_key_sha256,e.economic_manifest_root_sha256,
           e.economic_commit_sha256,e.execution_effect_bundle_id::text AS effect_id,
           e.effect_bundle_version AS effect_version,e.effect_bundle_sha256 AS effect_sha256
    FROM dayu_platform.execution_effect_bundles e
    JOIN dayu_platform.shadow_projection_receipts r USING (
        tenant_id,portfolio_id,portfolio_version,economic_commit_ordinal,economic_manifest_root_sha256,economic_commit_sha256
    )
    WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version,e.unit_id)=(:tenant_id,:portfolio_id,:portfolio_version,:unit_id)
      AND r.subject_kind='ECONOMIC_COMMIT'
    ORDER BY e.economic_commit_ordinal
""")
_CLI_TRANSACTION_REFERENCES = text("""
    SELECT economic_commit_ordinal,economic_transaction_ordinal,ledger_transaction_id::text AS ledger_transaction_id,
           transaction_version,transaction_fingerprint
    FROM dayu_platform.shadow_ledger_transactions
    WHERE (tenant_id,portfolio_id,portfolio_version)=(:tenant_id,:portfolio_id,:portfolio_version)
      AND economic_commit_ordinal BETWEEN 2 AND 3
    ORDER BY economic_commit_ordinal,economic_transaction_ordinal
""")


@dataclass(frozen=True)
class NativeBuyMarket:
    """首写 Q03/Q04 和原公开 BUY 共用的已提交市场来源。"""

    quote: Row
    quote_source: dict[str, JsonValue]
    tradability: dict[str, JsonValue]
    calendar: dict[str, JsonValue]
    approvals: tuple[dict[str, JsonValue], ...]
    as_of_at: datetime
    cutoff_at: datetime
    next_open_at: datetime
    window: dict[str, JsonValue]
    security_id: UUID
    max_quote_age_us: int


def _read_source(conn: Connection, tenant: UUID, identity: dict[str, JsonValue]) -> Row:
    """回读完整已封存 Q02，来源身份或状态不匹配时抛出断言。"""
    assert isinstance(artifact := identity["artifact_id"], str)
    stored = dict(conn.execute(parents._ARTIFACT_READ, {
        **identity, "tenant_id": tenant, "artifact_id": UUID(artifact),
    }).mappings().one())
    assert str(stored["tenant_id"]) == identity["tenant_id"] and stored["state"] == "SEALED"
    return stored


def _market_document(
    scope: Row, deviation: str, knowledge: dict[str, JsonValue], unit: dict[str, JsonValue],
) -> tuple[dict[str, JsonValue], list[JsonValue], str]:
    """以同一知识窗和实际 Q09 映射重用原合成正式收盘报价语法。"""
    document, roster, calendar_digest = _MARKET_DOCUMENT(scope, deviation)
    quotes = document["quotes"]
    assert isinstance(quotes, list) and isinstance(quote := quotes[0], dict)
    quote.update(instrument=unit["execution_instrument"], currency_unit=unit["currency_unit"],
                 quantity_unit=unit["quantity_unit"])
    document["knowledge"] = dict(knowledge)
    return document, roster, calendar_digest


def prepare_native_buy_market(
    admin: Engine, policy: Row, *, security_id: UUID | None = None, quote_price_minor: int | None = None,
) -> NativeBuyMarket:
    """按提交 Q09 的真实知识窗、证券映射和日历提交独立合成 Q02 报价及可交易性。

    Args:
        admin: 已安装原物理约束的隔离管理引擎。
        policy: 原 O08 公开入口提交的精确 Q09 整行。
        security_id: 使用原 QP 中的指定证券。省略时使用首项。
        quote_price_minor: 可选合成成交单价。省略时沿用原报价夹具。
    Returns:
        用于首写 Q03/Q04 和原应用执行的完整持久来源。
    Raises:
        AssertionError: 策略、来源键或合成执行范围不一致。
        SQLAlchemyError: 原物理父链不可读取或拒绝写入。
    """
    tenant, raw = policy["tenant_id"], policy["policy_bytes"]
    assert isinstance(tenant, UUID) and isinstance(raw, bytes) and policy["currency"] == "USD"
    document: JsonValue = loads(raw)
    assert isinstance(document, dict) and isinstance(unit_source := document["unit_policy_manifest"], dict)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        identity = parents._read_policy(conn, policy)
        manifest_row = _read_source(conn, tenant, unit_source)
        assert isinstance(manifest_raw := manifest_row["inline_bytes"], bytes)
        manifest: JsonValue = loads(manifest_raw)
        assert isinstance(manifest, dict) and isinstance(knowledge := manifest["knowledge"], dict)
        assert knowledge == document["knowledge"] and knowledge["timezone_name"] == "UTC"
        assert isinstance(units := manifest["unit_policies"], list) and units
        unit = units[0]
        if security_id is not None:
            [unit] = [item for item in units if isinstance(item, dict) and item["security_id"] == str(security_id)]
        assert isinstance(unit, dict) and isinstance(size := unit["lot_size"], int) and size > 0
        assert isinstance(raw_security := unit["security_id"], str)
        security = UUID(raw_security)
        assert isinstance(mapping := unit["execution_instrument"], dict)
        assert isinstance(instrument := mapping["source"], dict)
        assert isinstance(calendar := knowledge["calendar"], dict)
        assert isinstance(tz_material := knowledge["timezone_material"], dict)
        assert isinstance(weights := manifest["strategy_weights_source"], dict)
        assert isinstance(window := knowledge["window"], dict)
        assert isinstance(window_id := window["execution_window_id"], str)
        assert isinstance(as_of := knowledge["as_of_at"], str) and isinstance(cutoff := knowledge["cutoff_at"], str)
        as_of_at, cutoff_at = datetime.fromisoformat(as_of), datetime.fromisoformat(cutoff)
        assert as_of_at == cutoff_at and cutoff_at.utcoffset() == timedelta(0)
        assert type(max_age := document["reference_max_age_microseconds"]) is int and max_age >= 0
        calendar_row = _read_source(conn, tenant, calendar)
        assert isinstance(calendar_raw := calendar_row["inline_bytes"], bytes)
        calendar_document: JsonValue = loads(calendar_raw)
        assert isinstance(calendar_document, dict) and isinstance(days := calendar_document["days"], list)
        assert len(days) == 2 and isinstance(first := days[0], dict) and isinstance(second := days[1], dict)
        assert first["market_date"] == cutoff_at.date().isoformat()
        assert isinstance(next_open_us := second["open_pg_us"], str)
        next_open = _PG_EPOCH + timedelta(microseconds=int(next_open_us))
        assert next_open > cutoff_at and second["market_date"] == next_open.date().isoformat()
        scope: Row = {"tenant_id": tenant, "security_id": security, "execution_window_id": UUID(window_id)}

        def selected(scope: Row, deviation: str) -> tuple[dict[str, JsonValue], list[JsonValue], str]:
            """将既有报价构造器限定为本策略的单一执行窗口。"""
            document, roster, calendar_digest = _market_document(scope, deviation, knowledge, unit)
            if quote_price_minor is not None:
                assert isinstance(quotes := document["quotes"], list) and isinstance(quote := quotes[0], dict)
                quote["price_minor"] = quote_price_minor
            return document, roster, calendar_digest

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sources, "_STAMP", cutoff_at)
            patch.setattr(sources.market, "_TIMESTAMP", cutoff_at)
            patch.setattr(sources.market, "_CUT", cutoff)
            patch.setattr(sources.market, "_market_document", selected)
            quote, market_knowledge, _, _ = sources._market_artifact(
                conn, tenant, scope, instrument, calendar, tz_material,
            )
            tradability, carrier, _ = sources._tradability_artifact(conn, tenant, scope, market_knowledge, tradable=True)
        row = _read_source(conn, tenant, quote)
        assert parents._read_policy(conn, policy) == identity
    approved_sources = {
        source["artifact_id"]: source
        for source in (quote, tradability, calendar, carrier, unit_source, weights, instrument, tz_material)
    }
    assert isinstance(sources_document := manifest["sources"], dict)
    assert isinstance(roster := sources_document["sources"], list)
    for source_ref in roster:
        assert isinstance(source_ref, dict)
        intrinsic = {key: value for key, value in source_ref.items() if key not in ("role", "ordinal")}
        assert isinstance(source_id := intrinsic["artifact_id"], str)
        assert approved_sources.setdefault(source_id, intrinsic) == intrinsic
    return NativeBuyMarket(
        row, quote, tradability, calendar, tuple(approved_sources.values()),
        as_of_at, cutoff_at, next_open, window, security, max_age,
    )


def _seed_portfolio(
    conn: Connection, experiment: Row, tenant: UUID, stamp: datetime, market: NativeBuyMarket,
    *, assessment_funding: Row | None = None, registered_arm_id: UUID | None = None,
    opening_ids: OpeningResourceIds | None = None, registered_arm_code: str = "Q0",
    shared_funding: dict[str, JsonValue] | None = None,
) -> Row:
    """在指定事务、实验及时间写入 Q0/Q15，返回 Q15，父键或资金来源失配时报错。"""
    experiment_key = {name: experiment[name] for name in phase._EXPERIMENT_KEY}
    if registered_arm_id is None:
        assert registered_arm_code == "Q0"
        arm = {**phase._arm(experiment_key), "created_at": stamp}
        phase._insert(conn, phase._ARMS, arm)
        registered_arm_id = arm["arm_id"]
        assert isinstance(registered_arm_id, UUID)
    identity = {**experiment_key, "arm_id": registered_arm_id, "arm_code": registered_arm_code,
                **phase.snapshots._ids("portfolio")}
    root, commit = phase._named_digest("o08-genesis-manifest"), phase._named_digest("o08-genesis-commit")
    if opening_ids is None:
        funding_source = genesis._typed_artifact(conn, tenant, "funding") if assessment_funding is None else assessment_funding
        parents = {**funding_source, **genesis._typed_artifact(conn, tenant, "opening"),
                   "opening_manifest_sha256": phase._named_digest("o08-opening")}
    else:
        assert assessment_funding is None
        parents = stage_typed_opening_map(
            conn, identity, opening_ids, stamp, market.security_id, market.cutoff_at.date().isoformat(), balance=1000,
            shared_funding=shared_funding,
        )
    portfolio: Row = {
        **identity, **parents, "base_currency": "USD",
        "head_economic_commit_ordinal": 0, "head_economic_manifest_root_sha256": root,
        "head_economic_commit_sha256": commit, "state": "OPEN", "row_version": 0, "created_at": stamp,
    }
    genesis._insert(conn, genesis._PORTFOLIO, portfolio)
    genesis._insert(conn, genesis._RECEIPT, {
        **identity, "projection_receipt_id": uuid4(), "projection_receipt_version": 1,
        "subject_kind": "ECONOMIC_COMMIT", "economic_operation_kind": "OPENING",
        "economic_operation_key_sha256": phase._named_digest("o08-genesis-operation"),
        "economic_commit_ordinal": 0, "economic_manifest_root_sha256": root, "economic_commit_sha256": commit,
        "authority_commit_ordinal": 0, "authority_manifest_root_sha256": root, "authority_commit_sha256": commit,
        "economic_business_manifest_sha256": phase._named_digest("o08-genesis-business"), "observed_row_version": 0,
        "observed_projection_sha256": phase._named_digest("o08-genesis-projection"),
        "projection_receipt_sha256": phase._named_digest("o08-genesis-receipt"), "observed_at": stamp, "created_at": stamp,
    })
    return portfolio


def _seed_opening_lots(
    conn: Connection, portfolio: Row, entries: tuple[OpeningLot, ...], security: UUID, market_date: str, stamp: datetime,
) -> list[Row]:
    """按组合与开仓清单写入合成 Q17 后像并返回原顺序。原表守卫拒绝时传播异常。"""
    lots: list[Row] = []
    for entry in entries:
        lot: Row = {
            **{name: portfolio[name] for name in genesis._IDENTITY}, "lot_id": entry.lot,
            "security_id": entry.security_id or security, "acquired_market_date": entry.acquired_on(market_date),
            "creation_origin": "OPENING", "quantity": entry.quantity, "settled_quantity": entry.quantity,
            "reserved_quantity": 0, "unit_cost_minor": 137, "currency": "USD", "row_version": 0,
            "lot_creation_sha256": phase._named_digest(f"o08-opening-lot-creation:{entry.lot}"),
            "projection_sha256": phase._named_digest(f"o08-opening-lot-projection:{entry.lot}"), "created_at": stamp,
        }
        opening._insert_resource(conn, opening._LOT, lot)
        lots.append(lot)
    return lots


def prepare_native_buy_preproposal_scope(
    conn: Connection, policy: Row, experiment: Row, unit: Row, market: NativeBuyMarket,
    *, slot_sha256: str, assessment_funding: Row | None = None, registered_arm_id: UUID | None = None,
    opening_ids: OpeningResourceIds | None = None,
) -> tuple[Row, Row, Row, datetime]:
    """按原 Q12 和行情准备 Q15、开仓批次及执行槽。时点或范围失配时抛异常。"""
    tenant = policy["tenant_id"]
    assert isinstance(tenant, UUID) and unit["security_id"] == market.security_id
    assert all(unit[key] == experiment[key] for key in phase._EXPERIMENT_KEY)
    stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime) and market.cutoff_at <= stamp < market.next_open_at
    portfolio = _seed_portfolio(
        conn, experiment, tenant, stamp, market, assessment_funding=assessment_funding, registered_arm_id=registered_arm_id,
        opening_ids=opening_ids,
    )
    entries = (OpeningLot(uuid4(), uuid4()),) if opening_ids is None else opening_ids.lots
    lots = _seed_opening_lots(conn, portfolio, entries, market.security_id, market.cutoff_at.date().isoformat(), stamp)
    phase._seed_unit_eligibility(conn, unit, "ELIGIBLE")
    unit_key = {name: unit[name] for name in phase._UNIT_KEY}
    assert isinstance(window := market.window["execution_window_id"], str)
    scope: Row = {**unit_key, "execution_window_id": UUID(window)}
    phase._insert(conn, phase._SLOTS, {
        **scope, "arm_id": portfolio["arm_id"], "arm_code": portfolio["arm_code"], "decision_slot_id": uuid4(),
        "slot_policy_sha256": phase._named_digest("o08-buy-slot-policy"),
        "slot_sha256": slot_sha256, "created_at": stamp,
    })
    return portfolio, lots[0], scope, stamp


def _seed_buy_parents(
    conn: Connection, policy: Row, experiment: Row, unit: Row, market: NativeBuyMarket,
    *, slot_sha256: str, assessment_funding: Row | None = None,
) -> Row:
    """把已有 Q12 及合成经济前置链交给原 C0 规范器和 O44 开仓。"""
    portfolio, lot, scope, stamp = prepare_native_buy_preproposal_scope(
        conn, policy, experiment, unit, market, slot_sha256=slot_sha256, assessment_funding=assessment_funding,
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(physical, "_unit_scope", lambda *_: (scope, {key: policy[key] for key in physical._POLICY_KEY}))
        patch.setattr(physical, "_STAMP", stamp)
        proposal = physical.seed_risk_chain(conn, portfolio, lot, side="BUY")
    digest = sources.c0._seal_fixture(conn, proposal)
    funding._seed_opening_funding(conn, proposal, balance=1000)
    return {**proposal, "proposal_sha256": digest}


def _settlement_deadline_us(policy: Row) -> int:
    """从已封存 Q09 的原风险回退字节读取正整数微秒结算期限。"""
    assert isinstance(policy_bytes := policy["policy_bytes"], bytes)
    document: JsonValue = loads(policy_bytes)
    assert isinstance(document, dict) and isinstance(envelope := document["risk_t1_fallback"], dict)
    assert isinstance(encoded := envelope["canonical_bytes_base64"], str)
    raw = b64decode(encoded, validate=True)
    assert len(raw) == envelope["byte_length"]
    assert sha256(raw).hexdigest() == envelope["raw_sha256"] == policy["risk_t1_fallback_sha256"]
    risk: JsonValue = loads(raw)
    assert isinstance(risk, dict) and isinstance(settlement_policy := risk["settlement"], dict)
    assert type(delay := settlement_policy["deadline_after_due_us"]) is int and 0 < delay <= 2**63 - 1
    return delay


def _activate_buy_config(
    admin: Engine, tenant: UUID, market: NativeBuyMarket, deadline_us: int, monkeypatch: pytest.MonkeyPatch,
    *, producer_body_sha256: str = buy._COMBINED_BODY_SHA,
    expected: tuple[int, int, int] | tuple[None, None, None] = (None, None, None),
) -> None:
    """通过既有发布角色提交已审核同窗配置，来源审核保留完整 Q02 身份。"""
    config, binding = sources.config, sources.binding
    with monkeypatch.context() as patch:
        patch.setattr(config, "_BODY", producer_body_sha256)
        document, _ = config._config(tenant, [market.quote_source, market.tradability, market.calendar])
        assert isinstance(selection := document["selection"], dict)
        selection["max_quote_age_us"] = min(2_000_000, market.max_quote_age_us)
        document["window"] = {**market.window, "knowledge_cutoff": sources._wire_timestamp(market.cutoff_at)}
        document["settlement"] = {"deadline_after_open_us": deadline_us}
        with binding._publisher_engine(admin) as (publisher, login):
            with admin.begin() as conn:
                phase.snapshots._set_tenant(conn, tenant)
                release = binding._release(conn, tenant, login, document, version=(expected[1] or 0)+1)
                assert isinstance(config_sha := release["config_hash"], str)
                for identity in market.approvals:
                    sources._approve(conn, tenant, config_sha, identity)
            with publisher.begin() as conn:
                binding._scope_publisher(conn, release)
                conn.execute(binding._PUBLISH, release).one()
                conn.execute(binding._ACTIVATE, binding._activate_params(release, expected=expected)).one()


def _read_economic_rows(
    conn: Connection, tenant: UUID, tables: tuple[str, ...],
) -> dict[str, tuple[str, ...]]:
    """参数为独立读回事务、合成租户和固定表名。返回行及其物理版本，查询失败时抛异常。"""
    return {
        table: tuple(conn.execute(text(f"""
            SELECT pg_catalog.jsonb_build_array(r.xmin::text,r.ctid::text,pg_catalog.to_jsonb(r))::text
            FROM {table} AS r WHERE r.tenant_id=:tenant_id ORDER BY 1
        """), {"tenant_id": tenant}).scalars())
        for table in tables
    }


def _buy_replay_state(admin: Engine, tenant: UUID) -> dict[str, tuple[str, ...]]:
    """参数为隔离管理引擎和合成租户。只读返回组合 BUY 的业务行和版本，查询失败时抛异常。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        return _read_economic_rows(conn, tenant, buy.fill._TABLES)


def execute_native_buy_with_o08_policy(
    admin: Engine, app: Engine, policy: Row, experiment: Row, unit: Row, market: NativeBuyMarket,
    monkeypatch: pytest.MonkeyPatch, *, slot_sha256: str | None = None, assessment_funding: Row | None = None,
) -> tuple[Row, Row]:
    """经原公开入口签发、领取及执行已连接原生 Q09 的首笔合成 BUY。

    Args:
        admin: 已 co-install 原公开组合入口的隔离管理引擎。
        app: 仅授权原应用入口和 JobStore 的引擎。
        policy: O08 原生封存并已提交的 Q09。
        experiment: 使用该 Q09 的已提交 Q10。
        unit: 首写已使用真实 Q02 报价及同日历窗的 Q12。
        market: 首写 Q03/Q04 使用的同一已提交报价和出版来源。
        monkeypatch: 固定原组合生产者版本并在真实提交后模拟连接丢失确认。
        slot_sha256: Q13 预声明的 Q0 槽摘要。
        assessment_funding: Q07 使用的期初资金工件，首份 Q15 同时引用该工件。
    Returns:
        原执行 Job 的领取参数以及该次提交创建的完整 Q21。
    Raises:
        AssertionError: 原父链、业务效果、独立回读或 Q09 物理版本失配。
        SQLAlchemyError: 原公开调用或物理保护拒绝写入。
    """
    tenant = policy["tenant_id"]
    assert isinstance(tenant, UUID)
    proposal, predecessor, deadline = _prepare_native_buy_execution(
        admin, tenant, policy, experiment, unit, market, monkeypatch,
        slot_sha256=slot_sha256, assessment_funding=assessment_funding,
    )
    due = market.next_open_at
    params, _ = sources.v6._seed_request(admin, retained_proposal=proposal)
    claim = sources._issue_and_claim(app, params)
    with admin.begin() as conn:
        sources.v6._tenant(conn, claim)
        lease = buy._lease(conn, claim)
    worker = Principal(tenant_id=lease.tenant_id, user_id="synthetic-fill-source-selection").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    lease = store.heartbeat(worker, lease).claim.lease
    original_commit = app.dialect.do_commit
    with app.connect() as conn:
        writer = conn.connection.driver_connection

        def commit_then_drop_ack(connection: PoolProxiedConnection) -> None:
            """按原驱动真实提交，随后仅向首写连接抛出确认丢失。"""
            original_commit(connection)
            if connection.driver_connection is writer:
                raise OSError(_ACK_LOSS)

        transaction = conn.begin()
        writer_pid = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        sources.v6._tenant(conn, claim)
        result = conn.execute(buy.admission._CALL, claim).scalar_one()
        assert result["replayed"] is False
        assert [entry["economic_commit_ordinal"] for entry in result["effects"]] == [2, 3]
        assert [(row["economic_commit_ordinal"], row["economic_transaction_ordinal"])
                for row in result["transactions"]] == [(2, 0), (3, 0), (3, 1), (3, 2)]
        assert isinstance(wire := result["result_bytes"], str)
        raw = bytes.fromhex(wire.removeprefix("\\x"))
        payload = loads(raw)
        assert buy.codec._canonical(payload) == raw and sha256(raw).hexdigest() == result["result_sha256"]
        assert payload["effects"] == result["effects"] and payload["transactions"] == result["transactions"]
        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_drop_ack)
            with pytest.raises(OSError, match=_ACK_LOSS):
                transaction.commit()
        conn.invalidate()
    app.dispose()
    with admin.begin() as conn:
        sources.v6._tenant(conn, claim)
        obligation: Row = dict(conn.execute(settlement_chain._OBLIGATION, claim).mappings().one())
        assert (obligation["original_available_at"], obligation["deadline_at"]) == (due, deadline)
    after_commit = _buy_replay_state(admin, tenant)
    assert len(after_commit[buy.admission._RETAINED]) == len(after_commit[buy.fill._RETAINED]) == 1
    lease = store.heartbeat(worker, lease).claim.lease
    assert lease.raw_token == claim["lease_token"] and lease.fence == claim["fence"]
    with app.begin() as conn:
        sources.v6._tenant(conn, claim)
        assert conn.connection.driver_connection is not writer
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
        assert conn.execute(buy.admission._CALL, claim).scalar_one() == {**result, "replayed": True}
    assert _buy_replay_state(admin, tenant) == after_commit
    with admin.begin() as conn:
        sources.v6._tenant(conn, claim)
        assert dict(conn.execute(settlement_chain._OBLIGATION, claim).mappings().one()) == obligation
        assert parents._read_policy(conn, policy) == predecessor
        assert _read_source(conn, tenant, market.quote_source) == market.quote
    completion = JobCompletion(parse_canonical_document(
        raw.decode(), schema_name="shadow_execution_result.v1", schema_version=1,
    ))
    assert completion.result.sha256 == result["result_sha256"]
    lease = store.heartbeat(worker, lease).claim.lease
    receipt = store.complete(worker, lease, completion)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result == completion.result
    assert receipt.attempt_id == lease.attempt_id and receipt.job_id == lease.job_id
    return claim, obligation



def _prepare_native_buy_execution(
    admin: Engine, tenant: UUID, policy: Row, experiment: Row, unit: Row, market: NativeBuyMarket,
    monkeypatch: pytest.MonkeyPatch, *, slot_sha256: str | None = None, assessment_funding: Row | None = None,
) -> tuple[Row, tuple[Row, int], datetime]:
    """用原生 Q09、Q10 和 Q12 组装受保护 BUY。返回提案、原策略行和结算截止时间，安装或绑定失败时抛异常。"""
    due = market.next_open_at
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        predecessor = parents._read_policy(conn, policy)
        deadline_us = _settlement_deadline_us(policy)
        deadline = due + timedelta(microseconds=deadline_us)
        proposal = _seed_buy_parents(
            conn, policy, experiment, unit, market,
            slot_sha256=slot_sha256 if slot_sha256 is not None else phase._named_digest("o08-buy-slot"),
            assessment_funding=assessment_funding,
        )
        settlement._seed_pending_job_definition(conn, tenant, UUID(int=1), due, deadline)
        head, _ = settlement.seed_settlement_knowledge_genesis(conn, experiment)
        settlement._insert(conn, "settlement_knowledge_heads", head)
    _activate_buy_config(admin, tenant, market, deadline_us, monkeypatch)
    return proposal, predecessor, deadline


def execute_native_buy_using_cli(
    admin: Engine, app: Engine, policy: Row, experiment: Row, unit: Row, market: NativeBuyMarket,
    monkeypatch: pytest.MonkeyPatch, workspace: Path,
) -> Row:
    """签发原生 BUY，再由实际 CLI 领取和执行。返回该次提交的原 Q21，回执、原账本或策略漂移时抛断言。"""
    tenant = policy["tenant_id"]
    assert isinstance(tenant, UUID)
    proposal, predecessor, deadline = _prepare_native_buy_execution(admin, tenant, policy, experiment, unit, market, monkeypatch)
    params, _ = sources.v6._seed_request(admin, retained_proposal=proposal, enqueue_job=False)
    request_id, proposal_id, version, digest, bearer = (
        params["request"], params["proposal"], params["proposal_version"], params["proposal_sha"], params["bearer"],
    )
    assert isinstance(request_id, UUID) and isinstance(proposal_id, UUID)
    assert isinstance(version, int) and isinstance(digest, str) and isinstance(bearer, bytes)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-native-cli-issuance").to_scope()
    issued = issue_shadow_execution_request(
        PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True), scope,
        request_id=request_id, proposal_id=proposal_id, proposal_version=version,
        proposal_sha256=digest, raw_bearer=bearer,
    )
    assert not issued.replayed and issued.request_id == request_id
    with admin.begin() as observer:
        assert observer.execute(settlement_chain._OBLIGATION, params).one_or_none() is None
    document = run_shadow_execution_cli(admin, app, issued, workspace)
    result: JsonValue = loads(document.canonical_bytes)
    assert isinstance(result, dict)
    assert (result["tenant_id"], result["request_id"], result["job_run_id"], result["proposal_id"],
            result["proposal_version"], result["proposal_sha256"]) == (
        str(tenant), str(request_id), str(issued.job.job_id), str(proposal_id), version, digest,
    )
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        sources.v6._tenant(observer, params)
        obligation: Row = dict(observer.execute(settlement_chain._OBLIGATION, params).mappings().one())
        assert (obligation["original_available_at"], obligation["deadline_at"]) == (market.next_open_at, deadline)
        assert (obligation["enqueue_state"], obligation["economic_state"]) == ("PENDING", "PENDING_T1")
        assert parents._read_policy(observer, policy) == predecessor
        assert _read_source(observer, tenant, market.quote_source) == market.quote
        effects = observer.execute(_CLI_EFFECT_REFERENCES, obligation).mappings().all()
        transactions = observer.execute(_CLI_TRANSACTION_REFERENCES, obligation).mappings().all()
    assert [(row["effect_kind"], row["economic_commit_ordinal"]) for row in effects] == [("ADMISSION", 2), ("FILL", 3)]
    assert [(row["economic_commit_ordinal"], row["economic_transaction_ordinal"]) for row in transactions] == [
        (2, 0), (3, 0), (3, 1), (3, 2),
    ]
    assert result["effects"] == [{key: row[key] for key in row if key != "effect_kind"} for row in effects]
    assert result["transactions"] == [dict(row) for row in transactions]
    return obligation
