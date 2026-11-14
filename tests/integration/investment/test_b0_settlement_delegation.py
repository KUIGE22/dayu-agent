"""以公开 BUY、真实 Job/Q77 和原 O15 验证结算委托。"""

from datetime import datetime, timedelta
from pathlib import Path
from time import sleep
from uuid import UUID

import pytest
from psycopg import Connection as PsycopgConnection, OperationalError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import AttemptReceiptOutcome
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_recovery import read_settled_job_outcome
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_cut as native_cut
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_o15_replay_runtime as original_o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_o15_terminal_integration as p09
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_settlement_job_recovery as recovery
from tests.integration.investment import test_b0_shadow_buy_checkpoint_progression as guard
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.settled_observation_fixture import (
    install_settled_observation_fixture,
    observe_settled_checkpoint,
)
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql"
_PIN = "51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4"
_FIRST_CLOSE_SQL = _SQL.with_name("staged-o15-p2a-first-close.sql")
_FIRST_CLOSE_PIN = "b879f1d7293d8691ffdbecd5b3efef8cd0c65e8199bb61aa01d181971f59d897"
_DEFERRED_SQL = _SQL.with_name("staged-p2a-q0-buy-gen0-settlement-evidence.sql")
_DEFERRED_PIN = "3f7495aa7c7e34f8a1994de3139a2153c9f9ebb73086d1db85f9537a0ff4b7c6"
_DEFERRED_ERROR = "SHADOW_P2A_Q0_BUY_GEN0_SETTLEMENT_EVIDENCE_INVALID"
_GUARD_ENABLED = text("""
    SELECT t.tgenabled FROM pg_catalog.pg_trigger t
    WHERE t.tgrelid='dayu_platform.unit_arm_continuation_checkpoints'::regclass
      AND t.tgname='fixture_delegation_q48_storage_guard'
""")
_CLOCKS = text("""
    SELECT o.economic_state,o.closed_at,e.event_kind,e.created_at
    FROM dayu_platform.shadow_settlement_obligations o
    JOIN dayu_platform.shadow_settlement_obligation_events e USING (tenant_id,obligation_id)
    WHERE (o.tenant_id,o.obligation_id)=(:tenant_id,:obligation_id) AND e.event_kind='SETTLED'
""")
_CALL = text("""
    SELECT d.* FROM dayu_platform.delegate_settlement_continuation_v1(
        :tenant_id,:obligation_id,CAST(:continuation_request_identity_sha256 AS char(64))) d
""")
_CHECKPOINT = text("""
    SELECT * FROM dayu_platform.unit_arm_continuation_checkpoints
    WHERE (tenant_id,unit_id,arm_code,execution_window_id)=(:tenant_id,:unit_id,:arm_code,:execution_window_id)
""")
_SOURCES = text("""
    SELECT
        (SELECT count(*) FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.shadow_ledger_transactions WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.shadow_projection_receipts WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.settlement_knowledge_commits WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.shadow_settlement_obligation_events WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_shadow_execution.settlement_delegation_receipts_v1 WHERE tenant_id=:tenant_id)
""")
_INVALID = "SETTLEMENT_DELEGATION_SOURCE_INVALID"
_ACK = "synthetic native delegation COMMIT acknowledgement loss"


def install_settlement_delegation_fixture(conn: Connection) -> None:
    """安装固定摘要的委托候选，错误向上传递。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _install_storage_guard(conn: Connection) -> None:
    """挂载固定 P2a 物理守卫并确认每次更新均执行。"""
    source = archive._archived_sql(guard._ARCHIVED_STORAGE_GUARD, guard._ARCHIVED_STORAGE_GUARD_SHA)
    conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        CREATE TRIGGER fixture_delegation_q48_storage_guard BEFORE UPDATE
        ON dayu_platform.unit_arm_continuation_checkpoints FOR EACH ROW
        EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1();
        ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints
        ENABLE ALWAYS TRIGGER fixture_delegation_q48_storage_guard;
    """)
    assert conn.execute(_GUARD_ENABLED).scalar_one() == "A"


