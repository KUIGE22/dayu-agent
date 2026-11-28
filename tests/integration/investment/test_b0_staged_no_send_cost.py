"""验收真实无发送关闭、原生零费用结算和独立连接的提交恢复。"""

from ast import Call, Name, literal_eval, parse, walk
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from json import loads
from queue import Queue
from time import monotonic, sleep
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection
from sqlalchemy.sql.elements import TextClause

from dayu.contracts.agent_execution import UsageKindV1
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import JobCancellationRequest, JobState
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_f0_outcome_owner as o01
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_native_cost_population as population
from tests.integration.investment import test_b0_nonempty_cost_knowledge as native_cost
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import (
    Row,
    _outcome_parameters,
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import install_research_owner_coinstall_fixture
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration
_O20_ENTRY = "close_staged_no_send_authority_v1"
_O20_FILE = "staged-o20-no-send-close.sql"
_O20_PIN = "54f7c9d305da10429e1cef3241a65a056672ba59b515c38d7f33ecd8a1a37d9e"
_NO_SEND_FILE = "staged-o32-no-send-cost.sql"
_NO_SEND_PIN = "2bac668366e78de554e015e1d47f3a04a157d47d78e1373499b772bf9bd2cfcc"
_O20 = text(f"SELECT e.* FROM dayu_platform.{_O20_ENTRY}({writers._INVOCATION}) e")
_COST = text(f"SELECT r.* FROM dayu_platform.{writers._O32_ENTRY}({writers._INVOCATION}) r")
_O20_INVALID = "STAGED_O20_NO_SEND_SOURCE_INVALID"
_COST_INVALID = "STAGED_COST_NO_SEND_SOURCE_INVALID"
_Q29_NATIVE = f"{writers._C9_TRANSITIONS}/q029-storage.sql"
_Q29_PIN = "6042368648520d389bae9c9e0cb54ec91dbcee6b2e07ea9b36ed04257d7ca869"
_Q30_NATIVE = "dayu_platform.guard_q030_storage_v1()"
_ACK_LOST = "synthetic NO_SEND settlement acknowledgement lost"
_LOCK_WAIT_SECONDS = 4
_BLOCKING = text("SELECT :locker = ANY(pg_catalog.pg_blocking_pids(:waiting))")
_LOCK_COST_HEAD = text("""
    SELECT h.head_cost_knowledge_commit_ordinal FROM dayu_platform.cost_resolution_knowledge_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
    FOR UPDATE OF h
""")
_SOURCE_TABLES = (
    "agent_research_invocations", "agent_research_invocation_events", "agent_research_invocation_results",
    "agent_run_correlations", "agent_run_outcome_commits", "job_runs", "job_attempts", "job_leases",
)
_CLOSE_ROWS = text("""
    SELECT i.state,i.row_version,a.send_authority_state,a.send_authority_id,a.send_authority_fence,
           j.state,j.cancel_requested_at,a.version
    FROM dayu_platform.agent_research_invocations i
    JOIN dayu_platform.agent_run_correlations a
      ON (a.tenant_id,a.id,a.job_run_id,a.original_invocation_attempt_id,a.original_invocation_attempt_fence,
          a.original_invocation_attempt_token_sha256)
       = (i.tenant_id,i.correlation_id,i.job_run_id,i.original_invocation_attempt_id,
          i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256)
    JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(i.tenant_id,i.job_run_id)
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
""")
_EVENT = text("""
    SELECT e.* FROM dayu_platform.agent_research_invocation_events e
    WHERE (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256)
        =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
""")
_WRITE_EVENT = text("""
    UPDATE dayu_platform.agent_research_invocation_events SET event_sha256=repeat('f',64)
    WHERE (tenant_id,invocation_id,invocation_version,intent_sha256)
        =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
""")


def _install_no_send_guards(conn: Connection) -> None:
    """装入原 Q29/Q30 物理守卫的精确归档字节。"""
    source = archive._archived_sql(_Q29_NATIVE, _Q29_PIN)
    conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
    catalog = parse(archive._archived_sql(writers._IMMUTABLE, writers._IMMUTABLE_PIN).decode())
    routine: tuple[str, ...] | None = None
    trigger: str | None = None
    for node in walk(catalog):
        if not isinstance(node, Call) or not isinstance(node.func, Name):
            continue
        fields = {field.arg: field.value for field in node.keywords}
        if node.func.id == "PhysicalFunctionV1" and literal_eval(fields["signature"]) == _Q30_NATIVE:
            assert routine is None
            create, owner, acl = (literal_eval(fields[key]) for key in ("create_sql", "owner_sql", "acl_sql"))
            assert isinstance(create, str) and isinstance(owner, str)
            assert isinstance(acl, tuple)
            statements = [create, owner]
            for statement in acl:
                assert isinstance(statement, str)
                statements.append(statement)
            routine = tuple(statements)
        elif node.func.id == "TriggerV1" and literal_eval(fields["function_signature"]) == _Q30_NATIVE:
            assert trigger is None
            create = literal_eval(fields["create_sql"])
            assert isinstance(create, str)
            trigger = create
    assert routine is not None and trigger is not None
    conn.exec_driver_sql("\n".join((*routine, trigger)), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        ALTER FUNCTION dayu_platform.guard_q029_storage_v1() OWNER TO dayu_platform_function_owner;
        REVOKE ALL ON FUNCTION dayu_platform.guard_q029_storage_v1() FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
        CREATE TRIGGER tr_q029_storage_v1 BEFORE UPDATE OR DELETE ON dayu_platform.agent_research_invocations
            FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q029_storage_v1();
        ALTER TABLE dayu_platform.agent_research_invocations ENABLE ALWAYS TRIGGER tr_q029_storage_v1;
        ALTER TABLE dayu_platform.agent_research_invocation_events ENABLE ALWAYS TRIGGER tr_q030_storage_v1;
    """, execution_options=archive._NO_PARAMETERS)


def install_no_send_writers(conn: Connection) -> None:
    """装入固定的 O20/O32 与预算、调用、关闭事件守卫；归档字节漂移时抛异常。"""
    writers._install_original_budget_guards(conn)
    _install_no_send_guards(conn)
    writers._install_writers(conn)
    for file, pin in ((_O20_FILE, _O20_PIN), (_NO_SEND_FILE, _NO_SEND_PIN)):
        raw = codec._pinned(billing._CANDIDATE.with_name(file), pin)
        conn.exec_driver_sql(raw.decode(), execution_options=archive._NO_PARAMETERS)


def _prepare(
    admin: Engine, app: Engine, *, o01_outcome: Literal["NO_SEND_PROVEN", "RESULT_COMMITTED"] | None,
    intent_digest: Callable[[Connection, Row], str] | None = None,
    budget_period_end_after: timedelta | None = None,
) -> tuple[Row, Row]:
    """在隔离引擎按指定结果和可选账期保存已领取 Job 和原截点，写入失败时传播异常。"""
    system_login.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    with admin.begin() as conn:
        install_fixture_research_routines(conn)
        install_research_owner_coinstall_fixture(conn)
        billing.install_sent_cost_fixture(conn)
    portfolio, opening = genesis._parents_and_genesis(admin)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, opening)
        unit, _ = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
        phase._set_batch_phase(conn, unit, "FROZEN")
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(
            conn, unit, arc, intent_digest=intent_digest, budget_period_end_after=budget_period_end_after,
        )
        writers._seed_budget_hold(conn, invocation)
    if o01_outcome == "NO_SEND_PROVEN":
        committed = commit_generic_fixture(app, arc)
        assert committed["host_outcome"] == "NO_SEND_PROVEN"
    elif o01_outcome == "RESULT_COMMITTED":
        raw = canonical_json_bytes({"fixture": "synthetic contradictory no-send source", "unit_id": str(unit["unit_id"])})
        envelope, _ = writers._provider_outcome(arc, invocation, raw, usage_kind=UsageKindV1.UNAVAILABLE)
        committed = commit_generic_fixture(app, arc, envelope=envelope)
        assert (committed["host_outcome"], committed["envelope_sha256"]) == (o01_outcome, envelope.envelope_sha256)
    tenant, experiment, version, config = (unit[key] for key in native_cost._EXPERIMENT)
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    keys = {**unit, **invocation, "tenant": tenant}
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        install_no_send_writers(conn)
        original = knowledge._ensure(conn, (tenant, experiment, version, config))
        before, _ = native_cost._persist_cut(conn, {
            **keys, native_cost._COMMIT[0]: 0, native_cost._COMMIT[1]: original.manifest_root_sha256,
            native_cost._COMMIT[2]: original.commit_sha256,
        }, 1)
    return keys, before


def _snapshot_sources(admin: Engine, keys: Row) -> dict[str, tuple[str, ...]]:
    """锁定只读快照，读取各原有源关系在该租户的所有实际写入。"""
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        return {
            name: tuple(conn.execute(text(f"""
                SELECT row_to_json(r)::text FROM dayu_platform.{name} r
                WHERE r.tenant_id=:tenant_id ORDER BY 1
            """), keys).scalars())
            for name in _SOURCE_TABLES
        }


def _cancel_original_job(app: Engine, keys: Row) -> None:
    """用原应用仓储提交取消请求，保留真实物理 Job 和有效领取。"""
    assert isinstance(tenant := keys["tenant_id"], UUID) and isinstance(job := keys["job_run_id"], UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-primary-research").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    result = store.cancel(scope, JobCancellationRequest(job, "synthetic no-send cancellation"))
    assert result.job_state is JobState.CANCEL_REQUESTED and result.receipt is None


def _commit_and_read_as_new_login(
    writer: Engine, reader: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch,
) -> Row:
    """服务端真实提交后丢弃 ACK，使用另一个登录和后端精确恢复。"""
    assert writer.url.username != reader.url.username
    commit = writer.dialect.do_commit
    retained: Row = {}
    with writer.connect() as conn:
        driver = conn.connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """原提交成功后关闭目标驱动连接。"""
            actual = connection.driver_connection
            assert isinstance(actual, PsycopgConnection) and actual is driver
            commit(connection)
            actual.close()
            raise OSError(_ACK_LOST)

        with monkeypatch.context() as fault:
            fault.setattr(writer.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK_LOST), conn.begin():
                v6._tenant(conn, keys)
                retained.update(conn.execute(_COST, keys).mappings().one())
        conn.invalidate()
    with reader.begin() as conn:
        driver = conn.connection.driver_connection
        assert isinstance(driver, PsycopgConnection) and driver.info.backend_pid != pid
        v6._tenant(conn, keys)
        assert dict(conn.execute(_COST, keys).mappings().one()) == retained
    return retained


def _check_budget(initial: writers._SourceSnapshot, final: writers._SourceSnapshot, cost: Row) -> None:
    """从实际原生行证明只释放持有额度，不新增支出或账单。"""
    old_account = writers._only_row(initial, writers._Q26)
    old_hold = writers._only_row(initial, writers._Q27)
    account = writers._only_row(final, writers._Q26)
    hold = writers._only_row(final, writers._Q27)
    assert (old_account["state"], old_account["row_version"], old_account["open_hold_minor"],
            old_account["terminal_charged_minor"], old_account["effective_committed_minor"]) == ("ACTIVE", 0, 100, 0, 0)
    assert (old_hold["state"], old_hold["row_version"], old_hold["max_hold_minor"], old_hold["settled_at"]) == (
        "HOLD_COMMITTED", 0, 100, None,
    )
    assert account == {**old_account, "open_hold_minor": 0, "row_version": 1}
    assert hold == {**old_hold, "state": "NO_SEND_RELEASED", "released_minor": 100, "row_version": 1,
                    "settled_at": hold["settled_at"]}
    assert isinstance(settled := hold["settled_at"], str)
    assert datetime.fromisoformat(settled) == cost["created_at"]
    assert final[writers._Q32] == initial[writers._Q32] == ()
    assert final[writers._Q51] == initial[writers._Q51] == ()
    assert len(initial[writers._Q28]) == 1 and len(final[writers._Q28]) == 2
    new_raw, = set(final[writers._Q28]) - set(initial[writers._Q28])
    held = writers._only_row(initial, writers._Q28)
    effect: JsonValue = loads(new_raw)
    assert isinstance(effect, dict)
    assert (held["effect_ordinal"], held["effect_kind"], held["amount_minor"]) == (0, "HOLD_COMMITTED", 100)
    assert (effect["effect_ordinal"], effect["effect_kind"], effect["amount_minor"]) == (1, "NO_SEND_RELEASED", 0)
    assert all(effect[key] == held[key] for key in ("tenant_id", *native_cost._BUDGET))
    assert all(effect[key] is None for key in (*native_cost._RESOLUTION, "resolution_invocation_id", "resolution_intent_sha256"))


def _verify_zero_cost_set(admin: Engine, keys: Row, before: Row, settled: Row) -> None:
    """原先没有结算的截点保持原样，后续原生 Q70/Q71 只纳入真实零额结算。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        after, policy = native_cost._persist_cut(conn, settled, 2)
        sealed = native_cost._seal_fixture_set(conn, settled, after, policy)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        with pytest.raises(ValueError, match=population._CUT_INVALID):
            population._read_cost_population_at_cut(conn, before)
        raw, entries = population._read_cost_population_at_cut(conn, after)
        assert b'"declared_count":1' in raw and entries == ((keys["invocation_id"], Decimal(0)),)
        assert conn.execute(text("""
            SELECT s.state,s.expected_invocation_count,s.expected_entry_count,s.total_effective_cost_minor,
                   e.effective_cost_basis,e.billing_status,e.resolution_delta_minor,e.cost_resolution_sha256
            FROM dayu_platform.model_cost_sets s
            JOIN dayu_platform.model_cost_set_entries e USING (tenant_id,cost_set_id,cost_set_version,cost_set_sha256)
            WHERE (s.tenant_id,s.cost_set_id,s.cost_set_version,s.cost_set_sha256)
                =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256)
        """), sealed).one() == ("SEALED", 1, 1, Decimal(0), "NO_SEND", "MATCHED", Decimal(0), settled["cost_resolution_sha256"])


def _verify_close_event(close: Row, keys: Row) -> None:
    """独立读取事件字节，核对原始领取与取消原因。"""
    assert (close["event_kind"], close["event_ordinal"]) == ("NO_SEND", 1)
    assert isinstance(raw := close["event_bytes"], bytes)
    assert sha256(raw).hexdigest() == close["event_sha256"]
    domain, payload = raw.split(b"\0", maxsplit=1)
    assert domain == b"DAYU_C9_INVOCATION_TRANSITION_EVENT_V1"
    wire: dict[str, JsonValue] = loads(payload)
    assert wire["schema_name"] == "investment.invocation-transition-event" and wire["schema_version"] == 1
    assert isinstance(xid := wire["writer_xid"], str) and int(xid) > 0
    assert isinstance(fields := wire["fields"], list)
    selections = {field["name"]: field["value"] for field in fields if isinstance(field, dict)}
    assert all(selections[key] == str(keys[key]) for key in (
        "tenant_id", "invocation_id", "intent_sha256", "job_run_id", "correlation_id",
        "original_invocation_attempt_id", "original_invocation_attempt_token_sha256",
    ))
    assert isinstance(occurred := close["occurred_at"], datetime)
    assert selections["occurred_at"] == codec._epoch_microseconds(occurred)
    assert isinstance(source := selections["source"], dict) and source["tag"] == "AFFIRMATIVE_NO_SEND_V1"
    assert isinstance(records := source["records"], list)
    assert records[0] == {
        "record": "NO_SEND_CAUSE",
        "fields": [{"name": "cause", "sql_type": "varchar(32)", "value": "CANCEL_REQUESTED"}],
    }


def _verify_resolution_source(settled: Row, close: Row, keys: Row, held: writers._SourceSnapshot) -> None:
    """核对 Q52 原文绑定到本次原生 Q30 和原持有金额。"""
    assert isinstance(raw := settled["resolution_bytes"], bytes)
    source: list[JsonValue] = loads(raw)
    assert source[:7] == [
        "DAYU_STAGED_O32_NO_SEND_V1", str(keys["tenant_id"]), str(keys["invocation_id"]), keys["invocation_version"],
        keys["intent_sha256"], close["event_ordinal"], close["event_sha256"],
    ]
    assert isinstance(occurred := source[7], str)
    assert datetime.fromisoformat(occurred) == close["occurred_at"]
    assert source[8:] == [
        str(keys["reservation_id"]), keys["reservation_fingerprint"], writers._only_row(held, writers._Q27)["max_hold_minor"],
    ]


@pytest.mark.parametrize("commit_o01", [True, False], ids=["with-durable-o01", "without-o01"])
def test_staged_no_send_releases_only_after_committed_native_close(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, commit_o01: bool,
) -> None:
    """在真实领取及取消后由两级受限入口结算，并验收无回调路径。"""
    admin, app = shadow_v6_candidate_pg
    keys, before = _prepare(admin, app, o01_outcome="NO_SEND_PROVEN" if commit_o01 else None)
    initial = writers._snapshot(admin, keys)
    sources = _snapshot_sources(admin, keys)
    assert len(sources["agent_run_outcome_commits"]) == int(commit_o01)
    assert initial[writers._Q52] == sources["agent_research_invocation_events"] == sources["agent_research_invocation_results"] == ()
    genesis_commit = writers._only_row(initial, writers._Q86)
    assert genesis_commit["cost_knowledge_commit_ordinal"] == 0

    with system_login.staged_system_engine(admin) as closer, system_login.staged_system_engine(admin) as writer:
        assert closer.url.username != writer.url.username
        v6._assert_rejected(app, _O20, keys, "42501", f"permission denied for function {_O20_ENTRY}")
        v6._assert_rejected(app, _COST, keys, "42501", f"permission denied for function {writers._O32_ENTRY}")
        v6._assert_rejected(closer, _O20, keys, "23514", "STAGED_O20_NO_SEND_NOT_EVIDENCED")
        v6._assert_rejected(writer, _COST, keys, "23514", _O20_INVALID)
        assert writers._snapshot(admin, keys) == initial and _snapshot_sources(admin, keys) == sources

        _cancel_original_job(app, keys)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            current = conn.execute(_CLOSE_ROWS, keys).one()
            assert current[:6] == ("BOUND_HOLD_COMMITTED", 0, "UNISSUED", None, None, "cancel_requested")
            assert isinstance(current[6], datetime)
        cancelled = _snapshot_sources(admin, keys)
        v6._assert_rejected(closer, _O20, {**keys, "intent_sha256": "f" * 64}, "23514", _O20_INVALID)
        v6._assert_rejected(writer, _COST, {**keys, "intent_sha256": "f" * 64}, "23514", _COST_INVALID)
        for engine, entry in ((closer, _O20), (writer, _COST)):
            v6._assert_rejected(
                engine, entry, {**keys, "tenant_id": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED",
            )
        with closer.connect() as conn:
            transaction = conn.begin()
            v6._tenant(conn, keys)
            assert conn.execute(_O20, keys).mappings().one()["event_kind"] == "NO_SEND"
            with pytest.raises(DBAPIError) as same_transaction:
                conn.execute(_COST, keys).one()
            runtime._assert_rejection(same_transaction.value, "23514", "STAGED_O20_NO_SEND_UNCOMMITTED")
            transaction.rollback()
        assert _snapshot_sources(admin, keys) == cancelled and writers._snapshot(admin, keys) == initial

        close = writers._commit_and_replay(closer, _O20, keys, monkeypatch)
        _verify_close_event(close, keys)
        closed_sources = _snapshot_sources(admin, keys)
        assert all(closed_sources[key] == cancelled[key] for key in (
            "agent_run_outcome_commits", "agent_research_invocation_results", "job_runs", "job_attempts", "job_leases",
        ))
        assert writers._snapshot(admin, keys) == initial
        v6._assert_rejected(app, _WRITE_EVENT, keys, "42501", "permission denied for table agent_research_invocation_events")
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(_WRITE_EVENT, keys)
            runtime._assert_rejection(immutable.value, "23514", "QUANT_STORAGE_PROFILE_VIOLATION")
            assert dict(conn.execute(_EVENT, keys).mappings().one()) == close
            current = conn.execute(_CLOSE_ROWS, keys).one()
            assert current[:6] == ("NO_SEND_CLOSED_UNISSUED", 1, "NO_SEND_CLOSED_UNISSUED", None, None, "cancel_requested")

        settled = _commit_and_read_as_new_login(writer, closer, keys, monkeypatch)
        _verify_resolution_source(settled, close, keys, initial)
        assert (settled["cost_resolution_version"], settled["cost_knowledge_commit_ordinal"],
                settled["source_kind"], settled["effective_cost_basis"], settled["billing_status"]) == (
            1, 1, "RESERVATION_TERMINAL", "NO_SEND", "MATCHED",
        )
        assert (settled["terminal_reservation_charged_minor"], settled["effective_charge_minor"],
                settled["adjustment_minor"]) == (0, 0, 0)
        assert all(settled[name] is None for name in (
            "billing_source_id", "billing_source_version", "billing_source_sha256", "billing_source_generation",
            "billing_source_status", "prior_cost_resolution_id", "prior_cost_resolution_version", "prior_cost_resolution_sha256",
        ))
        final = writers._snapshot(admin, keys)
        _check_budget(initial, final, settled)
        assert len(final[writers._Q52]) == len(final[writers._Q87]) == 1
        assert len(final[writers._Q86]) == 2 and set(initial[writers._Q86]) < set(final[writers._Q86])
        writers._verify_cost_authority(admin, keys, settled, genesis_commit, settled)
        _verify_zero_cost_set(admin, keys, before, settled)
        assert writers._call(closer, _O20, keys) == close
        assert writers._call(writer, _COST, keys) == settled
        assert writers._snapshot(admin, keys) == final and _snapshot_sources(admin, keys) == closed_sources


def test_staged_no_send_cannot_close_against_committed_host_result(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """原 O01 已确认结果时，即使真实 Job 发出取消，也不能关闭未发送或释放成本。"""
    admin, app = shadow_v6_candidate_pg
    keys, _ = _prepare(admin, app, o01_outcome="RESULT_COMMITTED")
    _cancel_original_job(app, keys)
    held = writers._snapshot(admin, keys)
    sources = _snapshot_sources(admin, keys)
    assert held[writers._Q32] == held[writers._Q51] == held[writers._Q52] == ()
    assert len(sources["agent_run_outcome_commits"]) == 1
    assert sources["agent_research_invocation_events"] == ()
    with system_login.staged_system_engine(admin) as system:
        v6._assert_rejected(system, _O20, keys, "23514", _O20_INVALID)
        v6._assert_rejected(system, _COST, keys, "23514", _O20_INVALID)
    assert writers._snapshot(admin, keys) == held and _snapshot_sources(admin, keys) == sources


def _call_waiting(engine: Engine, entry: TextClause, params: Row, pids: Queue[int]) -> Row:
    """在单独连接执行原生 SQL，并在调用前发布实际后端 PID。"""
    with engine.begin() as conn:
        v6._tenant(conn, params)
        conn.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        pid = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert isinstance(pid, int)
        pids.put(pid)
        return dict(conn.execute(entry, params).mappings().one())


def _assert_waiting_on(observer: Connection, future: Future[Row], *, locker: int, waiting: int) -> None:
    """从 PostgreSQL 观察到指定两个后端之间的实际阻塞边。"""
    deadline = monotonic() + _LOCK_WAIT_SECONDS
    while observer.execute(_BLOCKING, {"locker": locker, "waiting": waiting}).scalar_one() is not True:
        assert monotonic() < deadline, f"expected PostgreSQL backend {waiting} to wait for {locker}"
        assert not future.done(), future.result()
        sleep(0.02)


def test_staged_no_send_serializes_host_outcome_while_waiting_for_cost_head(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """O32 等待 Q87 时，真实 O01 回调必须等待同一 Job 的锁。"""
    admin, app = shadow_v6_candidate_pg
    keys, _ = _prepare(admin, app, o01_outcome=None)
    _cancel_original_job(app, keys)
    arc = {**keys, "id": keys["correlation_id"]}
    raw = canonical_json_bytes({"fixture": "synthetic callback racing NO_SEND"})
    envelope, _ = writers._provider_outcome(arc, keys, raw, usage_kind=UsageKindV1.UNAVAILABLE)
    outcome = {
        **_outcome_parameters(arc), "tenant": keys["tenant_id"],
        "host_outcome": envelope.host_invocation_outcome.value,
        "envelope_bytes": envelope.canonical_envelope_bytes, "envelope_sha256": envelope.envelope_sha256,
        "result_schema_name": envelope.result_schema_name, "result_schema_version": envelope.result_schema_version,
        "result_document_bytes": envelope.result_canonical_bytes, "result_document_sha256": envelope.result_sha256,
    }
    pids: Queue[int] = Queue()
    with system_login.staged_system_engine(admin) as system, ThreadPoolExecutor(max_workers=2) as pool:
        close = writers._call(system, _O20, keys)
        held = writers._snapshot(admin, keys)
        sources = _snapshot_sources(admin, keys)
        with admin.begin() as locker, admin.connect() as observer:
            v6._tenant(locker, keys)
            assert locker.execute(_LOCK_COST_HEAD, keys).scalar_one() == 0
            head_pid = locker.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(head_pid, int)

            cost = pool.submit(_call_waiting, system, _COST, keys, pids)
            cost_pid = pids.get(timeout=_LOCK_WAIT_SECONDS)
            _assert_waiting_on(observer, cost, locker=head_pid, waiting=cost_pid)

            callback = pool.submit(_call_waiting, app, o01._COMMIT, outcome, pids)
            callback_pid = pids.get(timeout=_LOCK_WAIT_SECONDS)
            _assert_waiting_on(observer, callback, locker=cost_pid, waiting=callback_pid)
            # 只检验事务重叠，取消测试回调后才解除 Q87 阻塞。
            assert observer.execute(text("SELECT pg_catalog.pg_cancel_backend(:pid)"), {"pid": callback_pid}).scalar_one()
            with pytest.raises(DBAPIError) as cancelled:
                callback.result(timeout=_LOCK_WAIT_SECONDS)
            runtime._assert_rejection(cancelled.value, "57014", "canceling statement due to user request")

        settled = cost.result(timeout=_LOCK_WAIT_SECONDS)
        _verify_resolution_source(settled, close, keys, held)
        _check_budget(held, writers._snapshot(admin, keys), settled)
        assert _snapshot_sources(admin, keys) == sources
