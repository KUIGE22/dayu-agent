"""为原 O15 结算的全历史校验构造一笔合成 BUY FILL。"""

from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from uuid import uuid4

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o15_admission_history import (
    AdmissionHistory,
    Row,
    build_ledger_hashes,
    effect_lineage,
    fields,
    reservation_posting_fields,
)
from tests.integration.investment.o15_fill_manifest import apply_fill_manifest

_UNIT_LOCATION = (*phase._UNIT_KEY[4:], "execution_window_id")
_SCOPE = (*genesis._IDENTITY, *_UNIT_LOCATION)
_ORDER_KEY = ("order_id", "order_version", "order_sha256")
_FILL_KEY = ("fill_id", "fill_ordinal", "fill_sha256")
_BUNDLE = ("bundle_effect_kind", "bundle_effect_ordinal", "execution_effect_bundle_id",
           "effect_bundle_version", "effect_bundle_sha256")
_LEDGER_ID = ("ledger_transaction_id", "transaction_version")
_LOT_PROOF = (
    "lot_id", "lot_creation_sha256", "lot_projection_receipt_id", "lot_projection_receipt_version",
    "lot_observed_row_version", "lot_observed_projection_sha256", "lot_projection_receipt_sha256",
)
_POLICY_KEYS = (
    "header", "strategy_profile", "strategy_weight_source", "target_weight_plan_root_sha256", "knowledge",
    "currency_unit", "lot_rounding", "caution_cap_ppm", "fee_method", "buy_fees", "sell_fees", "slippage_ppm",
    "fee_tax_slippage_sha256", "risk_t1_fallback", "risk_t1_fallback_sha256", "threshold_policy_version",
    "threshold_policy", "threshold_policy_sha256", "return_method_version", "return_window_seconds",
    "return_anchor_kind", "return_anchor_timezone", "brief_policy_version", "brief_policy", "brief_policy_sha256",
    "billing_limitation_mode", "settlement_funding_cash_ordinal", "mark_max_age_microseconds",
    "reference_max_age_microseconds", "source_limits", "sources", "unit_policy_manifest", "unit_policy_count",
    "unit_policy_manifest_root_sha256",
)
_TABLES = frozenset(("shadow_fee_accruals", "shadow_order_events", "shadow_ledger_transactions",
                     "shadow_ledger_postings"))
_UNIT_POLICY_SCHEMA = "investment.execution-unit-policy-manifest"
_PRODUCER_SCHEMA = "fixture.o15-unit-policy"
_STAMP = phase._STAMP
_CURRENCY = "USD"
_FEE_LEAF = text("""
    SELECT dayu_platform.fee_leaf_sha256_v1(
        json_populate_record(NULL::dayu_platform.shadow_fee_accruals, CAST(:fee AS json)),
        f, p
    )
    FROM dayu_platform.shadow_fills f
    JOIN dayu_platform.quant_experiment_units u
      ON (u.tenant_id, u.unit_id, u.unit_version, u.unit_sha256)
       = (f.tenant_id, f.unit_id, f.unit_version, f.unit_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256)
       = (u.tenant_id, u.policy_snapshot_id, u.policy_snapshot_version, u.policy_snapshot_sha256)
    WHERE f.tenant_id = :tenant_id AND f.fill_id = :fill_id AND f.fill_ordinal = :fill_ordinal
""")
_POST_FILL_LEDGER = text("""
    SELECT cardinality(dayu_platform._post_ledger_transaction_v1_internal(
        ARRAY(SELECT json_populate_record(NULL::dayu_platform.shadow_ledger_transactions, item)
              FROM json_array_elements(CAST(:transactions AS json)) AS item),
        ARRAY(SELECT json_populate_record(NULL::dayu_platform.shadow_ledger_postings, item)
              FROM json_array_elements(CAST(:postings AS json)) AS item)
    ))
""")


@dataclass(frozen=True, slots=True)
class FillHistory:
    """已计算原哈希的三笔 FILL 事务和六个分录。"""

    transactions: tuple[Row, ...]
    postings: tuple[Row, ...]

    @property
    def t1_transaction(self) -> Row:
        """返回 Q21 需要的 T1_CREATE 原事务。缺失时抛 IndexError。"""
        return self.transactions[-1]


