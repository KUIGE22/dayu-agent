"""通过原应用入口验证 SELL 准入和经济、Job 两次提交确认恢复。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from json import loads
from secrets import token_hex, token_urlsafe
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import OperationalError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    JobEnqueueRequest,
    JobLeaseLostError,
    JobStateConflictError,
    build_canonical_document,
)
from dayu.investment.storage._shadow_execution_runtime import (
    complete_shadow_execution_job,
    execute_claimed_shadow_request,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_checkpoint_progression as q48
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_staged_late_no_send as staged
from tests.integration.investment import test_b0_staged_sell_admission_commit as commit
from tests.integration.investment import test_b0_staged_sell_admission_resources as resource
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PINS = (
    ("sell-protected-admission-source.sql", "88076a2d2f39e759f006d171a9e50834b9996c345107c95eb6e77ab64e101a52"),
    ("sell-protected-admission-checkpoint.sql", "a5d47a465cfe89de01670b124d4dd154493a64de41944f7a32d4da4223f34610"),
    ("sell-protected-admission-job.sql", "a69d55c9fceeeae6d952f32684e6761f584b0f0994dda5fc58c998c46662ebe3"),
    ("sell-protected-admission-deployment.sql", "fd7904bfe6780b702e3a3166422167ec3bb4bf257b6bdef0f8ad2742c1b95d4c"),
)
_RECEIPTS = "dayu_shadow_execution.sell_admission_job_receipts_v1"
_WORKER = "synthetic-protected-sell"
_PROFILE = text("SELECT dayu_shadow_execution._verify_sell_admission_deployment_v1()")
_ENTRY = text("SELECT 'dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure::oid")


def _install(conn: Connection) -> str:
    """安装冻结物理守卫和 SELL 部署，并核对原公开入口 OID。"""
    original = conn.execute(_ENTRY).scalar_one()
    commit._install(conn)
    if conn.exec_driver_sql("SELECT to_regprocedure('dayu_platform.guard_q048_storage_v1()')").scalar_one() is None:
        guard = archive._archived_sql(q48._ARCHIVED_STORAGE_GUARD, q48._ARCHIVED_STORAGE_GUARD_SHA)
        conn.exec_driver_sql(guard.decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        ALTER FUNCTION dayu_platform.guard_q048_storage_v1() OWNER TO dayu_platform_function_owner;
        REVOKE ALL ON FUNCTION dayu_platform.guard_q048_storage_v1()
        FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
        CREATE TRIGGER tr_q048_storage_v1 BEFORE UPDATE OR DELETE
        ON dayu_platform.unit_arm_continuation_checkpoints
        FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1()
    """, execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints
        ENABLE ALWAYS TRIGGER tr_q048_storage_v1
    """)
    for filename, pin in _PINS:
        staged._install_candidate(conn, filename, pin)
    assert conn.execute(_ENTRY).scalar_one() == original
    body = conn.execute(_PROFILE).scalar_one()
    assert isinstance(body, str) and len(body) == 64
    return body


def _sell_sources(
    conn: Connection, risk: Row, tenant: UUID, body: str, *, next_open: datetime,
) -> tuple[dict[str, JsonValue], tuple[dict[str, JsonValue], ...]]:
    """为 SELL 新窗封存原报价、日历、可交易性工件及其来源原文。"""
    calendar = sources._artifact(conn, tenant, sources._CALENDAR_SCHEMA, codec._canonical({
        "schema": "investment.shadow-market-calendar.v1", "timezone": "UTC",
        "days": [
            {"market_date": stamp.date().isoformat(), "open_pg_us": codec._epoch_microseconds(stamp)}
            for stamp in (sources._STAMP, next_open)
        ],
    }))
    instrument = sources._artifact(conn, tenant, sources._INSTRUMENT_SCHEMA, b'{"fixture":"sell-instrument"}')
    timezone = sources._artifact(conn, tenant, sources._TIMEZONE_SCHEMA, b'{"fixture":"UTC"}')
    quote, knowledge, selected, _ = sources._market_artifact(conn, tenant, risk, instrument, calendar, timezone)
    assert selected["price_minor"] == resource._PRICE
    trading, carrier, _ = sources._tradability_artifact(conn, tenant, risk, knowledge, tradable=True, bad_slice=False)
    sources._bind_snapshot_sources(conn, risk, quote, calendar)
    document, _ = config._config(tenant, [quote, trading, calendar])
    producer, window = document["producer"], knowledge["window"]
    assert isinstance(producer, dict) and isinstance(window, dict)
    document["producer"] = {**producer, "body_sha256": body}
    document["window"] = {**window, "knowledge_cutoff": market._CUT}
    return document, (quote, trading, calendar, instrument, timezone, carrier)


def _activate(
    admin: Engine, tenant: UUID, body: str, document: dict[str, JsonValue],
    sources_to_approve: tuple[dict[str, JsonValue], ...], monkeypatch: pytest.MonkeyPatch,
) -> str:
    """使用独立登录发布已审批 SELL 配置并通过原 CAS 激活。"""
    with monkeypatch.context() as patch:
        patch.setattr(config, "_BODY", body)
        with binding._publisher_engine(admin) as (publisher, login):
            with admin.begin() as conn:
                release = binding._release(conn, tenant, login, document, version=2)
                digest = release["config_hash"]
                assert isinstance(digest, str)
                for source in sources_to_approve:
                    sources._approve(conn, tenant, digest, source)
            with publisher.begin() as conn:
                binding._scope_publisher(conn, release)
                conn.execute(binding._PUBLISH, release).one()
                conn.execute(binding._ACTIVATE, binding._activate_params(release, expected=(1, 1, 1))).one()
    return digest


def _start_sell_job(
    app: Engine, store: PostgresJobStore, scope: TenantScope, buy_request: Row, sell: Row,
) -> Row:
    """沿用同租户原用户与 Job 定义，从真实队列生成新请求 Job。"""
    request = uuid4()
    proposal, version, proposal_sha = sell["proposal_id"], sell["proposal_version"], sell["proposal_sha256"]
    assert isinstance(proposal, UUID) and isinstance(version, int) and isinstance(proposal_sha, str)
    payload = build_canonical_document(
        {"proposal_id": str(proposal), "proposal_version": version, "proposal_sha256": proposal_sha,
         "request_id": str(request), "schema_version": 1},
        schema_name=v6._DESCRIPTOR.payload_schema_name, schema_version=v6._DESCRIPTOR.payload_schema_version,
    )
    session, tenant_id = store._session(scope)
    with session:
        # 原 v6 要求 Job 创建时间与首次 available_at 相同。沿用原入队 writer 的事务时钟。
        stamp = session.execute(text("SELECT pg_catalog.transaction_timestamp()")).scalar_one()
        assert isinstance(stamp, datetime)
        job = store._enqueue_in_session(session, tenant_id, JobEnqueueRequest(
            v6._DESCRIPTOR, f"shadow-execution/v1/{request}", payload, stamp, stamp + timedelta(seconds=119),
        ), payload)
        session.commit()
    args: Row = {
        **buy_request, "request": request, "job": job.job_id, "proposal": proposal,
        "proposal_version": version, "proposal_sha": proposal_sha,
    }
    v6._assert_rejected(app, v6._ISSUE, {**args, "bearer": token_urlsafe(32).encode()}, "42501", "SHADOW_AUTHORIZATION_DENIED")
    with app.begin() as conn:
        v6._tenant(conn, args)
        assert conn.execute(v6._ISSUE, args).scalar_one() == request
        assert conn.execute(v6._LOOKUP, args).scalar_one() == request
        assert conn.execute(v6._ISSUE, args).scalar_one() == request
    return args


def _job_receipts(admin: Engine, params: Row) -> tuple[Row, ...]:
    """以独立后台读取精确请求的持久生产者回执。"""
    with admin.connect() as conn:
        return tuple(dict(r) for r in conn.execute(text(f"""
            SELECT r.* FROM {_RECEIPTS} r WHERE (r.tenant_id,r.request_id)=(:tenant,:request)
        """), params).mappings())


@contextmanager
def _lose_ack(app: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """测试通过 app 自有连接提交成功后只断开第一次连接。"""
    pids: list[int] = []
    real_commit = app.dialect.do_commit

    def commit_then_drop(connection: PoolProxiedConnection) -> None:
        """使用实际服务器提交并丢失第一次客户端确认。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        real_commit(connection)
        pids.append(pid)
        if len(pids) == 1:
            driver.close()
            raise OperationalError("synthetic protected SELL commit acknowledgement loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", commit_then_drop)
        yield pids


