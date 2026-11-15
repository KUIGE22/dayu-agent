"""在隔离 PostgreSQL 核对正费用 SELL 新来源成交、原账本和 ACK 恢复。"""

from hashlib import sha256
from json import loads
from secrets import token_hex
from time import monotonic, sleep

import pytest
from psycopg import OperationalError as PsycopgOperationalError
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.jobs import JobClaim, JobLeaseHandle, JobLeaseLostError, JobState
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_sell_admission_commit as commit
from tests.integration.investment import test_b0_staged_sell_admission_job as admission
from tests.integration.investment import test_b0_staged_sell_admission_resources as resources
from tests.integration.investment import test_b0_staged_sell_fill_plan as prior
from tests.integration.investment import test_b0_staged_sell_fill_t0_write as writer
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.sell_fill_fresh_source_fixture import FreshSellFillFixture, seed_fresh_sell_fill_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_FEE_CEILING = 9
_QUANTITY = 2
_PRICE = 137
_NOTIONAL = _QUANTITY * _PRICE
_FILL_ORDINAL = 6
_EXECUTE = "dayu_shadow_execution._execute_locked_sell_fill_t0_v1"
_BRIDGE = "dayu_shadow_execution._fixture_execute_positive_sell_fill_v1"
_SIGNATURE = "(uuid,uuid,uuid,uuid,bigint,text)"
_CALL = text(f"""
    SELECT {_BRIDGE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token)
""")
_DIRECT = text(f"""
    SELECT {_EXECUTE}(:tenant,:request,:job,:attempt,CAST(:fence AS bigint))
""")
_TX_KINDS = ("FILL_CASH", "FILL_POSITION", "FEE_ACCRUAL", "FEE_SETTLEMENT")
_TX_ROLES = ("FILL_CASH_SELL", "FILL_POSITION_SELL", "FEE_ACCRUAL", "FEE_SETTLEMENT")
_TX_ACCOUNTS = (
    ("CASH_AVAILABLE", "SYSTEM_EQUITY"), ("SYSTEM_EQUITY", "POSITION_RESERVED"),
    ("SYSTEM_FEE", "SYSTEM_EQUITY"), ("SYSTEM_EQUITY", "CASH_RESERVED"),
)
_REF_FIELDS = (
    ("transaction_id", "ledger_transaction_id"), ("version", "transaction_version"),
    ("fingerprint", "transaction_fingerprint"), ("kind", "transaction_kind"),
    ("amount_minor", "transaction_amount_minor"), ("effect_effect_bundle_sha256", "effect_effect_bundle_sha256"),
)


def _install_positive_bridge(admin: Engine) -> None:
    """参数为隔离管理引擎。安装固定原生候选与真实领取校验桥，数据库错误直接传播。"""
    writer._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{_SIGNATURE} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $body$
            BEGIN
                PERFORM dayu_shadow_execution._check_execution_claim_v1_internal($1,$2,$3,$4,$5,$6,true);
                RETURN pg_catalog.to_jsonb({_EXECUTE}($1,$2,$3,$4,$5));
            END;
            $body$;
            ALTER FUNCTION {_BRIDGE}{_SIGNATURE} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{_SIGNATURE} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{_SIGNATURE} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)


def _claim_after_ack_loss(fixture: FreshSellFillFixture, lease: JobLeaseHandle) -> JobClaim:
    """使用原租期续约，过期时从同一签发请求重新领取，无法领取时抛断言。"""
    try:
        return fixture.store.heartbeat(fixture.scope, lease).claim
    except JobLeaseLostError:
        recovered, = fixture.store.recover(fixture.scope)
        assert (recovered.job_id, recovered.attempt_id, recovered.job_state) == (lease.job_id, lease.attempt_id, JobState.READY)
        cutoff = monotonic() + fixture.claim.descriptor.retry_max_seconds
        while monotonic() < cutoff:
            claim = fixture.store.claim(fixture.scope, fixture.claim.worker_id)
            if claim is not None:
                assert (claim.job_id, claim.payload) == (fixture.claim.job_id, fixture.claim.payload)
                assert claim.attempt_id != lease.attempt_id and claim.lease.fence > lease.fence
                return claim
            sleep(0.1)
        raise AssertionError("过期的已提交 SELL 请求未按原重试策略重新领取")


