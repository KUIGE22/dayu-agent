"""回归 SELL 受保护准入、原生预留账本和真实提交后的确认丢失恢复。"""

from datetime import timedelta
from decimal import Decimal
from functools import partial
from json import dumps, loads
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_checkpoint_before as checkpoint
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment import test_b0_staged_sell_admission_resources as resource
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ENTRY = "_commit_locked_sell_admission_v1"
_RETAINED = "dayu_shadow_execution.sell_admission_replay_v1"
_WRITER_PINS = (
    ("sell-admission-reservation-rows.sql", "206c6af550d93cc81d430ba5119ed0ab966b8737766b3cf46206db75e8dadd10"),
    ("sell-admission-ledger-plan.sql", "eb4af439a7139afb5b2a68efa566cb72d66b294d00cb201a7dc5995cf302b380"),
    ("sell-admission-effect-plan.sql", "f808b10569c05692fd9d805b0d909edb7e04697f322735eb878976f80d520091"),
    ("sell-admission-commit.sql", "b3f47684d541a46dc2f625e07d26c78e1c3836f2fa5b8c31bb0df00d409a75ac"),
)
_CAS_ARCHIVE = "full88-P2a-cas-profile-authoring-20261024/sql"
_CAS_GUARDS = (
    ("016", resource._Q16, "e47afdcf63ab7284ab895b6dec0b2b7beb75ffb0bac209f933cde6670bd2d9cd"),
    ("017", resource._Q17, "231c551e893a09e71cd9041edcf05591f6d6fcf8f0020dba13e0da12a82c724a"),
)
_ACK = "synthetic SELL admission COMMIT acknowledgement loss"
_LATE_FAILURE = "SYNTHETIC_SELL_ADMISSION_RETENTION_ROLLBACK"
_SCOPE = " AND ".join(f"t.{key}=:{key}" for key in physical._RESERVATION_SCOPE)
_EFFECT = ("execution_effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256")
_ECONOMIC = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_PROJECTION = ("projection_receipt_id", "projection_receipt_version", "projection_receipt_sha256")
_CALL = text(f"""
    SELECT to_jsonb(r) FROM dayu_shadow_execution.{_ENTRY}(
        :tenant_id,:risk_verdict_id,CAST(:verdict_sha256 AS char(64)),CAST(:parent_key AS char(64)),
        CAST(:head_economic_commit_ordinal AS bigint),CAST(:head_economic_manifest_root_sha256 AS char(64)),
        CAST(:head_economic_commit_sha256 AS char(64)),:cash_account_id,
        :lot_receipt_id,CAST(:lot_receipt_version AS bigint),CAST(:lot_receipt_sha256 AS char(64))) r
""")


def _parent_key(risk: Row) -> str:
    """独立按组合、批次、证券和执行槽的固定前像计算 SELL 准入键。"""
    fields = (*genesis._IDENTITY, "decision_batch_id", "decision_batch_version", "decision_batch_sha256",
              "security_id", "execution_window_id")
    frame: list[JsonValue] = []
    for name in fields:
        value = risk[name]
        if isinstance(value, UUID):
            value = str(value)
        assert isinstance(value, (str, int))
        frame.append(value)
    frame.extend(("ADMISSION", 0))
    return codec._domain_hash("DAYU_STAGED_SELL_ADMISSION_OPERATION_V1", canonical_json_bytes(frame))


def _install(conn: Connection) -> None:
    """安装原冻结 Q16/Q17 变更守卫和逐字节固定的 SELL 准入候选。"""
    for ordinal, relation, pin in _CAS_GUARDS:
        source = archive._archived_sql(f"{_CAS_ARCHIVE}/q{ordinal}_storage.sql", pin)
        conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{relation} ENABLE ALWAYS TRIGGER tr_q{ordinal}_storage_v1")
    for source, pin in (*resource._PINS, *_WRITER_PINS):
        staged._install_candidate(conn, source, pin)


def _seed_checkpoint(conn: Connection, risk: Row) -> Row:
    """按真实 slot 全键插入合成 Q48 前态，并在同一原生行上计算原投影摘要。"""
    initial: Row = {
        **{key: risk[key] for key in checkpoint._SCOPE}, "execution_window_id": risk["execution_window_id"],
        "checkpoint_id": uuid4(), "checkpoint_version": 1, "state": "PROPOSAL_INCLUDED",
        "supersession_version": 0, "row_version": 2, "checkpoint_sha256": "0" * 64,
        "created_at": conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one(),
    }
    return dict(conn.execute(text(f"""
        WITH candidate AS (
            SELECT pg_catalog.jsonb_populate_record(NULL::{checkpoint._CHECKPOINT},CAST(:row AS jsonb)) AS c
        )
        INSERT INTO {checkpoint._CHECKPOINT}
        SELECT (pg_catalog.jsonb_populate_record(c,pg_catalog.jsonb_build_object(
                    'checkpoint_sha256',dayu_platform._normal_settlement_q048_hash_v1_internal(c)))).*
        FROM candidate
        RETURNING *
    """), {"row": dumps(initial, default=str)}).mappings().one())


