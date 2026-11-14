"""用合成独立审核凭据验收原 Q69/Q60 的原子暂停写入。"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from json import loads
from pathlib import Path
from queue import Queue
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_f0_predecessor_lineage as locks
from tests.integration.investment import test_b0_human_brief_eligible_evidence as evidence
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_incident_items as safety
from tests.integration.investment import test_b0_human_brief_input_seal as sealing
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_human_review_same_cut as human_review
from tests.integration.investment import test_b0_ledger_integrity_t1_publication as q84
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_human_review_action as action
from tests.integration.investment import test_b0_staged_ledger_safety_incident as q45
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_PIN = "aec1a7c84ba4568862952019d5a166a70e341a6571f74a16ad18231db5acfb31"
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-bounded-pause.sql"
_ACK_SOURCE = _SOURCE.with_name("bounded-brief-human-ack.sql")
_ACK_PIN = "c03928e952c74c1613454c9cd18f8472e6a128bd361ffac72c4b0ea97d456255"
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
_HUMAN_ACK = text("""
    SELECT a.* FROM dayu_shadow_execution.record_published_brief_acknowledgement_v1(
        :tenant,:operation,:brief_id,CAST(:brief_version AS bigint),CAST(:brief_sha256 AS char(64)),:bearer
    ) a
