"""在原 P1 隔离库持久化一臂合成截面和派生指标。"""

from dataclasses import asdict, replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from dayu.investment.domain.portfolio_performance import PortfolioMetricResultV1, compute_portfolio_metrics_v1
from tests.integration.investment.native_model_cost_set import empty_cost_set_rows, install_cost_set_guard, read_empty_cost_set
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger_cut
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_shadow_human_review_action as review
from tests.integration.investment.test_b0_o15_replay_runtime import (
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_b0_portfolio_genesis_foreign_keys import _IDENTITY
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_Row = dict[str, SqlScalar]
_TABLES = frozenset((
    "common_outcome_snapshots", "common_outcome_ledger_cuts", "shadow_portfolio_snapshots", "portfolio_outcomes",
    "cost_resolution_knowledge_commits", "model_cost_knowledge_cuts", "model_cost_sets",
))
_CUT = 3
_COST_KEY = ("horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "evaluation_version")
_TAIL_KEYS = (
    "last_transaction_economic_commit_ordinal", "last_transaction_economic_manifest_root_sha256",
    "last_transaction_economic_commit_sha256", "last_economic_transaction_ordinal", "ledger_transaction_id",
    "transaction_version", "transaction_fingerprint",
)


def _insert(conn: Connection, table: str, row: _Row) -> None:
    """参数为隔离连接及原生目标行。写入夹具行，数据库拒绝时传播异常。"""
    assert table in _TABLES
    columns = ", ".join(row)
    binds = ", ".join(f":{key}" for key in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{table} ({columns}) VALUES ({binds})"), row)


def _empty_cost_set(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
    """参数为实际实验键、截面时间和事务号。写入零调用的 Q86/Q88/Q70 父链，失败时传播异常。"""
    authority = {
        **experiment, "cost_knowledge_commit_ordinal": 0,
        "cost_knowledge_manifest_root_sha256": review._digest("empty-cost-root"),
        "cost_knowledge_commit_sha256": review._digest("empty-cost-commit"),
    }
    _insert(conn, "cost_resolution_knowledge_commits", {**authority, "created_at": stamp})
    allocation = dict(conn.execute(text("""
        SELECT horizon_id, cost_base_currency, cost_allocation_policy_version, cost_allocation_policy_sha256,
               cost_recipient_manifest_sha256, shared_pool_recipient_id, shared_pool_recipient_sha256
        FROM dayu_platform.quant_experiments WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id
    """), experiment).mappings().one())
    cut = {
        **authority, "horizon_id": allocation["horizon_id"], "evaluation_version": 1,
        "idempotency_request_id": uuid4(), "request_identity_sha256": review._digest("empty-cost-request"),
        "cost_set_id": uuid4(), "cost_set_version": 1, "cost_cutoff_at": stamp,
        "cost_knowledge_cut_id": uuid4(), "cost_knowledge_cut_version": 1,
        "cost_knowledge_cut_sha256": review._digest("empty-cost-cut"),
    }
    _insert(conn, "model_cost_knowledge_cuts", {
        **cut, "cut_observed_at": stamp, "created_at": stamp, "cut_transaction_snapshot_xid": xid,
    })
    cost_sha = review._digest("empty-cost-set")
    empty_root = codec._domain_hash("FIXTURE_M3_EMPTY_COST_POPULATION_V1", b"[]")
    _insert(conn, "model_cost_sets", {
        **cut, **allocation, "cost_set_sha256": cost_sha,
        "expected_invocation_count": 0, "invocation_population_manifest_root_sha256": empty_root,
        "expected_entry_count": 0, "total_effective_cost_minor": 0, "entry_manifest_root_sha256": empty_root,
        "state": "SEALED", "row_version": 1, "created_at": stamp, "sealed_at": stamp,
    })
    return {**{key: cut[key] for key in _COST_KEY}, "cost_set_sha256": cost_sha}


def _boundary(conn: Connection, scope: _Row, observed_at: datetime, xid: int, cut_hash: str) -> _Row:
    """参数为连接、原 O15 范围、截面时间与单臂夹具摘要。建立真实 Q53/Q70 父键，失败时传播异常。"""
    experiment = {key: scope[key] for key in _IDENTITY[:4]}
    population_root = review._digest("cut-metric-population")
    updated = conn.execute(text("""
        UPDATE dayu_platform.quant_experiments SET state='FROZEN', frozen_materialized_unit_count=1,
            frozen_materialized_unit_manifest_root_sha256=:root
        WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id AND experiment_version=:experiment_version
    """), {**experiment, "root": population_root})
    assert updated.rowcount == 1
    cut, native_cost = empty_cost_set_rows(conn, experiment, observed_at, xid)
    _insert(conn, "model_cost_knowledge_cuts", cut)
    with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
        _insert(conn, "model_cost_sets", {
            **native_cost, "invocation_population_manifest_root_sha256": review._digest("wrong-population-root"),
        })
        conn.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_model_cost_set_manifest_exact_q070_v1 IMMEDIATE")
    assert isinstance(rejected.value.orig, CheckViolation)
    assert rejected.value.orig.diag.message_primary == "COST_SET_MANIFEST_CONSTRAINT_VIOLATION"
    _insert(conn, "model_cost_sets", native_cost)
    cost = {key: native_cost[key] for key in (*_COST_KEY, "cost_set_sha256")}
    policy = dict(conn.execute(text("""
        SELECT q.policy_snapshot_id, q.policy_snapshot_version, q.policy_snapshot_sha256,
               q.threshold_policy_version, q.threshold_policy_sha256, q.return_method_version,
               q.return_window_seconds, q.return_anchor_kind, q.return_anchor_timezone,
               q.brief_policy_version, q.brief_policy_sha256, q.billing_limitation_mode
        FROM dayu_platform.quant_experiments AS e
        JOIN dayu_platform.quant_policy_snapshots AS q USING (
            tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256
        )
        WHERE e.tenant_id=:tenant_id AND e.experiment_id=:experiment_id AND e.experiment_version=:experiment_version
    """), experiment).mappings().one())
    window = policy["return_window_seconds"]
    assert isinstance(window, int)
    boundary = {
        **experiment,
        **cost,
        "outcome_snapshot_id": uuid4(), "outcome_snapshot_version": 1,
        "outcome_snapshot_sha256": review._digest("cut-metric-outcome"),
    }
    _insert(conn, "common_outcome_snapshots", {
        **boundary, **policy, "as_of_at": observed_at, "cutoff_at": observed_at,
        "return_observation_start_at": observed_at - timedelta(seconds=window),
        "return_observation_end_at": observed_at, "return_anchor_identity_sha256": review._digest("cut-metric-anchor"),
        "evaluation_policy_sha256": review._digest("cut-metric-policy"),
        "calendar_snapshot_sha256": review._digest("cut-metric-calendar"),
        "market_snapshot_sha256": review._digest("cut-metric-market"),
        "corporate_action_snapshot_sha256": review._digest("cut-metric-action"),
        "fx_snapshot_sha256": review._digest("cut-metric-fx"),
        "valuation_method": "fixture.single-arm", "cost_set_state": "SEALED", "snapshot_state": "CUT_SEALED",
        "expected_arm_cut_count": 3, "ledger_cut_manifest_root_sha256": cut_hash,
        "materialized_unit_count": 1, "materialized_unit_manifest_root_sha256": population_root,
        "expected_portfolio_snapshot_count": 3, "expected_portfolio_outcome_count": 3,
        "expected_unit_outcome_count": 3, "expected_forward_snapshot_count": 0, "expected_label_count": 0,
        "expected_pair_comparison_count": 3, "expected_calibration_metric_count": 0,
        "row_version": 1, "snapshot_bytes": b"fixture.single-arm.cut", "created_at": observed_at,
        "cut_sealed_at": observed_at,
    })
    return boundary


def _read_stored(conn: Connection, keys: _Row) -> tuple[SqlScalar, ...]:
    """参数为独立读连接和原生范围。连接存储的 Q53/Q85/Q54/Q55 读取真实结果，缺失时传播异常。"""
    return tuple(conn.execute(text("""
        SELECT q53.snapshot_state, cut.economic_commit_ordinal, cut.economic_commit_sha256,
               cut.ledger_transaction_id, cut.transaction_fingerprint, snapshot.cash_minor,
               snapshot.market_value_minor, snapshot.reserved_minor, outcome.return_ppm, outcome.drawdown_ppm,
               outcome.turnover_ppm, outcome.exposure_ppm, outcome.fee_minor, outcome.model_cost_minor,
               outcome.arm_cost_allocation_state
        FROM dayu_platform.common_outcome_snapshots AS q53
        JOIN dayu_platform.common_outcome_ledger_cuts AS cut USING (
            tenant_id, experiment_id, experiment_version, experiment_config_sha256, outcome_snapshot_id,
            outcome_snapshot_version, outcome_snapshot_sha256, horizon_id, cost_cutoff_at, cost_set_id,
            cost_set_version, cost_set_sha256, evaluation_version
        )
        JOIN dayu_platform.shadow_portfolio_snapshots AS snapshot USING (
            tenant_id, experiment_id, experiment_version, experiment_config_sha256, outcome_snapshot_id,
            outcome_snapshot_version, outcome_snapshot_sha256, horizon_id, cost_cutoff_at, cost_set_id,
            cost_set_version, cost_set_sha256, evaluation_version, arm_id, arm_code, portfolio_id, portfolio_version,
            portfolio_sha256, ledger_cut_sha256, economic_commit_ordinal, economic_manifest_root_sha256,
            economic_commit_sha256
        )
        JOIN dayu_platform.portfolio_outcomes AS outcome USING (
            tenant_id, experiment_id, experiment_version, experiment_config_sha256, outcome_snapshot_id,
            outcome_snapshot_version, outcome_snapshot_sha256, horizon_id, cost_cutoff_at, cost_set_id,
            cost_set_version, cost_set_sha256, evaluation_version, arm_id, arm_code, portfolio_id, portfolio_version,
            portfolio_sha256, portfolio_snapshot_sha256
        )
        WHERE q53.tenant_id=:tenant_id AND q53.outcome_snapshot_id=:outcome_snapshot_id
          AND cut.portfolio_id=:portfolio_id
    """), keys).one())


def test_cut_sealed_metric_rows_bind_original_o15_prefix(normal_settlement_pg: Engine) -> None:
    """参数为完整 P1 隔离库。持久化一臂截面并复核后续结算与 FK 拒绝，漂移时抛断言。"""
    engine = normal_settlement_pg
    scope = _seed_obligation(engine, full_history=True)
    metrics._seed_arms(engine, scope)
    with engine.begin() as conn:
        install_cost_set_guard(conn)
    with engine.begin() as conn:
        evidence = metrics._read_metric_evidence(conn, scope, _CUT)
        inputs = replace(evidence.inputs, cost_contributions=())
        result = compute_portfolio_metrics_v1(inputs, limits=metrics._LIMITS)
        assert result == PortfolioMetricResultV1(65822, 29535, 115611, 712589, 0, 0)
        tail = ledger_cut._tail(conn, scope, _CUT)
        assert tail[:3] == evidence.cut_authority and tail[-1] == "T1_CREATE"
        observed_at, xid = conn.exec_driver_sql(
            "SELECT pg_catalog.clock_timestamp(), pg_catalog.pg_current_xact_id()::text::bigint"
        ).one()
        assert isinstance(observed_at, datetime) and isinstance(xid, int)
        cut_hash = review._digest("cut-metric-single-arm")
        boundary = _boundary(conn, scope, observed_at, xid, cut_hash)
        keys = {**{key: scope[key] for key in _IDENTITY}, **boundary}
        cut = {
            **keys, **dict(zip(ledger_cut._ECONOMIC, evidence.cut_authority, strict=True)),
            **dict(zip(_TAIL_KEYS, tail[3:10], strict=True)), "last_ledger_transaction_sha256": tail[9],
            **{f"{name}_root_sha256": review._digest(f"cut-metric-{name}") for name in ("cash", "lot", "reservation", "ledger")},
            "cut_transaction_snapshot_xid": xid, "cut_observed_at": observed_at,
            "ledger_cut_sha256": cut_hash, "created_at": observed_at,
        }
        _insert(conn, "common_outcome_ledger_cuts", cut)
        point = inputs.valuation_points[-1]
        snapshot = {
            **keys, **{key: cut[key] for key in (*ledger_cut._ECONOMIC, "ledger_cut_sha256")},
            "cash_minor": point.cash_minor, "market_value_minor": point.market_value_minor,
            "reserved_minor": point.reserved_minor, "lots_sha256": cut["lot_root_sha256"],
            "algorithm_version": 1, "input_manifest_sha256": review._digest("cut-metric-input"),
            "portfolio_snapshot_sha256": review._digest("cut-metric-snapshot"), "created_at": observed_at,
        }
        with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
            _insert(conn, "shadow_portfolio_snapshots", {**snapshot, "ledger_cut_sha256": review._digest("foreign-cut")})
        assert isinstance(rejected.value.orig, ForeignKeyViolation)
        assert rejected.value.orig.diag.constraint_name == "fk_portfolio_snapshot_ledger_cut"
        _insert(conn, "shadow_portfolio_snapshots", snapshot)
        cost_root = conn.execute(text("""
            SELECT invocation_population_manifest_root_sha256 FROM dayu_platform.model_cost_sets
            WHERE tenant_id=:tenant_id AND cost_set_id=:cost_set_id AND state='SEALED'
              AND expected_invocation_count=0 AND expected_entry_count=0
        """), keys).scalar_one()
        outcome = {
            **keys, **asdict(result), "cost_set_state": "SEALED", "source_cost_set_expected_invocation_count": 0,
            "source_cost_set_invocation_population_manifest_root_sha256": cost_root, "algorithm_version": 1,
            "input_manifest_sha256": snapshot["input_manifest_sha256"],
            "portfolio_snapshot_sha256": snapshot["portfolio_snapshot_sha256"],
            "arm_cost_allocation_state": "ARM_EMPTY_NO_APPLICABLE_INVOCATIONS", "arm_cost_entry_count": 0,
            "arm_cost_entry_manifest_root_sha256": codec._domain_hash("FIXTURE_M3_EMPTY_ARM_COST_V1", b"[]"),
            "outcome_sha256": review._digest("cut-metric-result"), "created_at": observed_at,
        }
        with pytest.raises(IntegrityError) as rejected_cost, conn.begin_nested():
            _insert(conn, "portfolio_outcomes", {
                **outcome, "source_cost_set_invocation_population_manifest_root_sha256": review._digest("foreign-cost"),
            })
        assert isinstance(rejected_cost.value.orig, ForeignKeyViolation)
        assert rejected_cost.value.orig.diag.constraint_name == "fk_portfolio_outcome_cost_population"
        _insert(conn, "portfolio_outcomes", outcome)

    with engine.begin() as independent:
        stored = _read_stored(independent, keys)
        stored_cost = read_empty_cost_set(independent, keys)
        assert stored_cost[0] == keys["cost_set_id"] and stored_cost[-1] == keys["cost_set_sha256"]
        assert stored == (
            "CUT_SEALED", _CUT, evidence.cut_authority[2], tail[7], tail[9], 726, 1800, 0,
            65822, 29535, 115611, 712589, 0, 0, "ARM_EMPTY_NO_APPLICABLE_INVOCATIONS",
        )
    with engine.begin() as settlement:
        _settle(settlement, scope)
    with engine.begin() as independent:
        assert _read_stored(independent, keys) == stored
        assert read_empty_cost_set(independent, keys) == stored_cost
        later = ledger_cut._tail(independent, scope, 4)
        assert later[3] == 4 and later[-1] == "T1_RELEASE"
        with pytest.raises(IntegrityError) as rejected_tail, independent.begin_nested():
            independent.execute(text("""
                UPDATE dayu_platform.common_outcome_ledger_cuts SET last_transaction_economic_commit_ordinal=:later
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), {**keys, "later": later[3]})
        assert isinstance(rejected_tail.value.orig, CheckViolation)
        assert rejected_tail.value.orig.diag.constraint_name == "ck_ledger_cut_last_transaction_shape"
        assert _read_stored(independent, keys) == stored
