"""验证原生 O39 的共享 Q39 分母、度量字节及提交确认恢复。"""

from datetime import datetime
from pathlib import Path

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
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
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-coverage.sql"
_PIN = "5a7d41cb71b7613e8b398701641af43e905185b6c7d36573fc43d951eed40924"
_SIGNATURE = "dayu_platform.generate_assessment_calibration_v1(uuid,uuid,bigint,character,uuid,bigint,character)"
_GENERATE = text(f"""
    SELECT pg_catalog.to_jsonb(m)
    FROM dayu_platform.generate_assessment_calibration_v1({ingress._CUT_ARGS}) m
    ORDER BY (m.metric_code<>'COVERAGE_PPM')
""")
_ACK = "synthetic O39 coverage commit acknowledgement loss"
_ROW_FILTER = "tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id"
_MEMBER = (
    *terminal._UNIT, "binding_id", "binding_sha256", "invocation_id", "invocation_version", "intent_sha256",
    "assessment_execution_evidence_id", "evidence_version", "evidence_sha256", "evidence_state",
    "consumption_disposition", "assessment_present", "assessment_state", "assessment_ref_sha256", "assessment_sha256",
)
_RESULT_FIELDS = {
    "input_manifest_sha256", "metric_code", "decision_bucket", "confidence_lower_ppm", "confidence_upper_ppm",
    "bucket_key_sha256", "denominator_count", "numerator_count", "weighted_error_sum_ppm", "metric_value_ppm",
    "metric_sha256",
}
_Row = three._Row


