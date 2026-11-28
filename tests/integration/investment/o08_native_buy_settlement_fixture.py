"""从原生 O08 策略的首笔 BUY 继续验证同一物理义务的 O15 结算。"""

from datetime import datetime, timedelta
from json import loads
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import OperationalError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobClaim, JobIdempotencyRecord
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_terminal_readback import read_completed_settlement_job
from dayu.investment.storage._shadow_settlement_readback import ShadowSettlementReadback, read_shadow_settlement
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_buy_fill_settlement_chain as chain
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.db_clock_fixture import wait_clock_after
from tests.integration.investment.o08_native_buy_execution_fixture import _read_economic_rows
from tests.integration.investment.o15_worker_cli_fixture import assert_worker_settlement_receipt, run_settlement_cli_for_obligations
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

_CLOCK_SKEW_MARGIN_SECONDS = 2

SETTLEMENT_PLANNER = (
    "dayu_platform._normal_settlement_effect_plan_v2_internal("
    "dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,"
    "dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,"
    "dayu_platform.shadow_portfolios,timestamptz,integer)"
)
SETTLEMENT_PLANNER_ORIGINAL_SHA256 = "eddf6bb57cd8d187343da1c4b424979174257a0cb1ec2c022dfadcf4369b9425"
SETTLEMENT_PLANNER_STAGED_SHA256 = "6556b7b91b10a4a1c4404df48e92acf139a893d4c36c844661a9f84fa37dd6a5"
_MIXED_SETTLEMENT_PLANNER_SHA256 = "ce999be5477bfb552faaf95c6a7f2096fb7893177e92840364fbde22fd6bb633"
_MIXED_SETTLEMENT_PLANNER_SOURCE = chain._ADAPTATION.with_name("staged-o15-mixed-buy-t1-fill-proposal.sql")
_MIXED_SETTLEMENT_PLANNER_SOURCE_SHA256 = "d3c9925cc0c309484e5aec358201216f7f053b32f0ae1a1f6799e4e1829d10ec"
_SYSTEM_AUTH = "dayu_platform._stage_o15_assert_system_v1(uuid)"
_SYSTEM_AUTH_SHA256 = "b62dda1586c256ad544c31b431e1853cb993a9ccb4e0bcbf78013660ec6a8c14"
_CONFIRMATION_START = b"CREATE FUNCTION dayu_platform._stage_o15_confirmation_request_v1("
_WORKER = "synthetic-o08-policy-t1"
_VERIFY_BUY = text("SELECT dayu_shadow_execution._verify_buy_combined_deployment_v1()")
_ROUTINE = text("""
    SELECT p.oid::bigint, (pg_catalog.to_jsonb(p)-'prosrc')::text,
           pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
    FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
""")
_ECONOMIC_TABLES = tuple(f"dayu_platform.{table}" for table in o15._SNAPSHOT_TABLES)
_JOB_STATE = text("SELECT state FROM dayu_platform.job_runs WHERE (tenant_id,id)=(:tenant_id,:job_id)")
_INTAKE_ABSENCE = text("""
    SELECT NOT EXISTS (
        SELECT FROM dayu_platform.job_runs j
        WHERE (j.tenant_id,j.definition_id,j.idempotency_key)=
              (:tenant_id,:continuation_job_definition_id,:continuation_job_idempotency_key)
    ), NOT EXISTS (
        SELECT FROM dayu_platform.settlement_job_request_receipts r
        WHERE (r.tenant_id,r.request_identity_sha256)=(:tenant_id,:continuation_request_identity_sha256)
    )
""")
_INTAKE_RECEIPT = text("""
    SELECT r.request_identity_sha256, r.original_available_at, r.deadline_at,
           j.created_at <= r.created_at AND r.created_at < r.original_available_at
               AND r.original_available_at <= a.claimed_at AND a.claimed_at < r.deadline_at,
           r.request_fingerprint = j.request_fingerprint
    FROM dayu_platform.settlement_job_request_receipts r
    JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
    JOIN dayu_platform.job_attempts a ON (a.tenant_id,a.job_run_id)=(j.tenant_id,j.id)
    WHERE (r.tenant_id,r.job_run_id)=(:tenant_id,:job_id)
""")



def _routine(conn: Connection, signature: str) -> tuple[int, str, str]:
    """参数为隔离管理连接及唯一例程签名。返回 OID、元数据及正文摘要，缺失或类型错误时抛异常。"""
    oid, metadata, digest = conn.execute(_ROUTINE, {"signature": signature}).one()
    assert isinstance(oid, int) and isinstance(metadata, str) and isinstance(digest, str)
    return oid, metadata, digest


