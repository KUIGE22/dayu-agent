"""由同一实际 ADMISSION/FILL 链推进应用入队、SYSTEM 确认和原 O15 结算。"""

from datetime import datetime, timedelta
from json import loads
from time import sleep
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import OperationalError
from psycopg.errors import NotNullViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_terminal_readback import read_completed_settlement_job
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_admission_deployment_pin as deployment
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration

_DUE_LEAD = timedelta(seconds=30)
_DEADLINE_SPAN = timedelta(minutes=2)
_SETTLEMENT_WORKER = "synthetic-native-fill-settlement"
_ADAPTATION = admission._PLAN / "staged-o15-buy-t1-fill-proposal.sql"
_ADAPTATION_SHA = "e73986c494e462092a23bda075d203b97962a2fb94ae7d0e1f66a3fcd0f298a9"
_READ_ORIGINAL = text("""
    SELECT pg_catalog.pg_get_functiondef(p.oid) FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='dayu_platform' AND p.proname IN (
        '_normal_settlement_economic_v1_internal','_normal_settlement_effect_v1_internal',
        '_normal_settlement_append_event_v2_internal','_post_ledger_transaction_v1_internal',
        '_append_shadow_projection_receipt_v1_internal')
    ORDER BY p.proname
""")
_LAST_EFFECT = """
    last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
    last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,
    last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256
"""
_OBLIGATION = text(f"""
    SELECT o.*
    FROM {fill._RETAINED} retained
    JOIN dayu_platform.shadow_settlement_obligations o
      ON (o.tenant_id,o.lot_id,o.lot_projection_receipt_id,o.lot_projection_receipt_sha256)
       = (retained.tenant_id,(retained.lot_observation).lot_id,(retained.lot_observation).projection_receipt_id,
          (retained.lot_observation).projection_receipt_sha256)
    WHERE (retained.tenant_id,retained.request_id)=(:tenant,:request)
      AND (o.created_effect_bundle_id,o.created_effect_bundle_version,o.created_effect_bundle_sha256)
        = (((retained.result).effects[1]).effect_id,((retained.result).effects[1]).effect_version,
           ((retained.result).effects[1]).effect_sha256)
""")
_CHAIN = text("""
    SELECT o.enqueue_state,o.economic_state,o.continuation_job_run_id,
           (SELECT array_agg(e.event_kind ORDER BY e.event_ordinal)
            FROM dayu_platform.shadow_settlement_obligation_events e
            WHERE (e.tenant_id,e.obligation_id)=(o.tenant_id,o.obligation_id)),
           (SELECT array_agg(e.effect_kind ORDER BY e.economic_commit_ordinal)
            FROM dayu_platform.execution_effect_bundles e
            WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version)=(o.tenant_id,o.portfolio_id,o.portfolio_version)),
           (SELECT count(*) FROM dayu_platform.settlement_job_request_receipts r
            WHERE (r.tenant_id,r.job_run_id,r.request_identity_sha256)
                =(o.tenant_id,o.continuation_job_run_id,o.continuation_request_identity_sha256))
    FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id)=(:tenant_id,:obligation_id)
""")
_CHECKPOINT = text("""
    SELECT q.state,q.proposal_id,q.proposal_version,q.proposal_sha256,q.proposal_line_ordinal,q.proposal_line_sha256
    FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.portfolio_id,q.unit_id) = (:tenant_id,:portfolio_id,:unit_id)
""")


