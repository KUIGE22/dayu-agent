"""验收真实到期失败、原截点保留、恢复简报发布和应用人工确认。"""

from base64 import b64decode, b64encode
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import loads
from time import sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.contracts.agent_execution import UsageKindV1
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import p09_native_billing_conflict as billing_conflict
from tests.integration.investment import test_b0_brief_pending_checkpoint_observation as pending
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_pause as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_open_settlement as opened
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_human_brief_threshold_pause as threshold
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_native_cost_population as cost_population
from tests.integration.investment import test_b0_o15_deadline_commit as deadline_commit
from tests.integration.investment import test_b0_o15_deadline_proof as deadline_proof
from tests.integration.investment import test_b0_o15_deadline_witness as witness
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_human_brief_publication as incident_pub
from tests.integration.investment import test_b0_settlement_delegation as delegation
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as cost_writers
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.o15_deadline_commit_install import (
    approve_staged_settlement_deadline_fixture,
    install_staged_settlement_deadline_commit_fixture,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = final._Row
_DELEGATION_ACK_LOST = "synthetic delegation acknowledgement lost before deadline recovery"
_DEADLINE_OBSERVATION_PINS = (
    ("p09-deadline-terminal-proof.sql", "be5b1632a39f1f4daa0dfade43f19b5870a5d55809930b6e660e93f48c9404e3"),
    ("p09-o42-deadline-continuation.sql", "961517bbf5e5da51397f176c6906667e7d482f8bef483dddf500b023a5eb087a"),
    ("p09-o42-deadline-dispatch.sql", "52168bbf384289032f7a0c3881e9c3223566f633b0abe80259ec3e3f04b0cf38"),
    ("staged-o28-deadline-delegation-replay.sql", "247695538ec2baaceb72a5fc5c6e43cc57ee1716488284e295b9ce7f117a953e"),
)
_V5_REVIEW_PIN = "4892085726e0903164d84cf092a8485803a6bd0bc012a289d11313f67801ddc5"
_V5_BUILDER_PIN = "5de8a819df0f770c1bd8342c5a6aaf9b07ebcddea5064b717d154760004af1b8"
_V5_PUBLISH_PIN = "28b05e5ca6ad8ccef1aa4b72bb02d38d4c54515ae2a1d2ea991b4843c00936ec"
_V5_REVIEW_TABLE = "staged_p09_recovery_registry_reviews_v5"
_V5_BILLING_MODE = "REQUIRE_ACTUAL_FOR_PROMOTION"
_V6_BILLING_MODE = "REQUIRE_ACTUAL_ALWAYS"
_V6_REVIEW_PIN = "fc5d9537158884a55d187bc2ea82567c3103c2c33020a536167d308cfecc834b"
_V6_BUILDER_PIN = "87ed4e146ed36e3f6fb6c67e34b3cf3bc90947b2227f9f9b9d50b2e6747fd746"
_V6_PUBLISH_PIN = "8e04b92d2f2190ae6d8de17e72decb85afc4235f8aabefb986d906392702bc44"
_V6_REVIEW_TABLE = "staged_p09_billing_pause_registry_reviews_v6"
_V5_RECOVERY_LIMITS = {
    "minimum_matured_observation_count": 1,
    "minimum_success_ppm": 1_000_000,
    "recovery_slo_us": 5_000_000,
}
_V5_REVIEW = text(f"""
    INSERT INTO dayu_platform.{_V5_REVIEW_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,5,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_V6_REVIEW = text(f"""
    INSERT INTO dayu_platform.{_V6_REVIEW_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,6,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_V5_ENTRY = "persist_p09_recovery_brief_v5"
_V6_ENTRY = "persist_p09_billing_pause_brief_v6"
_INPUT_KEY = ":tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))"
_V5_PUBLISH = text(f"SELECT b.* FROM dayu_platform.{_V5_ENTRY}({_INPUT_KEY}) b")
_V6_PUBLISH = text(f"SELECT b.* FROM dayu_platform.{_V6_ENTRY}({_INPUT_KEY}) b")
_V5_TRACE = text(f"""
    SELECT t.precedence_ordinal,t.condition_code,t.matched,t.trace_sha256,i.source_kind,i.input_item_sha256,
           t.observed_value_bytes,t.threshold_value_bytes
    FROM dayu_platform.human_decision_brief_precedence_traces t
    JOIN dayu_platform.human_decision_brief_input_items i
      ON (t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256,
          t.input_item_ordinal,t.input_item_sha256)
       = (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,
          i.input_item_ordinal,i.input_item_sha256)
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256)=({_INPUT_KEY})
    ORDER BY t.precedence_ordinal
""")
_V5_ORPHAN = text(f"""
    INSERT INTO dayu_platform.human_decision_brief_precedence_traces
    SELECT t.* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform._build_p09_recovery_brief_v5(b,CAST(:planned_at AS timestamptz)) planned
    CROSS JOIN LATERAL unnest(planned.traces) t
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)=({_INPUT_KEY})
      AND t.precedence_ordinal=1
""")
_V5_MATCHED_ONLY_BRIEF = text(f"""
    INSERT INTO dayu_platform.human_decision_briefs
    SELECT (planned.brief).* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform._build_p09_recovery_brief_v5(b,CAST(:planned_at AS timestamptz)) planned
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)=({_INPUT_KEY})
""")
_V6_ORPHAN = text(f"""
    INSERT INTO dayu_platform.human_decision_brief_precedence_traces
    SELECT t.* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform._build_p09_billing_pause_brief_v6(b,clock_timestamp()) planned
    CROSS JOIN LATERAL unnest(planned.traces) t
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)=({_INPUT_KEY})
      AND t.precedence_ordinal=0
""")
_Q51 = text("""
    SELECT b.source_kind,b.billing_status,b.request_receipt_sha256,b.match_sha256
    FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,b.match_id,b.match_version,b.match_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:bs_invocation_id,:bs_invocation_version,
          :bs_invocation_intent_sha256,:bs_bill_match_generation,:bs_match_id,:bs_match_version,:bs_match_sha256)
""")
_Q51_CONFLICT_CHAIN = text("""
    SELECT b.*,b.xmin::text AS writer_xid,q.provider_operation_identity_state AS q32_operation_state,
           q.provider_operation_id AS q32_operation_id
    FROM dayu_platform.provider_bill_matches b
    JOIN dayu_platform.model_provider_request_receipts q
      ON (q.tenant_id,q.invocation_id,q.invocation_version,q.intent_sha256,q.request_ordinal,q.lifecycle_ordinal,
          q.host_lifecycle_state,q.provider_operation_identity_sha256,q.receipt_sha256)
       = (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.request_ordinal,b.request_lifecycle_ordinal,
          b.request_lifecycle_state,b.provider_operation_identity_sha256,b.request_receipt_sha256)
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :bs_invocation_id,:bs_invocation_version,:bs_invocation_intent_sha256)
    ORDER BY b.bill_match_generation
""")
_Q52_CONFLICT_CHAIN = text("""
    SELECT r.*,r.xmin::text AS writer_xid,k.prior_cost_knowledge_commit_ordinal,k.prior_cost_knowledge_manifest_root_sha256,
           k.prior_cost_knowledge_commit_sha256
    FROM dayu_platform.model_invocation_cost_resolutions r
    JOIN dayu_platform.cost_resolution_knowledge_commits k
      ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
          k.invocation_id,k.invocation_version,k.invocation_intent_sha256,
          k.cost_resolution_id,k.cost_resolution_version,k.cost_resolution_sha256,
          k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
       = (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
          r.invocation_id,r.invocation_version,r.intent_sha256,
          r.cost_resolution_id,r.cost_resolution_version,r.cost_resolution_sha256,
          r.cost_knowledge_commit_ordinal,r.cost_knowledge_manifest_root_sha256,r.cost_knowledge_commit_sha256)
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.invocation_id,r.invocation_version,r.intent_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :bs_invocation_id,:bs_invocation_version,:bs_invocation_intent_sha256)
    ORDER BY r.cost_resolution_version
""")
_ESTIMATE_LINEAGE = text("""
    SELECT i.pricing_snapshot_id,i.pricing_snapshot_version,i.pricing_snapshot_sha256,
           r.result_id,r.result_version,r.result_sha256,r.usage_observation_sha256
    FROM dayu_platform.configured_cost_estimates e
    JOIN dayu_platform.agent_research_invocations i
      ON (i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
          i.invocation_id,i.invocation_version,i.intent_sha256,
          i.pricing_snapshot_id,i.pricing_snapshot_version,i.pricing_snapshot_sha256)
       = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
          e.invocation_id,e.invocation_version,e.intent_sha256,
          e.pricing_snapshot_id,e.pricing_snapshot_version,e.pricing_snapshot_sha256)
    JOIN dayu_platform.agent_research_invocation_results r
      ON (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,
          r.result_id,r.result_version,r.result_sha256,r.usage_observation_sha256)
       = (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256,
          e.result_id,e.result_version,e.result_sha256,e.usage_observation_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.invocation_id,e.invocation_version,e.intent_sha256,e.estimate_id,e.estimate_version,e.estimate_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :invocation_id,:invocation_version,:intent_sha256,:estimate_id,:estimate_version,:estimate_sha256)
""")
_ARM_MODEL_COST = text("""
    SELECT o.arm_code,o.outcome_sha256,o.model_cost_minor,coalesce((
        SELECT sum(e.arm_allocated_minor) FROM dayu_platform.model_cost_set_entries e
        WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version,e.cost_set_sha256,e.cost_set_state)
            =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED')
          AND (e.recipient_kind,e.arm_recipient_arm_id,e.arm_recipient_arm_code)=('ARM',o.arm_id,o.arm_code)
    ),0) AS allocated_minor
    FROM dayu_platform.portfolio_outcomes o
    WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    ORDER BY o.arm_code
""")
_ALLOCATION_DISCLOSURE = text("""
    SELECT e.entry_ordinal AS ordinal,e.entry_sha256,e.recipient_kind,e.arm_recipient_arm_code AS arm_code,
           coalesce(e.arm_weight_ppm,e.shared_weight_ppm) AS weight_ppm,
           coalesce(e.arm_allocated_minor,e.shared_allocated_minor) AS allocated_minor
    FROM dayu_platform.model_cost_set_entries e
    WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version,e.cost_set_sha256,e.cost_set_state,
           e.invocation_id,e.invocation_version,e.intent_sha256,e.cost_resolution_id,e.cost_resolution_version,e.cost_resolution_sha256,
           e.cost_knowledge_cut_id,e.cost_knowledge_cut_version,e.cost_knowledge_cut_sha256,
           e.cut_cost_knowledge_commit_ordinal,e.cut_cost_knowledge_manifest_root_sha256,e.cut_cost_knowledge_commit_sha256)
        =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED',
          :invocation_id,:invocation_version,:intent_sha256,:cost_resolution_id,:cost_resolution_version,:cost_resolution_sha256,
          :cost_knowledge_cut_id,:cost_knowledge_cut_version,:cost_knowledge_cut_sha256,
          :cost_knowledge_commit_ordinal,:cost_knowledge_manifest_root_sha256,:cost_knowledge_commit_sha256)
    ORDER BY e.entry_ordinal
""")
_HISTORICAL = text("""
    SELECT to_jsonb(s)::text,to_jsonb(u)::text,to_jsonb(r)::text
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.unit_outcomes u USING
        (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    JOIN dayu_platform.unit_arm_checkpoint_observation_receipts r
      ON (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
       = (u.tenant_id,u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,
          u.eligible_observation_receipt_sha256)
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        = (:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
      AND (u.unit_id,u.arm_code)=(:unit_id,'Q0')
""")
_CONTINUATION_EVENTS = text("""
    SELECT e.* FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id)=(:tenant_id,:obligation_id)
      AND e.event_kind IN ('ENQUEUE_CONFIRMED','FAILED_CLOSED')
    ORDER BY e.event_ordinal
""")


def _historical_snapshot(admin: Engine, keys: _Row) -> tuple[str, str, str]:
    """在独立只读事务用完整物理父键读取 Q53、Q56、历史 Q76。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        snapshot, unit, receipt = conn.execute(_HISTORICAL, keys).one()
        assert isinstance(snapshot, str) and isinstance(unit, str) and isinstance(receipt, str)
        return snapshot, unit, receipt


def _wait_until(admin: Engine, target: datetime) -> None:
    """以真实数据库时钟跨过任务可用时点或截止点。"""
    while (seconds := (target - settlement._clock(admin)).total_seconds()) > 0:
        sleep(min(seconds, 1))


def _delegate_without_ack(writer: Engine, unit: _Row, monkeypatch: pytest.MonkeyPatch) -> _Row:
    """先真实提交原委托，再注入客户端确认丢失并丢弃连接。"""
    delegated: _Row = {}
    commit = writer.dialect.do_commit
    with writer.connect() as conn:
        backend = conn.connection.driver_connection

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """仅在目标委托真实提交后丢弃确认。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_DELEGATION_ACK_LOST)

        with monkeypatch.context() as patch:
            patch.setattr(writer.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_DELEGATION_ACK_LOST), conn.begin():
                v6._tenant(conn, unit)
                delegated.update(conn.execute(delegation._CALL, unit).mappings().one())
        conn.invalidate()
    return delegated


def _install_pending_outcome(
    conn: Connection, sources: tuple[eligible.peer.RetainedPeerProposal, ...],
) -> list[dict[str, JsonValue]]:
    """装配原生封存和委托校验，并提交同单位的两臂 VETO。"""
    peers = eligible._install(conn, sources)
    delegation.install_settlement_delegation_fixture(conn)
    # Replace the fixture's peer-only trigger with one original guard for all arms.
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
    return peers


def _install_publisher_predecessors(conn: Connection) -> None:
    """复用原待审核简报、既有发布守卫和受限应用读写入口。"""
    for source, pin in (
        (gate._SOURCE, gate._PIN),
        (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
        (bounded._SOURCE, bounded._PIN),
    ):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(),
                             execution_options=archive._NO_PARAMETERS)
    bounded._install_eligible_successor(conn)
    threshold._install(conn)
    p09.install_p09_brief_input_fixture(conn)
    metrics.install_p09_brief_recovery_metrics_fixture(conn)
    for source, pin in (
        (incident_pub._SOURCE, incident_pub._PIN),
        (bounded._ACK_SOURCE, bounded._ACK_PIN),
        (publication._READ_SOURCE, publication._READ_PIN),
        (p09._SOURCE / "p09-human-brief-recovery-review.sql", _V5_REVIEW_PIN),
        (p09._SOURCE / "p09-human-brief-billing-pause-review.sql", _V6_REVIEW_PIN),
    ):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(),
                             execution_options=archive._NO_PARAMETERS)


def _install_billing_pause_publisher(conn: Connection) -> None:
    """在完整 V5 后安装受审的新发布入口和同表守卫。"""
    for name, pin in (
        ("p09-human-brief-billing-pause-builder.sql", _V6_BUILDER_PIN),
        ("p09-human-brief-billing-pause-publish.sql", _V6_PUBLISH_PIN),
    ):
        conn.exec_driver_sql(codec._pinned(p09._SOURCE / name, pin).decode(), execution_options=archive._NO_PARAMETERS)


def _prepare_recovery_policy(conn: Connection, unit: _Row, *, billing_mode: str) -> _Row:
    """在审批前把明确的合成恢复阈值写入原 Q09 规范封套。"""
    prepared = gate._prepare_policy(conn, unit)
    assert isinstance(previous := prepared["policy_bytes"], bytes)
    full_policy: JsonValue = loads(previous)
    assert isinstance(full_policy, dict) and isinstance(envelope := full_policy["brief_policy"], dict)
    assert isinstance(encoded := envelope["canonical_bytes_base64"], str)
    brief_policy: JsonValue = loads(b64decode(encoded, validate=True))
    assert isinstance(brief_policy, dict) and isinstance(limits := brief_policy["recovery"], dict)
    limits.update(_V5_RECOVERY_LIMITS)
    body = codec._canonical(brief_policy)
    policy_sha = sha256(body).hexdigest()
    envelope.update(byte_length=len(body), canonical_bytes_base64=b64encode(body).decode(), raw_sha256=policy_sha)
    full_policy["brief_policy_sha256"] = policy_sha
    full_policy["billing_limitation_mode"] = billing_mode
    wire = codec._canonical(full_policy)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots
        SET policy_bytes=:wire,brief_policy_sha256=:policy_sha,billing_limitation_mode=:billing_mode
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
          AND policy_bytes=:previous
    """), {**prepared, "wire": wire, "policy_sha": policy_sha, "previous": previous,
            "billing_mode": billing_mode}).rowcount == 1
    return {**prepared, "policy_bytes": wire, "policy_bytes_sha256": sha256(wire).hexdigest(),
            "brief_policy_sha256": policy_sha, "billing_limitation_mode": billing_mode}


def _approve_recovery_registry(
    admin: Engine, unit: _Row, monkeypatch: pytest.MonkeyPatch, *, release: bool,
) -> _Row:
    """用不同受限登录在 Q53 截点前审核账本门槛和固定发布范围。"""
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        source = dict(conn.execute(policy._POLICY, unit).mappings().one())
        manifest: JsonValue = conn.exec_driver_sql("SELECT dayu_platform._p09_recovery_registry_manifest_v5()").scalar_one()
    wire = source["policy_bytes"]
    assert isinstance(wire, bytes)
    assert isinstance(manifest, dict) and manifest["global_registry_ready"] is False
    ledger = {**source, **unit, "policy_bytes_sha256": sha256(wire).hexdigest(),
              "profile_code": gate._PROFILE, "gate_code": gate._GATE, "review_id": uuid4(),
              "review_sha256": sha256(b"synthetic deadline ledger-gate review").hexdigest()}
    registry = {**ledger, "gate_review_id": ledger["review_id"], "review_id": uuid4(),
                "review_sha256": sha256(b"synthetic deadline recovery publication review").hexdigest(),
                "registry_sha256": codec._domain_hash("DAYU_P09_RECOVERY_REGISTRY_V5", codec._canonical(manifest))}
    with gate._reviewer(admin) as reviewer:
        with reviewer.begin() as conn:
            v6._tenant(conn, ledger)
            assert conn.execute(gate._INSERT, ledger).rowcount == 1
        v6._assert_rejected(reviewer, _V5_REVIEW, registry, "42501", f"permission denied for table {_V5_REVIEW_TABLE}")
    if release:
        with monkeypatch.context() as patch:
            patch.setattr(gate, "_ROLE", incident_pub._REVIEWER)
            with gate._reviewer(admin) as reviewer:
                v6._assert_rejected(reviewer, _V5_REVIEW, {**registry, "registry_sha256": "f" * 64},
                                    "23514", "P09_RECOVERY_REVIEW_INVALID")
                with reviewer.begin() as conn:
                    v6._tenant(conn, registry)
                    assert conn.execute(_V5_REVIEW, registry).rowcount == 1
    return registry


def _approve_billing_pause_registry(admin: Engine, earlier: _Row, monkeypatch: pytest.MonkeyPatch) -> _Row:
    """让独立注册表审核人以同一真实账本门槛核准 V6。"""
    with admin.begin() as conn:
        v6._tenant(conn, earlier)
        manifest: JsonValue = conn.exec_driver_sql(
            "SELECT dayu_platform._p09_billing_pause_registry_manifest_v6()",
        ).scalar_one()
    assert isinstance(manifest, dict) and manifest["global_registry_ready"] is False
    review = {
        **earlier,
        "review_id": uuid4(),
        "review_sha256": sha256(b"synthetic strict unavailable billing review").hexdigest(),
        "registry_sha256": codec._domain_hash("DAYU_P09_BILLING_PAUSE_REGISTRY_V6", codec._canonical(manifest)),
    }
    with gate._reviewer(admin) as reviewer:
        v6._assert_rejected(reviewer, _V6_REVIEW, review, "42501", f"permission denied for table {_V6_REVIEW_TABLE}")
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_ROLE", incident_pub._REVIEWER)
        with gate._reviewer(admin) as reviewer:
            v6._assert_rejected(reviewer, _V6_REVIEW, {**review, "registry_sha256": "f" * 64},
                                "23514", "P09_BILLING_PAUSE_REVIEW_INVALID")
            with reviewer.begin() as conn:
                v6._tenant(conn, review)
                assert conn.execute(_V6_REVIEW, review).rowcount == 1
    return review


def _publish_pending_outcome(
    admin: Engine, system: Engine, keys: _Row, delegated: _Row, peers: list[dict[str, JsonValue]],
) -> tuple[_Row, _Row]:
    """用真实同一截点的 Q85/Q76 封存三臂结果，历史原因保持待结算。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = eligible.ingress.owner_cut_rows(conn, keys)
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [3, 2, 2]
        retained = pending._observe(conn, {**keys, "ordinal": 2})
        assert retained["observed_checkpoint_state"] == "SETTLEMENT_DELEGATED"
        assert retained["observed_checkpoint_sha256"] == delegated["checkpoint_sha256"]
        for cut, peer in zip(cuts[1:], peers, strict=True):
            checkpoint = peer["checkpoint"]
            assert isinstance(checkpoint, dict)
            eligible.peer_observation._observe(conn, cut, checkpoint)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(eligible.forward._WRITE, keys).mappings().one()["missing_reason"] is None
        for cut in cuts:
            eligible.valuation._capture(conn, cut)
            assert conn.execute(eligible.portfolio._CALL, cut).mappings().one()["outcome_sha256"]

    with system.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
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
    return common, retained


def _assert_failed_item(
    item: _Row,
    brief_input: _Row,
    terminal: _Row,
    q77: _Row,
    historical: _Row,
    due: datetime,
    deadline: datetime,
) -> None:
    """核验 Q72 的新终态、原 Q77、旧 Q76 和锁后观察时间。"""
    assert (item["continuation_subtype"], item["oc_economic_state"], item["oc_event_kind"]) == (
        "FAILED_CLOSED_OBLIGATION", "FAILED_CLOSED", "FAILED_CLOSED",
    )
    assert (item["oc_obligation_id"], item["oc_enqueue_state"], item["oc_continuation_generation"]) == (
        terminal["obligation_id"], "CONFIRMED", 0,
    )
    for field in ("event_ordinal", "event_sha256"):
        assert item[f"oc_obligation_{field}"] == terminal[field]
    for field in ("knowledge_commit_ordinal", "knowledge_commit_sha256", "knowledge_manifest_root_sha256"):
        assert item[f"oc_{field}"] == terminal[field] == brief_input[field]
    assert item["oc_job_run_id"] == q77["job_run_id"] == terminal["job_run_id"]
    for suffix in ("id", "version", "sha256"):
        assert item[f"oc_job_request_receipt_{suffix}"] == q77[f"request_receipt_{suffix}"]
        assert item[f"oc_checkpoint_observation_receipt_{suffix}"] == historical[f"observation_receipt_{suffix}"]
    assert item["oc_continuation_request_identity_sha256"] == terminal["continuation_request_identity_sha256"]
    assert isinstance(observed := brief_input["settlement_observation_cutoff_at"], datetime)
    assert isinstance(failed_at := terminal["created_at"], datetime)
    assert item["oc_business_effective_at"] == terminal["business_effective_at"] == failed_at
    assert item["oc_observed_as_of_at"] == observed == brief_input["created_at"] == brief_input["sealed_at"]
    assert deadline <= failed_at < observed
    assert item["oc_original_available_at"] == due and item["oc_deadline_at"] == deadline
    assert item["oc_age_us"] == (observed - due) // timedelta(microseconds=1)
    assert item["oc_overdue"] is True


def _assert_recovery_metrics(result: _Row, terminal: _Row, item: _Row, due: datetime) -> None:
    """独立复算统计摘要与首次失败时间，并验证失败没有计入恢复成功。"""
    assert (result["expected_count"], result["matured_count"], result["successful_count"]) == (1, 1, 0)
    assert result["success_rate_ppm"] == 0 and result["open_continuation_overdue"] is True
    raw = result["evidence_bytes"]
    assert isinstance(raw, bytes)
    assert result["evidence_sha256"] == codec._domain_hash("DAYU_STAGED_BRIEF_P09_RECOVERY_METRICS_V1", raw)
    payload: JsonValue = loads(raw)
    assert isinstance(payload, dict) and payload["complete_obligation_count"] == 1
    assert isinstance(retained_policy := payload["policy"], dict) and isinstance(limits := retained_policy["limits"], dict)
    assert all(limits[name] == value for name, value in _V5_RECOVERY_LIMITS.items())
    assert isinstance(min_matured := limits["minimum_matured_observation_count"], int)
    assert isinstance(min_rate := limits["minimum_success_ppm"], int)
    assert result["minimum_matured_met"] is (1 >= min_matured)
    assert result["minimum_success_rate_met"] is (0 >= min_rate)
    assert result["recovery_slo_met"] is False
    assert isinstance(members := payload["members"], list)
    member, = members
    assert isinstance(member, dict) and member["event_count"] == 3
    assert member["latest_state"] == member["first_terminal_state"] == "FAILED_CLOSED"
    assert member["latest_event_sha256"] == member["first_terminal_event_sha256"] == terminal["event_sha256"]
    assert member["first_terminal_event_ordinal"] == terminal["event_ordinal"]
    assert member["open_input_item_sha256"] == item["input_item_sha256"]
    assert isinstance(failed_at := terminal["business_effective_at"], datetime)
    assert member["first_terminal_at"] == codec._epoch_microseconds(failed_at)
    assert isinstance(member_metrics := member["metrics"], dict)
    assert member_metrics["first_terminal_age_us"] == (failed_at - due) // timedelta(microseconds=1)
    assert (member_metrics["in_epoch"], member_metrics["is_open"], member_metrics["matured"],
            member_metrics["overdue"], member_metrics["successful"]) == (True, True, True, True, False)


def _verify_recovery_publication(
    admin: Engine, app: Engine, system: Engine, params: _Row, item: _Row, result: _Row, review: _Row,
    monkeypatch: pytest.MonkeyPatch, *, release: bool,
) -> tuple[_Row, _Row] | None:
    """验证原 Q69 双行、Q60 发布回执与应用真实确认。"""
    v6._assert_rejected(app, _V5_PUBLISH, params, "42501", f"permission denied for function {_V5_ENTRY}")
    if not release:
        v6._assert_rejected(system, _V5_PUBLISH, params, "55000", "P09_BRIEF_RECOVERY_PROFILE_UNAVAILABLE")
        with admin.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        return
    v6._assert_rejected(system, _V5_PUBLISH, {**params, "brief_input_sha256": "f" * 64},
                        "23514", "BOUNDED_BRIEF_PAIR_INVALID")
    for include_brief in (False, True):
        with admin.execution_options(isolation_level="REPEATABLE READ").connect() as conn:
            transaction = conn.begin()
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime)
            attempt = {**params, "planned_at": stamp}
            assert conn.execute(_V5_ORPHAN, attempt).rowcount == 1
            if include_brief:
                assert conn.execute(_V5_MATCHED_ONLY_BRIEF, attempt).rowcount == 1
            with pytest.raises(DBAPIError) as orphan:
                transaction.commit()
        o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(trace._NO_WRITES).one() == (0, 0)
    written = publication._commit_replay(system, _V5_PUBLISH, params, monkeypatch)
    assert (written["algorithm_version"], written["verdict"], written["review_status"]) == (
        5, "CONTINUE_SHADOW", "REVIEW_REQUIRED",
    )
    assert tuple(written[name] for name in ("executable", "live_activation_allowed", "writes_broker")) == (False, False, False)
    raw = written["brief_bytes"]
    assert isinstance(raw, bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and codec._canonical(body) == raw
    assert body["global_registry_ready"] is False and body["registry_sha256"] == review["registry_sha256"]
    assert body["scope"] == "P09_RECOVERY_CONTINUE_OPEN_OR_SAMPLE_V5"
    assert isinstance(disclosure := body["eligible_evidence"], dict)
    assert disclosure["billing_limitation_mode"] == params["billing_limitation_mode"] == _V5_BILLING_MODE
    assert isinstance(billing := disclosure["billing"], list)
    bill, = billing
    assert isinstance(bill, dict) and bill["billing_status"] == "UNAVAILABLE"
    assert bill["billing_limitation"] == "ACTUAL_MATCHED_BILL_NOT_AVAILABLE_AT_CUT"
    assert isinstance(cost := disclosure["cost_set"], dict)
    assert body["p09_recovery_evidence_sha256"] == result["evidence_sha256"]
    assert codec._canonical(body["p09_recovery_evidence"]) == result["evidence_bytes"]
    assert isinstance(failed := body["failed_open_continuation"], dict)
    assert failed["continuation_subtype"] == item["continuation_subtype"] == "FAILED_CLOSED_OBLIGATION"
    assert failed["economic_state"] == item["oc_economic_state"] == "FAILED_CLOSED"
    assert failed["obligation_id"] == str(item["oc_obligation_id"])
    assert failed["job_run_id"] == str(item["oc_job_run_id"])
    assert failed["event_ordinal"] == item["oc_obligation_event_ordinal"]
    assert failed["event_sha256"] == item["oc_obligation_event_sha256"]
    assert failed["request_receipt_sha256"] == item["oc_job_request_receipt_sha256"]
    assert failed["checkpoint_observation_receipt_sha256"] == item["oc_checkpoint_observation_receipt_sha256"]
    assert failed["overdue"] is True and failed["age_us"] == item["oc_age_us"]
    assert isinstance(tenant := params["tenant_id"], UUID)
    with admin.begin() as conn:
        v6._tenant(conn, params)
        retained_cost = conn.execute(text("""
            SELECT expected_entry_count,entry_manifest_root_sha256,total_effective_cost_minor
            FROM dayu_platform.model_cost_sets
            WHERE (tenant_id,cost_set_id,cost_set_version,cost_set_sha256,state,row_version)
                =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED',1)
        """), params).one()
        assert isinstance(cost["entry_count"], int) and cost["entry_count"] > 0
        assert retained_cost == (cost["entry_count"], cost["entry_manifest_root_sha256"], cost["total_effective_minor"])
        pause, matched = conn.execute(_V5_TRACE, params).all()
        assert pause[:3] == (0, "PAUSE_SAFETY_OR_INTEGRITY", False)
        assert matched[:3] == (1, "CONTINUE_OPEN_OR_SAMPLE", True)
        assert pause[4] == "POLICY_SNAPSHOT"
        assert matched[3:6] == (written["matched_trace_sha256"], "OPEN_CONTINUATION", item["input_item_sha256"])
        for row, matched_condition in ((pause, False), (matched, True)):
            assert isinstance(observed_bytes := row[6], bytes) and isinstance(threshold_bytes := row[7], bytes)
            observed: JsonValue = loads(observed_bytes)
            condition: JsonValue = loads(threshold_bytes)
            assert isinstance(observed, dict) and codec._canonical(observed) == observed_bytes
            assert isinstance(condition, dict) and codec._canonical(condition) == threshold_bytes
            assert observed["condition_value"] is matched_condition and condition["required_condition_value"] is True
            if matched_condition:
                assert observed["primary_predicate"] == {"kind": "SYSTEM_RULE", "code": "OPEN_CONTINUATION_OVERDUE"}
                assert observed["primary_observed"] == {"kind": "BOOLEAN", "value": True}
                assert condition["primary_threshold"] == {"kind": "BOOLEAN", "value": False}
            else:
                assert observed["primary_predicate"] is None
                assert observed["primary_observed"] == {"kind": "BOOLEAN", "value": False}
                assert condition["primary_threshold"] == {"kind": "BOOLEAN", "value": True}
        assert written["matched_precedence_ordinal"] == 1
        actor, _ = human._review_actor(conn, tenant)
    _verify_app_ack(admin, app, params, written, actor, monkeypatch)
    return written, actor


def _verify_app_ack(
    admin: Engine, app: Engine, params: _Row, written: _Row, actor: _Row, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """走原应用受限读取及确认，绑定精确简报身份并重放真实提交。"""
    v6._assert_rejected(app, publication._READ, {**params, **actor, "brief_input_sha256": "f" * 64},
                        "23514", "PUBLISHED_BRIEF_READ_TARGET_INVALID")
    v6._assert_rejected(app, bounded._HUMAN_ACK, {**written, **actor, "brief_sha256": "f" * 64},
                        "23514", "PUBLISHED_BRIEF_ACK_TARGET_INVALID")
    threshold._verify_application_adapter(admin, app, written, actor, monkeypatch)


def _coinstall_and_replay_existing_v5(
    admin: Engine, app: Engine, system: Engine, params: _Row, written: _Row, actor: _Row,
) -> None:
    """升级守卫后重新读取并确认升级前真实发布的 V5。"""
    with app.begin() as conn:
        v6._tenant(conn, actor)
        acknowledged = dict(conn.execute(bounded._HUMAN_ACK, {**written, **actor}).mappings().one())
    with admin.begin() as conn:
        v6._tenant(conn, params)
        prior_traces = conn.execute(_V5_TRACE, params).all()
        _install_billing_pause_publisher(conn)
    with system.begin() as conn:
        v6._tenant(conn, params)
        assert dict(conn.execute(_V5_PUBLISH, params).mappings().one()) == written
    app.dispose()
    with app.begin() as conn:
        v6._tenant(conn, actor)
        read = conn.execute(publication._READ, {**params, **actor}).mappings().one()
        assert (read["brief_id"], read["brief_version"], read["brief_sha256"], read["brief_bytes"]) == (
            written["brief_id"], written["brief_version"], written["brief_sha256"], written["brief_bytes"],
        )
        assert dict(conn.execute(bounded._HUMAN_ACK, {**written, **actor}).mappings().one()) == acknowledged
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(_V5_TRACE, params).all() == prior_traces
        assert conn.execute(trace._NO_WRITES).one() == (2, 1)


def _verify_estimate_conflict_cut(
    conn: Connection, params: _Row, disclosure: dict[str, JsonValue], pending_cost: _Row, conflict_cost: _Row,
) -> None:
    """从原估算和 Q88 截点核对最终账单、费用集、逐臂结果及简报。"""
    source = dict(conn.execute(_ESTIMATE_LINEAGE, pending_cost).mappings().one())
    estimate_keys = {**params, **pending_cost, **source}
    assert complete._decimal_estimate(conn.engine, estimate_keys, complete._P09_COMPLETE_COUNTS) == Decimal(4)
    estimate = complete._check_estimate(
        conn.engine, estimate_keys, source, pending_cost, complete._P09_COMPLETE_COUNTS, Decimal(4),
    )
    assert all(conflict_cost[key] is None for key in ("estimate_id", "estimate_version", "estimate_sha256"))
    assert isinstance(raw_conflict := conflict_cost["resolution_bytes"], bytes)
    conflict_evidence: JsonValue = loads(raw_conflict)
    assert isinstance(conflict_evidence, dict) and conflict_evidence["configured_estimate_sha256"] == estimate["estimate_sha256"]
    assert isinstance(bill_rows := disclosure["billing"], list)
    bill, = bill_rows
    assert isinstance(bill, dict)
    assert (bill["effective_minor"], bill["terminal_reservation_charged_minor"], bill["resolution_delta_minor"]) == (4, 4, 0)
    assert all(bill[key] is None for key in ("configured_estimate_id", "configured_estimate_version", "configured_estimate_sha256"))

    cut_pointer = dict(conn.execute(text("""
        SELECT cost_knowledge_cut_id,cost_knowledge_cut_version,cost_knowledge_cut_sha256
        FROM dayu_platform.model_cost_sets
        WHERE (tenant_id,cost_set_id,cost_set_version,cost_set_sha256,state,row_version)
            =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED',1)
    """), params).mappings().one())
    cut_identity = {**params, **cut_pointer}
    cut = conn.execute(cost_population._PERSISTED_CUT, cut_identity).mappings().one()
    assert all(cut[key] == conflict_cost[key] for key in cost_population._COMMIT)
    assert cut["cost_cutoff_at"] == params["cost_cutoff_at"]
    latest = conn.execute(cost_population._LATEST_RESOLUTION, {
        **conflict_cost, "cut_ordinal": cut["cost_knowledge_commit_ordinal"],
    }).mappings().one()
    assert all(latest[key] == conflict_cost[key] for key in (*cost_population._RESOLUTION, *cost_population._COMMIT))
    preimage, amounts = cost_population._read_cost_population_at_cut(conn, cut_identity)
    assert amounts == ((conflict_cost["invocation_id"], Decimal(4)),)
    assert isinstance(cost_set := disclosure["cost_set"], dict)
    assert cost_set["invocation_population_root_sha256"] == sha256(preimage).hexdigest()
    allocations = [dict(row) for row in conn.execute(_ALLOCATION_DISCLOSURE, {**cut_identity, **conflict_cost}).mappings()]
    assert len(allocations) == cost_set["entry_count"] and bill["allocations"] == allocations

    assert isinstance(outcomes_view := disclosure["outcomes"], dict)
    assert isinstance(portfolios := outcomes_view["portfolio_outcomes"], list)
    published = {row["arm_code"]: row for row in portfolios if isinstance(row, dict)}
    allocated = conn.execute(_ARM_MODEL_COST, params).mappings().all()
    assert len(allocated) == len(published) == 3 and set(published) == {"Q0", "A1", "A2"}
    assert sum(row["allocated_minor"] for row in allocated) == 4
    assert any(row["allocated_minor"] == 0 for row in allocated)
    for row in allocated:
        body = published[row["arm_code"]]
        assert body["outcome_sha256"] == row["outcome_sha256"]
        assert body["model_cost_minor"] == row["model_cost_minor"] == row["allocated_minor"]


def _verify_native_conflict_history(
    conn: Connection, params: _Row, bill_item: _Row, disclosure: JsonValue, *, estimated: bool,
) -> None:
    """读取原请求回执、先前账单与新费用版本，核对零调整和已封存费用。"""
    scope = {**params, **bill_item}
    pending_bill, conflict_bill = conn.execute(_Q51_CONFLICT_CHAIN, scope).mappings().all()
    assert (pending_bill["bill_match_generation"], pending_bill["source_kind"], pending_bill["billing_status"]) == (
        1, "PENDING_RECEIPT", "PENDING",
    )
    assert (conflict_bill["bill_match_generation"], conflict_bill["source_kind"], conflict_bill["billing_status"]) == (
        2, "CONFLICT_RECEIPT", "CONFLICT",
    )
    assert conflict_bill["prior_billing_status"] == "PENDING"
    for field in ("id", "version", "sha256"):
        assert conflict_bill[f"prior_match_{field}"] == pending_bill[f"match_{field}"]
        assert conflict_bill[f"match_{field}"] == bill_item[f"bs_match_{field}"]
    assert pending_bill["request_receipt_sha256"] == conflict_bill["request_receipt_sha256"]
    assert pending_bill["writer_xid"] != conflict_bill["writer_xid"]
    assert pending_bill["provider_operation_identity_sha256"] == conflict_bill["provider_operation_identity_sha256"]
    for bill in (pending_bill, conflict_bill):
        assert bill["provider_operation_identity_state"] == bill["q32_operation_state"] == "OBSERVED"
        assert bill["provider_operation_id"] == bill["q32_operation_id"]
        assert isinstance(bill["provider_operation_id"], str) and bill["provider_operation_id"]

    pending_cost, conflict_cost = (dict(row) for row in conn.execute(_Q52_CONFLICT_CHAIN, scope).mappings())
    basis, amount = ("ESTIMATE", 4) if estimated else ("MAX", 100)
    assert (pending_cost["cost_resolution_version"], pending_cost["source_kind"]) == (
        1, "CONFIGURED_ESTIMATE" if estimated else "RESERVATION_TERMINAL",
    )
    assert (conflict_cost["cost_resolution_version"], conflict_cost["source_kind"]) == (2, "BILLING_SOURCE")
    assert pending_cost["cost_resolution_id"] == conflict_cost["cost_resolution_id"]
    for bill, cost in ((pending_bill, pending_cost), (conflict_bill, conflict_cost)):
        assert cost["billing_source_generation"] == bill["bill_match_generation"]
        assert cost["billing_source_status"] == cost["billing_status"] == bill["billing_status"]
        assert cost["effective_cost_basis"] == basis
        assert (cost["terminal_reservation_charged_minor"], cost["effective_charge_minor"], cost["adjustment_minor"]) == (
            amount, amount, 0,
        )
        for field in ("id", "version", "sha256"):
            assert cost[f"billing_source_{field}"] == bill[f"match_{field}"]
    for field in ("id", "version", "sha256"):
        assert conflict_cost[f"prior_cost_resolution_{field}"] == pending_cost[f"cost_resolution_{field}"]
        assert conflict_cost[f"cost_resolution_{field}"] == bill_item[f"bs_cost_resolution_{field}"]
    assert conflict_cost["prior_effective_charge_minor"] == pending_cost["effective_charge_minor"]
    assert pending_cost["writer_xid"] != conflict_cost["writer_xid"]
    assert isinstance(cutoff := params["cost_cutoff_at"], datetime)
    assert isinstance(pending_at := pending_cost["created_at"], datetime)
    assert isinstance(conflict_at := conflict_cost["created_at"], datetime)
    assert pending_at < conflict_at <= cutoff
    assert isinstance(prior_commit := pending_cost["cost_knowledge_commit_ordinal"], int)
    assert conflict_cost["prior_cost_knowledge_commit_ordinal"] == prior_commit
    assert conflict_cost["cost_knowledge_commit_ordinal"] == prior_commit + 1
    assert conflict_cost["prior_cost_knowledge_manifest_root_sha256"] == pending_cost["cost_knowledge_manifest_root_sha256"]
    assert conflict_cost["prior_cost_knowledge_commit_sha256"] == pending_cost["cost_knowledge_commit_sha256"]

    assert isinstance(disclosure, dict) and isinstance(cost_set := disclosure["cost_set"], dict)
    retained_cost = conn.execute(text("""
        SELECT expected_entry_count,entry_manifest_root_sha256,total_effective_cost_minor
        FROM dayu_platform.model_cost_sets
        WHERE (tenant_id,cost_set_id,cost_set_version,cost_set_sha256,state,row_version)
            =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED',1)
    """), params).one()
    assert retained_cost == (cost_set["entry_count"], cost_set["entry_manifest_root_sha256"], amount)
    assert cost_set["total_effective_minor"] == amount
    allocated = conn.execute(text("""
        SELECT count(*),sum(coalesce(arm_allocated_minor,shared_allocated_minor)),
               bool_and(effective_minor=:amount AND effective_cost_basis=:basis
                        AND billing_status='CONFLICT' AND resolution_delta_minor=0)
        FROM dayu_platform.model_cost_set_entries
        WHERE (tenant_id,cost_set_id,cost_set_version,cost_set_sha256,cost_set_state,
               invocation_id,invocation_version,intent_sha256,cost_resolution_id,cost_resolution_version,cost_resolution_sha256,
               cost_knowledge_commit_ordinal,cost_knowledge_manifest_root_sha256,cost_knowledge_commit_sha256)
            =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED',
              :bs_invocation_id,:bs_invocation_version,:bs_invocation_intent_sha256,
              :bs_cost_resolution_id,:bs_cost_resolution_version,:bs_cost_resolution_sha256,
              :cost_knowledge_commit_ordinal,:cost_knowledge_manifest_root_sha256,:cost_knowledge_commit_sha256)
    """), {**scope, **conflict_cost, "amount": amount, "basis": basis}).one()
    assert allocated == (cost_set["entry_count"], amount, True)
    if estimated:
        _verify_estimate_conflict_cut(conn, params, disclosure, pending_cost, conflict_cost)


def _verify_billing_pause(
    admin: Engine, app: Engine, system: Engine, params: _Row, bill_item: _Row, failed_item: _Row,
    result: _Row, review: _Row, monkeypatch: pytest.MonkeyPatch, *, billing_mode: str, conflict: bool, estimated: bool,
) -> None:
    """核对账单第一命中、Q72 完整父键、发布和应用回执恢复。"""
    predicate = "BILLING_CONFLICT" if conflict else "BILLING_ACTUAL_ALWAYS"
    status = "CONFLICT" if conflict else "UNAVAILABLE"
    source_kind = "CONFLICT_RECEIPT" if conflict else "NO_BILL_CAPABILITY"
    v6._assert_rejected(app, _V6_PUBLISH, params, "42501", f"permission denied for function {_V6_ENTRY}")
    v6._assert_rejected(system, _V5_PUBLISH, params, "55000", "P09_BRIEF_RECOVERY_PROFILE_UNAVAILABLE")
    v6._assert_rejected(system, _V6_PUBLISH, {**params, "brief_input_sha256": "f" * 64},
                        "23514", "BOUNDED_BRIEF_PAIR_INVALID")
    with admin.execution_options(isolation_level="REPEATABLE READ").connect() as conn:
        transaction = conn.begin()
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_V6_ORPHAN, params).rowcount == 1
        with pytest.raises(DBAPIError) as orphan:
            transaction.commit()
    o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(trace._NO_WRITES).one() == (0, 0)
    written = publication._commit_replay(system, _V6_PUBLISH, params, monkeypatch)
    assert (written["algorithm_version"], written["verdict"], written["review_status"]) == (
        6, "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED",
    )
    assert tuple(written[name] for name in ("executable", "live_activation_allowed", "writes_broker")) == (False, False, False)
    assert written["matched_precedence_ordinal"] == 0
    assert isinstance(raw := written["brief_bytes"], bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and codec._canonical(body) == raw
    assert body["scope"] == "P09_RECOVERY_BILLING_PAUSE_V6" and body["global_registry_ready"] is False
    assert body["registry_sha256"] == review["registry_sha256"]
    assert body["p09_recovery_evidence_sha256"] == result["evidence_sha256"]
    assert codec._canonical(body["p09_recovery_evidence"]) == result["evidence_bytes"]
    assert isinstance(failed := body["failed_open_continuation"], dict)
    assert failed["economic_state"] == "FAILED_CLOSED" and failed["overdue"] is True
    assert failed["event_sha256"] == failed_item["oc_obligation_event_sha256"]
    assert isinstance(primary := body["primary_billing_pause"], dict)
    assert primary["predicate"] == predicate and primary["billing_status"] == status
    assert primary["effective_basis"] == bill_item["bs_effective_cost_basis"]
    assert primary["billing_limitation_mode"] == params["billing_limitation_mode"] == billing_mode
    assert primary["source"] == {
        "input_item_ordinal": bill_item["input_item_ordinal"],
        "source_kind": "BILLING_STATUS",
        "input_item_sha256": bill_item["input_item_sha256"],
        "source_sha256": bill_item["source_sha256"],
    }
    assert isinstance(disclosure := body["eligible_evidence"], dict) and isinstance(bills := disclosure["billing"], list)
    bill, = bills
    assert isinstance(bill, dict) and bill == primary["retained_bill"] and bill["billing_status"] == status
    assert bill["cost_resolution_sha256"] == bill_item["bs_cost_resolution_sha256"]
    assert bill["billing_limitation"] == "ACTUAL_MATCHED_BILL_NOT_AVAILABLE_AT_CUT"
    assert isinstance(tenant := params["tenant_id"], UUID)
    with admin.begin() as conn:
        v6._tenant(conn, params)
        original = conn.execute(_Q51, {**params, **bill_item}).one()
        assert original == (source_kind, status, bill["request_receipt_sha256"], bill["bill_match_sha256"])
        if conflict:
            _verify_native_conflict_history(conn, params, bill_item, disclosure, estimated=estimated)
        matched, = conn.execute(_V5_TRACE, params).all()
        assert matched[:6] == (0, "PAUSE_SAFETY_OR_INTEGRITY", True, written["matched_trace_sha256"],
                               "BILLING_STATUS", bill_item["input_item_sha256"])
        assert isinstance(observed_bytes := matched[6], bytes) and isinstance(threshold_bytes := matched[7], bytes)
        observed: JsonValue = loads(observed_bytes)
        required: JsonValue = loads(threshold_bytes)
        assert isinstance(observed, dict) and codec._canonical(observed) == observed_bytes
        assert isinstance(required, dict) and codec._canonical(required) == threshold_bytes
        assert observed["condition_value"] is True and required["required_condition_value"] is True
        assert observed["primary_predicate"] == {"kind": "SYSTEM_RULE", "code": predicate}
        assert observed["primary_observed"] == {"kind": "BOOLEAN", "value": conflict}
        assert required["primary_threshold"] == {"kind": "BOOLEAN", "value": not conflict}
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)
        actor, _ = human._review_actor(conn, tenant)
    _verify_app_ack(admin, app, params, written, actor, monkeypatch)


@pytest.mark.parametrize(("release", "billing_mode", "conflict", "estimated"), [
    pytest.param(True, _V5_BILLING_MODE, False, False, id="recovery-reviewed"),
    pytest.param(False, _V5_BILLING_MODE, False, False, id="recovery-unreviewed"),
    pytest.param(True, _V6_BILLING_MODE, False, False, id="billing-pause-reviewed"),
    pytest.param(True, _V5_BILLING_MODE, True, False, id="billing-conflict-reviewed"),
    pytest.param(True, _V5_BILLING_MODE, True, True, id="billing-conflict-estimate-reviewed"),
    pytest.param(True, _V6_BILLING_MODE, True, False, id="billing-conflict-priority"),
])
def test_p09_observes_native_deadline_after_same_unit_pending_outcome(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, release: bool, billing_mode: str,
    conflict: bool, estimated: bool,
) -> None:
    """从原生委托到期走到独立 SYSTEM 封存、受审发布和应用确认。"""
    admin, app = shadow_v6_candidate_pg
    billing_pause = conflict or billing_mode == _V6_BILLING_MODE
    upgrade_after_v5 = release and not billing_pause
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=30))
    prepare_assessment = eligible.peer.seed_retained_peer_reject
    if estimated:
        prepare_assessment = partial(
            eligible.peer.seed_retained_peer_reject,
            build_outcome=lambda arc, invocation, raw: complete._complete_outcome(
                invocation, arc, complete._P09_COMPLETE_COUNTS, raw=raw,
            ),
            prepare_sent_cost=complete._prepare_p09_complete,
            revise_sent_cost=complete._settle_p09_complete,
        )
    elif conflict:
        if billing_mode == _V5_BILLING_MODE:
            prepare_assessment = partial(
                eligible.peer.seed_retained_peer_reject,
                build_outcome=partial(cost_writers._provider_outcome, usage_kind=UsageKindV1.UNAVAILABLE),
                prepare_sent_cost=cost_writers._prepare_before_cost_writers,
                revise_sent_cost=cost_writers._settle_with_cost_writers,
            )
        else:
            prepare_assessment = partial(
                eligible.peer.seed_retained_peer_reject,
                build_outcome=billing_conflict.build_observed_conflict_outcome,
                prepare_sent_cost=billing_conflict.prepare_pending_sent_cost_fixture,
                revise_sent_cost=billing_conflict.prepare_conflicted_sent_cost_fixture,
            )
    unit, claim, assessment, sources = eligible.peer.prepare_peer_no_effect(
        admin, app, monkeypatch, prepare_assessment=prepare_assessment,
    )
    delegation.recovery.install_staged_o15_recovery_fixture(admin)
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(obligation := unit["obligation_id"], UUID)
    assert isinstance(identity := unit["continuation_request_identity_sha256"], str)
    assert isinstance(due := unit["original_available_at"], datetime)
    assert isinstance(deadline := unit["deadline_at"], datetime)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    queued = enqueue_settlement_job(
        PostgresJobStore(create_platform_session_factory(app)), scope, obligation, identity,
    )
    assert (queued.original_available_at, queued.deadline_at) == (due, deadline)
    deadline_keys = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    with admin.begin() as conn:
        v6._tenant(conn, deadline_keys)
        peers = _install_pending_outcome(conn, sources)
        _install_publisher_predecessors(conn)

    with confirmation.staged_system_engine(admin) as writer:
        with writer.begin() as conn:
            v6._tenant(conn, claim)
            q77 = dict(conn.execute(confirmation._CONFIRM, unit).mappings().one())
            assert q77["job_run_id"] == queued.job_id
        delegated = _delegate_without_ack(writer, deadline_keys, monkeypatch)
        assert delegated["state"] == "SETTLEMENT_DELEGATED"

        _wait_until(admin, due)
        with admin.begin() as conn:
            v6._tenant(conn, deadline_keys)
            population = eligible._freeze_population(conn, unit)
            prepare = partial(_prepare_recovery_policy, billing_mode=billing_mode)
            end = eligible._prepare_evaluation_window(conn, unit, prepare, lead_seconds=12)
        approval = _approve_recovery_registry(admin, deadline_keys, monkeypatch, release=release)
        if billing_pause:
            approval = _approve_billing_pause_registry(admin, approval, monkeypatch)
        with admin.begin() as conn:
            v6._tenant(conn, deadline_keys)
            keys = eligible._draft(conn, unit, assessment.resolution, population, monkeypatch, None, prepared_end=end)
            incident.seed_brief_incident_genesis_fixture(conn, keys)
        common, retained = _publish_pending_outcome(admin, writer, keys, delegated, peers)
        assert isinstance(start := common["return_observation_start_at"], datetime)
        assert isinstance(cutoff := common["as_of_at"], datetime)
        assert start <= due < cutoff < deadline
        assert cutoff == common["return_observation_end_at"]
        assert retained["observed_at"] == cutoff
        keys = {**keys, "outcome_snapshot_sha256": common["outcome_snapshot_sha256"]}
        old_outcome = _historical_snapshot(admin, keys)
        prior = deadline_proof._source_snapshot(admin, deadline_keys)
        ready = recovery._job_snapshot(admin, tenant)

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            install_staged_settlement_deadline_commit_fixture(conn)
            for name, pin in _DEADLINE_OBSERVATION_PINS:
                conn.exec_driver_sql(codec._pinned(p09._SOURCE / name, pin).decode(),
                                     execution_options=archive._NO_PARAMETERS)
            for name, pin in (
                ("p09-human-brief-recovery-builder.sql", _V5_BUILDER_PIN),
                ("p09-human-brief-recovery-publish.sql", _V5_PUBLISH_PIN),
            ):
                conn.exec_driver_sql(codec._pinned(p09._SOURCE / name, pin).decode(),
                                     execution_options=archive._NO_PARAMETERS)
            if not upgrade_after_v5:
                _install_billing_pause_publisher(conn)
        p09._approve_capacity(admin, keys, settlement_events=3)
        assert isinstance(writer_login := writer.url.username, str)
        approve_staged_settlement_deadline_fixture(admin, tenant, writer_login)

        _wait_until(admin, deadline)
        with writer.begin() as conn:
            v6._tenant(conn, deadline_keys)
            failed = dict(conn.execute(deadline_commit._CALL, deadline_keys).mappings().one())
        assert (failed["event_ordinal"], failed["knowledge_commit_ordinal"]) == (2, 3)
        with admin.begin() as conn:
            v6._tenant(conn, deadline_keys)
            confirmed, terminal = (dict(row) for row in conn.execute(_CONTINUATION_EVENTS, deadline_keys).mappings())
            checkpoint = conn.execute(delegation._CHECKPOINT, unit).mappings().one()
        assert (checkpoint["state"], checkpoint["failure_code"], checkpoint["closed_at"]) == (
            "FAILED_CLOSED", "SETTLEMENT_DEADLINE_EXCEEDED", delegated["closed_at"],
        )
        assert isinstance(confirmed_at := confirmed["created_at"], datetime) and confirmed_at <= cutoff
        assert confirmed_at == q77["created_at"] and confirmed["event_kind"] == "ENQUEUE_CONFIRMED"
        assert terminal["prior_event_sha256"] == confirmed["event_sha256"]
        assert terminal["job_request_receipt_sha256"] == confirmed["job_request_receipt_sha256"] == q77["request_receipt_sha256"]
        assert terminal["created_at"] == terminal["business_effective_at"] == failed["operation_observed_at"]
        assert terminal["event_sha256"] == failed["event_sha256"]
        closed = deadline_proof._source_snapshot(admin, deadline_keys)
        for name in prior.keys() - deadline_commit._PROGRESS_TABLES:
            assert closed[name] == prior[name], name
        artifacts = witness._artifact_snapshot(admin, deadline_keys)
        assert recovery._job_snapshot(admin, tenant) == ready
        with writer.begin() as conn:
            v6._tenant(conn, deadline_keys)
            assert dict(conn.execute(delegation._CALL, deadline_keys).mappings().one()) == delegated

        v6._assert_rejected(app, p09._SEAL, keys, "42501", f"permission denied for function {p09._ENTRY}")
        with confirmation.staged_system_engine(admin) as observer:
            assert observer.url.username != writer_login
            rr = observer.execution_options(isolation_level="REPEATABLE READ")
            with rr.begin() as conn:
                v6._tenant(conn, keys)
                sealed = dict(conn.execute(p09._SEAL, keys).mappings().one())
            assert (sealed["state"], sealed["brief_input_version"], sealed["open_continuation_item_count"]) == (
                "SEALED", 2, 1,
            )
            assert sealed["last_observed_event_ordinal"] == 2
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                p09._verify_staged_hashes(conn, sealed)
                rows = [dict(row) for row in conn.execute(brief._READ, sealed).mappings()]
            item, = [row for row in rows if row["source_kind"] == "OPEN_CONTINUATION"]
            _assert_failed_item(item, sealed, terminal, q77, retained, due, deadline)

            first_metrics = opened._read_p09_metrics(admin, {**keys, **sealed})
            _assert_recovery_metrics(first_metrics, terminal, item, due)
            with rr.begin() as conn:
                v6._tenant(conn, keys)
                assert dict(conn.execute(p09._SEAL, keys).mappings().one()) == sealed
            assert opened._read_p09_metrics(admin, {**keys, **sealed}) == first_metrics
            params = {**keys, **sealed}
            if billing_pause:
                bill_item, = [row for row in rows if row["source_kind"] == "BILLING_STATUS"]
                _verify_billing_pause(
                    admin, app, rr, params, bill_item, item, first_metrics, approval, monkeypatch,
                    billing_mode=billing_mode, conflict=conflict, estimated=estimated,
                )
            else:
                published = _verify_recovery_publication(
                    admin, app, rr, params, item, first_metrics, approval, monkeypatch, release=release,
                )
                if upgrade_after_v5:
                    assert published is not None
                    _coinstall_and_replay_existing_v5(admin, app, rr, params, *published)

    assert _historical_snapshot(admin, keys) == old_outcome
    assert deadline_proof._source_snapshot(admin, deadline_keys) == closed
    assert witness._artifact_snapshot(admin, deadline_keys) == artifacts
    assert recovery._job_snapshot(admin, tenant) == ready
