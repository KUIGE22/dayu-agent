"""用原 P1 验证 O49、O26、O10 到 O36/Q56、O38/Q58 的无模型分支。"""

from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_coverage as shared
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as costs
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_ineligible_checkpoints as checkpoints
from tests.integration.investment import test_b0_ineligible_proposal_finalization as proposals
from tests.integration.investment import test_b0_ineligible_treatment_lines as treatment
from tests.integration.investment import test_b0_ineligible_unit_transitions as transitions
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.native_model_cost_set import install_cost_set_guard
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/unit-outcome-ineligible.sql"
_PIN = "2163366c89dc9b3b641f2e8c4b7f6f02c5a7a00944f4b33d78e924cae96dbfb8"
_ENTRY = "generate_ineligible_unit_outcome_v1"
_ARGS = ingress._CUT_ARGS + ",:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64))"
_CALL = text(f"SELECT o.* FROM dayu_platform.{_ENTRY}({_ARGS},CAST(:arm_code AS text)) o")
_ROWS = text("""
    SELECT o.* FROM dayu_platform.unit_outcomes o WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
""")
_ABSENT = text("""
    SELECT
      (SELECT count(*) FROM dayu_platform.common_forward_return_snapshots WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.unit_arm_checkpoint_observation_receipts WHERE tenant_id=:tenant_id)
""")
_INVALID = "UNIT_INELIGIBLE_OUTCOME_SOURCE_INVALID"
_ACK = "synthetic O36 ineligible COMMIT ACK lost"
_ARMS = ("Q0", "A1", "A2")
_Row = treatment._Fixture