def _owner_commit(conn: Connection, params: Row) -> dict[str, JsonValue]:
    """以受保护原生 owner 角色执行实际 SELL 写入。"""
    v6._tenant(conn, params)
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result: JsonValue = conn.execute(_CALL, params).scalar_one()
    assert isinstance(result, dict)
    return result


def _reject_owner(admin: Engine, params: Row, message: str) -> None:
    """执行正式入口并核对预期的 PostgreSQL 事务拒绝。"""
    with pytest.raises(DBAPIError) as invalid, admin.begin() as conn:
        _owner_commit(conn, params)
    cause = invalid.value.orig
    assert isinstance(cause, PsycopgError)
    assert (cause.sqlstate, cause.diag.message_primary) == ("23514", message), cause.diag.context


def _replay_population(admin: Engine, scope: Row) -> tuple[str, ...]:
    """独立读取暂存重放关系的同租户全量内容。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, scope)
        return tuple(conn.execute(text(f"""
            SELECT row_to_json(r)::text FROM {_RETAINED} r WHERE r.tenant_id=:tenant_id ORDER BY 1
        """), scope).scalars())


def _verify_late_rollback(admin: Engine, params: Row, scope: Row, before: dict[str, tuple[str, ...]]) -> None:
    """让重放保留的最后一步拒绝实际写入，验证整个经济事务回滚。"""
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE FUNCTION dayu_shadow_execution._fixture_sell_retention_failure() RETURNS trigger
            LANGUAGE plpgsql AS $$BEGIN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='{_LATE_FAILURE}'; END;$$;
            CREATE TRIGGER fixture_sell_retention_failure BEFORE INSERT ON {_RETAINED}
                FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._fixture_sell_retention_failure();
        """, execution_options=archive._NO_PARAMETERS)
    _reject_owner(admin, params, _LATE_FAILURE)
    assert resource._snapshot(admin, scope) == before
    assert _replay_population(admin, params) == ()
    with admin.begin() as conn:
        conn.exec_driver_sql(f"DROP TRIGGER fixture_sell_retention_failure ON {_RETAINED}")
        conn.exec_driver_sql("DROP FUNCTION dayu_shadow_execution._fixture_sell_retention_failure()")


def _commit_without_ack(admin: Engine, params: Row, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, JsonValue], int]:
    """首次服务端提交后断开实际驱动连接，并返回首写回执与后端进程号。"""
    original = admin.dialect.do_commit
    with admin.connect() as conn:
        driver = conn.connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        writer_pid = driver.info.backend_pid
        transaction = conn.begin()
        result = _owner_commit(conn, params)
        assert result["replayed"] is False

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """仅在目标事务实际提交后丢弃确认。"""
            assert connection.driver_connection is driver
            original(connection)
            driver.close()
            raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(admin.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK}$"):
                transaction.commit()
        conn.invalidate()
    return result, writer_pid


def _read_rows(conn: Connection, relation: str, params: Row, order: str) -> list[Row]:
    """绑定完整执行作用域，按稳定序号读取实际追加行。"""
    return [dict(row) for row in conn.execute(text(f"""
        SELECT t.* FROM dayu_platform.{relation} t WHERE {_SCOPE} ORDER BY {order}
    """), params).mappings()]


def _read_new_anchors(conn: Connection, params: Row, effect: Row) -> list[Row]:
    """从原完整 Q15 身份与新经济三元组读取全部 Q74 子行。"""
    return [dict(row) for row in conn.execute(text(f"""
        SELECT t.* FROM dayu_platform.shadow_projection_receipts t WHERE {resource._SCOPE}
          AND (t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
              =(:economic_commit_ordinal,:economic_manifest_root_sha256,:economic_commit_sha256)
        ORDER BY t.subject_kind,t.projection_receipt_id
    """), {**params, **effect}).mappings()]


