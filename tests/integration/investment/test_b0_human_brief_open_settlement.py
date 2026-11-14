"""从实际模拟成交、独立 Job 及待结算证据封存和重放 OPEN_CONTINUATION。"""

from datetime import datetime, timedelta
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_brief_pending_checkpoint_observation as pending
from tests.integration.investment import test_b0_brief_settlement_recovery_prefix as prefix
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_settlement_delegation as delegation
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_RECOVERY_SOURCE = prefix._SOURCE.with_name("brief-settlement-recovery-evidence.sql")
_RECOVERY_PIN = "905438fb7df1e80b7b18b95c8f83bdef74add24d07c7e6f7ea7e3a88130af431"
_RECOVERY_ENTRY = "_read_brief_settlement_recovery_evidence_v1"
_RECOVERY_READ = text(f"""
    SELECT w.* FROM dayu_platform.{_RECOVERY_ENTRY}(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) w
""")


def _read_recovery_evidence(
    admin: Engine, sealed: final._Row, *, check_rejections: bool = False,
) -> tuple[bytes, str]:
    """在真正只读的稳定事务中比较精确 Q68 证据，错误定位统一拒绝。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, sealed)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        raw, digest = conn.execute(_RECOVERY_READ, sealed).one()
        assert isinstance(raw, bytes) and isinstance(digest, str)
        if check_rejections:
            with pytest.raises(DBAPIError) as wrong_key, conn.begin_nested():
                conn.execute(_RECOVERY_READ, {**sealed, "brief_input_sha256": "f" * 64}).one()
            o44._assert_rejection(wrong_key.value, "23514", "BRIEF_SETTLEMENT_RECOVERY_EVIDENCE_INVALID")
            with pytest.raises(DBAPIError) as wrong_tenant, conn.begin_nested():
                conn.execute(_RECOVERY_READ, {**sealed, "tenant_id": uuid4()}).one()
            o44._assert_rejection(wrong_tenant.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
        return raw, digest


def _verify_recovery_evidence(
    evidence: tuple[bytes, str], keys: final._Row, sealed: final._Row, unit: final._Row, *, settled: bool,
) -> None:
    """独立校验规范字节及原 Q68、Q53、Q78 和两个 O15 时钟。"""
    raw, digest = evidence
    decoded: JsonValue = loads(raw)
    assert isinstance(decoded, dict) and codec._canonical(decoded) == raw
    assert digest == codec._domain_hash("DAYU_STAGED_BRIEF_SETTLEMENT_RECOVERY_EVIDENCE_V1", raw)
    assert decoded["schema_name"] == "investment.brief-settlement-recovery-evidence"
    assert isinstance(input_row := decoded["brief_input"], dict)
    assert input_row["brief_input_sha256"] == sealed["brief_input_sha256"]
    assert input_row["item_manifest_root_sha256"] == sealed["item_manifest_root_sha256"]
    assert isinstance(observed_at := sealed["settlement_observation_cutoff_at"], datetime)
    assert input_row["settlement_observation_cutoff_at"] == codec._epoch_microseconds(observed_at)
    assert isinstance(common := decoded["common_outcome"], dict)
    assert common["outcome_snapshot_sha256"] == keys["outcome_snapshot_sha256"]
    assert common["as_of_at"] == input_row["settlement_observation_cutoff_at"]
    assert isinstance(cut := decoded["settlement_cut"], dict) and cut["knowledge_commit_sha256"] == sealed["knowledge_commit_sha256"]
    assert isinstance(incident_cut := decoded["incident_cut"], dict)
    assert incident_cut["incident_commit_sha256"] == sealed["incident_commit_sha256"]
    assert decoded["member_count"] == 1 and isinstance(members := decoded["members"], list)
    one, = members
    assert isinstance(one, dict) and one["event_count"] == (4 if settled else 2)
    assert isinstance(created := one["created_event"], dict)
    assert created["obligation_id"] == str(unit["obligation_id"]) and created["event_kind"] == "CREATED"
    assert isinstance(latest := one["latest_event"], dict)
    if settled:
        assert latest["event_kind"] == "SETTLED" and one["first_terminal_event"] == latest
        assert isinstance(available_at := unit["original_available_at"], datetime)
        assert latest["business_effective_at"] == codec._epoch_microseconds(available_at)
        assert isinstance(recorded_at := latest["created_at"], str)
        assert int(recorded_at) > int(codec._epoch_microseconds(available_at))
    else:
        assert latest["event_kind"] == "ENQUEUE_CONFIRMED" and one["first_terminal_event"] is None


def _assert_recovery_rejects_corrupted_item(admin: Engine, sealed: final._Row) -> None:
    """在回滚夹具内破坏 Q72 摘要，核对恢复证据拒绝且原截点可恢复。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, sealed)
        with conn.begin_nested() as corrupt:
            conn.exec_driver_sql("""
                ALTER TABLE dayu_platform.human_decision_brief_input_items
                DISABLE TRIGGER trg_brief_input_item_seal_v1
            """)
            assert conn.execute(text("""
                UPDATE dayu_platform.human_decision_brief_input_items
                SET source_sha256=repeat('f',64)
                WHERE (tenant_id,brief_input_id,brief_input_version,source_kind)
                    =(:tenant_id,:brief_input_id,:brief_input_version,'COST_SET')
            """), sealed).rowcount == 1
            with pytest.raises(DBAPIError) as refused, conn.begin_nested():
                conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                conn.execute(_RECOVERY_READ, sealed).one()
            o44._assert_rejection(refused.value, "23514", "BRIEF_SETTLEMENT_RECOVERY_EVIDENCE_INVALID")
            corrupt.rollback()


