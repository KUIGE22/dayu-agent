"""验证源自实际 O15 的恢复历史、首终态和两种原生时间。"""

from datetime import datetime, timedelta
from functools import partial
from json import loads

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_brief_settlement_knowledge_cut as cuts
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = cuts._SQL.with_name("brief-settlement-recovery-prefix.sql")
_PIN = "39a3424237993725d3a98db57d42ef315ab617d0d586a7d420cc06e2e2830c82"
_ENTRY = "_read_brief_settlement_recovery_prefix_v1"
_PRIVATE = text(f"""
    SELECT dayu_platform.{_ENTRY}(
        NULL::dayu_platform.common_outcome_snapshots,NULL::dayu_platform.settlement_knowledge_commits)
""")
_READ = text(f"""
    SELECT to_json(p.created_event)::text AS created_event,to_json(p.first_terminal_event)::text AS first_terminal_event,
        to_json(p.latest_event)::text AS latest_event,p.event_count,
        (p.first_terminal_event).business_effective_at AS terminal_business_at,
        (p.first_terminal_event).created_at AS terminal_recorded_at
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.settlement_knowledge_commits k USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    CROSS JOIN LATERAL dayu_platform.{_ENTRY}(
        s,jsonb_populate_record(k,jsonb_build_object('knowledge_commit_sha256',CAST(:knowledge_commit_sha256 AS text)))) p
    WHERE {cuts._COMMON} AND k.knowledge_commit_ordinal=:knowledge_commit_ordinal
""")

_APPEND_FIXTURE = text("""
    WITH previous AS (
        SELECT e AS event,k AS commit,h AS head
        FROM dayu_platform.shadow_settlement_obligation_events e
        JOIN dayu_platform.settlement_knowledge_commits k USING
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256,knowledge_commit_ordinal)
        JOIN dayu_platform.settlement_knowledge_heads h USING
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        WHERE (e.tenant_id,e.obligation_id,e.knowledge_commit_ordinal)
            =(:tenant_id,:obligation_id,:knowledge_commit_ordinal)
    ), sample AS (
        SELECT statement_timestamp() AS observed_at
    ), candidate AS (
        SELECT p.*,e AS event_row FROM previous p CROSS JOIN sample
        CROSS JOIN LATERAL jsonb_populate_record(p.event,jsonb_build_object(
            'event_ordinal',(p.event).event_ordinal+1,'event_kind',CAST(:kind AS text),
            'prior_event_ordinal',(p.event).event_ordinal,'prior_event_sha256',(p.event).event_sha256,
            'prior_row_version',(p.event).new_row_version,'prior_continuation_sha256',(p.event).new_continuation_sha256,
            'prior_enqueue_state',(p.event).new_enqueue_state,'prior_economic_state',(p.event).new_economic_state,
            'new_row_version',(p.event).new_row_version+1,'new_economic_state',CAST(:kind AS text),
            'knowledge_commit_ordinal',(p.commit).knowledge_commit_ordinal+1,
            'business_effective_at',sample.observed_at+CAST(:business_shift AS interval),
            'created_at',sample.observed_at+CAST(:recorded_shift AS interval),
            'deadline_at',(p.event).deadline_at+CAST(:deadline_shift AS interval))) e
    ), sealed_event AS (
        SELECT c.commit,c.head,e AS event_row FROM candidate c
        CROSS JOIN LATERAL jsonb_populate_record(c.event_row,jsonb_build_object('event_sha256',encode(sha256(
            dayu_platform.knowledge_settlement_content_preimage_v1(c.event_row)),'hex'))) e
    ), inserted_commit AS (
        INSERT INTO dayu_platform.settlement_knowledge_commits
        SELECT (s.commit).tenant_id,(s.commit).experiment_id,(s.commit).experiment_version,(s.commit).experiment_config_sha256,
            (s.event_row).knowledge_commit_ordinal,(s.commit).knowledge_commit_ordinal,
            (s.commit).knowledge_manifest_root_sha256,(s.commit).knowledge_commit_sha256,
            (s.event_row).obligation_id,(s.event_row).event_ordinal,(s.event_row).event_sha256,
            encode(sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(s.head,s.commit,s.event_row)),'hex'),
            encode(sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(s.head,s.commit,s.event_row)),'hex'),
            (s.event_row).created_at FROM sealed_event s
        RETURNING *
    ), inserted_event AS (
        INSERT INTO dayu_platform.shadow_settlement_obligation_events
        SELECT e.* FROM sealed_event s CROSS JOIN inserted_commit k
        CROSS JOIN LATERAL jsonb_populate_record(s.event_row,jsonb_build_object(
            'knowledge_manifest_root_sha256',k.knowledge_manifest_root_sha256,'knowledge_commit_sha256',k.knowledge_commit_sha256)) e
        RETURNING event_sha256
    )
    SELECT k.* FROM inserted_commit k JOIN inserted_event e ON e.event_sha256=k.obligation_event_sha256
""")