def _verify_order(conn: Connection, params: Row, effect: Row, admission: Row) -> None:
    """核对原 Q44 订单和真实 Q45 事件链的方向、数量与经济父键。"""
    order, = _read_rows(conn, "shadow_orders", params, "order_version")
    events = _read_rows(conn, "shadow_order_events", params, "event_ordinal")
    assert (order["side"], order["state"], order["ordered_quantity"], order["filled_quantity"]) == (
        "SELL", "ACCEPTED", resource._QUANTITY, 0,
    )
    assert (order["admission_id"], order["admission_effect_key_sha256"], order["admission_reservation_manifest_root_sha256"]) == (
        admission["admission_id"], admission["effect_key_sha256"], admission["reservation_manifest_root_sha256"],
    )
    assert [(row["event_ordinal"], row["event_kind"]) for row in events] == [(0, "CREATED"), (1, "ACCEPTED")]
    for event in events:
        assert all(event[key] == order[key] for key in ("order_id", "order_version", "order_sha256"))
        assert all(event[key] == effect[key] for key in _EFFECT)
        assert event["occurred_at"] == effect["created_at"]
    original, accepted = events
    assert isinstance(created_bytes := original["event_bytes"], bytes)
    assert isinstance(accepted_bytes := accepted["event_bytes"], bytes)
    assert loads(created_bytes)["prior_event_sha256"] is None
    assert loads(accepted_bytes)["prior_event_sha256"] == original["event_sha256"]
    for row, raw in ((original, created_bytes), (accepted, accepted_bytes)):
        assert row["event_sha256"] == codec._domain_hash("DAYU_SELL_ADMISSION_ORDER_EVENT_CANDIDATE_V1", raw)


def _verify_reservations(
    conn: Connection, params: Row, effect: Row, admission: Row, anchors: list[Row], fee: int,
) -> dict[str, Row]:
    """证明金额为零的 Q73 保持空后缀，其他成员绑定实际 Q18 和 O44 观察。"""
    members = _read_rows(conn, "shadow_admission_reservation_memberships", params, "membership_ordinal")
    assert [(m["membership_ordinal"], m["reservation_purpose"], m["resource_kind"], m["required_amount"]) for m in members] == [
        (0, "SELL_QUANTITY", "QUANTITY", resource._QUANTITY), (1, "SELL_FEE_CASH_CEILING", "CASH", fee),
    ]
    rows = _read_rows(conn, "shadow_reservations", params, "reservation_purpose")
    by_purpose = {str(row["reservation_purpose"]): row for row in rows}
    observations = {r["projection_receipt_id"]: r for r in anchors if r["subject_kind"] == "RESERVATION"}
    assert len(rows) == len(observations) == 1 + bool(fee)
    for member in members:
        assert all(member[key] == admission[key] for key in ("admission_id", "reservation_manifest_root_sha256"))
        amount = member["required_amount"]
        if amount == 0:
            suffix = [key for key in member if key.startswith("reservation_") and key not in {
                "reservation_manifest_root_sha256", "reservation_purpose",
            }]
            assert len(suffix) == 15 and all(member[key] is None for key in suffix)
            continue
        reservation = by_purpose[str(member["reservation_purpose"])]
        assert all(reservation[f"created_{key.removeprefix('execution_')}"] == effect[key] for key in _EFFECT)
        assert (reservation["initial_amount"], reservation["remaining_amount"], reservation["filled_amount"],
                reservation["released_amount"], reservation["state"], reservation["row_version"]) == (amount, amount, 0, 0, "HELD", 1)
        observation = observations[member["reservation_projection_receipt_id"]]
        assert observation["reservation_id"] == reservation["reservation_id"] == member["reservation_id"]
        assert observation["reservation_effect_key_sha256"] == reservation["effect_key_sha256"] == member["reservation_effect_key_sha256"]
        assert observation["reservation_creation_sha256"] == reservation["reservation_creation_sha256"] == member["reservation_creation_sha256"]
        assert observation["observed_row_version"] == reservation["row_version"] == member["reservation_observed_row_version"]
        assert observation["observed_projection_sha256"] == reservation["projection_sha256"] == member["reservation_observed_projection_sha256"]
        assert all(observation[key] == member[f"reservation_{key}"] for key in _PROJECTION)
        assert all(observation[key] == effect[key] for key in _ECONOMIC)
    return by_purpose


