"""用真实 BUY 和 SELL 单元及原 QPOP 守卫装配合成共同截面。"""

from hashlib import sha256
from uuid import UUID

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.o28_research_parent import Row

_COUNT = 2
_UNIT_CHECKPOINT_KEY = " AND ".join(f"c.{column}=:{column}" for column in phase._UNIT_KEY)
_UNIT_EFFECT_KEY = " AND ".join(f"e.{column}=:{column}" for column in phase._UNIT_KEY)
_EXPERIMENT_KEY = " AND ".join(f"{column}=:{column}" for column in phase._EXPERIMENT_KEY)
_BATCH_ROWS = text(f"""
    SELECT * FROM dayu_platform.quant_decision_batches WHERE {_EXPERIMENT_KEY}
    ORDER BY decision_batch_id,decision_batch_version FOR UPDATE
""")
_SLOTS = text(f"""
    SELECT arm_code FROM dayu_platform.quant_decision_slots WHERE {population._UNIT_KEY} ORDER BY arm_code
""")
_ADMISSION = text(f"""
    SELECT e.effect_bundle_sha256 FROM dayu_platform.execution_effect_bundles e
    WHERE {_UNIT_EFFECT_KEY} AND e.arm_code='Q0' AND e.effect_kind='ADMISSION'
""")
_TERMINAL = text(f"""
    SELECT c.checkpoint_sha256,e.effect_bundle_sha256
    FROM dayu_platform.unit_arm_continuation_checkpoints c
    JOIN dayu_platform.execution_effect_bundles e
      ON (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
       = (c.tenant_id,c.last_effect_bundle_id,c.last_effect_bundle_version,c.last_effect_bundle_sha256)
    WHERE {_UNIT_CHECKPOINT_KEY} AND c.arm_code='Q0' AND c.state='SETTLED'
      AND c.failure_code IS NULL AND c.closed_at IS NOT NULL AND e.effect_kind=:terminal_kind
""")
_FREEZE = text(f"""
    UPDATE dayu_platform.quant_experiments SET state='FROZEN',row_version=row_version+1,
        sealed_at=clock_timestamp(),frozen_materialized_unit_count=:materialized_unit_count,
        frozen_materialized_unit_manifest_root_sha256=:materialized_unit_manifest_root_sha256
    WHERE {_EXPERIMENT_KEY} AND state='RUNNING'
      AND frozen_materialized_unit_count IS NULL AND frozen_materialized_unit_manifest_root_sha256 IS NULL
    RETURNING frozen_materialized_unit_count,frozen_materialized_unit_manifest_root_sha256
""")


def _transition_digest(source: str, *digests: str) -> str:
    """参数为转换来源及原生摘要，返回夹具清单 SHA，摘要宽度异常时抛断言。"""
    assert all(len(digest) == 64 for digest in digests)
    frame = codec._canonical([source, *digests])
    return sha256(b"DAYU_SYNTHETIC_PROTECTED_CUT_UNIT_TRANSITION_V1\n" + frame).hexdigest()


def _advance_member(conn: Connection, unit: Row, terminal_kind: str) -> None:
    """参数为完整 Q12 键和闭环效果种类，完成 C12 两步 CAS，证据或状态不合时抛异常。"""
    assert tuple(conn.execute(_SLOTS, unit).scalars()) == ("Q0",)
    admission_sha = conn.execute(_ADMISSION, unit).scalar_one()
    checkpoint_sha, terminal_sha = conn.execute(_TERMINAL, {**unit, "terminal_kind": terminal_kind}).one()
    assert isinstance(admission_sha, str) and isinstance(checkpoint_sha, str) and isinstance(terminal_sha, str)
    before = cas._read(conn, cas._UNIT, unit)
    assert (before["unit_state"], before["row_version"], before["eligibility_result"]) == ("ELIGIBLE", 1, "ELIGIBLE")
    decision = cas._unit_step("DECIDED", "ELIGIBLE_DECISION", 2)
    decision["transition_source_manifest_sha256"] = _transition_digest("ELIGIBLE_DECISION", admission_sha)
    decided = cas._cas(conn, cas._UNIT, before, decision)
    assert decided is not None
    completion = cas._unit_step("OUTCOME_PENDING", "CHECKPOINT_COMPLETION", 3)
    completion["transition_source_manifest_sha256"] = _transition_digest(
        "CHECKPOINT_COMPLETION", checkpoint_sha, terminal_sha,
    )
    assert cas._cas(conn, cas._UNIT, decided, completion) is not None


