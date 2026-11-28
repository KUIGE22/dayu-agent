"""验收原 Q48 物理守卫下已封存取消行的无效果终态。"""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_checkpoint_progression as progression
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_native_buy_execution_fixture import _read_economic_rows
from tests.integration.investment.o28_research_parent import Row

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o28-cancelled-no-effect.sql"
_PIN = "8f84034150e7a8278f30b0111e7663a807fc0db684fe10ac682c5f7b18d9cb6e"
_ENTRY = "close_staged_cancelled_no_effect_v1"
_CALL = text(f"""
    SELECT q.* FROM dayu_platform.{_ENTRY}(
          :tenant_id,:proposal_id,:proposal_version,:proposal_sha256,:line_ordinal,:line_sha256) q
""")
_Q48 = "dayu_platform.unit_arm_continuation_checkpoints"
_PROOF = text("""
    SELECT q.arm_code,q.state,q.row_version,q.consumption_disposition,q.failure_code,
           q.proposal_line_sha256=q41.line_sha256,q.evidence_sha256=t.evidence_sha256,
           q.created_effect_bundle_id,q.last_effect_bundle_id,
           q.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(q),
           q.closed_at>=p.sealed_at,q.created_at=q.closed_at
    FROM dayu_platform.unit_arm_continuation_checkpoints q
    JOIN dayu_platform.trade_proposal_lines q41
      ON (q.tenant_id,q.proposal_id,q.proposal_version,q.proposal_sha256,q.proposal_line_ordinal,q.proposal_line_sha256)
       = (q41.tenant_id,q41.proposal_id,q41.proposal_version,q41.proposal_sha256,q41.line_ordinal,q41.line_sha256)
    JOIN dayu_platform.trade_proposals p
      ON (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256)
       = (q41.tenant_id,q41.proposal_id,q41.proposal_version,q41.proposal_sha256)
    JOIN dayu_platform.treatment_lines t
      ON (t.tenant_id,t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
       = (q41.tenant_id,q41.treatment_line_id,q41.treatment_line_version,q41.treatment_line_sha256)
    WHERE (q.tenant_id,q.unit_id,q.unit_version,q.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
    ORDER BY q.arm_code
""")


def _install(conn: Connection, *, guard_installed: bool) -> None:
    """加载候选和事务失败探针，复用现存的原 Q48 守卫。缺少守卫时加载原归档。"""
    if not guard_installed:
        guard = archive._archived_sql(progression._ARCHIVED_STORAGE_GUARD, progression._ARCHIVED_STORAGE_GUARD_SHA)
        conn.exec_driver_sql(guard.decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            ALTER FUNCTION dayu_platform.guard_q048_storage_v1() OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION dayu_platform.guard_q048_storage_v1()
                FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
            CREATE TRIGGER tr_q048_storage_v1 BEFORE UPDATE OR DELETE ON {_Q48}
                FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1();
            ALTER TABLE {_Q48} ENABLE ALWAYS TRIGGER tr_q048_storage_v1;
        """, execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(f"""
        CREATE FUNCTION dayu_platform.fixture_cancelled_q48_rollback() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $proof$
        BEGIN
            IF NEW.arm_code='A2' AND NEW.state='NO_EFFECT_CLOSED'
               AND current_setting('fixture.cancelled_q48_rollback',true)='on' THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_CANCELLED_Q48_ROLLBACK';
            END IF;
            RETURN NEW;
        END;
        $proof$;
        CREATE TRIGGER zz_fixture_cancelled_q48_rollback BEFORE UPDATE ON {_Q48}
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.fixture_cancelled_q48_rollback();
    """, execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def verify_cancelled_checkpoints(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID,
    lines: tuple[Row, ...], economic: tuple[str, ...], *, guard_installed: bool = False,
) -> None:
    """验证两臂的 Q48 首写、整组回滚和真实提交确认恢复。父键或账本失配时抛异常。"""
    a1, a2 = ({**line, "tenant": tenant} for line in lines)
    assert (a1["arm_code"], a2["arm_code"]) == ("A1", "A2") and a1["unit_id"] == a2["unit_id"]
    tables = (*economic, "dayu_platform.risk_verdicts", "dayu_platform.execution_effect_bundles",
              "dayu_platform.shadow_admission_receipts", "dayu_platform.shadow_orders", "dayu_platform.shadow_order_events",
              "dayu_platform.shadow_reservations", "dayu_platform.shadow_fills", "dayu_platform.shadow_fee_accruals",
              "dayu_platform.shadow_settlement_obligations")
    with admin.begin() as installer:
        _install(installer, guard_installed=guard_installed)
        before = _read_economic_rows(installer, tenant, (*tables, _Q48))
    v6._assert_rejected(app, _CALL, a1, "42501", f"permission denied for function {_ENTRY}")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(executor, _CALL, a1, "25001", "CANCELLED_CHECKPOINT_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, _CALL, {**a1, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        v6._assert_rejected(rr, _CALL, {**a1, "line_sha256": a2["line_sha256"]}, "23514", "CANCELLED_NO_EFFECT_SOURCE_INVALID")
        with pytest.raises(DBAPIError) as aborted, rr.begin() as writer:
            v6._tenant(writer, a1)
            writer.exec_driver_sql("SET LOCAL fixture.cancelled_q48_rollback='on'")
            assert writer.execute(_CALL, a1).mappings().one()["state"] == "NO_EFFECT_CLOSED"
            writer.execute(_CALL, a2).mappings().one()
        v6.runtime._assert_rejection(aborted.value, "23514", "SYNTHETIC_CANCELLED_Q48_ROLLBACK")
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, (*tables, _Q48)) == before

        commit = rr.dialect.do_commit
        retained: list[Row] = []
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(conn: PoolProxiedConnection) -> None:
                """真实提交目标连接后丢弃确认。"""
                commit(conn)
                if conn.driver_connection is backend:
                    raise OSError("synthetic cancelled Q48 COMMIT acknowledgement loss")

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match="synthetic cancelled Q48 COMMIT acknowledgement loss"), writer.begin():
                    v6._tenant(writer, a1)
                    retained.extend(dict(writer.execute(_CALL, line).mappings().one()) for line in (a1, a2))
                    with admin.begin() as reader:
                        assert _read_economic_rows(reader, tenant, (*tables, _Q48)) == before
            writer.invalidate()

        with admin.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert reader.execute(_PROOF, a1).all() == [
                (arm, "NO_EFFECT_CLOSED", 3, "AUDIT_ONLY_CANCELLED", None, True, True, None, None, True, True, True)
                for arm in ("A1", "A2")
            ]
            after = _read_economic_rows(reader, tenant, (*tables, _Q48))
            assert len(after[_Q48]) == len(before[_Q48]) + 2
            assert all(after[table] == before[table] for table in tables)
        with rr.begin() as retry:
            v6._tenant(retry, a1)
            assert retry.connection.driver_connection is not backend
            assert [dict(retry.execute(_CALL, line).mappings().one()) for line in (a1, a2)] == retained
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, (*tables, _Q48)) == after
