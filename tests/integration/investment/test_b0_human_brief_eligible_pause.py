"""在隔离 PostgreSQL 验收已结算证据触发暂停、简报及人工确认。"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from json import loads
from queue import Queue
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, PoolProxiedConnection, TextClause, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_eligible_outcome_publication as outcome
from tests.integration.investment import test_b0_f0_predecessor_lineage as locks
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_evidence as evidence
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as genesis
from tests.integration.investment import test_b0_human_brief_input_seal as seal
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_ledger_integrity_t1_publication as q84
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_ledger_safety_incident as o45
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = outcome._Row
_SOURCE = bounded._SOURCE.with_name("human-brief-eligible-pause.sql")
_PIN = "eba4e251f39f620c05e55c0232fa94b5eb8a439631d97e7d59eb515a97b843dd"
_READ_SOURCE = _SOURCE.with_name("published-brief-read.sql")
_READ_PIN = "ee04388aba05ff1cb1f544fd2a6dc3921cfc02b2d786a722f27bd6a751815c9f"
_REVIEWER = "dayu_eligible_brief_registry_reviewer"
_REVIEW = text("""
    INSERT INTO dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,2,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_SAVE = text("""
    SELECT b.* FROM dayu_platform.persist_eligible_brief_pause_v2(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) b
""")
_READ = text("""
    SELECT b.* FROM dayu_shadow_execution.read_published_brief_v1(
        :tenant,:brief_input_id,CAST(:brief_input_version AS bigint),:brief_input_sha256,:bearer) b
""")
_TRACE = text("""
    SELECT t.incident_id,t.incident_sha256,t.trace_sha256,t.precedence_ordinal,t.matched
    FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)
        =(:tenant_id,:brief_input_id,:brief_input_version)
""")


def _approve(admin: Engine, unit: _Row, monkeypatch: pytest.MonkeyPatch) -> _Row:
    """用两个独立数据库登录审核已经提交的合成政策和发布范围。"""
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        evidence._install(conn)
        q84.install_ledger_integrity_t1_publication_fixture(conn)
        o45._install(conn)
        for source, pin in (
            (gate._SOURCE, gate._PIN),
            (bounded._SOURCE, bounded._PIN),
            (_SOURCE, _PIN),
            (bounded._ACK_SOURCE, bounded._ACK_PIN),
            (_READ_SOURCE, _READ_PIN),
        ):
            conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
        registry = conn.exec_driver_sql("SELECT dayu_platform._eligible_brief_pause_registry_manifest_v2()").scalar_one()
        assert isinstance(registry, dict) and registry["global_registry_ready"] is False
        parent = dict(conn.execute(policy._POLICY, unit).mappings().one())
    raw = parent["policy_bytes"]
    assert isinstance(raw, bytes)
    approval = {**parent, **unit, "profile_code": gate._PROFILE, "gate_code": gate._GATE, "review_id": uuid4(),
                "policy_bytes_sha256": sha256(raw).hexdigest(), "review_sha256": sha256(b"synthetic ledger gate").hexdigest()}
    registry_review = {
        **approval, "registry_sha256": codec._domain_hash("DAYU_ELIGIBLE_BRIEF_PAUSE_REGISTRY_V2", codec._canonical(registry)),
        "gate_review_id": approval["review_id"], "review_id": uuid4(),
        "review_sha256": sha256(b"synthetic settled cohort pause registry").hexdigest(),
    }
    with gate._reviewer(admin) as actor:
        with actor.begin() as conn:
            v6._tenant(conn, approval)
            conn.execute(gate._INSERT, approval)
        v6._assert_rejected(actor, _REVIEW, registry_review, "42501",
                            "permission denied for table staged_eligible_brief_pause_registry_reviews_v2")
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_ROLE", _REVIEWER)
        with gate._reviewer(admin) as actor:
            v6._assert_rejected(actor, _REVIEW, {**registry_review, "registry_sha256": "f" * 64},
                                "23514", "ELIGIBLE_BRIEF_PAUSE_REVIEW_INVALID")
            with actor.begin() as conn:
                v6._tenant(conn, registry_review)
                conn.execute(_REVIEW, registry_review)
    return registry_review


