"""从原生 O33 读取同一口径来源，在隔离 PostgreSQL 封存并恢复 Q68/Q72。"""

from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_brief_pending_checkpoint_observation as pending
from tests.integration.investment import test_b0_brief_settlement_knowledge_cut as knowledge
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_assessment_claim_items as claims
from tests.integration.investment import test_b0_human_brief_billing_items as billing
from tests.integration.investment import test_b0_human_brief_continuation_items as continuation
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_incident_items as safety
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-input-seal.sql"
_PIN = "2b1898ef0a69dfbe5b9c90f7d798c30b00b88e0c4a8244ea45684c2f98d5606d"
_ENTRY = "seal_human_decision_brief_inputs_v1"
_SEAL = text(f"SELECT b.* FROM dayu_platform.{_ENTRY}({ingress._CUT_ARGS}) b")
_COUNT = text("""
    SELECT (SELECT count(*) FROM dayu_platform.human_decision_brief_inputs),
           (SELECT count(*) FROM dayu_platform.human_decision_brief_input_items)
""")
_READ = text("""
    SELECT * FROM dayu_platform.human_decision_brief_input_items
    WHERE (tenant_id,brief_input_id,brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
    ORDER BY input_item_ordinal
""")
_ACK = "synthetic O42 COMMIT acknowledgement lost"


def install_human_brief_input_seal_fixture(conn: Connection) -> None:
    """依序装入验证过的原生知识、策略和类型化来源，再安装封存入口。"""
    knowledge.install_brief_settlement_cut_fixture(conn)
    safety.install_brief_incident_items_fixture(conn)
    policy.install_human_brief_policy_fixture(conn)
    pending.install_brief_pending_observation_fixture(conn)
    pending.install_brief_pending_items_fixture(conn)
    billing.install_brief_billing_fixture(conn)
    claims.install_brief_assessment_claim_fixture(conn)
    continuation.install_human_brief_continuation_items_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _verify_brief_hashes(conn: Connection, receipt: final._Row) -> None:
    """用独立 Python SHA-256 复算封存父行、条目和有序清单。"""
    conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    frame: list[JsonValue] = []
    for name in (
        "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
        "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256",
        "horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
    ):
        value = receipt[name]
        if isinstance(value, UUID):
            value = str(value)
        if isinstance(value, datetime):
            value = codec._epoch_microseconds(value)
        assert isinstance(value, (int, str))
        frame.append(value)
    cutoff = receipt["settlement_observation_cutoff_at"]
    assert isinstance(cutoff, datetime)
    cut: list[JsonValue] = [codec._epoch_microseconds(cutoff)]
    for prefix in ("knowledge", "incident"):
        for suffix in ("commit_ordinal", "manifest_root_sha256", "commit_sha256"):
            value = receipt[f"{prefix}_{suffix}"]
            assert isinstance(value, (int, str))
            cut.append(value)

    events: list[JsonValue] = [list(row) for row in conn.execute(text("""
        SELECT e.knowledge_commit_ordinal,e.event_ordinal,e.obligation_id::text,e.event_sha256,
               e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256
        FROM dayu_platform.shadow_settlement_obligation_events e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
          AND e.knowledge_commit_ordinal<=:knowledge_commit_ordinal
        ORDER BY e.knowledge_commit_ordinal
    """), receipt)]
    assert receipt["last_observed_event_manifest_root_sha256"] == codec._domain_hash(
        "DAYU_BRIEF_SETTLEMENT_EVENTS_V1", codec._canonical([*frame, cut, events]),
    )

    body, wire = conn.execute(text("""
        SELECT dayu_platform._outcome_projection_json_v1(
            to_jsonb(b)-ARRAY['brief_input_sha256','state','row_version','sealed_at']),p.policy_bytes
        FROM dayu_platform.human_decision_brief_inputs b
        JOIN dayu_platform.quant_policy_snapshots p
             USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
    """), receipt).one()
    policy_bytes_sha = sha256(wire).hexdigest()
    manifest: list[JsonValue] = []
    for ordinal, kind, digest, row in conn.execute(text("""
        SELECT i.input_item_ordinal,i.source_kind,i.input_item_sha256,dayu_platform._outcome_projection_json_v1(
            to_jsonb(i)-ARRAY['brief_input_sha256','input_item_sha256'])
        FROM dayu_platform.human_decision_brief_input_items i
        WHERE (tenant_id,brief_input_id,brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
        ORDER BY input_item_ordinal
    """), receipt):
        assert digest == codec._domain_hash("DAYU_BRIEF_INPUT_ITEM_V1", codec._canonical([*frame, cut, row]))
        manifest.append([ordinal, kind, digest])
    assert receipt["item_manifest_root_sha256"] == codec._domain_hash(
        "DAYU_BRIEF_INPUT_MANIFEST_V1", codec._canonical([*frame, cut, policy_bytes_sha, manifest]),
    )
    assert receipt["brief_input_sha256"] == codec._domain_hash(
        "DAYU_BRIEF_INPUT_V1", codec._canonical([*frame, policy_bytes_sha, body]),
    )