def freeze_protected_shared_cut_population(conn: Connection, *, buy: Row, sell: Row) -> Row:
    """按原 C10/C12/C13 和 QPOP 冻结实际双单元人口，供 Q53 DRAFT 构造。

    Args:
        conn: 独占合成库的管理事务，调用前须持久化两条真实 Q0 终态。
        buy: 原 O15 BUY 义务携带的完整 Q12 键。
        sell: 受保护 SELL 风险结果携带的完整 Q12 键。

    Returns:
        原生 QPOP 清单根和精确单元数，字段名与 Q53 DRAFT 一致。

    Raises:
        AssertionError: 两个单元、批次或实际终点超出夹具边界时抛出。
        SQLAlchemyError: 原守卫安装、原生父链读取或状态更新失败时传播。
    """
    experiment = {column: buy[column] for column in phase._EXPERIMENT_KEY}
    assert experiment == {column: sell[column] for column in phase._EXPERIMENT_KEY}
    assert buy["unit_id"] != sell["unit_id"] and buy["decision_batch_id"] != sell["decision_batch_id"]
    tenant = experiment["tenant_id"]
    assert isinstance(tenant, UUID)
    phase.snapshots._set_tenant(conn, tenant)
    for path, pin in (
        *((cas._FIXTURE / name, digest) for name, digest in cas._SOURCES),
        (batch_guard._SOURCE, batch_guard._SOURCE_SHA256),
        *((population._FIXTURE / name, digest) for name, digest in population._FILES),
    ):
        conn.exec_driver_sql(codec._pinned(path, pin).decode(), execution_options=archive._NO_PARAMETERS)

    assert conn.execute(text(f"""
        SELECT state FROM dayu_platform.quant_experiments WHERE {_EXPERIMENT_KEY} FOR UPDATE
    """), experiment).scalar_one() == "RUNNING"
    batches: list[Row] = [dict(row) for row in conn.execute(_BATCH_ROWS, experiment).mappings()]
    assert {tuple(row[key] for key in phase._BATCH_KEY) for row in batches} == {
        tuple(unit[key] for key in phase._BATCH_KEY) for unit in (buy, sell)
    }
    members = population._members(conn, experiment)
    assert {tuple(row[key] for key in phase._UNIT_KEY) for row in members} == {
        tuple(unit[key] for key in phase._UNIT_KEY) for unit in (buy, sell)
    }
    for batch in batches:
        assert (batch["input_state"], batch["input_row_version"], batch["execution_state"],
                batch["execution_row_version"]) == ("MATERIALIZING", 0, "OPEN", 0)
        batch_guard._write_projection(conn, batch, batch_guard._COMPLETE)

    _advance_member(conn, buy, "SETTLEMENT")
    _advance_member(conn, sell, "FILL")
    # 每批只执行真实 Q0，原 QPOP 允许按失败关闭其余未执行槽。
    for batch in batches:
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        closed = batch_guard._write_projection(conn, batch, {
            **batch_guard._execution_close(True), "execution_failure_code": "SYNTHETIC_PEER_SLOTS_NOT_EXECUTED",
            "execution_closed_at": stamp,
        })
        frozen = batch_guard._write_projection(conn, closed, {**batch_guard._FREEZE, "sealed_at": stamp})
        assert (frozen["input_state"], frozen["execution_state"]) == ("FROZEN", "FAILED_CLOSED")

    members = population._members(conn, experiment)
    assert len(members) == _COUNT and all(row["unit_state"] == "OUTCOME_PENDING" for row in members)
    root = conn.execute(cas._SQL_ROOT, experiment).scalar_one()
    assert isinstance(root, str) and root == population._root(experiment, members)
    manifest: Row = {"materialized_unit_count": len(members), "materialized_unit_manifest_root_sha256": root}
    assert tuple(conn.execute(_FREEZE, {**experiment, **manifest}).one()) == (len(members), root)
    conn.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_experiment_population_frozen_exact IMMEDIATE")
    return manifest
