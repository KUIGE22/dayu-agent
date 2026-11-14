"""原生待结算 BUY 同经济截面生成只读回放可复验的 Q76。"""

from datetime import timedelta
from functools import partial
from json import loads
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_brief_settlement_knowledge_cut as knowledge
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_human_brief_policy as brief_policy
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
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/brief-pending-checkpoint-observation.sql"
_PIN = "85752ca8fd198008311f0f42661f28ddbb05b0a4468de3109ad8f0eab5d6a485"
_ITEM_SOURCE = _SQL.with_name("human-brief-pending-items.sql")
_ITEM_PIN = "d1ea7479adbed90bbbbcd7f92dab2ae43d3eafd196aba319d324633b903682f3"
_ITEMS = text("""
    SELECT i.* FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.settlement_knowledge_commits k
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    CROSS JOIN LATERAL dayu_platform._read_brief_pending_items_v1(s,k) i
    WHERE s.tenant_id=:tenant_id AND s.outcome_snapshot_id=:outcome_snapshot_id AND k.knowledge_commit_ordinal=:ordinal
""")
_OBSERVE = text("""
    SELECT o.* FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.settlement_knowledge_commits k
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    CROSS JOIN LATERAL dayu_platform._observe_brief_pending_checkpoint_v1(s,k,:obligation_id) o
    WHERE s.tenant_id=:tenant_id AND s.outcome_snapshot_id=:outcome_snapshot_id AND k.knowledge_commit_ordinal=:ordinal
""")
_PRIVATE = text("""
    SELECT dayu_platform._observe_brief_pending_checkpoint_v1(
        NULL::dayu_platform.common_outcome_snapshots,NULL::dayu_platform.settlement_knowledge_commits,NULL::uuid)
""")


