"""为原 O15 全历史校验构造合成 BUY 成交的原生清单及期初现金分录。"""

from __future__ import annotations

import json
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment.o15_admission_history import AdmissionHistory, build_ledger_hashes
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

_Row = dict[str, SqlScalar]
_Document = dict[str, JsonValue]
_SCOPE = (*genesis._IDENTITY, *phase._UNIT_KEY[4:], "execution_window_id")
_FX = ("execution_effect_bundle_id", "effect_bundle_version", "effect_kind", "effect_ordinal")
_ECONOMIC = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_ORDER = ("order_id", "order_version", "order_sha256")
_TX = ("ledger_transaction_id", "transaction_version")
_TX_ID = (*genesis._IDENTITY, *_TX, "security_id")
_MEMBER = (
    *_SCOPE, "admission_effect_key_sha256", "admission_id", "created_at", "member_sha256",
    "membership_ordinal", "required_amount", "reservation_cash_account_id", "reservation_cash_currency",
    "reservation_creation_sha256", "reservation_effect_key_sha256", "reservation_id",
    "reservation_manifest_root_sha256", "reservation_observed_projection_sha256", "reservation_observed_row_version",
    "reservation_position_lot_creation_sha256", "reservation_position_lot_id", "reservation_position_security_id",
    "reservation_projection_receipt_id", "reservation_projection_receipt_sha256", "reservation_projection_receipt_version",
    "reservation_purpose", "reservation_resource_identity_sha256", "reservation_resource_kind", "resource_kind",
)
_RESERVATION = (
    *_SCOPE, "reservation_id", "cash_account_id", "cash_currency", "created_at", "created_candidate_id",
    "created_decision_batch_id", "created_decision_batch_sha256", "created_decision_batch_version",
    "created_effect_bundle_id", "created_effect_bundle_sha256", "created_effect_bundle_version",
    "created_effect_kind", "created_effect_ordinal", "created_execution_window_id", "created_security_id",
    "created_unit_id", "created_unit_sha256", "created_unit_version", "effect_key_sha256", "initial_amount",
    "position_lot_creation_sha256", "position_lot_id", "position_security_id", "reservation_creation_sha256",
    "reservation_purpose", "resource_identity_sha256", "resource_kind",
)
_COUNT_NAMES = {
    "order_events": "order_event", "fills": "fill", "fees": "fee_accrual",
    "admission_members": "admission_reservation_membership", "reservation_deltas": "reservation_delta",
    "ledger_transactions": "ledger_transaction", "ledger_postings": "ledger_posting",
    "settlement_obligations": "settlement_obligation", "checkpoints": "checkpoint",
    "reversal_manifests": "reversal_manifest", "cash_created": "cash_created", "cash_updated": "cash_updated",
    "lots_created": "lot_created", "lots_updated": "lot_updated",
}
_ROLE = {"FILL_CASH": "FILL_CASH_BUY", "FILL_POSITION": "FILL_POSITION_BUY", "T1_CREATE": "T1_CREATE",
         "FEE_ACCRUAL": "FEE_ACCRUAL", "FEE_SETTLEMENT": "FEE_SETTLEMENT"}
