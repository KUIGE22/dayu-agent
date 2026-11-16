"""在同一已封存 Q53 上完成混合 Q12/Q10 生命周期并恢复确认丢失。"""

from dataclasses import dataclass
from json import loads
from pathlib import Path

import pytest
from sqlalchemy import Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as cut
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-mixed-evaluation.sql"
_PIN = "c53418e96a7f7d1d33a9896ca5daa19b522aeb16206946354df594a88e15f2e1"
_STAGE = text(f"SELECT e.* FROM dayu_platform.stage_mixed_evaluation_v1({cut._CUT_ARGS}) e")
_SCOPE = """(tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)"""
_EXPERIMENT = text(f"SELECT *,xmin::text AS physical_version FROM dayu_platform.quant_experiments WHERE {_SCOPE}")
_UNITS = text(f"""
    SELECT u.*,u.xmin::text AS physical_version,to_jsonb(u)->'evaluated_at' AS evaluated_at_wire
    FROM dayu_platform.quant_experiment_units u WHERE {_SCOPE} ORDER BY unit_ordinal
""")
_LOCK_UNIT = text(f"""
    SELECT unit_id FROM dayu_platform.quant_experiment_units WHERE {_SCOPE} ORDER BY unit_ordinal LIMIT 1 FOR UPDATE
""")
_RECEIPT = text(f"""
    SELECT transition_root_sha256,evaluated_at,xmin::text AS physical_version,
           to_jsonb(sealed_boundary)::text AS sealed_wire
    FROM dayu_outcome_held.mixed_evaluation_v1 WHERE {_SCOPE}
""")
_ARM_OUTCOMES = text(f"""
    SELECT unit_id,jsonb_agg(jsonb_build_array(arm_id,arm_code,outcome_sha256)
           ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)) FROM dayu_platform.unit_outcomes
    WHERE {_SCOPE} AND (outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    GROUP BY unit_id
""")
_Q53_WIRE = text(f"""
    SELECT to_jsonb(s)::text AS sealed_wire,xmin::text AS physical_version
    FROM dayu_platform.common_outcome_snapshots s
    WHERE {_SCOPE} AND (outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_ACK = "synthetic mixed lifecycle COMMIT acknowledgement loss"


@dataclass(frozen=True)
class EvaluationObservation:
    """从独立事务取得 Q10、Q12、Q53 和评估回执的原生行。"""

    experiment: Row
    units: list[Row]
    snapshot: Row
    receipt: Row | None


def _observe(admin: Engine, keys: Row) -> EvaluationObservation:
    """在独立只读连接读取同批原生行与物理版本，身份失配时抛异常。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        row = conn.execute(_RECEIPT, keys).mappings().one_or_none()
        return EvaluationObservation(
            dict(conn.execute(_EXPERIMENT, keys).mappings().one()),
            [dict(unit) for unit in conn.execute(_UNITS, keys).mappings()],
            dict(conn.execute(_Q53_WIRE, keys).mappings().one()),
            None if row is None else dict(row),
        )


def install_mixed_evaluation_fixture(admin: Engine, app: Engine, keys: Row) -> None:
    """安装固定 O10/O09 评估入口并验证应用权限、CUT_SEALED 拒绝及零状态变化。"""
    with admin.begin() as conn:
        conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
    v6._assert_rejected(app, _STAGE, keys, "42501", "permission denied for function stage_mixed_evaluation_v1")
    before = _observe(admin, keys)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _STAGE, keys, "23514", "MIXED_EVALUATION_SOURCE_INVALID")
    assert _observe(admin, keys) == before


