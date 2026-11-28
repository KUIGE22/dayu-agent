"""用原生 BUY、截止任务与实际 PostgreSQL 提交验证 O15 到期闭环。"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from json import loads
from time import sleep
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from sqlalchemy import Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_o15_deadline_proof as deadline_proof
from tests.integration.investment import test_b0_o15_deadline_witness as preview
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_settlement_delegation as delegation
from tests.integration.investment import test_b0_settlement_job_claim_admission as admission
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.o15_deadline_commit_install import (
    approve_staged_settlement_deadline_fixture,
    install_staged_settlement_deadline_commit_fixture,
)
from tests.integration.investment.o15_deadline_witness_oracle import (
    build_deadline_transition_oracle,
    build_deadline_witness_oracle,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = deadline_proof._Row
_CALL = text("""
    SELECT * FROM dayu_platform.commit_staged_settlement_deadline_v1(
        :tenant_id,:obligation_id,:job,:request_identity)
""")
_PARENT_PROJECTIONS = text("""
    SELECT row_to_json(c)::text AS checkpoint,row_to_json(h)::text AS head
    FROM dayu_platform.unit_arm_continuation_checkpoints c
    JOIN dayu_platform.settlement_knowledge_heads h
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE (c.tenant_id,c.portfolio_id,c.unit_id,c.arm_code,c.execution_window_id)
        =(:tenant_id,:portfolio_id,:unit_id,:arm_code,:execution_window_id)
""")
_ARTIFACT = text("""
    SELECT a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.media_type,
           a.content_mode,a.inline_bytes,a.resource_reference_bytes,a.producer_receipt_schema_name,
           a.producer_receipt_schema_version,a.producer_receipt_bytes,a.producer_receipt_sha256,
           a.state,a.row_version,a.sealed_at
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version)=(:tenant_id,:artifact_id,1)
""")
_C9_ARTIFACTS = text("""
    SELECT a.artifact_id,a.schema_name,a.state,a.row_version,a.sealed_at,
           a.producer_receipt_bytes,a.producer_receipt_sha256
    FROM dayu_platform.quant_artifacts a
    WHERE a.tenant_id=:tenant_id
      AND a.schema_name IN ('investment.c9-settlement-failure-witness',
                            'investment.c9-checkpoint-transition-witness')
    ORDER BY a.schema_name DESC
