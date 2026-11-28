"""验证真实结算持仓用于 SELL 双成员资源计划，且计划不会写入经济账。"""

from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.domain.execution_math import ExecutionPrice, FeeComponent, FeeRate, FeeSchedule, sell_fee_cash_ceiling
from tests.integration.investment import buy_fill_economic_fixture as fee_fixture
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PINS = (
    ("sell-admission-members.sql", "0d20b9de2477266b2d5bcaacacdfab3eed10aceb1a16ee18f275a48e42d20e0d"),
    ("sell-admission-locked-resources.sql", "dca228728569b6c16e755053b7c3c3fa9f08f4b1b93cafbc1fb4005ca991bc25"),
)
_ENTRY = "_plan_locked_sell_admission_resources_v1"
_PLAN_DOMAIN = "DAYU_STAGED_SELL_ADMISSION_RESOURCES_V1"
_IDENTITY_TYPES = ("uuid", "uuid", "bigint", "char(64)", "uuid", "varchar(2)", "uuid", "bigint", "char(64)")
_SCOPE = " AND ".join(f"t.{name}=:{name}" for name in genesis._IDENTITY)
_Q15 = "shadow_portfolios"
_Q16 = "shadow_cash_accounts"
_Q17 = "shadow_position_lots"
_Q74 = "shadow_projection_receipts"
_ECONOMIC_TABLES = (_Q15, _Q16, _Q17, _Q74, "shadow_reservations", "shadow_ledger_transactions",
                    "shadow_ledger_postings", "shadow_admission_receipts", "shadow_admission_reservation_memberships",
                    "shadow_orders", "shadow_order_events", "shadow_fills", "shadow_fee_accruals",
                    "shadow_settlement_obligations", "execution_effect_bundles", "unit_arm_continuation_checkpoints")
_PRICE = 137
_QUANTITY = 2
_ORIGINAL_CUT_SOURCE = buy._seed_cut_source
_PLAN = text(f"""
    SELECT to_jsonb(p.risk) AS risk,to_jsonb(p.portfolio_before) AS portfolio_before,
           to_jsonb(p.cash_before) AS cash_before,to_jsonb(p.lot_before) AS lot_before,to_jsonb(p.lot_receipt) AS lot_receipt,
           p.execution_window_id,p.order_quantity,p.highest_notional_minor,p.fee_cash_required_minor,
           p.members,p.plan_bytes,p.plan_sha256
    FROM dayu_shadow_execution.{_ENTRY}(
        :tenant_id,:risk_verdict_id,CAST(:verdict_sha256 AS char(64)),CAST(:parent_key AS char(64)),
        CAST(:head_economic_commit_ordinal AS bigint),CAST(:head_economic_manifest_root_sha256 AS char(64)),
        CAST(:head_economic_commit_sha256 AS char(64)),:cash_account_id,
        :lot_receipt_id,CAST(:lot_receipt_version AS bigint),CAST(:lot_receipt_sha256 AS char(64))) p
""")
_SELL_RISK = text("""
    SELECT to_jsonb(t) FROM dayu_platform.risk_verdicts t
    WHERE (t.tenant_id,t.risk_verdict_id,t.verdict_sha256)=(:tenant_id,:risk_verdict_id,:verdict_sha256)
""")


def _fixed_fee(fixed_minor: int) -> int:
    """使用独立整数费用实现计算预期 SELL 费用。"""
    component = FeeComponent("commission", FeeRate(1, 100), FeeRate(3, 2), fixed_minor, 0, None)
    components = () if fixed_minor == 0 else (component,)
    return sell_fee_cash_ceiling(FeeSchedule("USD", components), _QUANTITY, ExecutionPrice(_PRICE, "USD"), 0)


