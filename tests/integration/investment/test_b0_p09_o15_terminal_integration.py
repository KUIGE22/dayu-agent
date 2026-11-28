"""通过真实应用结算领取验收新 O15 时钟、旧终态恢复和原独立账本。"""

from datetime import datetime, timedelta
from json import loads
from time import sleep
from uuid import UUID

import pytest
from psycopg import Connection as PsycopgConnection, OperationalError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobClaim
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as legacy_seal
from tests.integration.investment import test_b0_human_brief_outcome_items as outcome_items
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o15_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_postgres_candidate_promotion_auth import Grant
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = runtime._Row
_SOURCE = p09._SOURCE / "p09-o15-terminal-clock.sql"
_PIN = "56ea80b2f8e8d60e6e6563e79b00cf8cde5ca3fac66f3a7f578d471b2dcb965d"
_TERMINAL = text("""
    SELECT e.event_ordinal,e.business_effective_at,e.created_at,e.event_sha256,k.knowledge_commit_sha256,
        dayu_platform._read_o15_p09_terminal_clock_v2(e,k) AS authenticated
    FROM dayu_platform.shadow_settlement_obligation_events e
    JOIN dayu_platform.settlement_knowledge_commits k USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,knowledge_commit_ordinal)
    WHERE (e.tenant_id,e.obligation_id,e.event_kind)=(:tenant_id,:obligation_id,'SETTLED')
""")


def install_terminal_clock_fixture(conn: Connection) -> None:
    """装入经固定摘要校验的终态时钟候选。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _claim(admin: Engine, app: Engine, unit: _Row, keys: _Row) -> tuple[PostgresJobStore, Principal, JobClaim]:
    """通过原入队、确认和领取入口取得稳定的应用结算租约。"""
    tenant, obligation, identity = (unit[key] for key in ("tenant_id", "obligation_id", "continuation_request_identity_sha256"))
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    principal = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER)
    scope = principal.to_scope()
    sessions = create_platform_session_factory(app)
    queued = enqueue_settlement_job(PostgresJobStore(sessions), scope, obligation, identity)
    with confirmation.staged_system_engine(admin) as owner, owner.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
    due = queued.original_available_at
    assert isinstance(due, datetime)
    while (remaining := (due - settlement._clock(admin)).total_seconds()) > 0:
        sleep(min(remaining, 1))
    store = PostgresJobStore(sessions, settlement_only=True)
    claim = store.claim(scope, settlement._SETTLEMENT_WORKER)
    assert claim is not None and claim.job_id == queued.job_id
    return store, principal, claim


def _terminal(admin: Engine, unit: _Row) -> _Row:
    """用独立只读事务核对 Q75/Q78 和生产来源。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, {**unit, "tenant": unit["tenant_id"]})
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        return dict(conn.execute(_TERMINAL, unit).mappings().one())


def test_p09_fresh_terminal_uses_original_ledger_and_recovers_app_commit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同库保留并重放旧终态，再走原应用 Job 路径验证新时钟与失回执恢复。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=15))
    legacy, legacy_keys = execution._fill_buy(admin, app, monkeypatch)
    execution._settle_buy(admin, app, legacy, legacy_keys)
    with admin.begin() as conn:
        legacy_result = runtime._settle(conn, legacy)
        original_funcs = tuple(conn.execute(settlement._READ_ORIGINAL).scalars())
        original_rows = runtime._snapshot(conn, legacy)
        install_terminal_clock_fixture(conn)
        assert tuple(conn.execute(settlement._READ_ORIGINAL).scalars()) == original_funcs
    with admin.begin() as conn:
        assert runtime._settle(conn, legacy) == legacy_result
        assert runtime._snapshot(conn, legacy) == original_rows
    legacy_event = _terminal(admin, legacy)
    old_business, old_recorded = legacy_event["business_effective_at"], legacy_event["created_at"]
    assert isinstance(old_business, datetime) and isinstance(old_recorded, datetime)
    assert old_business == legacy["original_available_at"] and old_recorded > old_business
    assert legacy_event["authenticated"] is False

    original_grant = v6._add_grant

    def second_tenant_grant(conn: Connection, tenant: UUID, user: UUID, purpose: str, base: int) -> Grant:
        """给第二个合成租户分配独立的固定测试权限主键。"""
        return original_grant(conn, tenant, user, purpose, base + 20000)

    with monkeypatch.context() as fixture:
        fixture.setattr(v6, "_add_grant", second_tenant_grant)
        fresh, keys = execution._fill_buy(admin, app, monkeypatch)
    store, principal, claim = _claim(admin, app, fresh, keys)
    actual_commit = app.dialect.do_commit
    backends: list[int] = []
    committed: dict[str, tuple[str, ...]] | None = None

    def lose_first_ack(connection: PoolProxiedConnection) -> None:
        """完成首个实际结算提交后断开响应，并用独立连接确认持久行。"""
        nonlocal committed
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backends.append(driver.info.backend_pid)
        actual_commit(connection)
        if len(backends) == 1:
            with admin.begin() as conn:
                runtime._assert_committed_settlement(conn, fresh)
                committed = runtime._snapshot(conn, fresh)
            driver.close()
            raise OperationalError("synthetic P09 O15 COMMIT acknowledgement loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", lose_first_ack)
        receipt = execute_claimed_settlement(store, principal.to_scope(), claim)
    assert len(backends) == 3 and backends[0] != backends[1]
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED
    assert receipt.result is not None
    event = _terminal(admin, fresh)
    assert event["authenticated"] is True
    assert event["created_at"] == event["business_effective_at"]
    assert isinstance(available := fresh["original_available_at"], datetime)
    assert isinstance(recorded := event["created_at"], datetime) and recorded > available
    tenant, obligation = fresh["tenant_id"], fresh["obligation_id"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID)
    with admin.begin() as conn:
        assert runtime._snapshot(conn, fresh) == committed
        assert runtime._settle(conn, legacy) == legacy_result
        assert runtime._snapshot(conn, legacy) == original_rows
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        readback = read_shadow_settlement(conn, tenant, obligation)
        assert readback.settled_at == recorded and readback.settlement_event_sha256 == event["event_sha256"]
        assert readback.knowledge_commit_sha256 == event["knowledge_commit_sha256"]



