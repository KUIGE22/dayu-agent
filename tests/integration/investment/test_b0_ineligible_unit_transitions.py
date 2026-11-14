"""用原生 Q12、Q13 和三臂 Q48 验证 O10 两次推进及独立 ACK 恢复。"""

from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_coverage as shared
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_ineligible_checkpoints as checkpoint
from tests.integration.investment import test_b0_ineligible_proposal_finalization as proposal
from tests.integration.investment import test_b0_ineligible_treatment_lines as treatment
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/ineligible-unit-transitions.sql"
_PIN = "3b538a60d22842def8387930651a44ec93834bf7f7f89769c45fe5d1912bafab"
_ENTRY = "advance_quant_experiment_unit_v1"
_CALL = text(f"""
    SELECT u.* FROM dayu_platform.{_ENTRY}(
        {treatment._ARGUMENTS},:expected_state,:expected_version,CAST(:expected_manifest AS character(64))) u
""")
_ACK = "synthetic O10 transition COMMIT ACK lost"
_INVALID = ("23514", "UNIT_TRANSITION_SOURCE_INVALID")
_Row = treatment._Fixture


def install_ineligible_unit_transitions_fixture(conn: Connection) -> None:
    """为已安装 O26 和 O49 的隔离连接安装固定摘要 O10，字节偏差时失败。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _advance_params(row: _Row) -> _Row:
    """从完整 Q12 前像提取状态、版本及来源摘要，调用方须传入持久化前像。"""
    return {
        **row,
        "tenant": row["tenant_id"],
        "expected_state": row["unit_state"],
        "expected_version": row["row_version"],
        "expected_manifest": row["transition_source_manifest_sha256"],
    }


def _reject(executor: Engine, params: _Row, diagnostic: tuple[str, str] = _INVALID) -> None:
    """用独立事务验证指定参数被拒绝，诊断或返回有漂移时失败。"""
    with pytest.raises(DBAPIError) as caught, executor.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(_CALL, params).all()
    shared._assert_error(caught.value, diagnostic)


def _lose_ack_and_read(executor: Engine, before: _Row, monkeypatch: pytest.MonkeyPatch) -> _Row:
    """真实提交 Q12 再丢弃确认，用新的连接按旧参数恢复，结果不相等时失败。"""
    params = _advance_params(before)
    real_commit = executor.dialect.do_commit
    first_pid: int | None = None
    written: _Row | None = None
    with executor.connect() as writer:
        physical = writer.connection.driver_connection

        def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
            """对指定连接真实提交后抛出模拟确认异常。"""
            real_commit(conn)
            if conn.driver_connection is physical:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, params)
                first_pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                written = dict(writer.execute(_CALL, params).mappings().one())
        writer.invalidate()
    assert isinstance(first_pid, int) and written is not None
    with executor.begin() as reader:
        v6._tenant(reader, params)
        assert reader.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != first_pid
        assert dict(reader.execute(_CALL, params).mappings().one()) == written
    return written


def _values(row: _Row, keys: tuple[str, ...]) -> list[JsonValue]:
    """把 SQL 行中的指定键转换为摘要原始值，非规范类型触发断言。"""
    result: list[JsonValue] = []
    for key in keys:
        value = row[key]
        assert isinstance(value, (UUID, str, int))
        result.append(str(value) if isinstance(value, UUID) else value)
    return result


def _assert_transition(
    before: _Row, after: _Row, batch: _Row, checkpoints: list[_Row], next_state: str, source_kind: str,
) -> None:
    """独立用 Python 重编码已指定来源并核对完整 Q12 后像，发现漂移时失败。"""
    typed_source: list[JsonValue] = ["INELIGIBLE_WITH_REASON"]
    if checkpoints:
        lines: list[JsonValue] = [
            _values(row, (
                "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256",
                "proposal_id", "proposal_version", "proposal_sha256", "proposal_line_ordinal", "proposal_line_sha256",
                "checkpoint_id", "checkpoint_version", "checkpoint_sha256",
            ))
            for row in checkpoints
        ]
        typed_source = [*_values(batch, checkpoint._RECEIPT), lines]
    assert isinstance(prior_version := before["row_version"], int)
    preimage: list[JsonValue] = [
        _values(before, (*treatment.phase._UNIT_KEY, "unit_ordinal")),
        [*_values(before, ("unit_state", "row_version", "transition_source_manifest_sha256")),
         next_state, prior_version + 1, source_kind],
        _values(batch, ("unit_manifest_root_sha256", "slot_manifest_root_sha256", "expected_unit_count",
                        "eligible_unit_count", "ineligible_unit_count", "expected_slot_count")),
        _values(before, ("eligibility_result", *treatment._BATCH_ELIGIBILITY)),
        typed_source,
    ]
    assert after == {
        **{key: value for key, value in before.items() if key != "tenant"},
        "unit_state": next_state,
        "row_version": prior_version + 1,
        "last_transition_source_kind": source_kind,
        "transition_source_manifest_sha256": codec._domain_hash(
            "DAYU_O10_INELIGIBLE_UNIT_TRANSITION_V1", codec._canonical(preimage),
        ),
    }


def _alter_checkpoint(conn: Connection, unit: _Row) -> None:
    """改动一条隔离 Q48 摘要，调用事务负责回滚，写入数异常则失败。"""
    conn.exec_driver_sql("""
        ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints
        DISABLE TRIGGER ineligible_checkpoint_no_change_v1
    """)
    assert conn.execute(text("""
        UPDATE dayu_platform.unit_arm_continuation_checkpoints SET checkpoint_sha256=repeat('f',64)
        WHERE tenant_id=:tenant_id AND unit_id=:unit_id AND arm_code='A2'
    """), unit).rowcount == 1


def test_o10_advances_only_from_native_typed_sources_and_recovers_both_ack_losses(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原生 C12/C13、O49/O26/O49、双 ACK 和拒绝路径的合成回归。"""
    admin, app = shadow_v6_candidate_pg
    shared.ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        treatment.install_ineligible_treatment_fixture(conn)
        proposal.install_ineligible_proposals_fixture(conn)
        checkpoint.install_ineligible_checkpoints_fixture(conn)
        install_ineligible_unit_transitions_fixture(conn)
    unit, last = treatment._seed(admin)
    _reject(app, _advance_params(unit), ("42501", f"permission denied for function {_ENTRY}"))
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        original_batch = cas.population._read_batch_projection(conn, unit)
        assert conn.execute(text("""
            UPDATE dayu_platform.baseline_allocation_batches
            SET state='SEALED',row_version=1,sealed_at=created_at
            WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
        """), last).rowcount == 1
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(executor, _advance_params(unit), ("25001", "UNIT_TRANSITION_REQUIRES_REPEATABLE_READ"))
        _reject(rr, {**_advance_params(unit), "expected_manifest": "f" * 64})
        _reject(rr, {**_advance_params(unit), "unit_sha256": "f" * 64})
        decided = _lose_ack_and_read(rr, unit, monkeypatch)
        _assert_transition(unit, decided, original_batch, [], "DECIDED", "INELIGIBLE_DECISION")
        _reject(rr, {**_advance_params(unit), "expected_manifest": "f" * 64})
        _reject(rr, _advance_params(decided))
        with rr.begin() as conn:
            v6._tenant(conn, unit)
            assert len(conn.execute(treatment._CALL, unit).all()) == 3
            assert len(conn.execute(proposal._CALL, unit).all()) == 3
        _reject(rr, _advance_params(decided))
        with rr.begin() as conn:
            v6._tenant(conn, unit)
            checkpoints = [dict(row) for row in conn.execute(checkpoint._CALL, unit).mappings()]
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, unit)
            sealed_batch = cas.population._read_batch_projection(conn, unit)
            # 保存点回滚合成坏行与测试用 DDL，拒绝必须发生在 O10 的重算处。
            with pytest.raises(DBAPIError) as drift, conn.begin_nested():
                _alter_checkpoint(conn, unit)
                conn.execute(text("""
                    SELECT dayu_platform._ineligible_unit_checkpoint_manifest_v1(u,b)
                    FROM dayu_platform.quant_experiment_units u
                    JOIN dayu_platform.quant_decision_batches b USING (
                        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                        decision_batch_id,decision_batch_version,decision_batch_sha256)
                    WHERE (u.tenant_id,u.unit_id) = (:tenant_id,:unit_id)
                """), unit).one()
            shared._assert_error(drift.value, _INVALID)
        pending = _lose_ack_and_read(rr, decided, monkeypatch)
        _assert_transition(decided, pending, sealed_batch, checkpoints, "OUTCOME_PENDING", "CHECKPOINT_COMPLETION")
        _reject(rr, {**_advance_params(decided), "expected_manifest": "f" * 64})
        _reject(rr, _advance_params(unit))
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        assert cas._read(conn, cas._UNIT, unit) == pending
        assert cas.population._read_batch_projection(conn, unit) == sealed_batch
        assert [dict(row) for row in conn.execute(checkpoint._ROWS, unit).mappings()] == checkpoints
        assert conn.execute(checkpoint._ECONOMIC, unit).one() == (0, 0, 0, 0, 0, 0)
