"""用原生到期事件和较晚共同截点验证失败分母、简报及人工决策。"""

from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_eligible_pause as replay
from tests.integration.investment import test_b0_o15_deadline_commit as deadline_commit
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_deadline_observation as deadline
from tests.integration.investment import test_b0_settlement_delegation as delegation
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.synthetic_brief_session_fixture import verify_synthetic_session_ack
from tests.integration.investment.o15_deadline_commit_install import (
    approve_staged_settlement_deadline_fixture,
    install_staged_settlement_deadline_commit_fixture,
)
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/unit-outcome-deadline-failure.sql"
_PIN = "2cc6423bb3711346fdf161b1d6fd24cece7fecd11cd076d2013782ceba287ac7"
_WRITE = text(f"""
    SELECT o.* FROM dayu_platform.generate_unit_deadline_failure_v1(
        {eligible.ingress._CUT_ARGS},:unit_id,:unit_version,CAST(:unit_sha256 AS char(64))) o
""")
_READ = text("""
    SELECT r.observed_checkpoint_state,r.observed_failure_code,r.observed_at,r.created_at,
           u.itt_state,u.missing_reason,u.realized_metric_ppm,u.outcome_sha256
    FROM dayu_platform.unit_outcomes u
    JOIN dayu_platform.unit_arm_checkpoint_observation_receipts r
      ON (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
        =(u.tenant_id,u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,u.eligible_observation_receipt_sha256)
    WHERE (u.tenant_id,u.outcome_snapshot_id,u.outcome_snapshot_version,u.outcome_snapshot_sha256,u.unit_id,u.arm_code)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256,:unit_id,'Q0')
""")


