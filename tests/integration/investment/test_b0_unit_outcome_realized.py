"""通过公开 BUY、原 O15 和原生 O28/O42 验证单单位 Q56 指标及重放。"""

from datetime import datetime
from decimal import Decimal
from functools import partial
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_common_outcome_mark_grid as mark_grid
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided
from tests.integration.investment import test_b0_no_effect_observation as peer_observation
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.settled_observation_fixture import observe_settled_checkpoint
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/unit-outcome-realized.sql"
_PIN = "487d1956e10fa428f7271c8696015082bc3367e630bf98a3e38af2d96309bfff"
_OWNER = "generate_realized_unit_outcome_v1"
_CALL = text(f"""
    SELECT pg_catalog.to_jsonb(o)
    FROM dayu_platform.{_OWNER}({forward._CALL_ARGS},CAST(:arm_code AS text)) o
""")
_APPROVE = text("""
    INSERT INTO dayu_platform.staged_unit_realized_metric_approvals_v1 (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,
        policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,policy_bytes_sha256,evaluation_policy_sha256,
        method_bytes,review_id,review_sha256
    )
    SELECT s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,
           s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256,
           CASE WHEN :policy_drift THEN repeat('f',64) ELSE encode(sha256(p.policy_bytes),'hex') END,
           s.evaluation_policy_sha256,:method_bytes,:review_id,:review_sha256
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.quant_policy_snapshots p USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
    RETURNING approved_at
""")
_METHOD = codec._canonical({
    "schema": "investment.unit-realized-metric/v1",
    "method": "UNIT_BUY_MARK_TO_COST_PPM_V1",
    "trade_formula": "trunc((terminal_mark_minor * fill_quantity - fill_notional_minor) * 1000000 / fill_notional_minor)",
    "no_trade_value_ppm": 0,
    "trade_source": "SINGLE_FULL_ZERO_FEE_BUY_SETTLED",
    "no_trade_source": "NATIVE_REJECT_ZERO_EFFECT",
    "terminal_mark_source": "APPROVED_SAME_CUT_OFFICIAL_CLOSE_BASE_CURRENCY",
})
_REVIEW = UUID("52282800-0000-4000-8000-000000000056")
_REVIEW_SHA = sha256(b"synthetic trusted unit metric review").hexdigest()
_CLOSE_MINOR = 123
_EXPECTED_PPM = -102189
_ACK = "synthetic O36 realized outcome commit acknowledgement loss"
_Row = three._Row