def _read_p09_metrics(admin: Engine, keys: final._Row) -> final._Row:
    """从独立稳定事务读取封存 V2 Q68 的原生恢复统计。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        result = metrics._read(conn, keys)
    return result


@pytest.mark.parametrize(("settle_before_first_brief", "fresh_observation"), [
    pytest.param(False, False, id="legacy-pending"),
    pytest.param(True, False, id="legacy-settled"),
    pytest.param(False, True, id="p09-pending"),
])
def test_delegated_buy_seals_open_obligation_and_replays_after_original_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    settle_before_first_brief: bool, fresh_observation: bool,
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
        if fresh_observation:
            p09.install_p09_brief_input_fixture(conn)
            metrics.install_p09_brief_recovery_metrics_fixture(conn)
        else:
            for source, digest in ((prefix._SOURCE, prefix._PIN), (_RECOVERY_SOURCE, _RECOVERY_PIN)):
                conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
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
        if fresh_observation:
            p09._approve_capacity(admin, keys, settlement_events=2)
        seal_entry = p09._SEAL if fresh_observation else brief._SEAL
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            sealed = dict(conn.execute(seal_entry, keys).mappings().one())
            assert (sealed["state"], sealed["row_version"]) == ("SEALED", 1)
            assert sealed["open_continuation_item_count"] == int(not settle_before_first_brief)
            assert (sealed["knowledge_commit_ordinal"], sealed["last_observed_event_ordinal"]) == (
                (4, 3) if settle_before_first_brief else (2, 1)
            )

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            if fresh_observation:
                p09._verify_staged_hashes(conn, sealed)
            else:
                brief._verify_brief_hashes(conn, sealed)
            opened = [row for row in conn.execute(brief._READ, sealed).mappings() if row["source_kind"] == "OPEN_CONTINUATION"]
            if not settle_before_first_brief:
                item, = opened
                assert (
                    item["oc_obligation_id"], item["oc_job_run_id"], item["oc_economic_state"],
                    item["oc_checkpoint_observation_receipt_sha256"],
                ) == (obligation, queued.job_id, "PENDING_T1", retained["observation_receipt_sha256"])
                if fresh_observation:
                    assert sealed["brief_input_version"] == 2
                    observed_at = sealed["settlement_observation_cutoff_at"]
                    as_of = common["as_of_at"]
                    available = item["oc_original_available_at"]
                    deadline = item["oc_deadline_at"]
                    slo = item["oc_recovery_slo_us"]
                    assert isinstance(observed_at, datetime) and isinstance(as_of, datetime)
                    assert isinstance(available, datetime) and isinstance(deadline, datetime) and isinstance(slo, int)
                    assert item["oc_observed_as_of_at"] == observed_at == sealed["created_at"] == sealed["sealed_at"]
                    assert as_of < observed_at and retained["observed_at"] == as_of
                    age = max(0, (observed_at - available) // timedelta(microseconds=1))
                    assert item["oc_age_us"] == age and item["oc_overdue"] == (age > slo or observed_at >= deadline)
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

        anchored = {**keys, **sealed}
        first_evidence: tuple[bytes, str] | None = None
        first_metrics: final._Row | None = None
        if fresh_observation:
            first_metrics = _read_p09_metrics(admin, anchored)
            raw = first_metrics["evidence_bytes"]
            assert isinstance(raw, bytes)
            parsed: JsonValue = loads(raw)
            assert isinstance(parsed, dict) and parsed["complete_obligation_count"] == 1
            assert parsed["successful_count"] == 0 and isinstance(members := parsed["members"], list)
            member, = members
            assert isinstance(member, dict) and member["latest_state"] == "PENDING_T1"
            assert member["first_terminal_state"] is None
        else:
            v6._assert_rejected(app, _RECOVERY_READ, anchored, "42501", f"permission denied for function {_RECOVERY_ENTRY}")
            first_evidence = _read_recovery_evidence(admin, anchored, check_rejections=True)
            _verify_recovery_evidence(first_evidence, keys, sealed, unit, settled=settle_before_first_brief)
        if not settle_before_first_brief:
            if not fresh_observation:
                _assert_recovery_rejects_corrupted_item(admin, anchored)
            execution._settle_buy(admin, app, unit, claim)
        if first_evidence is not None:
            assert _read_recovery_evidence(admin, anchored) == first_evidence
        if first_metrics is not None:
            assert _read_p09_metrics(admin, anchored) == first_metrics
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert dict(conn.execute(seal_entry, keys).mappings().one()) == sealed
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
