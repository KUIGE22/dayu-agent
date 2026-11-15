"""在同一原生 USD 策略和组合 BUY 上验证三臂评估及持久人工确认。"""

from datetime import datetime, timedelta, timezone
from functools import partial
from json import loads
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text

from tests.integration.investment import held_buy_veto_o42_fixture as brief
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_calibration_confidence_policy as confidence
from tests.integration.investment import test_b0_calibration_interval_policy as intervals
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_native_o08_buy_initial_parents as parents
from tests.integration.investment import test_b0_native_o08_protected_buy_execution as usd
from tests.integration.investment import test_b0_o10_buy_veto_population as outcomes
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o11_buy_veto_batch as o11
from tests.integration.investment import test_b0_p09_o15_terminal_integration as p09
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment import test_b0_staged_o08_policy_seal as o08
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.held_buy_veto_market_fixture import held_buy_veto_return_window_seconds
from tests.integration.investment.o08_genesis8_coinstall import (
    GENESIS_VERIFY_SHA256,
    install_genesis8_for_protected_buy,
)
from tests.integration.investment.o08_native_buy_assessed_peers import (
    install_native_buy_assessed_peers,
    prepare_native_buy_assessed_peers,
    read_native_buy_assessed_cohort,
)
from tests.integration.investment.o08_native_buy_brief_fixture import native_brief_source
from tests.integration.investment.o08_native_buy_confidence_fixture import (
    install_native_calibration_interval,
    install_native_confidence_partition,
)
from tests.integration.investment.o08_native_buy_evidence_fixture import (
    assert_native_buy_evidence_immutable,
    install_native_buy_evidence_guards,
    read_native_buy_unit_evidence,
)
from tests.integration.investment.o08_native_buy_execution_fixture import (
    execute_native_buy_with_o08_policy,
    prepare_native_buy_market,
)
from tests.integration.investment.o08_native_buy_policy_parents import (
    attach_native_buy_policy_parents,
    plan_native_buy_population,
)
from tests.integration.investment.o08_native_buy_settlement_fixture import (
    install_native_buy_settlement,
    settle_native_policy_buy,
)
from tests.integration.investment.o11_buy_veto_fixture import O11BuyVetoFixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SETTLEMENT_LEAD = timedelta(minutes=3)
_PUBLICATION_ROLE_GRANTS = {
    "_authorize_human_action_v1": (
        "dayu_published_brief_ack_owner=X/dayu_platform_function_owner",
        "dayu_published_brief_read_owner=X/dayu_platform_function_owner",
    ),
    "record_human_decision_action_v1": ("dayu_published_brief_ack_owner=X/dayu_platform_function_owner",),
}


def _assert_retained_routines(before: dict[int, str], after: dict[int, str]) -> None:
    """核对原例程目录，只允许发布回执和读取角色获得原人工授权入口的专用调用权限。"""
    reviewed: set[str] = set()
    for oid, definition in before.items():
        if after[oid] == definition:
            continue
        expected = loads(definition)
        name = expected["proname"]
        assert name in _PUBLICATION_ROLE_GRANTS and name not in reviewed
        acl = expected["proacl"]
        grants = _PUBLICATION_ROLE_GRANTS[name]
        assert isinstance(acl, list) and set(acl).isdisjoint(grants)
        expected["proacl"] = [*acl, *grants]
        assert loads(after[oid]) == expected
        reviewed.add(name)
    assert reviewed == _PUBLICATION_ROLE_GRANTS.keys()


def _freeze_outcome_population(admin: Engine, cohort: O11BuyVetoFixture) -> Row:
    """参数为隔离引擎及三臂终态。按 O11、O10、O09 固定总体，状态和回放不一致时抛断言。"""
    keys = {**cohort.unit, **o11._keys(cohort.batch)}
    with admin.begin() as conn:
        outcomes.install_o11_buy_veto_fixture(conn, use_p09_terminal_clock=True)
        outcomes.install_o10_buy_veto_population_fixture(conn)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            disposition = tuple(conn.execute(o11._ENTRY, keys).scalars())
            assert tuple(row["arm_code"] for row in disposition) == o11._ARMS
            unit = dict(conn.execute(outcomes._O10, keys).mappings().one())
            frozen = dict(conn.execute(outcomes._O09, keys).mappings().one())
            assert unit["unit_state"] == "OUTCOME_PENDING"
            assert (frozen["state"], frozen["frozen_materialized_unit_count"]) == ("FROZEN", 1)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert tuple(conn.execute(o11._ENTRY, keys).scalars()) == disposition
            assert dict(conn.execute(outcomes._O10, keys).mappings().one()) == unit
            assert dict(conn.execute(outcomes._O09, keys).mappings().one()) == frozen
    return frozen


