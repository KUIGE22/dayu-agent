"""在原生 P1 验证 O49→O26→O49 无槽、无模型、无经济动作的三臂闭合。"""

from datetime import datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_coverage as shared
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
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
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/ineligible-checkpoints.sql"
_PIN = "4f9c8d8d31d677cae08e5e275c7710c7841469f9194a9e5f057ceab7ac7c4c70"
_ENTRY = "close_ineligible_no_effect_checkpoint_v1"
_CALL = text(f"SELECT c.* FROM dayu_platform.{_ENTRY}({treatment._ARGUMENTS}) c")
_ACK = "synthetic O49 checkpoint COMMIT ACK lost"
_INVALID = "INELIGIBLE_BATCH_FINALIZATION_INVALID"
_STATE = "INELIGIBLE_NO_EFFECT_CLOSED"
_RECEIPT = (
    "ineligible_finalization_receipt_id", "ineligible_finalization_receipt_version", "ineligible_finalization_receipt_sha256",
    "ineligible_treatment_root_sha256", "ineligible_proposal_line_root_sha256",
)
_IDENT = (*phase._UNIT_KEY, "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256")
_ARMS = ("Q0", "A1", "A2")
_ROWS = text("""
    SELECT c.* FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE tenant_id=:tenant_id AND unit_id=:unit_id ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
""")
_SOURCE_ROWS = text("""
    SELECT p.arm_code,p.proposal_id,p.proposal_version,p.proposal_sha256,l.line_ordinal,l.line_sha256,
           l.current_quantity,l.proposed_target_quantity
    FROM dayu_platform.trade_proposals p
    JOIN dayu_platform.trade_proposal_lines l USING (tenant_id,proposal_id,proposal_version,proposal_sha256)
    WHERE p.tenant_id=:tenant_id AND l.unit_id=:unit_id
    ORDER BY array_position(ARRAY['Q0','A1','A2'],p.arm_code::text)
""")
_ECONOMIC = text("""
    SELECT
      (SELECT count(*) FROM dayu_platform.shadow_ledger_transactions WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.shadow_ledger_postings WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.shadow_admission_receipts WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.risk_verdicts WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.agent_assessment_execution_evidence WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.model_provider_request_receipts WHERE tenant_id=:tenant_id)
""")
_Row = treatment._Fixture


