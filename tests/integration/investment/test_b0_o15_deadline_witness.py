"""用真实 Q77 与原队列验证截止见证预览的字节和读写边界。"""

from datetime import datetime, timedelta
from decimal import Decimal
from time import sleep
from uuid import UUID, uuid4

import pytest
from psycopg.errors import LockNotAvailable
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_o15_deadline_proof as deadline_proof
from tests.integration.investment import test_b0_settlement_job_claim_admission as admission
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.o15_deadline_witness_install import install_settlement_deadline_witness_fixture
from tests.integration.investment.o15_deadline_witness_oracle import (
    build_deadline_transition_oracle,
    build_deadline_witness_oracle,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = deadline_proof._Row
_PREVIEW = text("""
    SELECT * FROM dayu_platform.preview_settlement_deadline_witness_v1(
        :tenant_id,:obligation_id,:job,:request_identity)
""")
_CHECKPOINT_NOWAIT = text(deadline_proof._LOCK_CHECKPOINT.text + " NOWAIT")
_NATIVE_SOURCES = text("""
    SELECT row_to_json(o)::text,row_to_json(p)::text,row_to_json(r)::text,
           row_to_json(j)::text,row_to_json(d)::text,
           p.event_ordinal,p.event_sha256,r.request_receipt_sha256
    FROM dayu_platform.shadow_settlement_obligations o
    JOIN dayu_platform.shadow_settlement_obligation_events p
      ON (p.tenant_id,p.obligation_id,p.event_kind)=(o.tenant_id,o.obligation_id,'ENQUEUE_CONFIRMED')
    JOIN dayu_platform.settlement_job_request_receipts r
      ON (r.tenant_id,r.job_run_id,r.request_identity_sha256,r.request_receipt_id,r.request_receipt_version,
          r.request_receipt_sha256)
        =(o.tenant_id,o.continuation_job_run_id,o.continuation_request_identity_sha256,o.job_request_receipt_id,
          o.job_request_receipt_version,o.job_request_receipt_sha256)
    JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
    JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    WHERE (o.tenant_id,o.obligation_id,j.id) = (:tenant_id,:obligation_id,:job)
      AND o.economic_state='PENDING_T1'
""")


def _artifact_snapshot(admin: Engine, keys: _Row) -> tuple[str, ...]:
    """从独立连接读取该租户的完整 Q02 行。"""
    with admin.begin() as conn:
        return tuple(conn.execute(text("""
            SELECT row_to_json(q)::text FROM dayu_platform.quant_artifacts q
            WHERE q.tenant_id=:tenant_id ORDER BY 1
        """), keys).scalars())


def _verify_preview(
    admin: Engine, system: Engine, keys: _Row, *, queue_deadline_recorded: bool,
) -> tuple[datetime, UUID, str]:
    """以原始父行独立复算预览，并返回观测时间、拟定工件键和内容摘要。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL TimeZone='UTC'")
        conn.exec_driver_sql("SET LOCAL bytea_output='hex'")
        before, previous, receipt, job, definition, ordinal, confirmation_sha, receipt_sha = conn.execute(
            _NATIVE_SOURCES, keys,
        ).one()
    assert isinstance(before, str) and isinstance(previous, str) and isinstance(receipt, str)
    assert isinstance(job, str) and isinstance(definition, str) and isinstance(ordinal, int)
    assert isinstance(tenant := keys["tenant_id"], UUID) and isinstance(obligation := keys["obligation_id"], UUID)
    assert isinstance(deadline := keys["deadline_at"], datetime)
    lower = settlement._clock(admin)
    with system.begin() as conn:
        v6._tenant(conn, keys)
        preview = dict(conn.execute(_PREVIEW, keys).mappings().one())
        actual_xid = conn.exec_driver_sql("SELECT pg_catalog.pg_current_xact_id()::text::numeric").scalar_one()
        with pytest.raises(DBAPIError) as blocked, admin.begin() as witness:
            witness.execute(_CHECKPOINT_NOWAIT, keys).one()
        assert isinstance(blocked.value.orig, LockNotAvailable)
    upper = settlement._clock(admin)
    assert isinstance(observed := preview["observed_at"], datetime) and max(lower, deadline) <= observed <= upper
    assert isinstance(actual_xid, Decimal) and preview["writer_xid"] == actual_xid
    transition = build_deadline_transition_oracle(
        obligation_before_json=before, previous_event_json=previous, observed_at=observed,
    )
    witness = build_deadline_witness_oracle(
        tenant_id=tenant, obligation_id=obligation, observed_at=observed, event_ordinal=ordinal + 1,
        writer_xid=int(actual_xid), obligation_before_json=before, obligation_after_json=transition.obligation_after_json,
        planned_event_json=transition.planned_event_json, request_receipt_json=receipt, job_run_json=job,
        job_definition_json=definition,
    )
    assert preview == {
        "obligation_id": obligation,
        "job_run_id": keys["job"],
        "request_receipt_sha256": receipt_sha,
        "confirmation_event_sha256": confirmation_sha,
        "observed_at": observed,
        "writer_xid": actual_xid,
        "queue_deadline_recorded": queue_deadline_recorded,
        "planned_obligation_sha256": transition.obligation_sha256,
        "planned_event_ordinal": ordinal + 1,
        "planned_event_sha256": transition.event_sha256,
        "obligation_preimage": transition.obligation_preimage,
        "event_preimage": transition.event_preimage,
        "payload_bytes": witness.payload_bytes,
        "content_preimage": witness.content_preimage,
        "content_sha256": witness.content_sha256,
        "artifact_id": witness.artifact_id,
        "id_preimage": witness.id_preimage,
    }
    return observed, witness.artifact_id, witness.content_sha256


def test_o15_previews_exact_deadline_witness_before_and_after_native_queue_expiry(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在同一合成义务截止后复算两次预览，并核对 Q02、历史、经济和队列状态。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    with admin.begin() as conn:
        install_settlement_deadline_witness_fixture(conn)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=15))
    monkeypatch.setattr(settlement, "_DEADLINE_SPAN", timedelta(seconds=8))
    unit, _ = execution._fill_buy(admin, app, monkeypatch)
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
        app, _PREVIEW, keys, "42501", "permission denied for function preview_settlement_deadline_witness_v1",
    )

    with confirmation.staged_system_engine(admin) as system:
        v6._assert_rejected(system, _PREVIEW, keys, "23514", "SETTLEMENT_DEADLINE_SOURCE_INVALID")
        with system.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
        source_before = deadline_proof._source_snapshot(admin, keys)
        artifacts_before = _artifact_snapshot(admin, keys)
        ready = recovery._job_snapshot(admin, tenant)
        assert artifacts_before
        early = deadline_proof._observe(admin, system, keys)
        assert early["deadline_reached"] is False and early["queue_deadline_recorded"] is False
        v6._assert_rejected(system, _PREVIEW, keys, "23514", "SETTLEMENT_DEADLINE_NOT_REACHED")
        v6._assert_rejected(
            system, _PREVIEW, {**keys, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
        )
        for wrong in ({"job": uuid4()}, {"obligation_id": uuid4()}, {"request_identity": "0" * 64}):
            v6._assert_rejected(system, _PREVIEW, {**keys, **wrong}, "23514", "SETTLEMENT_DEADLINE_SOURCE_INVALID")

        while (remaining := (deadline - settlement._clock(admin)).total_seconds()) > 0:
            sleep(min(remaining, 1))
        first, first_id, first_sha = _verify_preview(admin, system, keys, queue_deadline_recorded=False)
        assert deadline_proof._source_snapshot(admin, keys) == source_before
        assert _artifact_snapshot(admin, keys) == artifacts_before
        assert recovery._job_snapshot(admin, tenant) == ready

        qualified = PostgresJobStore(sessions, settlement_only=True)
        assert qualified.claim(scope, worker) is None
        with admin.begin() as conn:
            assert conn.execute(admission._JOB_STATE, keys).one() == (
                "failed", 0, ["job_created", "job_deadline_exceeded"], 0, 0, 0,
            )
        expired = recovery._job_snapshot(admin, tenant)
        second, second_id, second_sha = _verify_preview(admin, system, keys, queue_deadline_recorded=True)
        assert second > first and second_id == first_id and second_sha != first_sha
        assert deadline_proof._source_snapshot(admin, keys) == source_before
        assert _artifact_snapshot(admin, keys) == artifacts_before
        assert recovery._job_snapshot(admin, tenant) == expired
