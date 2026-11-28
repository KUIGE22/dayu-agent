"""用原生 O39 和 O33 封存混合同批的校准和七个结果根。"""

from functools import partial
from typing import Literal
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided
from tests.integration.investment import test_b0_native_sealed_outcome_views as views
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.held_buy_veto_publication_fixture import publish_held_buy_veto_outcome
from tests.integration.investment.mixed_unit_outcome_fixture import _LABELS
from tests.integration.investment.o28_research_parent import Row

_SQL = avoided._SQL.with_name("mixed-reject-avoided-loss.sql")
_PIN = "276b99eae0e07931e57bab670447e019e6bceae86058ed6672a26d6b735a5b8d"
_COUNTS = (3, 3, 9, 2, 9, 16)
_CANCELLED_COUNTS = (3, 3, 9, 1, 9, 16)


def _confidence_metrics(
    rows: list[dict[str, JsonValue]], labels: dict[str, tuple[int, bool]],
) -> None:
    """用原生标签独立验证八个分箱和加权校准误差，人口或数字失配时抛异常。"""
    strata = {
        (row["decision_bucket"], row["confidence_lower_ppm"], row["confidence_upper_ppm"]): row
        for row in rows if row["metric_code"] == "CONFIDENCE_BUCKET_HIT_PPM"
    }
    assert len(rows) == 9
    assert strata.keys() == {
        (decision, low, high) for decision in confidence._DECISIONS for low, high in confidence._BOUNDS
    }
    weighted_error = 0
    for decision in confidence._DECISIONS:
        for low, high in confidence._BOUNDS:
            row = strata[decision, low, high]
            label = labels.get(decision)
            if label is not None and (low <= label[0] < high or high == label[0] == 1_000_000):
                success = int(label[1])
                value = success * 1_000_000
                assert (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"]) == (1, success, value)
                weighted_error += abs(value - (low + high) // 2)
            else:
                assert (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"]) == (0, None, None)
    [aggregate] = [row for row in rows if row["metric_code"] == "CALIBRATION_ERROR_PPM"]
    assert (aggregate["decision_bucket"], aggregate["denominator_count"], aggregate["weighted_error_sum_ppm"],
            aggregate["metric_value_ppm"]) == ("ALL", len(labels), weighted_error, weighted_error // len(labels))


def _write_metrics(
    conn: Connection, keys: Row, *, labels: dict[str, tuple[int, bool]],
    fallback_side: Literal["BUY", "SELL"] | None, cancelled_side: Literal["BUY", "SELL"] | None, rejected_buy: bool,
) -> None:
    """从同截点用原 SYSTEM 入口持久化 Q59，并对照混合样本逐项算术。"""
    coverage = [dict(row) for row in conn.execute(final._CALIBRATION, keys).mappings()]
    abstained = int(fallback_side is not None and not rejected_buy)
    assessed = 2 - abstained - int(rejected_buy or cancelled_side is not None)
    assert {row["metric_code"]: (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"])
            for row in coverage} == {"COVERAGE_PPM": (2, assessed, assessed * 500_000),
                                      "ABSTENTION_PPM": (2, abstained, abstained * 500_000)}
    _confidence_metrics(list(conn.execute(confidence._CALL, keys).scalars()), labels)
    empirical_rows = list(conn.execute(empirical._CALL, keys).scalars())
    assert {row["decision_bucket"]: (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"])
            for row in empirical_rows} == {
        "REJECT": (0, None, None) if "SELL" in (fallback_side, cancelled_side) else (3, 0, 0),
        "CAUTION": (0, None, None) if "BUY" in (fallback_side, cancelled_side) else (3, 1, 333_333),
        "SUPPORT": (0, None, None),
        "ABSTAIN": (3, 0, 0) if abstained else (0, None, None),
    }
    rejected = conn.execute(avoided._CALL, keys).scalar_one()
    assert rejected["algorithm_version"] == 2
    avoided._assert_metric(rejected, (0, None, None))


def publish_mixed_outcome(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, keys: Row, *,
    fallback_side: Literal["BUY", "SELL"] | None, cancelled_side: Literal["BUY", "SELL"] | None = None,
    rejected_buy: bool = False,
) -> Row:
    """仅由 SYSTEM 原入口发布同一 Q53。应用验证封存前后可见性并重算七根。"""
    with admin.begin() as conn:
        avoided.install_outcome_reject_avoided_loss_fixture(conn)
        conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        views._install_literal_views(conn)
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        labels: dict[str, tuple[int, bool]] = {}
        for row in conn.execute(_LABELS, keys).mappings():
            decision, confidence_ppm, label = row["assessment_decision"], row["confidence_ppm"], row["label"]
            assert isinstance(decision, str) and isinstance(confidence_ppm, int)
            if decision == "ABSTAIN":
                assert fallback_side is not None and label == "NOT_APPLICABLE"
                continue
            assert label in ("CORRECT", "INCORRECT") and decision not in labels
            labels[decision] = (confidence_ppm, label == "CORRECT")
        assert set(labels) == {
            decision for side, decision in (("BUY", "CAUTION"), ("SELL", "REJECT"))
            if side not in (fallback_side, cancelled_side)
        }
    with app.begin() as conn:
        v6._tenant(conn, keys)
        views._assert_app_has_no_base_reads(conn)
        assert views._read_child_counts(conn, sealed_views=True) == (0,) * len(_COUNTS)
    sealed = publish_held_buy_veto_outcome(
        admin, keys, monkeypatch,
        write_metrics=partial(_write_metrics, labels=labels, fallback_side=fallback_side, cancelled_side=cancelled_side, rejected_buy=rejected_buy),
    )
    with app.begin() as conn:
        v6._tenant(conn, {**keys, "tenant": uuid4()})
        assert views._read_child_counts(conn, sealed_views=True) == (0,) * len(_COUNTS)
        v6._tenant(conn, keys)
        views._assert_app_has_no_base_reads(conn)
        assert views._read_child_counts(conn, sealed_views=True) == (_CANCELLED_COUNTS if rejected_buy or cancelled_side is not None else _COUNTS)
        for child in views.literal._CHILDREN:
            source = conn.exec_driver_sql(f"""
                SELECT DISTINCT tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256
                FROM dayu_platform.sealed_{child}_v1
            """).one()
            assert tuple(source) == tuple(keys[name] for name in (
                "tenant_id", "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256",
            ))
    return sealed
