"""用原公开六参入口执行连续 SELL 准入与同日成交。"""

from collections.abc import Callable
from hashlib import sha256
from json import loads
from secrets import token_hex
from time import monotonic

import pytest
from psycopg import OperationalError as PsycopgOperationalError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobLeaseLostError
from dayu.investment.storage._shadow_execution_runtime import (
    _EXECUTION_LIMITS,
    complete_shadow_execution_job,
    execute_claimed_shadow_request,
)
from tests.integration.investment import test_b0_buy_admission_write as original
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_sell_admission_commit as commit
from tests.integration.investment import test_b0_staged_sell_admission_job as admission
from tests.integration.investment import test_b0_staged_sell_admission_resources as resources
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment import test_b0_staged_sell_fill_positive_source as positive
from tests.integration.investment import test_b0_staged_sell_fill_t0_write as writer
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.sell_fill_fresh_source_fixture import FreshSellFillFixture, seed_fresh_sell_fill_fixture
from tests.integration.investment.sell_fill_t0_protected_install_fixture import install_sell_fill_t0_protected
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_DIRECT = text("""
    SELECT dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1(
        :tenant,:request,:job,:attempt,CAST(:fence AS bigint))
""")
_ADMISSION_REPLAY = "dayu_shadow_execution.sell_admission_replay_v1"
_PROFILE_RECEIPTS = (admission._RECEIPTS, _ADMISSION_REPLAY, writer._REPLAY, writer._WITNESS)
_NOTIONAL = resources._PRICE * resources._QUANTITY


def _snapshot(admin: Engine, params: Row) -> dict[str, tuple[str, ...]]:
    """以独立连接读取真实经济数据及两阶段回执，供回滚和重放比较。"""
    rows = writer._snapshot(admin, params)
    with admin.connect() as conn:
        for relation in (admission._RECEIPTS, _ADMISSION_REPLAY):
            rows[relation] = tuple(conn.execute(text(f"""
                SELECT to_jsonb(r)::text FROM {relation} r WHERE r.tenant_id=:tenant ORDER BY 1
            """), params).scalars())
    return rows


def _result_bytes(result: dict[str, JsonValue], fixture: FreshSellFillFixture) -> bytes:
    """独立验证公开 v6 返回的规范结果、Job 绑定和两段固定经济顺序。"""
    assert isinstance(wire := result["result_bytes"], str) and wire.startswith("\\x")
    raw = bytes.fromhex(wire.removeprefix("\\x"))
    body = loads(raw)
    assert codec._canonical(body) == raw and sha256(raw).hexdigest() == result["result_sha256"]
    assert body["schema_name"] == "shadow_execution_result.v1" and body["schema_version"] == 1
    assert (body["tenant_id"], body["request_id"], body["job_run_id"], body["proposal_id"]) == (
        str(fixture.params["tenant"]), str(fixture.params["request"]), str(fixture.claim.job_id),
        str(fixture.risk["proposal_id"]),
    )
    assert body["effects"] == result["effects"] and body["transactions"] == result["transactions"]
    assert [ref["economic_commit_ordinal"] for ref in body["effects"]] == [5, 6]
    admission_count = 1 + bool(fixture.fee_ceiling_minor)
    release = fixture.fee_ceiling_minor - fixture.expected_fee_minor
    fill_count = 2 if not fixture.expected_fee_minor else 4 + bool(release)
    expected_order = [(5, n) for n in range(admission_count)] + [(6, n) for n in range(fill_count)]
    assert [(tx["economic_commit_ordinal"], tx["economic_transaction_ordinal"]) for tx in body["transactions"]] == expected_order
    return raw


