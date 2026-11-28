"""在原生 P1 PostgreSQL 验证 O49 的三臂无模型处理。"""

from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.native_proposal_constructor import construct_treatment_content_v1
from tests.integration.investment import test_b0_common_outcome_coverage as shared
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as baseline_fixture
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as arms_fixture
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/ineligible-treatment-lines.sql"
_PIN = "84d607500a08e04becfb27debcd3b7c0c56dad9853518279b8cbc2e86830d45f"
_ARGUMENTS = """
    :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
    :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),
    :unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64))
"""
_CALL = text(f"SELECT t.* FROM dayu_platform.materialize_ineligible_treatment_lines_v1({_ARGUMENTS}) t")
_ACK = "synthetic O49 treatment commit acknowledgement loss"
_Row = cas.SqlScalar
_Fixture = dict[str, _Row]
_BATCH_ELIGIBILITY = (
    "ineligible_reason", "eligibility_policy_version", "eligibility_policy_sha256", "eligibility_input_sha256",
    "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256",
)


def install_ineligible_treatment_fixture(conn: Connection) -> None:
    """安装固定摘要的 O49 第一阶段。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _seed_unit(conn: Connection, portfolio: _Fixture) -> _Fixture:
    """写入合法原 C12 资格，并由原 C13 完成批次输入。"""
    tenant = portfolio["tenant_id"]
    experiment = {name: portfolio[name] for name in phase._EXPERIMENT_KEY}
    policy = dict(conn.execute(text("""
        SELECT policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256
        FROM dayu_platform.quant_experiments WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id
    """), experiment).mappings().one())
    durable = cas._read(conn, cas._EXPERIMENT, experiment)
    admitted = cas._cas(conn, cas._EXPERIMENT, durable, {"state": "ADMITTED", "row_version": 1})
    assert admitted is not None
    assert cas._cas(conn, cas._EXPERIMENT, admitted, {"state": "RUNNING", "row_version": 2}) is not None
    temporary = conn.begin_nested()
    try:
        batch_key = phase._insert_batch(conn, experiment)
        batch = cas.population._read_batch_projection(conn, batch_key)
    finally:
        temporary.rollback()
    batch.update(eligible_unit_count=0, ineligible_unit_count=1, expected_slot_count=0,
                 ineligible_expected_treatment_count=3, ineligible_expected_proposal_line_count=3)
    phase._insert(conn, phase._BATCHES, batch)
    snapshot_scope: _Fixture = {}
    artifact_id = portfolio["funding_artifact_id"]
    assert isinstance(tenant, UUID) and isinstance(artifact_id, UUID)
    for table, frozen in zip(phase.snapshots._TABLES, phase.snapshots._rows(tenant, artifact_id), strict=True):
        row = phase.snapshots._sealed(table, frozen)
        if "artifact_content_sha256" in row:
            row["artifact_content_sha256"] = portfolio["funding_artifact_content_sha256"]
        phase.snapshots._insert(conn, table.name, row)
        snapshot_scope.update((name, value) for name, value in row.items() if name.startswith(
            ("input_snapshot_", "valuation_snapshot_", "market_event_snapshot_"),
        ))
    company, security = uuid4(), uuid4()
    conn.execute(text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:id,'Synthetic O49')"), {"id": company})
    conn.execute(text("""
        INSERT INTO dayu_platform.securities(id,company_id,ticker,exchange_mic,security_type,currency)
        VALUES (:security,:company,:ticker,'XNYS','equity','USD')
    """), {"security": security, "company": company, "ticker": f"O49-{security.hex}"})
    unit: _Fixture = {
        **batch_key, **snapshot_scope, **policy, **phase._insert_evidence(conn, tenant), **phase.snapshots._ids("unit"),
        "candidate_id": uuid4(), "security_id": security, "unit_ordinal": 0, "horizon_id": "fixture-horizon",
        "unit_state": "MATERIALIZED", "last_transition_source_kind": "INITIAL_MATERIALIZATION",
        "transition_source_manifest_sha256": phase._named_digest("o49-materialization"), "row_version": 0,
        "created_at": phase._STAMP,
    }
    phase._insert(conn, phase._UNITS, unit)
    phase._seed_unit_eligibility(conn, unit, "INELIGIBLE")
    batch_guard._write_projection(conn, batch, batch_guard._COMPLETE)
    return cas._read(conn, cas._UNIT, unit)


def _seed_baseline(conn: Connection, unit: _Fixture, portfolio: _Fixture, quantity: int, *, sealed: bool) -> _Fixture:
    """沿实际 Q12/Q15 保存合成单元 HOLD 基线。"""
    identity: _Fixture = {**{name: portfolio[name] for name in genesis._IDENTITY},
                          **{name: unit[name] for name in phase._BATCH_KEY[4:]}}
    identity.update(baseline_allocation_batch_id=uuid4(), baseline_version=1,
                    baseline_sha256=phase._named_digest(f"o49-baseline-{portfolio['arm_code']}"))
    baseline_fixture._insert(conn, baseline_fixture._BASELINE_BATCHES, {
        **identity, **{name: unit[name] for name in baseline_fixture._POLICY_KEY},
        **baseline_fixture._baseline_artifact(conn, unit["tenant_id"]),
        "expected_line_count": 1, "input_fingerprint": phase._named_digest("o49-baseline-input"),
        "state": "SEALED" if sealed else "DRAFT", "row_version": int(sealed),
        "created_at": phase._STAMP, "sealed_at": phase._STAMP if sealed else None,
    })
    baseline_fixture._insert(conn, baseline_fixture._BASELINE_LINES, {
        **identity, **{name: unit[name] for name in (*phase._UNIT_KEY[7:], *_BATCH_ELIGIBILITY)},
        "eligibility_disposition": "INELIGIBLE", "line_ordinal": 0,
        "current_quantity": quantity, "baseline_target_quantity": quantity, "delta_quantity": 0,
        "side": "HOLD", "risk_direction": "NEUTRAL", "lot_size": 1, "reference_price_minor": None,
        "required_cash_minor": 0, "no_trade_reason": "UNIT_INELIGIBLE",
        "line_sha256": phase._named_digest(f"o49-line-{portfolio['arm_code']}"), "created_at": phase._STAMP,
    })
    return identity


def _seed(
    admin: Engine, *, opening_quantities: tuple[int, int, int] = (10, 11, 12),
) -> tuple[_Fixture, _Fixture]:
    """安装冻结原 C12/C13，按 Q0/A1/A2 数量保留创世及基线；数据库拒绝时传播异常。"""
    portfolio, _ = runtime._genesis(admin)
    arms_fixture._seed_arms(admin, portfolio)
    with admin.begin() as conn:
        for name, pin in cas._SOURCES:
            sql = codec._pinned(cas._FIXTURE / name, pin).decode()
            conn.exec_driver_sql(sql, execution_options=archive._NO_PARAMETERS)
        sql = codec._pinned(batch_guard._SOURCE, batch_guard._SOURCE_SHA256).decode()
        conn.exec_driver_sql(sql, execution_options=archive._NO_PARAMETERS)
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        for peer_arm in conn.execute(arms_fixture._ARMS, portfolio).mappings().all()[1:]:
            peer_portfolio = {**portfolio, **peer_arm, "portfolio_id": uuid4(),
                              "portfolio_sha256": phase._named_digest(f"o49-portfolio-{peer_arm['arm_code']}")}
            genesis._insert(conn, genesis._PORTFOLIO, peer_portfolio)
            planned = conn.execute(runtime._PLAN, {**peer_portfolio, **runtime._GENESIS.params()}).mappings().one()
            peer_portfolio.update({head: planned[field] for head, field in zip(genesis._HEAD, genesis._AUTHORITY, strict=True)})
            assert conn.execute(runtime._SET_HEAD, peer_portfolio).rowcount == 1
            assert runtime._append(conn, peer_portfolio, runtime._GENESIS) == dict(planned)
        unit = _seed_unit(conn, portfolio)
        native_portfolios = conn.execute(text("""
            SELECT p.* FROM dayu_platform.shadow_portfolios p
            WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id
            ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
        """), portfolio).mappings().all()
        assert len(native_portfolios) == 3
        for member, quantity in zip(native_portfolios[:2], opening_quantities[:2], strict=True):
            _seed_baseline(conn, unit, dict(member), quantity, sealed=True)
        last = _seed_baseline(conn, unit, dict(native_portfolios[2]), opening_quantities[2], sealed=False)
    return {**unit, "tenant": unit["tenant_id"]}, last


def _reject(executor: Engine, keys: _Fixture, code: str, message: str) -> None:
    """经实际事务验证 SQLSTATE 与拒绝原因。"""
    with pytest.raises(DBAPIError) as error, executor.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).all()
    shared._assert_error(error.value, (code, message))


def _effects(conn: Connection, unit: _Fixture) -> tuple[int, ...]:
    """保留 Job/调用/提案/经济副作用及 O49 写入数量。"""
    return tuple(conn.execute(text("""
        SELECT
            (SELECT count(*) FROM dayu_platform.job_runs WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.quant_decision_slots WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.agent_research_invocations WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.trade_proposals WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.trade_proposal_lines WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.unit_arm_continuation_checkpoints WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.shadow_projection_receipts WHERE tenant_id=:tenant_id),
            (SELECT count(*) FROM dayu_platform.treatment_lines WHERE tenant_id=:tenant_id)
    """), unit).one())


def test_o49_materializes_exact_three_ineligible_treatments_and_recovers_commit_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """无槽的原资格与三臂基线驱动 Q65，首次写入后独立恢复确认。"""
    admin, app = shadow_v6_candidate_pg
    shared.ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        install_ineligible_treatment_fixture(conn)
    unit, a2 = _seed(admin)
    _reject(app, unit, "42501", "permission denied for function materialize_ineligible_treatment_lines_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(executor, unit, "25001", "INELIGIBLE_TREATMENT_REQUIRES_REPEATABLE_READ")
        _reject(rr, {**unit, "unit_sha256": "f" * 64}, "23514", "INELIGIBLE_TREATMENT_SOURCE_INVALID")
        _reject(rr, unit, "23514", "INELIGIBLE_TREATMENT_SOURCE_INVALID")
        with admin.begin() as conn:
            before = _effects(conn, unit)
            assert before == (0, 0, 0, 0, 0, 0, 0, 3, 0)
            v6._tenant(conn, unit)
            with pytest.raises(DBAPIError) as immutable_source, conn.begin_nested():
                conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                conn.execute(text("""
                    UPDATE dayu_platform.baseline_allocation_batches SET created_at=created_at
                    WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
                """), a2)
            shared._assert_error(immutable_source.value, ("55000", "SHADOW_REQUEST_IMMUTABLE"))
            assert conn.execute(text("""
                UPDATE dayu_platform.baseline_allocation_batches SET state='SEALED',row_version=1,sealed_at=created_at
                WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
            """), a2).rowcount == 1

        first: list[c0.FixtureRow] = []
        real_commit = executor.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                """实际提交后仅丢弃目标连接的确认。"""
                real_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, unit)
                    first.extend(dict(row) for row in writer.execute(_CALL, unit).mappings())
            writer.invalidate()
        with rr.begin() as observer:
            v6._tenant(observer, unit)
            assert observer.connection.driver_connection is not backend
            assert [dict(row) for row in observer.execute(_CALL, unit).mappings()] == first
        assert len({row["treatment_line_id"] for row in first}) == 3
        assert len({row["created_at"] for row in first}) == 1
        for ordinal, (arm, row) in enumerate(zip(("Q0", "A1", "A2"), first, strict=True)):
            assert (row["arm_code"],row["treatment_reason"],row["closed_reason"]) == (arm,"INELIGIBLE","UNIT_INELIGIBLE")
            assert row["current_quantity"] == row["baseline_target_quantity"] == row["treated_target_quantity"] == 10 + ordinal
            assert all(row[name] == unit[name] for name in _BATCH_ELIGIBILITY)
            assert all(row[name] is None for name in (
                "primary_invocation_id", "assessment_execution_evidence_id", "assessment_state",
                "assessment_ref_sha256", "a1_binding_id", "a2_binding_id", "fallback_marker",
            ))
            assert isinstance(row["created_at"], datetime) and row["created_at"] > phase._STAMP
            assert row["treatment_line_sha256"] == construct_treatment_content_v1(
                c0._record(row, "created_at", "treatment_line_sha256"),
            ).sha256
        with admin.begin() as conn:
            assert _effects(conn, unit) == (*before[:-1], 3)
            assert cas._read(conn, cas._UNIT, unit) == {k: v for k, v in unit.items() if k != "tenant"}
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(text("DELETE FROM dayu_platform.treatment_lines WHERE tenant_id=:tenant_id"), unit)
            shared._assert_error(immutable.value, ("55000", "SHADOW_REQUEST_IMMUTABLE"))

        # The original Q13 guard can advance its two independent projections
        # and later readback of prior O49 facts remains independent of O26.
        with admin.begin() as conn:
            v6._tenant(conn, unit)
            q13 = cas.population._read_batch_projection(conn, unit)
            terminal = batch_guard._write_projection(conn, q13, batch_guard._execution_close(False))
            frozen = batch_guard._write_projection(conn, terminal, batch_guard._FREEZE)
            batch_guard._write_projection(conn, frozen, batch_guard._finalization(1))
        with rr.begin() as observer:
            v6._tenant(observer, unit)
            assert [dict(row) for row in observer.execute(_CALL, unit).mappings()] == first