def _seed_sell_policy(
    fixed_minor: int, conn: Connection, proposal: Row, captures: dict[str, JsonValue | bytes], *, due: datetime,
) -> None:
    """在执行前封存合成 SELL 费用，保留原 BUY 零费和已批准来源。"""
    _ORIGINAL_CUT_SOURCE(conn, proposal, captures, due=due)
    policy: JsonValue = loads(conn.execute(fee_fixture._POLICY, proposal).scalar_one())
    assert isinstance(policy, dict) and policy["slippage_ppm"] == 0
    assert policy["buy_fees"] == policy["sell_fees"] == []
    if fixed_minor:
        policy["sell_fees"] = [{
            "component_key": "commission", "notional_rate": {"numerator": 1, "denominator": 100},
            "quantity_rate": {"numerator": 3, "denominator": 2}, "fixed_minor": fixed_minor,
            "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
        }]
    projection = {key: policy[key] for key in (
        "buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method", "unit_policy_manifest",
    )}
    digest = codec._domain_hash(fee_fixture._FEE_DOMAIN, canonical_json_bytes(projection))
    policy["fee_tax_slippage_sha256"] = digest
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots p
        SET policy_bytes=:wire,fee_tax_slippage_sha256=:digest WHERE tenant_id=:tenant_id
        RETURNING dayu_platform.fee_policy_projection_json_v1(p)
    """), {**proposal, "wire": canonical_json_bytes(policy), "digest": digest}).scalar_one().encode() == canonical_json_bytes(projection)


def _seed_sell_risk(
    conn: Connection, before: Row, lot: Row, current_quantity: int, fee: int, monkeypatch: pytest.MonkeyPatch,
) -> Row:
    """只在生成合成 C0 父行时写入真实总持仓和独立费用数量。"""
    insert = physical._insert
    target = current_quantity - _QUANTITY

    def insert_sell_source(source_conn: Connection, table: str, row: Row) -> None:
        """在原物理插入前校准本夹具的数量，保留原父键和分支。"""
        values = dict(row)
        for column in ("baseline_target_quantity", "treated_target_quantity", "proposed_target_quantity", "accepted_target_quantity"):
            if column in values:
                values[column] = target
        if "current_quantity" in values:
            values["current_quantity"] = current_quantity
        if table == physical._BASELINE_LINES:
            assert values["reference_price_minor"] == _PRICE and values["delta_quantity"] == -_QUANTITY
            values["required_cash_minor"] = fee
        insert(source_conn, table, values)

    with monkeypatch.context() as patch:
        patch.setattr(physical, "_insert", insert_sell_source)
        return physical.seed_risk_chain(conn, before, lot, side="SELL")


def _source_rows(conn: Connection, scope: Row) -> tuple[Row, Row, Row, Row]:
    """按全组合键读取真实现金、BUY 成交批次及其最近 O44 LOT 回执。"""
    portfolio = dict(conn.execute(genesis._READ_PORTFOLIO, scope).mappings().one())
    cash = dict(conn.execute(text(f"""
        SELECT t.* FROM dayu_platform.{_Q16} t WHERE {_SCOPE} AND t.currency='USD'
    """), scope).mappings().one())
    lot = dict(conn.execute(text(f"""
        SELECT t.* FROM dayu_platform.{_Q17} t WHERE {_SCOPE}
          AND (t.lot_id,t.lot_creation_sha256) = (:lot_id,:lot_creation_sha256)
    """), scope).mappings().one())
    receipt = dict(conn.execute(text(f"""
        SELECT t.* FROM dayu_platform.{_Q74} t WHERE {_SCOPE}
          AND (t.subject_kind,t.lot_id,t.lot_security_id,t.lot_creation_sha256,t.observed_row_version,t.observed_projection_sha256)
            =('LOT',:lot_id,:security_id,:lot_creation_sha256,:row_version,:projection_sha256)
    """), lot).mappings().one())
    return portfolio, cash, lot, receipt


def _arguments(risk: Row, portfolio: Row, cash: Row, receipt: Row, parent: str) -> Row:
    """固定计划所需的已验证风险、头、账户和观察元组。"""
    return {**risk, **{key: portfolio[key] for key in genesis._HEAD}, "tenant": risk["tenant_id"], "parent_key": parent,
            "cash_account_id": cash["cash_account_id"], "lot_receipt_id": receipt["projection_receipt_id"],
            "lot_receipt_version": receipt["projection_receipt_version"], "lot_receipt_sha256": receipt["projection_receipt_sha256"]}


def _read_plan(conn: Connection, params: Row) -> dict[str, JsonValue | Decimal | UUID | bytes]:
    """在受保护 owner 角色读取实际锁后规划。"""
    v6._tenant(conn, params)
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    return dict(conn.execute(_PLAN, params).mappings().one())


def _reject(admin: Engine, params: Row, message: str, *, state: str = "23514") -> None:
    """检查原数据库拒绝并在退出事务后清理相关锁。"""
    with pytest.raises(DBAPIError) as rejected, admin.begin() as conn:
        _read_plan(conn, params)
    runtime._assert_rejection(rejected.value, state, message)


def _snapshot(admin: Engine, scope: Row) -> dict[str, tuple[str, ...]]:
    """单独只读快照比较经济源、余额、回执及执行父表的整行。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, {**scope, "tenant": scope["tenant_id"]})
        return {
            table: tuple(conn.execute(text(f"""
                SELECT row_to_json(t)::text FROM dayu_platform.{table} t WHERE {_SCOPE} ORDER BY 1
            """), scope).scalars())
            for table in _ECONOMIC_TABLES
        }