def install_unit_realized_outcome_fixture(conn: Connection) -> None:
    """在已安装 Q53、O42、O39 VETO 证明及标记网格的连接安装 O36；哈希或 SQL 错误向上传递。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _rows(conn: Connection, keys: _Row) -> list[dict[str, JsonValue]]:
    """为相同单位和截点生成或重放三臂 Q56；数据库错误向上传递。"""
    conn.exec_driver_sql("SET LOCAL TimeZone='UTC'")
    return [conn.execute(_CALL, {**keys, "arm_code": arm}).scalar_one() for arm in ("Q0", "A1", "A2")]


def _assert_scope(conn: Connection, keys: _Row) -> None:
    """核对独立事务查见的经济、Q76 和 Q56 行数；不符时抛断言。"""
    assert conn.execute(text("""
        SELECT
          (SELECT count(*) FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant_id AND unit_id=:unit_id),
          (SELECT count(*) FROM dayu_platform.unit_arm_checkpoint_observation_receipts
           WHERE tenant_id=:tenant_id AND unit_id=:unit_id),
          (SELECT count(*) FROM dayu_platform.unit_outcomes
           WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id),
          (SELECT count(*) FROM dayu_platform.common_forward_return_snapshots
           WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id)
    """), keys).one() == (5, 3, 3, 0)


def test_o36_realized_units_use_exact_buy_settlement_and_native_veto_after_lost_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """提交后丢弃 Q56 ACK，独立会话复核负收益、两臂零值、原始父链和输入漂移。"""
    admin, app = shadow_v6_candidate_pg
    unit, claim, assessment, sources = peer.prepare_peer_no_effect(admin, app, monkeypatch)
    execution._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        final._install_final(conn)
        mark_grid.install_outcome_mark_grid_fixture(conn)
        pairs.install_pair_delta_fixture(conn)
        effect.install_peer_no_effect_fixture(conn)
        conn.exec_driver_sql(
            codec._pinned(peer_observation._SOURCE, peer_observation._SHA).decode(),
            execution_options=archive._NO_PARAMETERS,
        )
        avoided.install_outcome_reject_avoided_loss_fixture(conn)
        install_unit_realized_outcome_fixture(conn)
        checkpoints = [effect.commit_peer_no_effect(conn, source.proposal)["checkpoint"] for source in sources]
    security = unit["security_id"]
    assert isinstance(security, UUID)
    admin_rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with admin_rr.begin() as conn:
        boundary, end, _ = ingress.make_draft_in_transaction(
            conn, unit, cost_at_cut=partial(held._seal_cost, assessment.resolution), forward_count=0,
        )
        keys = {**boundary, **terminal._fields(unit, terminal._UNIT), "tenant": unit["tenant_id"]}
        mark_grid.bind_daily_mark_grid_fixture(conn, keys, marks=((security, end, _CLOSE_MINOR),))
        params = {**keys, "method_bytes": _METHOD, "policy_drift": False, "review_id": _REVIEW, "review_sha256": _REVIEW_SHA}
        for changes in ({"method_bytes": b"{}"}, {"policy_drift": True}):
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                conn.execute(_APPROVE, {**params, **changes}).one()
            coverage._assert_error(invalid.value, ("23514", "UNIT_REALIZED_METRIC_APPROVAL_INVALID"))
        approved_at = conn.execute(_APPROVE, params).scalar_one()
        assert isinstance(approved_at, datetime) and approved_at >= end

    with admin_rr.begin() as conn:
        v6._tenant(conn, keys)
        cuts = ingress.owner_cut_rows(conn, keys)
        assert [row["economic_commit_ordinal"] for row in cuts] == [4, 2, 2]
        checkpoint = terminal._lock_settled_checkpoint(conn, unit, cuts[0])
        observations = [observe_settled_checkpoint(conn, cuts[0], checkpoint)]
        for cut, peer_checkpoint in zip(cuts[1:], checkpoints, strict=True):
            assert isinstance(peer_checkpoint, dict)
            observations.append(peer_observation._observe(conn, cut, peer_checkpoint))
        late_approval = {**params, "review_id": UUID("52282800-0000-4000-8000-000000000057")}
        with pytest.raises(DBAPIError) as late, conn.begin_nested():
            conn.execute(_APPROVE, late_approval).one()
        coverage._assert_error(late.value, ("23514", "UNIT_REALIZED_METRIC_APPROVAL_REQUIRES_DRAFT"))
    v6._assert_rejected(app, _CALL, {**keys, "arm_code": "Q0"}, "42501", f"permission denied for function {_OWNER}")

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        first: list[dict[str, JsonValue]] = []
        original_commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                """提交当前测试事务；仅在目标后端真实 COMMIT 后抛弃确认。"""
                original_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first.extend(_rows(writer, keys))
            writer.invalidate()

        assert [(row["itt_state"], row["realized_metric_ppm"], row["missing_reason"]) for row in first] == [
            ("ELIGIBLE_TRADE", _EXPECTED_PPM, None),
            ("ELIGIBLE_NO_TRADE", 0, None),
            ("ELIGIBLE_NO_TRADE", 0, None),
        ]
        assert all(isinstance(row["created_at"], str) and row["created_at"].endswith("+00:00") for row in first)
        for outcome, observation in zip(first, observations, strict=True):
            assert outcome["eligible_observation_receipt_sha256"] == observation["observation_receipt_sha256"]
            wire = {k: v for k, v in outcome.items() if k != "outcome_sha256"}
            assert outcome["outcome_sha256"] == codec._domain_hash(
                "DAYU_UNIT_REALIZED_OUTCOME_ROW_V1", codec._canonical(wire),
            )
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.connection.driver_connection is not backend
            assert _rows(conn, keys) == first
            actual = conn.execute(pairs._ENTRY, keys).mappings()
            assert {(row["left_arm_code"], row["right_arm_code"], row["delta_value"]) for row in actual} == {
                ("Q0", "A1", Decimal(102189)),
                ("Q0", "A2", Decimal(102189)),
                ("A1", "A2", Decimal(0)),
            }

        login = rr.url.username
        assert login is not None and login.isidentifier()
        with admin_rr.begin() as conn:
            v6._tenant(conn, keys)
            _assert_scope(conn, keys)
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(text("""
                    DELETE FROM dayu_platform.staged_unit_realized_metric_approvals_v1
                    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
                """), keys)
            coverage._assert_error(immutable.value, ("55000", "SHADOW_REQUEST_IMMUTABLE"))
            trial = conn.begin_nested()
            try:
                assert conn.execute(text("""
                    UPDATE dayu_platform.treatment_lines SET created_at=created_at+interval '1 microsecond'
                    WHERE tenant_id=:tenant_id AND unit_id=:unit_id AND arm_code='A1'
                """), keys).rowcount == 1
                with pytest.raises(DBAPIError) as altered, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_CALL, {**keys, "arm_code": "A1"}).one()
                coverage._assert_error(altered.value, ("23514", "ASSESSMENT_REJECT_VETO_LINEAGE_UNAVAILABLE"))
            finally:
                trial.rollback()
            _assert_scope(conn, keys)