""")
_CLOSURE = text("""
    WITH parent AS (
        SELECT h,c,e,p,k,o,
            jsonb_populate_record(NULL::dayu_platform.settlement_knowledge_heads,CAST(:head AS jsonb)) old_head,
            jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,
                CAST(:checkpoint AS jsonb)) old_checkpoint
        FROM dayu_platform.shadow_settlement_obligations o
        JOIN dayu_platform.shadow_settlement_obligation_events e
          ON (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_sha256)
           = (o.tenant_id,o.obligation_id,:event_ordinal,:event_sha256)
        JOIN dayu_platform.settlement_knowledge_commits k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
              k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
              k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
           = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
              e.knowledge_commit_ordinal,e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,
              e.obligation_id,e.event_ordinal,e.event_sha256)
        JOIN dayu_platform.settlement_knowledge_commits p
          ON (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
              p.knowledge_commit_ordinal,p.knowledge_manifest_root_sha256,p.knowledge_commit_sha256)
           = (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
              k.prior_knowledge_commit_ordinal,k.prior_knowledge_manifest_root_sha256,k.prior_knowledge_commit_sha256)
        JOIN dayu_platform.settlement_knowledge_heads h
          ON (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
           = (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
        JOIN dayu_platform.unit_arm_continuation_checkpoints c
          ON (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.decision_batch_id,
              c.decision_batch_version,c.decision_batch_sha256,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,
              c.portfolio_sha256,c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,c.execution_window_id)
           = (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,o.decision_batch_id,
              o.decision_batch_version,o.decision_batch_sha256,o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,
              o.portfolio_sha256,o.unit_id,o.unit_version,o.unit_sha256,o.candidate_id,o.security_id,o.execution_window_id)
        WHERE (o.tenant_id,o.obligation_id) = (:tenant_id,:obligation_id)
    )
    SELECT o IS NOT DISTINCT FROM jsonb_populate_record(
               NULL::dayu_platform.shadow_settlement_obligations,CAST(:obligation_after AS jsonb)) AS obligation_exact,
           (to_jsonb(e)-ARRAY['event_sha256','knowledge_commit_ordinal',
                   'knowledge_manifest_root_sha256','knowledge_commit_sha256']) =
               to_jsonb(jsonb_populate_record(NULL::dayu_platform.shadow_settlement_obligation_events,
                   CAST(:planned_event AS jsonb)))-ARRAY['event_sha256','knowledge_commit_ordinal',
                   'knowledge_manifest_root_sha256','knowledge_commit_sha256']
               AND encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)),'hex')=:event_sha256
               AS event_exact,
           ROW((p).knowledge_commit_ordinal,(p).knowledge_manifest_root_sha256,(p).knowledge_commit_sha256)
               IS NOT DISTINCT FROM ROW((old_head).head_knowledge_commit_ordinal,
                   (old_head).head_knowledge_manifest_root_sha256,(old_head).head_knowledge_commit_sha256)
               AND (k).knowledge_commit_ordinal=:knowledge_commit_ordinal
               AND (k).knowledge_commit_ordinal=(p).knowledge_commit_ordinal+1
               AND (k).knowledge_commit_sha256=:knowledge_commit_sha256
               AND (k).created_at=:operation_observed_at
               AND (k).knowledge_manifest_root_sha256=
                   encode(sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(old_head,p,e)),'hex')
               AND (k).knowledge_commit_sha256=
                   encode(sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(old_head,p,e)),'hex')
               AS commit_exact,
           ROW((h).head_knowledge_commit_ordinal,(h).head_knowledge_manifest_root_sha256,
               (h).head_knowledge_commit_sha256,(h).row_version,(h).updated_at)
               IS NOT DISTINCT FROM ROW((k).knowledge_commit_ordinal,(k).knowledge_manifest_root_sha256,
                   (k).knowledge_commit_sha256,(old_head).row_version+1,:operation_observed_at)
               AS head_exact,
           ROW((c).state,(c).failure_code,(c).closed_at,(c).row_version,(c).checkpoint_sha256)
               IS NOT DISTINCT FROM ROW('FAILED_CLOSED','SETTLEMENT_DEADLINE_EXCEEDED',
                   :operation_observed_at,(old_checkpoint).row_version+1,
                   dayu_platform._normal_settlement_q048_hash_v1_internal(c))
               AND to_jsonb(c)-ARRAY['state','failure_code','closed_at','row_version','checkpoint_sha256'] =
                   to_jsonb(old_checkpoint)-ARRAY['state','failure_code','closed_at','row_version','checkpoint_sha256']
               AS checkpoint_exact
    FROM parent
""")
_PROGRESS_TABLES = {
    "shadow_settlement_obligations",
    "shadow_settlement_obligation_events",
    "settlement_knowledge_heads",
    "settlement_knowledge_commits",
    "unit_arm_continuation_checkpoints",
}
_ACK_LOSS = "synthetic settlement deadline commit ACK lost"
_ORPHAN_CALL = text("""
    SELECT * FROM dayu_platform._test_staged_o15_orphan_artifact_v1(
        :tenant_id,:obligation_id,:job,:request_identity)
""")
_ORPHAN_SQL = """
    CREATE FUNCTION dayu_platform._test_staged_o15_orphan_artifact_v1(
        p_tenant uuid,p_obligation uuid,p_job uuid,p_request_identity text
    ) RETURNS TABLE(artifact_id uuid,artifact_content_sha256 character(64),state varchar,row_version bigint)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
    AS $test$
    DECLARE planned record;
    BEGIN
        PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
        SELECT * INTO STRICT planned FROM dayu_platform.preview_settlement_deadline_witness_v1(
            p_tenant,p_obligation,p_job,p_request_identity);
        RETURN QUERY SELECT a.artifact_id,a.artifact_content_sha256,a.state,a.row_version
        FROM dayu_platform._write_staged_deadline_artifact_v1(
            p_tenant,planned.payload_bytes,planned.observed_at,false) a;
    END;
    $test$;
    ALTER FUNCTION dayu_platform._test_staged_o15_orphan_artifact_v1(uuid,uuid,uuid,text)
        OWNER TO dayu_platform_function_owner;
    REVOKE ALL ON FUNCTION dayu_platform._test_staged_o15_orphan_artifact_v1(uuid,uuid,uuid,text)
        FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
    GRANT EXECUTE ON FUNCTION dayu_platform._test_staged_o15_orphan_artifact_v1(uuid,uuid,uuid,text)
        TO dayu_platform_system_executor;