def _verify_receipt(admin: Engine, keys: Row, before: EvaluationObservation, after: EvaluationObservation, sealed: Row) -> None:
    """独立重算三个 Q12 和评估回执摘要，同时核对同事务 CAS 与 Q53 原封存后像。"""
    assert before.receipt is None and after.receipt is not None
    assert before.experiment["state"] == "FROZEN" and after.experiment["state"] == "EVALUATED"
    version = before.experiment["row_version"]
    assert isinstance(version, int) and after.experiment["row_version"] == version + 1
    experiment_update = {"state", "row_version", "physical_version"}
    assert {key: value for key, value in before.experiment.items() if key not in experiment_update} == {
        key: value for key, value in after.experiment.items() if key not in experiment_update
    }
    assert after.experiment["physical_version"] == after.receipt["physical_version"]
    assert after.receipt["sealed_wire"] == after.snapshot["sealed_wire"] == before.snapshot["sealed_wire"]
    assert before.snapshot == after.snapshot
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        outcomes = dict(conn.execute(_ARM_OUTCOMES, keys).tuples().all())
        assert dict(conn.execute(publication._ROW, keys).mappings().one()) == sealed
    assert len(outcomes) == len(before.units) == len(after.units) == 3
    transition_rows: list[JsonValue] = []
    changed = {"unit_state", "row_version", "last_transition_source_kind", "transition_source_manifest_sha256",
               "evaluated_at", "physical_version", "evaluated_at_wire"}
    for old, new in zip(before.units, after.units, strict=True):
        assert (old["unit_state"], old["row_version"], old["evaluated_at"]) == ("OUTCOME_PENDING", 3, None)
        assert (new["unit_state"], new["row_version"], new["last_transition_source_kind"]) == (
            "EVALUATED", 4, "OUTCOME_COMPLETION",
        )
        assert new["physical_version"] == after.receipt["physical_version"]
        assert new["evaluated_at"] == after.receipt["evaluated_at"]
        assert {key: value for key, value in old.items() if key not in changed} == {
            key: value for key, value in new.items() if key not in changed
        }
        source = outcomes[old["unit_id"]]
        assert [arm[1] for arm in source] == ["Q0", "A1", "A2"]
        expected = codec._domain_hash("DAYU_STAGED_MIXED_EVALUATED_UNIT_V1", codec._canonical([
            str(old["unit_id"]), int(str(old["unit_version"])), str(old["unit_sha256"]),
            str(old["transition_source_manifest_sha256"]), str(keys["outcome_snapshot_id"]),
            int(str(keys["outcome_snapshot_version"])), str(keys["outcome_snapshot_sha256"]),
            str(sealed["unit_outcome_manifest_root_sha256"]), source, 4, str(new["evaluated_at_wire"]),
        ]))
        assert new["transition_source_manifest_sha256"] == expected
        transition_rows.append([str(old["unit_id"]), int(str(old["unit_version"])), str(old["unit_sha256"]), expected])
    assert after.receipt["transition_root_sha256"] == codec._domain_hash(
        "DAYU_STAGED_MIXED_EVALUATION_V1", codec._canonical(transition_rows),
    )


def evaluate_mixed_outcome(admin: Engine, keys: Row, sealed: Row, monkeypatch: pytest.MonkeyPatch) -> None:
    """按原 SYSTEM 入口完成 Q12/Q10，核对锁冲突回滚、真实 ACK 丢失及无写入重放。"""
    before = _observe(admin, keys)
    sealed_wire = before.snapshot["sealed_wire"]
    assert isinstance(sealed_wire, str) and loads(sealed_wire)["snapshot_state"] == "SEALED"
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with admin.begin() as holder:
            v6._tenant(holder, keys)
            holder.execute(_LOCK_UNIT, keys).one()
            v6._assert_rejected(rr, _STAGE, keys, "40001", "MIXED_EVALUATION_RETRY")
        assert _observe(admin, keys) == before
        commit = rr.dialect.do_commit
        written: Row = {}
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """目标连接实际提交后丢弃确认。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    written.update(writer.execute(_STAGE, keys).mappings().one())
                    assert _observe(admin, keys) == before
            writer.invalidate()
        after = _observe(admin, keys)
        _verify_receipt(admin, keys, before, after, sealed)
        assert {key: value for key, value in after.experiment.items() if key != "physical_version"} == written
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert replay.connection.driver_connection is not backend
            assert dict(replay.execute(_STAGE, keys).mappings().one()) == written
        assert _observe(admin, keys) == after