def install_native_settlement_job_routines(admin: Engine) -> None:
    """在 O08 已装 SYSTEM 授权的隔离库保留原 O15 Job 入口，目录或授权漂移时抛异常。"""
    source = codec._pinned(confirmation._SOURCE, confirmation._SHA)
    assert source.count(_CONFIRMATION_START) == 1
    with admin.begin() as conn:
        before = _routine(conn, _SYSTEM_AUTH)
        assert before[2] == _SYSTEM_AUTH_SHA256
        conn.exec_driver_sql(
            codec._pinned(confirmation._CODEC_SOURCE, confirmation._CODEC_SHA).decode(),
            execution_options=archive._NO_PARAMETERS,
        )
        conn.exec_driver_sql(
            source[source.index(_CONFIRMATION_START):].decode(), execution_options=archive._NO_PARAMETERS,
        )
        assert _routine(conn, _SYSTEM_AUTH) == before
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)


def install_native_buy_settlement(
    admin: Engine, *, mixed_assessed_buy: bool = False, job_routines_installed: bool = False,
) -> None:
    """为已安装公开 BUY 与 O08 的管理引擎装入同库 O15 夹具。

    mixed_assessed_buy 指明是否需要混合 A1/A2 的评估证据。job_routines_installed 指明原 Job 例程已装入。
    无返回值，目录或原校验不符时抛异常。
    """
    if not job_routines_installed:
        install_native_settlement_job_routines(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            GRANT UPDATE (enqueue_state,continuation_job_run_id,job_request_receipt_id,job_request_receipt_version,
                job_request_receipt_sha256,continuation_sha256,economic_state,closed_at,{chain._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{chain._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        oid, metadata, original = _routine(conn, SETTLEMENT_PLANNER)
        assert original == SETTLEMENT_PLANNER_ORIGINAL_SHA256
        chain._install_adaptation(conn)
        assert _routine(conn, SETTLEMENT_PLANNER) == (oid, metadata, SETTLEMENT_PLANNER_STAGED_SHA256)
        if mixed_assessed_buy:
            conn.exec_driver_sql(
                codec._pinned(_MIXED_SETTLEMENT_PLANNER_SOURCE, _MIXED_SETTLEMENT_PLANNER_SOURCE_SHA256).decode(),
                execution_options=archive._NO_PARAMETERS,
            )
            assert _routine(conn, SETTLEMENT_PLANNER) == (oid, metadata, _MIXED_SETTLEMENT_PLANNER_SHA256)
        assert conn.execute(_VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA


def settle_native_policy_buy(
    admin: Engine, app: Engine, pending: Row, monkeypatch: pytest.MonkeyPatch,
    *, p09_terminal_clock: bool = False, sibling_sell: bool = False,
) -> ShadowSettlementReadback:
    """以真实 Q21 到期 Job 结算并恢复一次实际提交确认丢失。

    Args:
        admin: 观察持久结果的隔离管理引擎。
        app: 受原应用权限约束的入队与结算引擎。
        pending: 已提交 BUY FILL 生成的真实初代 Q21 整行。
        monkeypatch: 只用于丢弃首个经济事务提交确认。
        p09_terminal_clock: 读回时启用原 P09 终态验证器要求的 owner 和同租户范围。
        sibling_sell: 同组合的另一个证券已在到期前完成 SELL，须保留该笔原准入及成交。
    Returns:
        由原持久 Q21、Q75、Q78、Q74 和 T1_RELEASE 账本验证的结算结果。
    Raises:
        AssertionError: 义务、时钟、原持久键、恢复行为或账本不符。
        SQLAlchemyError: 原生入口拒绝调用或隔离数据库操作失败。
    """
    settled = settle_native_policy_buys(
        admin, app, (pending,), monkeypatch, p09_terminal_clock=p09_terminal_clock,
        sold_arms=frozenset(("Q0", "A1", "A2")) if sibling_sell else frozenset(),
    )
    return settled[0]


def settle_native_policy_buys(
    admin: Engine, app: Engine, pendings: tuple[Row, ...], monkeypatch: pytest.MonkeyPatch,
    *, p09_terminal_clock: bool = False, sold_arms: frozenset[str] = frozenset(),
    settlement_cli_workspace: Path | None = None,
) -> tuple[ShadowSettlementReadback, ...]:
    """确认同实验同开盘窗口的原生义务，然后独立恢复每笔 O15 提交。

    admin 和 app 分别用于隔离观察与原应用角色。pendings 为不同组合的初代义务，
    monkeypatch 用于逐笔模拟丢弃提交确认。p09_terminal_clock 控制读回角色，
    sold_arms 为同一窗口已卖出另一证券的组合。提供 settlement_cli_workspace 时由常规 CLI
    自动发现、入队、确认、领取和完成，再独立核对进程产生的终态回执。
    返回按传入义务顺序核查的原生结算结果，范围、时钟、原生回执或重放不符时抛异常。
    """
    assert pendings
    first = pendings[0]
    tenant, due, deadline = first["tenant_id"], first["original_available_at"], first["deadline_at"]
    assert isinstance(tenant, UUID) and isinstance(due, datetime) and isinstance(deadline, datetime) and due < deadline
    for field in ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
                  "original_available_at", "deadline_at"):
        assert all(pending[field] == first[field] for pending in pendings)
    assert len({pending["portfolio_id"] for pending in pendings}) == len(pendings)
    with admin.begin() as conn:
        o15._assert_order_at_cas(conn)
    prior_effects = tuple(["ADMISSION", "FILL"] * (2 if pending["arm_code"] in sold_arms else 1) for pending in pendings)
    if settlement_cli_workspace is None:
        retained = _settle_with_ack_loss(
            admin, app, tenant, pendings, prior_effects, monkeypatch, due=due, deadline=deadline,
            p09_terminal_clock=p09_terminal_clock,
        )
    else:
        retained = _settle_using_cli(
            admin, app, tenant, pendings, prior_effects, settlement_cli_workspace, due=due,
            p09_terminal_clock=p09_terminal_clock,
        )
    # 在知识头推进后，用独立连接再次核对原结算祖先。
    if len(retained) > 1:
        with admin.begin() as observer:
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(observer, {"tenant": tenant})
            if p09_terminal_clock:
                observer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            for result in retained:
                assert read_shadow_settlement(observer, tenant, result.obligation_id) == result
    return retained


def _settle_with_ack_loss(
    admin: Engine, app: Engine, tenant: UUID, pendings: tuple[Row, ...], prior_effects: tuple[list[str], ...],
    monkeypatch: pytest.MonkeyPatch, *, due: datetime, deadline: datetime, p09_terminal_clock: bool,
) -> tuple[ShadowSettlementReadback, ...]:
    """为指定窗口逐笔确认、到期领取并注入经济 ACK 丢失。返回原结算结果，谱系时点失配时抛异常。"""
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    sessions = create_platform_session_factory(app)
    generic = PostgresJobStore(sessions)
    dedicated = PostgresJobStore(sessions, settlement_only=True)
    queued_by_job: dict[UUID, tuple[Row, JobIdempotencyRecord, list[str]]] = {}
    for pending, effects in zip(pendings, prior_effects, strict=True):
        queued = _confirm_native_policy_buy(admin, generic, scope, pending, effects)
        assert (queued.original_available_at, queued.deadline_at) == (due, deadline)
        assert queued.job_id not in queued_by_job
        queued_by_job[queued.job_id] = (pending, queued, effects)

    remaining = (due - chain._clock(admin)).total_seconds()
    assert remaining > 0 and dedicated.claim(scope, _WORKER) is None
    stop = monotonic() + remaining + 5
    while (remaining := (due - chain._clock(admin)).total_seconds()) > 0:
        assert monotonic() < stop
        sleep(min(remaining, 1))
    with admin.connect() as waiter:
        wait_clock_after(waiter, due + timedelta(seconds=_CLOCK_SKEW_MARGIN_SECONDS))
    assert chain._clock(admin) < deadline
    assert generic.claim(scope, _WORKER) is None

    results: dict[UUID, ShadowSettlementReadback] = {}
    for index in range(len(queued_by_job)):
        claim = dedicated.claim(scope, _WORKER)
        assert claim is not None
        pending, queued, effects = queued_by_job[claim.job_id]
        assert queued.payload == claim.payload and queued.job_id not in results
        results[queued.job_id] = _complete_native_policy_buy(
            admin, app, dedicated, scope, claim, pending, monkeypatch, effects,
            settlement_ordinal=len(effects) + 2, knowledge_ordinal=2 * (len(queued_by_job) + index + 1),
            p09_terminal_clock=p09_terminal_clock,
        )
    assert dedicated.claim(scope, _WORKER) is None
    return tuple(results[job_id] for job_id in queued_by_job)


def _settle_using_cli(
    admin: Engine, app: Engine, tenant: UUID, pendings: tuple[Row, ...], prior_effects: tuple[list[str], ...],
    workspace: Path, *, due: datetime, p09_terminal_clock: bool,
) -> tuple[ShadowSettlementReadback, ...]:
    """从未入队义务启动实际 Worker。返回逐笔核对的原结算结果，确认、领取或回执失配时抛异常。"""
    obligations: list[UUID] = []
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        for pending, effects in zip(pendings, prior_effects, strict=True):
            obligation = pending["obligation_id"]
            assert isinstance(obligation, UUID)
            obligations.append(obligation)
            _assert_created_obligation(observer, pending, effects)
            assert observer.execute(_INTAKE_ABSENCE, pending).one() == (True, True)
    remaining = (due - chain._clock(admin)).total_seconds()
    assert remaining > 0
    with confirmation.staged_system_engine(admin) as system:
        jobs = run_settlement_cli_for_obligations(
            admin, app, tenant, tuple(obligations), workspace,
            system_url=system.url, timeout_seconds=remaining + 90,
        )
    results: list[ShadowSettlementReadback] = []
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        for job_id, pending, effects in zip(jobs, pendings, prior_effects, strict=True):
            result = _read_native_policy_buy(
                observer, pending, job_id, effects, settlement_ordinal=len(effects) + 2,
                p09_terminal_clock=p09_terminal_clock,
            )
            assert observer.execute(_INTAKE_RECEIPT, {**pending, "job_id": job_id}).one() == (
                pending["continuation_request_identity_sha256"], pending["original_available_at"], pending["deadline_at"],
                True, True,
            )
            assert_worker_settlement_receipt(observer, tenant, job_id, result)
            results.append(result)
    count = len(jobs)
    assert sorted(r.knowledge_ordinal for r in results) == list(range(2 * (count + 1), 4 * count + 1, 2))
    return tuple(results)


def _assert_created_obligation(conn: Connection, pending: Row, prior_effects: list[str]) -> None:
    """核对隔离观察连接读到的初代义务与前史。状态、事件或 Q48 不符时抛断言。"""
    assert conn.execute(chain._CHAIN, pending).one() == (
        "PENDING", "PENDING_T1", None, ["CREATED"], prior_effects, 0,
    )
    assert conn.execute(chain._CHECKPOINT, pending).one() == ("FILLED_SETTLEMENT_PENDING", None, None, None, None, None)


def _confirm_native_policy_buy(
    admin: Engine, generic: PostgresJobStore, scope: TenantScope, pending: Row, prior_effects: list[str],
) -> JobIdempotencyRecord:
    """通过应用入队并由 SYSTEM 精确确认 Q21，返回原任务；前史或重放不符时抛异常。"""
    tenant, obligation, identity = (
        pending["tenant_id"], pending["obligation_id"], pending["continuation_request_identity_sha256"],
    )
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    keys: Row = {"tenant_id": tenant, "tenant": tenant, "obligation_id": obligation}
    with admin.begin() as conn:
        _assert_created_obligation(conn, pending, prior_effects)

    queued = enqueue_settlement_job(generic, scope, obligation, identity)
    keys["job_id"] = queued.job_id
    with confirmation.staged_system_engine(admin) as executor:
        with executor.begin() as conn:
            v6._tenant(conn, keys)
            confirmed = conn.execute(confirmation._CONFIRM, pending).mappings().one()
            assert (confirmed["job_run_id"], confirmed["request_identity_sha256"]) == (queued.job_id, identity)
        with executor.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(confirmation._READ, {**pending, "job_id": queued.job_id}).mappings().one() == confirmed
    assert enqueue_settlement_job(generic, scope, obligation, identity) == queued
    with admin.connect() as conn:
        assert conn.execute(chain._CHAIN, keys).one() == (
            "CONFIRMED", "PENDING_T1", queued.job_id, ["CREATED", "ENQUEUE_CONFIRMED"], prior_effects, 1,
        )
    return queued


def _complete_native_policy_buy(
    admin: Engine, app: Engine, dedicated: PostgresJobStore, scope: TenantScope, claim: JobClaim, pending: Row,
    monkeypatch: pytest.MonkeyPatch, prior_effects: list[str], *, settlement_ordinal: int,
    knowledge_ordinal: int, p09_terminal_clock: bool,
) -> ShadowSettlementReadback:
    """以已领取的任务执行及恢复一笔 O15，返回原生账本验证结果；提交或读回不符时抛异常。"""
    tenant, obligation = pending["tenant_id"], pending["obligation_id"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID)
    keys: Row = {"tenant_id": tenant, "tenant": tenant, "obligation_id": obligation, "job_id": claim.job_id}

    commit = app.dialect.do_commit
    backends: list[int] = []
    committed: dict[str, tuple[str, ...]] | None = None

    def lose_economic_ack(connection: PoolProxiedConnection) -> None:
        """参数为应用驱动连接。提交后观察独立持久结果，只在首次关闭连接并抛出模拟确认错误。"""
        nonlocal committed
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backends.append(driver.info.backend_pid)
        commit(connection)
        if len(backends) == 1:
            with admin.begin() as observer:
                observer.exec_driver_sql("SET TRANSACTION READ ONLY")
                assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != backends[0]
                assert observer.execute(_JOB_STATE, keys).scalar_one() == "leased"
                o15._assert_committed_settlement(
                    observer, pending, expected_ordinal=settlement_ordinal,
                    expected_knowledge_ordinal=knowledge_ordinal,
                )
                committed = _read_economic_rows(observer, tenant, _ECONOMIC_TABLES)
            driver.close()
            raise OperationalError("synthetic O08 BUY O15 COMMIT acknowledgement loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", lose_economic_ack)
        receipt = execute_claimed_settlement(dedicated, scope, claim)
    assert len(backends) == 3 and backends[0] != backends[1] and committed is not None
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result is not None
    assert read_completed_settlement_job(
        dedicated, scope, job_id=claim.job_id, attempt_id=claim.attempt_id,
        fence=claim.lease.fence, result=receipt.result,
    ) == receipt
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.execute(_JOB_STATE, keys).scalar_one() == "succeeded"
        assert _read_economic_rows(observer, tenant, _ECONOMIC_TABLES) == committed
        retained = _read_native_policy_buy(
            observer, pending, claim.job_id, prior_effects,
            settlement_ordinal=settlement_ordinal, p09_terminal_clock=p09_terminal_clock,
        )
        assert retained.knowledge_ordinal == knowledge_ordinal
        result = loads(receipt.result.canonical_bytes)
        assert result["economic_commit_sha256"] == retained.economic_commit_sha256
        assert result["ledger_transaction_id"] == str(retained.ledger_transaction_id)
        assert result["event_sha256"] == retained.settlement_event_sha256
        assert result["knowledge_commit_sha256"] == retained.knowledge_commit_sha256
    return retained



def _read_native_policy_buy(
    observer: Connection, pending: Row, job_id: UUID, prior_effects: list[str], *,
    settlement_ordinal: int, p09_terminal_clock: bool,
) -> ShadowSettlementReadback:
    """从独立只读连接校验实际 Job 对应的原生结算谱系，返回账本结果。键或前史不符时抛断言。"""
    tenant, obligation = pending["tenant_id"], pending["obligation_id"]
    due, deadline = pending["original_available_at"], pending["deadline_at"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID)
    assert isinstance(due, datetime) and isinstance(deadline, datetime)
    keys: Row = {"tenant_id": tenant, "tenant": tenant, "obligation_id": obligation, "job_id": job_id}
    assert observer.execute(chain._CHECKPOINT, pending).one() == ("SETTLED", None, None, None, None, None)
    assert observer.execute(chain._CHAIN, keys).one() == (
        "CONFIRMED", "SETTLED", job_id, ["CREATED", "ENQUEUE_CONFIRMED", "DUE", "SETTLED"],
        [*prior_effects, "SETTLEMENT"], 1,
    )
    if p09_terminal_clock:
        v6._tenant(observer, keys)
        observer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    retained = read_shadow_settlement(observer, tenant, obligation)
    if p09_terminal_clock:
        observer.exec_driver_sql("RESET ROLE")
    assert (retained.portfolio_id, retained.unit_id) == (pending["portfolio_id"], pending["unit_id"])
    assert (retained.arm_code, retained.economic_ordinal) == (pending["arm_code"], settlement_ordinal)
    assert retained.quantity == pending["quantity"] and due <= retained.settled_at < deadline
    assert observer.execute(_VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
    return retained