_EFFECT_TABLE = "dayu_platform.execution_effect_bundles"
_RESOURCE = text("""
    SELECT (dayu_platform._ledger_resource_projection_v2(p, 'FILL', :role))::text
    FROM dayu_platform.shadow_ledger_postings AS p
    WHERE tenant_id=:tenant_id AND ledger_transaction_id=:ledger_transaction_id
      AND transaction_version=:transaction_version AND posting_ordinal=:posting_ordinal
""")
_PROPOSED_RESOURCE = text("""
    SELECT dayu_platform._ledger_resource_projection_v2(
        json_populate_record(NULL::dayu_platform.shadow_ledger_postings, CAST(:row AS json)), 'FILL', :role
    )::text
""")
_RESERVATION_BASIS = text("""
    SELECT dayu_platform._ledger_reservation_effect_basis_v2(
        :tenant_id, :execution_effect_bundle_id, :effect_bundle_version,
        :membership_ordinal, :fill_ordinal, 0
    )::text
""")
_READ_CASH = text("""
    SELECT balance_minor::text, reserved_minor::text, row_version
    FROM dayu_platform.shadow_cash_accounts
    WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id
""")
_READ_RESERVATION = text("""
    SELECT state, row_version, closed_at
    FROM dayu_platform.shadow_reservations
    WHERE tenant_id=:tenant_id AND reservation_id=:reservation_id
""")
_INSERT_OPENING = text("""
    INSERT INTO dayu_platform.shadow_ledger_transactions
    SELECT p.* FROM json_populate_record(
        NULL::dayu_platform.shadow_ledger_transactions, CAST(:tx AS json)) AS p
""")
_INSERT_OPENING_POSTINGS = text("""
    INSERT INTO dayu_platform.shadow_ledger_postings
    SELECT p.* FROM json_populate_recordset(
        NULL::dayu_platform.shadow_ledger_postings, CAST(:postings AS json)) AS p
""")


def _wire(row: _Row, fields: tuple[str, ...], *, numeric: tuple[str, ...] = ()) -> _Document:
    """按字段投影原生行，numeric 用十进制字符串。缺少必需字段时抛 KeyError。"""
    return {
        name: str(row[name]) if name in numeric else codec._wire_value(row[name])
        for name in fields
    }


def _child(ordinal: int, identity: _Document, detail: _Document) -> _Document:
    """返回固定三字段的清单成员，参数必须是对应原生行投影。"""
    return {"child_ordinal": ordinal, "identity": identity, "detail": detail}


def _json(raw: str) -> _Document:
    """读取原 PostgreSQL 函数返回的 JSON 对象，非法 JSON 或非对象时抛异常。"""
    decoded: JsonValue = json.loads(raw)
    assert isinstance(decoded, dict)
    return decoded


def _transaction_plan(
    conn: Connection, fill: _Row, fee: _Row, transactions: tuple[_Row, ...], postings: tuple[_Row, ...],
    *, proposed_postings: bool = False,
) -> tuple[list[JsonValue], list[JsonValue], list[JsonValue]]:
    """从已写分录构造原角色计划及两类账本成员，数据库拒绝或分录不齐时抛异常。"""
    plans: list[JsonValue] = []
    tx_members: list[JsonValue] = []
    posting_members: list[JsonValue] = []
    for ordinal, tx in enumerate(transactions):
        kind = tx["transaction_kind"]
        assert isinstance(kind, str) and tx["economic_transaction_ordinal"] == ordinal
        role = _ROLE[kind]
        fee_role = kind in ("FEE_ACCRUAL", "FEE_SETTLEMENT")
        identity = _wire(fee if fee_role else fill, (*_SCOPE, *_ORDER, "fill_id", "fill_ordinal"))
        if fee_role:
            identity["fee_ordinal"] = codec._wire_value(fee["fee_ordinal"])
        dr, cr = (p for p in postings if p["ledger_transaction_id"] == tx["ledger_transaction_id"])
        assert dr["posting_ordinal"] == 0 and cr["posting_ordinal"] == 1
        resource: _Document = {}
        for leg, post in (("debit", dr), ("credit", cr)):
            if proposed_postings:
                raw = conn.execute(_PROPOSED_RESOURCE, {"row": json.dumps(post, default=str), "role": role}).scalar_one()
            else:
                raw = conn.execute(_RESOURCE, {**post, "role": role}).scalar_one()
            resource[leg] = _json(raw)
        plan: _Document = {
            "economic_transaction_ordinal": ordinal,
            "role": role,
            "source_child_ordinal": identity["fee_ordinal" if fee_role else "fill_ordinal"],
            **_wire(tx, _TX),
            "source_identity": {"kind": "FEE" if fee_role else "FILL", "fields": identity},
            "amount": str(tx["transaction_amount_minor"]),
            **_wire(tx, ("currency", "security_id")),
            "resource_identity": resource,
        }
        plans.append(plan)
        tx_members.append(_child(ordinal, _wire(tx, _TX_ID), {
            "plan": plan, **_wire(tx, ("transaction_fingerprint",)),
        }))
        for post in (dr, cr):
            posting_members.append(_child(
                len(posting_members), _wire(post, (*_TX_ID, "posting_ordinal")),
                _wire(post, ("posting_ordinal", "posting_sha256")),
            ))
    return plans, tx_members, posting_members


