"""在原 P1 约束下组装合成零增量 ADMISSION，并调用原 O44 和账本验证。"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.admission_projection_recipe import _HASH_EFFECT, _row_json
from tests.integration.investment.o15_admission_history import (
    _EFFECT_FIELDS,
    _FAMILIES,
    _PROPOSAL,
    fields,
    wire,
)
from tests.integration.investment.o15_fill_manifest import _COUNT_NAMES
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

Row = dict[str, SqlScalar]
_SCOPE = physical._RESERVATION_SCOPE
_LINE = ("proposal_line_ordinal", "proposal_line_sha256")
_CHECKPOINT = ("checkpoint_id", "checkpoint_version")
_RESOURCES = (
    ("cash", "shadow_cash_accounts", "cash_account_id"),
    ("lot", "shadow_position_lots", "lot_id"),
)
_FINANCIAL = (
    *tuple((table, order) for _, table, order in _RESOURCES),
    ("shadow_reservations", "reservation_id"), ("shadow_orders", "order_id"),
    ("shadow_order_events", "order_id, event_ordinal"), ("shadow_fills", "fill_id"),
    ("shadow_fee_accruals", "order_id, fee_ordinal"), ("shadow_admission_reservation_memberships", "admission_id, membership_ordinal"),
    ("shadow_settlement_obligations", "obligation_id"), ("shadow_ledger_transactions", "ledger_transaction_id"),
    ("shadow_ledger_postings", "ledger_transaction_id, posting_ordinal"),
)
_PORTFOLIO_FILTER = " AND ".join(f"{key}=:{key}" for key in genesis._IDENTITY)
_PLAN = text("""
    SELECT dayu_platform._ledger_effect_plan_v2(:tenant_id, :execution_effect_bundle_id, :effect_bundle_version)
