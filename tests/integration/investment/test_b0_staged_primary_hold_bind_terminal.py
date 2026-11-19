"""合成库中的原 O32 终态和旧绑定回读。"""
from uuid import UUID

import pytest

from dayu.investment.domain.primary_hold_bind import PrimaryHoldBindHistoryUnavailableError
from tests.integration.investment import test_b0_staged_no_send_cost as settlement
from tests.integration.investment import test_b0_staged_primary_hold_bind as native
from tests.integration.investment import test_b0_staged_primary_hold_bind_faults as faults

pytestmark = pytest.mark.integration


def test_primary_hold_bind_rejects_history_after_original_o32_settlement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """由旧受限入口关闭并结算本次真实绑定，再以原领取回读。

    Args:
        monkeypatch: 原合成 PostgreSQL 夹具和租户隔离配置。
    Returns:
        无。
    Raises:
        AssertionError: 原结算或拒绝回读的原生证据不符合约定。
    """
    cost = settlement.native_cost
    writers = settlement.writers
    with faults._ready(monkeypatch) as (owned, engine, case):
        result = faults._bind(engine, case)
        assert result.result_kind == "BOUND"
        invocation, original_bound = native._read_bound(owned.admin, case)
        assert original_bound == result.bound
        tenant, experiment, version, config = (invocation[key] for key in cost._EXPERIMENT)
        assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
        assert type(version) is int and isinstance(config, str)
        keys: native.b1_pilot.Row = {**case.unit, **invocation, "tenant": tenant}

        with owned.admin.begin() as conn:
            settlement.v6._tenant(conn, keys)
            genesis = settlement.knowledge._ensure(conn, (tenant, experiment, version, config))
            cost._persist_cut(conn, {
                **keys,
                cost._COMMIT[0]: 0,
                cost._COMMIT[1]: genesis.manifest_root_sha256,
                cost._COMMIT[2]: genesis.commit_sha256,
            }, 1)
        held = writers._snapshot(owned.admin, keys)
        settlement._cancel_original_job(owned.app, keys)
        with settlement.system_login.staged_system_engine(owned.admin) as closer:
            close = writers._call(closer, settlement._O20, keys)
        settlement._verify_close_event(close, keys)
        assert writers._snapshot(owned.admin, keys) == held

        with settlement.system_login.staged_system_engine(owned.admin) as writer:
            settled = writers._call(writer, settlement._COST, keys)
        settlement._verify_resolution_source(settled, close, keys, held)
        assert (settled["source_kind"], settled["effective_cost_basis"], settled["effective_charge_minor"]) == (
            "RESERVATION_TERMINAL", "NO_SEND", 0,
        )

        terminal = writers._snapshot(owned.admin, keys)
        first_account = writers._only_row(held, writers._Q26)
        account = writers._only_row(terminal, writers._Q26)
        assert (first_account["row_version"], first_account["open_hold_minor"]) == (1, result.hold_minor)
        assert account == {**first_account, "row_version": 2, "open_hold_minor": 0}
        first_hold = writers._only_row(held, writers._Q27)
        reservation = writers._only_row(terminal, writers._Q27)
        assert reservation == {
            **first_hold, "state": "NO_SEND_RELEASED", "row_version": 1,
            "released_minor": result.hold_minor, "settled_at": reservation["settled_at"],
        }
        assert reservation["settled_at"] is not None
        assert len(terminal[writers._Q28]) == 2 and len(terminal[writers._Q52]) == 1
        bound_and_close = settlement._snapshot_sources(owned.admin, keys)
        assert len(bound_and_close["agent_research_invocation_events"]) == 2

        before = native.o18._snapshot(owned.admin)
        with pytest.raises(PrimaryHoldBindHistoryUnavailableError):
            faults._bind(engine, case)
        assert native.o18._snapshot(owned.admin) == before
        assert writers._snapshot(owned.admin, keys) == terminal
        assert settlement._snapshot_sources(owned.admin, keys) == bound_and_close
        print("native_bind_original_o32 no_send_released history_unavailable zero_new_facts")