def _verify_ledger(
    conn: Connection, effect: Row, fee: Row, fee_reservation: Row, *, fee_minor: int, released_minor: int,
) -> list[Row]:
    """按实际 Q66、Q47、费用预留及金额核对 G04 和原生借贷，返回按序 Q19，漂移时抛断言。"""
    roles, kinds, accounts = _TX_ROLES, _TX_KINDS, _TX_ACCOUNTS
    amounts = (_NOTIONAL, _QUANTITY, fee_minor, fee_minor)
    if released_minor:
        roles += ("RELEASE_CASH",)
        kinds += ("RELEASE",)
        accounts += (("CASH_AVAILABLE", "CASH_RESERVED"),)
        amounts += (released_minor,)
    plan = conn.execute(text("""
        SELECT dayu_platform._ledger_effect_plan_v2(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version)
    """), effect).scalar_one()
    assert [(tx["role"], tx["amount"]) for tx in plan] == list(zip(roles, map(str, amounts), strict=True))
    transactions = [dict(tx) for tx in conn.execute(text("""
        SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
             =(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version,:effect_bundle_sha256)
        ORDER BY t.economic_transaction_ordinal
    """), effect).mappings()]
    assert [(tx["transaction_kind"], tx["transaction_amount_minor"]) for tx in transactions] == list(
        zip(kinds, amounts, strict=True),
    )
    for ordinal, (tx, (debit_kind, credit_kind)) in enumerate(zip(transactions, accounts, strict=True)):
        assert (tx["economic_commit_ordinal"], tx["economic_transaction_ordinal"]) == (_FILL_ORDINAL, ordinal)
        amount = tx["transaction_amount_minor"]
        debit, credit = conn.execute(text("""
            SELECT posting_ordinal,account_kind,debit,credit,system_account_code,cash_account_id,cash_currency,reservation_id
            FROM dayu_platform.shadow_ledger_postings
            WHERE (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
                =(:tenant_id,:ledger_transaction_id,:transaction_version,:transaction_fingerprint)
            ORDER BY posting_ordinal
        """), tx).all()
        assert tuple(debit[:4]) == (0, debit_kind, amount, 0)
        assert tuple(credit[:4]) == (1, credit_kind, 0, amount)
        if ordinal == 2:
            assert (debit.system_account_code, credit.system_account_code) == ("FEE_EXPENSE", "FEE_PAYABLE")
        if tx["transaction_kind"] == "FEE_SETTLEMENT":
            assert debit.system_account_code == "FEE_PAYABLE"
        if credit_kind == "CASH_RESERVED":
            assert (credit.cash_account_id, credit.cash_currency, credit.reservation_id) == (
                fee_reservation["cash_account_id"], "USD", fee_reservation["reservation_id"],
            )
        if tx["transaction_kind"] == "RELEASE":
            assert (debit.cash_account_id, debit.cash_currency, debit.reservation_id) == (
                fee_reservation["cash_account_id"], "USD", None,
            )
    for prefix, tx in zip(("fee_accrual", "fee_settlement"), transactions[2:4], strict=True):
        assert tuple(fee[f"{prefix}_{suffix}"] for suffix, _ in _REF_FIELDS) == tuple(tx[key] for _, key in _REF_FIELDS)
    return transactions


