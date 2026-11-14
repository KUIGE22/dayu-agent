"""用共同估值网格、原生 Q67 和 PRIMARY 评估验证 O37 正确性。"""

from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_forward_missing as missing
from tests.integration.investment import test_b0_common_forward_present as positive
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ACK = "synthetic same-cut forward, label and confidence ACK loss"
_Row = three._Row


def test_positive_forward_returns_feed_native_correctness_and_weighted_error(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为隔离引擎和注入器。验证原生正向收益、真实 REJECT 标签及校准，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    public_cut._install_lanes(admin)
    unit, claim = public_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    assessment = peer.seed_retained_peer_reject(admin, app, unit, unit)
    public_cut._settle_buy(admin, app, unit, claim)
    tenant, security = unit["tenant_id"], unit["security_id"]
    assert isinstance(tenant, UUID) and isinstance(security, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        final._install_final(conn)
        final._install_label(conn)
        final._install_coverage(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        positive.install_common_forward_present_fixture(conn)
        confidence.install_outcome_confidence_fixture(conn)
        empirical.install_outcome_empirical_fixture(conn)
        policy = confidence.prepare_confidence_policy_fixture(conn, unit)
        confidence.approve_confidence_fixture(conn, policy)
        empirical.approve_empirical_intervals_fixture(conn, policy)

    def cost_at_cut(conn: Connection, keys: _Row, stamp: datetime, xid: int) -> _Row:
        """参数为截点键及时间，返回原生成本身份。父链错误向上传递。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == keys
        retained = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return terminal._fields(retained, (*single._COST_KEY, "cost_set_sha256"))

    with admin.begin() as conn:
        boundary, end, _ = ingress.make_draft_in_transaction(conn, unit, cost_at_cut=cost_at_cut, forward_count=1)
        keys = {**boundary, **terminal._fields(unit, terminal._UNIT), "tenant": tenant}
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots
            SET expected_label_count=1,expected_calibration_metric_count=11
            WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
                =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version) AND snapshot_state='DRAFT'
        """), keys).rowcount == 1
        start = conn.execute(missing._COMMON, keys).mappings().one()["return_observation_start_at"]
        assert isinstance(start, datetime)
        benchmark = positive.seed_forward_benchmark_fixture(conn, tenant)
        positive.bind_common_forward_present_fixture(
            conn, keys, marks=((security, start, 137), (security, end, 154), (benchmark, start, 103), (benchmark, end, 100)),
            benchmark=benchmark,
        )
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        assert len(ingress.owner_cut_rows(conn, keys)) == 3

    v6._assert_rejected(app, missing._CALL, keys, "42501", "permission denied for function seal_common_forward_return_snapshot_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        missing._reject(executor, keys, "25001", "COMMON_FORWARD_PRESENT_REQUIRES_STABLE_SNAPSHOT")
        forward: _Row = {}
        label: _Row = {}
        metrics: list[dict[str, JsonValue]] = []
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """实际提交三个原生写入之后模拟客户端丢失确认。"""
                real_commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    forward.update(writer.execute(missing._CALL, keys).mappings().one())
                    assert forward["missing_reason"] is None
                    label.update(writer.execute(final._LABEL, keys).mappings().one())
                    metrics.extend(writer.execute(confidence._CALL, keys).scalars().all())
            writer.invalidate()
        assert label["forward_snapshot_sha256"] == forward["forward_snapshot_sha256"]
        output_at, parent_at = label["created_at"], forward["sealed_at"]
        assert isinstance(output_at, datetime) and isinstance(parent_at, datetime) and output_at >= parent_at
        assert (label["assessment_sha256"], label["assessment_decision"], label["label"], label["missing_reason"]) == (
            assessment.binding["assessment_sha256"], "REJECT", "INCORRECT", None,
        )
        assert (label["security_return_ppm"], label["benchmark_return_ppm"], label["excess_return_ppm"]) == (
            124087, -29126, 153213,
        )
        populated, = (row for row in metrics if row["metric_code"] == "CONFIDENCE_BUCKET_HIT_PPM" and row["denominator_count"])
        error, = (row for row in metrics if row["metric_code"] == "CALIBRATION_ERROR_PPM")
        lower, upper = populated["confidence_lower_ppm"], populated["confidence_upper_ppm"]
        assert type(lower) is int and type(upper) is int
        midpoint = (lower + upper) // 2
        assert (populated["decision_bucket"], populated["denominator_count"], populated["metric_value_ppm"]) == ("REJECT", 1, 0)
        assert error["denominator_count"] == 1 and error["metric_value_ppm"] == midpoint
        with rr.begin() as conn:
            assert conn.connection.driver_connection is not backend
            v6._tenant(conn, keys)
            assert dict(conn.execute(missing._CALL, keys).mappings().one()) == forward
            assert dict(conn.execute(final._LABEL, keys).mappings().one()) == label
            assert conn.execute(confidence._CALL, keys).scalars().all() == metrics