def install_ineligible_checkpoints_fixture(conn: Connection) -> None:
    """输入已安装阶段一和 O26 回执复核的隔离连接。安装固定摘要，偏差时抛出异常。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _reject(executor: Engine, unit: _Row, state: str, message: str) -> None:
    """在实际事务调用 O49，错误码或数据库消息漂移时抛出断言。"""
    with pytest.raises(DBAPIError) as rejection, executor.begin() as conn:
        v6._tenant(conn, unit)
        conn.execute(_CALL, unit).all()
    shared._assert_error(rejection.value, (state, message))


def _lose_ack(executor: Engine, unit: _Row, monkeypatch: pytest.MonkeyPatch) -> tuple[list[_Row], int]:
    """实际提交原三臂后丢弃 ACK，返回完整行和原连接 PID；未预期错误直接传播。"""
    real_commit = executor.dialect.do_commit
    written: list[_Row] = []
    pid: int | None = None
    with executor.connect() as writer:
        physical = writer.connection.driver_connection

        def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
            """实际提交后对指定连接抛出确认错误，其余连接提交正常。"""
            real_commit(conn)
            if conn.driver_connection is physical:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, unit)
                pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                written.extend(dict(row) for row in writer.execute(_CALL, unit).mappings())
        writer.invalidate()
    assert isinstance(pid, int)
    return written, pid


def _assert_late_insert_rolls_back(admin: Engine, executor: Engine, unit: _Row) -> None:
    """第三个 Q48 插入后抛出受控错误并确认整批回滚，偏差时抛出断言。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION dayu_platform.test_o49_third_checkpoint_failure() RETURNS trigger
            LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
            BEGIN
                IF NEW.arm_code='A2' AND current_setting('test.o49_fail',true)='on' AND 3=(
                    SELECT count(*) FROM dayu_platform.unit_arm_continuation_checkpoints c
                    WHERE (c.tenant_id,c.decision_batch_id,c.unit_id)=(NEW.tenant_id,NEW.decision_batch_id,NEW.unit_id))
                THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='SYNTHETIC_O49_THIRD_INSERT'; END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER test_o49_third_checkpoint_failure AFTER INSERT ON dayu_platform.unit_arm_continuation_checkpoints
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.test_o49_third_checkpoint_failure();
        """, execution_options=archive._NO_PARAMETERS)
    with pytest.raises(DBAPIError) as caught, executor.begin() as conn:
        v6._tenant(conn, unit)
        conn.exec_driver_sql("SET LOCAL test.o49_fail='on'")
        conn.execute(_CALL, unit).all()
    shared._assert_error(caught.value, ("P0001", "SYNTHETIC_O49_THIRD_INSERT"))
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.execute(_ROWS, unit).all() == []


def _assert_exact_parent_fks(conn: Connection, row: _Row) -> None:
    """更换一个根或一条 Q41 摘要时，原 P1 外键拒绝第二行，偏差时抛出断言。"""
    for field, constraint in (
        ("ineligible_treatment_root_sha256", "fk_checkpoint_ineligible_finalization"),
        ("ineligible_proposal_line_root_sha256", "fk_checkpoint_ineligible_finalization"),
        ("proposal_line_sha256", "fk_checkpoint_proposal_line"),
    ):
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(text("""
                INSERT INTO dayu_platform.unit_arm_continuation_checkpoints
                SELECT (jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,
                    to_jsonb(dayu_platform._ineligible_checkpoint_expected_v1(b,u,l,b.ineligible_finalized_at))
                    ||jsonb_build_object(CAST(:field AS text),repeat('f',64)))).*
                FROM dayu_platform.quant_decision_batches b
                JOIN dayu_platform.quant_experiment_units u USING (
                    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    decision_batch_id,decision_batch_version,decision_batch_sha256)
                JOIN dayu_platform.trade_proposal_lines l USING (
                    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256)
                WHERE (l.tenant_id,l.unit_id,l.unit_version,l.arm_code)=(:tenant_id,:unit_id,:unit_version,'Q0')
            """), {**row, "field": field})
        assert isinstance(rejected.value.orig, ForeignKeyViolation)
        assert rejected.value.orig.diag.constraint_name == constraint


def _expected_uuid(label: str, row: _Row) -> UUID:
    """独立用 Python 复算命名空间、规范键和 UUIDv5，字段类型偏差时抛断言。"""
    values: list[JsonValue] = []
    for name in (*_IDENT, *_RECEIPT):
        value = row[name]
        assert isinstance(value, (UUID, int, str))
        values.append(str(value) if isinstance(value, UUID) else value)
    return uuid5(uuid5(NAMESPACE_URL, label), codec._canonical(values).decode())


def _assert_durable(conn: Connection, unit: _Row, written: list[_Row], batch: _Row) -> None:
    """逐行核对 Q13/Q41 和原 Q48；证明资格、两个根、三臂及无模型形状。"""
    assert [dict(row) for row in conn.execute(_ROWS, unit).mappings()] == written
    assert len({row["checkpoint_sha256"] for row in written}) == 3
    assert len({row["closed_at"] for row in written}) == 1
    assert tuple(row["arm_code"] for row in written) == _ARMS
    for row, line in zip(written, conn.execute(_SOURCE_ROWS, unit), strict=True):
        assert tuple(row[name] for name in (
            "arm_code", "proposal_id", "proposal_version", "proposal_sha256", "proposal_line_ordinal", "proposal_line_sha256",
        )) == tuple(line[:6])
        assert line.current_quantity == line.proposed_target_quantity
        assert all(row[name] == batch[name] for name in _RECEIPT)
        assert all(row[name] == unit[name] for name in ("eligibility_result", *treatment._BATCH_ELIGIBILITY))
        assert (row["state"], row["checkpoint_version"], row["supersession_version"], row["row_version"]) == (_STATE, 1, 0, 0)
        assert all(value is None for name, value in row.items()
                   if name.startswith(("created_", "last_", "evidence_")) and name != "created_at")
        assert all(row[name] is None for name in ("assessment_execution_evidence_id", "consumption_disposition", "failure_code"))
        assert isinstance(stamp := row["created_at"], datetime) and isinstance(finalized := batch["ineligible_finalized_at"], datetime)
        assert row["closed_at"] == stamp >= finalized
        assert row["checkpoint_id"] == _expected_uuid("DAYU_INELIGIBLE_CHECKPOINT_NS", row)
        assert row["execution_window_id"] == _expected_uuid("DAYU_INELIGIBLE_EXECUTION_WINDOW_NS", row)


def test_o49_closes_exact_native_q13_receipt_for_all_arms_and_replays_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """经阶段一、O26 真封存、阶段二提交及独立连接，验收原生无模型闭合。"""
    admin, app = shadow_v6_candidate_pg
    shared.ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        treatment.install_ineligible_treatment_fixture(conn)
        proposal.install_ineligible_proposals_fixture(conn)
        install_ineligible_checkpoints_fixture(conn)
    unit, last = treatment._seed(admin)
    _reject(app, unit, "42501", f"permission denied for function {_ENTRY}")
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        assert conn.execute(text("""
            UPDATE dayu_platform.baseline_allocation_batches
            SET state='SEALED',row_version=1,sealed_at=created_at
            WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
        """), last).rowcount == 1
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(executor, unit, "25001", "INELIGIBLE_CHECKPOINT_REQUIRES_REPEATABLE_READ")
        with rr.begin() as conn:
            v6._tenant(conn, unit)
            assert len(conn.execute(treatment._CALL, unit).all()) == 3
        _reject(rr, unit, "23514", _INVALID)
        with rr.begin() as conn:
            v6._tenant(conn, unit)
            assert len(conn.execute(proposal._CALL, unit).all()) == 3
        _reject(rr, {**unit, "unit_sha256": "f" * 64}, "23514", _INVALID)
        with admin.begin() as conn:
            v6._tenant(conn, unit)
            batch = cas.population._read_batch_projection(conn, unit)
            assert batch["ineligible_finalization_state"] == "SEALED" and all(batch[key] is not None for key in _RECEIPT)
            side_effects = treatment._effects(conn, unit)
            assert side_effects == (0, 0, 0, 3, 3, 0, 0, 3, 3)
            assert conn.execute(_ECONOMIC, unit).one() == (0, 0, 0, 0, 0, 0)
            _assert_exact_parent_fks(conn, unit)
        _assert_late_insert_rolls_back(admin, rr, unit)
        written, first_pid = _lose_ack(rr, unit, monkeypatch)
        with rr.begin() as observer:
            v6._tenant(observer, unit)
            assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != first_pid
            assert [dict(row) for row in observer.execute(_CALL, unit).mappings()] == written
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        _assert_durable(conn, unit, written, batch)
        assert cas.population._read_batch_projection(conn, unit) == batch
        assert cas._read(conn, cas._UNIT, unit) == {key: value for key, value in unit.items() if key != "tenant"}
        assert treatment._effects(conn, unit) == (*side_effects[:5], 3, *side_effects[6:])
        assert conn.execute(_ECONOMIC, unit).one() == (0, 0, 0, 0, 0, 0)
        with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.unit_arm_continuation_checkpoints SET row_version=row_version+1
                WHERE tenant_id=:tenant_id AND unit_id=:unit_id
            """), unit)
        shared._assert_error(immutable.value, ("55000", "SHADOW_REQUEST_IMMUTABLE"))