def _insert(conn: Connection, table: str, row: Row) -> None:
    """将 row 写入固定合成夹具 table，无返回值，数据库拒绝时传播异常。"""
    assert table in _TABLES
    columns = ", ".join(row)
    bindings = ", ".join(f":{key}" for key in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{table} ({columns}) VALUES ({bindings})"), row)


def _ledger(
    conn: Connection, effect: Row, kind: str, role: str, ordinal: int, amount: int, debit: Row, credit: Row,
) -> tuple[Row, tuple[Row, ...]]:
    """由合成 FILL effect、金额、序号和借贷资源生成已计算原哈希的事务及分录。"""
    tx: Row = {
        **fields(effect, (*genesis._IDENTITY, *physical._ECONOMIC_TRIPLE, "security_id")),
        **effect_lineage(effect, "effect_"),
        "ledger_transaction_id": uuid4(), "transaction_version": 1, "transaction_kind": kind,
        "economic_transaction_ordinal": ordinal, "transaction_amount_minor": amount,
        "currency": _CURRENCY, "created_at": effect["created_at"],
    }
    common = fields(tx, (*genesis._IDENTITY, *_LEDGER_ID, "currency", "security_id", "created_at"))
    posts = (
        {**common, **debit, "posting_ordinal": 0, "debit": amount, "credit": 0},
        {**common, **credit, "posting_ordinal": 1, "debit": 0, "credit": amount},
    )
    return build_ledger_hashes(conn, tx, posts, "FILL", role)


def prepare_fill_history(
    conn: Connection, effect: Row, fill: Row, lot: Row, obligation: Row, admission: AdmissionHistory,
) -> FillHistory:
    """按合成 FILL、LOT、Q21 和 ADMISSION 准备三笔 BUY 事务。原哈希失败时传播数据库异常。"""
    quantity, notional = fill["quantity"], fill["notional_minor"]
    assert type(quantity) is int and type(notional) is int and fill["fill_side"] == "BUY"
    clearing: Row = {"account_kind": "SYSTEM_EQUITY", "system_account_code": "TRADE_CLEARING"}
    reserved: Row = {
        "account_kind": "CASH_RESERVED",
        **reservation_posting_fields(admission.reservation),
        "cash_account_id": admission.cash["cash_account_id"], "cash_currency": admission.cash["currency"],
    }
    position: Row = {
        "account_kind": "POSITION_AVAILABLE", "position_lot_id": lot["lot_id"],
        "position_security_id": lot["security_id"], "position_lot_creation_sha256": lot["lot_creation_sha256"],
    }
    settlement: Row = {
        "account_kind": "SETTLEMENT_OBLIGATION", "settlement_obligation_id": obligation["obligation_id"],
        **fields(obligation, (*_UNIT_LOCATION, *_ORDER_KEY, *_FILL_KEY, *_LOT_PROOF), "obligation_"),
    }
    cash_tx, cash_posts = _ledger(conn, effect, "FILL_CASH", "FILL_CASH_BUY", 0, notional, clearing, reserved)
    pos_tx, pos_posts = _ledger(conn, effect, "FILL_POSITION", "FILL_POSITION_BUY", 1, quantity, position, clearing)
    t1_tx, t1_posts = _ledger(conn, effect, "T1_CREATE", "T1_CREATE", 2, quantity, settlement, position)
    return FillHistory((cash_tx, pos_tx, t1_tx), (*cash_posts, *pos_posts, *t1_posts))


def _seed_zero_fee_policy(conn: Connection, fill: Row) -> str:
    """为同一合成单元的策略补固定零费率投影。返回费用域摘要，数据库拒绝时传播异常。"""
    tenant = fill["tenant_id"]
    artifact_id = uuid4()
    artifact = planner._canonical({"fee_schedule": "zero", "fixture": "o15-fill"})
    producer = planner._canonical({"fixture": "o15-fill-unit-policy"})
    identity = {
        "tenant_id": str(tenant), "artifact_id": str(artifact_id), "artifact_version": 1,
        "artifact_content_sha256": sha256(artifact).hexdigest(),
        "schema_name": _UNIT_POLICY_SCHEMA, "schema_version": 1, "state": "SEALED",
        "producer_receipt_schema_name": _PRODUCER_SCHEMA, "producer_receipt_schema_version": 1,
        "producer_receipt_sha256": sha256(producer).hexdigest(),
    }
    genesis._insert(conn, "dayu_platform.quant_artifacts", {
        **identity, "tenant_id": tenant, "artifact_id": artifact_id,
        "media_type": "application/json", "content_mode": "INLINE",
        "inline_bytes": artifact, "producer_receipt_bytes": producer, "row_version": 1,
        "created_at": _STAMP, "sealed_at": _STAMP,
    })
    projection = {
        "buy_fees": [], "sell_fees": [], "slippage_ppm": 0,
        "currency_unit": {"currency": _CURRENCY, "minor_unit_exponent": 2},
        "fee_method": "CUMULATIVE_AFFINE_CEILING_V1", "unit_policy_manifest": identity,
    }
    digest = planner._domain_hash("DAYU_FEE_TAX_SLIPPAGE_POLICY_V1", planner._canonical(projection))
    # 同一独占夹具内补足实际 fee_policy_projection 读取的字段与闭合集合。
    policy_bytes = planner._canonical({
        **dict.fromkeys(_POLICY_KEYS), **projection, "header": {"tenant_id": str(tenant)},
        "fee_tax_slippage_sha256": digest,
    })
    projected = conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots p
           SET policy_bytes=:policy_bytes, fee_tax_slippage_sha256=:digest
          FROM dayu_platform.quant_experiment_units u
         WHERE (u.tenant_id, u.unit_id, u.unit_version, u.unit_sha256) =
               (:tenant_id, :unit_id, :unit_version, :unit_sha256)
           AND (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256) =
               (u.tenant_id, u.policy_snapshot_id, u.policy_snapshot_version, u.policy_snapshot_sha256)
         RETURNING dayu_platform.fee_policy_projection_json_v1(p)
    """), {**fill, "policy_bytes": policy_bytes, "digest": digest}).scalar_one()
    assert projected.encode() == planner._canonical(projection)
    return digest


def _seed_fee(conn: Connection, fill: Row, policy_digest: str) -> Row:
    """为已有 Q46 写入真实零费用 Q47。返回已计算原 leaf 的行，失败时传播异常。"""
    fee: Row = {
        **fields(fill, (*_SCOPE, *_ORDER_KEY, *_FILL_KEY, *_BUNDLE, "occurred_at")),
        "fee_ordinal": 0, "cumulative_notional_minor": fill["notional_minor"],
        "cumulative_fee_minor": 0, "incremental_fee_minor": 0, "fee_policy_sha256": policy_digest,
    }
    fee["fee_sha256"] = conn.execute(_FEE_LEAF, {**fill, "fee": dumps(fee, default=str)}).scalar_one()
    _insert(conn, "shadow_fee_accruals", fee)
    return fee


def _seed_order_event(conn: Connection, fill: Row) -> Row:
    """写入合成订单的 FILLED 事件并返回实际键，数据库拒绝时传播异常。"""
    fill_sha = fill["fill_sha256"]
    assert isinstance(fill_sha, str)
    payload = planner._canonical({
        "event_kind": "FILLED", "fill_id": str(fill["fill_id"]), "fill_sha256": fill_sha,
    })
    row: Row = {
        **fields(fill, (*_SCOPE, *_ORDER_KEY, *_BUNDLE, "occurred_at")),
        "event_ordinal": 2, "event_kind": "FILLED", "event_bytes": payload,
        "event_sha256": sha256(payload).hexdigest(),
    }
    _insert(conn, "shadow_order_events", row)
    return row


def _advance_resources(conn: Connection, effect: Row, fill: Row, admission: AdmissionHistory) -> None:
    """在独占夹具应用全额成交后的现金和预约行。数据库拒绝或更新行数错误时传播异常。"""
    effect_fields = effect_lineage(effect, "last_")
    assignments = ", ".join(f"{column}=:{column}" for column in effect_fields)
    resources = (
        (
            "shadow_reservations", "reservation_id", admission.reservation,
            "filled_amount=initial_amount, remaining_amount=0, state='CONSUMED', closed_at=:occurred_at",
        ),
        (
            "shadow_cash_accounts", "cash_account_id", admission.cash,
            "balance_minor=balance_minor-:notional_minor, reserved_minor=reserved_minor-:notional_minor,"
            " ledger_cursor=:economic_commit_ordinal",
        ),
    )
    for table, key, row, update in resources:
        changed = conn.execute(text(f"""
            UPDATE dayu_platform.{table}
               SET {assignments}, {update}, row_version=row_version+1, projection_sha256=:projection
             WHERE tenant_id=:tenant_id AND {key}=:{key}
             RETURNING {key}
        """), {
            **row, **effect_fields, "occurred_at": fill["occurred_at"], "notional_minor": fill["notional_minor"],
            "economic_commit_ordinal": effect["economic_commit_ordinal"],
            "projection": phase._named_digest(f"o15-fill-{table}"),
        }).scalar_one()
        assert changed == row[key]


def finish_fill_history(
    conn: Connection, plan: FillHistory, effect: Row, fill: Row, lot: Row, obligation: Row, checkpoint: Row,
    admission: AdmissionHistory, *, ledger_as_owner: bool = False,
) -> None:
    """在 Q21 和 Q48 后完成原 FILL 账本、费用、事件和清单。失败时传播数据库异常。"""
    fee = _seed_fee(conn, fill, _seed_zero_fee_policy(conn, fill))
    order_event = _seed_order_event(conn, fill)
    _advance_resources(conn, effect, fill, admission)
    if ledger_as_owner:
        apply_fill_manifest(
            conn, effect, fill, fee, order_event, lot, obligation, checkpoint, admission, plan.transactions, plan.postings,
            proposed_postings=True,
        )
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert conn.execute(_POST_FILL_LEDGER, {
            "transactions": dumps(plan.transactions, default=str), "postings": dumps(plan.postings, default=str),
        }).scalar_one() == len(plan.transactions)
        conn.exec_driver_sql("RESET ROLE")
    else:
        for transaction in plan.transactions[:-1]:
            _insert(conn, "shadow_ledger_transactions", transaction)
        for posting in plan.postings:
            _insert(conn, "shadow_ledger_postings", posting)
    apply_fill_manifest(
        conn, effect, fill, fee, order_event, lot, obligation, checkpoint, admission, plan.transactions, plan.postings,
    )
