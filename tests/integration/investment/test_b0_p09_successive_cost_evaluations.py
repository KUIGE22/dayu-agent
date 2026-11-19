"""验证同一三臂经济结果在估算和实付截点上的 P09 发布及人工确认。"""

from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import p09_cost_evaluation_verification as verify
from tests.integration.investment import p09_native_billing_conflict as observed
from tests.integration.investment import test_b0_p09_deadline_observation as deadline
from tests.integration.investment import test_b0_staged_billing_actual as actual
from tests.integration.investment import test_b0_staged_cost_cuts as costs
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.synthetic_brief_session_fixture import verify_synthetic_session_ack
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration
_PORTFOLIO_METRICS = text("""
    SELECT o.arm_code,o.return_ppm,o.drawdown_ppm,o.turnover_ppm,o.exposure_ppm,o.fee_minor,
           c.economic_commit_ordinal,c.economic_commit_sha256,c.cash_root_sha256,c.lot_root_sha256,
           c.reservation_root_sha256,c.ledger_root_sha256
    FROM dayu_platform.portfolio_outcomes o
    JOIN dayu_platform.common_outcome_ledger_cuts c
        USING (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,arm_id,arm_code)
    WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    ORDER BY o.arm_code
""")
_HORIZON = text("""
    SELECT e.horizon_id
    FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")


def _economic_measurements(admin: Engine, keys: Row) -> tuple[tuple[SqlScalar | Decimal, ...], ...]:
    """沿完整评估键独立读取三臂收益、风险和经济账本来源。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        deadline.v6._tenant(conn, keys)
        rows = tuple(tuple(row) for row in conn.execute(_PORTFOLIO_METRICS, keys))
    assert tuple(row[0] for row in rows) == ("A1", "A2", "Q0")
    return rows


def test_p09_publishes_estimate_and_actual_against_one_market_window(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以实际旧新费用截点封存两份评估、发布简报并独立恢复人工回执。"""
    _verify_successive_cost_evaluations(*shadow_v6_candidate_pg, monkeypatch, research_installed=False)


def test_p09_publishes_estimate_and_actual_after_research_cli(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """使用研究 CLI 共装后的实际库验证估算至实付的简报和签名动作。"""
    _verify_successive_cost_evaluations(*installed_research_pg, monkeypatch, research_installed=True)


def _verify_successive_cost_evaluations(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *, research_installed: bool,
) -> None:
    """验证原估算和实付评估在同一市场窗口各自闭环。

    Args:
        admin: 合成库管理引擎。
        app: 同库的受限应用引擎。
        monkeypatch: 临时时钟及提交后响应丢失注入。
        research_installed: 原研究安装 CLI 已建立授权和作业入口。
    Returns:
        无。
    Raises:
        AssertionError: 截点、原账本、签名决策或重放与预期不一致。
    """
    monkeypatch.setattr(deadline.settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(deadline.settlement, "_DEADLINE_SPAN", timedelta(seconds=40))
    prepare_assessment = partial(
        deadline.eligible.peer.seed_retained_peer_reject,
        build_outcome=lambda arc, invocation, raw: deadline.complete._complete_outcome(
            invocation, arc, deadline.complete._P09_COMPLETE_COUNTS, raw=raw,
        ),
        prepare_sent_cost=deadline.complete._prepare_p09_complete,
        revise_sent_cost=costs._commit_p09_initial_estimate,
    )
    unit, claim, assessment, sources = deadline.eligible.peer.prepare_peer_no_effect(
        admin, app, monkeypatch, prepare_assessment=prepare_assessment, research_installed=research_installed,
    )
    deadline.delegation.recovery.install_staged_o15_recovery_fixture(admin)
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(obligation := unit["obligation_id"], UUID)
    assert isinstance(identity := unit["continuation_request_identity_sha256"], str)
    assert isinstance(due_at := unit["original_available_at"], datetime)
    assert isinstance(deadline_at := unit["deadline_at"], datetime)
    principal = Principal(tenant_id=TenantId(str(tenant)), user_id=deadline.settlement._SETTLEMENT_WORKER).to_scope()
    queued = enqueue_settlement_job(
        PostgresJobStore(create_platform_session_factory(app)), principal, obligation, identity,
    )
    assert (queued.original_available_at, queued.deadline_at) == (due_at, deadline_at)
    scope = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    with admin.begin() as conn:
        deadline.v6._tenant(conn, scope)
        peers = deadline._install_pending_outcome(conn, sources)
        deadline._install_publisher_predecessors(conn)

    with deadline.confirmation.staged_system_engine(admin) as writer:
        with writer.begin() as conn:
            deadline.v6._tenant(conn, claim)
            q77 = dict(conn.execute(deadline.confirmation._CONFIRM, unit).mappings().one())
            assert q77["job_run_id"] == queued.job_id
        delegated = deadline._delegate_without_ack(writer, scope, monkeypatch)
        assert delegated["state"] == "SETTLEMENT_DELEGATED"
        with admin.begin() as conn:
            deadline.v6._tenant(conn, scope)
            population = deadline.eligible._freeze_population(conn, unit)
            costs._install_cost_cut_owners(conn)
            actual._install_actual_lane(conn)
            invocation, observed_receipt = observed._sent_source(conn, unit)
            horizon = conn.execute(_HORIZON, scope).scalar_one()
            assert isinstance(horizon, str)
            actor, _ = deadline.human._review_actor(conn, tenant)

        estimate = assessment.resolution
        old_allocation, old_cost, old_cut = costs._seal_native_cost_cut(
            admin, estimate, horizon_id=horizon, evaluation_version=1, request_id=uuid4(), monkeypatch=monkeypatch,
        )
        old_cost_evidence = costs._snapshot(admin, scope)
        matched, adjusted = actual._advance_actual(admin, {**scope, **invocation}, observed_receipt, monkeypatch=monkeypatch)
        new_allocation, new_cost, new_cut = costs._seal_native_cost_cut(
            admin, adjusted, horizon_id=horizon, evaluation_version=2, request_id=uuid4(), monkeypatch=monkeypatch,
        )
        assert matched["match_sha256"] == adjusted["billing_source_sha256"]
        assert isinstance(old_cutoff := old_cut["cost_cutoff_at"], datetime)
        assert isinstance(adjusted_at := adjusted["created_at"], datetime)
        assert isinstance(new_cutoff := new_cut["cost_cutoff_at"], datetime)
        assert old_cutoff < adjusted_at <= new_cutoff
        updated_cost_evidence = costs._snapshot(admin, scope)
        assert all(set(rows) < set(updated_cost_evidence[table]) for table, rows in old_cost_evidence.items())

        deadline._wait_until(admin, due_at)
        with admin.begin() as conn:
            deadline.v6._tenant(conn, scope)
            prepare = partial(deadline._prepare_recovery_policy, billing_mode=deadline._V6_BILLING_MODE)
            end = deadline.eligible._prepare_evaluation_window(conn, unit, prepare, lead_seconds=9)
            assert new_cutoff < end < deadline_at
        release_v5 = deadline._approve_recovery_registry(admin, scope, monkeypatch, release=True)
        release_v6 = deadline._approve_billing_pause_registry(admin, release_v5, monkeypatch)
        with admin.begin() as conn:
            deadline.v6._tenant(conn, scope)
            first = deadline.eligible._draft(
                conn, unit, estimate, population, monkeypatch, None, prepared_end=end, cost_set=old_cost,
            )
            deadline.incident.seed_brief_incident_genesis_fixture(conn, first)
        old_common, old_checkpoint = deadline._publish_pending_outcome(admin, writer, first, delegated, peers)
        first["outcome_snapshot_sha256"] = old_common["outcome_snapshot_sha256"]
        historic = deadline._historical_snapshot(admin, first)
        assert isinstance(benchmark := first["benchmark_security_id"], UUID)
        with admin.begin() as conn:
            deadline.v6._tenant(conn, scope)
            second = deadline.eligible._draft(
                conn, unit, adjusted, population, monkeypatch, None, prepared_end=end, cost_set=new_cost,
                benchmark_security_id=benchmark,
            )
        new_common, new_checkpoint = deadline._publish_pending_outcome(admin, writer, second, delegated, peers)
        second["outcome_snapshot_sha256"] = new_common["outcome_snapshot_sha256"]
        assert deadline._historical_snapshot(admin, first) == historic
        assert (old_common["evaluation_version"], new_common["evaluation_version"]) == (1, 2)
        for boundary in ("as_of_at", "cutoff_at", "return_observation_start_at", "return_observation_end_at"):
            assert old_common[boundary] == new_common[boundary]
        assert old_checkpoint["observed_at"] == new_checkpoint["observed_at"] == end
        assert _economic_measurements(admin, first) == _economic_measurements(admin, second)

        with admin.begin() as conn:
            deadline.v6._tenant(conn, scope)
            deadline.install_staged_settlement_deadline_commit_fixture(conn)
            for name, pin in (
                *deadline._DEADLINE_OBSERVATION_PINS,
                ("p09-human-brief-recovery-builder.sql", deadline._V5_BUILDER_PIN),
                ("p09-human-brief-recovery-publish.sql", deadline._V5_PUBLISH_PIN),
            ):
                conn.exec_driver_sql(deadline.codec._pinned(deadline.p09._SOURCE / name, pin).decode(),
                                     execution_options=deadline.archive._NO_PARAMETERS)
            deadline._install_billing_pause_publisher(conn)
        deadline.p09._approve_capacity(admin, first, settlement_events=3)
        assert isinstance(login := writer.url.username, str)
        deadline.approve_staged_settlement_deadline_fixture(admin, tenant, login)
        prior = deadline.deadline_proof._source_snapshot(admin, scope)
        jobs = deadline.recovery._job_snapshot(admin, tenant)
        deadline._wait_until(admin, deadline_at)
        with writer.begin() as conn:
            deadline.v6._tenant(conn, scope)
            failed = dict(conn.execute(deadline.deadline_commit._CALL, scope).mappings().one())
        assert (failed["event_ordinal"], failed["knowledge_commit_ordinal"]) == (2, 3)
        assert isinstance(failed_at := failed["operation_observed_at"], datetime)
        assert end < deadline_at <= failed_at
        for common, checkpoint in ((old_common, old_checkpoint), (new_common, new_checkpoint)):
            assert isinstance(sealed_at := common["cut_sealed_at"], datetime)
            assert end <= sealed_at < failed_at
            assert checkpoint["created_at"] == sealed_at
        closed = deadline.deadline_proof._source_snapshot(admin, scope)
        for table in prior.keys() - deadline.deadline_commit._PROGRESS_TABLES:
            assert closed[table] == prior[table], table
        artifacts = deadline.witness._artifact_snapshot(admin, scope)

        with deadline.confirmation.staged_system_engine(admin) as observer:
            assert observer.url.username != login
            rr = observer.execution_options(isolation_level="REPEATABLE READ")
            old_brief = verify.seal_and_verify_cost_evaluation(
                admin, app, rr, first, old_cost, estimate, old_allocation, release_v6, actor, monkeypatch,
            )
            new_brief = verify.seal_and_verify_cost_evaluation(
                admin, app, rr, second, new_cost, adjusted, new_allocation, release_v5, actor, monkeypatch,
            )
            verify.verify_cost_evaluation_pair_replay(admin, app, rr, old_brief, new_brief)
            verify_synthetic_session_ack(
                admin, app, old_brief.written, old_brief.actor, monkeypatch, successor=new_brief.app_brief,
            )

    assert costs._snapshot(admin, scope) == updated_cost_evidence
    assert deadline._historical_snapshot(admin, first) == historic
    assert deadline.deadline_proof._source_snapshot(admin, scope) == closed
    assert deadline.witness._artifact_snapshot(admin, scope) == artifacts
    assert deadline.recovery._job_snapshot(admin, tenant) == jobs