def _install(admin: Engine) -> None:
    """在隔离库安装现有 FILL、确认、领取和分派，并补原 O15 使用的列权限。失败向上传递。"""
    fill._install(admin)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            GRANT UPDATE (enqueue_state,continuation_job_run_id,job_request_receipt_id,job_request_receipt_version,
                job_request_receipt_sha256,continuation_sha256,economic_state,closed_at,{_LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{_LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)


def _clock(admin: Engine) -> datetime:
    """返回隔离库实际时钟。非带时区时间视为测试错误。"""
    with admin.connect() as conn:
        value = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(value, datetime) and value.tzinfo is not None
    return value


def _seed_source(conn: Connection, proposal: Row, captures: dict[str, JsonValue | bytes]) -> None:
    """发布前补合成单位政策和真实结算窗口。来源失配时传播异常。"""
    seed_buy_fill_unit_policy(conn, proposal, captures)
    document = captures["document"]
    assert isinstance(document, dict)
    document["settlement"] = {"deadline_after_open_us": _DEADLINE_SPAN // timedelta(microseconds=1)}
    o15._insert(
        conn,
        "job_definitions",
        {
            "id": uuid4(),
            "tenant_id": proposal["tenant_id"],
            **o15._JOB,
            "status": "active",
        },
    )
    head, _ = o15.seed_settlement_knowledge_genesis(conn, proposal)
    o15._insert(conn, "settlement_knowledge_heads", head)


def _install_adaptation(conn: Connection) -> None:
    """以固定字节安装范围受限的计划变更。安装失败时传播数据库异常。"""
    original = tuple(conn.execute(_READ_ORIGINAL).scalars())
    assert len(original) == 5
    conn.exec_driver_sql(codec._pinned(_ADAPTATION, _ADAPTATION_SHA).decode(), execution_options=archive._NO_PARAMETERS)
    assert tuple(conn.execute(_READ_ORIGINAL).scalars()) == original


def test_actual_buy_fill_continues_to_original_o15_after_due(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """使用同一 FILL 的原 Q21/LOT 键验证入队、确认、到期领取和终态读回。错误向上传递。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    monkeypatch.setattr(config, "_BODY", deployment._BODY_SHA)
    due = _clock(admin) + _DUE_LEAD
    claim, _, _ = locked._issued_locked_capture(admin, app, next_open=due, source_callback=_seed_source)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(admission._CALL, claim).scalar_one()["replayed"] is False
    with app.begin() as conn:
        v6._tenant(conn, claim)
        fill_result = conn.execute(fill._CALL, claim).scalar_one()
        assert fill_result["replayed"] is False and len(fill_result["transactions"]) == 3

    with admin.begin() as conn:
        v6._tenant(conn, claim)
        pending: Row = dict(conn.execute(_OBLIGATION, claim).mappings().one())
        o15._assert_order_at_cas(conn)
    tenant, obligation = pending["tenant_id"], pending["obligation_id"]
    identity = pending["continuation_request_identity_sha256"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    assert (pending["enqueue_state"], pending["economic_state"], pending["continuation_generation"]) == (
        "PENDING",
        "PENDING_T1",
        0,
    )
    assert pending["original_available_at"] == due and pending["deadline_at"] == due + _DEADLINE_SPAN

    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_SETTLEMENT_WORKER).to_scope()
    sessions = create_platform_session_factory(app)
    generic = PostgresJobStore(sessions)
    qualified = PostgresJobStore(sessions, settlement_only=True)
    queued = enqueue_settlement_job(generic, scope, obligation, identity)
    assert queued.original_available_at == due and queued.deadline_at == due + _DEADLINE_SPAN
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        v6._tenant(conn, claim)
        confirmed = conn.execute(confirmation._CONFIRM, pending).mappings().one()
        assert confirmed["job_run_id"] == queued.job_id and confirmed["request_identity_sha256"] == identity
    assert enqueue_settlement_job(generic, scope, obligation, identity) == queued
    assert _clock(admin) < due
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    while (remaining := (due - _clock(admin)).total_seconds()) > 0:
        sleep(min(remaining, 1))

    assert generic.claim(scope, _SETTLEMENT_WORKER) is None
    settled_claim = qualified.claim(scope, _SETTLEMENT_WORKER)
    assert settled_claim is not None and settled_claim.job_id == queued.job_id
    assert settled_claim.payload == queued.payload
    with admin.begin() as conn:
        before = o15._snapshot(conn, pending)
        assert conn.execute(_CHECKPOINT, pending).one() == ("FILLED_SETTLEMENT_PENDING", None, None, None, None, None)
    with pytest.raises(DBAPIError) as failure:
        execute_claimed_settlement(qualified, scope, settled_claim)
    cause = failure.value.orig
    assert isinstance(cause, NotNullViolation)
    assert (cause.diag.table_name, cause.diag.column_name) == ("execution_effect_bundles", "proposal_id")
    assert "_normal_settlement_effect_v1_internal" in (cause.diag.context or "")
    with admin.begin() as conn:
        assert o15._snapshot(conn, pending) == before
        _install_adaptation(conn)

    commit = app.dialect.do_commit
    backends: list[int] = []
    committed: dict[str, tuple[str, ...]] | None = None

    def lose_economic_ack(connection: PoolProxiedConnection) -> None:
        """提交原 O15 后独立读取持久经济状态，并关闭首个应用驱动连接以模拟确认丢失。"""
        nonlocal committed
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backends.append(driver.info.backend_pid)
        commit(connection)
        if len(backends) == 1:
            with admin.begin() as observer:
                assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != backends[0]
                assert (
                    observer.execute(
                        text("""
                    SELECT state FROM dayu_platform.job_runs WHERE tenant_id=:tenant_id AND id=:job_id
                """),
                        {"tenant_id": tenant, "job_id": queued.job_id},
                    ).scalar_one()
                    == "leased"
                )
                o15._assert_committed_settlement(observer, pending)
                committed = o15._snapshot(observer, pending)
            driver.close()
            raise OperationalError("synthetic economic COMMIT acknowledgement loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", lose_economic_ack)
        receipt = execute_claimed_settlement(qualified, scope, settled_claim)
    assert len(backends) == 3 and backends[0] != backends[1]
    assert committed is not None
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result is not None
    assert (
        read_completed_settlement_job(
            qualified,
            scope,
            job_id=queued.job_id,
            attempt_id=settled_claim.attempt_id,
            fence=settled_claim.lease.fence,
            result=receipt.result,
        )
        == receipt
    )
    with admin.begin() as conn:
        assert o15._snapshot(conn, pending) == committed
        o15._assert_committed_settlement(conn, pending)
        assert conn.execute(_CHECKPOINT, pending).one() == ("SETTLED", None, None, None, None, None)
        assert conn.execute(_CHAIN, pending).one() == (
            "CONFIRMED",
            "SETTLED",
            queued.job_id,
            ["CREATED", "ENQUEUE_CONFIRMED", "DUE", "SETTLED"],
            ["ADMISSION", "FILL", "SETTLEMENT"],
            1,
        )
        retained = read_shadow_settlement(conn, tenant, obligation)
        assert (retained.arm_code, retained.economic_ordinal, retained.knowledge_ordinal) == ("Q0", 4, 4)
        assert due <= retained.settled_at < due + _DEADLINE_SPAN
        result: JsonValue = loads(receipt.result.canonical_bytes)
        assert isinstance(result, dict)
        assert result["economic_commit_sha256"] == retained.economic_commit_sha256
        assert result["ledger_transaction_id"] == str(retained.ledger_transaction_id)


def test_adapted_o15_preserves_existing_nonnull_checkpoint_source(normal_settlement_pg: Engine) -> None:
    """安装候选后以旧形状的完整历史首次结算并重放。错误向上传递。"""
    engine = normal_settlement_pg
    obligation = o15._seed_obligation(engine, full_history=True)
    with engine.begin() as conn:
        o15._assert_order_at_cas(conn)
        _install_adaptation(conn)
        checkpoint = conn.execute(_CHECKPOINT, obligation).one()
        assert checkpoint[0] == "FILLED_SETTLEMENT_PENDING" and all(value is not None for value in checkpoint[1:])
        first = o15._settle(conn, obligation)
    with engine.begin() as conn:
        o15._assert_committed_settlement(conn, obligation)
        committed = o15._snapshot(conn, obligation)
        assert conn.execute(_CHECKPOINT, obligation).one() == ("SETTLED", *checkpoint[1:])
        assert o15._settle(conn, obligation) == first
        assert o15._snapshot(conn, obligation) == committed
