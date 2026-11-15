"""在已封存的同批结果上验证 Q12 与 Q10 的原生最终迁移。"""

from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_native_sealed_outcome_views as views
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-buy-veto-evaluation.sql"
_PIN = "c405161bd372cc9fd57613499cfb1766bc01b3d38e89dee90f0332aa53f106db"
_ENTRY = "stage_buy_veto_evaluation_v1"
_CALL = text(f"SELECT e.* FROM dayu_platform.{_ENTRY}({ingress._CUT_ARGS}) e")
_READ_ENTRY = "read_evaluated_buy_veto_outcome_v1"
_READ = text(f"SELECT s.* FROM dayu_platform.{_READ_ENTRY}({ingress._CUT_ARGS}) s")
_SOURCE_INVALID = "BUY_VETO_EVALUATION_SOURCE_INVALID"
_ACK = "synthetic BUY/VETO evaluation commit acknowledgement loss"
_EXPERIMENT_SCOPE = "tenant_id,experiment_id,experiment_version,experiment_config_sha256"
_XID = text(f"""
    SELECT e.xmin::text::bigint,u.xmin::text::bigint
    FROM dayu_platform.quant_experiments e
    JOIN dayu_platform.quant_experiment_units u USING ({_EXPERIMENT_SCOPE})
    WHERE ({_EXPERIMENT_SCOPE},u.unit_id,u.unit_version,u.unit_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:unit_id,:unit_version,:unit_sha256)
""")
_RETAINED = text(f"""
    SELECT to_jsonb(s)::text FROM dayu_outcome_held.buy_veto_evaluation_v1 s
    WHERE ({_EXPERIMENT_SCOPE})=(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")
_LOCK_A2 = text(f"""
    SELECT checkpoint_id FROM dayu_platform.unit_arm_continuation_checkpoints
    WHERE ({_EXPERIMENT_SCOPE},unit_id,unit_version,unit_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:unit_id,:unit_version,:unit_sha256)
      AND arm_code='A2' FOR UPDATE
""")
_UNIT_ID = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
    "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256",
    "candidate_id", "security_id", "horizon_id",
)
_SOURCE_CUT = (
    "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256", "evaluation_version",
    "unit_outcome_manifest_root_sha256", "cost_set_id", "cost_set_version", "cost_set_sha256",
    "frozen_materialized_unit_manifest_root_sha256",
)
_ARM_RESULT = ("arm_code", "arm_id", "outcome_sha256", "itt_state", "missing_reason")
_Q56 = text(f"""
    SELECT {",".join(_ARM_RESULT)} FROM dayu_platform.unit_outcomes
    WHERE ({_EXPERIMENT_SCOPE},outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,
           unit_id,unit_version,unit_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256,:unit_id,:unit_version,:unit_sha256)
    ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
""")
_COST_READBACK = text("""
    SELECT r.sealed_cost_set IS NOT DISTINCT FROM m,r.sealed_cost_entry IS NOT DISTINCT FROM e,
           r.cost_knowledge_cut IS NOT DISTINCT FROM c
    FROM dayu_outcome_held.buy_veto_evaluation_v1 r
    JOIN dayu_platform.model_cost_sets m
      ON (m.tenant_id,m.cost_set_id,m.cost_set_version,m.cost_set_sha256)
         =(r.tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256)
    JOIN dayu_platform.model_cost_set_entries e
      ON (e.tenant_id,e.cost_set_id,e.cost_set_version,e.cost_set_sha256)
         =(m.tenant_id,m.cost_set_id,m.cost_set_version,m.cost_set_sha256)
    JOIN dayu_platform.model_cost_knowledge_cuts c
      ON (c.tenant_id,c.cost_knowledge_cut_id,c.cost_knowledge_cut_version,c.cost_knowledge_cut_sha256)
         =(m.tenant_id,m.cost_knowledge_cut_id,m.cost_knowledge_cut_version,m.cost_knowledge_cut_sha256)
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")


def install_held_buy_veto_evaluation_fixture(conn: Connection) -> None:
    """装载与原封存器同库的迁移候选。

    Args:
        conn: 已安装原生 Q53/Q56 写入器的隔离管理事务。
    Returns:
        无。
    Raises:
        AssertionError: SQL 字节偏离冻结身份。
        DBAPIError: 候选权限或数据库先决条件不满足。
    """
    conn.exec_driver_sql(codec._pinned(final._UNIT_OUTCOME_SOURCE, final._UNIT_OUTCOME_PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
    views._install_literal_views(conn)


def _observe(admin: Engine, keys: Row, *, writer_pid: int | None = None) -> tuple[Row, Row, tuple[int, int], str | None]:
    """按完整键独立读取两份状态、物理版本和冻结回执。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        if writer_pid is not None:
            assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != writer_pid
        experiment = cas._read(conn, cas._EXPERIMENT, keys)
        unit = cas._read(conn, cas._UNIT, keys)
        experiment_xid, unit_xid = conn.execute(_XID, keys).one()
        receipt = conn.execute(_RETAINED, keys).scalar_one_or_none()
    return experiment, unit, (experiment_xid, unit_xid), receipt


def assert_buy_veto_evaluation_waits_for_sealed_outcome(admin: Engine, app: Engine, keys: Row) -> None:
    """验证草稿和未封存截点无权推进实验及单元。

    Args:
        admin: 独占合成库管理引擎。
        app: 正常受限应用引擎。
        keys: 真实当前实验、单元和未封存 Q53 的完整定位。
    Returns:
        无。
    Raises:
        AssertionError: 角色拒绝或失败后的状态与预期不符。
    """
    before = _observe(admin, keys)
    assert (before[0]["state"], before[1]["unit_state"], before[3]) == ("FROZEN", "OUTCOME_PENDING", None)
    v6._assert_rejected(app, _CALL, keys, "42501", f"permission denied for function {_ENTRY}")
    v6._assert_rejected(app, _READ, keys, "42501", f"permission denied for function {_READ_ENTRY}")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _CALL, keys, "23514", _SOURCE_INVALID)
        v6._assert_rejected(rr, _READ, keys, "23514", _SOURCE_INVALID)
    assert _observe(admin, keys) == before


def _wire(row: Row, fields: tuple[str, ...]) -> list[JsonValue]:
    """投影验收所需的 UUID、字符串及整数为原生摘要前像。"""
    values: list[JsonValue] = []
    for field in fields:
        value = row[field]
        assert value is None or isinstance(value, (UUID, int, str))
        values.append(str(value) if isinstance(value, UUID) else value)
    return values


def _commit_and_recover(admin: Engine, rr: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch) -> tuple[Row, int]:
    """先验证外层回滚，再以实际提交后的确认丢失验证重放。"""
    before = _observe(admin, keys)
    with rr.begin() as trial:
        v6._tenant(trial, keys)
        with trial.begin_nested() as scratch:
            assert trial.execute(_CALL, keys).mappings().one()["state"] == "EVALUATED"
            assert _observe(admin, keys, writer_pid=trial.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()) == before
            scratch.rollback()
    assert _observe(admin, keys) == before

    commit = rr.dialect.do_commit
    receipt: Row = {}
    pid: int | None = None
    with rr.connect() as writer:
        backend = writer.connection.driver_connection

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """对目标物理连接先完成 COMMIT，再模拟确认丢失。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, keys)
                pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                assert type(pid) is int
                receipt.update(writer.execute(_CALL, keys).mappings().one())
                assert _observe(admin, keys, writer_pid=pid) == before
        writer.invalidate()
    assert type(pid) is int and receipt
    return receipt, pid


def evaluate_held_buy_veto_fixture(
    admin: Engine, app: Engine, keys: Row, common: Row, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """由实库 Q53/Q56 触发一次配对迁移并从新连接回读。

    Args:
        admin: 独占合成库管理引擎。
        app: 原生封存视图的受限应用登录。
        keys: 同批实验、单元和截点的完整键。
        common: 已独立核验的最终 Q53 整行。
        monkeypatch: 仅在准确客户端注入提交确认丢失。
    Returns:
        无。
    Raises:
        AssertionError: 实库父链、原子状态迁移、清单或重放有偏差。
        DBAPIError: SYSTEM 原生调用或约束拒绝。
    """
    before = _observe(admin, keys)
    assert (before[0]["state"], before[1]["unit_state"], before[3]) == ("FROZEN", "OUTCOME_PENDING", None)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(executor, _CALL, keys, "25001", "BUY_VETO_EVALUATION_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, _CALL, {**keys, "tenant_id": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with admin.begin() as blocker:
            v6._tenant(blocker, keys)
            assert isinstance(blocker.execute(_LOCK_A2, keys).scalar_one(), UUID)
            v6._assert_rejected(rr, _CALL, keys, "40001", "BUY_VETO_EVALUATION_RETRY")
            assert _observe(admin, keys) == before
        result, pid = _commit_and_recover(admin, rr, keys, monkeypatch)
        after = _observe(admin, keys, writer_pid=pid)
        with admin.begin() as blocker, rr.begin() as replay:
            v6._tenant(blocker, keys)
            assert isinstance(blocker.execute(_LOCK_A2, keys).scalar_one(), UUID)
            replay.exec_driver_sql("SET LOCAL statement_timeout='10s'")
            v6._tenant(replay, keys)
            assert replay.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
            assert dict(replay.execute(_CALL, keys).mappings().one()) == result
        v6._assert_rejected(rr, _CALL, {**keys, "outcome_snapshot_sha256": "0" * 64},
                            "23505", "BUY_VETO_EVALUATION_SOURCE_CONFLICT")
        v6._assert_rejected(rr, _READ, {**keys, "outcome_snapshot_sha256": "0" * 64}, "23514", _SOURCE_INVALID)
        with rr.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(reader, keys)
            assert dict(reader.execute(_READ, keys).mappings().one()) == common
    assert _observe(admin, keys) == after
    experiment, unit, xids, retained = after
    assert type(previous_version := before[0]["row_version"]) is int
    assert experiment == result == {**before[0], "state": "EVALUATED", "row_version": previous_version + 1}
    assert all(now != old for now, old in zip(xids, before[2], strict=True))
    assert retained is not None
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        assert dict(conn.execute(publication._ROW, keys).mappings().one()) == common
        assert conn.execute(_COST_READBACK, {**keys, **common}).one() == (True, True, True)
        outcomes = [dict(row) for row in conn.execute(_Q56, keys).mappings()]
    assert [row["arm_code"] for row in outcomes] == ["Q0", "A1", "A2"]
    preimage: list[JsonValue] = [
        _wire(before[1], _UNIT_ID),
        ["OUTCOME_PENDING", 3, _wire(before[1], ("transition_source_manifest_sha256",))[0],
         "EVALUATED", 4, "OUTCOME_COMPLETION"],
        _wire({**common, **{_SOURCE_CUT[-1]: before[0][_SOURCE_CUT[-1]]}}, _SOURCE_CUT),
        [_wire(outcome, _ARM_RESULT) for outcome in outcomes],
    ]
    digest = codec._domain_hash("DAYU_STAGED_BUY_VETO_EVALUATION_V1", codec._canonical(preimage))
    assert isinstance(evaluated := unit["evaluated_at"], datetime)
    assert isinstance(sealed := common["sealed_at"], datetime) and evaluated >= sealed
    assert unit == {**before[1], "unit_state": "EVALUATED", "row_version": 4, "evaluated_at": evaluated,
                    "last_transition_source_kind": "OUTCOME_COMPLETION", "transition_source_manifest_sha256": digest}
    with app.begin() as conn:
        v6._tenant(conn, keys)
        assert views._read_child_counts(conn, sealed_views=True) == (3, 3, 3, 1, 3, 16)
    with app.begin() as conn:
        v6._tenant(conn, {**keys, "tenant": uuid4()})
        assert views._read_child_counts(conn, sealed_views=True) == (0,) * 6
