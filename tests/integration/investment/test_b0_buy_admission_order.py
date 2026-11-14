"""核对首笔 BUY 的实际 Q44/Q45、冻结订单字节和原 O14 关系。"""

from decimal import Decimal
from json import dumps, loads
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import o15_admission_history as history
from tests.integration.investment import o15_fill_manifest as opening
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_shadow_buy_admission_intent as intent
from tests.integration.investment.admission_projection_recipe import plan_admission_projection
from tests.integration.investment.o15_admission_history import Row
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg

pytestmark = pytest.mark.integration

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/buy-admission-order.sql"
_SQL_SHA = "713a564b58a3bb3546a2f28c54ea7e25d24297673d6b36020a59b1b7dd0ced4d"
_MATRIX = "full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v6/native-leaf-matrix.json"
_MATRIX_SHA = "679ae19fa3e4ae92028b17b3f654f1a04b06267c2f08eead6b4d800170c798cc"
_ROOT = phase._named_digest("synthetic-buy-order-intent")
_ORDER_ID = UUID(intent._uuid8(f"ADMISSION_ORDER_V6:{_ROOT}"))
_EVENT_DOMAIN = "DAYU_BUY_ADMISSION_ORDER_EVENT_CANDIDATE_V1"
_WRITE = text("""
    SELECT (w.order_row).projection_sha256,(w.order_row).row_version,pg_catalog.cardinality(w.order_events)
    FROM dayu_platform.execution_effect_bundles e
    JOIN dayu_platform.shadow_admission_receipts a ON a.tenant_id=e.tenant_id
        AND a.execution_effect_bundle_id=e.execution_effect_bundle_id AND a.effect_bundle_version=e.effect_bundle_version
    JOIN dayu_platform.shadow_admission_reservation_memberships m ON (m.tenant_id,m.admission_id)=(a.tenant_id,a.admission_id)
    CROSS JOIN LATERAL dayu_shadow_execution._write_buy_admission_order_v1(CAST(:root AS char(64)),e,a,m) w
    WHERE e.tenant_id=:tenant_id
""")
_ORDERS = text("""
    SELECT * FROM dayu_platform.shadow_orders WHERE tenant_id=:tenant_id AND order_id=:order_id
""")
_EVENTS = text("""
    SELECT * FROM dayu_platform.shadow_order_events WHERE tenant_id=:tenant_id AND order_id=:order_id
    ORDER BY event_ordinal
""")
_TAMPER_EVENT = text("""
    UPDATE dayu_platform.shadow_order_events SET event_bytes=:event_bytes
    WHERE tenant_id=:tenant_id AND order_id=:order_id AND event_ordinal=0
""")