""")


@dataclass(frozen=True, slots=True)
class NoEffectHistory:
    """零增量夹具实际保留的原生 Q15/Q74/Q66/Q43/Q48。"""

    portfolio: Row
    authority: Row
    effect: Row
    admission: Row
    checkpoint: Row


def _digest(kind: str, payload: bytes = b"[]") -> str:
    """参数为夹具域和载荷。返回 SHA-256，域非法时抛异常。"""
    return codec._domain_hash(f"FIXTURE_O28_NO_EFFECT_{kind}_V1", payload)


def _rows(conn: Connection, portfolio: Row, table: str, order: str) -> str:
    """参数为连接和固定原生表。读取按键排序的行字节，数据库失败时传播异常。"""
    assert (table, order) in _FINANCIAL
    result = conn.execute(text(f"""
        SELECT coalesce(jsonb_agg(to_jsonb(source) ORDER BY {order}), '[]'::jsonb)::text
        FROM (SELECT * FROM dayu_platform.{table} WHERE {_PORTFOLIO_FILTER}) source
    """), portfolio).scalar_one()
    assert isinstance(result, str)
    return result


def read_financial_rows(conn: Connection, portfolio: Row) -> dict[str, str]:
    """参数为连接和组合完整键。返回无经济变化判定使用的真实全行，数据库失败时传播异常。"""
    return {table: _rows(conn, portfolio, table, order) for table, order in _FINANCIAL}


def seed_q0_zero_risk(conn: Connection, portfolio: Row, lot: Row) -> Row:
    """参数为已开仓的 Q0 与实际持仓。建立合成 HOLD 风险父链，约束失败时传播异常。"""
    assert portfolio["arm_code"] == "Q0"
    unit, policy = physical._unit_scope(conn, portfolio, lot)
    scope = {**fields(portfolio, genesis._IDENTITY), **unit}
    batch = fields(scope, (*genesis._IDENTITY, *phase._BATCH_KEY[4:]))
    base = phase.snapshots._ids("baseline_allocation_batch")
    baseline = {
        "baseline_allocation_batch_id": base["baseline_allocation_batch_id"],
        "baseline_version": 1, "baseline_sha256": _digest("BASELINE"),
    }
    physical._insert(conn, physical._BASELINE_BATCHES, {
        **batch, **baseline, **policy, **physical._baseline_artifact(conn, scope["tenant_id"]),
        "expected_line_count": 1, "input_fingerprint": _digest("BASELINE_INPUT"),
        "state": "SEALED", "row_version": 1, "created_at": phase._STAMP, "sealed_at": phase._STAMP,
    })
    eligibility = dict(conn.execute(text(f"""
        SELECT eligibility_result AS eligibility_disposition, eligibility_policy_version, eligibility_policy_sha256,
               eligibility_input_sha256, eligibility_receipt_id, eligibility_receipt_version, eligibility_receipt_sha256
        FROM dayu_platform.{phase._UNITS} WHERE tenant_id=:tenant_id AND unit_id=:unit_id
    """), scope).mappings().one())
    keys = fields(scope, (*genesis._IDENTITY, *phase._UNIT_KEY[4:]))
    quantity = lot["quantity"]
    assert type(quantity) is int
    quantities = {"current_quantity": quantity, "baseline_target_quantity": quantity}
    base_line = {**baseline, "baseline_line_ordinal": 0, "baseline_line_sha256": _digest("BASELINE_LINE")}
    physical._insert(conn, physical._BASELINE_LINES, {
        **keys, **baseline, **eligibility, **quantities, "line_ordinal": 0, "line_sha256": base_line["baseline_line_sha256"],
        "delta_quantity": 0, "side": "HOLD", "risk_direction": "NEUTRAL", "no_trade_reason": "UNCHANGED",
        "lot_size": 1, "reference_price_minor": 137, "required_cash_minor": 0, "created_at": phase._STAMP,
    })
    treatment = {"treatment_line_id": uuid4(), "treatment_line_version": 1, "treatment_line_sha256": _digest("TREATMENT")}
    physical._insert(conn, physical._TREATMENT_LINES, {
        **keys, **base_line, **treatment, **eligibility, **quantities,
        "treated_target_quantity": quantity, "treatment_reason": "BASELINE", "created_at": phase._STAMP,
    })
    proposal = phase.snapshots._ids("proposal")
    physical._insert(conn, physical._PROPOSALS, {
        **batch, **proposal, **baseline, "input_fingerprint": _digest("PROPOSAL_INPUT"),
        "unit_manifest_root_sha256": _digest("PROPOSAL_UNITS"), "security_manifest_root_sha256": _digest("PROPOSAL_SECURITIES"),
        "proposal_policy_sha256": _digest("PROPOSAL_POLICY"), "baseline_treatment_root_sha256": _digest("PROPOSAL_TREATMENT"),
        "proposal_line_root_sha256": _digest("PROPOSAL_LINES"), "reducer_version": 1, "expected_line_count": 1,
        "fallback_count": 0, "cancelled_count": 0, "failed_closed_count": 0, "ineligible_count": 0,
        "state": "SEALED", "row_version": 1, "created_at": phase._STAMP, "sealed_at": phase._STAMP,
    })
    parents = {**keys, **proposal, **base_line, **treatment}
    line = {"proposal_line_ordinal": 0, "proposal_line_sha256": _digest("PROPOSAL_LINE")}
    physical._insert(conn, physical._PROPOSAL_LINES, {
        **parents, **quantities, "line_ordinal": 0, "line_sha256": line["proposal_line_sha256"],
        "proposed_target_quantity": quantity, "line_disposition": "ACTIONABLE", "treatment_reason": "BASELINE",
        "created_at": phase._STAMP,
    })
    verdict = {"risk_verdict_id": uuid4(), "verdict_sha256": _digest("VERDICT")}
    physical._insert(conn, physical._VERDICTS, {
        **parents, **line, **verdict, "verdict": "ACCEPT", "current_quantity": quantity,
        "accepted_target_quantity": quantity, "accepted_delta_quantity": 0, "lot_size": 1, "reason_code": "ACCEPTED",
        "portfolio_snapshot_sha256": _digest("RISK_PORTFOLIO"), "market_snapshot_sha256": _digest("RISK_MARKET"),
        "risk_policy_sha256": _digest("RISK_POLICY"), "created_at": phase._STAMP,
    })
    return {**scope, **proposal, **line, **verdict}


def _manifest(effect: Row, checkpoint: Row) -> bytes:
    """参数为实际效果和关闭前 Q48。返回冻结 C_NO_EFFECT 形状的规范清单，编码失败时传播异常。"""
    families: dict[str, JsonValue] = {family: [] for family in _FAMILIES}
    families["checkpoints"] = [{
        "child_ordinal": 0, "identity": wire(fields(checkpoint, (*_SCOPE, *_CHECKPOINT))),
        "detail": {"checkpoint_id": str(checkpoint["checkpoint_id"]), "edge": "C_NO_EFFECT",
                   "prior_row_version": 1, "new_row_version": 2},
    }]
    return codec._canonical({
        "schema": {"schema_name": "investment.effect-child-manifest-ledger-v2", "schema_version": 1},
        "operation": wire(fields(effect, (*_SCOPE, *_EFFECT_FIELDS))), "families": families, "transaction_plan": [],
    })


def assert_empty_ledger_plan(conn: Connection, effect: Row) -> None:
    """参数为已写入 Q66 和连接。原账本计划验证器须返回空序列，失配时抛异常。"""
    phase.snapshots._set_tenant(conn, effect["tenant_id"])
    assert conn.execute(_PLAN, effect).scalar_one() == []


def persist_no_effect(conn: Connection, portfolio: Row, risk: Row) -> NoEffectHistory:
    """参数为已开仓组合和已授权形状的 Q42 夹具键。执行原 O44 与物理收口，失配时回滚。"""
    assert fields(portfolio, genesis._IDENTITY) == fields(risk, genesis._IDENTITY)
    phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
    held = conn.execute(text(f"""
        SELECT {', '.join(genesis._HEAD)} FROM dayu_platform.shadow_portfolios
        WHERE {_PORTFOLIO_FILTER} FOR UPDATE
    """), portfolio).one()
    assert tuple(held) == tuple(portfolio[name] for name in genesis._HEAD) and held[0] == 1
    current, target, delta, lot_size, disposition = conn.execute(text("""
        SELECT r.current_quantity, r.accepted_target_quantity, r.accepted_delta_quantity, r.lot_size, p.line_disposition
        FROM dayu_platform.risk_verdicts r JOIN dayu_platform.trade_proposal_lines p
        USING (tenant_id, proposal_id, proposal_version, proposal_sha256, unit_id, unit_version, unit_sha256)
        WHERE r.tenant_id=:tenant_id AND r.risk_verdict_id=:risk_verdict_id AND r.verdict_sha256=:verdict_sha256
    """), risk).one()
    assert isinstance(current, Decimal) and current == target and delta == 0 and disposition in {"ACTIONABLE", "FALLBACK"}
    prior: Row = {
        **fields(risk, (*_SCOPE, *_PROPOSAL[:3], *_LINE)), "checkpoint_id": uuid4(), "checkpoint_version": 1,
        "state": "PROPOSAL_INCLUDED", "row_version": 1, "supersession_version": 0, "created_at": phase._STAMP,
    }
    prior["checkpoint_sha256"] = _digest("CHECKPOINT", codec._canonical(wire(prior)))
    settlement._insert(conn, "unit_arm_continuation_checkpoints", prior)
    operation = runtime._Operation("ADMISSION", 2)
    authority = runtime._append(conn, portfolio, operation)
    effect: Row = {
        **fields(risk, (*_SCOPE, *_PROPOSAL)), **fields(authority, physical._ECONOMIC_TRIPLE),
        "effect_kind": "ADMISSION", "effect_ordinal": 0, "execution_effect_bundle_id": uuid4(), "effect_bundle_version": 1,
        "effect_key_sha256": authority["economic_operation_key_sha256"], "effect_bundle_sha256": None,
        **{f"expected_{count}_count": int(family == "checkpoints") for family, count in _COUNT_NAMES.items()},
        "expected_child_count": 1, "created_at": authority["created_at"],
    }
    for kind, table, order in _RESOURCES:
        root = _digest(kind.upper(), _rows(conn, portfolio, table, order).encode())
        effect[f"{kind}_projection_before_root_sha256"] = effect[f"{kind}_projection_after_root_sha256"] = root
    manifest = _manifest(effect, prior)
    effect.update(child_manifest_bytes=manifest, child_manifest_root_sha256=codec._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", manifest))
    effect["effect_bundle_sha256"] = conn.execute(_HASH_EFFECT, {"effect": _row_json(effect)}).scalar_one()
    physical._insert(conn, physical._EFFECTS, effect)
    admission: Row = {
        **fields(effect, (*_SCOPE, *_EFFECT_FIELDS, *_PROPOSAL, "effect_bundle_sha256", "effect_key_sha256", "created_at")),
        "admission_id": uuid4(), "current_quantity": int(current), "accepted_target_quantity": int(target),
        "accepted_delta_quantity": 0, "ordered_quantity": 0, "side": None, "lot_size": int(lot_size),
        "expected_reservation_member_count": 0, "reservation_manifest_root_sha256": _digest("EMPTY_RESERVATIONS"),
    }
    admission["admission_fingerprint"] = _digest("ADMISSION", codec._canonical(wire(admission)))
    settlement._insert(conn, "shadow_admission_receipts", admission)
    checkpoint: Row = {**prior, "state": "NO_EFFECT_CLOSED", "row_version": 2, "closed_at": authority["created_at"]}
    checkpoint["checkpoint_sha256"] = _digest("CHECKPOINT", codec._canonical(wire(checkpoint)))
    actual = dict(conn.execute(text(f"""
        UPDATE dayu_platform.unit_arm_continuation_checkpoints
        SET state=:state, row_version=:row_version, closed_at=:closed_at, checkpoint_sha256=:checkpoint_sha256
        WHERE {' AND '.join(f'{key}=:{key}' for key in (*_SCOPE, *_CHECKPOINT))}
          AND state='PROPOSAL_INCLUDED' AND row_version=1 AND checkpoint_sha256=:prior_sha
        RETURNING *
    """), {**checkpoint, "prior_sha": prior["checkpoint_sha256"]}).mappings().one())
    assert fields(actual, tuple(checkpoint)) == checkpoint
    assert_empty_ledger_plan(conn, effect)
    updated = genesis._cas_head(conn, portfolio, authority)
    assert updated is not None
    return NoEffectHistory(updated, authority, effect, admission, actual)