def _commit_replay(engine: Engine, call: TextClause, params: _Row, monkeypatch: pytest.MonkeyPatch) -> _Row:
    """实际提交后丢弃响应，在不同物理连接上重放并逐字段核对。"""
    commit = engine.dialect.do_commit
    written: _Row = {}
    failure = "synthetic settled eligible brief ACK loss"
    with engine.connect() as conn:
        backend = conn.connection.driver_connection

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """保持服务端事务成功，只对这一客户端模拟响应丢失。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(failure)

        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=failure), conn.begin():
                v6._tenant(conn, params)
                written.update(conn.execute(call, params).mappings().one())
        conn.invalidate()
    with engine.begin() as conn:
        assert conn.connection.driver_connection is not backend
        v6._tenant(conn, params)
        assert dict(conn.execute(call, params).mappings().one()) == written
    return written



def _assert_read_revoked_while_blocked(admin: Engine, app: Engine, locator: _Row) -> None:
    """用实际表锁暂停两种读取，撤权提交后两种定位统一拒绝。"""
    pids: Queue[int] = Queue()

    def read(params: _Row) -> None:
        """从授权应用后端发起读取，并把真实后端 ID 交给锁观察连接。"""
        with app.begin() as conn:
            v6._tenant(conn, params)
            pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(pid, int)
            pids.put(pid)
            conn.execute(_READ, params).one()

    missing = {**locator, "brief_input_sha256": "e" * 64}
    with ThreadPoolExecutor(max_workers=2) as workers, admin.connect() as blocker, admin.connect() as observer:
        with blocker.begin():
            v6._tenant(blocker, locator)
            blocker.exec_driver_sql("LOCK TABLE dayu_platform.human_decision_briefs IN ACCESS EXCLUSIVE MODE")
            blocker_pid = blocker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert isinstance(blocker_pid, int)
            attempts = (workers.submit(read, locator), workers.submit(read, missing))
            for _ in attempts:
                locks._await_f0_lock_wait(observer, pids.get(timeout=5), blocker_pid)
            assert blocker.execute(text("""
                UPDATE dayu_platform.api_tokens SET status='revoked' WHERE tenant_id=:tenant AND id=:token
            """), locator).rowcount == 1
        for attempt in attempts:
            with pytest.raises(DBAPIError) as denied:
                attempt.result(timeout=5)
            o44._assert_rejection(denied.value, "42501", "SHADOW_AUTHORIZATION_DENIED")

def test_settled_eligible_pause_publishes_exact_evidence_and_recovers_human_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从实际模拟成交和原 O15，经原生事故、独立审批、Q69/Q60 到人工确认。"""
    admin, app = shadow_v6_candidate_pg
    registry: _Row = {}

    def approve_committed(engine: Engine, unit: _Row) -> None:
        """在实际收益截点封存之前提交独立评审。"""
        registry.update(_approve(engine, unit, monkeypatch))

    keys, snapshot = outcome.publish_eligible_outcomes(
        admin, app, monkeypatch, prepare_brief_policy=gate._prepare_policy,
        approve_committed_policy=approve_committed,
    )
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        genesis.seed_brief_incident_genesis_fixture(conn, keys)
        ledger = dict(conn.execute(evidence._LEDGER_TX, keys).mappings().one())
    rr_admin = admin.execution_options(isolation_level="REPEATABLE READ")
    with system.staged_system_engine(admin) as executor:
        verified = q84.publish_staged_t1_imbalance_fixture(admin, executor, {**keys, **ledger})
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            incident = dict(conn.execute(o45._APPEND, {**keys, **verified}).mappings().one())
            brief = dict(conn.execute(seal._SEAL, keys).mappings().one())
        params = {**keys, **brief}
        v6._assert_rejected(app, _SAVE, params, "42501", "permission denied for function persist_eligible_brief_pause_v2")
        v6._assert_rejected(rr, bounded._SAVE, params, "55000", "BOUNDED_BRIEF_PUBLICATION_UNAVAILABLE")
        with rr_admin.begin() as unreviewed:
            v6._tenant(unreviewed, params)
            with unreviewed.begin_nested() as missing_review:
                # 回滚夹具内移除唯一的独立发布审核，保留原门槛审核和截点证据。
                unreviewed.exec_driver_sql("""
                    ALTER TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
                    DISABLE TRIGGER eligible_brief_pause_review_no_change_v2
                """)
                assert unreviewed.execute(text("""
                    DELETE FROM dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
                    WHERE tenant_id=:tenant_id AND review_id=:review_id
                """), registry).rowcount == 1
                with pytest.raises(DBAPIError) as unavailable, unreviewed.begin_nested():
                    unreviewed.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                    unreviewed.execute(text("""
                        SELECT x.* FROM dayu_platform.human_decision_brief_inputs b
                        CROSS JOIN LATERAL dayu_platform._build_eligible_brief_pause_v2(b,clock_timestamp()) x
                        WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
                            =(:tenant_id,:brief_input_id,:brief_input_version)
                    """), params).one()
                o44._assert_rejection(unavailable.value, "55000", "ELIGIBLE_BRIEF_PAUSE_PROFILE_UNAVAILABLE")
                missing_review.rollback()
            assert unreviewed.execute(trace._NO_WRITES).one() == (0, 0)
        with pytest.raises(DBAPIError) as orphan, rr_admin.begin() as conn:
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(text("""
                INSERT INTO dayu_platform.human_decision_brief_precedence_traces
                SELECT (x.trace).* FROM dayu_platform.human_decision_brief_inputs b
                CROSS JOIN LATERAL dayu_platform._build_eligible_brief_pause_v2(b,clock_timestamp()) x
                WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
                    =(:tenant_id,:brief_input_id,:brief_input_version)
            """), params).rowcount == 1
        o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, params)
            with conn.begin_nested() as candidate:
                conn.execute(_SAVE, params).one()
                candidate.rollback()
        with admin.begin() as conn:
            v6._tenant(conn, params)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        written = _commit_replay(rr, _SAVE, params, monkeypatch)
        with pytest.raises(DBAPIError) as drift, rr.begin() as conn:
            v6._tenant(conn, params)
            conn.execute(_SAVE, {**params, "brief_input_sha256": "f" * 64}).one()
        o44._assert_rejection(drift.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")

    assert written["algorithm_version"] == 2
    assert tuple(written[key] for key in ("verdict", "review_status", "executable", "live_activation_allowed", "writes_broker")) == (
        "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED", False, False, False,
    )
    raw = written["brief_bytes"]
    assert isinstance(raw, bytes)
    document: JsonValue = loads(raw)
    assert isinstance(document, dict) and codec._canonical(document) == raw
    assert document["global_registry_ready"] is False
    assert document["registry_sha256"] == registry["registry_sha256"]
    assert document["matched_trace_sha256"] == written["matched_trace_sha256"]
    native = document["native_incident_authority"]
    assert isinstance(native, list)
    native_incident, = native
    assert isinstance(native_incident, dict)
    assert native_incident["incident_sha256"] == incident["incident_sha256"]
    assert native_incident["ledger_receipt_sha256"] == verified["ledger_receipt_sha256"]
    assert native_incident["transaction_fingerprint"] == ledger["transaction_fingerprint"]
    assert native_incident["verification_kind"] == "POSTING_IMBALANCE"
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        expected_raw, digest = evidence._read(conn, params)
    assert document["eligible_evidence_sha256"] == digest
    assert codec._canonical(document["eligible_evidence"]) == expected_raw
    typed: JsonValue = loads(expected_raw)
    assert isinstance(typed, dict) and isinstance(boundary := typed["common_boundary"], list)
    assert boundary[6] == snapshot["outcome_snapshot_sha256"]
    assert isinstance(claims := typed["assessment_claims"], list) and len(claims) == 2
    assert isinstance(billing := typed["billing"], list) and isinstance(bill := billing[0], dict)
    assert bill["billing_status"] == "UNAVAILABLE"

    tenant = params["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(_TRACE, params).one() == (
            incident["incident_id"], incident["incident_sha256"], written["matched_trace_sha256"], 0, True,
        )
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)
        actor, _authority = human._review_actor(conn, tenant)
    locator = {**params, **actor}
    v6._assert_rejected(app, _READ, {**locator, "brief_input_sha256": "f" * 64},
                        "23514", "PUBLISHED_BRIEF_READ_TARGET_INVALID")
    v6._assert_rejected(app, _READ, {**locator, "brief_input_sha256": str(params["brief_input_sha256"]) + "a"},
                        "23514", "PUBLISHED_BRIEF_READ_TARGET_INVALID")
    v6._assert_rejected(app, _READ, {**locator, "bearer": b"synthetic-invalid-token"},
                        "42501", "SHADOW_AUTHORIZATION_DENIED")
    other_tenant = uuid4()
    v6._assert_rejected(app, _READ, {**locator, "tenant": other_tenant}, "42501", "SHADOW_AUTHORIZATION_DENIED")
    readback: _Row = {}
    for _ in range(2):
        with app.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(conn, locator)
            readback = dict(conn.execute(_READ, locator).mappings().one())
            assert set(readback) == {
                "brief_input_id", "brief_input_version", "brief_input_sha256", "brief_id",
                "brief_version", "brief_sha256", "brief_bytes",
            }
            assert readback == {name: written[name] for name in readback}
    with admin.begin() as conn:
        v6._tenant(conn, locator)
        assert not conn.exec_driver_sql("""
            SELECT has_function_privilege('dayu_platform_system_executor',
                'dayu_shadow_execution.read_published_brief_v1(uuid,uuid,bigint,text,bytea)','EXECUTE')
        """).scalar_one()
        assert conn.exec_driver_sql("""
            SELECT count(*) FROM dayu_shadow_execution.published_brief_acknowledgements_v1
        """).scalar_one() == 0
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)
    intent = {**readback, **actor}
    v6._assert_rejected(app, bounded._HUMAN_ACK, {**intent, "brief_sha256": "0" * 64}, "23514",
                        "PUBLISHED_BRIEF_ACK_TARGET_INVALID")
    _commit_replay(app, bounded._HUMAN_ACK, intent, monkeypatch)
    _assert_read_revoked_while_blocked(admin, app, locator)
    with admin.begin() as conn:
        v6._tenant(conn, intent)
        assert conn.execute(text("""
            SELECT brief_sha256 FROM dayu_shadow_execution.published_brief_acknowledgements_v1
            WHERE tenant_id=:tenant AND operation_id=:operation
        """), intent).one() == (written["brief_sha256"],)