def _verify_economics(
    conn: Connection, obligation: Row, params: Row, cash: Row, lot: Row, fee: int,
    document: dict[str, JsonValue],
) -> None:
    """核对原 G04 账本、真实 Q48、预留成员、Q74 和返回锚。"""
    v6._tenant(conn, params)
    effect, = commit._read_rows(conn, "execution_effect_bundles", params, "effect_ordinal")
    admission, = commit._read_rows(conn, "shadow_admission_receipts", params, "admission_id")
    assert (effect["effect_kind"], effect["effect_ordinal"], effect["economic_commit_ordinal"]) == ("ADMISSION", 0, 5)
    assert (admission["side"], admission["ordered_quantity"], admission["expected_reservation_member_count"]) == (
        "SELL", resource._QUANTITY, 2,
    )
    anchors = commit._read_new_anchors(conn, params, effect)
    assert sorted(str(row["subject_kind"]) for row in anchors) == [
        "ECONOMIC_COMMIT", "LOT", *(["RESERVATION"] * (1 + bool(fee))),
    ]
    commit._verify_order(conn, params, effect, admission)
    reservations = commit._verify_reservations(conn, params, effect, admission, anchors, fee)
    commit._verify_ledger(conn, effect, reservations, fee)
    portfolio_after, cash_after, lot_after, _ = resource._source_rows(conn, obligation)
    assert portfolio_after["head_economic_commit_ordinal"] == 5
    assert lot_after["settled_quantity"] == lot["settled_quantity"]
    assert lot_after["reserved_quantity"] == resource._QUANTITY and lot_after["row_version"] == int(str(lot["row_version"])) + 1
    if fee:
        assert cash_after["balance_minor"] == cash["balance_minor"]
        assert int(str(cash_after["reserved_minor"])) == int(str(cash["reserved_minor"])) + fee
    else:
        assert cash_after == cash
    checkpoint, = commit._read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
    assert (checkpoint["state"], checkpoint["row_version"], checkpoint["checkpoint_version"]) == ("PROPOSAL_INCLUDED", 2, 1)
    assert conn.execute(text("""
        SELECT dayu_platform._normal_settlement_q048_hash_v1_internal(c)
        FROM dayu_platform.unit_arm_continuation_checkpoints c WHERE c.checkpoint_id=:checkpoint_id
    """), checkpoint).scalar_one() == checkpoint["checkpoint_sha256"]
    effects, transactions = document["effects"], document["transactions"]
    assert isinstance(effects, list) and isinstance(transactions, list)
    reference, = effects
    assert isinstance(reference, dict) and reference["economic_commit_ordinal"] == 5
    assert (reference["effect_id"], reference["effect_version"], reference["effect_sha256"]) == (
        str(effect["execution_effect_bundle_id"]), effect["effect_bundle_version"], effect["effect_bundle_sha256"],
    )
    for key in commit._ECONOMIC:
        assert reference[key] == effect[key]
    exact_transactions = conn.execute(text("""
        SELECT t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,
            t.economic_commit_ordinal,t.economic_transaction_ordinal
        FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
            = (:tenant_id,:execution_effect_bundle_id,:effect_bundle_version,:effect_bundle_sha256)
        ORDER BY t.economic_transaction_ordinal
    """), effect).mappings().all()
    assert len(transactions) == len(exact_transactions) == 1 + bool(fee)
    assert transactions == [{**row, "ledger_transaction_id": str(row["ledger_transaction_id"])} for row in exact_transactions]