def install_ineligible_unit_outcome_fixture(conn: Connection) -> None:
    """依赖 O10、O33 的隔离安装连接。固定摘要失配或底层 SQL 拒绝时抛出异常。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _common_draft(admin: Engine, unit: _Row, *, metric_count: int = 0) -> _Row:
    """先用真实人口根封存 Q10，再保存合成日窗与原生空成本的 Q53 DRAFT。"""
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        batch = cas.population._read_batch_projection(conn, unit)
        terminal = batch_guard._write_projection(conn, batch, batch_guard._execution_close(False))
        assert batch_guard._write_projection(conn, terminal, batch_guard._FREEZE)["input_state"] == "FROZEN"
        experiment = {name: unit[name] for name in three._EXPERIMENT}
        members = population._members(conn, experiment)
        assert len(members) == 1 and members[0]["unit_id"] == unit["unit_id"]
        root = population._root(experiment, members)
        population._freeze(conn, experiment, 1, root)
        policy = dict(conn.execute(ingress._POLICY, experiment).mappings().one())
        stamp, xid = conn.exec_driver_sql(
            "SELECT clock_timestamp(),pg_current_xact_id()::text::bigint"
        ).one()
        seconds = policy["return_window_seconds"]
        assert isinstance(stamp, datetime) and isinstance(xid, int) and isinstance(seconds, int)
        cost = review._empty_cost_at_cut(conn, experiment, stamp, xid)
        start = stamp - timedelta(seconds=seconds)
        raw = codec._canonical({"fixture": "ineligible outcome", "start": start.isoformat(), "end": stamp.isoformat()})
        keys = {
            **experiment, **cost, "outcome_snapshot_id": uuid4(), "outcome_snapshot_version": 1,
            "outcome_snapshot_sha256": three._digest("INELIGIBLE_OUTCOME_DRAFT", raw),
        }
        costs._insert(conn, "common_outcome_snapshots", {
            **keys, **policy, "as_of_at": stamp, "cutoff_at": stamp,
            "return_observation_start_at": start, "return_observation_end_at": stamp,
            "return_anchor_identity_sha256": three._digest("INELIGIBLE_OUTCOME_ANCHOR", stamp.isoformat()),
            **{f"{kind}_sha256": three._digest("INELIGIBLE_OUTCOME_BOUNDARY", kind) for kind in (
                "evaluation_policy", "calendar_snapshot", "market_snapshot", "corporate_action_snapshot", "fx_snapshot",
            )},
            "valuation_method": "fixture.ineligible", "cost_set_state": "SEALED", "snapshot_state": "DRAFT",
            "expected_arm_cut_count": 3, "ledger_cut_manifest_root_sha256": three._digest("CUTS", b"[]"),
            "materialized_unit_count": 1, "materialized_unit_manifest_root_sha256": root,
            "expected_portfolio_snapshot_count": 3, "expected_portfolio_outcome_count": 3,
            "expected_unit_outcome_count": 3, "expected_forward_snapshot_count": 0, "expected_label_count": 0,
            "expected_pair_comparison_count": 3, "expected_calibration_metric_count": metric_count,
            "row_version": 0, "snapshot_bytes": raw, "created_at": stamp,
        })
    return {**unit, **keys, "arm_code": "Q0"}


def _reject(engine: Engine, keys: _Row, state: str, message: str) -> None:
    """用独立事务断言固定 SQLSTATE 和错误内容。"""
    with pytest.raises(DBAPIError) as refused, engine.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).one()
    shared._assert_error(refused.value, (state, message))


def _write_three_after_ack_loss(engine: Engine, keys: _Row, monkeypatch: pytest.MonkeyPatch) -> tuple[list[_Row], int]:
    """真实写入三臂并在提交后模拟 ACK 丢失，返回原行与后端 PID。"""
    real_commit = engine.dialect.do_commit
    written: list[_Row] = []
    writer_pid: int | None = None
    with engine.connect() as writer:
        backend = writer.connection.driver_connection

        def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
            """只在目标物理连接真实提交完成后模拟丢失 ACK。"""
            real_commit(conn)
            if conn.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                writer_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                v6._tenant(writer, keys)
                for arm in _ARMS:
                    written.append(dict(writer.execute(_CALL, {**keys, "arm_code": arm}).mappings().one()))
        writer.invalidate()
    assert isinstance(writer_pid, int)
    return written, writer_pid


def _physical_wrong_root(conn: Connection, keys: _Row) -> None:
    """以真实预期行仅替换一个双根字段，验证原 P1 拒绝且不落库。"""
    with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
        conn.execute(text("""
            INSERT INTO dayu_platform.unit_outcomes
            SELECT (jsonb_populate_record(NULL::dayu_platform.unit_outcomes,
                to_jsonb(dayu_platform._unit_ineligible_outcome_expected_v1(
                    s,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),'Q0'))
                    ||jsonb_build_object('ineligible_proposal_line_root_sha256',repeat('f',64),
                                        'outcome_sha256',repeat('a',64)))).*
            FROM dayu_platform.common_outcome_snapshots s
            WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)=
                (:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,CAST(:outcome_snapshot_sha256 AS char(64)))
        """), keys)
    assert isinstance(rejected.value.orig, ForeignKeyViolation)
    assert rejected.value.orig.diag.constraint_name in {
        "fk_unit_outcome_ineligible_checkpoint", "fk_unit_outcome_ineligible_finalization",
    }


def test_o36_ineligible_outcomes_use_actual_o10_and_o49_and_pair_complete_cohort(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """保留原 O10 待输出、O49 实际终态及三臂 Q56/Q58，验证重放和零副作用。"""
    admin, app = shadow_v6_candidate_pg
    shared.ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        treatment.install_ineligible_treatment_fixture(conn)
        proposals.install_ineligible_proposals_fixture(conn)
        checkpoints.install_ineligible_checkpoints_fixture(conn)
        transitions.install_ineligible_unit_transitions_fixture(conn)
        ingress.install_common_outcome_cut_fixture(conn)
        install_cost_set_guard(conn)
    unit, last = treatment._seed(admin)
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        assert conn.execute(text("""
            UPDATE dayu_platform.baseline_allocation_batches SET state='SEALED',row_version=1,sealed_at=created_at
            WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
        """), last).rowcount == 1
        for name, pin in population._FILES:
            conn.exec_driver_sql(codec._pinned(population._FIXTURE / name, pin).decode(), execution_options=archive._NO_PARAMETERS)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, unit)
            assert len(conn.execute(treatment._CALL, unit).all()) == 3
            decided = dict(conn.execute(transitions._CALL, transitions._advance_params(unit)).mappings().one())
            assert decided["unit_state"] == "DECIDED"
            assert len(conn.execute(proposals._CALL, unit).all()) == 3
            sealed = [dict(row) for row in conn.execute(checkpoints._CALL, unit).mappings()]
            pending = dict(conn.execute(transitions._CALL, transitions._advance_params(decided)).mappings().one())
            assert (pending["unit_state"], pending["row_version"]) == ("OUTCOME_PENDING", 3)
        keys = _common_draft(admin, {**pending, "tenant": unit["tenant"]})
        with admin.begin() as conn:
            final._install_final(conn)
            install_ineligible_unit_outcome_fixture(conn)
            pairs.install_pair_delta_fixture(conn)
        _reject(app, keys, "42501", f"permission denied for function {_ENTRY}")
        _reject(executor, keys, "25001", "UNIT_INELIGIBLE_OUTCOME_REQUIRES_REPEATABLE_READ")
        _reject(rr, keys, "23514", _INVALID)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
            assert [cut["economic_commit_ordinal"] for cut in cuts] == [0, 0, 0]
        _reject(rr, {**keys, "arm_code": "Q9"}, "23514", _INVALID)
        _reject(rr, {**keys, "unit_sha256": "f" * 64}, "23514", _INVALID)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            before = treatment._effects(conn, unit)
            _physical_wrong_root(conn, keys)
            assert conn.execute(_ROWS, keys).all() == []
        written, pid = _write_three_after_ack_loss(rr, keys, monkeypatch)
        with rr.begin() as reader:
            v6._tenant(reader, keys)
            assert reader.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
            assert [dict(reader.execute(_CALL, {**keys, "arm_code": code}).mappings().one())
                    for code in _ARMS] == written
            results = reader.execute(pairs._ENTRY, keys).mappings().all()
            assert len(results) == 3 and all(
                (row["comparison_state"], row["missing_reason"], row["delta_value"])
                == ("BOTH_MISSING", "BOTH_MISSING", None) for row in results
            )

    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        assert [dict(row) for row in conn.execute(_ROWS, keys).mappings()] == written
        assert conn.execute(_ABSENT, keys).one() == (0, 0)
        assert conn.execute(checkpoints._ECONOMIC, unit).one() == (0, 0, 0, 0, 0, 0)
        assert treatment._effects(conn, unit) == before
        assert cas._read(conn, cas._UNIT, unit) == pending
        for outcome, checkpoint, cut in zip(written, sealed, cuts, strict=True):
            assert outcome["arm_code"] == checkpoint["arm_code"] == cut["arm_code"]
            assert (outcome["ineligible_checkpoint_id"],outcome["ineligible_checkpoint_sha256"]) == (
                checkpoint["checkpoint_id"],checkpoint["checkpoint_sha256"],
            )
            assert outcome["ineligible_source_portfolio_id"] == checkpoint["portfolio_id"] == cut["portfolio_id"]
            assert all(outcome[key] == checkpoint[key] for key in checkpoints._RECEIPT)
            assert (outcome["itt_state"],outcome["missing_reason"],outcome["realized_metric_ppm"]) == (
                "INELIGIBLE_WITH_REASON",unit["ineligible_reason"],None,
            )
            assert all(value is None for key, value in outcome.items() if key.startswith("eligible_"))
