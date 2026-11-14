"""验证独立日历覆盖、成交日历父链和原估值网格的逐点相等。"""

from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-calendar-grid.sql"
_PIN = "1c471a23740be8fa273fa62899e31bffddf5a7cccba82c01b18e0398e444394e"
_ENTRY = "_verify_outcome_calendar_grid_v1"
_READ = text(f"SELECT g.* FROM dayu_platform.{_ENTRY}({cuts._CUT_ARGS}) g ORDER BY g.grid_ordinal")
_TABLE = "dayu_platform.staged_outcome_calendar_approvals_v1"
_REGISTER = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,calendar_snapshot_sha256,
        schedule_artifact_id,schedule_artifact_version,schedule_artifact_content_sha256,schedule_receipt_sha256,
        review_id,review_sha256)
    VALUES ({cuts._CUT_ARGS},:calendar_snapshot_sha256,
        :schedule_artifact_id,:schedule_artifact_version,:schedule_artifact_content_sha256,:schedule_receipt_sha256,
        :calendar_review_id,:calendar_review_sha256)
    RETURNING approved_at
""")
_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)
_BAD_GRID = "OUTCOME_CALENDAR_GRID_INVALID"


def _install(conn: Connection) -> None:
    """安装固定摘要的候选，字节失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _four_day_boundary(admin: Engine) -> tuple[Row, datetime, datetime]:
    """在原封存成本边界建立四日覆盖，其中一日显式休市。"""
    unit, previous = cuts._install_and_seed(admin)
    observed = previous["cost_cutoff_at"]
    assert isinstance(observed, datetime)
    end = observed
    start = end - timedelta(days=3)
    with admin.begin() as conn:
        grid.install_outcome_mark_grid_fixture(conn)
        _install(conn)
        v6._tenant(conn, previous)
        assert conn.execute(text("""
            DELETE FROM dayu_platform.common_outcome_snapshots
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), previous).rowcount == 1
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET return_window_seconds=259200 WHERE tenant_id=:tenant_id
        """), previous).rowcount == 1
        scope = {k: unit[k] for k in three._EXPERIMENT}
        policy = dict(conn.execute(cuts._POLICY, scope).mappings().one())
        cost = {k: previous[k] for k in (
            "horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
        )}
        draft = three._insert_draft(conn, scope, policy, cost, start, end, observed)
    return {**unit, **draft, "tenant": unit["tenant_id"]}, start, end


