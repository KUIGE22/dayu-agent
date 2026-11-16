"""为原 G04 全历史校验构造完整的合成 BUY ADMISSION。"""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from json import dumps
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.admission_projection_recipe import (
    AdmissionProjection,
    assert_admission_projection_actual,
    plan_admission_projection,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar
from dayu.investment.domain.evidence import JsonValue

Row = dict[str, SqlScalar]
_SCOPE = physical._RESERVATION_SCOPE
_PORTFOLIO = genesis._IDENTITY
_LEDGER_ID = (*_PORTFOLIO, "ledger_transaction_id", "transaction_version", "security_id")
_EFFECT_FIELDS = ("effect_kind", "effect_ordinal", "execution_effect_bundle_id", "effect_bundle_version")
_PROPOSAL = ("proposal_id", "proposal_version", "proposal_sha256", "risk_verdict_id", "verdict_sha256")
_FAMILIES = (
    "order_events", "fills", "fees", "admission_members", "reservation_deltas", "ledger_transactions",
    "ledger_postings", "settlement_obligations", "checkpoints", "reversal_manifests", "cash_created",
    "cash_updated", "lots_created", "lots_updated",
)
_CURRENCY = "USD"
_QUANTITY = 2
_CASH_REQUIRED = _QUANTITY * 137
_OWNER = runtime._OWNER
_HASH_LEDGER = text("""
    SELECT row_to_json(result.transaction_row)::jsonb AS tx, to_jsonb(result.posting_rows) AS posts
    FROM dayu_platform._ledger_build_native_hashes_v1_internal(
        json_populate_record(NULL::dayu_platform.shadow_ledger_transactions, CAST(:tx AS json)),
        ARRAY(
            SELECT json_populate_record(NULL::dayu_platform.shadow_ledger_postings, post)
            FROM json_array_elements(CAST(:posts AS json)) AS post
        ),
        :operation, :role
    ) AS result
""")
_RESOURCE = text("""
    SELECT dayu_platform._ledger_resource_projection_v2(
        json_populate_record(NULL::dayu_platform.shadow_ledger_postings, CAST(:post AS json)),
        :operation, :role
    )::jsonb
""")


@dataclass(frozen=True, slots=True)
class AdmissionHistory:
    """保留 FILL 引用的 Q66、Q43、Q18、Q73 和 Q16 合成前像。"""

    effect: Row
    admission: Row
    reservation: Row
    member: Row
    cash: Row
    order: Row
    projection: AdmissionProjection
    ledger_transaction: Row
    ledger_postings: tuple[Row, ...]


def fields(row: Row, names: tuple[str, ...], prefix: str = "") -> Row:
    """按给定列抽取并可加前缀。返回新行，列不存在时抛 KeyError。"""
    return {f"{prefix}{name}": row[name] for name in names}


def build_ledger_hashes(
    conn: Connection, tx: Row, postings: tuple[Row, ...], operation: str, role: str,
) -> tuple[Row, tuple[Row, ...]]:
    """调用原行哈希函数并回填完整哈希。参数为测试连接和计划，源数据库拒绝时传播异常。"""
    built = conn.execute(_HASH_LEDGER, {
        "tx": dumps(tx, default=str), "posts": dumps(postings, default=str), "operation": operation, "role": role,
    }).one()
    fingerprint = built.tx["transaction_fingerprint"]
    return (
        {**tx, "transaction_fingerprint": fingerprint},
        tuple(
            {**post, "transaction_fingerprint": fingerprint, "posting_sha256": hashed["posting_sha256"]}
            for post, hashed in zip(postings, built.posts, strict=True)
        ),
    )


def resource_projection(conn: Connection, posting: Row, operation: str, role: str) -> dict[str, JsonValue]:
    """调用原资源投影。参数为测试连接和账本行，返回 wire 字典，数据库拒绝时传播异常。"""
    result = conn.execute(_RESOURCE, {
        "post": dumps(posting, default=str), "operation": operation, "role": role,
    }).scalar_one()
    return dict(result)


def wire(row: Row) -> dict[str, JsonValue]:
    """规范化原字段 wire。参数为合成行，返回 JSON 对象，遇到不支持的类型时传播断言。"""
    return {key: planner._wire_value(value) for key, value in row.items()}

_ADMISSION_KIND = "ADMISSION"
_ADMISSION_ROLE = "RESERVE_CASH"
_ORDER_KEY = ("order_id", "order_version", "order_sha256")
_ORDER_STATES = ("CREATED", "ACCEPTED")
_ORDER_EVENT_SCHEMA = "fixture.o15-admission-order-event"
_PURPOSE = "BUY_CASH_CEILING"
_CASH_TABLE = "dayu_platform.shadow_cash_accounts"
_EFFECT_LINEAGE = (*phase._UNIT_KEY[4:], "execution_window_id", "effect_kind", "effect_ordinal")
_ADMISSION_EXCLUDED_MEMBER = frozenset({
    "member_sha256", "reservation_creation_sha256", "reservation_manifest_root_sha256",
    "reservation_observed_projection_sha256", "reservation_projection_receipt_sha256",
})
_RESERVATION_ID_FIELDS = (
    *_SCOPE, "reservation_id", "effect_key_sha256", "resource_kind",
    "reservation_purpose", "cash_account_id", "cash_currency", "position_lot_id", "position_security_id",
    "position_lot_creation_sha256", "resource_identity_sha256", "initial_amount", "created_at",
    *(f"created_{name}" for name in (*_EFFECT_LINEAGE, "effect_bundle_id", "effect_bundle_version")),
)
_RESERVATION_RECEIPT_ID = text("SELECT dayu_platform._economic_uuid_v1_internal(convert_to(:seed, 'UTF8'))")
_POST_LEDGER = text("""
    SELECT cardinality(dayu_platform._post_ledger_transaction_v1_internal(
        ARRAY[json_populate_record(NULL::dayu_platform.shadow_ledger_transactions, CAST(:tx AS json))],
        ARRAY(
            SELECT json_populate_record(NULL::dayu_platform.shadow_ledger_postings, post)
            FROM json_array_elements(CAST(:posts AS json)) AS post
        )
    ))
""")
_INSERT_TABLES = frozenset({
    "shadow_admission_receipts", "shadow_admission_reservation_memberships", "shadow_orders", "shadow_order_events",
})


def _insert(conn: Connection, table: str, row: Row) -> None:
    """向本夹具固定关系写入一条合成行。参数为测试连接、表名和行，数据库拒绝时传播异常。"""
    assert table in _INSERT_TABLES
    columns = ", ".join(row)
    binds = ", ".join(f":{name}" for name in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{table} ({columns}) VALUES ({binds})"), row)


def effect_lineage(effect: Row, prefix: str) -> Row:
    """参数为合成 Q66 和列名前缀，返回原父键绑定。字段不存在时抛 KeyError。"""
    return {
        **fields(effect, _EFFECT_LINEAGE, prefix),
        f"{prefix}effect_bundle_id": effect["execution_effect_bundle_id"],
        f"{prefix}effect_bundle_version": effect["effect_bundle_version"],
        f"{prefix}effect_bundle_sha256": effect["effect_bundle_sha256"],
    }


def seed_cash(
    conn: Connection, portfolio: Row, *, created_at: datetime | None = None, account_id: UUID | None = None,
) -> Row:
    """参数为测试连接和组合，返回开仓合成现金账户，数据库拒绝时传播异常。"""
    cash: Row = {
        **fields(portfolio, _PORTFOLIO),
        "cash_account_id": uuid4() if account_id is None else account_id, "currency": _CURRENCY, "creation_origin": "OPENING",
        "balance_minor": 1000, "reserved_minor": 0, "ledger_cursor": 0, "row_version": 0,
        "projection_sha256": phase._named_digest("o15-admission-opening-cash"),
        "created_at": phase._STAMP if created_at is None else created_at,
    }
    opening._insert_resource(conn, _CASH_TABLE, cash)
    return cash


def _new_effect(risk: Row, authority: Row) -> Row:
    """参数为合成 Q42、Q74，返回本次效果头和原 Q66 计数列。字段不存在时抛 KeyError。"""
    return {
        **fields(risk, (*_SCOPE, *_PROPOSAL)), **fields(authority, physical._ECONOMIC_TRIPLE),
        "effect_kind": _ADMISSION_KIND, "effect_ordinal": 0, "execution_effect_bundle_id": uuid4(),
        "effect_bundle_version": 1, "effect_bundle_sha256": None,
        "effect_key_sha256": authority["economic_operation_key_sha256"],
        "expected_order_event_count": len(_ORDER_STATES), "expected_fill_count": 0, "expected_fee_accrual_count": 0,
        "expected_admission_reservation_membership_count": 1, "expected_reservation_delta_count": 1,
        "expected_ledger_transaction_count": 1, "expected_ledger_posting_count": 2,
        "expected_settlement_obligation_count": 0, "expected_checkpoint_count": 0,
        "expected_reversal_manifest_count": 0, "expected_cash_created_count": 0,
        "expected_cash_updated_count": 1,
        "expected_lot_created_count": 0, "expected_lot_updated_count": 0,
        "expected_child_count": 6 + len(_ORDER_STATES),
        "created_at": authority["created_at"],
    }


def _new_reservation(effect: Row, cash: Row, cash_required: int) -> Row:
    """参数为合成 Q66 计划和现金账户，返回 Q18 前像。字段不存在时抛 KeyError。"""
    return {
        **fields(effect, _SCOPE),
        **effect_lineage(effect, "created_"), **effect_lineage(effect, "last_"),
        "reservation_id": uuid4(), "effect_key_sha256": effect["effect_key_sha256"],
        "resource_kind": "CASH", "reservation_purpose": _PURPOSE,
        "cash_account_id": cash["cash_account_id"], "cash_currency": cash["currency"],
        "position_lot_id": None, "position_security_id": None, "position_lot_creation_sha256": None,
        "resource_identity_sha256": phase._named_digest("o15-admission-reservation-resource"),
        "reservation_creation_sha256": phase._named_digest("o15-admission-reservation-creation"),
        "projection_sha256": phase._named_digest("o15-admission-reservation-projection"),
        "initial_amount": cash_required, "filled_amount": 0, "released_amount": 0,
        "remaining_amount": cash_required, "state": "HELD", "row_version": 0, "created_at": effect["created_at"],
        "closed_at": None,
    }


def reservation_posting_fields(reservation: Row) -> Row:
    """参数为 Q18，返回 Q20 预约 lineage 列。字段不存在时抛 KeyError。"""
    return {
        **fields(reservation, physical._Q74_RESERVATION_FIELDS, "reservation_"),
        **fields(reservation, ("reservation_id", "reservation_purpose", "reservation_creation_sha256")),
    }


def _plan_member(conn: Connection, effect: Row, reservation: Row, admission_id: SqlScalar) -> Row:
    """参数为连接、效果、预约与准入 ID。预计算清单使用的 Q73 不循环字段，数据库拒绝时传播异常。"""
    receipt_id = conn.execute(_RESERVATION_RECEIPT_ID, {
        "seed": f"{effect['effect_key_sha256']}:RESERVATION:{reservation['reservation_id']}:{reservation['row_version']}",
    }).scalar_one()
    return {
        **fields(effect, _SCOPE),
        "admission_id": admission_id, "admission_effect_key_sha256": effect["effect_key_sha256"],
        "membership_ordinal": 0, "reservation_purpose": _PURPOSE, "resource_kind": "CASH",
        "required_amount": reservation["initial_amount"],
        "reservation_id": reservation["reservation_id"],
        "reservation_effect_key_sha256": reservation["effect_key_sha256"],
        "reservation_resource_kind": reservation["resource_kind"],
        "reservation_resource_identity_sha256": reservation["resource_identity_sha256"],
        "reservation_creation_sha256": reservation["reservation_creation_sha256"],
        "reservation_projection_receipt_id": receipt_id, "reservation_projection_receipt_version": 1,
        "reservation_observed_row_version": reservation["row_version"],
        "reservation_observed_projection_sha256": reservation["projection_sha256"],
        "created_at": effect["created_at"],
        "reservation_cash_account_id": reservation["cash_account_id"],
        "reservation_cash_currency": reservation["cash_currency"],
        "reservation_position_lot_id": None, "reservation_position_security_id": None,
        "reservation_position_lot_creation_sha256": None,
    }


def _reserve_ledger(conn: Connection, effect: Row, reservation: Row) -> tuple[Row, tuple[Row, ...]]:
    """参数为连接、Q66 和 Q18，返回已用原哈希函数编码的 RESERVE 两腿，数据库拒绝时传播异常。"""
    amount = reservation["initial_amount"]
    tx: Row = {
        **fields(effect, (*_PORTFOLIO, *physical._ECONOMIC_TRIPLE)),
        **effect_lineage(effect, "effect_"),
        "ledger_transaction_id": uuid4(), "transaction_version": 1, "economic_transaction_ordinal": 0,
        "transaction_kind": "RESERVE", "transaction_amount_minor": amount,
        "currency": _CURRENCY, "security_id": effect["security_id"], "created_at": effect["created_at"],
    }
    posting: Row = {
        **fields(tx, (*_LEDGER_ID, "currency", "created_at")),
        **fields(reservation, ("cash_account_id", "cash_currency")),
    }
    return build_ledger_hashes(conn, tx, (
        {**posting, **reservation_posting_fields(reservation), "posting_ordinal": 0,
         "account_kind": "CASH_RESERVED", "debit": amount, "credit": 0},
        {**posting, "posting_ordinal": 1, "account_kind": "CASH_AVAILABLE", "debit": 0, "credit": amount},
    ), _ADMISSION_KIND, _ADMISSION_ROLE)


def _entry(ordinal: int, identity: Row, detail: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为子序号、键和细节，返回原 manifest 成员。遇到不支持的 wire 值时传播断言。"""
    return {"child_ordinal": ordinal, "identity": dict(wire(identity)), "detail": detail}


def _plan_ledger(conn: Connection, tx: Row, posts: tuple[Row, ...], member: Row) -> dict[str, JsonValue]:
    """参数为连接、RESERVE 两腿和 Q73，返回原 G04 角色计划。数据库拒绝时传播异常。"""
    debit, credit = posts
    return {
        **wire(fields(tx, ("economic_transaction_ordinal", "ledger_transaction_id", "transaction_version",
                           "currency", "security_id"))),
        "role": _ADMISSION_ROLE, "source_child_ordinal": 0, "amount": str(tx["transaction_amount_minor"]),
        "source_identity": {
            "kind": "ADMISSION_MEMBER",
            "fields": wire(fields(member, (*_SCOPE, "admission_id", "membership_ordinal", "reservation_purpose",
                                           "reservation_resource_identity_sha256", "resource_kind"))),
        },
        "resource_identity": {
            "debit": resource_projection(conn, debit, _ADMISSION_KIND, _ADMISSION_ROLE),
            "credit": resource_projection(conn, credit, _ADMISSION_KIND, _ADMISSION_ROLE),
        },
    }


def _effect_manifest(
    effect: Row, reservation: Row, member: Row, tx: Row, posts: tuple[Row, ...], plan: dict[str, JsonValue],
    cash: Row, order: Row,
) -> bytes:
    """参数为固定原生效果、预约、成员和账本计划，返回规范 ADMISSION 14 类清单。编码失败时传播异常。"""
    operation = wire(fields(effect, (*_SCOPE, *_EFFECT_FIELDS)))
    amount = str(reservation["initial_amount"])
    initial: dict[str, JsonValue] = {
        "filled": "0", "released": "0", "remaining": amount, "state": "HELD",
        "row_version": 0, "closed_at": None,
    }
    delta: dict[str, JsonValue] = {
        "member": {**wire({name: value for name, value in member.items() if name not in _ADMISSION_EXCLUDED_MEMBER}),
                   "required_amount": str(member["required_amount"])},
        "reservation_identity": {**wire(fields(reservation, _RESERVATION_ID_FIELDS)),
                                 "initial_amount": str(reservation["initial_amount"])},
        "before": None,
        "after": initial,
        "source_kind": _ADMISSION_KIND,
        "source": {"operation": operation, "source_child_ordinal": 0, "member_ordinal": 0, "original_effect": None},
        "consumed_delta": "0",
        "released_delta": "0",
    }
    families: dict[str, list[JsonValue]] = {name: [] for name in _FAMILIES}
    families["order_events"] = [
        _entry(ordinal, {**fields(effect, _SCOPE), **fields(order, _ORDER_KEY[:2]), "event_ordinal": ordinal},
               {"event_ordinal": ordinal, "event_kind": state})
        for ordinal, state in enumerate(_ORDER_STATES)
    ]
    families["admission_members"] = [_entry(
        0, fields(member, (*_SCOPE, "admission_id", "membership_ordinal")),
        {**wire(fields(member, ("membership_ordinal", "reservation_purpose", "resource_kind"))),
         "required_amount": amount},
    )]
    families["reservation_deltas"] = [_entry(0, fields(reservation, (*_SCOPE, "reservation_id")), {"delta": delta})]
    families["ledger_transactions"] = [_entry(
        0, fields(tx, _LEDGER_ID), {"plan": plan, "transaction_fingerprint": planner._wire_value(tx["transaction_fingerprint"])},
    )]
    families["ledger_postings"] = [
        _entry(index, fields(post, (*_LEDGER_ID, "posting_ordinal")),
               wire(fields(post, ("posting_ordinal", "posting_sha256"))))
        for index, post in enumerate(posts)
    ]
    families["cash_updated"] = [_entry(0, fields(cash, (*_PORTFOLIO, "cash_account_id")), {
        "before_version": 0, "after_version": 1,
        "before_balance_minor": str(cash["balance_minor"]), "after_balance_minor": str(cash["balance_minor"]),
        "before_reserved_minor": "0", "after_reserved_minor": amount,
    })]
    return planner._canonical({
        "schema": {"schema_name": "investment.effect-child-manifest-ledger-v2", "schema_version": 1},
        "operation": operation,
        "families": {name: members for name, members in families.items()},
        "transaction_plan": [plan],
    })


def _write_admission_order(conn: Connection, effect: Row, member: Row, order_key: Row, sizing: Row) -> tuple[Row, Row]:
    """参数为连接、实际效果和成员及预分配订单键。写入 Q43、Q73 和 Q44/Q45 过渡，失败时传播异常。"""
    admission: Row = {
        **fields(effect, (*_SCOPE, *_EFFECT_FIELDS, *_PROPOSAL)),
        **sizing,
        "admission_id": member["admission_id"], "effect_key_sha256": effect["effect_key_sha256"],
        "effect_bundle_sha256": effect["effect_bundle_sha256"],
        "expected_reservation_member_count": 1,
        "reservation_manifest_root_sha256": member["reservation_manifest_root_sha256"],
        "admission_fingerprint": phase._named_digest("o15-admission-native-receipt"),
        "created_at": effect["created_at"],
    }
    _insert(conn, "shadow_admission_receipts", admission)
    _insert(conn, "shadow_admission_reservation_memberships", member)
    order: Row = {
        **fields(admission, (*_SCOPE, "admission_id")),
        **sizing, **effect_lineage(effect, "created_"), **effect_lineage(effect, "last_"),
        "admission_effect_key_sha256": admission["effect_key_sha256"],
        "admission_reservation_manifest_root_sha256": admission["reservation_manifest_root_sha256"],
        **order_key,
        "state": "CREATED", "filled_quantity": 0, "row_version": 1, "created_at": effect["created_at"],
        "closed_at": None, "projection_sha256": phase._named_digest("o15-admission-created-order"),
    }
    _insert(conn, "shadow_orders", order)
    _write_order_event(conn, effect, order, ordinal=0, prior_version=None)
    accepted_projection = phase._named_digest("o15-admission-accepted-order")
    predicates = " AND ".join(f"{column} IS NOT DISTINCT FROM :{column}" for column in order)
    accepted = dict(conn.execute(text(f"""
        UPDATE dayu_platform.shadow_orders
        SET state='ACCEPTED', row_version=row_version+1, projection_sha256=:accepted_projection
        WHERE {predicates}
        RETURNING *
    """), {**order, "accepted_projection": accepted_projection}).mappings().one())
    assert accepted == {**order, "state": "ACCEPTED", "row_version": 2, "projection_sha256": accepted_projection}
    _write_order_event(conn, effect, accepted, ordinal=1, prior_version=1)
    return admission, accepted


def _write_order_event(conn: Connection, effect: Row, order: Row, *, ordinal: int, prior_version: int | None) -> None:
    """参数为实际合成 Q66/Q44、事件序号和旧版本。写入带夹具专用规范载荷的 Q45，失败时传播异常。"""
    event: Row = {
        **fields(order, (*_SCOPE, *_ORDER_KEY)), **fields(effect, _EFFECT_FIELDS[2:] + ("effect_bundle_sha256",)),
        "bundle_effect_kind": effect["effect_kind"], "bundle_effect_ordinal": effect["effect_ordinal"],
        "event_ordinal": ordinal, "event_kind": order["state"], "occurred_at": effect["created_at"],
    }
    payload = planner._canonical({
        "schema_name": _ORDER_EVENT_SCHEMA, "schema_version": 1,
        **wire(fields(event, (*_ORDER_KEY, "execution_effect_bundle_id", "effect_bundle_version",
                              "effect_bundle_sha256", "event_kind", "event_ordinal", "occurred_at"))),
        "prior_row_version": prior_version, "new_row_version": planner._wire_value(order["row_version"]),
    })
    _insert(conn, "shadow_order_events", {**event, "event_bytes": payload, "event_sha256": sha256(payload).hexdigest()})


def seed_admission_history(
    conn: Connection, portfolio: Row, risk: Row, authority: Row, opening_lot: Row,
    *, operation: runtime._Operation, cash: Row, cash_required: int = _CASH_REQUIRED, sizing: Row | None = None,
    ledger_as_owner: bool = False,
) -> AdmissionHistory:
    """参数为隔离连接及 Q15/Q42/Q74/Q17。写入合成 ADMISSION 历史，失败时传播数据库异常。"""
    assert opening_lot["security_id"] == risk["security_id"]
    assert cash["row_version"] == 0 and cash["reserved_minor"] == 0
    effect = _new_effect(risk, authority)
    if sizing is None:
        sizing = {
            "current_quantity": 10, "accepted_target_quantity": 12, "accepted_delta_quantity": _QUANTITY,
            "side": "BUY", "ordered_quantity": _QUANTITY, "lot_size": 1,
        }
    reservation = _new_reservation(effect, cash, cash_required)
    planned_member = _plan_member(conn, effect, reservation, uuid4())
    tx, posts = _reserve_ledger(conn, effect, reservation)
    plan = _plan_ledger(conn, tx, posts, planned_member)
    order_key: Row = {
        "order_id": uuid4(), "order_version": 1, "order_sha256": phase._named_digest("o15-admission-native-order"),
    }
    manifest = _effect_manifest(effect, reservation, planned_member, tx, posts, plan, cash, order_key)
    effect.update(
        child_manifest_bytes=manifest,
        child_manifest_root_sha256=planner._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", manifest),
    )
    projection = plan_admission_projection(conn, effect, cash, opening_lot, cash_required)
    effect = projection.effect
    physical._insert(conn, physical._EFFECTS, effect)

    reservation.update(effect_lineage(effect, "created_"), **effect_lineage(effect, "last_"))
    physical._insert(conn, physical._RESERVATIONS, reservation)
    receipt = runtime._append(
        conn, portfolio, operation, subject_kind="RESERVATION", subject_id=reservation["reservation_id"],
    )
    assert receipt["projection_receipt_id"] == planned_member["reservation_projection_receipt_id"]
    member: Row = {
        **planned_member,
        "reservation_projection_receipt_sha256": receipt["projection_receipt_sha256"],
        "created_at": effect["created_at"],
    }
    member["member_sha256"] = phase._named_digest("o15-admission-native-member")
    member["reservation_manifest_root_sha256"] = phase._named_digest("o15-admission-native-members-root")
    admission, order = _write_admission_order(conn, effect, member, order_key, sizing)
    tx.update(effect_lineage(effect, "effect_"))
    if ledger_as_owner:
        conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
    assert conn.execute(_POST_LEDGER, {"tx": dumps(tx, default=str), "posts": dumps(posts, default=str)}).scalar_one() == 1
    if ledger_as_owner:
        conn.exec_driver_sql("RESET ROLE")
    cash_after = projection.cash
    mutable_columns = (*effect_lineage(effect, "last_"), "reserved_minor", "row_version", "ledger_cursor",
                       "projection_sha256")
    assignments = ", ".join(f"{column}=:{column}" for column in mutable_columns)
    updated = conn.execute(text(f"""
        UPDATE {_CASH_TABLE} SET {assignments}
        WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id
    """), cash_after)
    assert updated.rowcount == 1
    assert_admission_projection_actual(conn, projection)
    return AdmissionHistory(effect, admission, reservation, member, cash_after, order, projection, tx, posts)