def _reservation_delta(
    conn: Connection, effect: _Row, fill: _Row, operation: _Document, admission: AdmissionHistory,
) -> _Document:
    """从合成成员、实账变化和存量读取构造 FILL_SURPLUS，身份失配或查询失败时抛异常。"""
    member, reservation = admission.member, admission.reservation
    basis = _json(conn.execute(_RESERVATION_BASIS, {
        **effect, "membership_ordinal": member["membership_ordinal"], "fill_ordinal": fill["fill_ordinal"],
    }).scalar_one())
    state, version, closed = conn.execute(_READ_RESERVATION, reservation).one()
    delta: _Document = {
        "member": _wire(member, _MEMBER, numeric=("required_amount",)),
        "reservation_identity": _wire(reservation, _RESERVATION, numeric=("initial_amount",)),
        "before": {
            **{name: basis[f"before_{name}"] for name in ("filled", "released", "remaining")},
            **_wire(reservation, ("state", "row_version")),
            "closed_at": codec._wire_value(reservation.get("closed_at")),
        },
        "after": {
            **{name: basis[f"after_{name}"] for name in ("filled", "released", "remaining")},
            "state": state, "row_version": version, "closed_at": codec._wire_value(closed),
        },
        "source_kind": "FILL_SURPLUS",
        "source": {
            "operation": operation, "source_child_ordinal": codec._wire_value(fill["fill_ordinal"]),
            "member_ordinal": codec._wire_value(member["membership_ordinal"]), "original_effect": None,
        },
        "consumed_delta": basis["consumed_delta"],
        "released_delta": basis["released_delta"],
    }
    return _child(0, _wire(reservation, (*_SCOPE, "reservation_id")), {"delta": delta})


