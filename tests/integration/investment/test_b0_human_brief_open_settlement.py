"""从实际模拟成交、独立 Job 及待结算证据封存和重放 OPEN_CONTINUATION。"""

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_brief_pending_checkpoint_observation as pending
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_settlement_delegation as delegation
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("settle_before_first_brief", [False, True])
def test_delegated_buy_seals_open_obligation_and_replays_after_original_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, settle_before_first_brief: bool,
) -> None:
    """在原生 Q85/Q76/Q56 上封存待结算条目，并在后来经济结算后保持原截点。"""
    admin, app = shadow_v6_candidate_pg
    monkeypatch.setattr(execution.settlement, "_DUE_LEAD", timedelta(seconds=35))
    unit, claim, assessment, sources = eligible.peer.prepare_peer_no_effect(admin, app, monkeypatch)
    delegation.recovery.install_staged_o15_recovery_fixture(admin)
    tenant, obligation, identity = (
        unit["tenant_id"], unit["obligation_id"], unit["continuation_request_identity_sha256"],
    )
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=execution.settlement._SETTLEMENT_WORKER).to_scope()
    queued = enqueue_settlement_job(PostgresJobStore(create_platform_session_factory(app)), scope, obligation, identity)

    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        committed = eligible._install(conn, sources)
        delegation.install_settlement_delegation_fixture(conn)
        # The peer fixture already installs the same frozen guard function.
        # Replace its arm-specific attachment with one unconditional instance.
        conn.exec_driver_sql("""
            DROP TRIGGER fixture_peer_q48_storage_guard ON dayu_platform.unit_arm_continuation_checkpoints;
            CREATE TRIGGER fixture_delegation_q48_storage_guard BEFORE UPDATE
                ON dayu_platform.unit_arm_continuation_checkpoints FOR EACH ROW
                EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1();
            ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints
                ENABLE ALWAYS TRIGGER fixture_delegation_q48_storage_guard;
        """)
        delegation.install_settlement_first_close_fixture(conn)
        conn.exec_driver_sql(codec._pinned(outcomes._SQL, outcomes._PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)
        brief.install_human_brief_input_seal_fixture(conn)
        conn.exec_driver_sql(codec._pinned(final._UNIT_OUTCOME_SOURCE, final._UNIT_OUTCOME_PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)

    with confirmation.staged_system_engine(admin) as executor:
        with executor.begin() as conn:
            v6._tenant(conn, claim)
            assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
            delegated = dict(conn.execute(delegation._CALL, unit).mappings().one())
            assert delegated["state"] == "SETTLEMENT_DELEGATED"
        with admin.begin() as conn:
            v6._tenant(conn, {"tenant": tenant})
            root = eligible._freeze_population(conn, unit)
            keys = eligible._draft(conn, unit, assessment.resolution, root, monkeypatch, policy.prepare_brief_policy_fixture)
            incident.seed_brief_incident_genesis_fixture(conn, keys)

        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            cuts = eligible.ingress.owner_cut_rows(conn, keys)
            assert [cut["economic_commit_ordinal"] for cut in cuts] == [3, 2, 2]
            retained = pending._observe(conn, {**keys, "obligation_id": obligation, "ordinal": 2})
            assert retained["observed_checkpoint_state"] == "SETTLEMENT_DELEGATED"
            assert retained["observed_checkpoint_sha256"] == delegated["checkpoint_sha256"]
            for cut, receipt in zip(cuts[1:], committed, strict=True):
                checkpoint = receipt["checkpoint"]
                assert isinstance(checkpoint, dict)
                eligible.peer_observation._observe(conn, cut, checkpoint)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(eligible.forward._WRITE, keys).mappings().one()["missing_reason"] is None
            for cut in cuts:
                eligible.valuation._capture(conn, cut)
                assert conn.execute(eligible.portfolio._CALL, cut).mappings().one()["outcome_sha256"]

        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            q0 = conn.execute(final._UNIT_OUTCOME, {**keys, "arm_code": "Q0"}).mappings().one()
            assert (q0["itt_state"], q0["missing_reason"], q0["realized_metric_ppm"]) == (
                "OUTCOME_MISSING", "SETTLEMENT_PENDING_AT_CUT", None,
            )
            assert q0["eligible_observation_receipt_sha256"] == retained["observation_receipt_sha256"]
            for arm in ("A1", "A2"):
                assert conn.execute(eligible.realized._CALL, {**keys, "arm_code": arm}).scalar_one()[
                    "itt_state"
                ] == "ELIGIBLE_NO_TRADE"
            comparisons = conn.execute(eligible.pairs._ENTRY, keys).mappings().all()
            assert [row["comparison_state"] for row in comparisons] == ["LEFT_MISSING", "LEFT_MISSING", "COMPARABLE"]
            assert conn.execute(final._LABEL, keys).mappings().one()["label"] == "CORRECT"
            assert len(conn.execute(final._CALIBRATION, keys).all()) == 2
            assert len(conn.execute(eligible.confidence._CALL, keys).all()) == 9
            assert len(conn.execute(eligible.empirical._CALL, keys).all()) == 4
            conn.execute(eligible.avoided._CALL, keys).scalar_one()
            common = dict(conn.execute(final._FINAL, keys).mappings().one())
            assert (common["snapshot_state"], common["row_version"]) == ("SEALED", 2)

        if settle_before_first_brief:
            execution._settle_buy(admin, app, unit, claim)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            sealed = dict(conn.execute(brief._SEAL, keys).mappings().one())
            assert (sealed["state"], sealed["row_version"]) == ("SEALED", 1)
            assert sealed["open_continuation_item_count"] == int(not settle_before_first_brief)
            assert (sealed["knowledge_commit_ordinal"], sealed["last_observed_event_ordinal"]) == (
                (4, 3) if settle_before_first_brief else (2, 1)
            )

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            brief._verify_brief_hashes(conn, sealed)
            opened = [row for row in conn.execute(brief._READ, sealed).mappings() if row["source_kind"] == "OPEN_CONTINUATION"]
            if not settle_before_first_brief:
                item, = opened
                assert (
                    item["oc_obligation_id"], item["oc_job_run_id"], item["oc_economic_state"],
                    item["oc_checkpoint_observation_receipt_sha256"],
                ) == (obligation, queued.job_id, "PENDING_T1", retained["observation_receipt_sha256"])
            else:
                assert opened == []
                assert conn.execute(text("""
                    SELECT event.business_effective_at > snapshot.as_of_at
                    FROM dayu_platform.shadow_settlement_obligation_events event
                    JOIN dayu_platform.common_outcome_snapshots snapshot
                         USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                    WHERE event.tenant_id=:tenant_id AND event.obligation_id=:obligation AND event.event_kind='SETTLED'
                      AND snapshot.outcome_snapshot_id=:outcome_snapshot_id
                """), {**keys, "obligation": obligation}).scalar_one() is True

        if not settle_before_first_brief:
            execution._settle_buy(admin, app, unit, claim)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert dict(conn.execute(brief._SEAL, keys).mappings().one()) == sealed
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(text("""
                SELECT economic_state FROM dayu_platform.shadow_settlement_obligations
                WHERE tenant_id=:tenant_id AND obligation_id=:obligation
            """), {**keys, "obligation": obligation}).scalar_one() == "SETTLED"
            assert [row for row in conn.execute(brief._READ, sealed).mappings() if row["source_kind"] == "OPEN_CONTINUATION"] == opened
            checkpoint = conn.execute(delegation._CHECKPOINT, unit).mappings().one()
            economic_state, economic_closed_at, event_state, event_created_at = conn.execute(delegation._CLOCKS, unit).one()
            assert checkpoint["state"] == economic_state == event_state == "SETTLED"
            assert checkpoint["closed_at"] == delegated["closed_at"] < economic_closed_at == event_created_at
            assert conn.execute(delegation._GUARD_ENABLED).scalar_one() == "A"
