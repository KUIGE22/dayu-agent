"""使用原生 O39 和 O33 完成已截取的 BUY/VETO 同批结果。"""

from collections.abc import Callable
from datetime import datetime

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row

_ACK = "synthetic held BUY/VETO final publication commit acknowledgement loss"


def _assert_confidence(rows: list[dict[str, JsonValue]]) -> None:
    """核对两档置信度和四种决策的全量输出，以及唯一错误标签的汇总。"""
    hits = [row for row in rows if row["metric_code"] == "CONFIDENCE_BUCKET_HIT_PPM"]
    assert len(rows) == 9 and len(hits) == 8
    assert {
        (row["decision_bucket"], row["confidence_lower_ppm"], row["confidence_upper_ppm"])
        for row in hits
    } == {(decision, low, high) for decision in confidence._DECISIONS for low, high in confidence._BOUNDS}
    populated = [row for row in hits if row["denominator_count"] != 0]
    assert len(populated) == 1
    observed = populated[0]
    assert (observed["decision_bucket"], observed["denominator_count"], observed["numerator_count"],
            observed["metric_value_ppm"]) == ("REJECT", 1, 0, 0)
    assert all(row["numerator_count"] is row["metric_value_ppm"] is None for row in hits
               if row["denominator_count"] == 0)
    low, high = observed["confidence_lower_ppm"], observed["confidence_upper_ppm"]
    assert type(low) is int and type(high) is int
    [aggregate] = [row for row in rows if row["metric_code"] == "CALIBRATION_ERROR_PPM"]
    assert (aggregate["decision_bucket"], aggregate["denominator_count"], aggregate["weighted_error_sum_ppm"],
            aggregate["metric_value_ppm"]) == ("ALL", 1, (low + high) // 2, (low + high) // 2)


def _write_remaining_metrics(conn: Connection, keys: Row) -> None:
    """以 SYSTEM 入口从同版 Q56/Q57/Q58 派生剩余十四条度量。"""
    _assert_confidence(list(conn.execute(confidence._CALL, keys).scalars()))
    empirical_rows = list(conn.execute(empirical._CALL, keys).scalars())
    assert len(empirical_rows) == 4
    assert all(row["metric_code"] == "EMPIRICAL_OUTCOME_PPM" for row in empirical_rows)
    assert {row["decision_bucket"]: (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"])
            for row in empirical_rows} == {
        "REJECT": (3, 2, 666_666), "CAUTION": (0, None, None), "SUPPORT": (0, None, None), "ABSTAIN": (0, None, None),
    }
    avoided._assert_metric(conn.execute(avoided._CALL, keys).scalar_one(), (2, 0, 0))


def _observe_final_row(admin: Engine, keys: Row, writer_pid: int) -> Row:
    """独立物理只读连接观察快照，并验证与 SYSTEM 后端不同。"""
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, keys)
        assert observer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != writer_pid
        return dict(observer.execute(publication._ROW, keys).mappings().one())


def publish_held_buy_veto_outcome(
    admin: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch, *,
    write_metrics: Callable[[Connection, Row], None] = _write_remaining_metrics,
) -> Row:
    """提交真实合成批次的十六条度量和七根，丢失确认后独立读回并重放。"""
    before: Row = {}
    receipt: Row = {}
    pid: int | None = None
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as metrics:
            v6._tenant(metrics, keys)
            write_metrics(metrics, keys)
        commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """先完成服务端 COMMIT，再向指定物理连接模拟确认丢失。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    assert type(pid) is int
                    before = _observe_final_row(admin, keys, pid)
                    assert (before["snapshot_state"], before["row_version"], before["sealed_at"]) == (
                        "CUT_SEALED", 1, None,
                    )
                    receipt.update(writer.execute(final._FINAL, keys).mappings().one())
                    assert _observe_final_row(admin, keys, pid) == before
            writer.invalidate()
        assert type(pid) is int and before and receipt
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert replay.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
            assert dict(replay.execute(final._FINAL, keys).mappings().one()) == receipt
    assert _observe_final_row(admin, keys, pid) == receipt
    assert (receipt["snapshot_state"], receipt["row_version"]) == ("SEALED", 2)
    assert isinstance(sealed_at := receipt["sealed_at"], datetime)
    assert isinstance(cut_at := receipt["cut_sealed_at"], datetime) and sealed_at >= cut_at
    roots = {f"{name}_manifest_root_sha256" for name, *_ in publication._ROOTS}
    mutable = roots | {"snapshot_state", "row_version", "sealed_at"}
    assert {key: value for key, value in receipt.items() if key not in mutable} == {
        key: value for key, value in before.items() if key not in mutable
    }
    publication._verify_roots(admin, keys, receipt)
    return receipt
