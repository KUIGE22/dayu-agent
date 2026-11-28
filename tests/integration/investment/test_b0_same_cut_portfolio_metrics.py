"""用原生经济截面和显式合成估值、成本输入调用已验收的组合指标核。"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.model_cost_allocation import ModelCostRecipientV1, allocate_model_cost_v1
from dayu.investment.domain.portfolio_performance import (
    ArmCode,
    FeeDirection,
    PortfolioMetricArmCostContributionV1,
    PortfolioMetricArmV1,
    PortfolioMetricCostContributionV1,
    PortfolioMetricFeeExpenseContributionV1,
    PortfolioMetricFillContributionV1,
    PortfolioMetricInputsV1,
    PortfolioMetricLimitsV1,
    PortfolioMetricResultV1,
    PortfolioMetricSharedCostContributionV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment.test_b0_o15_replay_runtime import (
    _assert_committed_settlement,
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_b0_portfolio_genesis_foreign_keys import _IDENTITY
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_EXPERIMENT = _IDENTITY[:4]
_ECONOMIC = ("economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256")
_AUTHORITY = ("authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256")
_TX = ("ledger_transaction_id", "transaction_version", "transaction_fingerprint")
_EFFECT = ("execution_effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256")
_VALUATION = ("valuation_snapshot_id", "valuation_snapshot_version", "valuation_snapshot_sha256")
_ARM_CODES = (ArmCode.Q0, ArmCode.A1, ArmCode.A2)
_CURRENCY = "USD"
_LIMITS = PortfolioMetricLimitsV1(4, 1, 4, 3)
_MARKS = (137, 130, 150, 150)

_CUT_SCOPE = " AND ".join(f"cut.{column}=:{column}" for column in _IDENTITY)
_EXPERIMENT_SCOPE = " AND ".join(f"{column}=:{column}" for column in _EXPERIMENT)
_CUT = f"""
WITH cut AS (
    SELECT {', '.join((*_IDENTITY, *_AUTHORITY))}
    FROM dayu_platform.shadow_projection_receipts AS cut
    WHERE {_CUT_SCOPE} AND cut.subject_kind='ECONOMIC_COMMIT' AND cut.authority_commit_ordinal=:cut
)
"""
_AUTHORITY_AT_CUT = text(f"""
{_CUT}
SELECT {', '.join(_AUTHORITY)} FROM cut
""")


def _same_authority(source: str) -> str:
    """返回固定 SQL 别名 source 的完整 Q74 父键等式。"""
    return " AND ".join(
        f"a.{parent}={source}.{child}" for parent, child in zip(_AUTHORITY, _ECONOMIC, strict=True)
    )


_LEDGER = text(f"""
{_CUT}
SELECT tx.economic_commit_ordinal, tx.economic_transaction_ordinal, tx.transaction_kind,
       tx.transaction_amount_minor, tx.currency, p.posting_ordinal, p.account_kind,
       p.system_account_code, p.debit, p.credit, p.currency
FROM cut
JOIN dayu_platform.shadow_ledger_transactions AS tx USING ({', '.join(_IDENTITY)})
JOIN dayu_platform.shadow_projection_receipts AS a USING ({', '.join(_IDENTITY)})
JOIN dayu_platform.shadow_ledger_postings AS p USING ({', '.join((*_IDENTITY, *_TX))})
WHERE tx.economic_commit_ordinal <= cut.authority_commit_ordinal
  AND a.subject_kind='ECONOMIC_COMMIT' AND {_same_authority('tx')}
ORDER BY tx.economic_commit_ordinal, tx.economic_transaction_ordinal, p.posting_ordinal
""")
_FILLS = text(f"""
{_CUT}
SELECT e.economic_commit_ordinal, f.fill_id, f.fill_side, f.quantity, f.notional_minor,
       e.expected_fee_accrual_count, fee.fee_ordinal, fee.incremental_fee_minor,
       fee.fee_accrual_transaction_id
FROM cut
JOIN dayu_platform.execution_effect_bundles AS e USING ({', '.join(_IDENTITY)})
JOIN dayu_platform.shadow_projection_receipts AS a USING ({', '.join(_IDENTITY)})
JOIN dayu_platform.shadow_fills AS f USING ({', '.join((*_IDENTITY, *_EFFECT))})
LEFT JOIN dayu_platform.shadow_fee_accruals AS fee USING (
    {', '.join((*_IDENTITY, *_EFFECT, 'fill_id', 'fill_ordinal', 'fill_sha256'))}
)
WHERE e.economic_commit_ordinal <= cut.authority_commit_ordinal
  AND a.subject_kind='ECONOMIC_COMMIT' AND {_same_authority('e')}
