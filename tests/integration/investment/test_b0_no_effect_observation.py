"""在隔离库从 A1/A2 原生零增量记录观察共同截面的终态。"""

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue

from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_common_outcome_cut as cut_owner
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_peer_no_effect as effect_owner
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.settled_observation_fixture import observe_settled_checkpoint
from tests.integration.investment.test_b0_cut_sealed_metrics_persistence import _COST_KEY
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/no-effect-checkpoint-observation.sql"
_SHA = "20ce770d15d4473274b5d0b9916ba3cff77a3260acb5936be2e75f42a16af69f"
_OBSERVE = text("""
    SELECT o.* FROM dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
        :tenant_id, :outcome_snapshot_id, CAST(:outcome_snapshot_version AS bigint),
        CAST(:outcome_snapshot_sha256 AS character(64)), CAST(:ledger_cut_sha256 AS character(64)),
        :checkpoint_id, CAST(:checkpoint_version AS bigint)
    ) AS o
""")
_COUNT = text("""
    SELECT count(*) FROM dayu_platform.unit_arm_checkpoint_observation_receipts
    WHERE tenant_id=:tenant_id
""")
_FAILURE = "SHADOW_NO_EFFECT_OBSERVATION_INVALID"


def _observe(conn: Connection, cut: Row, checkpoint: dict[str, JsonValue]) -> Row:
    """观察一个精确截面与检查点，SQL 拒绝时由调用方回滚。"""
    arguments = {**cut, "checkpoint_id": checkpoint["checkpoint_id"], "checkpoint_version": checkpoint["checkpoint_version"]}
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    receipt = dict(conn.execute(_OBSERVE, arguments).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return receipt


def test_observe_zero_effect_at_original_cut_and_recover(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """两臂同事务首写，拒绝跨臂和迟到首写，独立连接恢复原回执。"""
    admin, app = shadow_v6_candidate_pg
    q0, claim, assessment, sources = peer.prepare_peer_no_effect(admin, app, monkeypatch)
    same_cut._settle_buy(admin, app, q0, claim)
    with admin.begin() as conn:
        effect_owner.install_peer_no_effect_fixture(conn)
        conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        v6._tenant(conn, {"tenant": q0["tenant_id"]})
        checkpoints: list[dict[str, JsonValue]] = []
        for source in sources:
            checkpoint = effect_owner.commit_peer_no_effect(conn, source.proposal)["checkpoint"]
            assert isinstance(checkpoint, dict)
            checkpoints.append(checkpoint)

    def cost_at_cut(conn: Connection, keys: Row, stamp: datetime, xid: int) -> Row:
        """封存同一评估的原生非零合成费用集。"""
        assert all(assessment.resolution[key] == value for key, value in keys.items())
        cost = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return {key: cost[key] for key in (*_COST_KEY, "cost_set_sha256")}

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        boundary, _, _ = cut_owner.make_draft_in_transaction(conn, q0, cost_at_cut=cost_at_cut, forward_count=0)
        cuts = cut_owner.owner_cut_rows(conn, boundary)
        first_backend = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [4, 2, 2]
        with pytest.raises(DBAPIError) as mismatch, conn.begin_nested():
            _observe(conn, cuts[1], checkpoints[1])
        runtime._assert_rejection(mismatch.value, "23514", _FAILURE)
        settled_checkpoint = terminal._lock_settled_checkpoint(conn, q0, cuts[0])
        settled = observe_settled_checkpoint(conn, cuts[0], settled_checkpoint)
        assert (settled["observed_checkpoint_state"], settled["observed_at"]) == ("SETTLED", cuts[0]["cut_observed_at"])
        receipts = [_observe(conn, cut, cp) for cut, cp in zip(cuts[1:], checkpoints, strict=True)]
        for cut, cp, receipt in zip(cuts[1:], checkpoints, receipts, strict=True):
            assert (receipt["arm_code"], receipt["portfolio_id"]) == (cut["arm_code"], cut["portfolio_id"])
            assert (receipt["observed_checkpoint_state"], receipt["observed_row_version"]) == ("NO_EFFECT_CLOSED", 3)
            assert receipt["observed_checkpoint_sha256"] == cp["checkpoint_sha256"]
            assert receipt["observed_at"] == cut["cut_observed_at"]

    cost_keys = {key: boundary[key] for key in (*_COST_KEY, "cost_set_sha256")}

    def retained_cost(_conn: Connection, _keys: Row, _stamp: datetime, _xid: int) -> Row:
        """在第二个共同截面复用第一笔已封存的费用身份。"""
        return cost_keys

    second, _, _ = cut_owner.make_draft(admin, q0, cost_at_cut=retained_cost)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, {"tenant": q0["tenant_id"]})
        late_cut = cut_owner.owner_cut_rows(conn, second)[1]
    with admin.connect() as held, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        held_backend = held.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert held_backend == first_backend
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != first_backend
        v6._tenant(conn, {"tenant": q0["tenant_id"]})
        with pytest.raises(DBAPIError) as late, conn.begin_nested():
            _observe(conn, late_cut, checkpoints[0])
        runtime._assert_rejection(late.value, "23514", _FAILURE)
        recovered = [_observe(conn, cut, cp) for cut, cp in zip(cuts[1:], checkpoints, strict=True)]
        assert recovered == receipts
        assert conn.execute(_COUNT, boundary).scalar_one() == 3