def _resource_hash(lot: Row, cash: Row, kind: str) -> str:
    """按原资源键字段、类型和顺序独立复算现金或持仓摘要。"""
    fields = [*zip(genesis._IDENTITY, _IDENTITY_TYPES, strict=True), ("resource_kind", "varchar(8)"),
              ("cash_account_id", "uuid"), ("cash_currency", "char(3)"), ("position_lot_id", "uuid"),
              ("position_security_id", "uuid"), ("position_lot_creation_sha256", "char(64)")]
    suffix = (cash["cash_account_id"], cash["currency"], None, None, None) if kind == "CASH" else (
        None, None, lot["lot_id"], lot["security_id"], lot["lot_creation_sha256"],
    )
    values = [*(lot[key] for key in genesis._IDENTITY), kind, *suffix]
    wire: list[JsonValue] = []
    for (label, sql_type), value in zip(fields, values, strict=True):
        item: JsonValue = None
        if sql_type == "bigint":
            assert isinstance(value, int)
            item = value
        elif value is not None:
            item = str(value)
        wire.append({"name": label, "sql_type": sql_type, "value": item})
    return codec._domain_hash("DAYU_ADMISSION_RESOURCE_IDENTITY_V1", canonical_json_bytes(wire))


def _reservation_id(key: str) -> str:
    """从原 SHA-256 UUIDv8 布局独立求取将来的预留标识。"""
    seed = canonical_json_bytes(["DAYU_STAGED_SELL_RESERVATION_ID_V1", key])
    value = bytearray.fromhex(codec._domain_hash("DAYU_ECONOMIC_UUID8_V1", seed)[:32])
    value[6] = (value[6] & 15) | 128
    value[8] = (value[8] & 63) | 128
    return str(UUID(bytes=bytes(value)))


def _verify_members(members: JsonValue, params: Row, cash: Row, lot: Row, fee: int) -> None:
    """核对两类资源、数量、零成员的空后缀和正成员的确定性标识。"""
    assert isinstance(members, list) and len(members) == 2
    assert isinstance(parent := params["parent_key"], str)
    for ordinal, (member, purpose, kind, amount) in enumerate(zip(
        members, ("SELL_QUANTITY", "SELL_FEE_CASH_CEILING"), ("QUANTITY", "CASH"), (_QUANTITY, fee), strict=True,
    )):
        resource = _resource_hash(lot, cash, kind) if amount else None
        key = codec._domain_hash("DAYU_STAGED_SELL_RESERVATION_KEY_V1", canonical_json_bytes([
            str(params["tenant_id"]), str(params["execution_window_id"]), parent, ordinal, purpose,
        ])) if amount else None
        assert member == {
            "membership_ordinal": ordinal, "reservation_purpose": purpose, "resource_kind": kind, "required_amount": amount,
            "resource_identity_sha256": resource, "reservation_effect_key_sha256": key,
            "reservation_id": _reservation_id(key) if key is not None else None,
            "cash_account_id": str(cash["cash_account_id"]) if kind == "CASH" and amount else None,
            "cash_currency": cash["currency"] if kind == "CASH" and amount else None,
            "position_lot_id": str(lot["lot_id"]) if kind == "QUANTITY" else None,
            "position_security_id": str(lot["security_id"]) if kind == "QUANTITY" else None,
            "position_lot_creation_sha256": lot["lot_creation_sha256"] if kind == "QUANTITY" else None,
        }