def apply_fill_manifest(
    conn: Connection, effect: _Row, fill: _Row, fee: _Row, order_event: _Row, lot: _Row, obligation: _Row,
    checkpoint: _Row, admission: AdmissionHistory, transactions: tuple[_Row, ...], postings: tuple[_Row, ...],
    *, proposed_postings: bool = False,
) -> None:
    """封存一笔完整合成 BUY 的 14 类成员。原函数独立核对成员及账本，失败时传播异常。"""
    operation = _wire(effect, (*_SCOPE, *_FX))
    plan, tx_members, posting_members = _transaction_plan(
        conn, fill, fee, transactions, postings, proposed_postings=proposed_postings,
    )
    cash = admission.cash
    after_balance, after_reserved, after_version = conn.execute(_READ_CASH, cash).one()
    checkpoint_version = checkpoint["row_version"]
    assert type(checkpoint_version) is int and checkpoint_version > 0
    families: dict[str, list[JsonValue]] = {
        "order_events": [_child(0, _wire(order_event, (*_SCOPE, "order_id", "order_version", "event_ordinal")),
                                _wire(order_event, ("event_ordinal", "event_kind")))],
        "fills": [_child(0, _wire(fill, (*_SCOPE, "fill_id")), _wire(fill, ("fill_ordinal",)))],
        "fees": [_child(0, _wire(fee, (*_SCOPE, "order_id", "order_version", "fee_ordinal")),
                        _wire(fee, ("fill_id", "fill_ordinal", "fee_ordinal")))],
        "admission_members": [],
        "reservation_deltas": [_reservation_delta(conn, effect, fill, operation, admission)],
        "ledger_transactions": tx_members,
        "ledger_postings": posting_members,
        "settlement_obligations": [_child(0, _wire(obligation, (*_SCOPE, "obligation_id")), {
            "obligation_id": codec._wire_value(obligation["obligation_id"]),
            "created_fill_id": codec._wire_value(fill["fill_id"]),
        })],
        "checkpoints": [_child(0, _wire(checkpoint, (*_SCOPE, "checkpoint_id", "checkpoint_version")), {
            "checkpoint_id": codec._wire_value(checkpoint["checkpoint_id"]), "edge": "C_NEW_FILL_PENDING",
            "prior_row_version": checkpoint_version - 1, "new_row_version": checkpoint_version,
        })],
        "reversal_manifests": [],
        "cash_created": [],
        "cash_updated": [_child(0, _wire(cash, (*genesis._IDENTITY, "cash_account_id")), {
            "before_version": codec._wire_value(cash["row_version"]), "after_version": after_version,
            "before_balance_minor": str(cash["balance_minor"]), "after_balance_minor": after_balance,
            "before_reserved_minor": str(cash["reserved_minor"]), "after_reserved_minor": after_reserved,
        })],
        "lots_created": [_child(0, _wire(lot, (*genesis._IDENTITY, "lot_id", "security_id")), {
            "creation_origin": codec._wire_value(lot["creation_origin"]),
            "initial_quantity": str(lot["quantity"]), "initial_settled_quantity": str(lot["settled_quantity"]),
        })],
        "lots_updated": [],
    }
    manifest = codec._canonical({
        "schema": {"schema_name": "investment.effect-child-manifest-ledger-v2", "schema_version": 1},
        "operation": operation,
        "families": {name: members for name, members in families.items()},
        "transaction_plan": plan,
    })
    counts = {f"expected_{column}_count": len(families[family]) for family, column in _COUNT_NAMES.items()}
    columns = ", ".join(f"{name}=:{name}" for name in counts)
    assert conn.execute(text(f"""
        UPDATE {_EFFECT_TABLE}
        SET child_manifest_bytes=:manifest, child_manifest_root_sha256=:root,
            expected_child_count=:total, {columns}
        WHERE tenant_id=:tenant_id AND execution_effect_bundle_id=:execution_effect_bundle_id
          AND effect_bundle_version=:effect_bundle_version AND effect_bundle_sha256=:effect_bundle_sha256
    """), {**effect, **counts, "manifest": manifest, "total": sum(counts.values()),
           "root": codec._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", manifest)}).rowcount == 1


def seed_opening_cash_ledger(
    conn: Connection, authority: _Row, cash: _Row, *, transaction_id: UUID | None = None,
) -> None:
    """为合成期初现金写入原生指纹和一对借贷分录，并运行原关系校验。数据库失败时传播异常。"""
    tx: _Row = {
        **{name: cash[name] for name in genesis._IDENTITY},
        **{name: authority[name] for name in _ECONOMIC},
        "ledger_transaction_id": uuid4() if transaction_id is None else transaction_id,
        "transaction_version": 1, "economic_transaction_ordinal": 0,
        "transaction_kind": "OPENING", "transaction_amount_minor": cash["balance_minor"],
        "currency": cash["currency"], "created_at": authority["created_at"],
    }
    common = {key: tx[key] for key in (*genesis._IDENTITY, *_TX, "currency", "created_at")}
    debit = {
        **common, "posting_ordinal": 0, "account_kind": "CASH_AVAILABLE",
        "cash_account_id": cash["cash_account_id"], "cash_currency": cash["currency"],
        "debit": cash["balance_minor"], "credit": 0,
    }
    credit = {
        **common, "posting_ordinal": 1, "account_kind": "SYSTEM_EQUITY", "system_account_code": "OPENING_EQUITY",
        "debit": 0, "credit": cash["balance_minor"],
    }
    native_tx, native_postings = build_ledger_hashes(conn, tx, (debit, credit), "OPENING", "OPENING_CASH")
    conn.execute(_INSERT_OPENING, {"tx": json.dumps(native_tx, default=str)})
    conn.execute(_INSERT_OPENING_POSTINGS, {"postings": json.dumps(native_postings, default=str)})
    conn.execute(text("""
        SELECT dayu_platform._ledger_original_relations_v2(:tenant_id, :ledger_transaction_id, :transaction_version)
    """), tx)