def _seed(
    conn: Connection,
    portfolio: Row,
) -> tuple[Row, Row, tuple[Row, ...]]:
    """从合成组合构造真实父链和 RESERVE 计划。返回效果与账本计划，数据库错误向上传递。"""
    phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
    opened, opening_auth = o44._advance(conn, portfolio, o44._OPENING)
    lot = o44._lot(conn, opened)
    risk = physical.seed_risk_chain(conn, opened, lot, side="BUY")
    cash = history.seed_cash(conn, opened)
    opening.seed_opening_cash_ledger(conn, opening_auth, cash)
    operation = physical._ADMISSION
    params: Row = {"operation_key": codec._domain_hash("DAYU_ADMISSION_OPERATION_KEY_V5", _ROOT.encode())}
    authority = o44._append(conn, opened, operation, overrides=params)
    effect = history._new_effect(risk, authority)
    effect["execution_effect_bundle_id"] = UUID(intent._uuid8(f"ADMISSION_EFFECT_V5:{_ROOT}"))
    reservation = history._new_reservation(effect, cash, history._CASH_REQUIRED)
    reservation.update(reservation_id=UUID(intent._uuid8(f"ADMISSION_RESERVATION_V5:{_ROOT}:0")), row_version=1)
    member = history._plan_member(conn, effect, reservation, UUID(intent._uuid8(f"ADMISSION_RECEIPT_V5:{_ROOT}")))
    tx, posts = history._reserve_ledger(conn, effect, reservation)
    plan = history._plan_ledger(conn, tx, posts, member)
    manifest = loads(
        history._effect_manifest(
            effect,
            reservation,
            member,
            tx,
            posts,
            plan,
            cash,
            {
                "order_id": _ORDER_ID,
                "order_version": 1,
            },
        )
    )
    manifest["families"]["reservation_deltas"][0]["detail"]["delta"]["after"]["row_version"] = 1
    wire = codec._canonical(manifest)
    effect.update(
        child_manifest_bytes=wire, child_manifest_root_sha256=codec._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", wire)
    )
    effect = plan_admission_projection(conn, effect, cash, lot, history._CASH_REQUIRED).effect
    physical._insert(conn, physical._EFFECTS, effect)
    reservation.update(history.effect_lineage(effect, "created_"), **history.effect_lineage(effect, "last_"))
    physical._insert(conn, physical._RESERVATIONS, reservation)
    receipt = o44._append(
        conn, opened, operation, subject_kind="RESERVATION", subject_id=reservation["reservation_id"], overrides=params
    )
    assert receipt["projection_receipt_id"] == member["reservation_projection_receipt_id"]
    admission: Row = {
        **history.fields(effect, (*history._SCOPE, *history._EFFECT_FIELDS, *history._PROPOSAL)),
        "current_quantity": 10,
        "accepted_target_quantity": 12,
        "accepted_delta_quantity": 2,
        "side": "BUY",
        "ordered_quantity": 2,
        "lot_size": 1,
        "admission_id": member["admission_id"],
        "effect_key_sha256": effect["effect_key_sha256"],
        "effect_bundle_sha256": effect["effect_bundle_sha256"],
        "expected_reservation_member_count": 1,
        "reservation_manifest_root_sha256": _ROOT,
        "admission_fingerprint": phase._named_digest("synthetic-q43-order"),
        "created_at": effect["created_at"],
    }
    history._insert(conn, "shadow_admission_receipts", admission)
    history._insert(
        conn,
        "shadow_admission_reservation_memberships",
        {
            **member,
            "reservation_manifest_root_sha256": _ROOT,
            "reservation_projection_receipt_sha256": receipt["projection_receipt_sha256"],
            "member_sha256": phase._named_digest("synthetic-q73-order"),
        },
    )
    tx.update(history.effect_lineage(effect, "effect_"))
    return effect, tx, posts


def _preimage(row: Row, matrix_key: str) -> bytes:
    """用冻结 v6 矩阵独立编码原生行。返回字节，遇到未支持字段时抛出断言。"""
    matrix: JsonValue = loads(archive._archived_sql(_MATRIX, _MATRIX_SHA))
    assert isinstance(matrix, dict)
    tables, names = matrix["tables"], matrix[matrix_key]
    assert isinstance(tables, dict) and isinstance(names, list)
    orders = tables["shadow_orders"]
    assert isinstance(orders, dict) and isinstance(orders["columns_in_catalog_order"], list)
    types = {
        field["name"]: field["sql_type"]
        for field in orders["columns_in_catalog_order"]
        if isinstance(field, dict) and isinstance(field["name"], str) and isinstance(field["sql_type"], str)
    }
    entries: list[JsonValue] = []
    for name in names:
        assert isinstance(name, str)
        value = row[name]
        if isinstance(value, Decimal):
            assert value == int(value)
            value = str(int(value))
        entries.append({"name": name, "sql_type": types[name], "value": codec._wire_value(value)})
    return codec._canonical(entries, sorted_keys=False)