"""


def _reject_wrong_locator(system: Engine, keys: _Row) -> None:
    """让实际 SYSTEM 登录使用错误定位键，验证事务失败。"""
    with pytest.raises(DBAPIError) as rejected, system.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).one()
    assert isinstance(original := rejected.value.orig, PsycopgError) and original.sqlstate == "23514"


def _commit_without_ack(
    system: Engine,
    keys: _Row,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[_Row, int, int]:
    """实际提交后断开本次客户端连接，保留观测值供独立连接验证。"""
    original_commit = system.dialect.do_commit
    written: _Row = {}
    writer_xid: int | None = None
    with system.connect() as conn:
        backend = conn.connection.driver_connection
        assert isinstance(backend, PsycopgConnection)
        backend_pid = backend.info.backend_pid

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """先让服务器提交，再丢弃本次客户端的成功响应。"""
            assert connection.driver_connection is backend
            original_commit(connection)
            backend.close()
            raise OSError(_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(system.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK_LOSS), conn.begin():
                v6._tenant(conn, keys)
                written.update(conn.execute(_CALL, keys).mappings().one())
                xid = conn.exec_driver_sql("SELECT pg_catalog.pg_current_xact_id()::text::numeric").scalar_one()
                assert isinstance(xid, Decimal)
                writer_xid = int(xid)
        conn.invalidate()
    assert writer_xid is not None
    return written, writer_xid, backend_pid


def _replay(system: Engine, keys: _Row, written: _Row, lost_backend: int) -> None:
    """重连后读取首次提交身份，并强制执行事务末约束。"""
    with system.begin() as conn:
        backend = conn.connection.driver_connection
        assert isinstance(backend, PsycopgConnection) and backend.info.backend_pid != lost_backend
        v6._tenant(conn, keys)
        assert dict(conn.execute(_CALL, keys).mappings().one()) == written
        conn.exec_driver_sql("SET CONSTRAINTS ALL IMMEDIATE")


def _verify_native_rows(
    admin: Engine,
    keys: _Row,
    original_rows: tuple[str, str, str, str, str],
    original_projections: _Row,
    written: _Row,
    writer_xid: int,
) -> None:
    """以首次调用前的真实父行重建失败事件与见证，再核对持久化。"""
    before, previous, receipt, job, definition = original_rows
    assert isinstance(tenant := keys["tenant_id"], UUID)
    assert isinstance(obligation := keys["obligation_id"], UUID)
    assert isinstance(observed := written["operation_observed_at"], datetime)
    assert isinstance(ordinal := written["event_ordinal"], int)
    assert isinstance(deadline := keys["deadline_at"], datetime) and observed >= deadline
    transition = build_deadline_transition_oracle(
        obligation_before_json=before,
        previous_event_json=previous,
        observed_at=observed,
    )
    witness = build_deadline_witness_oracle(
        tenant_id=tenant,
        obligation_id=obligation,
        event_ordinal=ordinal,
        observed_at=observed,
        writer_xid=writer_xid,
        obligation_before_json=before,
        obligation_after_json=transition.obligation_after_json,
        planned_event_json=transition.planned_event_json,
        request_receipt_json=receipt,
        job_run_json=job,
        job_definition_json=definition,
    )
    assert (written["obligation_id"], ordinal, written["event_sha256"]) == (obligation, 2, transition.event_sha256)
    assert (written["artifact_id"], written["artifact_content_sha256"]) == (witness.artifact_id, witness.content_sha256)
    rows = {
        **keys,
        **written,
        **original_projections,
        "obligation_after": transition.obligation_after_json,
        "planned_event": transition.planned_event_json,
    }
    with admin.begin() as conn:
        assert conn.execute(_CLOSURE, rows).one() == (True, True, True, True, True)
        artifact = conn.execute(_ARTIFACT, rows).mappings().one()
        assert (artifact["artifact_version"], artifact["artifact_content_sha256"], artifact["schema_version"]) == (
            1,
            witness.content_sha256,
            1,
        )
        assert (artifact["media_type"], artifact["content_mode"], artifact["resource_reference_bytes"]) == (
            "application/json",
            "INLINE",
            None,
        )
        assert (artifact["inline_bytes"], artifact["state"], artifact["row_version"], artifact["sealed_at"]) == (
            witness.payload_bytes,
            "SEALED",
            2,
            observed,
        )
        assert artifact["schema_name"] == "investment.c9-settlement-failure-witness"
        assert (artifact["producer_receipt_schema_name"], artifact["producer_receipt_schema_version"]) == (
            "investment.artifact-producer-receipt",
            1,
        )
        assert isinstance(producer_receipt := artifact["producer_receipt_bytes"], bytes) and producer_receipt
        assert sha256(producer_receipt).hexdigest() == artifact["producer_receipt_sha256"]
        failure, trace = conn.execute(_C9_ARTIFACTS, rows).all()
        assert tuple(failure[:5]) == (
            witness.artifact_id,
            "investment.c9-settlement-failure-witness",
            "SEALED",
            2,
            observed,
        )
        assert trace[0] != witness.artifact_id
        assert tuple(trace[1:5]) == ("investment.c9-checkpoint-transition-witness", "SEALED", 2, observed)
        assert isinstance(trace_receipt := trace[5], bytes) and sha256(trace_receipt).hexdigest() == trace[6]
        failure_document: JsonValue = loads(producer_receipt)
        trace_document: JsonValue = loads(trace_receipt)
        assert isinstance(failure_document, dict) and isinstance(trace_document, dict)
        issued_at = observed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        assert failure_document["issued_at"] == trace_document["issued_at"] == issued_at
        assert failure_document["source_refs"] == []
        assert trace_document["source_refs"] == [
            {
                "artifact_content_sha256": witness.content_sha256,
                "artifact_id": str(witness.artifact_id),
                "artifact_version": 1,
                "ordinal": 0,
                "producer_receipt_schema_name": "investment.artifact-producer-receipt",
                "producer_receipt_schema_version": 1,
                "producer_receipt_sha256": artifact["producer_receipt_sha256"],
                "role": "C9_FAILURE_WITNESS",
                "schema_name": "investment.c9-settlement-failure-witness",
                "schema_version": 1,
                "state": "SEALED",
                "tenant_id": str(tenant),
            }
        ]


def test_o15_deadline_commits_exact_closure_and_replays_after_native_queue_expiry(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原生到期写入 Q02 与知识链，回执丢失后跨真实队列变更重放。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    with admin.begin() as conn:
        install_staged_settlement_deadline_commit_fixture(conn)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=20))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=10))
    unit, _ = execution._fill_buy(admin, app, monkeypatch)
    with admin.begin() as conn:
        delegation._install_storage_guard(conn)
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(obligation := unit["obligation_id"], UUID)
    assert isinstance(identity := unit["continuation_request_identity_sha256"], str)
    assert isinstance(deadline := unit["deadline_at"], datetime)
    worker = settlement._SETTLEMENT_WORKER
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
    sessions = create_platform_session_factory(app)
    queued = enqueue_settlement_job(PostgresJobStore(sessions), scope, obligation, identity)
    assert queued.deadline_at == deadline
    keys = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    v6._assert_rejected(
        app,
        _CALL,
        keys,
        "42501",
        "permission denied for function commit_staged_settlement_deadline_v1",
    )

    with confirmation.staged_system_engine(admin) as system:
        assert isinstance(system_login := system.url.username, str)
        approve_staged_settlement_deadline_fixture(admin, tenant, system_login)
        with system.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
        with admin.begin() as conn:
            conn.exec_driver_sql("SET LOCAL TimeZone='UTC'")
            conn.exec_driver_sql("SET LOCAL bytea_output='hex'")
            before, previous, receipt, job, definition, *_ = conn.execute(preview._NATIVE_SOURCES, keys).one()
            original_projections = dict(conn.execute(_PARENT_PROJECTIONS, keys).mappings().one())
        source_before = deadline_proof._source_snapshot(admin, keys)
        artifacts_before = preview._artifact_snapshot(admin, keys)
        ready = recovery._job_snapshot(admin, tenant)
        assert deadline_proof._observe(admin, system, keys)["deadline_reached"] is False
        v6._assert_rejected(system, _CALL, keys, "23514", "SETTLEMENT_DEADLINE_NOT_REACHED")
        for wrong in ({"job": uuid4()}, {"obligation_id": uuid4()}, {"request_identity": "0" * 64}):
            _reject_wrong_locator(system, {**keys, **wrong})
        v6._assert_rejected(
            system,
            _CALL,
            {**keys, "tenant": uuid4()},
            "42501",
            "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
        )
        while (remaining := (deadline - settlement._clock(admin)).total_seconds()) > 0:
            sleep(min(remaining, 1))
        with confirmation.staged_system_engine(admin) as unreviewed:
            v6._assert_rejected(unreviewed, _CALL, keys, "55000", "SETTLEMENT_DEADLINE_RELEASE_UNAVAILABLE")
        assert deadline_proof._source_snapshot(admin, keys) == source_before
        assert preview._artifact_snapshot(admin, keys) == artifacts_before

        with system.connect() as conn:
            with conn.begin() as rollback:
                v6._tenant(conn, keys)
                rolled_back = dict(conn.execute(_CALL, keys).mappings().one())
                conn.exec_driver_sql("SET CONSTRAINTS ALL IMMEDIATE")
                rollback.rollback()
        assert deadline_proof._source_snapshot(admin, keys) == source_before
        assert preview._artifact_snapshot(admin, keys) == artifacts_before
        assert recovery._job_snapshot(admin, tenant) == ready

        written, xid, lost_backend = _commit_without_ack(system, keys, monkeypatch)
        assert written["artifact_id"] == rolled_back["artifact_id"]
        assert written["artifact_content_sha256"] != rolled_back["artifact_content_sha256"]
        _replay(system, keys, written, lost_backend)
        _verify_native_rows(
            admin, keys, (before, previous, receipt, job, definition), original_projections, written, xid
        )
        source_after = deadline_proof._source_snapshot(admin, keys)
        for table in source_before.keys() - _PROGRESS_TABLES:
            assert source_after[table] == source_before[table], table
        for table in ("shadow_settlement_obligation_events", "settlement_knowledge_commits"):
            assert set(source_before[table]) < set(source_after[table])
            assert len(source_after[table]) == len(source_before[table]) + 1
        for table in (
            "shadow_settlement_obligations",
            "settlement_knowledge_heads",
            "unit_arm_continuation_checkpoints",
        ):
            assert len(source_after[table]) == len(source_before[table])
            assert len(set(source_before[table]) - set(source_after[table])) == 1
            assert len(set(source_after[table]) - set(source_before[table])) == 1
        artifacts_after = preview._artifact_snapshot(admin, keys)
        assert set(artifacts_before) < set(artifacts_after)
        assert len(artifacts_after) == len(artifacts_before) + 2
        assert recovery._job_snapshot(admin, tenant) == ready

        assert PostgresJobStore(sessions, settlement_only=True).claim(scope, worker) is None
        with admin.begin() as conn:
            assert conn.execute(admission._JOB_STATE, keys).one() == (
                "failed",
                0,
                ["job_created", "job_deadline_exceeded"],
                0,
                0,
                0,
            )
        expired = recovery._job_snapshot(admin, tenant)
        _replay(system, keys, written, lost_backend)
        assert deadline_proof._source_snapshot(admin, keys) == source_after
        assert preview._artifact_snapshot(admin, keys) == artifacts_after
        assert recovery._job_snapshot(admin, tenant) == expired


def test_o15_deadline_rejects_sealed_orphan_at_actual_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """独立合成库只封存失败工件，确认延迟约束在真实提交时拒绝孤儿。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    with admin.begin() as conn:
        install_staged_settlement_deadline_commit_fixture(conn)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=15))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=8))
    unit, _ = execution._fill_buy(admin, app, monkeypatch)
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(obligation := unit["obligation_id"], UUID)
    assert isinstance(identity := unit["continuation_request_identity_sha256"], str)
    assert isinstance(deadline := unit["deadline_at"], datetime)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    queued = enqueue_settlement_job(store, scope, obligation, identity)
    assert queued.deadline_at == deadline
    keys = {**unit, "tenant": tenant, "job": queued.job_id, "request_identity": identity}
    with admin.begin() as conn:
        conn.exec_driver_sql(_ORPHAN_SQL, execution_options=archive._NO_PARAMETERS)

    with confirmation.staged_system_engine(admin) as system:
        assert isinstance(system_login := system.url.username, str)
        approve_staged_settlement_deadline_fixture(admin, tenant, system_login)
        with system.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
        source_before = deadline_proof._source_snapshot(admin, keys)
        artifacts_before = preview._artifact_snapshot(admin, keys)
        ready = recovery._job_snapshot(admin, tenant)
        while (remaining := (deadline - settlement._clock(admin)).total_seconds()) > 0:
            sleep(min(remaining, 1))
        sealed_before_commit = False
        with pytest.raises(DBAPIError) as rejected, system.begin() as conn:
            v6._tenant(conn, keys)
            artifact_id, artifact_sha, state, ordinal = conn.execute(_ORPHAN_CALL, keys).one()
            assert isinstance(artifact_id, UUID) and isinstance(artifact_sha, str) and len(artifact_sha) == 64
            assert (state, ordinal) == ("SEALED", 2)
            sealed_before_commit = True
        assert sealed_before_commit
        o44._assert_rejection(rejected.value, "23514", "SETTLEMENT_DEADLINE_CLOSURE_INVALID")
        assert deadline_proof._source_snapshot(admin, keys) == source_before
        assert preview._artifact_snapshot(admin, keys) == artifacts_before
        assert recovery._job_snapshot(admin, tenant) == ready