def _verify_economics(
    conn: Connection, fixture: FreshSellFillFixture, cash_before: Row, lot_before: Row, raw: bytes,
) -> None:
    """核对两笔实际 G04 操作、Q74 前驱、终态资金及返回账本引用。"""
    params = fixture.params
    v6._tenant(conn, params)
    admitted, filled = commit._read_rows(conn, "execution_effect_bundles", params, "economic_commit_ordinal")
    assert [(row["effect_kind"], row["effect_ordinal"], row["economic_commit_ordinal"]) for row in (admitted, filled)] == [
        ("ADMISSION", 0, 5), ("FILL", 0, 6),
    ]
    before = commit._read_new_anchors(conn, params, admitted)
    after = commit._read_new_anchors(conn, params, filled)
    for anchors, expected in ((before, admitted), (after, filled)):
        assert [anchor["subject_kind"] for anchor in anchors] == [
            "ECONOMIC_COMMIT", "LOT", *(["RESERVATION"] * (1 + bool(fixture.fee_ceiling_minor))),
        ]
        assert all(row["created_at"] == expected["created_at"] for row in anchors)
    assert (after[0]["prior_commit_ordinal"], after[0]["prior_manifest_root_sha256"],
            after[0]["prior_commit_sha256"]) == (
        admitted["economic_commit_ordinal"], admitted["economic_manifest_root_sha256"], admitted["economic_commit_sha256"],
    )
    assert [ref["effect_sha256"] for ref in loads(raw)["effects"]] == [
        admitted["effect_bundle_sha256"], filled["effect_bundle_sha256"],
    ]
    checkpoint, = commit._read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
    assert (checkpoint["state"], checkpoint["row_version"], checkpoint["last_effect_bundle_sha256"]) == (
        "SETTLED", 3, filled["effect_bundle_sha256"],
    )
    order, = commit._read_rows(conn, "shadow_orders", params, "order_version")
    assert (order["side"], order["state"], order["ordered_quantity"], order["filled_quantity"], order["closed_at"]) == (
        "SELL", "FILLED", resources._QUANTITY, resources._QUANTITY, filled["created_at"],
    )
    events = commit._read_rows(conn, "shadow_order_events", params, "event_ordinal")
    assert [(row["event_ordinal"], row["effect_bundle_sha256"]) for row in events] == [
        (0, admitted["effect_bundle_sha256"]), (1, admitted["effect_bundle_sha256"]), (2, filled["effect_bundle_sha256"]),
    ]
    portfolio, cash, lot, _ = resources._source_rows(conn, fixture.prior_obligation)
    assert (portfolio["head_economic_commit_ordinal"], portfolio["head_economic_commit_sha256"]) == (
        6, filled["economic_commit_sha256"],
    )
    assert cash["balance_minor"] == int(str(cash_before["balance_minor"])) + _NOTIONAL - fixture.expected_fee_minor
    assert cash["reserved_minor"] == cash_before["reserved_minor"]
    assert lot["settled_quantity"] == int(str(lot_before["settled_quantity"])) - resources._QUANTITY
    assert lot["reserved_quantity"] == lot_before["reserved_quantity"]
    assert (after[1]["observed_row_version"], after[1]["observed_projection_sha256"]) == (
        lot["row_version"], lot["projection_sha256"],
    )
    reservations = {
        str(row["reservation_purpose"]): row
        for row in commit._read_rows(conn, "shadow_reservations", params, "reservation_purpose")
    }
    assert len(reservations) == 1 + bool(fixture.fee_ceiling_minor)
    release = fixture.fee_ceiling_minor - fixture.expected_fee_minor
    observed = {row["reservation_id"]: row for row in after if row["subject_kind"] == "RESERVATION"}
    for purpose, amount, released in (("SELL_QUANTITY", resources._QUANTITY, 0),
                                      ("SELL_FEE_CASH_CEILING", fixture.expected_fee_minor, release)):
        if not amount:
            continue
        row = reservations[purpose]
        assert (row["state"], row["filled_amount"], row["released_amount"], row["remaining_amount"], row["row_version"]) == (
            "RELEASED" if released else "CONSUMED", amount, released, 0, 2,
        )
        assert row["closed_at"] == filled["created_at"]
        receipt = observed[row["reservation_id"]]
        assert (receipt["observed_row_version"], receipt["observed_projection_sha256"]) == (2, row["projection_sha256"])
    commit._verify_ledger(conn, admitted, reservations, fixture.fee_ceiling_minor)
    fee, = commit._read_rows(conn, "shadow_fee_accruals", params, "fee_ordinal")
    assert fee["incremental_fee_minor"] == fixture.expected_fee_minor
    if fixture.expected_fee_minor:
        positive._verify_ledger(conn, filled, fee, reservations["SELL_FEE_CASH_CEILING"],
                                fee_minor=fixture.expected_fee_minor, released_minor=release)
    else:
        writer._verify_ledger(conn, filled)
    assert commit._read_rows(conn, "shadow_settlement_obligations", params, "obligation_id") == []
    fingerprints = conn.execute(text("""
        SELECT transaction_fingerprint FROM dayu_platform.shadow_ledger_transactions
        WHERE tenant_id=:tenant AND effect_effect_bundle_sha256 IN (:admission_sha,:fill_sha)
        ORDER BY economic_commit_ordinal,economic_transaction_ordinal
    """), {**params, "admission_sha": admitted["effect_bundle_sha256"], "fill_sha": filled["effect_bundle_sha256"]})
    assert list(fingerprints.scalars()) == [ref["transaction_fingerprint"] for ref in loads(raw)["transactions"]]


