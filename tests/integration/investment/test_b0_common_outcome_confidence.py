"""在隔离 PostgreSQL 验证原生 Q57 的置信度桶与加权误差。"""

from base64 import b64decode
from datetime import datetime
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_calibration_confidence_policy as approval
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_policy_full34 as full34
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-confidence.sql"
_PIN = "a174d5615274fb9c6af2fcc16495b61e5aeefeeede21f439bc170be01321706f"
_CALL = text(f"SELECT pg_catalog.to_jsonb(m) FROM dayu_platform.generate_assessment_confidence_metrics_v1({ingress._CUT_ARGS}) m")
_ACK = "synthetic confidence metrics commit acknowledgement loss"
_DECISIONS = ("SUPPORT", "CAUTION", "REJECT", "ABSTAIN")
_BOUNDS = ((0, 333333), (333333, 1000000))
_Row = three._Row


def install_outcome_confidence_fixture(conn: Connection) -> None:
    """安装固定摘要的置信度分区和两种原生指标。"""
    approval.install_calibration_confidence_policy_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def prepare_confidence_policy_fixture(conn: Connection, scope: _Row) -> _Row:
    """在 DRAFT 以前将真实策略封套投影到隔离合成 Q09，保留时间窗和费用回显。"""
    keys = dict(conn.execute(text("""
        SELECT p.* FROM dayu_platform.quant_policy_snapshots p
        JOIN dayu_platform.quant_experiments e
            USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
    """), scope).mappings().one())
    vectors = loads(archive._archived_sql(f"{full34._VECTORS}/vectors.json", full34._VECTOR_SHA))
    reference: JsonValue = loads(b64decode(vectors["policy_bytes_base64"], validate=True))
    assert isinstance(reference, dict) and isinstance(reference["header"], dict)
    reference["header"]["tenant_id"] = str(scope["tenant_id"])
    currency = keys["currency"]
    assert isinstance(currency, str) and isinstance(reference["currency_unit"], dict)
    reference["currency_unit"]["currency"] = currency
    threshold = reference["threshold_policy_sha256"]
    assert isinstance(threshold, str) and reference["threshold_policy_version"] == keys["threshold_policy_version"]
    projection = {name: keys[name] for name in forward._POLICY_NAMES}
    projection["threshold_policy_sha256"] = threshold
    reference.update(projection)
    wire = codec._canonical(reference)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire,threshold_policy_sha256=:threshold
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), {**keys, "wire": wire, "threshold": threshold}).rowcount == 1
    return {**keys, "threshold_policy_sha256": threshold, "policy_bytes_sha256": sha256(wire).hexdigest()}


def approve_confidence_fixture(conn: Connection, policy: _Row) -> tuple[str, datetime]:
    """发布固定的两桶合成审批，返回数据库记录的实际摘要和时刻。"""
    partition = approval._partition([{"lower_ppm": low, "upper_ppm": high} for low, high in _BOUNDS])
    digest, observed = conn.execute(approval._REGISTER, {
        **policy, "review_id": uuid4(), "review_sha256": sha256(b"synthetic O39 independent review").hexdigest(),
        "partition_bytes": partition, "partition_sha256": "0" * 64,
    }).one()
    assert isinstance(digest, str) and isinstance(observed, datetime)
    assert digest == codec._domain_hash(approval._HASH_DOMAIN, partition)
    return digest, observed


def _reject(executor: Engine, keys: _Row, state: str, primary: str) -> None:
    """通过实际受限调用入口验证拒绝。"""
    with pytest.raises(DBAPIError) as rejected, executor.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).all()
    coverage._assert_error(rejected.value, (state, primary))