def test_p09_seals_fresh_terminal_and_reads_recovery_metric(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用真实 BUY 到新终态及原 O33 的封存结果验收 P09 恢复证据。"""
    admin, app = shadow_v6_candidate_pg
    keys, common = eligible.publish_eligible_outcomes(
        admin, app, monkeypatch, prepare_brief_policy=policy.prepare_brief_policy_fixture,
        before_settlement=install_terminal_clock_fixture,
    )
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(codec._pinned(outcome_items._SQL, outcome_items._PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)
        legacy_seal.install_human_brief_input_seal_fixture(conn)
        p09.install_p09_brief_input_fixture(conn)
        metrics.install_p09_brief_recovery_metrics_fixture(conn)
        incident.seed_brief_incident_genesis_fixture(conn, keys)
        event = dict(conn.execute(text("""
            SELECT e.* FROM dayu_platform.shadow_settlement_obligation_events e
            WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.event_kind)
                =(:tenant_id,:experiment_id,:experiment_version,'SETTLED')
        """), keys).mappings().one())
    assert _terminal(admin, event)["authenticated"] is True
    p09._approve_capacity(admin, keys)
    with confirmation.staged_system_engine(admin) as owner:
        rr_owner = owner.execution_options(isolation_level="REPEATABLE READ")
        with rr_owner.begin() as conn:
            v6._tenant(conn, keys)
            sealed = dict(conn.execute(p09._SEAL, keys).mappings().one())
            assert sealed["brief_input_version"] == 2 and sealed["open_continuation_item_count"] == 0
        with rr_owner.begin() as conn:
            v6._tenant(conn, keys)
            assert dict(conn.execute(p09._SEAL, keys).mappings().one()) == sealed
    stable = admin.execution_options(isolation_level="REPEATABLE READ")
    with stable.begin() as conn:
        v6._tenant(conn, keys)
        p09._verify_staged_hashes(conn, sealed)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        result = metrics._read(conn, sealed)
    assert (result["expected_count"], result["matured_count"]) == (1, 1)
    raw = result["evidence_bytes"]
    assert isinstance(raw, bytes)
    decoded: JsonValue = loads(raw)
    assert isinstance(decoded, dict) and decoded["complete_obligation_count"] == 1
    assert isinstance(members := decoded["members"], list)
    member, = members
    assert isinstance(member, dict)
    assert (member["latest_state"], member["first_terminal_state"], member["first_terminal_event_sha256"]) == (
        "SETTLED", "SETTLED", event["event_sha256"],
    )
    assert isinstance(available := event["original_available_at"], datetime)
    assert isinstance(finished := event["business_effective_at"], datetime)
    assert isinstance(deadline := event["deadline_at"], datetime)
    assert isinstance(policy_data := decoded["policy"], dict) and isinstance(limits := policy_data["limits"], dict)
    slo = limits["recovery_slo_us"]
    assert isinstance(slo, int)
    succeeded = int((finished - available) // timedelta(microseconds=1) <= slo and finished < deadline)
    assert result["successful_count"] == succeeded and result["success_rate_ppm"] == succeeded * 1000000
    assert sealed["outcome_snapshot_sha256"] == common["outcome_snapshot_sha256"]