@pytest.mark.parametrize(("fixed_minor", "slippage_ppm"), ((0, 0), (2, 100_000)), ids=("zero-fee", "fee-surplus"))
def test_public_v6_sell_commits_adjacent_admission_and_fill_then_recovers_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    record_property: Callable[[str, float], None], fixed_minor: int, slippage_ppm: int,
) -> None:
    """以同一真实请求通过原入口写入相邻两段，校验整笔回滚及丢失确认后的回读。"""
    admin, app = shadow_v6_candidate_pg
    fixture = seed_fresh_sell_fill_fixture(
        admin, app, monkeypatch, profile=prior._install(admin), fixed_minor=fixed_minor, slippage_ppm=slippage_ppm,
        install_after_buy=install_sell_fill_t0_protected, pre_admit=False, atomic_issue=True,
    )
    params = fixture.params
    assert (fixture.expected_fee_minor, fixture.fee_ceiling_minor) == ((8, 9) if fixed_minor else (0, 0))
    with admin.begin() as conn:
        v6._tenant(conn, params)
        portfolio, cash, lot, _ = resources._source_rows(conn, fixture.prior_obligation)
        assert portfolio["head_economic_commit_ordinal"] == 4
        assert not commit._read_rows(conn, "execution_effect_bundles", params, "economic_commit_ordinal")
        conn.exec_driver_sql(writer._HEAD_GUARD, execution_options=archive._NO_PARAMETERS)
    before = _snapshot(admin, params)
    assert all(not before[rel] for rel in (*_PROFILE_RECEIPTS, writer._FEE_WITNESS))
    v6._assert_rejected(app, _DIRECT, params, "42501",
                        "permission denied for function _execute_locked_sell_admission_fill_t0_v1")
    v6._assert_rejected(app, original._CALL, {**params, "lease_token": token_hex(32)}, "55000", "SHADOW_CLAIM_LOST")
    assert _snapshot(admin, params) == before
    lease = fixture.store.heartbeat(fixture.scope, fixture.claim.lease).claim.lease
    with app.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(_EXECUTION_LIMITS).one()
        conn.exec_driver_sql("SET LOCAL test.sell_t0_late_abort='on'")
        with pytest.raises(DBAPIError, match=writer._LATE_ABORT), conn.begin_nested():
            conn.execute(original._CALL, params).one()
    assert _snapshot(admin, params) == before
    fixture.store.heartbeat(fixture.scope, lease)

    first: dict[str, JsonValue] | None = None
    commit_started: float | None = None
    with admission._lose_ack(app, monkeypatch) as commits:
        with pytest.raises(OperationalError, match="synthetic protected SELL commit acknowledgement loss") as lost:
            with app.begin() as conn:
                v6._tenant(conn, params)
                conn.execute(_EXECUTION_LIMITS).one()
                started = monotonic()
                first = conn.execute(original._CALL, params).scalar_one()
                record_property("sell_public_execute_seconds", monotonic() - started)
                assert first is not None and first["replayed"] is False
                commit_started = monotonic()
        assert commit_started is not None
        record_property("sell_public_commit_seconds", monotonic() - commit_started)
    assert isinstance(lost.value.orig, PsycopgOperationalError) and len(commits) == 1 and first is not None
    raw = _result_bytes(first, fixture)

    after = _snapshot(admin, params)
    assert all(len(after[rel]) == 1 for rel in _PROFILE_RECEIPTS)
    assert len(after[writer._FEE_WITNESS]) == bool(fixture.expected_fee_minor)
    assert before["shadow_settlement_obligations"] == after["shadow_settlement_obligations"]
    claim = positive._claim_after_ack_loss(fixture, lease)
    if claim.attempt_id != lease.attempt_id:
        with pytest.raises(JobLeaseLostError, match="SHADOW_CLAIM_LOST"):
            execute_claimed_shadow_request(fixture.store, fixture.scope, fixture.claim)
    with app.begin() as conn:
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != commits[0]
    result = execute_claimed_shadow_request(fixture.store, fixture.scope, claim)
    assert result.replayed and result.document.canonical_bytes == raw
    assert _snapshot(admin, params) == after
    with admin.begin() as conn:
        _verify_economics(conn, fixture, cash, lot, raw)

    claim = positive._claim_after_ack_loss(fixture, claim.lease)
    receipt = complete_shadow_execution_job(fixture.store, fixture.scope, claim, result)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result == result.document