def _verify_ledger(conn: Connection, effect: Row, reservations: dict[str, Row], fee: int) -> None:
    """通过原 G04 完整回读及原生过账核对按资源隔离的借贷和金额。"""
    arguments = {"tenant": effect["tenant_id"], "effect": effect["execution_effect_bundle_id"], "version": effect["effect_bundle_version"]}
    native = conn.execute(text("""
        SELECT dayu_platform._ledger_effect_plan_v2(:tenant,:effect,CAST(:version AS bigint))
    """), arguments).scalar_one()
    assert isinstance(native, list)
    assert [(item["role"], Decimal(item["amount"])) for item in native] == (
        [("RESERVE_QUANTITY", Decimal(resource._QUANTITY)), ("RESERVE_CASH", Decimal(fee))]
        if fee else [("RESERVE_QUANTITY", Decimal(resource._QUANTITY))]
    )
    txs = [dict(row) for row in conn.execute(text("""
        SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
            =(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version,:effect_bundle_sha256)
        ORDER BY t.economic_transaction_ordinal
    """), effect).mappings()]
    assert len(txs) == len(native)
    for ordinal, tx in enumerate(txs):
        assert tx["economic_transaction_ordinal"] == ordinal and tx["transaction_kind"] == "RESERVE"
        assert all(tx[key] == effect[key] for key in _ECONOMIC)
        amount = tx["transaction_amount_minor"]
        debit, credit = conn.execute(text("""
            SELECT posting_ordinal,account_kind,reservation_id,debit,credit
            FROM dayu_platform.shadow_ledger_postings
            WHERE (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
                =(:tenant_id,:ledger_transaction_id,:transaction_version,:transaction_fingerprint)
            ORDER BY posting_ordinal
        """), tx).all()
        kind, purpose = ("POSITION", "SELL_QUANTITY") if ordinal == 0 else ("CASH", "SELL_FEE_CASH_CEILING")
        assert debit == (0, f"{kind}_RESERVED", reservations[purpose]["reservation_id"], amount, 0)
        assert credit == (1, f"{kind}_AVAILABLE", None, 0, amount)


def _verify_commit(
    conn: Connection, obligation: Row, params: Row, cash_before: Row, lot_before: Row, checkpoint_before: Row, fee: int,
    committed: dict[str, JsonValue],
) -> None:
    """核验经济锚点、原生订单和受锁资源的实际 CAS。"""
    v6._tenant(conn, params)
    effect, = _read_rows(conn, "execution_effect_bundles", params, "effect_ordinal")
    admission, = _read_rows(conn, "shadow_admission_receipts", params, "admission_id")
    assert (effect["effect_kind"], effect["effect_ordinal"], effect["economic_commit_ordinal"]) == ("ADMISSION", 0, 5)
    assert (admission["side"], admission["ordered_quantity"], admission["expected_reservation_member_count"]) == (
        "SELL", resource._QUANTITY, 2,
    )
    assert all(admission[key] == effect[key] for key in _EFFECT)
    assert isinstance(result_effect := committed["effect"], dict)
    assert isinstance(result_admission := committed["admission"], dict)
    assert isinstance(result_order := committed["order_row"], dict)
    assert isinstance(result_transactions := committed["transactions"], list)
    assert result_effect["execution_effect_bundle_id"] == str(effect["execution_effect_bundle_id"])
    assert result_effect["effect_bundle_sha256"] == effect["effect_bundle_sha256"]
    assert result_admission["admission_id"] == str(admission["admission_id"])
    assert result_order["admission_id"] == result_admission["admission_id"]
    assert len(result_transactions) == 1 + bool(fee)
    assert isinstance(manifest := effect["child_manifest_bytes"], bytes)
    assert canonical_json_bytes(loads(manifest)) == manifest
    assert effect["child_manifest_root_sha256"] == codec._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", manifest)
    count = 1 + bool(fee)
    assert {name: len(entries) for name, entries in loads(manifest)["families"].items()} == {
        "order_events": 2, "fills": 0, "fees": 0, "admission_members": 2, "reservation_deltas": count,
        "ledger_transactions": count, "ledger_postings": 2 * count, "settlement_obligations": 0,
        "checkpoints": 0, "reversal_manifests": 0, "cash_created": 0, "cash_updated": int(bool(fee)),
        "lots_created": 0, "lots_updated": 1,
    }
    portfolio, cash_after, lot_after, lot_observation = resource._source_rows(conn, obligation)
    assert tuple(portfolio[key] for key in genesis._HEAD) == tuple(effect[key] for key in _ECONOMIC)
    anchors = _read_new_anchors(conn, params, effect)
    assert sorted(str(row["subject_kind"]) for row in anchors) == ["ECONOMIC_COMMIT", "LOT", *(["RESERVATION"] * (1 + bool(fee)))]
    anchor, = [row for row in anchors if row["subject_kind"] == "ECONOMIC_COMMIT"]
    assert (anchor["economic_operation_kind"], anchor["economic_operation_key_sha256"]) == ("ADMISSION", params["parent_key"])
    assert tuple(anchor[key] for key in genesis._PRIOR) == tuple(params[key] for key in genesis._HEAD)
    assert all(row["created_at"] == effect["created_at"] for row in anchors)
    assert lot_observation in anchors and lot_after["lot_creation_sha256"] == lot_before["lot_creation_sha256"]
    assert (lot_after["settled_quantity"], lot_after["reserved_quantity"], lot_after["quantity"]) == (
        lot_before["settled_quantity"], resource._QUANTITY, lot_before["quantity"],
    )
    assert lot_after["row_version"] == int(str(lot_before["row_version"])) + 1
    assert lot_after["projection_sha256"] != lot_before["projection_sha256"]
    if fee:
        assert cash_after["balance_minor"] == cash_before["balance_minor"]
        assert cash_after["reserved_minor"] == Decimal(str(cash_before["reserved_minor"])) + fee
        assert cash_after["row_version"] == int(str(cash_before["row_version"])) + 1
    else:
        assert cash_after == cash_before
    _verify_order(conn, params, effect, admission)
    reservations = _verify_reservations(conn, params, effect, admission, anchors, fee)
    _verify_ledger(conn, effect, reservations, fee)
    locked, = _read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
    assert locked == checkpoint_before


