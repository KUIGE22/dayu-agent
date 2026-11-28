"""在原 O33 截点上验证 O34 纯现金快照及提交确认丢失后的重放。"""

from decimal import Decimal
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-cash-valuation.sql"
_PIN = "e9855837bcf0f1dd60c3c480366a13721da4dcdd5ffd7d63aa0667523638dec9"
_ENTRY = "_generate_cash_only_shadow_portfolio_snapshot_v1"
_CAPTURE = text(f"""
    SELECT p.* FROM dayu_platform.{_ENTRY}(
        {cuts._CUT_ARGS},CAST(:arm_code AS varchar),CAST(:ledger_cut_sha256 AS char(64))) p
""")
_ROWS = text("""
    SELECT p.* FROM dayu_platform.shadow_portfolio_snapshots p
    WHERE (p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version)
        = (:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
    ORDER BY p.arm_code
""")
_INVALID = "OUTCOME_CASH_VALUATION_SOURCE_INVALID"
_ACK = "synthetic O34 cash valuation commit acknowledgement loss"


def _install(conn: Connection) -> None:
    """安装固定摘要的 O34 候选，摘要失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def test_cash_valuation_stages_exact_opening_and_replays_after_real_commit_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """O33 同事务持久化 A1 快照。后续事务以不可变账本重算，并拒绝 A2 补写及 Q0 持仓。"""
    admin, app = shadow_v6_candidate_pg
    q0, keys = cuts._install_and_seed(admin)
    with admin.begin() as conn:
        _install(conn)
    v6._assert_rejected(
        app, _CAPTURE, {**keys, "arm_code": "A1", "ledger_cut_sha256": "0" * 64},
        "42501", f"permission denied for function {_ENTRY}",
    )

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    first: three._Row = {}
    retained: dict[str, three._Row] = {}
    commit = admin.dialect.do_commit
    with rr.connect() as writer:
        first_backend = writer.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """在实际提交后仅给首个后端注入确认丢失。"""
            commit(connection)
            if connection.driver_connection is first_backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(admin.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, keys)
                writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                with pytest.raises(DBAPIError) as draft, writer.begin_nested():
                    writer.execute(_CAPTURE, {**keys, "arm_code": "A1", "ledger_cut_sha256": "0" * 64}).one()
                o44._assert_rejection(draft.value, "23514", "OUTCOME_CASH_VALUATION_REQUIRES_CUT_SEALED")
                writer.exec_driver_sql("RESET ROLE")
                retained = {str(c["arm_code"]): c for c in cuts.owner_cut_rows(writer, keys)}
                writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                with pytest.raises(DBAPIError) as foreign, writer.begin_nested():
                    writer.execute(_CAPTURE, {**retained["A1"], "ledger_cut_sha256": retained["A2"]["ledger_cut_sha256"]}).one()
                o44._assert_rejection(foreign.value, "23514", _INVALID)
                with pytest.raises(DBAPIError) as unsupported, writer.begin_nested():
                    writer.execute(_CAPTURE, retained["Q0"]).one()
                o44._assert_rejection(unsupported.value, "23514", "OUTCOME_CASH_VALUATION_REQUIRES_OPENING_ONLY")
                first = dict(writer.execute(_CAPTURE, retained["A1"]).mappings().one())
                assert dict(writer.execute(_CAPTURE, retained["A1"]).mappings().one()) == first
        writer.invalidate()

    assert first["cash_minor"] == Decimal(1000)
    assert first["market_value_minor"] == first["reserved_minor"] == Decimal(0)
    assert first["economic_commit_ordinal"] == 1
    assert isinstance(created_at := first["created_at"], datetime)
    assert isinstance(observed_at := retained["A1"]["cut_observed_at"], datetime)
    assert created_at >= observed_at
    for name in ("ledger_cut_sha256", "economic_manifest_root_sha256", "economic_commit_sha256"):
        assert first[name] == retained["A1"][name]
    assert first["lots_sha256"] == retained["A1"]["lot_root_sha256"]

    with admin.begin() as economic:
        v6._tenant(economic, keys)
        assert o15._settle(economic, q0)
        assert [dict(row) for row in economic.execute(_ROWS, keys).mappings()] == [first]
        with pytest.raises(DBAPIError) as immutable, economic.begin_nested():
            economic.execute(text("""
                UPDATE dayu_platform.shadow_portfolio_snapshots SET cash_minor=777
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys)
        o44._assert_rejection(immutable.value, "55000", "SHADOW_REQUEST_IMMUTABLE")

    with rr.begin() as observer:
        assert observer.connection.driver_connection is not first_backend
        v6._tenant(observer, keys)
        with observer.begin_nested() as changed_live_projection:
            # A rolled-back synthetic control checks that replay ignores the same arm's live cash.
            changed = observer.execute(text("""
                UPDATE dayu_platform.shadow_cash_accounts SET balance_minor=1001
                WHERE (tenant_id,portfolio_id,portfolio_version)=(:tenant_id,:portfolio_id,:portfolio_version)
            """), retained["A1"])
            assert changed.rowcount == 1
            observer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert dict(observer.execute(_CAPTURE, retained["A1"]).mappings().one()) == first
            changed_live_projection.rollback()
        observer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(observer.execute(_CAPTURE, retained["A1"]).mappings().one()) == first
        with pytest.raises(DBAPIError) as later, observer.begin_nested():
            observer.execute(_CAPTURE, retained["A2"]).one()
        o44._assert_rejection(later.value, "23514", "OUTCOME_CASH_VALUATION_REQUIRES_ORIGINAL_CUT_TRANSACTION")
        assert [dict(row) for row in observer.execute(_ROWS, keys).mappings()] == [first]
