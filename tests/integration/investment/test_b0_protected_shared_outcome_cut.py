"""验证合成 BUY、原 O15 和受保护 SELL 共用的原生三臂截点。"""

from datetime import datetime, timedelta
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.portfolio_performance import (
    ArmCode,
    FeeDirection,
    PortfolioMetricArmV1,
    PortfolioMetricFeeExpenseContributionV1,
    PortfolioMetricFillContributionV1,
    PortfolioMetricInputsV1,
    PortfolioMetricLimitsV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from dayu.investment.storage._shadow_execution_runtime import complete_shadow_execution_job, execute_claimed_shadow_request
from tests.integration.investment import test_b0_common_outcome_cut as native
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_held_valuation as held_value
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_portfolio_outcome_held as held_outcome
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_staged_sell_fill_plan as sell
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.protected_shared_cut_arms_fixture import seed_protected_shared_cut_arms
from tests.integration.investment.protected_shared_cut_cost_fixture import seal_protected_shared_cut_cost
from tests.integration.investment.protected_shared_cut_market_fixture import (
    bind_protected_shared_cut_market,
    protected_shared_cut_return_window_seconds,
)
from tests.integration.investment.protected_shared_cut_population_fixture import freeze_protected_shared_cut_population
from tests.integration.investment.sell_fill_fresh_source_fixture import seed_fresh_sell_fill_fixture
from tests.integration.investment.sell_fill_t0_protected_install_fixture import install_sell_fill_t0_protected
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ARMS = ("Q0", "A1", "A2")
_HEADS = (6, 1, 1)
_MARK_PRICE = 137
_OPENING_CASH = 1000
_OPENING_QUANTITY = 10
_FILL_QUANTITY = 2
_TRADE_NOTIONAL = 274
_SURPLUS_FEE = 8
_SURPLUS_CEILING = 9
_METRIC_LIMITS = PortfolioMetricLimitsV1(
    max_valuation_points=3,
    max_fill_contributions=2,
    max_fee_expense_contributions=1,
    max_cost_contributions=2,
)
_SCOPE = " AND ".join(f"r.{column}=:{column}" for column in genesis._IDENTITY)
_STORED = text("""
    SELECT to_jsonb(c)::text
    FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    ORDER BY CASE arm_code WHEN 'Q0' THEN 0 WHEN 'A1' THEN 1 ELSE 2 END
""")
_PROJECTIONS = (
    ("cash_root_sha256", "DAYU_OUTCOME_CASH_HEAD_V1", "shadow_cash_accounts", "cash_account_id"),
    ("lot_root_sha256", "DAYU_OUTCOME_LOT_HEAD_V1", "shadow_position_lots", "lot_id"),
    ("reservation_root_sha256", "DAYU_OUTCOME_RESERVATION_HEAD_V1", "shadow_reservations", "reservation_id"),
)
_TRANSACTIONS = text(f"""
    SELECT to_jsonb(r)::text, r.ledger_transaction_id, r.transaction_version, r.transaction_fingerprint
    FROM dayu_platform.shadow_ledger_transactions r
    WHERE {_SCOPE} AND r.economic_commit_ordinal<=:economic_commit_ordinal
    ORDER BY r.economic_commit_ordinal, r.economic_transaction_ordinal
""")
_POSTINGS = text("""
    SELECT to_jsonb(p)::text FROM dayu_platform.shadow_ledger_postings p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
        =(:tenant_id,:ledger_transaction_id,:transaction_version,:transaction_fingerprint)
    ORDER BY p.posting_ordinal
""")
_RESERVATION_KEYS = (
    "decision_batch_id", "decision_batch_version", "decision_batch_sha256",
    "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id", "execution_window_id",
    "reservation_id", "effect_key_sha256", "reservation_purpose", "resource_kind", "resource_identity_sha256",
    "cash_account_id", "cash_currency", "position_lot_id", "position_security_id", "position_lot_creation_sha256",
    "reservation_creation_sha256",
)
_POSTING_RESERVATION_KEYS = ", ".join(
    key if key.startswith("reservation_") else f"reservation_{key}" for key in _RESERVATION_KEYS
)
_ACCOUNTING = text(f"""
    WITH postings AS (
        SELECT p.*, r.transaction_kind AS parent_kind
        FROM dayu_platform.shadow_ledger_transactions r
        JOIN dayu_platform.shadow_ledger_postings p
          USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
        WHERE {_SCOPE} AND r.economic_commit_ordinal<=:economic_commit_ordinal
    )
    SELECT 'CASH' AS kind, jsonb_build_array(cash_account_id,cash_currency) AS identity,
           ARRAY[sum(debit-credit),
                 coalesce(sum(debit-credit) FILTER (WHERE account_kind='CASH_RESERVED'),0)] AS amounts,
           count(*) AS posting_count
    FROM postings WHERE account_kind IN ('CASH_AVAILABLE','CASH_RESERVED')
    GROUP BY cash_account_id,cash_currency
    UNION ALL
    SELECT 'LOT', jsonb_build_array(position_lot_id,position_security_id,position_lot_creation_sha256),
           ARRAY[sum(debit-credit),
                 coalesce(sum(debit-credit) FILTER (WHERE account_kind='POSITION_RESERVED'),0)],
           count(*)
    FROM postings WHERE account_kind IN ('POSITION_AVAILABLE','POSITION_RESERVED')
    GROUP BY position_lot_id,position_security_id,position_lot_creation_sha256
    UNION ALL
    SELECT 'RESERVATION', jsonb_build_array({_POSTING_RESERVATION_KEYS}),
           ARRAY[coalesce(sum(debit) FILTER (WHERE parent_kind='RESERVE'),0),
                 coalesce(sum(credit) FILTER (WHERE parent_kind NOT IN ('RESERVE','RELEASE')),0),
                 coalesce(sum(credit) FILTER (WHERE parent_kind='RELEASE'),0),sum(debit-credit)],
           count(*)
    FROM postings WHERE account_kind IN ('CASH_RESERVED','POSITION_RESERVED')
    GROUP BY {_POSTING_RESERVATION_KEYS}
    UNION ALL
    SELECT 'OBLIGATION', '[]'::jsonb, ARRAY[coalesce(sum(debit-credit),0)], count(*)
    FROM postings WHERE account_kind='SETTLEMENT_OBLIGATION'
""")


def _make_draft(conn: Connection, experiment: Row, population: Row, cost: Row) -> Row:
    """绑定原 QPOP 和已封存 O43 成本；父键或窗口不合时拒绝写入。"""
    v6._tenant(conn, {"tenant": experiment["tenant_id"]})
    policy = dict(conn.execute(native._POLICY, experiment).mappings().one())
    stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    seconds = policy["return_window_seconds"]
    unit_count = population["materialized_unit_count"]
    assert isinstance(stamp, datetime) and type(seconds) is int and type(unit_count) is int
    assert isinstance(cost_cutoff := cost["cost_cutoff_at"], datetime) and cost_cutoff <= stamp
    root = str(population["materialized_unit_manifest_root_sha256"])
    snapshot_bytes = codec._canonical(["fixture-buy-o15-protected-sell", root, stamp.isoformat()])
    boundary = {
        **experiment,
        **{key: cost[key] for key in (*single._COST_KEY, "cost_set_sha256")},
        "outcome_snapshot_id": uuid4(),
        "outcome_snapshot_version": 1,
        "outcome_snapshot_sha256": three._digest("SNAPSHOT", snapshot_bytes),
    }
    single._insert(conn, "common_outcome_snapshots", {
        **boundary, **population, **policy,
        "as_of_at": stamp, "cutoff_at": stamp,
        "return_observation_start_at": stamp - timedelta(seconds=seconds), "return_observation_end_at": stamp,
        "return_anchor_identity_sha256": three._digest("ANCHOR", stamp.isoformat()),
        **{f"{key}_sha256": three._digest("BOUNDARY", key) for key in (
            "evaluation_policy", "calendar_snapshot", "market_snapshot", "corporate_action_snapshot", "fx_snapshot",
        )},
        "valuation_method": "fixture.protected-shared-cut", "cost_set_state": "SEALED", "snapshot_state": "DRAFT",
        "expected_arm_cut_count": len(_ARMS), "ledger_cut_manifest_root_sha256": three._digest("CUTS", b"[]"),
        "expected_portfolio_snapshot_count": len(_ARMS), "expected_portfolio_outcome_count": len(_ARMS),
        "expected_unit_outcome_count": len(_ARMS) * unit_count, "expected_pair_comparison_count": len(_ARMS) * unit_count,
        "expected_forward_snapshot_count": 0, "expected_label_count": 0, "expected_calibration_metric_count": 0,
        "row_version": 0, "snapshot_bytes": snapshot_bytes, "created_at": stamp,
    })
    return {**boundary, "tenant": experiment["tenant_id"]}


def _assert_portfolio_cut(conn: Connection, cut: Row, portfolio: Row, ordinal: int,
                          tail_transaction: tuple[int, str], transaction_count: int) -> None:
    """逐一比对原组合范围、Q74 头、Q19 尾项、账本前缀和投影根，差异时报错。"""
    assert all(cut[key] == portfolio[key] for key in genesis._IDENTITY)
    assert tuple(cut[key.removeprefix("head_")] for key in genesis._HEAD) == tuple(
        portfolio[key] for key in genesis._HEAD
    )
    tail = ledger._tail(conn, cut, ordinal)
    assert tail[0] == tail[3] == ordinal and (tail[6], tail[-1]) == tail_transaction
    assert tail[3:-1] == tuple(cut[k] for k in single._TAIL_KEYS)

    transaction_frames = []
    for raw, tx_id, version, fingerprint in conn.execute(_TRANSACTIONS, cut):
        postings = conn.execute(_POSTINGS, {
            "tenant_id": cut["tenant_id"], "ledger_transaction_id": tx_id,
            "transaction_version": version, "transaction_fingerprint": fingerprint,
        }).scalars().all()
        assert len(postings) == 2
        transaction_frames.append([loads(raw, parse_int=str, parse_float=str), [
            loads(posting, parse_int=str, parse_float=str) for posting in postings
        ]])
    assert len(transaction_frames) == transaction_count
    assert cut["ledger_root_sha256"] == codec._domain_hash(
        "DAYU_OUTCOME_LEDGER_PREFIX_V1", codec._canonical(transaction_frames),
    )
    assert cut["last_ledger_transaction_sha256"] == codec._domain_hash(
        "DAYU_OUTCOME_LEDGER_TAIL_V1", codec._canonical(transaction_frames[-1][0]),
    )
    for column, domain, table, order in _PROJECTIONS:
        rows = conn.execute(text(f"SELECT to_jsonb(r)::text FROM dayu_platform.{table} r WHERE {_SCOPE} ORDER BY {order}"),
                            cut).scalars()
        projection = [loads(row, parse_int=str, parse_float=str) for row in rows]
        assert cut[column] == codec._domain_hash(domain, codec._canonical(projection))


def _assert_accounting(conn: Connection, cut: Row, *, trade: bool, sell_fee: int) -> None:
    """以原 Q20 按账户、批次和预留全键核算余额，含结清后的零余额实分录。"""
    balances = {(kind, tuple(identity)): (amounts, count)
                for kind, identity, amounts, count in conn.execute(_ACCOUNTING, cut)}
    cash_identity, balance, reserved = conn.execute(text(f"""
        SELECT jsonb_build_array(cash_account_id,currency),balance_minor,reserved_minor
        FROM dayu_platform.shadow_cash_accounts r WHERE {_SCOPE}
    """), cut).one()
    lots = conn.execute(text(f"""
        SELECT jsonb_build_array(lot_id,security_id,lot_creation_sha256),
               creation_origin,quantity,settled_quantity,reserved_quantity
        FROM dayu_platform.shadow_position_lots r WHERE {_SCOPE} ORDER BY creation_origin DESC
    """), cut).all()
    reservations = conn.execute(text(f"""
        SELECT jsonb_build_array({', '.join(_RESERVATION_KEYS)}),
               initial_amount,filled_amount,released_amount,remaining_amount
        FROM dayu_platform.shadow_reservations r WHERE {_SCOPE} ORDER BY initial_amount
    """), cut).all()
    assert (balance, reserved) == (_OPENING_CASH - sell_fee if trade else _OPENING_CASH, 0)
    assert [row[1:] for row in lots] == (
        [("OPENING", 10, 10, 0), ("EXECUTION", 2, 0, 0)] if trade else [("OPENING", 10, 10, 0)]
    )
    expected_reservations: list[tuple[int, int, int, int]] = []
    if trade:
        expected_reservations.append((_FILL_QUANTITY, _FILL_QUANTITY, 0, 0))
        if sell_fee:
            expected_reservations.append((_SURPLUS_CEILING, sell_fee, _SURPLUS_CEILING - sell_fee, 0))
        expected_reservations.append((_TRADE_NOTIONAL, _TRADE_NOTIONAL, 0, 0))
    assert [row[1:] for row in reservations] == expected_reservations

    amounts, count = balances.pop(("CASH", tuple(cash_identity)))
    assert amounts == [balance, reserved] and count >= 1
    for identity, origin, _, settled, reserved_quantity in lots:
        amounts, count = balances.pop(("LOT", tuple(identity)))
        assert amounts == [settled, reserved_quantity]
        assert count >= (2 if origin == "EXECUTION" else 1)
    for identity, initial, filled, released, remaining in reservations:
        amounts, count = balances.pop(("RESERVATION", tuple(identity)))
        assert amounts == [initial, filled, released, remaining] and count >= 2
    amounts, _ = balances.pop(("OBLIGATION", ()))
    assert amounts == [0] and not balances


def _capture_valuations_and_outcomes(conn: Connection, cuts: list[Row]) -> tuple[list[Row], list[Row]]:
    """参数为当前同截面 RR 事务和三臂 Q85，按 owner 边界写入或重放 Q54/Q55，数据库失败时传播。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    valuations = [held_value._capture(conn, cut) for cut in cuts]
    outcomes = [dict(conn.execute(held_outcome._CALL, cut).mappings().one()) for cut in cuts]
    conn.exec_driver_sql("RESET ROLE")
    return valuations, outcomes


def _assert_unavailable_sell_proof_rejected(conn: Connection, cut: Row) -> None:
    """在隔离保存点隐藏原 SELL 核验器，确认 Q54 拒绝写入且不留下估值。"""
    with pytest.raises(DBAPIError) as missing, conn.begin_nested():
        conn.exec_driver_sql("""
            ALTER FUNCTION dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles)
            RENAME TO _test_unavailable_sell_fill_t0_ledger
        """)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        held_value._capture(conn, cut)
    o44._assert_rejection(missing.value, "23514", "OUTCOME_HELD_VALUATION_LEDGER_INVALID")
    assert not conn.execute(held_value._Q54, cut).all()


def _assert_metric_rows(
    conn: Connection, keys: Row, cuts: list[Row], valuations: list[Row], outcomes: list[Row], *, sell_fee: int,
) -> None:
    """参数为 Q53/Q85/Q54/Q55 原始行，以独立纯核核对持仓、费用、收益和风险，不符时抛断言。"""
    arms: list[PortfolioMetricArmV1] = []
    for cut in cuts:
        arm_id, arm_code = cut["arm_id"], cut["arm_code"]
        assert isinstance(arm_id, UUID) and isinstance(arm_code, str)
        arms.append(PortfolioMetricArmV1(arm_id, ArmCode(arm_code)))
    assert [arm.arm_code.value for arm in arms] == list(_ARMS)
    opening_mark = _OPENING_QUANTITY * _MARK_PRICE
    for arm, cut, valuation, outcome in zip(arms, cuts, valuations, outcomes, strict=True):
        traded = arm.arm_code is ArmCode.Q0
        trade_fee = sell_fee if traded else 0
        final_cash = _OPENING_CASH - trade_fee
        held_value._assert_values(valuation, cut, final_cash, opening_mark)
        assert outcome["portfolio_snapshot_sha256"] == valuation["portfolio_snapshot_sha256"]
        assert valuation["ledger_cut_sha256"] == cut["ledger_cut_sha256"]
        assert all(outcome[key] == keys[key] for key in ledger._BOUNDARY)

        # 内点在 BUY FILL 与 O15 之间，未结算的两股只计一次；卖出后只剩原始十股。
        points = (
            PortfolioMetricValuedPointV1(0, _OPENING_CASH, opening_mark, 0, 0),
            PortfolioMetricValuedPointV1(
                1, _OPENING_CASH - _TRADE_NOTIONAL if traded else _OPENING_CASH,
                (_OPENING_QUANTITY + _FILL_QUANTITY) * _MARK_PRICE if traded else opening_mark, 0, 0,
            ),
            PortfolioMetricValuedPointV1(2, final_cash, opening_mark, 0, 0),
        )
        fills = tuple(PortfolioMetricFillContributionV1(i, _TRADE_NOTIONAL) for i in range(2)) if traded else ()
        fees = (PortfolioMetricFeeExpenseContributionV1(0, FeeDirection.DEBIT, trade_fee),) if trade_fee else ()
        cost, contributions = three._read_arm_cost(conn, keys, cut)
        expected = compute_portfolio_metrics_v1(
            PortfolioMetricInputsV1(arm, tuple(arms), points, fills, fees, contributions), limits=_METRIC_LIMITS,
        )
        assert (outcome["return_ppm"], outcome["drawdown_ppm"], outcome["turnover_ppm"], outcome["exposure_ppm"],
                outcome["fee_minor"], outcome["model_cost_minor"]) == (
            expected.return_ppm, expected.drawdown_ppm, expected.turnover_ppm, expected.exposure_ppm,
            expected.fee_minor, expected.model_cost_minor,
        )
        assert (expected.fee_minor, expected.model_cost_minor) == (trade_fee, 0)
        if traded:
            assert expected.turnover_ppm > 0
        if trade_fee:
            assert expected.return_ppm < 0 and expected.drawdown_ppm > 0
        else:
            assert expected.return_ppm == expected.drawdown_ppm == 0
        for key in (
            "source_cost_set_expected_invocation_count", "source_cost_set_invocation_population_manifest_root_sha256",
            "arm_cost_allocation_state", "arm_cost_entry_count", "effective_cost_basis", "billing_status",
        ):
            assert outcome[key] == cost[key]


@pytest.mark.parametrize(
    ("fixed_minor", "slippage_ppm", "sell_fee", "q0_tail", "q0_transaction_count"),
    ((0, 0, 0, (1, "FILL_POSITION"), 10), (2, 100_000, _SURPLUS_FEE, (4, "RELEASE"), 14)),
    ids=("zero-fee", "fee-surplus"),
)
def test_o33_seals_fixture_buy_o15_protected_sell_and_opening_controls(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    fixed_minor: int, slippage_ppm: int, sell_fee: int, q0_tail: tuple[int, str], q0_transaction_count: int,
) -> None:
    """原 SYSTEM 建立三臂 Q85，Q54/Q55 同事务提交，丢失确认后独立读回。"""
    admin, app = shadow_v6_candidate_pg
    fixture = seed_fresh_sell_fill_fixture(
        admin, app, monkeypatch, profile=sell._install(admin), fixed_minor=fixed_minor, slippage_ppm=slippage_ppm,
        install_after_buy=install_sell_fill_t0_protected, pre_admit=False, atomic_issue=True,
        return_window_seconds=protected_shared_cut_return_window_seconds,
    )
    result = execute_claimed_shadow_request(fixture.store, fixture.scope, fixture.claim)
    assert not result.replayed
    effects = loads(result.document.canonical_bytes)["effects"]
    assert [row["economic_commit_ordinal"] for row in effects] == [5, 6]
    assert fixture.expected_fee_minor == sell_fee
    assert complete_shadow_execution_job(fixture.store, fixture.scope, fixture.claim, result).result == result.document
    with admin.begin() as conn:
        portfolios = seed_protected_shared_cut_arms(conn, fixture.risk)
        population = freeze_protected_shared_cut_population(conn, buy=fixture.prior_obligation, sell=fixture.risk)
        assert population["materialized_unit_count"] == 2
    cost = seal_protected_shared_cut_cost(
        admin, app, buy=fixture.prior_obligation, sell=fixture.risk, monkeypatch=monkeypatch,
    )
    with admin.begin() as conn:
        final._install_final(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        held_value.install_held_valuation_fixture(conn)
        held_outcome.install_held_portfolio_outcome_fixture(conn)
        keys = _make_draft(conn, {key: fixture.risk[key] for key in three._EXPERIMENT}, population, cost)
        bind_protected_shared_cut_market(conn, keys, portfolios[0], monkeypatch)

    v6._assert_rejected(app, native._CUT, keys, "42501",
                        "permission denied for function seal_common_outcome_snapshot_v1")
    first_values: list[Row] = []
    first_outcomes: list[Row] = []
    with system.staged_system_engine(admin) as executor:
        login = executor.url.username
        assert login is not None and login.isidentifier()
        rr = admin.execution_options(isolation_level="REPEATABLE READ")
        real_commit = rr.dialect.do_commit
        first: list[Row] = []
        xid: int | None = None
        first_pid: int | None = None
        with rr.connect() as writer:
            first_backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """首次真实提交后向调用方报告确认丢失。"""
                real_commit(connection)
                if connection.driver_connection is first_backend:
                    raise OSError(native._ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=native._ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    # 仍由真实独立 SYSTEM 身份调用原公开入口，然后在同一物理事务核验 owner 写入。
                    writer.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    first.extend(native.conn_rows(writer, keys))
                    writer.exec_driver_sql("RESET SESSION AUTHORIZATION")
                    xid = writer.exec_driver_sql("SELECT pg_current_xact_id()::text::bigint").scalar_one()
                    assert [row["arm_code"] for row in first] == list(_ARMS)
                    assert {row["cut_transaction_snapshot_xid"] for row in first} == {xid}
                    _assert_unavailable_sell_proof_rejected(writer, first[0])
                    valuations, outcomes = _capture_valuations_and_outcomes(writer, first)
                    first_values.extend(valuations)
                    first_outcomes.extend(outcomes)
                    with admin.connect() as observer:
                        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
                        v6._tenant(observer, keys)
                        assert observer.execute(native._CUT_COUNT, keys).scalar_one() == 0
                        assert not observer.execute(held_value._Q54, keys).all()
                        assert not observer.execute(held_outcome._ROWS, keys).all()
            writer.invalidate()
        assert first and type(xid) is int and type(first_pid) is int

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        reader.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(reader, keys)
        state, version, ordered_root, sealed_at = reader.execute(native._HEAD, keys).one()
        assert (state, version) == ("CUT_SEALED", 1)
        assert reader.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
        stored = [loads(row) for row in reader.execute(_STORED, keys).scalars()]
        assert len(stored) == 3
        tails = (q0_tail, (1, "OPENING"), (1, "OPENING"))
        transaction_counts = (q0_transaction_count, 2, 2)
        for row, cut, portfolio, ordinal, tail, count in zip(
            stored, first, portfolios, _HEADS, tails, transaction_counts, strict=True,
        ):
            assert row["ledger_cut_sha256"] == cut["ledger_cut_sha256"]
            assert row["cut_transaction_snapshot_xid"] == xid
            assert cut["cut_observed_at"] == cut["created_at"] == sealed_at
            assert all(cut[key] == keys[key] for key in ledger._BOUNDARY)
            cut_sha = row.pop("ledger_cut_sha256")
            assert cut_sha == codec._domain_hash("DAYU_OUTCOME_ARM_LEDGER_CUT_V1", codec._canonical(row))
            _assert_portfolio_cut(reader, cut, portfolio, ordinal, tail, count)
            _assert_accounting(reader, cut, trade=ordinal == _HEADS[0], sell_fee=sell_fee)
        assert ordered_root == codec._domain_hash("DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1", codec._canonical([
            [str(row["arm_code"]), str(row["ledger_cut_sha256"])] for row in first
        ]))
        assert {row["arm_code"]: dict(row) for row in reader.execute(held_value._Q54, keys).mappings()} == {
            row["arm_code"]: row for row in first_values
        }
        assert [dict(row) for row in reader.execute(held_outcome._ROWS, keys).mappings()] == first_outcomes
        _assert_metric_rows(reader, keys, first, first_values, first_outcomes, sell_fee=sell_fee)

    with system.staged_system_engine(admin) as observer:
        with observer.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
            assert native.conn_rows(conn, keys) == first

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
        v6._tenant(reader, keys)
        assert reader.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != first_pid
        assert _capture_valuations_and_outcomes(reader, first) == (first_values, first_outcomes)