def _verify_committed(
    conn: Connection, params: Row, cash_before: Row, lot_before: Row, first: dict[str, JsonValue],
    *, fee_minor: int, released_minor: int,
) -> None:
    """按完整业务作用域读取正费用后像、锚和结果；验证失败时抛断言。"""
    v6._tenant(conn, params)
    admitted, effect = commit._read_rows(conn, "execution_effect_bundles", params, "economic_commit_ordinal")
    assert (admitted["effect_kind"], admitted["economic_commit_ordinal"]) == ("ADMISSION", _FILL_ORDINAL - 1)
    assert (effect["effect_kind"], effect["economic_commit_ordinal"], effect["expected_settlement_obligation_count"]) == (
        "FILL", _FILL_ORDINAL, 0,
    )
    assert (effect["expected_fee_accrual_count"], effect["expected_reservation_delta_count"]) == (1, 2)
    tx_count = len(_TX_KINDS) + bool(released_minor)
    assert (effect["expected_ledger_transaction_count"], effect["expected_ledger_posting_count"]) == (tx_count, 2 * tx_count)
    fill, = commit._read_rows(conn, "shadow_fills", params, "fill_ordinal")
    fee, = commit._read_rows(conn, "shadow_fee_accruals", params, "fee_ordinal")
    assert (fill["fill_side"], fill["quantity"], fill["price_minor"], fill["notional_minor"]) == (
        "SELL", _QUANTITY, _PRICE, _NOTIONAL,
    )
    assert (fee["fee_ordinal"], fee["fee_currency"], fee["incremental_fee_minor"], fee["fill_sha256"]) == (
        0, "USD", fee_minor, fill["fill_sha256"],
    )
    assert (fee["cumulative_notional_minor"], fee["cumulative_fee_minor"]) == (_NOTIONAL, fee_minor)
    assert fee["effect_bundle_sha256"] == fill["effect_bundle_sha256"] == effect["effect_bundle_sha256"]

    checkpoint, = commit._read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
    assert (checkpoint["state"], checkpoint["row_version"], checkpoint["last_effect_bundle_sha256"],
            checkpoint["closed_at"]) == (
        "SETTLED", 3, effect["effect_bundle_sha256"], effect["created_at"],
    )
    portfolio, cash, lot, lot_observation = resources._source_rows(conn, {**params, **lot_before})
    assert (portfolio["head_economic_commit_ordinal"], portfolio["head_economic_commit_sha256"]) == (
        _FILL_ORDINAL, effect["economic_commit_sha256"],
    )
    assert int(str(cash["balance_minor"])) == int(str(cash_before["balance_minor"])) + _NOTIONAL - fee_minor
    assert (cash_before["reserved_minor"], cash["reserved_minor"]) == (_FEE_CEILING, 0)
    assert cash["row_version"] == int(str(cash_before["row_version"])) + 1
    assert cash["ledger_cursor"] == int(str(cash_before["ledger_cursor"])) + 1
    assert int(str(lot_before["settled_quantity"])) - int(str(lot["settled_quantity"])) == _QUANTITY
    assert (lot_before["reserved_quantity"], lot["reserved_quantity"]) == (_QUANTITY, 0)

    anchors = commit._read_new_anchors(conn, params, effect)
    assert [row["subject_kind"] for row in anchors] == ["ECONOMIC_COMMIT", "LOT", "RESERVATION", "RESERVATION"]
    authority, observed_lot, *observed_reservations = anchors
    assert authority["prior_commit_sha256"] == admitted["economic_commit_sha256"]
    assert observed_lot == lot_observation and observed_lot["observed_projection_sha256"] == lot["projection_sha256"]
    assert all(row["created_at"] == effect["created_at"] for row in anchors)
    by_id = {row["reservation_id"]: row for row in observed_reservations}
    fee_reservation, quantity_reservation = commit._read_rows(conn, "shadow_reservations", params, "reservation_purpose")
    assert (fee_reservation["reservation_purpose"], fee_reservation["initial_amount"]) == (
        "SELL_FEE_CASH_CEILING", _FEE_CEILING,
    )
    assert (quantity_reservation["reservation_purpose"], quantity_reservation["initial_amount"]) == (
        "SELL_QUANTITY", _QUANTITY,
    )
    for row, filled, released in ((fee_reservation, fee_minor, released_minor), (quantity_reservation, _QUANTITY, 0)):
        assert (row["state"], row["filled_amount"], row["released_amount"], row["remaining_amount"], row["row_version"]) == (
            "RELEASED" if released else "CONSUMED", filled, released, 0, 2,
        )
        assert row["closed_at"] == effect["created_at"]
        observed = by_id[row["reservation_id"]]
        assert (observed["observed_row_version"], observed["observed_projection_sha256"]) == (2, row["projection_sha256"])
    assert fee_reservation["cash_account_id"] == cash_before["cash_account_id"]
    transactions = _verify_ledger(
        conn, effect, fee, fee_reservation, fee_minor=fee_minor, released_minor=released_minor,
    )

    result_bytes = first["result_bytes"]
    assert isinstance(result_bytes, str) and result_bytes.startswith("\\x")
    raw = bytes.fromhex(result_bytes.removeprefix("\\x"))
    assert sha256(raw).hexdigest() == first["result_sha256"]
    document = loads(raw)
    assert [row["effect_id"] for row in document["effects"]] == [str(effect["execution_effect_bundle_id"])]
    assert [row["transaction_fingerprint"] for row in document["transactions"]] == [
        tx["transaction_fingerprint"] for tx in transactions
    ]