@pytest.mark.parametrize("fixed_minor", (0, 3, 750), ids=("zero-cash-member", "positive-fee", "no-proceeds-funding"))
def test_staged_sell_admission_resources_use_native_settled_lot(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, fixed_minor: int,
) -> None:
    """对照真实 O15 前后同一 lot，并按费用分支核验只读 SELL 规划。"""
    admin, app = shadow_v6_candidate_pg
    monkeypatch.setattr(buy.settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(buy, "_seed_cut_source", partial(_seed_sell_policy, fixed_minor))
    buy._install_lanes(admin)
    obligation, claim = buy._fill_buy(admin, app, monkeypatch)
    fee = _fixed_fee(fixed_minor)
    assert fee == {0: 0, 3: 9, 750: 756}[fixed_minor]
    with admin.begin() as conn:
        v6._tenant(conn, claim)
        for source, pin in _PINS:
            staged._install_candidate(conn, source, pin)
        before, cash, lot, early_receipt = _source_rows(conn, obligation)
        assert (lot["quantity"], lot["settled_quantity"], early_receipt["economic_commit_ordinal"]) == (_QUANTITY, 0, 3)
        current = conn.execute(text(f"""
            SELECT sum(t.quantity) FROM dayu_platform.{_Q17} t WHERE {_SCOPE} AND t.security_id=:security_id
        """), obligation).scalar_one()
        assert isinstance(current, Decimal) and int(current) == current
        risk = _seed_sell_risk(conn, before, lot, int(current), fee, monkeypatch)
    parent_key = sha256(b"synthetic staged SELL admission parent").hexdigest()
    pending = _arguments(risk, before, cash, early_receipt, parent_key)
    before_rejection = _snapshot(admin, obligation)
    _reject(admin, pending, "SHADOW_SELL_ADMISSION_QUANTITY_UNAVAILABLE")
    assert _snapshot(admin, obligation) == before_rejection
    buy._settle_buy(admin, app, obligation, claim)
    with admin.begin() as conn:
        v6._tenant(conn, claim)
        portfolio, cash, lot, receipt = _source_rows(conn, obligation)
        assert (lot["settled_quantity"], lot["reserved_quantity"], receipt["economic_commit_ordinal"]) == (_QUANTITY, 0, 4)
        assert receipt["projection_receipt_id"] != early_receipt["projection_receipt_id"]
        unreserved = Decimal(str(cash["balance_minor"])) - Decimal(str(cash["reserved_minor"]))
        expected_risk = conn.execute(_SELL_RISK, risk).scalar_one()
        expected_sources = {
            field: conn.execute(text(f"""
                SELECT to_jsonb(t) FROM dayu_platform.{table} t WHERE {_SCOPE} {key}
            """), row).scalar_one()
            for field, table, row, key in (
                ("portfolio_before", _Q15, portfolio, ""), ("cash_before", _Q16, cash, "AND cash_account_id=:cash_account_id"),
                ("lot_before", _Q17, lot, "AND lot_id=:lot_id"),
                ("lot_receipt", _Q74, receipt, "AND projection_receipt_id=:projection_receipt_id"),
            )
        }
    ready = _arguments(risk, portfolio, cash, receipt, parent_key)
    retained = _snapshot(admin, obligation)
    v6._assert_rejected(app, _PLAN, ready, "42501", f"permission denied for function {_ENTRY}")
    _reject(admin, {**ready, "verdict_sha256": "0" * 64}, "SHADOW_SELL_ADMISSION_SOURCE_INVALID")
    _reject(admin, {**ready, "cash_account_id": uuid4()}, "SHADOW_SELL_ADMISSION_SOURCE_INVALID")
    _reject(admin, {**pending, **{key: ready[key] for key in genesis._HEAD}}, "SHADOW_SELL_ADMISSION_LOT_STALE")
    _reject(admin, {**ready, **{key: pending[key] for key in genesis._HEAD}}, "SHADOW_SELL_ADMISSION_HEAD_STALE")
    if fixed_minor == 750:
        assert unreserved < fee <= unreserved + _QUANTITY * _PRICE
        _reject(admin, ready, "SHADOW_SELL_ADMISSION_FEE_CASH_UNAVAILABLE")
    else:
        assert unreserved >= fee
        with admin.begin() as conn:
            plan = _read_plan(conn, ready)
        with admin.begin() as conn:
            assert _read_plan(conn, ready) == plan
        assert plan["risk"] == expected_risk
        assert all(plan[name] == value for name, value in expected_sources.items())
        assert (plan["execution_window_id"], plan["order_quantity"], plan["highest_notional_minor"], plan["fee_cash_required_minor"]) == (
            ready["execution_window_id"], _QUANTITY, _QUANTITY * _PRICE, fee,
        )
        members = plan["members"]
        assert isinstance(members, list)
        _verify_members(members, ready, cash, lot, fee)
        raw = plan["plan_bytes"]
        assert isinstance(raw, bytes) and canonical_json_bytes(loads(raw)) == raw
        assert plan["plan_sha256"] == codec._domain_hash(_PLAN_DOMAIN, raw)
        expected_suffix = [str(_QUANTITY), str(_PRICE), str(_QUANTITY * _PRICE), str(fee), members]
        assert loads(raw)[-5:] == expected_suffix
    assert _snapshot(admin, obligation) == retained