def install_brief_pending_observation_fixture(conn: Connection) -> None:
    """安装固定字节的 Q76 待结算观察入口，SQL 或摘要失配时报错。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def install_brief_pending_items_fixture(conn: Connection) -> None:
    """安装固定字节的开放续办来源，SQL 或摘要失配时报错。"""
    conn.exec_driver_sql(codec._pinned(_ITEM_SOURCE, _ITEM_PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _pending_item(conn: Connection, keys: Row) -> Row:
    """在独立事务返回一个原生 OPEN_CONTINUATION 来源，不写 Q72。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = dict(conn.execute(_ITEMS, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return result


def _observe(conn: Connection, keys: Row) -> Row:
    """在当前事务以内部角色捕获或读取历史 Q76，数据库错误向上传递。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    observed = dict(conn.execute(_OBSERVE, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return observed


def test_o42_observes_confirmed_pending_checkpoint_before_original_o15_and_replays_history(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同 XID 捕获 Q85/Q76，原 O15 后复核旧状态、隔离权限和不可变更新。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=35))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    with admin.begin() as conn:
        knowledge.install_brief_settlement_cut_fixture(conn)
        install_brief_pending_observation_fixture(conn)
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        peer._peer_opening(conn, unit, execution._durable_mark(conn, claim))
    tenant, obligation, request = unit["tenant_id"], unit["obligation_id"], unit["continuation_request_identity_sha256"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(request, str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    queued = enqueue_settlement_job(PostgresJobStore(create_platform_session_factory(app)), scope, obligation, request)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
    resolution = execution._prepare_sent_cost(admin, app, unit)

    with admin.begin() as conn:
        v6._tenant(conn, unit | {"tenant": unit["tenant_id"]})
        confidence.install_outcome_confidence_fixture(conn)
        persisted_bytes = conn.execute(brief_policy._POLICY, unit).mappings().one()["policy_bytes"]
        economic_policy: JsonValue = loads(persisted_bytes)
        assert isinstance(economic_policy, dict)
        confidence.prepare_confidence_policy_fixture(conn, unit)
        staged_policy = brief_policy.prepare_brief_policy_fixture(conn, unit)
        staged_bytes = staged_policy["policy_bytes"]
        assert isinstance(staged_bytes, bytes)
        canonical_document: JsonValue = loads(staged_bytes)
        assert isinstance(canonical_document, dict)
        fee_fields = ("fee_method", "buy_fees", "sell_fees", "slippage_ppm", "currency_unit",
                      "unit_policy_manifest", "unit_policy_count", "unit_policy_manifest_root_sha256",
                      "fee_tax_slippage_sha256")
        canonical_document.update({name: economic_policy[name] for name in fee_fields})
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire
            WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
        """), {**staged_policy, "wire": codec._canonical(canonical_document)}).rowcount == 1
        install_brief_pending_items_fixture(conn)
        boundary, stamp, _ = ingress.make_draft_in_transaction(
            conn, unit, cost_at_cut=partial(held._seal_cost, resolution), forward_count=0,
        )
    keys = {**boundary, "tenant": tenant, "obligation_id": obligation, "ordinal": 2}
    v6._assert_rejected(
        app, _PRIVATE, keys, "42501", "permission denied for function _observe_brief_pending_checkpoint_v1",
    )
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        cuts = ingress.owner_cut_rows(conn, keys)
        assert cuts[0]["economic_commit_ordinal"] == 3
        with pytest.raises(DBAPIError) as predecessor, conn.begin_nested():
            _observe(conn, {**keys, "ordinal": 1})
        coverage._assert_error(predecessor.value, ("40001", "BRIEF_PENDING_CHECKPOINT_RETRY"))
        retained = _observe(conn, keys)
        assert (retained["observed_checkpoint_state"], retained["observed_failure_code"]) == ("FILLED_SETTLEMENT_PENDING", None)
        assert (retained["observed_at"], retained["created_at"]) == (stamp, cuts[0]["cut_observed_at"])
        assert _observe(conn, keys) == retained
        with pytest.raises(DBAPIError) as unavailable, conn.begin_nested():
            _pending_item(conn, keys)
        coverage._assert_error(unavailable.value, ("55000", "BRIEF_PENDING_ITEM_REQUIRES_COMMITTED_OBSERVATION"))

    with rr.begin() as conn:
        v6._tenant(conn, keys)
        pending = _pending_item(conn, keys)
        assert (pending["source_kind"], pending["continuation_subtype"], pending["oc_economic_state"],
                pending["oc_event_kind"], pending["oc_obligation_id"], pending["oc_job_run_id"]) == (
            "OPEN_CONTINUATION", "PENDING_T1_OBLIGATION", "PENDING_T1", "ENQUEUE_CONFIRMED", obligation, queued.job_id,
        )
        assert (pending["oc_knowledge_commit_ordinal"], pending["oc_checkpoint_observation_receipt_sha256"],
                pending["oc_observed_as_of_at"]) == (2, retained["observation_receipt_sha256"], stamp)
        assert (pending["oc_age_us"], pending["oc_recovery_slo_us"], pending["oc_overdue"]) == (0, 0, False)
        assert pending["source_sha256"] and pending["brief_input_id"] is None and pending["input_item_sha256"] is None

    execution._settle_buy(admin, app, unit, claim)
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        current = conn.execute(text("""
            SELECT state FROM dayu_platform.unit_arm_continuation_checkpoints
            WHERE tenant_id=:tenant_id AND checkpoint_id=:checkpoint_id
        """), retained).scalar_one()
        assert current == "SETTLED"
        assert _pending_item(conn, keys) == pending
        assert _observe(conn, keys) == retained
        with pytest.raises(DBAPIError) as old_unobserved, conn.begin_nested():
            _observe(conn, {**keys, "ordinal": 1})
        coverage._assert_error(old_unobserved.value, ("55000", "BRIEF_PENDING_CHECKPOINT_HISTORICAL_RECEIPT_UNAVAILABLE"))
        with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
            conn.execute(text("""
                DELETE FROM dayu_platform.unit_arm_checkpoint_observation_receipts
                WHERE tenant_id=:tenant_id AND observation_receipt_id=:observation_receipt_id
            """), retained)
        coverage._assert_error(immutable.value, ("55000", "SHADOW_REQUEST_IMMUTABLE"))
        assert _observe(conn, keys) == retained