@pytest.mark.parametrize(
    ("fixed_minor", "slippage_ppm", "fee_minor", "released_minor"),
    ((3, 0, 9, 0), (2, 100_000, 8, 1)),
    ids=("fee-ceiling-consumed", "fee-ceiling-surplus"),
)
def test_positive_sell_fill_fresh_source_writes_and_replays_after_lost_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    fixed_minor: int, slippage_ppm: int, fee_minor: int, released_minor: int,
) -> None:
    """按合成费用和滑点分别核对原生消费与释放。验证回滚和冷重放，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    fixture = seed_fresh_sell_fill_fixture(
        admin, app, monkeypatch, profile=prior._install(admin), fixed_minor=fixed_minor, slippage_ppm=slippage_ppm,
    )
    params = fixture.params
    assert fixture.expected_fee_minor == fee_minor and fixture.fee_ceiling_minor == _FEE_CEILING == fee_minor + released_minor
    with app.begin() as conn:
        v6._tenant(conn, params)
        plan = conn.execute(prior._PLAN, params).scalar_one()
        assert (plan["effect_shell"]["effect_kind"], plan["effect_shell"]["economic_commit_ordinal"]) == ("FILL", _FILL_ORDINAL)
        assert plan["fill_row"]["simulation_policy_sha256"] == fixture.config_sha256
        assert plan["fee_row"]["incremental_fee_minor"] == fee_minor
        operation = loads(bytes.fromhex(plan["operation_bytes"].removeprefix("\\x")))
        assert operation[0] == "DAYU_STAGED_SELL_FILL_SOURCE_V1"
        assert operation[-5:] == [str(_QUANTITY), str(_PRICE), str(_NOTIONAL), str(fee_minor), str(released_minor)]
    _install_positive_bridge(admin)
    lease = fixture.store.heartbeat(fixture.scope, fixture.claim.lease).claim.lease
    params = {**params, "fence": lease.fence, "lease_token": lease.raw_token}
    with admin.begin() as conn:
        v6._tenant(conn, params)
        _, cash, lot, _ = resources._source_rows(conn, fixture.prior_obligation)
    before = writer._snapshot(admin, params)
    assert all(not before[rel] for rel in (writer._REPLAY, writer._WITNESS, writer._FEE_WITNESS))
    v6._assert_rejected(app, _DIRECT, params, "42501", "permission denied for function _execute_locked_sell_fill_t0_v1")
    v6._assert_rejected(app, _CALL, {**params, "lease_token": token_hex(32)}, "55000", "SHADOW_CLAIM_LOST")
    if released_minor:
        with admin.begin() as conn:
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            with pytest.raises(DBAPIError, match="SHADOW_SELL_FILL_RESERVATION_CLOSE_INVALID") as denied, conn.begin_nested():
                conn.execute(text("""
                    UPDATE dayu_platform.shadow_reservations r
                    SET filled_amount=:fee_minor, released_amount=:released_minor, remaining_amount=0,
                        state='RELEASED', row_version=r.row_version+1, closed_at=clock_timestamp(),
                        last_effect_kind='FILL', last_effect_ordinal=0, last_effect_bundle_version=1
                    WHERE (r.tenant_id,r.unit_id,r.portfolio_id,r.reservation_purpose)
                         =(:tenant,:unit_id,:portfolio_id,'SELL_FEE_CASH_CEILING')
                """), {**params, "fee_minor": fee_minor, "released_minor": released_minor})
            assert isinstance(denied.value.orig, CheckViolation)
    assert writer._snapshot(admin, params) == before
    with app.begin() as conn:
        v6._tenant(conn, params)
        conn.exec_driver_sql("SET LOCAL test.sell_t0_late_abort='on'")
        with pytest.raises(DBAPIError, match=writer._LATE_ABORT), conn.begin_nested():
            conn.execute(_CALL, params).one()
    assert writer._snapshot(admin, params) == before
    fixture.store.heartbeat(fixture.scope, lease)

    first: dict[str, JsonValue] | None = None
    with admission._lose_ack(app, monkeypatch) as commits:
        with pytest.raises(OperationalError, match=writer._ACK) as dropped:
            with app.begin() as conn:
                v6._tenant(conn, params)
                first = conn.execute(_CALL, params).scalar_one()
                assert first is not None and first["replayed"] is False
    assert isinstance(dropped.value.orig, PsycopgOperationalError) and len(commits) == 1 and first is not None
    replay_claim = _claim_after_ack_loss(fixture, lease)
    if replay_claim.attempt_id != lease.attempt_id:
        v6._assert_rejected(app, _CALL, params, "55000", "SHADOW_CLAIM_LOST")
    params = {**params, "attempt": replay_claim.attempt_id, "fence": replay_claim.lease.fence,
              "lease_token": replay_claim.lease.raw_token}
    after = writer._snapshot(admin, params)
    assert after["shadow_settlement_obligations"] == before["shadow_settlement_obligations"]
    assert all(len(after[rel]) == 1 for rel in (writer._REPLAY, writer._WITNESS, writer._FEE_WITNESS))
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != commits[0]
        assert conn.execute(_CALL, params).scalar_one() == {**first, "replayed": True}
    assert writer._snapshot(admin, params) == after
    with admin.begin() as conn:
        _verify_committed(conn, params, cash, lot, first, fee_minor=fee_minor, released_minor=released_minor)