""")
_HUMAN_ACK_LOSS = "synthetic published brief human ACK lost"


def _assert_revoked_while_waiting(admin: Engine, app: Engine, intent: final._Row) -> None:
    """等待同一动作锁时撤销授权，确认应用重查后拒绝且没有留下事件。"""
    pending = {**intent, "operation": uuid4()}
    waiting: Queue[int] = Queue()

    def attempt() -> None:
        """发出应用确认并报告实际后端，授权撤销应作为数据库错误返回。"""
        with app.begin() as conn:
            v6._tenant(conn, pending)
            pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(pid, int)
            waiting.put(pid)
            conn.execute(_HUMAN_ACK, pending).one()

    with ThreadPoolExecutor(max_workers=1) as threads, admin.connect() as blocker, admin.connect() as observer:
        with blocker.begin():
            v6._tenant(blocker, pending)
            blocker_pid = blocker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(blocker_pid, int)
            blocker.execute(text("""
                SELECT pg_advisory_xact_lock(hashtextextended(
                    'dayu.shadow-review-action.v1/'||CAST(:tenant AS text)||'/'||
                    CAST(:actor AS text)||'/'||CAST(:operation AS text),0))
            """), pending)
            contender = threads.submit(attempt)
            locks._await_f0_lock_wait(observer, waiting.get(timeout=5), blocker_pid)
            assert blocker.execute(text("""
                UPDATE dayu_platform.api_tokens SET status='revoked' WHERE tenant_id=:tenant AND id=:token
            """), pending).rowcount == 1
        with pytest.raises(DBAPIError) as denied:
            contender.result(timeout=5)
        o44._assert_rejection(denied.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
    with admin.begin() as conn:
        v6._tenant(conn, pending)
        assert conn.execute(text(f"""
            SELECT count(*) FROM {action._ACTION} WHERE tenant_id=:tenant AND operation_id=:operation
        """), pending).scalar_one() == 0


def _install_eligible_successor(conn: Connection) -> None:
    """保留冻结的 V1 事故夹具后，装载原生 Q84、O45 及经摘要校验的 V2。"""
    for source, pin in ((trace._PATH / "human-brief-thresholds.sql", trace._THRESHOLD_PIN),
                        (evidence._SQL, evidence._PIN)):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
    q84.install_ledger_integrity_t1_publication_fixture(conn)
    q45._install(conn)
    successor = _SOURCE.with_name("human-brief-eligible-pause.sql")
    digest = "eba4e251f39f620c05e55c0232fa94b5eb8a439631d97e7d59eb515a97b843dd"
    conn.exec_driver_sql(codec._pinned(successor, digest).decode(), execution_options=archive._NO_PARAMETERS)
    exposed = conn.execute(text("""
        SELECT p.proname,r.role_name
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        CROSS JOIN unnest(ARRAY['dayu_platform_app','dayu_platform_system_executor','dayu_platform_audit',
            'dayu_brief_gate_reviewer','dayu_bounded_brief_registry_reviewer','dayu_eligible_brief_registry_reviewer']) r(role_name)
        WHERE n.nspname='dayu_platform' AND (p.proname LIKE '%eligible_brief_pause%v2'
           OR p.proname='_eligible_brief_native_incidents_v2')
          AND has_function_privilege(r.role_name,p.oid,'EXECUTE')
    """)).all()
    assert exposed == [("persist_eligible_brief_pause_v2", "dayu_platform_system_executor")]


@pytest.mark.parametrize(("registry_reviewed", "coinstall_eligible"), [
    pytest.param(True, False, id="independent-registry"),
    pytest.param(False, False, id="only-gate-approved"),
    pytest.param(True, True, id="with-eligible-successor"),
])
def test_bounded_pause_atomic_brief_requires_separate_registry_and_recovers_exact_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    registry_reviewed: bool, coinstall_eligible: bool,
) -> None:
    """真实封存和门槛证据之上验证独立审核、双表回滚和精确重放。"""
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=gate._prepare_policy)
    with admin.begin() as conn:
        sealing.install_human_brief_input_seal_fixture(conn)
        for source, pin in ((gate._SOURCE, gate._PIN), (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
                            (_SOURCE, _PIN)):
            conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
        human_review._install_review(conn)
        conn.exec_driver_sql(codec._pinned(_ACK_SOURCE, _ACK_PIN).decode(), execution_options=archive._NO_PARAMETERS)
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
            if coinstall_eligible:
                _install_eligible_successor(conn)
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

        tenant = keys["tenant_id"]
        assert isinstance(tenant, UUID)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            principal, historical_authority = human_review._review_actor(conn, tenant)
        intent = {**written, **principal}
        v6._assert_rejected(
            app, _HUMAN_ACK, {**intent, "brief_sha256": "0" * 64}, "23514", "PUBLISHED_BRIEF_ACK_TARGET_INVALID",
        )
        v6._assert_rejected(
            app.execution_options(isolation_level="REPEATABLE READ"), _HUMAN_ACK, intent,
            "25001", "PUBLISHED_BRIEF_ACK_REQUIRES_READ_COMMITTED",
        )
        legacy = {**brief, **principal, "operation": uuid4()}
        with app.begin() as conn:
            v6._tenant(conn, legacy)
            conn.execute(action._RECORD, legacy).scalar_one()
        v6._assert_rejected(app, _HUMAN_ACK, {**intent, "operation": legacy["operation"]},
                            "23505", "PUBLISHED_BRIEF_ACK_CONFLICT")
        acknowledged: final._Row = {}
        original_commit = app.dialect.do_commit
        with app.connect() as first:
            writer_backend = first.connection.driver_connection

            def lose_human_ack(connection: PoolProxiedConnection) -> None:
                """确认真实提交后，只丢弃当前应用连接的响应。"""
                original_commit(connection)
                if connection.driver_connection is writer_backend:
                    raise OSError(_HUMAN_ACK_LOSS)

            with monkeypatch.context() as patch:
                patch.setattr(app.dialect, "do_commit", lose_human_ack)
                with pytest.raises(OSError, match=_HUMAN_ACK_LOSS), first.begin():
                    v6._tenant(first, intent)
                    acknowledged.update(first.execute(_HUMAN_ACK, intent).mappings().one())
            first.invalidate()
        with app.begin() as independent:
            assert independent.connection.driver_connection is not writer_backend
            v6._tenant(independent, intent)
            assert dict(independent.execute(_HUMAN_ACK, intent).mappings().one()) == acknowledged

        with pytest.raises(DBAPIError) as raw_write, admin.begin() as conn:
            v6._tenant(conn, intent)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            conn.exec_driver_sql("INSERT INTO dayu_shadow_execution.published_brief_acknowledgements_v1 DEFAULT VALUES")
        o44._assert_rejection(raw_write.value, "42501", "permission denied for table published_brief_acknowledgements_v1")

        with admin.begin() as conn:
            v6._tenant(conn, intent)
            saved = conn.execute(text(f"""
                SELECT a.actor_id,a.token_id,a.user_role_id,a.role_id,a.role_permission_id,a.permission_id,
                       p.brief_sha256,b.matched_trace_sha256,p.recorded_at=a.recorded_at
                FROM {action._ACTION} a
                JOIN dayu_shadow_execution.published_brief_acknowledgements_v1 p USING (tenant_id,actor_id,operation_id)
                JOIN dayu_platform.human_decision_briefs b
                USING (tenant_id,brief_id,brief_version,brief_sha256)
                WHERE a.operation_id=:operation AND a.brief_input_sha256=p.brief_input_sha256
            """), intent).one()
            assert tuple(saved) == (*historical_authority, written["brief_sha256"], written["matched_trace_sha256"], True)
            assert conn.exec_driver_sql("""
                SELECT count(*) FROM dayu_shadow_execution.published_brief_acknowledgements_v1
            """).scalar_one() == 1
        _assert_revoked_while_waiting(admin, app, intent)