def test_native_buy_order_writer_hashes_events_and_original_ledger(normal_settlement_pg: Engine) -> None:
    """核对实际订单、两次事件、原 O14 首次交易和同操作精确重放。异常向上传递。"""
    engine = normal_settlement_pg
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA dayu_shadow_execution AUTHORIZATION dayu_platform_function_owner")
        conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
    portfolio, _ = o44._genesis(engine)
    params = {"tenant_id": portfolio["tenant_id"], "root": _ROOT, "order_id": _ORDER_ID}
    with engine.begin() as conn:
        effect, tx, posts = _seed(conn, portfolio)
        conn.exec_driver_sql(f"SET LOCAL ROLE {o15._OWNER}")
        ledger = {"tx": dumps(tx, default=str), "posts": dumps(posts, default=str)}
        with pytest.raises(DBAPIError) as missing_order, conn.begin_nested():
            conn.execute(history._POST_LEDGER, ledger).one()
        o44._assert_rejection(missing_order.value, "23514", "LEDGER_POSTING_CONSTRAINT_VIOLATION")
        first = conn.execute(_WRITE, params).one()
        assert first[1:] == (2, 2)
        assert conn.execute(history._POST_LEDGER, ledger).scalar_one() == 1

    with engine.begin() as observer:
        phase.snapshots._set_tenant(observer, portfolio["tenant_id"])
        order = dict(observer.execute(_ORDERS, params).mappings().one())
        events = tuple(dict(row) for row in observer.execute(_EVENTS, params).mappings())
        assert order["state"] == "ACCEPTED" and order["row_version"] == 2 and order["filled_quantity"] == 0
        assert order["order_sha256"] == codec._domain_hash(
            "DAYU_ADMISSION_ORDER_CREATION_V6",
            _preimage(
                order,
                "order_new_order_sha_preimage_field_order",
            ),
        )
        assert order["projection_sha256"] == codec._domain_hash(
            "DAYU_ADMISSION_ORDER_PROJECTION_V6",
            _preimage(
                order,
                "order_new_projection_preimage_field_order",
            ),
        )
        assert len(events) == 2
        created, accepted = events
        assert (created["event_kind"], accepted["event_kind"]) == ("CREATED", "ACCEPTED")
        projection_created = codec._domain_hash(
            "DAYU_ADMISSION_ORDER_PROJECTION_V6",
            _preimage({**order, "state": "CREATED", "row_version": 1}, "order_new_projection_preimage_field_order"),
        )
        for index, event in enumerate(events):
            assert (event["occurred_at"], event["event_ordinal"]) == (effect["created_at"], index)
            raw = event["event_bytes"]
            assert isinstance(raw, bytes) and codec._domain_hash(_EVENT_DOMAIN, raw) == event["event_sha256"]
            payload = loads(raw)
            assert payload["new_row_version"] == index + 1
            assert payload["prior_event_sha256"] == (None if index == 0 else created["event_sha256"])
            assert payload["prior_projection_sha256"] == (None if index == 0 else projection_created)
            assert payload["new_projection_sha256"] == (
                projection_created if index == 0 else order["projection_sha256"]
            )
        with pytest.raises(DBAPIError) as tampered, observer.begin_nested():
            assert observer.execute(_TAMPER_EVENT, {**params, "event_bytes": b"{}"}).rowcount == 1
            observer.exec_driver_sql(f"SET LOCAL ROLE {o15._OWNER}")
            observer.execute(_WRITE, params).one()
        o44._assert_rejection(tampered.value, "23514", "SHADOW_BUY_ADMISSION_ORDER_INVALID")
        observer.exec_driver_sql(f"SET LOCAL ROLE {o15._OWNER}")
        assert observer.execute(_WRITE, params).one() == first
        with pytest.raises(DBAPIError) as caught, observer.begin_nested():
            observer.execute(_WRITE, {**params, "root": phase._named_digest("wrong-root")}).one()
        o44._assert_rejection(caught.value, "23514", "SHADOW_BUY_ADMISSION_ORDER_INVALID")
        assert dict(observer.execute(_ORDERS, params).mappings().one()) == order
        assert tuple(dict(row) for row in observer.execute(_EVENTS, params).mappings()) == events
