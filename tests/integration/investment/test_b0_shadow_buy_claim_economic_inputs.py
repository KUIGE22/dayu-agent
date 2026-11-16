"""在真实合成 BUY 领取下核对原 R19 费用和开仓资金。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from json import dumps
from pathlib import Path
from queue import Queue
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import o15_admission_history as admission
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_fee_math as fees
from tests.integration.investment import test_b0_shadow_buy_market_fee as market_fee
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o15_fill_manifest import (
    _ECONOMIC as _ECONOMIC_TRIPLE,
    _INSERT_OPENING,
    _INSERT_OPENING_POSTINGS,
    _TX,
    seed_opening_cash_ledger,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_PLAN = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_ECONOMIC_SOURCE = _PLAN / "buy-claim-economic-inputs.sql"
_ECONOMIC_SHA = "a543703d43f5334e9cfd28af36e875ec66da7924662d8446788dbd62d0276f71"
_FUNDING_SOURCE = _PLAN / "buy-opening-funding-preflight.sql"
_FUNDING_SHA = "267f291bbb87bc3553c088001f96083aafd58f3ab1f7f6402813ca655aae460f"
_SCHEMA = "dayu_shadow_execution"
_ECONOMIC = "_read_buy_claim_economic_inputs_v1"
_FUNDING = "_read_locked_buy_funding_v1"
_ARGS = "(uuid,uuid,uuid,uuid,bigint,text)"
_WORKER = "synthetic-buy-economic-inputs"
_POLICY = text("""
    SELECT p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.fee_tax_slippage_sha256
    FROM dayu_platform.trade_proposals q
    JOIN dayu_platform.baseline_allocation_batches b
      ON (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
       = (q.tenant_id,q.baseline_allocation_batch_id,q.baseline_version,q.baseline_sha256)
    JOIN dayu_platform.trade_proposal_lines l
      ON (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256)
       = (q.tenant_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
    JOIN dayu_platform.quant_experiment_units u
      ON (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(l.tenant_id,l.unit_id,l.unit_version,l.unit_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (b.tenant_id,b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
     AND (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    WHERE (q.tenant_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
        = (:tenant,:proposal,:proposal_version,:proposal_sha)
""")


def _install(admin: Engine) -> None:
    """装入固定 preflight、市场和资金候选，核对私有函数执行权限。

    Args:
        admin: 隔离 PostgreSQL 管理员引擎。
    Returns:
        无。
    Raises:
        AssertionError: 固定 SHA 或 ACL 不匹配。
        DBAPIError: 安装 SQL 或目录查询失败。
    """
    preflight._install(admin)
    with admin.begin() as conn:
        for path, digest in (
            (market._SQL, market._SQL_SHA), (_ECONOMIC_SOURCE, _ECONOMIC_SHA), (_FUNDING_SOURCE, _FUNDING_SHA),
        ):
            conn.exec_driver_sql(_pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        for name in (_ECONOMIC, _FUNDING):
            assert conn.execute(text("""
                SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.provolatile,
                       ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                             WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
                FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
            """), {"signature": f"{_SCHEMA}.{name}{_ARGS}"}).one() == (v6._OWNER, True, "v", [])


def _seed_market_and_funding(conn: Connection, proposal: Row, *, balance: int) -> str:
    """为合成请求提供正式格式的 O44 开仓头及原生 OPENING 账本。

    Args:
        conn: 尚未签发请求的隔离管理事务。
        proposal: 同一组合的合成提案源。
        balance: 合成期初余额。
    Returns:
        与真实 Job 请求绑定的 C0 提案摘要。
    Raises:
        AssertionError: 合成父链与原 O44 规划不一致。
        DBAPIError: 实体约束或原生函数拒绝。
    """
    digest = market_fee._seed_market_fee(conn, proposal)
    _seed_opening_funding(conn, proposal, balance=balance)
    return digest


def _seed_opening_funding(conn: Connection, proposal: Row, *, balance: int) -> None:
    """在隔离事务为已持久化的提案组合创建原 O44 开仓链和合成开仓账本。"""
    portfolio: Row = dict(conn.execute(text("""
        SELECT p.* FROM dayu_platform.shadow_portfolios p
        JOIN dayu_platform.trade_proposals q USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256
        )
        WHERE (q.tenant_id,q.proposal_id,q.proposal_version) = (:tenant_id,:proposal_id,:proposal_version)
    """), proposal).mappings().one())
    seed_opening_for_portfolio(conn, portfolio, balance=balance)


def seed_opening_for_portfolio(
    conn: Connection, portfolio: Row, *, balance: int, opening_time: datetime | None = None,
    cash_account_id: UUID | None = None, cash_transaction_id: UUID | None = None,
    lot_transactions: tuple[tuple[UUID, UUID], ...] | None = None,
    opening_manifests: tuple[bytes, bytes] | None = None,
) -> None:
    """沿原 O44/O14 写合成开仓。参数为组合、余额、时间、资源 ID 及可选两段业务原字节。

    无返回值。原生开仓或账本约束不符时抛异常。
    """
    genesis_override: Row = {}
    opening_override: Row = {}
    if opening_time is not None:
        assert isinstance(origin := portfolio["created_at"], datetime) and origin <= opening_time
        genesis_override["operation_time"] = origin
        opening_override["operation_time"] = opening_time
    if opening_manifests is not None:
        genesis_override["manifest"], opening_override["manifest"] = opening_manifests
    # 仅移除准备夹具的结构占位行。Q15 外键延迟到提交，以便 O44 写入真实替代行。
    plan = dict(conn.execute(
        runtime._PLAN, {**portfolio, **runtime._GENESIS.params(), **genesis_override},
    ).mappings().one())
    updated = {**portfolio, **{head: plan[key] for head, key in zip(genesis._HEAD, genesis._AUTHORITY, strict=True)}}
    conn.execute(runtime._SET_HEAD, updated)
    assert conn.execute(text("""
        DELETE FROM dayu_platform.shadow_projection_receipts
        WHERE (tenant_id,portfolio_id,authority_commit_ordinal,authority_commit_sha256)
            = (:tenant_id,:portfolio_id,0,:head_economic_commit_sha256)
        RETURNING projection_receipt_id
    """), portfolio).scalar_one() is not None
    assert runtime._append(conn, updated, runtime._GENESIS, overrides=genesis_override) == plan
    opened, opening = runtime._advance(conn, updated, runtime._OPENING, overrides=opening_override)
    cash = admission.seed_cash(conn, opened, created_at=opening_time, account_id=cash_account_id)
    if balance != cash["balance_minor"]:
        cash["balance_minor"] = balance
        assert conn.execute(text("""
            UPDATE dayu_platform.shadow_cash_accounts SET balance_minor=:balance_minor
            WHERE (tenant_id,cash_account_id)=(:tenant_id,:cash_account_id)
            RETURNING cash_account_id
        """), cash).scalar_one() == cash["cash_account_id"]
    seed_opening_cash_ledger(conn, opening, cash, transaction_id=cash_transaction_id)
    if lot_transactions is None:
        _seed_opening_position(conn, opening, opened)
    else:
        for ordinal, (lot_id, transaction_id) in enumerate(lot_transactions, 1):
            _seed_opening_position(conn, opening, opened, lot_id=lot_id, transaction_id=transaction_id, ordinal=ordinal)


def _seed_opening_position(
    conn: Connection, authority: Row, portfolio: Row, *, transaction_id: UUID | None = None,
    lot_id: UUID | None = None, ordinal: int = 1,
) -> None:
    """为合成 Q17 写原生 OPENING_POSITION 的借贷分录。

    Args:
        conn: 隔离管理员写入事务。
        authority: 原 O44 OPENING 权威。
        portfolio: 同一 Q15 已推进头。
        transaction_id: 清单首写时声明的可选同一原生分录身份。
        lot_id: 明确匹配的开仓批次，省略时要求只有一批。
        ordinal: 从现金分录后的第一笔起递增的原生分录序号。
    Returns:
        无。
    Raises:
        DBAPIError: 持久头、持仓或分录的原生校验失败。
    """
    lot: Row = dict(conn.execute(text("""
        SELECT * FROM dayu_platform.shadow_position_lots
        WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
            = (:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256) AND creation_origin='OPENING'
          AND (CAST(:opening_lot AS uuid) IS NULL OR lot_id=CAST(:opening_lot AS uuid))
    """), {**portfolio, "opening_lot": lot_id}).mappings().one())
    amount = lot["quantity"]
    transaction: Row = {
        **admission.fields(portfolio, genesis._IDENTITY), **admission.fields(authority, _ECONOMIC_TRIPLE),
        "ledger_transaction_id": uuid4() if transaction_id is None else transaction_id,
        "transaction_version": 1, "economic_transaction_ordinal": ordinal,
        "transaction_kind": "OPENING", "transaction_amount_minor": amount, "security_id": lot["security_id"],
        "currency": lot["currency"], "created_at": authority["created_at"],
    }
    common = admission.fields(transaction, (*genesis._IDENTITY, *_TX, "security_id", "currency", "created_at"))
    debit: Row = {
        **common, "posting_ordinal": 0, "account_kind": "POSITION_AVAILABLE", "position_lot_id": lot["lot_id"],
        "position_security_id": lot["security_id"], "position_lot_creation_sha256": lot["lot_creation_sha256"],
        "debit": amount, "credit": 0,
    }
    credit: Row = {
        **common, "posting_ordinal": 1, "account_kind": "SYSTEM_EQUITY", "system_account_code": "OPENING_EQUITY",
        "debit": 0, "credit": amount,
    }
    tx, postings = admission.build_ledger_hashes(conn, transaction, (debit, credit), "OPENING", "OPENING_POSITION")
    conn.execute(_INSERT_OPENING, {"tx": dumps(tx, default=str)})
    conn.execute(_INSERT_OPENING_POSTINGS, {"postings": dumps(postings, default=str)})
    conn.execute(text("""
        SELECT dayu_platform._ledger_original_relations_v2(:tenant_id,:ledger_transaction_id,:transaction_version)
    """), tx)


def _issued_claim(admin: Engine, app: Engine, balance: int) -> tuple[Row, UUID]:
    """以真实应用角色签发请求并用原 JobStore 领取。

    Args:
        admin: 隔离管理引擎。
        app: 受限应用引擎。
        balance: 真实开仓账本使用的合成余额。
    Returns:
        原请求与实际租约参数，以及可撤销权限 ID。
    Raises:
        AssertionError: 请求签发或领取结果不一致。
        DBAPIError: PostgreSQL 拒绝真实签发或领取。
    """
    params, role_permission = v6._seed_request(admin, seal_fixture=partial(_seed_market_and_funding, balance=balance))
    tenant = params["tenant"]
    assert isinstance(tenant, UUID)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=_WORKER).to_scope()
    claim = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True).claim(scope, _WORKER)
    assert claim is not None and claim.job_id == params["job"] and claim.descriptor == v6._DESCRIPTOR
    return {**params, "attempt": claim.attempt_id, "fence": claim.lease.fence,
            "lease_token": claim.lease.raw_token}, role_permission


def _install_bridge(conn: Connection, name: str) -> None:
    """临时通过合成 app 会话进入私有函数，保留真实 claim 认证。

    Args:
        conn: 隔离管理连接。
        name: 两个候选私有函数之一。
    Returns:
        无。
    Raises:
        AssertionError: 名称超出测试候选。
        DBAPIError: 临时入口创建失败。
    """
    assert name in (_ECONOMIC, _FUNDING)
    bridge = f"{_SCHEMA}._fixture{name}"
    conn.exec_driver_sql(f"""
        CREATE FUNCTION {bridge}{_ARGS} RETURNS SETOF jsonb
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
        AS $$ SELECT pg_catalog.to_jsonb(r) FROM {_SCHEMA}.{name}($1,$2,$3,$4,$5,$6) AS r $$;
        ALTER FUNCTION {bridge}{_ARGS} OWNER TO {v6._OWNER};
        REVOKE ALL ON FUNCTION {bridge}{_ARGS} FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION {bridge}{_ARGS} TO dayu_platform_app;
    """, execution_options=archive._NO_PARAMETERS)


def _funding_waiter(app: Engine, funding: TextClause, params: Row, backends: Queue[int]) -> None:
    """调用受保护资金读取，向观察者报告实际 PG 后端。

    Args:
        app: 受限应用引擎。
        funding: 本次隔离测试的资金桥接入口。
        params: 原请求、真实领取和租户的绑定值。
        backends: 与持锁测试共享的后端号队列。
    Returns:
        无。
    Raises:
        DBAPIError: 资金读取被拒绝。
    """
    with app.begin() as conn:
        v6._tenant(conn, params)
        conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        assert isinstance(pid, int)
        backends.put(pid)
        conn.execute(funding, params).one()


def _assert_revoke_during_q15_wait(
    admin: Engine, app: Engine, funding: TextClause, params: Row, permission: UUID,
) -> None:
    """在资金读取确实等 Q15 行锁后撤销请求 actor 的原授权。

    Args:
        admin: 隔离管理员引擎，使用独立持锁、观察、撤销连接。
        app: 实际受限应用引擎。
        funding: 资金桥接入口。
        params: 原真实领取参数。
        permission: 原角色授权行。
    Returns:
        无。
    Raises:
        AssertionError: 未发生实际等待，或撤权未阻断资金结果。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    backends: Queue[int] = Queue()
    blocking = text("SELECT :locker = ANY(pg_catalog.pg_blocking_pids(:waiting))")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with admin.begin() as locker, admin.connect() as observer:
            locker.execute(text("""
                SELECT p.portfolio_id FROM dayu_platform.shadow_portfolios p
                JOIN dayu_platform.trade_proposals q USING (
                    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256
                )
                WHERE (q.tenant_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
                    = (:tenant,:proposal,:proposal_version,:proposal_sha)
                FOR UPDATE OF p
            """), params).scalar_one()
            locker_pid = locker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            result = pool.submit(_funding_waiter, app, funding, params, backends)
            pids = {"locker": locker_pid, "waiting": backends.get(timeout=v6._LOCK_WAIT_SECONDS)}
            deadline = monotonic() + v6._LOCK_WAIT_SECONDS
            while observer.execute(blocking, pids).scalar_one() is not True:
                assert not result.done() and monotonic() < deadline, "资金读取未等待实际 Q15 锁"
                sleep(0.02)
            v6._revoke_permission(admin, permission)
            assert observer.execute(blocking, pids).scalar_one() is True
        with pytest.raises(DBAPIError) as rejected:
            result.result(timeout=v6._LOCK_WAIT_SECONDS)
        v6.runtime._assert_rejection(rejected.value, "42501", "SHADOW_AUTHORIZATION_DENIED")


@pytest.mark.parametrize("balance", (1000, 200), ids=("funded", "insufficient-funding"))
def test_real_buy_claim_reads_economic_inputs_without_business_writes(
    shadow_v6_candidate_pg: tuple[Engine, Engine], balance: int,
) -> None:
    """核对原生价格、R19 费用、储备上限和开仓资金的真实领取边界。

    Args:
        shadow_v6_candidate_pg: 固定 v6/PostgreSQL 管理和应用引擎。
        balance: 合成期初现金，对应足额或不足。
    Returns:
        无。
    Raises:
        AssertionError: 持久输入、授权或经济表与预期不符。
        DBAPIError: 非预期 PostgreSQL 错误。
    """
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    params, role_permission = _issued_claim(admin, app, balance)
    before = v6._snapshot(admin)
    for name in (_ECONOMIC, _FUNDING):
        v6._assert_rejected(
            app, text(f"SELECT * FROM {_SCHEMA}.{name}({preflight._ARGS})"),
            params, "42501", f"permission denied for function {name}",
        )
    v6._assert_rejected(app, v6._EXECUTE, params, "55000", "SHADOW_PRODUCER_UNAVAILABLE")
    with admin.begin() as conn:
        policy = conn.execute(_POLICY, params).one()
        artifact = conn.execute(market._EXPECTED_ARTIFACT, params).scalar_one()
        for name in (_ECONOMIC, _FUNDING):
            _install_bridge(conn, name)
    read = text(f"SELECT * FROM {_SCHEMA}._fixture{_ECONOMIC}({preflight._ARGS})")
    funding = text(f"SELECT * FROM {_SCHEMA}._fixture{_FUNDING}({preflight._ARGS})")
    cash_account_id: str | None = None
    try:
        with app.begin() as conn:
            v6._tenant(conn, params)
            economic = conn.execute(read, params).scalar_one()
            assert isinstance(economic, dict)
            assert (economic["proposal"]["proposal_sha256"], economic["risk"]["accepted_delta_quantity"]) == (
                params["proposal_sha"], 2,
            )
            assert (economic["policy_snapshot_id"], economic["policy_snapshot_version"],
                    economic["policy_snapshot_sha256"], economic["fee_tax_slippage_sha256"]) == (
                str(policy[0]), *policy[1:],
            )
            assert (economic["market_artifact_sha256"], economic["currency"], economic["quote_price_minor"]) == (
                artifact, "USD", 137,
            )
            assert datetime.fromisoformat(economic["quote_event_at"]) == market._TIMESTAMP
            assert (economic["slippage_ppm"], economic["upper_price_minor"], economic["upper_notional_minor"],
                    economic["cumulative_fee_minor"], economic["reserve_ceiling_minor"]) == (
                fees._SLIPPAGE_PPM, 141, 282, 8, 290,
            )

        if balance >= 290:
            with app.begin() as conn:
                v6._tenant(conn, params)
                funds = conn.execute(funding, params).scalar_one()
                assert isinstance(funds, dict)
                cash_account_id = funds["cash_account_id"]
                assert (funds["cash_balance_minor"], funds["cash_reserved_minor"], funds["reserve_ceiling_minor"],
                        funds["available_cash_minor"], funds["portfolio_economic_ordinal"], funds["cash_row_version"]) == (
                    balance, 0, 290, balance, 1, 0,
                )
        else:
            v6._assert_rejected(app, funding, params, "23514", "SHADOW_BUY_CASH_INSUFFICIENT")

        if balance == 1000:
            assert isinstance(cash_account_id, str)
            token = str(params["lease_token"])
            wrong = ("1" if token.startswith("0") else "0") + token[1:]
            for entry in (read, funding):
                v6._assert_rejected(app, entry, {**params, "lease_token": wrong}, "55000", "SHADOW_CLAIM_LOST")

            policy_key = {"tenant": params["tenant"], "policy": policy[0], "version": policy[1], "digest": policy[2]}
            change = text("""
                UPDATE dayu_platform.quant_policy_snapshots SET fee_tax_slippage_sha256=:fee
                WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                    = (:tenant,:policy,:version,:digest)
                RETURNING fee_tax_slippage_sha256
            """)
            with admin.begin() as conn:
                assert conn.execute(change, {**policy_key, "fee": "0" * 64}).scalar_one() == "0" * 64
            try:
                for entry in (read, funding):
                    v6._assert_rejected(app, entry, params, "23514", "FEE_CHAIN_CONSTRAINT_VIOLATION")
            finally:
                with admin.begin() as conn:
                    assert conn.execute(change, {**policy_key, "fee": policy[3]}).scalar_one() == policy[3]
            change_cash = text("""
                UPDATE dayu_platform.shadow_cash_accounts SET balance_minor=:balance
                WHERE (tenant_id,cash_account_id)=(:tenant,:cash)
                RETURNING balance_minor
            """)
            cash_key = {"tenant": params["tenant"], "cash": cash_account_id}
            with admin.begin() as conn:
                assert conn.execute(change_cash, {**cash_key, "balance": balance + 1}).scalar_one() == balance + 1
            try:
                v6._assert_rejected(app, funding, params, "23514", "SHADOW_BUY_OPENING_LEDGER_INVALID")
            finally:
                with admin.begin() as conn:
                    assert conn.execute(change_cash, {**cash_key, "balance": balance}).scalar_one() == balance
            _assert_revoke_during_q15_wait(admin, app, funding, params, role_permission)
            for entry in (read, funding):
                v6._assert_rejected(app, entry, params, "42501", "SHADOW_AUTHORIZATION_DENIED")
    finally:
        with admin.begin() as conn:
            for name in (_ECONOMIC, _FUNDING):
                conn.exec_driver_sql(f"DROP FUNCTION {_SCHEMA}._fixture{name}{_ARGS} RESTRICT")
    assert v6._snapshot(admin) == before