def test_native_o08_buy_t1_assesses_three_arms_and_retains_human_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以真实 BUY、Q21、O15 和同行来源驱动同 Q09 的评估与人工确认，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    tenant = uuid4()
    buy._install(admin)
    with admin.begin() as conn:
        install_genesis8_for_protected_buy(conn)
        o02._install(conn, genesis_verifier_sha=GENESIS_VERIFY_SHA256)
        conn.execute(
            text("""
                INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
                VALUES (:id,:slug,'Synthetic native assessed BUY','active')
            """),
            {"id": tenant, "slug": f"native-assessed-buy-{tenant.hex}"},
        )
    install_native_buy_settlement(admin)
    with admin.begin() as conn:
        p09.install_terminal_clock_fixture(conn)
        install_native_buy_assessed_peers(conn)
        install_native_buy_evidence_guards(conn)
        v6._tenant(conn, {"tenant": tenant})
        assessment_funding = genesis._typed_artifact(conn, tenant, "funding")
        same_cut.native_cut.install_common_outcome_cut_fixture(conn)
        same_cut.human._install_review(conn)
        same_cut.install_settled_observation_fixture(conn)
        return_window = held_buy_veto_return_window_seconds(conn)
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        protected = parents._protected_routines(conn)

    now = now.astimezone(timezone.utc)
    due = now + _SETTLEMENT_LEAD
    due_midnight = due.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = min(now.replace(microsecond=0) - timedelta(seconds=1), due_midnight - timedelta(seconds=1))
    policy, security, locator = usd._commit_policy(
        admin, tenant, cutoff, due, monkeypatch,
        return_window_seconds=return_window, required_external_gate_codes=(brief.gate._GATE,),
    )
    retained_policy = o08._read_committed(admin, locator)
    market = prepare_native_buy_market(admin, policy)
    population = plan_native_buy_population()
    experiment, unit = attach_native_buy_policy_parents(
        admin, policy, security, market_quote=market.quote, population=population,
        assessment_funding=assessment_funding,
    )
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, {"tenant": tenant})
        sealed_evidence = read_native_buy_unit_evidence(observer, unit)
    with admin.begin() as negative:
        v6._tenant(negative, {"tenant": tenant})
        assert_native_buy_evidence_immutable(negative, unit)
    claim, obligation = execute_native_buy_with_o08_policy(
        admin, app, policy, experiment, unit, market, monkeypatch, slot_sha256=population.slot_sha256["Q0"],
        assessment_funding=assessment_funding,
    )
    peers = prepare_native_buy_assessed_peers(
        admin, app, claim, obligation, monkeypatch, slot_sha256=population.slot_sha256,
    )
    settled = settle_native_policy_buy(admin, app, obligation, monkeypatch, p09_terminal_clock=True)
    assert settled.unit_id == unit["unit_id"] and settled.obligation_id == obligation["obligation_id"]
    terminal = p09._terminal(admin, obligation)
    assert terminal["authenticated"] is True and terminal["created_at"] == settled.settled_at
    cohort = read_native_buy_assessed_cohort(admin, peers)
    frozen = _freeze_outcome_population(admin, cohort)
    assert all(frozen[key] == unit[key] == policy[key] for key in parents._POLICY_KEY)

    with monkeypatch.context() as patch:
        patch.setattr(codec, "_pinned", partial(native_brief_source, codec._pinned))
        patch.setattr(confidence, "install_calibration_confidence_policy_fixture", install_native_confidence_partition)
        patch.setattr(intervals, "install_calibration_interval_policy_fixture", install_native_calibration_interval)
        outcomes._seal_assessed_common_cut(admin, app, cohort, frozen, patch)

    keys = {**cohort.unit, "tenant": tenant}
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(observer, keys)
        assert cas._read(observer, cas._EXPERIMENT, keys)["state"] == "EVALUATED"
        assert cas._read(observer, cas._UNIT, keys)["unit_state"] == "EVALUATED"
        assert read_native_buy_unit_evidence(observer, unit) == sealed_evidence
        assert observer.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
        _assert_retained_routines(protected, parents._protected_routines(observer))
    assert o08._read_committed(admin, locator) == retained_policy