def test_deadline_failure_enters_exact_pair_population_at_later_cut(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为原独占夹具和合成故障注入。核对失败分母与原简报，失配时抛异常。"""
    _verify_deadline_failure(*shadow_v6_candidate_pg, monkeypatch, research_installed=False)


def test_deadline_failure_enters_exact_pair_population_after_research_cli(
    installed_research_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为实际 CLI 安装的独占库及合成故障注入。同库完成失败分母、简报和应用确认，失配时抛异常。"""
    _verify_deadline_failure(*installed_research_pg, monkeypatch, research_installed=True)


def _verify_deadline_failure(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *, research_installed: bool,
) -> None:
    """用合成 BUY、原委托和 C9 失败验证配对分母与同一人工决策简报。

    Args:
        admin: 隔离库管理引擎。
        app: 同库受限应用引擎。
        monkeypatch: 合成时间窗口及提交后丢失响应注入。
        research_installed: 研究 CLI 已安装原研究与 Job 授权。
    Returns:
        无。
    Raises:
        AssertionError: 原生身份、时间、回放或分母和预期失配。
    """
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=35))
    unit, claim, assessment, sources = eligible.peer.prepare_peer_no_effect(
        admin, app, monkeypatch, research_installed=research_installed,
    )
    delegation.recovery.install_staged_o15_recovery_fixture(admin)
    tenant, obligation, identity, due_at, deadline_at = (
        unit[k] for k in ("tenant_id", "obligation_id", "continuation_request_identity_sha256", "original_available_at", "deadline_at")
    )
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    assert isinstance(due_at, datetime) and isinstance(deadline_at, datetime)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    queued = enqueue_settlement_job(PostgresJobStore(create_platform_session_factory(app)), scope, obligation, identity)
    keys = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        peers = deadline._install_pending_outcome(conn, sources)
        deadline._install_publisher_predecessors(conn)

    with system.staged_system_engine(admin) as executor:
        with executor.begin() as conn:
            v6._tenant(conn, claim)
            q77 = dict(conn.execute(system._CONFIRM, unit).mappings().one())
            assert q77["job_run_id"] == queued.job_id
        delegated = deadline._delegate_without_ack(executor, keys, monkeypatch)
        assert delegated["state"] == "SETTLEMENT_DELEGATED"
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            population = eligible._freeze_population(conn, unit)
            install_staged_settlement_deadline_commit_fixture(conn)
            for name, pin in (*deadline._DEADLINE_OBSERVATION_PINS,
                              ("p09-human-brief-recovery-builder.sql", deadline._V5_BUILDER_PIN),
                              ("p09-human-brief-recovery-publish.sql", deadline._V5_PUBLISH_PIN)):
                conn.exec_driver_sql(codec._pinned(deadline.p09._SOURCE / name, pin).decode(),
                                     execution_options=archive._NO_PARAMETERS)
            conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        assert isinstance(login := executor.url.username, str)
        approve_staged_settlement_deadline_fixture(admin, tenant, login)
        deadline._wait_until(admin, deadline_at)
        with executor.begin() as conn:
            v6._tenant(conn, keys)
            committed = dict(conn.execute(deadline_commit._CALL, keys).mappings().one())
        assert (committed["event_ordinal"], committed["knowledge_commit_ordinal"]) == (2, 3)

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            _, terminal = (dict(row) for row in conn.execute(deadline._CONTINUATION_EVENTS, keys).mappings())
            assert terminal["event_sha256"] == committed["event_sha256"]
            prepare = partial(deadline._prepare_recovery_policy, billing_mode=deadline._V5_BILLING_MODE)
            end = eligible._prepare_evaluation_window(conn, unit, prepare, lead_seconds=12)
        approval = deadline._approve_recovery_registry(admin, keys, monkeypatch, release=True)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            actual = eligible._draft(conn, unit, assessment.resolution, population, monkeypatch, None, prepared_end=end)
            deadline.incident.seed_brief_incident_genesis_fixture(conn, actual)
        deadline.p09._approve_capacity(admin, actual, settlement_events=3)
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, actual)
            cuts = eligible.ingress.owner_cut_rows(conn, actual)
            assert [part["economic_commit_ordinal"] for part in cuts] == [3, 2, 2]
            for arm_cut, peer in zip(cuts[1:], peers, strict=True):
                checkpoint = peer["checkpoint"]
                assert isinstance(checkpoint, dict)
                eligible.peer_observation._observe(conn, arm_cut, checkpoint)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(eligible.forward._WRITE, actual).mappings().one()["missing_reason"] is None
            for part in cuts:
                eligible.valuation._capture(conn, part)
                assert conn.execute(eligible.portfolio._CALL, part).mappings().one()["outcome_sha256"]

        stable = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(app, _WRITE, actual, "42501", "permission denied for function generate_unit_deadline_failure_v1")
        v6._assert_rejected(stable, _WRITE, {**actual, "unit_sha256": "0" * 64}, "23514", "UNIT_DEADLINE_FAILURE_SOURCE_INVALID")
        retained = replay._commit_replay(stable, _WRITE, actual, monkeypatch)
        assert (retained["itt_state"], retained["missing_reason"], retained["realized_metric_ppm"]) == (
            "EXECUTION_FAILED", "SETTLEMENT_DEADLINE_EXCEEDED", None,
        )
        with admin.begin() as conn:
            v6._tenant(conn, actual)
            failed = conn.execute(_READ, actual).one()
            assert tuple(failed[:2]) == ("FAILED_CLOSED", "SETTLEMENT_DEADLINE_EXCEEDED")
            assert isinstance(terminal_at := committed["operation_observed_at"], datetime)
            assert terminal_at < failed.observed_at <= failed.created_at
            assert failed.outcome_sha256 == retained["outcome_sha256"]
        with stable.begin() as conn:
            v6._tenant(conn, actual)
            for arm in ("A1", "A2"):
                assert conn.execute(eligible.realized._CALL, {**actual, "arm_code": arm}).scalar_one()[
                    "itt_state"
                ] == "ELIGIBLE_NO_TRADE"
            compared = conn.execute(eligible.pairs._ENTRY, actual).mappings().all()
            assert [(pair["left_itt_state"], pair["comparison_state"]) for pair in compared] == [
                ("EXECUTION_FAILED", "LEFT_MISSING"), ("EXECUTION_FAILED", "LEFT_MISSING"),
                ("ELIGIBLE_NO_TRADE", "COMPARABLE"),
            ]

            assert conn.execute(final._LABEL, actual).mappings().one()["label"] == "CORRECT"
            assert len(conn.execute(final._CALIBRATION, actual).all()) == 2
            assert len(conn.execute(eligible.confidence._CALL, actual).all()) == 9
            assert len(conn.execute(eligible.empirical._CALL, actual).all()) == 4
            conn.execute(eligible.avoided._CALL, actual).scalar_one()
        sealed = replay._commit_replay(stable, final._FINAL, actual, monkeypatch)
        assert (sealed["snapshot_state"], sealed["row_version"], sealed["materialized_unit_count"]) == ("SEALED", 2, 1)
        with stable.begin() as conn:
            v6._tenant(conn, actual)
            assert dict(conn.execute(_WRITE, actual).mappings().one()) == retained

        with system.staged_system_engine(admin) as observer:
            assert observer.url.username != login
            rr = observer.execution_options(isolation_level="REPEATABLE READ")
            v6._assert_rejected(app, deadline.p09._SEAL, actual, "42501",
                                f"permission denied for function {deadline.p09._ENTRY}")
            brief = replay._commit_replay(rr, deadline.p09._SEAL, actual, monkeypatch)
            assert (brief["state"], brief["brief_input_version"], brief["open_continuation_item_count"]) == ("SEALED", 2, 1)
            with admin.begin() as conn:
                v6._tenant(conn, actual)
                deadline.p09._verify_staged_hashes(conn, brief)
                items = [dict(row) for row in conn.execute(deadline.brief._READ, brief).mappings()]
            continuation, = [row for row in items if row["source_kind"] == "OPEN_CONTINUATION"]
            historical = {
                f"observation_receipt_{field}": retained[f"eligible_observation_receipt_{field}"]
                for field in ("id", "version", "sha256")
            }
            deadline._assert_failed_item(continuation, brief, terminal, q77, historical, due_at, deadline_at)
            params = {**actual, **brief}
            metrics = deadline.opened._read_p09_metrics(admin, params)
            deadline._assert_recovery_metrics(metrics, terminal, continuation, due_at)
            publication = deadline._verify_recovery_publication(
                admin, app, rr, params, continuation, metrics, approval, monkeypatch, release=True,
            )
            assert publication is not None
            written, actor = publication
            verify_synthetic_session_ack(admin, app, written, actor, monkeypatch)
