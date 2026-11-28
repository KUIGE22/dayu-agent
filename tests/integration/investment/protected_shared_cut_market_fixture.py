"""以合成双向成交的实际时钟建立经复核的 USD 逐日收盘网格。"""

from datetime import datetime, timedelta, timezone
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_outcome_calendar_grid as calendar
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o28_research_parent import Row

_DAY = timedelta(days=1)
_OPENING_AT = phase._STAMP + timedelta(seconds=economic._OPENING.ordinal)
_PRICE_MINOR = 137
_HISTORY = text(f"""
    SELECT h.authority_commit_ordinal,h.economic_operation_kind,h.created_at
    FROM dayu_platform.shadow_projection_receipts h
    WHERE {" AND ".join(f"h.{key}=:{key}" for key in genesis._IDENTITY)}
      AND h.subject_kind='ECONOMIC_COMMIT'
    ORDER BY h.authority_commit_ordinal
""")
_FILLS = text(f"""
    SELECT e.economic_commit_ordinal,f.fill_side,f.security_id,f.price_minor,f.occurred_at
    FROM dayu_platform.execution_effect_bundles e
    JOIN dayu_platform.shadow_fills f
      USING (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
    WHERE {" AND ".join(f"e.{key}=:{key}" for key in genesis._IDENTITY)} AND e.effect_kind='FILL'
    ORDER BY e.economic_commit_ordinal
""")
_POLICY_WIRE = text("""
    SELECT policy_bytes FROM dayu_platform.quant_policy_snapshots
    WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
      AND state='SEALED' AND currency='USD'
""")


def protected_shared_cut_return_window_seconds(conn: Connection) -> int:
    """首次写 Q09 前按数据库 UTC 日计算窗口，为旧原生开仓留出两个日历日。"""
    observed = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(observed, datetime)
    days = (observed.astimezone(timezone.utc).date() - _OPENING_AT.date()).days + 2
    assert 3 <= days <= 365
    return days * 86_400


def _read_mark_inputs(conn: Connection, q0: Row, start: datetime, end: datetime) -> tuple[UUID, datetime, datetime]:
    """逐项核对合成开仓、BUY、真实 O15 及受保护 SELL 的已提交原生时钟。"""
    history = conn.execute(_HISTORY, q0).all()
    assert [(ordinal, kind) for ordinal, kind, _ in history] == list(enumerate((
        "ECONOMIC_GENESIS", "OPENING", "ADMISSION", "FILL", "SETTLEMENT", "ADMISSION", "FILL",
    )))
    _, opening, _, buy, settled, sell_admitted, sell_filled = (
        at.astimezone(timezone.utc) for _, _, at in history
    )
    assert opening == _OPENING_AT
    interior = buy.replace(hour=0, minute=0, second=1, microsecond=0) + _DAY
    assert start < opening < buy < interior < settled <= sell_admitted <= sell_filled < end
    assert 1 <= (end.date() - start.date()).days <= 365
    assert len({mark.date() for mark in (start, opening, interior, end)}) == 4
    assert all(mark > mark.replace(hour=0, minute=0, second=0, microsecond=0)
               for mark in (start, opening, interior, end))

    buy_fill, sell_fill = conn.execute(_FILLS, q0).all()
    security = buy_fill.security_id
    assert isinstance(security, UUID)
    assert buy_fill == (3, "BUY", security, _PRICE_MINOR, buy)
    assert sell_fill == (6, "SELL", security, _PRICE_MINOR, sell_filled)
    return security, opening, interior


def bind_protected_shared_cut_market(
    conn: Connection, keys: Row, q0: Row, monkeypatch: pytest.MonkeyPatch,
) -> Row:
    """审批完整的合成日历、原格式收盘报价及相关工件，返回已核验的标记键。"""
    phase.snapshots._set_tenant(conn, keys["tenant_id"])
    common = dict(conn.execute(forward._COMMON, keys).mappings().one())
    assert common["snapshot_state"] == "DRAFT" and common["row_version"] == 0
    assert common["outcome_snapshot_sha256"] == keys["outcome_snapshot_sha256"]
    assert all(common[key] == q0[key] for key in genesis._IDENTITY[:4]) and q0["arm_code"] == "Q0"
    assert common["return_anchor_timezone"] == "UTC" and common["return_anchor_kind"] == "OUTCOME_AS_OF"
    start, end = (common[k] for k in ("return_observation_start_at", "as_of_at"))
    assert isinstance(start, datetime) and isinstance(end, datetime)
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    assert common["return_observation_end_at"] == end
    assert end - start == timedelta(seconds=common["return_window_seconds"])
    assert isinstance(common["cutoff_at"], datetime) and common["cutoff_at"] >= end
    original_policy = conn.execute(_POLICY_WIRE, common).scalar_one()
    wire = loads(original_policy)
    assert all(wire[name] == common[name] for name in forward._POLICY_NAMES)
    assert wire["currency_unit"] == {"currency": "USD", "minor_unit_exponent": 2}

    security, opening, interior = _read_mark_inputs(conn, q0, start, end)
    approval = calendar.bind_complete_outcome_calendar_fixture(
        conn, keys, start, end, monkeypatch,
        marks=tuple((security, point, _PRICE_MINOR) for point in (start, opening, interior, end)),
    )
    assert isinstance(conn.execute(calendar._REGISTER, approval).scalar_one(), datetime)
    assert conn.execute(_POLICY_WIRE, common).scalar_one() == original_policy
    current = dict(conn.execute(forward._COMMON, keys).mappings().one())
    assert (current["market_snapshot_sha256"], current["calendar_snapshot_sha256"], current["valuation_method"]) == (
        approval["market_event_snapshot_sha256"], approval["calendar_snapshot_sha256"], "REVIEWED_OFFICIAL_CLOSE_V1",
    )
    return {
        **approval, "fixture_security_id": security, "fixture_opening_at": opening,
        "fixture_interior_at": interior, "fixture_as_of_at": end,
    }