def _append_fixture(
    conn: Connection, unit: Row, cut: Row, kind: str, *,
    deadline_shift: str = "0 seconds", business_shift: str = "0 seconds", recorded_shift: str = "0 seconds",
) -> Row:
    """仅在回滚的合成试验内，使用原 Q75/Q78 编解码器附加测试终态。"""
    values = {"tenant_id": unit["tenant_id"], "obligation_id": unit["obligation_id"],
              "knowledge_commit_ordinal": cut["knowledge_commit_ordinal"], "kind": kind, "deadline_shift": deadline_shift,
              "business_shift": business_shift, "recorded_shift": recorded_shift}
    return dict(conn.execute(_APPEND_FIXTURE, values).mappings().one())


def _read(conn: Connection, keys: Row, cut: Row) -> list[Row]:
    """以原函数 owner 读取指定历史截点，读取失败时传播数据库异常。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    rows = [dict(row) for row in conn.execute(_READ, {**keys, **cut}).mappings()]
    conn.exec_driver_sql("RESET ROLE")
    return rows


def _event(row: Row, column: str) -> dict[str, JsonValue]:
    """读取 PostgreSQL 原生行的 JSON 测试投影，形状偏离时抛断言。"""
    raw = row[column]
    assert isinstance(raw, str)
    event: JsonValue = loads(raw)
    assert isinstance(event, dict)
    return event


def test_recovery_prefix_retains_original_o15_first_terminal_and_both_clocks(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从真实合成 BUY 到 O15 校验封存旧截点、真实终态、双时间和错误摘要拒绝。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=35))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    with admin.begin() as conn:
        cuts.install_brief_settlement_cut_fixture(conn)
        conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        peer._peer_opening(conn, unit, execution._durable_mark(conn, claim))
    resolution = execution._prepare_sent_cost(admin, app, unit)
    boundary, _, _ = ingress.make_draft(admin, unit, cost_at_cut=partial(held._seal_cost, resolution))
    keys = {**boundary, "tenant": unit["tenant_id"]}
    v6._assert_rejected(app, _PRIVATE, keys, "42501", f"permission denied for function {_ENTRY}")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        assert [row["economic_commit_ordinal"] for row in ingress.owner_cut_rows(conn, keys)] == [3, 1, 1]
        first_cut = cuts._capture(conn, keys)
        initial, = _read(conn, keys, first_cut)
        creation = _event(initial, "created_event")
        assert (creation["event_kind"], creation["event_ordinal"], initial["event_count"]) == ("CREATED", 0, 1)
        assert _event(initial, "latest_event") == creation and initial["first_terminal_event"] is None
        genesis = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.settlement_knowledge_commits
            WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id AND knowledge_commit_ordinal=0
        """), keys).mappings().one())
        assert _read(conn, keys, genesis) == []
        trial = conn.begin_nested()
        try:
            failed_cut = _append_fixture(conn, unit, first_cut, "FAILED_CLOSED")
            failed, = _read(conn, keys, failed_cut)
            assert _event(failed, "first_terminal_event")["new_economic_state"] == "FAILED_CLOSED"
            assert failed["first_terminal_event"] == failed["latest_event"]
            assert failed["created_event"] == initial["created_event"]
            reversed_cut = _append_fixture(conn, unit, failed_cut, "REVERSED")
            reversed_row, = _read(conn, keys, reversed_cut)
            assert reversed_row["first_terminal_event"] == failed["first_terminal_event"]
            assert _event(reversed_row, "latest_event")["new_economic_state"] == "REVERSED"
            assert _read(conn, keys, first_cut) == [initial]
        finally:
            trial.rollback()

    execution._settle_buy(admin, app, unit, claim)
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        final_cut = cuts._capture(conn, keys)
        finished, = _read(conn, keys, final_cut)
        terminal = _event(finished, "first_terminal_event")
        assert (terminal["event_kind"], terminal["event_ordinal"], finished["event_count"]) == ("SETTLED", 3, 4)
        assert _event(finished, "created_event") == creation and _event(finished, "latest_event") == terminal
        assert terminal["original_available_at"] == creation["original_available_at"]
        assert terminal["deadline_at"] == creation["deadline_at"]
        assert terminal["calendar_snapshot_sha256"] == creation["calendar_snapshot_sha256"]
        expected = cuts._read(conn, keys, final_cut)[0]
        assert (terminal["event_sha256"], terminal["knowledge_commit_sha256"]) == (
            expected["event_sha256"], expected["knowledge_commit_sha256"],
        )
        business, recorded = finished["terminal_business_at"], finished["terminal_recorded_at"]
        assert isinstance(business, datetime) and isinstance(recorded, datetime)
        assert business == unit["original_available_at"] and recorded > business
        assert (business, recorded) == (expected["business_effective_at"], expected["created_at"])
        assert _read(conn, keys, first_cut) == [initial]
        trial = conn.begin_nested()
        try:
            reversed_cut = _append_fixture(conn, unit, final_cut, "REVERSED")
            reversed_row, = _read(conn, keys, reversed_cut)
            assert reversed_row["first_terminal_event"] == finished["first_terminal_event"]
            assert _event(reversed_row, "latest_event")["new_economic_state"] == "REVERSED"
        finally:
            trial.rollback()
        for deadline_shift, business_shift, recorded_shift in (
            ("1 microsecond", "0 seconds", "0 seconds"),
            ("0 seconds", "1 microsecond", "0 seconds"),
            ("0 seconds", "-1 hour", "-1 hour"),
        ):
            trial = conn.begin_nested()
            try:
                mismatched_cut = _append_fixture(
                    conn, unit, final_cut, "REVERSED", deadline_shift=deadline_shift,
                    business_shift=business_shift, recorded_shift=recorded_shift,
                )
                with pytest.raises(DBAPIError) as mismatched, conn.begin_nested():
                    _read(conn, keys, mismatched_cut)
                o44._assert_rejection(mismatched.value, "23514", "BRIEF_SETTLEMENT_RECOVERY_PREFIX_INVALID")
            finally:
                trial.rollback()
        with pytest.raises(DBAPIError) as damaged, conn.begin_nested():
            _read(conn, keys, {**final_cut, "knowledge_commit_sha256": "f" * 64})
        o44._assert_rejection(damaged.value, "23514", cuts._ERROR)
        trial = conn.begin_nested()
        try:
            assert conn.execute(text("""
                UPDATE dayu_platform.shadow_settlement_obligation_events
                SET created_at=created_at+interval '1 microsecond'
                WHERE (tenant_id,obligation_id,event_ordinal)=(:tenant_id,:obligation_id,3)
            """), unit).rowcount == 1
            assert _read(conn, keys, first_cut) == [initial]
            with pytest.raises(DBAPIError) as corrupt, conn.begin_nested():
                _read(conn, keys, final_cut)
            o44._assert_rejection(corrupt.value, "23514", cuts._ERROR)
        finally:
            trial.rollback()
        assert _read(conn, keys, final_cut) == [finished]
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        assert _read(conn, keys, first_cut) == [initial]
        assert _read(conn, keys, final_cut) == [finished]