def install_outcome_coverage_fixture(conn: Connection) -> None:
    """以固定源安装 O39 已支持的两项原生度量。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _assert_error(exc: DBAPIError, expected: tuple[str, str]) -> None:
    """核对数据库拒绝状态与原始消息。"""
    error = exc.orig
    assert isinstance(error, Error)
    assert (error.sqlstate, error.diag.message_primary) == expected


def _reject(engine: Engine, keys: _Row, expected: tuple[str, str]) -> None:
    """每次使用独立事务验证拒绝和回滚。"""
    with pytest.raises(DBAPIError) as failure, engine.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_GENERATE, keys).all()
    _assert_error(failure.value, expected)


def _row_wire(row: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """独立生成保留编码所用的十进制文本字段。"""
    return {name: str(value) if type(value) is int else value for name, value in row.items()}


def _assert_digests(conn: Connection, binding: _Row, rows: list[dict[str, JsonValue]]) -> None:
    """从实际 Q39 独立重算分母、共同输入、桶以及两条度量哈希。"""
    member: list[JsonValue] = []
    for name in _MEMBER:
        value = binding[name]
        member.append(value if isinstance(value, (bool, int, str)) or value is None else str(value))
    root = codec._domain_hash("DAYU_OUTCOME_COVERAGE_DENOMINATOR_V1", codec._canonical([member]))
    native = conn.execute(text("""
        SELECT d.* FROM dayu_platform.common_outcome_snapshots s
        CROSS JOIN LATERAL dayu_platform._outcome_coverage_denominator_v1(s) d
        WHERE s.tenant_id=:tenant_id AND s.outcome_snapshot_id=CAST(:snapshot AS uuid)
    """), {**binding, "snapshot": rows[0]["outcome_snapshot_id"]}).one()
    assert tuple(native) == (1, 1, 0, root)
    bucket = codec._domain_hash("DAYU_OUTCOME_COVERAGE_BUCKET_V1", codec._canonical(["ALL", 0, 1000000]))

    for row, (code, numerator, ppm) in zip(rows, (("COVERAGE_PPM", 1, 1000000), ("ABSTENTION_PPM", 0, 0)), strict=True):
        boundary = _row_wire({name: value for name, value in row.items()
                              if name not in _RESULT_FIELDS and name != "created_at"})
        input_hash = codec._domain_hash("DAYU_OUTCOME_COVERAGE_INPUT_V1", codec._canonical([boundary, 1, root]))
        metric = _row_wire({name: value for name, value in row.items() if name != "metric_sha256"})
        assert (row["metric_code"], row["decision_bucket"], row["denominator_count"],
                row["numerator_count"], row["metric_value_ppm"]) == (code, "ALL", 1, numerator, ppm)
        assert row["input_manifest_sha256"] == input_hash and row["bucket_key_sha256"] == bucket
        assert row["metric_sha256"] == codec._domain_hash("DAYU_OUTCOME_COVERAGE_METRIC_V1", codec._canonical(metric))


def test_o39_coverage_uses_exact_q39_and_replays_after_lost_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """公开成交、真实研究 ARC 和 Q39、受保护截点、失败拒绝及独立回读。"""
    admin, app = shadow_v6_candidate_pg
    public_cut._install_lanes(admin)
    unit, _ = public_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    assessment = peer.seed_retained_peer_reject(admin, app, unit, unit)
    with admin.begin() as conn:
        final._install_final(conn)
        install_outcome_coverage_fixture(conn)

    def cost_at_cut(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
        """封存该实际 PRIMARY 的原生成本截面。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == experiment
        cost = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    with admin.begin() as conn:
        boundary, _, _ = ingress.make_draft_in_transaction(conn, unit, cost_at_cut=cost_at_cut, forward_count=1)
        assert conn.execute(text(f"""
            UPDATE dayu_platform.common_outcome_snapshots SET expected_calibration_metric_count=2
            WHERE {_ROW_FILTER} AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
    keys = {**boundary, "tenant": unit["tenant_id"]}
    _reject(app, keys, ("42501", "permission denied for function generate_assessment_calibration_v1"))

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(executor, keys, ("25001", "ASSESSMENT_COVERAGE_REQUIRES_REPEATABLE_READ"))
        _reject(rr, keys, ("23514", "ASSESSMENT_COVERAGE_BOUNDARY_INVALID"))
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
        _reject(rr, {**keys, "outcome_snapshot_sha256": "f" * 64}, ("23514", "ASSESSMENT_COVERAGE_BOUNDARY_INVALID"))
        login = rr.url.username
        assert login is not None and login.isidentifier()

        # Leave the exact Q34/Q37 cohort in place while removing only Q39.
        # This shows that deriving from the evidence or assessment alone fails.
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            without_binding = conn.begin_nested()
            try:
                assert conn.execute(text("""
                    DELETE FROM dayu_platform.unit_primary_treatment_bindings
                    WHERE tenant_id=:tenant_id AND binding_id=:binding_id
                """), assessment.binding).rowcount == 1
                with pytest.raises(DBAPIError) as missing, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_GENERATE, keys).all()
                _assert_error(missing.value, ("23514", "ASSESSMENT_COVERAGE_BINDING_LINEAGE_INVALID"))
            finally:
                without_binding.rollback()

        # An equal-valued Q39 update still conflicts with a REPEATABLE READ
        # caller whose transaction snapshot predates that guarded write.
        with rr.begin() as stale:
            v6._tenant(stale, keys)
            stale.exec_driver_sql("SELECT pg_catalog.pg_current_snapshot()").scalar_one()
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                assert conn.execute(text("""
                    UPDATE dayu_platform.unit_primary_treatment_bindings SET created_at=created_at
                    WHERE tenant_id=:tenant_id AND binding_id=:binding_id
                """), assessment.binding).rowcount == 1
            with pytest.raises(DBAPIError) as changed:
                stale.execute(_GENERATE, keys).all()
            _assert_error(changed.value, ("40001", "ASSESSMENT_COVERAGE_RETRY"))

        real_commit = executor.dialect.do_commit
        first: list[dict[str, JsonValue]] = []
        with rr.connect() as writer:
            first_backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """先完成实际提交再丢弃首次确认。"""
                real_commit(connection)
                if connection.driver_connection is first_backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first.extend(writer.execute(_GENERATE, keys).scalars().all())
            writer.invalidate()

        with rr.begin() as observer:
            v6._tenant(observer, keys)
            assert observer.connection.driver_connection is not first_backend
            assert observer.execute(_GENERATE, keys).scalars().all() == first
        with admin.begin() as conn:
            assert conn.execute(ingress._HEAD, keys).one()[:2] == ("CUT_SEALED", 1)
            unique_inputs, metric_count, earliest, latest = conn.execute(text(f"""
                SELECT count(DISTINCT input_manifest_sha256),count(*),min(created_at),max(created_at)
                FROM dayu_platform.assessment_calibration_metrics WHERE {_ROW_FILTER}
            """), keys).one()
            cut_at = cuts[0]["cut_observed_at"]
            assert isinstance(earliest, datetime) and isinstance(cut_at, datetime)
            assert (unique_inputs, metric_count) == (1, 2)
            assert cut_at < earliest == latest <= conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            _assert_digests(conn, assessment.binding, first)
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(text(f"""
                    UPDATE dayu_platform.assessment_calibration_metrics SET metric_sha256=repeat('f',64)
                    WHERE {_ROW_FILTER} AND metric_code='COVERAGE_PPM'
                """), keys)
            _assert_error(immutable.value, ("55000", "SHADOW_REQUEST_IMMUTABLE"))
            assert conn.execute(text("""
                SELECT pg_catalog.has_function_privilege(current_user,:signature,'EXECUTE')
            """), {"signature": _SIGNATURE}).scalar_one()


        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            altered = conn.begin_nested()
            try:
                conn.exec_driver_sql("""
                    ALTER TABLE dayu_platform.assessment_calibration_metrics
                    DISABLE TRIGGER outcome_final_no_change_v1
                """)
                assert conn.execute(text(f"""
                    UPDATE dayu_platform.assessment_calibration_metrics SET metric_sha256=repeat('f',64)
                    WHERE {_ROW_FILTER} AND metric_code='COVERAGE_PPM'
                """), keys).rowcount == 1
                with pytest.raises(DBAPIError) as drift, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_GENERATE, keys).all()
                _assert_error(drift.value, ("23514", "ASSESSMENT_COVERAGE_REPLAY_CONFLICT"))
            finally:
                altered.rollback()