@pytest.mark.parametrize("fixed_minor", (0, 3), ids=("zero-fee", "positive-fee"))
def test_original_v6_sell_admission_requires_live_claim_and_recovers_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    fixed_minor: int,
) -> None:
    """真实 BUY 结算后，以原 app 请求、原领取和受审 SELL 生产组完成原生准入。"""
    admin, app = shadow_v6_candidate_pg
    monkeypatch.setattr(buy.settlement, "_DUE_LEAD", timedelta(seconds=18))
    monkeypatch.setattr(buy, "_seed_cut_source", partial(resource._seed_sell_policy, fixed_minor))
    buy._install_lanes(admin)
    with admin.begin() as conn:
        body = _install(conn)
    obligation, original = buy._fill_buy(admin, app, monkeypatch)
    buy._settle_buy(admin, app, obligation, original)
    tenant = original["tenant"]
    assert isinstance(tenant, UUID)
    fee = resource._fixed_fee(fixed_minor)
    with admin.begin() as conn:
        v6._tenant(conn, original)
        portfolio, cash, lot, projection = resource._source_rows(conn, obligation)
        assert (portfolio["head_economic_commit_ordinal"], lot["settled_quantity"], projection["economic_commit_ordinal"]) == (
            4, resource._QUANTITY, 4,
        )
        current = conn.execute(text(f"""
            SELECT sum(t.settled_quantity) FROM dayu_platform.shadow_position_lots t
            WHERE {resource._SCOPE} AND t.security_id=:security_id
        """), obligation).scalar_one()
        assert isinstance(current, Decimal) and current == int(current) and current > resource._QUANTITY
        risk = resource._seed_sell_risk(conn, portfolio, lot, int(current), fee, monkeypatch)
        proposal_sha = c0._seal_fixture(conn, risk)
        retained = dict(conn.execute(text("""
            SELECT v.* FROM dayu_platform.risk_verdicts v
            WHERE (v.tenant_id,v.proposal_id,v.proposal_version,v.proposal_sha256)
                 =(:tenant_id,:proposal_id,:proposal_version,:proposal_sha)
        """), {**risk, "proposal_sha": proposal_sha}).mappings().one())
        risk = {**risk, **retained}
        assert all(risk[key] == lot[key] for key in (*resource.genesis._IDENTITY, "security_id"))
        assert lot["currency"] == portfolio["base_currency"]
        assert int(str(lot["settled_quantity"])) - int(str(lot["reserved_quantity"])) >= -int(str(risk["accepted_delta_quantity"]))
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        document, approved_sources = _sell_sources(conn, risk, tenant, body, next_open=stamp + timedelta(days=1))
    config_sha = _activate(admin, tenant, body, document, approved_sources, monkeypatch)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    sessions = create_platform_session_factory(app)
    generic = PostgresJobStore(sessions)
    args = _start_sell_job(app, generic, scope, original, risk)
    assert generic.claim(scope, _WORKER) is None
    store = PostgresJobStore(sessions, shadow_execution_only=True)
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == args["job"] and claim.definition_id == original["definition"]
    params = {**args, **resource._arguments(risk, portfolio, cash, projection, commit._parent_key(risk))}
    before = resource._snapshot(admin, obligation)
    with admin.connect() as conn:
        assert not commit._read_rows(conn, "unit_arm_continuation_checkpoints", params, "checkpoint_version")
    assert not _job_receipts(admin, params)
    with pytest.raises(JobLeaseLostError, match="SHADOW_CLAIM_LOST"):
        execute_claimed_shadow_request(store, scope, replace(claim, lease=replace(claim.lease, raw_token=token_hex(32))))
    assert resource._snapshot(admin, obligation) == before and not _job_receipts(admin, params)

    with _lose_ack(app, monkeypatch) as commits:
        result = execute_claimed_shadow_request(store, scope, claim)
    assert result.replayed and len(commits) == 2 and commits[0] != commits[1]
    parsed = loads(result.document.canonical_bytes)
    assert (parsed["request_id"], parsed["job_run_id"], parsed["proposal_sha256"]) == (
        str(args["request"]), str(claim.job_id), proposal_sha,
    )
    retained_job, = _job_receipts(admin, params)
    assert (retained_job["config_version"], retained_job["config_hash"], retained_job["result_sha256"]) == (
        2, config_sha, result.document.sha256,
    )
    v6._assert_rejected(admin, text(f"""
        UPDATE {_RECEIPTS} SET result_sha256=result_sha256
        WHERE (tenant_id,request_id)=(:tenant,:request)
    """), params, "55000", "SHADOW_REQUEST_IMMUTABLE")
    after = resource._snapshot(admin, obligation)
    for relation in ("shadow_fills", "shadow_fee_accruals", "shadow_settlement_obligations"):
        assert after[relation] == before[relation]
    with admin.begin() as conn:
        _verify_economics(conn, obligation, params, cash, lot, fee, parsed)
        assert conn.execute(text("""
            SELECT config_version FROM dayu_fill_control.request_config_binding_v1
            WHERE (tenant_id,request_id)=(:tenant,:request)
        """), original).scalar_one() == 1
    with _lose_ack(app, monkeypatch) as commits:
        receipt = complete_shadow_execution_job(store, scope, claim, result)
    assert len(commits) == 1 and receipt.outcome is AttemptReceiptOutcome.SUCCEEDED
    assert (receipt.attempt_id, receipt.job_id, receipt.result) == (claim.attempt_id, claim.job_id, result.document)
    assert complete_shadow_execution_job(store, scope, claim, result) == receipt
    with pytest.raises(JobLeaseLostError, match="SHADOW_CLAIM_LOST"):
        execute_claimed_shadow_request(store, scope, claim)
    duplicate = _start_sell_job(app, generic, scope, original, risk)
    duplicate_claim = store.claim(scope, _WORKER)
    assert duplicate_claim is not None and duplicate_claim.job_id == duplicate["job"]
    with pytest.raises(JobStateConflictError, match="SHADOW_REQUEST_CONFLICT"):
        execute_claimed_shadow_request(store, scope, duplicate_claim)
    assert not _job_receipts(admin, duplicate)
    assert _job_receipts(admin, params) == (retained_job,)
    assert resource._snapshot(admin, obligation) == after