@pytest.mark.parametrize("fixed_minor", (0, 3), ids=("zero-fee", "positive-fee"))
def test_staged_sell_admission_commit_and_ack_replay(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, fixed_minor: int,
) -> None:
    """用真实结算 lot 验证原生准入、回滚、独立 ACK 恢复及不重复写入。"""
    admin, app = shadow_v6_candidate_pg
    monkeypatch.setattr(buy.settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(buy, "_seed_cut_source", partial(resource._seed_sell_policy, fixed_minor))
    buy._install_lanes(admin)
    obligation, claim = buy._fill_buy(admin, app, monkeypatch)
    buy._settle_buy(admin, app, obligation, claim)
    fee = resource._fixed_fee(fixed_minor)
    with admin.begin() as conn:
        v6._tenant(conn, claim)
        _install(conn)
        portfolio, cash, lot, receipt = resource._source_rows(conn, obligation)
        assert (portfolio["head_economic_commit_ordinal"], lot["settled_quantity"], receipt["economic_commit_ordinal"]) == (
            4, resource._QUANTITY, 4,
        )
        current = conn.execute(text(f"""
            SELECT sum(t.settled_quantity) FROM dayu_platform.shadow_position_lots t
            WHERE {resource._SCOPE} AND t.security_id=:security_id
        """), obligation).scalar_one()
        assert isinstance(current, Decimal) and current == int(current)
        risk = resource._seed_sell_risk(conn, portfolio, lot, int(current), fee, monkeypatch)
        before_checkpoint = _seed_checkpoint(conn, risk)
    params = resource._arguments(risk, portfolio, cash, receipt, _parent_key(risk))
    before = resource._snapshot(admin, obligation)
    v6._assert_rejected(app, _CALL, params, "42501", f"permission denied for function {_ENTRY}")
    v6._assert_rejected(app, text(f"SELECT tenant_id FROM {_RETAINED}"), params,
                        "42501", "permission denied for table sell_admission_replay_v1")
    _reject_owner(admin, {**params, "parent_key": "0" * 64}, "SHADOW_SELL_ADMISSION_COMMIT_INVALID")
    _verify_late_rollback(admin, params, obligation, before)
    committed, writer_pid = _commit_without_ack(admin, params, monkeypatch)
    after = resource._snapshot(admin, obligation)
    retained = _replay_population(admin, params)
    assert len(retained) == 1
    for table in ("shadow_fills", "shadow_fee_accruals", "shadow_settlement_obligations"):
        assert after[table] == before[table]
    with admin.begin() as conn:
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
        _verify_commit(conn, obligation, params, cash, lot, before_checkpoint, fee, committed)
    with admin.begin() as conn:
        assert _owner_commit(conn, params) == {**committed, "replayed": True}
    _reject_owner(admin, {**params, "lot_receipt_sha256": "f" * 64}, "SHADOW_SELL_ADMISSION_REQUEST_CONFLICT")
    assert resource._snapshot(admin, obligation) == after
    assert _replay_population(admin, params) == retained