ORDER BY e.economic_commit_ordinal, f.fill_ordinal, fee.fee_ordinal
""")
_OPENING_LOT = text(f"""
SELECT l.quantity, l.currency, l.security_id
FROM dayu_platform.shadow_position_lots AS l
WHERE {' AND '.join(f'l.{column}=:{column}' for column in _IDENTITY)}
  AND l.creation_origin='OPENING'
""")
_VALUATION_SOURCE = text(f"""
SELECT {', '.join(f'v.{column}' for column in _VALUATION)}, v.currency, v.values_bytes
FROM dayu_platform.quant_experiment_units AS u
JOIN dayu_platform.quant_valuation_snapshots AS v USING (tenant_id, {', '.join(_VALUATION)})
WHERE {' AND '.join(f'u.{column}=:{column}' for column in phase._UNIT_KEY)}
  AND v.state='SEALED'
""")
_ARMS = text(f"""
SELECT arm_id, arm_code FROM dayu_platform.quant_experiment_arms
WHERE {_EXPERIMENT_SCOPE} ORDER BY array_position(ARRAY['Q0','A1','A2']::text[], arm_code::text)
""")
_COST_MANIFEST = text(f"""
WITH recipients AS (
    SELECT 'ARM' AS kind, arm_id AS recipient_id, arm_code::text,
           cost_recipient_sha256 AS recipient_sha256, cost_allocation_weight_ppm AS weight_ppm
    FROM dayu_platform.quant_experiment_arms WHERE {_EXPERIMENT_SCOPE}
    UNION ALL
    SELECT 'SHARED_POOL', shared_pool_recipient_id, NULL, shared_pool_recipient_sha256, shared_pool_weight_ppm
    FROM dayu_platform.quant_experiments WHERE {_EXPERIMENT_SCOPE}
), manifest AS (
    SELECT *, pg_catalog.convert_to(pg_catalog.jsonb_build_array(kind, arm_code, recipient_id,
                                     recipient_sha256)::text, 'UTF8') AS identity_bytes
    FROM recipients
), quotients AS (
    SELECT identity_bytes, row_number() OVER (ORDER BY identity_bytes) AS position,
           pg_catalog.div(CAST(:charge AS numeric) * weight_ppm, 1000000) AS quotient
    FROM manifest WHERE weight_ppm > 0
), expected AS (
    SELECT identity_bytes, quotient + CASE WHEN position <= CAST(:charge AS numeric) - sum(quotient) OVER ()
                                           THEN 1 ELSE 0 END AS amount
    FROM quotients
)
SELECT m.identity_bytes, m.weight_ppm, m.kind, m.recipient_id, m.arm_code, e.amount
FROM manifest m LEFT JOIN expected e USING (identity_bytes) ORDER BY m.identity_bytes DESC
""")


@dataclass(frozen=True, slots=True)
class _MetricEvidence:
    """返回值保留经济截面、估值来源和实算核输入。"""

    cut_authority: tuple[int, str, str]
    ledger_kinds: tuple[str, ...]
    valuation_id: UUID
    valuation_sha256: str
    inputs: PortfolioMetricInputsV1
    result: PortfolioMetricResultV1


def _minor(value: Decimal) -> int:
    """按本夹具的同币整数最小单位收窄。小数或类型偏差时抛断言。"""
    assert isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value()
    return int(value)


def _seed_arms(engine: Engine, scope: dict[str, SqlScalar]) -> None:
    """保留已有 Q0，补同实验的 A1/A2 合成臂。数据库拒绝时传播异常。"""
    experiment = {column: scope[column] for column in _EXPERIMENT}
    with engine.begin() as conn:
        for arm_code in (ArmCode.A1, ArmCode.A2):
            phase._insert(conn, phase._ARMS, {
                **phase._arm(experiment), "arm_id": uuid4(), "arm_code": arm_code.value,
                "cost_allocation_weight_ppm": 0,
                "cost_recipient_sha256": phase._named_digest(f"metric-fixture-{arm_code.value}"),
            })


def _seed_cost_weights(engine: Engine, scope: dict[str, SqlScalar]) -> None:
    """在隔离夹具设置 Q10/Q11 权重以验证非零模型费用归集。"""
    with engine.begin() as conn:
        assert conn.execute(text(f"""
            UPDATE dayu_platform.quant_experiments
            SET shared_pool_weight_ppm=580000, positive_cost_weight_recipient_count=3 WHERE {_EXPERIMENT_SCOPE}
        """), scope).rowcount == 1
        assert conn.execute(text(f"""
            UPDATE dayu_platform.quant_experiment_arms
            SET cost_allocation_weight_ppm=CASE arm_code WHEN 'Q0' THEN 130001 WHEN 'A1' THEN 289999 ELSE 0 END
            WHERE {_EXPERIMENT_SCOPE}
        """), scope).rowcount == 3


def _read_cost_contributions(
    conn: Connection, scope: dict[str, SqlScalar], charge: int,
) -> tuple[PortfolioMetricCostContributionV1, ...]:
    """回读实际清单权重并用独立 PostgreSQL 算术核对分摊。身份序列化由夹具提供。"""
    rows = conn.execute(_COST_MANIFEST, {**scope, "charge": charge}).all()
    allocations = allocate_model_cost_v1(charge, tuple(
        ModelCostRecipientV1(identity, weight) for identity, weight, *_ in rows
    ))
    assert sum(allocation.allocated_minor for allocation in allocations) == charge
    assert len(allocations) == sum(amount is not None for *_, amount in rows)
    by_identity = {identity: (kind, recipient_id, arm_code, amount)
                   for identity, _, kind, recipient_id, arm_code, amount in rows}
    contributions: list[PortfolioMetricCostContributionV1] = []
    for ordinal, allocation in enumerate(allocations):
        kind, recipient_id, arm_code, amount = by_identity[allocation.recipient.identity_bytes]
        assert isinstance(amount, Decimal) and _minor(amount) == allocation.allocated_minor
        if kind == "ARM":
            assert isinstance(recipient_id, UUID) and arm_code in ("Q0", "A1", "A2")
            contributions.append(PortfolioMetricArmCostContributionV1(
                "ARM", ordinal, recipient_id, ArmCode(arm_code), allocation.allocated_minor,
            ))
        else:
            assert kind == "SHARED_POOL" and arm_code is None
            contributions.append(PortfolioMetricSharedCostContributionV1(
                "SHARED_POOL", ordinal, allocation.allocated_minor,
            ))
    return tuple(contributions)


def _read_metric_evidence(
    conn: Connection, scope: dict[str, SqlScalar], cut: int,
    cost_contributions: tuple[PortfolioMetricCostContributionV1, ...] = (),
    *, marks: tuple[int, ...] | None = None,
) -> _MetricEvidence:
    """从同一读事务映射合成 BUY 账本到纯核，缺失或形状漂移时抛断言。"""
    params = {**scope, "cut": cut}
    ordinal, root, digest = conn.execute(_AUTHORITY_AT_CUT, params).one()
    assert type(ordinal) is int and ordinal == cut
    assert type(root) is str and len(root) == 64 and type(digest) is str and len(digest) == 64
    valuation_id, _, valuation_sha, currency, values_bytes = conn.execute(_VALUATION_SOURCE, params).one()
    opening_quantity, lot_currency, security = conn.execute(_OPENING_LOT, params).one()
    assert currency == lot_currency == _CURRENCY and security == scope["security_id"]
    assert isinstance(valuation_id, UUID) and type(valuation_sha) is str and type(values_bytes) is bytes
    assert values_bytes == phase.snapshots._MANIFEST_BYTES  # 原 Q06 字节是合成占位，市场标记另显式给出。

    arms = tuple(PortfolioMetricArmV1(arm_id, ArmCode(arm_code)) for arm_id, arm_code in conn.execute(_ARMS, params))
    assert tuple(arm.arm_code for arm in arms) == _ARM_CODES
    selected, = (arm for arm in arms if arm.arm_id == scope["arm_id"])
    assert selected.arm_code.value == scope["arm_code"]

    qty_by_commit: dict[int, int] = {}
    fills: list[PortfolioMetricFillContributionV1] = []
    for commit, _, side, quantity, notional, expected_fees, fee_ordinal, incremental, accrual in conn.execute(
        _FILLS, params,
    ):
        assert side == "BUY" and (expected_fees, fee_ordinal, incremental, accrual) == (1, 0, 0, None)
        qty_by_commit[commit] = qty_by_commit.get(commit, 0) + _minor(quantity)
        fills.append(PortfolioMetricFillContributionV1(len(fills), _minor(notional)))

    posting_by_commit: dict[int, list[tuple[str, str | None, int]]] = {}
    postings_by_transaction: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    kinds: list[str] = []
    gross_from_ledger = 0
    for commit, transaction, kind, amount, tx_currency, leg, account, system, debit, credit, post_currency in conn.execute(
        _LEDGER, params,
    ):
        assert tx_currency == post_currency == currency
        debit_minor, credit_minor = _minor(debit), _minor(credit)
        posting_by_commit.setdefault(commit, []).append((account, system, debit_minor - credit_minor))
        postings_by_transaction.setdefault((commit, transaction), []).append((leg, debit_minor, credit_minor))
        if leg == 0:
            kinds.append(kind)
            if kind == "FILL_CASH":
                gross_from_ledger += _minor(amount)
    for postings in postings_by_transaction.values():
        assert tuple(leg for leg, _, _ in postings) == (0, 1)
        assert sum(debit for _, debit, _ in postings) == sum(credit for _, _, credit in postings)
    assert gross_from_ledger == sum(fill.notional_minor for fill in fills)
    assert tuple(sorted(posting_by_commit)) == tuple(range(1, cut + 1))

    available = reserved = payable = 0
    quantity = _minor(opening_quantity)
    valuations: list[PortfolioMetricValuedPointV1] = []
    fees: list[PortfolioMetricFeeExpenseContributionV1] = []
    marks = _MARKS[:cut] if marks is None else marks
    assert len(marks) >= cut
    for commit, mark in enumerate(marks, 1):
        for account, system, movement in posting_by_commit.get(commit, ()):
            if account == "CASH_AVAILABLE":
                available += movement
            elif account == "CASH_RESERVED":
                reserved += movement
            elif system == "FEE_PAYABLE":
                payable -= movement
            elif system == "FEE_EXPENSE":
                fees.append(PortfolioMetricFeeExpenseContributionV1(
                    len(fees), FeeDirection.DEBIT if movement > 0 else FeeDirection.CREDIT, abs(movement),
                ))
        quantity += qty_by_commit.get(commit, 0)
        valuations.append(PortfolioMetricValuedPointV1(
            len(valuations), available + reserved, quantity * mark, reserved, payable,
        ))
    assert fees == []  # 本原 O15 夹具明确只有真实 Q47 零增量和零费用分录。
    inputs = PortfolioMetricInputsV1(selected, arms, tuple(valuations), tuple(fills), tuple(fees), cost_contributions)
    return _MetricEvidence(
        (ordinal, root, digest), tuple(kinds), valuation_id, valuation_sha, inputs,
        compute_portfolio_metrics_v1(inputs, limits=_LIMITS),
    )


def test_same_cut_metrics_from_original_o15_history(normal_settlement_pg: Engine) -> None:
    """验证合成估值和成本随原账本截面归集，后续结算不改原截面。"""
    engine = normal_settlement_pg
    scope = _seed_obligation(engine, full_history=True)
    _seed_arms(engine, scope)
    _seed_cost_weights(engine, scope)
    reader = engine.execution_options(isolation_level="REPEATABLE READ")
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        costs = _read_cost_contributions(conn, scope, 100)
        assert tuple(cost.allocated_minor for cost in costs) == (29, 13, 58)
        assert tuple(cost.allocated_minor for cost in _read_cost_contributions(conn, scope, 60)) == (18, 8, 34)
        assert tuple(cost.allocated_minor for cost in _read_cost_contributions(conn, scope, 1)) == (1, 0, 0)
        assert tuple(cost.allocated_minor for cost in _read_cost_contributions(conn, scope, 0)) == (0, 0, 0)
        _read_cost_contributions(conn, scope, 10**38 - 1)
        before_fill = _read_metric_evidence(conn, scope, 2, costs)
        at_fill = _read_metric_evidence(conn, scope, 3, costs)

    assert before_fill.cut_authority != at_fill.cut_authority
    assert before_fill.ledger_kinds == ("OPENING", "RESERVE")
    assert before_fill.inputs.fills == () and before_fill.inputs.valuation_points[-1].reserved_minor == 274
    assert before_fill.result == PortfolioMetricResultV1(-29535, 29535, 0, 565217, 0, 13)
    assert at_fill.ledger_kinds == ("OPENING", "RESERVE", "FILL_CASH", "FILL_POSITION", "T1_CREATE")
    assert at_fill.inputs.valuation_points == (
        PortfolioMetricValuedPointV1(0, 1000, 1370, 0, 0),
        PortfolioMetricValuedPointV1(1, 1000, 1300, 274, 0),
        PortfolioMetricValuedPointV1(2, 726, 1800, 0, 0),
    )
    assert at_fill.inputs.fills == (PortfolioMetricFillContributionV1(0, 274),)
    assert at_fill.result == PortfolioMetricResultV1(65822, 29535, 115611, 712589, 0, 13)

    with engine.begin() as conn:
        _settle(conn, scope)
    with engine.begin() as conn:
        _assert_committed_settlement(conn, scope)
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert _read_metric_evidence(conn, scope, 3, _read_cost_contributions(conn, scope, 100)) == at_fill
        later = _read_metric_evidence(conn, scope, 4, _read_cost_contributions(conn, scope, 100))
        assert later.ledger_kinds == (*at_fill.ledger_kinds, "T1_RELEASE")
        assert later.result == at_fill.result
        assert later.inputs.valuation_points[-1] == PortfolioMetricValuedPointV1(3, 726, 1800, 0, 0)