def test_o42_seals_same_cut_typed_items_and_recovers_actual_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """核对全不合格路径、真实 ACK 丢失、旧事务重试和封存后不可变回读。"""
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=policy.prepare_brief_policy_fixture)
    with admin.begin() as conn:
        install_human_brief_input_seal_fixture(conn)
        v6._tenant(conn, unit)
        head, knowledge_cut = settlement.seed_settlement_knowledge_genesis(conn, unit)
        settlement._insert(conn, "settlement_knowledge_heads", head)

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with pytest.raises(DBAPIError) as staged, rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_SEAL, keys).one()
        o44._assert_rejection(staged.value, "23514", "BRIEF_INPUT_SEAL_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            common = dict(conn.execute(final._FINAL, keys).mappings().one())
        v6._assert_rejected(app, _SEAL, keys, "42501", f"permission denied for function {_ENTRY}")
        with pytest.raises(DBAPIError) as missing, rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_SEAL, keys).one()
        o44._assert_rejection(missing.value, "23514", "SAFETY_INCIDENT_KNOWLEDGE_CUTOFF_INVALID")

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_COUNT).one() == (0, 0)
            incident_cut = incident.seed_brief_incident_genesis_fixture(conn, keys)
        with rr.begin() as prospective:
            v6._tenant(prospective, keys)
            savepoint = prospective.begin_nested()
            pending = prospective.execute(text(f"""
                SELECT to_jsonb(b)::text FROM dayu_platform.{_ENTRY}({ingress._CUT_ARGS}) b
            """), keys).scalar_one()
            savepoint.rollback()
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            with pytest.raises(DBAPIError) as incomplete, conn.begin_nested():
                conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                conn.execute(text("""
                    INSERT INTO dayu_platform.human_decision_brief_inputs
                    SELECT b.* FROM jsonb_populate_record(NULL::dayu_platform.human_decision_brief_inputs,
                        CAST(:pending AS jsonb)||jsonb_build_object('state','DRAFT','row_version',0,'sealed_at',NULL)) b
                """), {"pending": pending})
                conn.exec_driver_sql("""
                    UPDATE dayu_platform.human_decision_brief_inputs
                    SET state='SEALED',row_version=1,sealed_at=clock_timestamp()
                """)
            o44._assert_rejection(incomplete.value, "23514", "BRIEF_INPUT_SEAL_INVALID")
        receipt: final._Row = {}
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer, rr.begin() as stale:
            v6._tenant(stale, keys)
            stale.exec_driver_sql("SELECT pg_current_snapshot()").scalar_one()
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """先真实提交，再将 ACK 丢失传播到调用端。"""
                real_commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    receipt.update(writer.execute(_SEAL, keys).mappings().one())
            writer.invalidate()
            with pytest.raises(DBAPIError) as conflicted, stale.begin_nested():
                stale.execute(_SEAL, keys).one()
            o44._assert_rejection(conflicted.value, "40001", "BRIEF_INPUT_SEAL_RETRY")
        with rr.begin() as recovery:
            assert recovery.connection.driver_connection is not backend
            v6._tenant(recovery, keys)
            assert dict(recovery.execute(_SEAL, keys).mappings().one()) == receipt
            with pytest.raises(DBAPIError) as borrowed, recovery.begin_nested():
                recovery.execute(_SEAL, {**keys, "outcome_snapshot_id": uuid4()}).one()
            o44._assert_rejection(borrowed.value, "23514", "BRIEF_INPUT_SEAL_INVALID")

    assert (receipt["state"], receipt["row_version"], receipt["expected_item_count"]) == ("SEALED", 1, 27)
    assert receipt["settlement_observation_cutoff_at"] == common["as_of_at"]
    for key in ("knowledge_commit_ordinal", "knowledge_commit_sha256", "knowledge_manifest_root_sha256"):
        assert receipt[key] == knowledge_cut[key]
    for key in ("incident_commit_ordinal", "incident_commit_sha256", "incident_manifest_root_sha256"):
        assert receipt[key] == incident_cut[key]
    assert receipt["last_observed_event_ordinal"] == -1
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        items = [dict(item) for item in conn.execute(_READ, receipt).mappings()]
        assert conn.execute(_COUNT).one() == (1, 27)
        _verify_brief_hashes(conn, receipt)
        assert [item["input_item_ordinal"] for item in items] == list(range(27))
        assert all(item["brief_input_sha256"] == receipt["brief_input_sha256"] for item in items)
        assert all(item["evaluation_policy_sha256"] == common["evaluation_policy_sha256"] for item in items)
        assert len({item["input_item_sha256"] for item in items}) == 27
        assert Counter(item["source_kind"] for item in items) == {
            "PORTFOLIO_OUTCOME": 3, "UNIT_OUTCOME": 3, "PAIR_COMPARISON": 3, "CALIBRATION": 16,
            "COST_SET": 1, "POLICY_SNAPSHOT": 1,
        }
        for sql in (
            "UPDATE dayu_platform.human_decision_brief_inputs SET state='DRAFT'",
            "DELETE FROM dayu_platform.human_decision_brief_input_items",
            "TRUNCATE dayu_platform.human_decision_brief_input_items CASCADE",
        ):
            with pytest.raises(DBAPIError) as changed, conn.begin_nested():
                conn.exec_driver_sql(sql)
            o44._assert_rejection(changed.value, "23514", "BRIEF_INPUT_IMMUTABLE")
    with app.begin() as conn:
        v6._tenant(conn, {"tenant": uuid4()})
        assert conn.execute(_COUNT).one() == (0, 0)


