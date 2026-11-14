"""用实际 O49/Q65 验证三臂原生 O26 提案和 Q13 封存。"""

from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.native_proposal_constructor import PopulationLineInputV1, construct_proposal_v1
from tests.integration.investment import test_b0_common_outcome_coverage as shared
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_ineligible_treatment_lines as o49
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_reservation_runtime as baseline
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/ineligible-proposal-finalization.sql"
_PIN = "db0348bb96f46e86e2242507c1ea814f0574e3d771b8da756e88a1e822c5da11"
_CALL = text("""
    SELECT p.* FROM dayu_platform.seal_ineligible_trade_proposals_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64))
    ) p
""")
_ACK = "synthetic O26 finalization acknowledgement loss"
_SCOPE = (*genesis._IDENTITY, *phase._BATCH_KEY[4:], "baseline_allocation_batch_id","baseline_version","baseline_sha256")
_Row = o49._Fixture


def install_ineligible_proposals_fixture(conn: Connection) -> None:
    """安装经 SHA-256 固定的 O26 全不合格候选。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _reject(executor: Engine, keys: _Row, state: str, primary: str) -> None:
    """通过独立事务调用并核对拒绝。"""
    with pytest.raises(DBAPIError) as error, executor.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).all()
    shared._assert_error(error.value, (state, primary))


def _assert_c0_proposal(conn: Connection, header: c0.FixtureRow, unit: _Row) -> None:
    """用独立 Python C0 算法复验全部提案与行摘要。"""
    line = dict(conn.execute(text("""
        SELECT l.* FROM dayu_platform.trade_proposal_lines l
        WHERE (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256)
            =(:tenant_id,:proposal_id,:proposal_version,:proposal_sha256)
    """), header).mappings().one())
    treatment = dict(conn.execute(text("""
        SELECT * FROM dayu_platform.treatment_lines
        WHERE (tenant_id,treatment_line_id,treatment_line_version)=(:tenant_id,:treatment_line_id,:treatment_line_version)
    """), line).mappings().one())
    config = dict(conn.execute(text("""
        SELECT b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256,
            b.baseline_input_artifact_content_sha256 AS portfolio_snapshot_sha256,l.lot_size,p.risk_t1_fallback_sha256 AS risk_policy_sha256
        FROM dayu_platform.baseline_allocation_lines l JOIN dayu_platform.baseline_allocation_batches b
          USING (tenant_id,baseline_allocation_batch_id,baseline_version,baseline_sha256)
        JOIN dayu_platform.quant_policy_snapshots p USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,l.line_ordinal)
            =(:tenant_id,:baseline_allocation_batch_id,:baseline_version,:baseline_sha256,:baseline_line_ordinal)
    """), line).mappings().one())
    seed = {name: header[name] for name in (*_SCOPE, "proposal_id","proposal_version","proposal_policy_sha256",
                                          "reducer_version",*c0._COUNTS)}
    anchor = {name: header[name] for name in (*_SCOPE,"proposal_policy_sha256","reducer_version")}
    anchor.update({name: config[name] for name in baseline._POLICY_KEY})
    member = {name: line[name] for name in (*c0._EXPECTED_KEYS,"baseline_line_ordinal","baseline_line_sha256")}
    risk = {**{name: config[name] for name in ("lot_size","portfolio_snapshot_sha256","risk_policy_sha256")},
            "market_snapshot_sha256": unit["market_event_snapshot_sha256"]}
    derived = construct_proposal_v1(c0._record(anchor),c0._record(seed),(c0._record(member),),(
        PopulationLineInputV1(c0._record(treatment,"created_at","treatment_line_sha256"),
                              c0._record(line,"created_at","line_sha256","proposal_sha256"),c0._record(risk)),
    ))
    assert derived.ordered_treatments[0].sha256 == line["treatment_line_sha256"]
    assert derived.ordered_lines[0].sha256 == line["line_sha256"]
    assert derived.proposal.sha256 == header["proposal_sha256"]
    assert (
        derived.input_fingerprint.sha256, derived.manifests.units.sha256, derived.manifests.securities.sha256,
        derived.manifests.baseline_treatment.sha256, derived.manifests.lines.sha256,
    ) == tuple(header[name] for name in c0._ROOTS)
    assert header["state"] == "SEALED" and header["ineligible_count"] == header["expected_line_count"] == 1
    assert line["line_disposition"] == "INELIGIBLE" and line["proposed_target_quantity"] == treatment["current_quantity"]


def test_o26_seals_all_ineligible_proposals_and_recovers_exact_receipt(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """首次 O49 写入后执行 O26，失败试验和确认丢失均使用真实事务。"""
    admin, app = shadow_v6_candidate_pg
    shared.ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        o49.install_ineligible_treatment_fixture(conn)
        install_ineligible_proposals_fixture(conn)
    unit, a2 = o49._seed(admin)
    with admin.begin() as conn:
        assert conn.execute(text("""
            UPDATE dayu_platform.baseline_allocation_batches SET state='SEALED',row_version=1,sealed_at=created_at
            WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
        """), a2).rowcount == 1
    _reject(app, unit, "42501", "permission denied for function seal_ineligible_trade_proposals_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(executor, unit, "25001", "INELIGIBLE_PROPOSAL_REQUIRES_REPEATABLE_READ")
        _reject(rr, unit, "23514", "INELIGIBLE_BATCH_FINALIZATION_INVALID")
        with admin.begin() as conn:
            before = cas.population._read_batch_projection(conn, unit)
            assert before["ineligible_finalization_state"] == "DRAFT"
            assert o49._effects(conn, unit) == (0,0,0,0,0,0,0,3,0)
        with rr.begin() as conn:
            v6._tenant(conn, unit)
            assert len(conn.execute(o49._CALL, unit).all()) == 3

        with admin.begin() as conn:
            conn.exec_driver_sql("""
                CREATE FUNCTION public.o26_reject_before_finalization() RETURNS trigger LANGUAGE plpgsql
                AS $fixture$
                BEGIN
                    IF current_setting('fixture.o26_reject_finalization',true)='on'
                       AND NEW.ineligible_finalization_state='SEALED' THEN
                        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_O26_Q13_REJECT';
                    END IF;
                    RETURN NEW;
                END;
                $fixture$;
                CREATE TRIGGER z_o26_test_failure BEFORE UPDATE ON dayu_platform.quant_decision_batches
                FOR EACH ROW EXECUTE FUNCTION public.o26_reject_before_finalization();
            """, execution_options=archive._NO_PARAMETERS)
        with pytest.raises(DBAPIError) as late, rr.begin() as conn:
            v6._tenant(conn, unit)
            conn.exec_driver_sql("SET LOCAL fixture.o26_reject_finalization='on'")
            conn.execute(_CALL, unit).all()
        shared._assert_error(late.value, ("23514", "SYNTHETIC_O26_Q13_REJECT"))
        with admin.begin() as conn:
            assert cas.population._read_batch_projection(conn, unit) == before
            assert o49._effects(conn, unit) == (0, 0, 0, 0, 0, 0, 0, 3, 3)

        first: list[c0.FixtureRow] = []
        commit = executor.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(conn: PoolProxiedConnection) -> None:
                """实际提交之后仅丢失首个后端的确认。"""
                commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect,"do_commit",lose_ack)
                with pytest.raises(OSError,match=_ACK), writer.begin():
                    v6._tenant(writer,unit)
                    first.extend(dict(row) for row in writer.execute(_CALL,unit).mappings())
            writer.invalidate()
        with admin.begin() as conn:
            v6._tenant(conn,unit)
            final = cas.population._read_batch_projection(conn,unit)
            expected = conn.execute(text("""
                SELECT q.* FROM dayu_platform.quant_decision_batches b
                CROSS JOIN LATERAL dayu_platform._ineligible_batch_finalization_expected_v1(b) q
                WHERE b.tenant_id=:tenant_id AND b.decision_batch_id=:decision_batch_id
            """), unit).mappings().one()
            assert dict(expected) == final
            assert (final["ineligible_finalization_state"],final["ineligible_finalization_row_version"],
                    final["ineligible_finalization_receipt_version"]) == ("SEALED",1,1)
            assert {key:value for key,value in final.items() if not key.startswith("ineligible_")} == {
                key:value for key,value in before.items() if not key.startswith("ineligible_")
            }
            assert final["ineligible_treatment_root_sha256"] != final["ineligible_proposal_line_root_sha256"]
            assert [p["arm_code"] for p in first] == ["Q0","A1","A2"]
            for header in first:
                _assert_c0_proposal(conn,header,unit)
            assert o49._effects(conn,unit) == (0,0,0,3,3,0,0,3,3)
            with pytest.raises(DBAPIError) as late_line, conn.begin_nested():
                conn.execute(text("""
                    INSERT INTO dayu_platform.trade_proposal_lines
                    SELECT l.* FROM dayu_platform.trade_proposal_lines l
                    WHERE tenant_id=:tenant_id AND proposal_id=:proposal_id
                """), first[0])
            shared._assert_error(late_line.value, ("23514", "PROPOSAL_MANIFEST_CONSTRAINT_VIOLATION"))
        with rr.begin() as observer:
            v6._tenant(observer,unit)
            assert observer.connection.driver_connection is not backend
            assert [dict(row) for row in observer.execute(_CALL,unit).mappings()] == first