def _assert_empty_rows(rows: list[dict[str, JsonValue]], partition_hash: str) -> None:
    """核对完整逐桶人口、显式空值和独立原生摘要。"""
    assert len(rows) == 4*len(_BOUNDS)+1
    assert len({str(row["created_at"]) for row in rows}) == 1
    hit_keys = {(row["decision_bucket"], row["confidence_lower_ppm"], row["confidence_upper_ppm"])
                for row in rows if row["metric_code"] == "CONFIDENCE_BUCKET_HIT_PPM"}
    assert hit_keys == {(decision, low, high) for decision in _DECISIONS for low, high in _BOUNDS}
    for row in rows:
        assert row["denominator_count"] == 0
        assert row["numerator_count"] is row["weighted_error_sum_ppm"] is row["metric_value_ppm"] is None
        key_domain = "DAYU_OUTCOME_CONFIDENCE_BUCKET_KEY_V1"
        if row["metric_code"] == "CALIBRATION_ERROR_PPM":
            key_domain = "DAYU_OUTCOME_CONFIDENCE_ERROR_KEY_V1"
            assert (row["decision_bucket"], row["confidence_lower_ppm"], row["confidence_upper_ppm"]) == (
                "ALL", 0, 1000000,
            )
        key_data = [partition_hash, row["decision_bucket"], row["confidence_lower_ppm"], row["confidence_upper_ppm"]]
        assert row["bucket_key_sha256"] == codec._domain_hash(key_domain, codec._canonical(key_data))
        wire = coverage._row_wire({name: value for name, value in row.items() if name != "metric_sha256"})
        assert row["metric_sha256"] == codec._domain_hash("DAYU_OUTCOME_COVERAGE_METRIC_V1", codec._canonical(wire))


