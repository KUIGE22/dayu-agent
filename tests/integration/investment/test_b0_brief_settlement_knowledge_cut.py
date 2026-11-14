"""从实际 Q79 和原 O15 核验 O42 历史义务集合。"""

from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from time import sleep
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/brief-settlement-knowledge-cut.sql"
_PIN = "1f912e3867812bf123404df73096cc36b582945401ff6a0aa66497cab59e8aae"
_ERROR = "SETTLEMENT_OBLIGATION_EVENT_GAP"
_PRIVATE = text("""
    SELECT dayu_platform._capture_brief_settlement_cut_v1(NULL::dayu_platform.common_outcome_snapshots)
""")
_COMMON = """
    (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
"""
_CAPTURE = text(f"""
    SELECT k.* FROM dayu_platform.common_outcome_snapshots s
    CROSS JOIN LATERAL dayu_platform._capture_brief_settlement_cut_v1(s) k WHERE {_COMMON}
""")
_READ = text(f"""
    SELECT (o.obligation_event).*,o.is_open,o.boundary_state
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.settlement_knowledge_commits k USING
      (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    CROSS JOIN LATERAL dayu_platform._read_brief_settlement_cut_v1(
        s,jsonb_populate_record(k,jsonb_build_object('knowledge_commit_sha256',CAST(:knowledge_commit_sha256 AS text)))) o
    WHERE {_COMMON} AND k.knowledge_commit_ordinal=:knowledge_commit_ordinal
""")
_FIELDS = ("knowledge_commit_ordinal", "knowledge_manifest_root_sha256", "knowledge_commit_sha256")


def install_brief_settlement_cut_fixture(conn: Connection) -> None:
    """安装固定摘要的 O42 只读证据入口；SQL 或摘要失配时报错。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _capture(conn: Connection, keys: Row) -> Row:
    """以普通连接模拟仅限 owner 的内部调用，返回实体 Q78 完整行。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    captured = dict(conn.execute(_CAPTURE, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return captured


def _read(conn: Connection, keys: Row, cut: Row) -> list[Row]:
    """使用精确 Q78 截点重建 Q75 行，返回原样状态和开放标志。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    rows = [dict(row) for row in conn.execute(_READ, {**keys, **{name: cut[name] for name in _FIELDS}}).mappings()]
    conn.exec_driver_sql("RESET ROLE")
    return rows


def test_o42_native_knowledge_cut_keeps_open_history_after_original_o15(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际 BUY 从 CREATED、确认到原 O15，验证两个旧截点、终态、空历史和摘要拒绝。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=45))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    with admin.begin() as conn:
        install_brief_settlement_cut_fixture(conn)
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        peer._peer_opening(conn, unit, execution._durable_mark(conn, claim))
    resolution = execution._prepare_sent_cost(admin, app, unit)
    boundary, _, _ = ingress.make_draft(admin, unit, cost_at_cut=partial(held._seal_cost, resolution))
    keys = {**boundary, "tenant": unit["tenant_id"]}
    v6._assert_rejected(
        app, _PRIVATE, keys, "42501", "permission denied for function _capture_brief_settlement_cut_v1",
    )

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        ledger_cuts = ingress.owner_cut_rows(conn, keys)
        assert [row["economic_commit_ordinal"] for row in ledger_cuts] == [3, 1, 1]
        created = _capture(conn, keys)
        assert created["knowledge_commit_ordinal"] == 1
        pre_enqueue = _read(conn, keys, created)
        assert len(pre_enqueue) == 1
        assert (pre_enqueue[0]["event_kind"], pre_enqueue[0]["new_economic_state"], pre_enqueue[0]["job_run_id"],
                pre_enqueue[0]["is_open"], pre_enqueue[0]["boundary_state"]) == (
            "CREATED", "PENDING_T1", None, True, "CUT_SEALED",
        )

    tenant, obligation, request = unit["tenant_id"], unit["obligation_id"], unit["continuation_request_identity_sha256"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(request, str)
    worker = settlement._SETTLEMENT_WORKER
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
    sessions = create_platform_session_factory(app)
    queued = enqueue_settlement_job(PostgresJobStore(sessions), scope, obligation, request)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        v6._tenant(conn, claim)
        confirmed_job = conn.execute(confirmation._CONFIRM, unit).mappings().one()
        assert confirmed_job["job_run_id"] == queued.job_id
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        confirmed = _capture(conn, keys)
        assert confirmed["knowledge_commit_ordinal"] == 2
        delegated = _read(conn, keys, confirmed)
        assert (delegated[0]["event_kind"], delegated[0]["new_economic_state"], delegated[0]["job_run_id"],
                delegated[0]["is_open"]) == ("ENQUEUE_CONFIRMED", "PENDING_T1", queued.job_id, True)
        assert delegated[0]["job_request_receipt_sha256"] == confirmed_job["request_receipt_sha256"]

    due = unit["original_available_at"]
    assert due == delegated[0]["original_available_at"] and isinstance(due, datetime)
    while (remaining := (due - settlement._clock(admin)).total_seconds()) > 0:
        sleep(min(remaining, 1))
    jobs = PostgresJobStore(sessions, settlement_only=True)
    lease = jobs.claim(scope, worker)
    assert lease is not None and lease.job_id == queued.job_id
    with rr.begin() as stale:
        v6._tenant(stale, keys)
        assert _read(stale, keys, confirmed) == delegated
        assert execute_claimed_settlement(jobs, scope, lease).outcome is AttemptReceiptOutcome.SUCCEEDED
        with pytest.raises(DBAPIError) as stale_capture, stale.begin_nested():
            _capture(stale, keys)
        coverage._assert_error(stale_capture.value, ("40001", "could not serialize access due to concurrent update"))

    with rr.begin() as conn:
        v6._tenant(conn, keys)
        terminal = _capture(conn, keys)
        assert terminal["knowledge_commit_ordinal"] == 4
        rows = _read(conn, keys, terminal)
        assert len(rows) == 1
        assert (rows[0]["obligation_id"], rows[0]["event_kind"], rows[0]["new_economic_state"], rows[0]["is_open"]) == (
            obligation, "SETTLED", "SETTLED", False,
        )
        assert _read(conn, keys, created) == pre_enqueue
        assert _read(conn, keys, confirmed) == delegated
        empty = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.settlement_knowledge_commits
            WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id AND knowledge_commit_ordinal=0
        """), keys).mappings().one())
        assert _read(conn, keys, empty) == []
        with pytest.raises(DBAPIError) as damaged, conn.begin_nested():
            _read(conn, keys, {**confirmed, "knowledge_commit_sha256": "f" * 64})
        coverage._assert_error(damaged.value, ("23514", _ERROR))
        assert _read(conn, keys, confirmed) == delegated
        assert _capture(conn, keys) == terminal
        trial = conn.begin_nested()
        try:
            assert conn.execute(text("""
                UPDATE dayu_platform.shadow_settlement_obligation_events
                SET created_at=created_at+interval '1 microsecond'
                WHERE (tenant_id,obligation_id,event_ordinal)=(:tenant_id,:obligation_id,3)
            """), unit).rowcount == 1
            assert _read(conn, keys, confirmed) == delegated
            with pytest.raises(DBAPIError) as bad_event, conn.begin_nested():
                _read(conn, keys, terminal)
            coverage._assert_error(bad_event.value, ("23514", _ERROR))
        finally:
            trial.rollback()
        assert _read(conn, keys, terminal) == rows