def test_native_eligible_outcomes_reach_sealed_brief_and_authenticated_human_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际 BUY/O15 与非空费用、研究主张和事故截点最终汇入人工确认。"""
    admin, app = shadow_v6_candidate_pg
    keys, common = eligible.publish_eligible_outcomes(
        admin, app, monkeypatch, prepare_brief_policy=policy.prepare_brief_policy_fixture,
    )
    publication._verify_roots(admin, keys, common)
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(codec._pinned(outcomes._SQL, outcomes._PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)
        install_human_brief_input_seal_fixture(conn)
        genesis = incident.seed_brief_incident_genesis_fixture(conn, keys)
        held_cut = safety._append_fixture(conn, keys, genesis, kind="POSTING_IMBALANCE")
        principal, authority = review._review_actor(conn, tenant)

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            receipt = dict(conn.execute(_SEAL, keys).mappings().one())
        assert (receipt["state"], receipt["row_version"]) == ("SEALED", 1)
        assert (receipt["knowledge_commit_ordinal"], receipt["incident_commit_ordinal"]) == (4, 1)
        assert receipt["incident_commit_sha256"] == held_cut["incident_commit_sha256"]
        assert receipt["last_observed_event_ordinal"] == 3
        assert receipt["safety_incident_item_count"] == 1
        assert receipt["assessment_claim_item_count"] == 2
        assert receipt["billing_status_item_count"] == 1
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            safety._append_fixture(conn, keys, held_cut, kind="REVERSAL_GAP")
            claims.advance_evaluated_assessment_population_fixture(conn, keys)
        with rr.begin() as independent:
            v6._tenant(independent, keys)
            assert dict(independent.execute(_SEAL, keys).mappings().one()) == receipt

    params = {**receipt, **principal}
    acknowledgement = review._acknowledge_with_lost_commit(app, params, monkeypatch)
    assert acknowledgement
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        _verify_brief_hashes(conn, receipt)
        linked = review._read_linked_metrics(conn, params, keys)
        assert [row[11] for row in linked] == ["Q0", "A1", "A2"]
        assert all(row[:6] == authority and row[6] == "ACKNOWLEDGE" and row[17] == "SEALED" for row in linked)
        items = [dict(item) for item in conn.execute(_READ, receipt).mappings()]
        billed, = [item for item in items if item["source_kind"] == "BILLING_STATUS"]
        assert (billed["bs_effective_cost_basis"], billed["bs_billing_status"]) == ("MAX", "UNAVAILABLE")
        safety_item, = [item for item in items if item["source_kind"] == "SAFETY_INCIDENT"]
        assert safety_item["si_incident_commit_sha256"] == held_cut["incident_commit_sha256"]