def test_o39_confidence_needs_pre_cut_approval_and_replays_native_empty_metrics(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际 O33/O41/O37 的缺失标签产生完整零分母集合，确认丢失后可恢复。"""
    admin, app = shadow_v6_candidate_pg
    public_cut._install_lanes(admin)
    unit, _ = public_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    assessment = peer.seed_retained_peer_reject(admin, app, unit, unit)
    with admin.begin() as conn:
        final._install_final(conn)
        final._install_label(conn)
        final._install_coverage(conn)
        install_outcome_confidence_fixture(conn)
        policy = prepare_confidence_policy_fixture(conn, unit)

    def cost_at_cut(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
        """从真实 PRIMARY 费用沿用固定评估版本。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == experiment
        cost = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    def draft(conn: Connection) -> _Row:
        """写入原 Q53 与绑定同一时间窗的合成市场父键。"""
        boundary, _, _ = ingress.make_draft_in_transaction(conn, unit, cost_at_cut=cost_at_cut, forward_count=1)
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots SET expected_label_count=1,expected_calibration_metric_count=11
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
        keys = {**terminal._fields(unit, terminal._UNIT), **boundary, "tenant": unit["tenant_id"]}
        forward.bind_forward_fixture(conn, keys)
        return keys

    with system.staged_system_engine(admin) as system_executor:
        rr = system_executor.execution_options(isolation_level="REPEATABLE READ")
        login = rr.url.username
        assert login is not None and login.isidentifier()
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, {"tenant": unit["tenant_id"]})
            trial = conn.begin_nested()
            try:
                late_keys = draft(conn)
                ingress.owner_cut_rows(conn, late_keys)
                conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                conn.execute(forward._CALL, late_keys).one()
                conn.execute(final._LABEL, late_keys).one()
                with pytest.raises(DBAPIError) as missing, conn.begin_nested():
                    conn.execute(_CALL, late_keys).all()
                coverage._assert_error(missing.value, ("55000", "CALIBRATION_CONFIDENCE_APPROVAL_UNAVAILABLE"))
                conn.exec_driver_sql("RESET SESSION AUTHORIZATION")
                approve_confidence_fixture(conn, policy)
                with pytest.raises(DBAPIError) as late, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_CALL, late_keys).all()
                coverage._assert_error(late.value, ("23514", "CALIBRATION_CONFIDENCE_APPROVAL_AFTER_CUT"))
            finally:
                trial.rollback()
            partition_hash, approved_at = approve_confidence_fixture(conn, policy)
        with admin.begin() as conn:
            keys = draft(conn)
        _reject(app, keys, "42501", "permission denied for function generate_assessment_confidence_metrics_v1")
        _reject(system_executor, keys, "25001", "CALIBRATION_CONFIDENCE_REQUIRES_REPEATABLE_READ")
        _reject(rr, keys, "23514", "CALIBRATION_CONFIDENCE_BOUNDARY_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
            cut_at = cuts[0]["cut_observed_at"]
            assert isinstance(cut_at, datetime) and approved_at < cut_at
        _reject(rr, keys, "23514", "CALIBRATION_CONFIDENCE_LABEL_UNIVERSE_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(forward._CALL, keys).mappings().one()["missing_reason"] == "FORWARD_SOURCE_ABSENT"
            assert conn.execute(final._LABEL, keys).mappings().one()["label"] == "MISSING"

        first: list[dict[str, JsonValue]] = []
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                """完成数据库实际提交后丢弃首次客户端确认。"""
                real_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first.extend(writer.execute(_CALL, keys).scalars().all())
            writer.invalidate()
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.connection.driver_connection is not backend
            assert conn.execute(_CALL, keys).scalars().all() == first
        _assert_empty_rows(first, partition_hash)
        with admin.begin() as conn:
            assert conn.execute(ingress._HEAD, keys).one()[:2] == ("CUT_SEALED", 1)
            assert conn.execute(text("""
                SELECT count(*) FROM dayu_platform.assessment_calibration_metrics
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys).scalar_one() == len(first)


def test_o39_confidence_bucket_nonempty_integer_boundaries(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """原生算术核保留最大置信度、分界点和分子除法余数。"""
    admin, _ = shadow_v6_candidate_pg
    ingress.deployment._install(admin)
    with admin.begin() as conn:
        ingress.install_common_outcome_cut_fixture(conn)
        install_outcome_confidence_fixture(conn)
        rows = conn.exec_driver_sql("""
            WITH labels AS (
                SELECT array_agg(l) AS items FROM jsonb_populate_recordset(
                    NULL::dayu_platform.assessment_correctness_labels,
                    '[{"label":"CORRECT","assessment_decision":"REJECT","confidence_ppm":0},
                      {"label":"INCORRECT","assessment_decision":"REJECT","confidence_ppm":31},
                      {"label":"CORRECT","assessment_decision":"REJECT","confidence_ppm":333333},
                      {"label":"CORRECT","assessment_decision":"REJECT","confidence_ppm":500000},
                      {"label":"INCORRECT","assessment_decision":"REJECT","confidence_ppm":1000000},
                      {"label":"MISSING","assessment_decision":"REJECT","confidence_ppm":1000000},
                      {"label":"NOT_APPLICABLE","assessment_decision":"ABSTAIN","confidence_ppm":1000000}]'::jsonb
                ) l
            )
            SELECT v.lower,b.label_count,b.hit_count,b.value_ppm FROM labels
            CROSS JOIN (VALUES (0,333333),(333333,1000000)) v(lower,upper)
            CROSS JOIN LATERAL dayu_platform._outcome_confidence_bucket_stats_v1(labels.items,v.lower,v.upper,'REJECT') b
            ORDER BY v.lower
        """).tuples().all()
        assert rows == [(0, 2, 1, 500000), (333333, 3, 2, 666666)]
        # The same native error validator used by the writer divides the
        # weighted sum of those already-rounded hit rates just once.
        assert conn.exec_driver_sql("""
            SELECT dayu_platform._outcome_confidence_error_v1(
                5,2*abs(500000::numeric-(0+333333)/2)+3*abs(666666::numeric-(333333+1000000)/2)),
                dayu_platform._outcome_confidence_error_v1(
                    9223372036854775807::bigint,9223372036854775807::numeric*1000000-1)
        """).one() == (133333, 999999)
