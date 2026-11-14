"""用合成独立审核凭据验收原 Q69/Q60 的原子暂停写入。"""

from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_incident_items as safety
from tests.integration.investment import test_b0_human_brief_input_seal as sealing
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_PIN = "aec1a7c84ba4568862952019d5a166a70e341a6571f74a16ad18231db5acfb31"
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-bounded-pause.sql"
_REVIEWER = "dayu_bounded_brief_registry_reviewer"
_REVIEW = text("""
    INSERT INTO dayu_platform.staged_bounded_brief_registry_reviews_v1 (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,1,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_SAVE = text("""
    SELECT b.* FROM dayu_platform.persist_bounded_brief_pause_v1(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) b
""")
_ACK = "synthetic bounded Q69 Q60 commit ACK lost"


@pytest.mark.parametrize("registry_reviewed", [True, False], ids=["independent-registry", "only-gate-approved"])
def test_bounded_pause_atomic_brief_requires_separate_registry_and_recovers_exact_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, registry_reviewed: bool,
) -> None:
    """真实封存和门槛证据之上验证独立审核、双表回滚和精确重放。"""
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=gate._prepare_policy)
    with admin.begin() as conn:
        sealing.install_human_brief_input_seal_fixture(conn)
        for source, pin in ((gate._SOURCE, gate._PIN), (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
                            (_SOURCE, _PIN)):
            conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
        registry = conn.exec_driver_sql("SELECT dayu_platform._bounded_brief_registry_manifest_v1()").scalar_one()
        assert isinstance(registry, dict) and registry["global_registry_ready"] is False
        parent = dict(conn.execute(policy._POLICY, unit).mappings().one())
        v6._tenant(conn, unit)
        head, _ = sealing.settlement.seed_settlement_knowledge_genesis(conn, unit)
        sealing.settlement._insert(conn, "settlement_knowledge_heads", head)
    raw = parent["policy_bytes"]
    assert isinstance(raw, bytes)
    approval = {**parent, **unit, "profile_code": gate._PROFILE, "gate_code": gate._GATE, "review_id": uuid4(),
                "policy_bytes_sha256": sha256(raw).hexdigest(), "review_sha256": sha256(b"synthetic gate review").hexdigest()}
    review = {**approval, "registry_sha256": codec._domain_hash("DAYU_BOUNDED_BRIEF_REGISTRY_V1", codec._canonical(registry)),
              "gate_review_id": approval["review_id"], "review_id": uuid4(),
              "review_sha256": sha256(b"synthetic independent registry review").hexdigest()}
    with gate._reviewer(admin) as reviewer:
        with reviewer.begin() as conn:
            v6._tenant(conn, approval)
            conn.execute(gate._INSERT, approval)
        with pytest.raises(DBAPIError) as split, reviewer.begin() as conn:
            v6._tenant(conn, review)
            conn.execute(_REVIEW, review)
        o44._assert_rejection(split.value, "42501", "permission denied for table staged_bounded_brief_registry_reviews_v1")
    if registry_reviewed:
        with monkeypatch.context() as patch:
            patch.setattr(gate, "_ROLE", _REVIEWER)
            with gate._reviewer(admin) as reviewer:
                with pytest.raises(DBAPIError) as unauthorized_manifest, reviewer.begin() as conn:
                    v6._tenant(conn, review)
                    conn.execute(_REVIEW, {**review, "registry_sha256": "f" * 64})
                o44._assert_rejection(unauthorized_manifest.value, "23514", "BOUNDED_BRIEF_REGISTRY_REVIEW_INVALID")
                with reviewer.begin() as conn:
                    v6._tenant(conn, review)
                    conn.execute(_REVIEW, review)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(final._FINAL, keys).one()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            prior = incident.seed_brief_incident_genesis_fixture(conn, keys)
            safety._append_fixture(conn, keys, prior, kind="REVERSAL_GAP")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            brief = dict(conn.execute(sealing._SEAL, keys).mappings().one())
        v6._assert_rejected(app, _SAVE, {**brief, "tenant": keys["tenant"]},
                            "42501", "permission denied for function persist_bounded_brief_pause_v1")
        if not registry_reviewed:
            with pytest.raises(DBAPIError) as rejected, rr.begin() as conn:
                v6._tenant(conn, keys)
                conn.execute(_SAVE, brief).one()
            o44._assert_rejection(rejected.value, "55000", "BOUNDED_BRIEF_PUBLICATION_UNAVAILABLE")
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                assert conn.execute(trace._NO_WRITES).one() == (0, 0)
            return

        with rr.begin() as conn:
            v6._tenant(conn, keys)
            with conn.begin_nested() as attempt:
                conn.execute(_SAVE, brief).one()
                attempt.rollback()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        with pytest.raises(DBAPIError) as orphan, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(text("""
                INSERT INTO dayu_platform.human_decision_brief_precedence_traces
                SELECT (x.trace).* FROM dayu_platform.human_decision_brief_inputs b
                CROSS JOIN LATERAL dayu_platform._build_bounded_brief_pause_v1(b,clock_timestamp()) x
                WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
                    =(:tenant_id,:brief_input_id,:brief_input_version)
            """), brief).rowcount == 1
        o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        written: final._Row = {}
        commit = rr.dialect.do_commit
        with rr.connect() as conn:
            backend = conn.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """提交实际事务后对当前后端注入合成确认丢失。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), conn.begin():
                    v6._tenant(conn, keys)
                    written.update(conn.execute(_SAVE, brief).mappings().one())
            conn.invalidate()
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.connection.driver_connection is not backend
            assert dict(conn.execute(_SAVE, brief).mappings().one()) == written
        assert (written["verdict"], written["review_status"], written["executable"],
                written["live_activation_allowed"], written["writes_broker"]) == (
            "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED", False, False, False,
        )
        binary = written["brief_bytes"]
        assert isinstance(binary, bytes)
        document: JsonValue = loads(binary)
        assert isinstance(document, dict) and document["global_registry_ready"] is False
        assert document["registry_sha256"] == review["registry_sha256"]
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(trace._NO_WRITES).one() == (1, 1)