def install_settlement_first_close_fixture(conn: Connection) -> None:
    """安装固定摘要的 P2a 时钟适配，要求已挂载守卫和原结算读写入口。"""
    conn.exec_driver_sql(
        codec._pinned(_FIRST_CLOSE_SQL, _FIRST_CLOSE_PIN).decode(), execution_options=archive._NO_PARAMETERS,
    )


@pytest.mark.parametrize(("deferred", "p09_clock"), (
    pytest.param(False, False, id="first-close"),
    pytest.param(True, False, id="deferred"),
    pytest.param(True, True, id="deferred-p09"),
))
def test_o28_delegates_only_exact_queued_q77_and_replays_after_original_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    deferred: bool, p09_clock: bool,
) -> None:
    """校验原归属、唯一 Q48 更新、弃失 ACK 及独立原 O15 推进。

    Args:
        shadow_v6_candidate_pg: 隔离 PostgreSQL 的管理和受限应用引擎。
        monkeypatch: 注入合成截止窗口及实际提交后的客户端 ACK 丢失。
        deferred: 连同冻结物理守卫启用 Q0 两边的延迟证据补充。
        p09_clock: 共装 P09 并验证真实经济提交丢失 ACK 后的终态回读。
    Returns:
        无。
    Raises:
        AssertionError: 提交来源、回执、时钟或回滚状态偏离预期。
        DBAPIError: 非预期 PostgreSQL 拒绝。
    """
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    recovery.install_staged_o15_recovery_fixture(admin)
    if p09_clock:
        with admin.begin() as conn:
            p09.install_terminal_clock_fixture(conn)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=36))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    keys = {**unit, "tenant": unit["tenant_id"]}
    tenant, obligation, identity = unit["tenant_id"], unit["obligation_id"], unit["continuation_request_identity_sha256"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    jobs = PostgresJobStore(create_platform_session_factory(app))
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        install_settlement_delegation_fixture(conn)
        _install_storage_guard(conn)
        if deferred:
            install_settlement_first_close_fixture(conn)
            conn.exec_driver_sql(
                codec._pinned(_DEFERRED_SQL, _DEFERRED_PIN).decode(), execution_options=archive._NO_PARAMETERS,
            )
        before = dict(conn.execute(_CHECKPOINT, keys).mappings().one())
        assert before["state"] == "FILLED_SETTLEMENT_PENDING" and before["closed_at"] is None
    v6._assert_rejected(app, _CALL, keys, "42501", "permission denied for function delegate_settlement_continuation_v1")
    with confirmation.staged_system_engine(admin) as executor:
        queued = enqueue_settlement_job(jobs, scope, obligation, identity)
        with pytest.raises(DBAPIError) as unconfirmed, executor.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_CALL, keys).one()
        coverage._assert_error(unconfirmed.value, ("23514", _INVALID))

        with executor.begin() as conn:
            v6._tenant(conn, claim)
            q77 = dict(conn.execute(confirmation._CONFIRM, unit).mappings().one())
            assert q77["job_run_id"] == queued.job_id
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            original_counts = tuple(conn.execute(_SOURCES, keys).one())
            assert original_counts[-1] == 0

        with pytest.raises(DBAPIError) as wrong_request, executor.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_CALL, {**keys, "continuation_request_identity_sha256": "0" * 64}).one()
        coverage._assert_error(wrong_request.value, ("23514", _INVALID))

        if deferred:
            with admin.begin() as conn:
                assert conn.execute(text("""
                    SELECT t.tgdeferrable,t.tginitdeferred,t.tgenabled,t.tgtype,t.tgqual IS NOT NULL,
                           p.prosecdef,pg_catalog.pg_get_userbyid(p.proowner),
                           pg_catalog.has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
                    FROM pg_catalog.pg_trigger t
                    JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
                    WHERE t.tgrelid='dayu_platform.unit_arm_continuation_checkpoints'::regclass
                      AND t.tgname='ct_p2a_q0_buy_gen0_settlement_evidence_exact'
                """)).one() == (True, True, "O", 17, True, True, v6._OWNER, False)
            with pytest.raises(DBAPIError) as missing_witness, admin.begin() as conn:
                v6._tenant(conn, keys)
                assert conn.execute(text("""
                    WITH planned AS MATERIALIZED (
                        SELECT pg_catalog.jsonb_populate_record(p,pg_catalog.jsonb_build_object(
                            'state','SETTLEMENT_DELEGATED','row_version',p.row_version+1,
                            'closed_at',pg_catalog.clock_timestamp())) AS cp
                        FROM dayu_platform.unit_arm_continuation_checkpoints p
                        WHERE (p.tenant_id,p.checkpoint_id,p.checkpoint_version)
                            =(:tenant_id,:checkpoint_id,:checkpoint_version)
                    )
                    UPDATE dayu_platform.unit_arm_continuation_checkpoints p
                    SET state=(planned.cp).state,row_version=(planned.cp).row_version,
                        closed_at=(planned.cp).closed_at,
                        checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(planned.cp)
                    FROM planned
                    WHERE (p.tenant_id,p.checkpoint_id,p.checkpoint_version)
                        =(:tenant_id,:checkpoint_id,:checkpoint_version)
                    RETURNING p.state
                """), before).scalar_one() == "SETTLEMENT_DELEGATED"
            # 物理边合法，只有真实 COMMIT 时才拒绝缺失的委托回执。
            coverage._assert_error(missing_witness.value, ("23514", _DEFERRED_ERROR))

        delegated: Row = {}
        commit = executor.dialect.do_commit
        with executor.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """当前合成调用真实提交后模拟 ACK 丢失。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    delegated.update(writer.execute(_CALL, keys).mappings().one())
            writer.invalidate()
        old_version = before["row_version"]
        assert isinstance(old_version, int)
        assert (delegated["state"], delegated["row_version"]) == ("SETTLEMENT_DELEGATED", old_version + 1)
        confirmed_at, delegated_at, deadline = q77["created_at"], delegated["closed_at"], unit["deadline_at"]
        assert isinstance(confirmed_at, datetime) and isinstance(delegated_at, datetime) and isinstance(deadline, datetime)
        assert confirmed_at < delegated_at < deadline
        assert {field for field in before if before[field] != delegated[field]} == {
            "state", "row_version", "closed_at", "checkpoint_sha256",
        }
        with executor.begin() as witness:
            v6._tenant(witness, keys)
            assert witness.connection.driver_connection is not backend
            assert dict(witness.execute(_CALL, keys).mappings().one()) == delegated
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert tuple(conn.execute(_SOURCES, keys).one()) == (*original_counts[:-1], 1)
            assert dict(conn.execute(_CHECKPOINT, keys).mappings().one()) == delegated
            assert conn.execute(_GUARD_ENABLED).scalar_one() == "A"
            original_routines = tuple(conn.execute(settlement._READ_ORIGINAL).scalars())
            assert len(original_routines) == 5
            sources_before_o15 = original_o15._snapshot(conn, unit)
        due = unit["original_available_at"]
        assert isinstance(due, datetime)
        while (remaining := (due - settlement._clock(admin)).total_seconds()) > 0:
            sleep(min(remaining, 1))
        qualified = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
        settled_claim = qualified.claim(scope, settlement._SETTLEMENT_WORKER)
        assert settled_claim is not None and settled_claim.job_id == queued.job_id
        if deferred:
            with pytest.raises(DBAPIError) as missing_settlement, admin.begin() as conn:
                v6._tenant(conn, keys)
                # 仅在随后回滚的反例中推迟原 FK，以单独观测 P2a 的后置来源证明。
                conn.exec_driver_sql("""
                    ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints
                    ALTER CONSTRAINT fk_checkpoint_last_effect DEFERRABLE INITIALLY DEFERRED
                """)
                assert conn.execute(text("""
                    WITH planned AS MATERIALIZED (
                        SELECT pg_catalog.jsonb_populate_record(p,pg_catalog.jsonb_build_object(
                            'state','SETTLED','row_version',p.row_version+1,'last_effect_kind','SETTLEMENT')) AS cp
                        FROM dayu_platform.unit_arm_continuation_checkpoints p
                        WHERE (p.tenant_id,p.checkpoint_id,p.checkpoint_version)
                            =(:tenant_id,:checkpoint_id,:checkpoint_version)
                    )
                    UPDATE dayu_platform.unit_arm_continuation_checkpoints p
                    SET state=(planned.cp).state,row_version=(planned.cp).row_version,
                        last_effect_kind=(planned.cp).last_effect_kind,
                        checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(planned.cp)
                    FROM planned
                    WHERE (p.tenant_id,p.checkpoint_id,p.checkpoint_version)
                        =(:tenant_id,:checkpoint_id,:checkpoint_version)
                    RETURNING p.state
                """), delegated).scalar_one() == "SETTLED"
                conn.exec_driver_sql("SET CONSTRAINTS dayu_platform.ct_p2a_q0_buy_gen0_settlement_evidence_exact IMMEDIATE")
            coverage._assert_error(missing_settlement.value, ("23514", _DEFERRED_ERROR))
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                assert original_o15._snapshot(conn, unit) == sources_before_o15
                assert dict(conn.execute(_CHECKPOINT, keys).mappings().one()) == delegated
        else:
            with pytest.raises(DBAPIError) as original_conflict:
                execute_claimed_settlement(qualified, scope, settled_claim)
            coverage._assert_error(original_conflict.value, ("23514", "QUANT_STORAGE_PROFILE_VIOLATION"))
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                assert original_o15._snapshot(conn, unit) == sources_before_o15
                assert dict(conn.execute(_CHECKPOINT, keys).mappings().one()) == delegated
                install_settlement_first_close_fixture(conn)
        backends: list[int] = []
        committed: dict[str, tuple[str, ...]] | None = None
        commit_settlement = app.dialect.do_commit

        def lose_settlement_ack(connection: PoolProxiedConnection) -> None:
            """确认实际提交已在独立连接可见后，模拟应用连接丢失结算 ACK。"""
            nonlocal committed
            driver = connection.driver_connection
            assert isinstance(driver, PsycopgConnection)
            backends.append(driver.info.backend_pid)
            commit_settlement(connection)
            if len(backends) == 1:
                with admin.begin() as reader:
                    original_o15._assert_committed_settlement(reader, unit)
                    committed = original_o15._snapshot(reader, unit)
                driver.close()
                raise OperationalError("synthetic delegated P09 O15 COMMIT acknowledgement loss")

        with monkeypatch.context() as patch:
            if p09_clock:
                patch.setattr(app.dialect, "do_commit", lose_settlement_ack)
            receipt = execute_claimed_settlement(qualified, scope, settled_claim)
        if p09_clock:
            assert len(backends) == 3 and backends[0] != backends[1] and committed is not None
        assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result is not None
        recovered = read_settled_job_outcome(
            qualified, scope, obligation_id=obligation, job_id=queued.job_id, attempt_id=settled_claim.attempt_id,
            fence=settled_claim.lease.fence, request_identity=identity,
        )
        assert recovered is not None and recovered.receipt == receipt and recovered.settlement == receipt.result
        with executor.begin() as witness:
            v6._tenant(witness, keys)
            assert dict(witness.execute(_CALL, keys).mappings().one()) == delegated
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            current = dict(conn.execute(_CHECKPOINT, keys).mappings().one())
            assert (current["state"], current["row_version"], current["last_effect_kind"]) == (
                "SETTLED", old_version + 2, "SETTLEMENT",
            )
            assert current["closed_at"] == delegated_at
            state, closed_at, event, settled_at = conn.execute(_CLOCKS, keys).one()
            assert state == event == "SETTLED" and closed_at == settled_at
            assert delegated_at < settled_at < deadline
            assert conn.execute(_GUARD_ENABLED).scalar_one() == "A"
            assert tuple(conn.execute(settlement._READ_ORIGINAL).scalars()) == original_routines
            assert conn.execute(_SOURCES, keys).one()[-1] == 1
            if p09_clock:
                assert original_o15._snapshot(conn, unit) == committed
                assert conn.execute(text("""
                    SELECT observed_at FROM dayu_p09_settlement.terminal_clock_attestations_v2
                    WHERE (tenant_id,obligation_id)=(:tenant_id,:obligation_id)
                """), unit).scalar_one() == settled_at
        if p09_clock:
            terminal = p09._terminal(admin, unit)
            assert terminal["authenticated"] is True
            assert terminal["business_effective_at"] == terminal["created_at"] == settled_at
            assert isinstance(settled_at, datetime) and settled_at > due

    three._seed_peer_portfolios(admin, unit)
    resolution = execution._prepare_sent_cost(admin, app, unit)

    def cost_at_cut(conn: Connection, experiment: Row, stamp: datetime, xid: int) -> Row:
        """使用同一单位的原 Q52 证据封存非空 CostSet。"""
        assert all(resolution[name] == value for name, value in experiment.items())
        cost = billing.seal_prepared_sent_cost_fixture(conn, resolution, stamp, xid)
        return {name: cost[name] for name in (*single._COST_KEY, "cost_set_sha256")}

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        boundary, _, _ = native_cut.make_draft_in_transaction(conn, unit, cost_at_cut=cost_at_cut, forward_count=1)
        q0, _, _ = native_cut.owner_cut_rows(conn, boundary)
        observation = observe_settled_checkpoint(conn, q0, current)
        assert observation["observed_checkpoint_sha256"] == current["checkpoint_sha256"]
        assert observation["observed_checkpoint_state"] == "SETTLED"
        assert isinstance(observed_at := observation["observed_at"], datetime) and observed_at >= settled_at
        assert observe_settled_checkpoint(conn, q0, current) == observation
    with admin.begin() as witness:
        v6._tenant(witness, keys)
        assert observe_settled_checkpoint(witness, q0, current) == observation


def test_p2a_first_close_keeps_direct_a2_original_economic_clock(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
) -> None:
    """在同一适配和 P2a 守卫下直接结算留存 A2，保留原 Q48 与原经济时间一致。"""
    admin, app, staged, jobs, scope = pending_settlement_job
    unit = staged.obligation
    keys = {**unit, "tenant": unit["tenant_id"]}
    obligation, identity = unit["obligation_id"], unit["continuation_request_identity_sha256"]
    assert isinstance(obligation, UUID) and isinstance(identity, str)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    recovery.install_staged_o15_recovery_fixture(admin)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        settlement._install_adaptation(conn)
        install_settled_observation_fixture(conn)
        install_settlement_delegation_fixture(conn)
        _install_storage_guard(conn)
        install_settlement_first_close_fixture(conn)
        pending = dict(conn.execute(_CHECKPOINT, keys).mappings().one())
        assert pending["arm_code"] == "A2" and pending["proposal_id"] is not None
        assert pending["state"] == "FILLED_SETTLEMENT_PENDING" and pending["closed_at"] is None

    queued = enqueue_settlement_job(jobs, scope, obligation, identity)
    with confirmation.staged_system_engine(admin) as executor, executor.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(confirmation._CONFIRM, unit).mappings().one()["job_run_id"] == queued.job_id
    qualified = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    claim = qualified.claim(scope, settlement._SETTLEMENT_WORKER)
    assert claim is not None and claim.job_id == queued.job_id
    receipt = execute_claimed_settlement(qualified, scope, claim)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result is not None
    outcome = read_settled_job_outcome(
        qualified, scope, obligation_id=obligation, job_id=queued.job_id, attempt_id=claim.attempt_id,
        fence=claim.lease.fence, request_identity=identity,
    )
    assert outcome is not None and outcome.receipt == receipt and outcome.settlement == receipt.result
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        current = dict(conn.execute(_CHECKPOINT, keys).mappings().one())
        state, closed_at, event, settled_at = conn.execute(_CLOCKS, keys).one()
        assert current["state"] == state == event == "SETTLED"
        assert isinstance(settled_at, datetime) and current["closed_at"] == closed_at == settled_at
        assert conn.execute(_GUARD_ENABLED).scalar_one() == "A"
        assert conn.execute(_SOURCES, keys).one()[-1] == 0