def bind_complete_outcome_calendar_fixture(
    conn: Connection, keys: Row, start: datetime, end: datetime, monkeypatch: pytest.MonkeyPatch,
    *, marks: grid.Marks, defect: str = "none",
) -> Row:
    """绑定 UTC 报价与原生日历。未报价日期设为休市，返回尚未插入的收盘审批参数。"""
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    assert defect in {"none", "omitted-date", "omitted-mark", "wrong-close", "wrong-open", "wrong-ordinal", "wrong-selector"}
    assert start.utcoffset() == end.utcoffset() == timedelta(0) and start.date() < end.date()
    assert all(at.utcoffset() == timedelta(0) and start <= at <= end for _, at, _ in marks)
    ordered_sessions = sorted({at for _, at, _ in marks})
    assert ordered_sessions and ordered_sessions[0] == start and ordered_sessions[-1] == end
    schedule_open_dates = {point.date(): point for point in ordered_sessions}
    assert len(schedule_open_dates) == len(ordered_sessions)
    interior_session = next(iter(ordered_sessions[1:-1]), None)
    gap_date = next(
        (start.date() + timedelta(days=offset) for offset in range(1, (end.date() - start.date()).days)
         if start.date() + timedelta(days=offset) not in schedule_open_dates),
        None,
    )
    if defect == "omitted-date":
        assert gap_date is not None or interior_session is not None
    if defect in {"omitted-mark", "wrong-close", "wrong-open"}:
        assert interior_session is not None
    calendar_days: list[JsonValue] = []
    for marker in ordered_sessions:
        opened = _opening_at(marker)
        us = (opened - _EPOCH) // timedelta(microseconds=1)
        calendar_days.append({"market_date": marker.date().isoformat(), "open_pg_us": str(us)})
    calendar_raw = codec._canonical({
        "schema": "investment.shadow-market-calendar.v1", "timezone": "UTC", "days": calendar_days,
    })
    normal_artifact, normal_quotes = sources._artifact, grid._source_quotes
    calendar_identity: dict[str, JsonValue] = {}

    def original_calendar(
        connection: Connection, organization: UUID, schema: str, raw: bytes, *,
        content_sha: str | None = None, receipt: bytes | None = None, artifact: UUID | None = None,
    ) -> dict[str, JsonValue]:
        """将通用父工件占位替换为真实原生日历，捕获保留身份。"""
        if schema == "fixture.o34-calendar":
            result = normal_artifact(connection, organization, "investment.shadow-market-calendar", calendar_raw, artifact=artifact)
            calendar_identity.update(result)
            return result
        return normal_artifact(connection, organization, schema, raw, content_sha=content_sha, receipt=receipt, artifact=artifact)

    def original_quote_ordinal(
        template: dict[str, JsonValue], marks: grid.Marks, instrument: dict[str, JsonValue],
        calendar: dict[str, JsonValue], *, mode: str,
    ) -> tuple[list[JsonValue], list[JsonValue]]:
        """让原报价指向原生日历里的实际零基位置。"""
        quotes, records = normal_quotes(template, marks, instrument, calendar, mode=mode)
        dates = [point.date().isoformat() for point in ordered_sessions]
        for item in quotes:
            assert isinstance(item, dict)
            leaf = item["calendar_session"]
            assert isinstance(leaf, dict) and isinstance(date_name := leaf["calendar_session_id"], str)
            leaf["record_ordinal"] = (0 if defect == "wrong-ordinal" else dates.index(date_name))
        return quotes, records

    grid_marks = tuple(mark for mark in marks if defect != "omitted-mark" or mark[1] != interior_session)
    with monkeypatch.context() as patch:
        patch.setattr(grid.sources, "_artifact", original_calendar)
        patch.setattr(grid, "_source_quotes", original_quote_ordinal)
        # The existing fixture hashes each original parent raw body. Redirect its independently
        # encoded calendar test placeholder at the input boundary so digest and native bytes agree.
        normal_canonical = codec._canonical

        def calendar_wire(value: JsonValue) -> bytes:
            """返回真实日历测试工件的独立规范字节。"""
            return calendar_raw if value == {"fixture": "immutable reviewed mark grid calendar"} else normal_canonical(value)

        patch.setattr(grid.codec, "_canonical", calendar_wire)
        bound = grid.bind_daily_mark_grid_fixture(conn, keys, marks=grid_marks)
    assert calendar_identity and bound["calendar_sha"] == calendar_identity["artifact_content_sha256"]

    schedule_days: list[JsonValue] = []
    omitted_date = gap_date if gap_date is not None else (interior_session.date() if interior_session else None)
    for index in range((end.date() - start.date()).days + 1):
        one_day: date = start.date() + timedelta(days=index)
        if defect == "omitted-date" and one_day == omitted_date:
            continue
        close = schedule_open_dates.get(one_day)
        if close is None:
            schedule_days.append({"market_date": one_day.isoformat(), "state": "CLOSED"})
        else:
            open_at = _opening_at(close)
            if defect == "wrong-close" and close == interior_session:
                close += timedelta(minutes=5)
            if defect == "wrong-open" and close == interior_session:
                open_at += timedelta(minutes=5)
            schedule_days.append({
                "market_date": one_day.isoformat(), "state": "OPEN",
                "open_at": sources._wire_timestamp(open_at), "close_at": sources._wire_timestamp(close),
            })
    schedule = codec._canonical({
        "schema_name": "investment.staged-outcome-close-calendar", "schema_version": 2,
        "calendar": calendar_identity, "timezone_name": "UTC",
        "economic_cut_selection": "CREATED_AT_ONLY" if defect == "wrong-selector" else "LOGICAL_OPERATION_AT_INCLUSIVE_V1",
        "first_local_date": start.date().isoformat(), "last_local_date": end.date().isoformat(), "days": schedule_days,
    })
    source = sources._artifact(conn, tenant, "investment.staged-outcome-close-calendar", schedule)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_artifacts SET schema_version=2
        WHERE tenant_id=:tenant_id AND artifact_id=CAST(:artifact_id AS uuid) AND artifact_version=:artifact_version
    """), {**source, "tenant_id": tenant}).rowcount == 1
    artifact_id, version, content_sha, receipt_sha = (
        source["artifact_id"], source["artifact_version"], source["artifact_content_sha256"],
        source["producer_receipt_sha256"],
    )
    assert isinstance(artifact_id, str) and type(version) is int
    assert isinstance(content_sha, str) and isinstance(receipt_sha, str)
    return {
        **bound, "calendar_snapshot_sha256": bound["calendar_sha"],
        "schedule_artifact_id": UUID(artifact_id), "schedule_artifact_version": version,
        "schedule_artifact_content_sha256": content_sha, "schedule_receipt_sha256": receipt_sha,
        "calendar_review_id": uuid4(), "calendar_review_sha256": sha256(b"synthetic calendar reviewer").hexdigest(),
    }


def _opening_at(close: datetime) -> datetime:
    """构造同一 UTC 日期的合成开盘，适用于全天任意测试时钟。"""
    midnight = close.replace(hour=0, minute=0, second=0, microsecond=0)
    return min(midnight, close - timedelta(microseconds=1))


def test_complete_calendar_rejects_sparse_and_misdated_marks_and_replays_exact_grid(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """完整三次收盘与一次休市可重查，漏日期、漏标记、错时刻和错序号全部拒绝。"""
    admin, app = shadow_v6_candidate_pg
    keys, start, end = _four_day_boundary(admin)
    security = keys["security_id"]
    assert isinstance(security, UUID)
    marks: grid.Marks = ((security, start, 100), (security, start + timedelta(days=2), 101), (security, end, 102))
    v6._assert_rejected(app, _READ, keys, "42501", f"permission denied for function {_ENTRY}")
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        for defect in ("omitted-date", "omitted-mark", "wrong-close", "wrong-open", "wrong-ordinal", "wrong-selector"):
            with pytest.raises(DBAPIError) as error, conn.begin_nested():
                conn.execute(_REGISTER, bind_complete_outcome_calendar_fixture(
                    conn, keys, start, end, monkeypatch, marks=marks, defect=defect,
                )).one()
            o44._assert_rejection(error.value, "23514", _BAD_GRID)
        bound = bind_complete_outcome_calendar_fixture(conn, keys, start, end, monkeypatch, marks=marks)
        with pytest.raises(DBAPIError) as wrong_review, conn.begin_nested():
            conn.execute(_REGISTER, {**bound, "schedule_receipt_sha256": "0" * 64}).one()
        o44._assert_rejection(wrong_review.value, "23514", _BAD_GRID)
        assert isinstance(conn.execute(_REGISTER, bound).scalar_one(), datetime)
        with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
            conn.exec_driver_sql(f"UPDATE {_TABLE} SET review_sha256=repeat('0',64)")
        o44._assert_rejection(immutable.value, "55000", "SHADOW_REQUEST_IMMUTABLE")

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        assert len(cuts.owner_cut_rows(conn, keys)) == 3
        with pytest.raises(DBAPIError) as late, conn.begin_nested():
            conn.execute(_REGISTER, bound).one()
        o44._assert_rejection(late.value, "23514", "OUTCOME_CALENDAR_APPROVAL_REQUIRES_DRAFT")
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        rows = conn.execute(_READ, keys).all()
        assert [(row.mark_at, row.grid_ordinal) for row in rows] == [
            (start, 0), (start + timedelta(days=2), 1), (end, 2),
        ]
        assert len({row.calendar_schedule_sha256 for row in rows}) == 1
        assert {row.mark_grid_sha256 for row in rows} == {row.mark_grid_sha256 for row in conn.execute(grid._READ, keys)}
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_READ, keys).all() == rows
