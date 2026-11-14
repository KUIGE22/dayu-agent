"""Q16/Q17 OPENING 与 Q74 LOT 的原 P1 外键和事务见证。

在独占 PG16 直接写合成值。Q66/Q46 后续执行与 Q18 预约外键未装，
无需构造后续状态。资金、摘要、角色和真实 O12/O44 入口不在验证范围。
"""

from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.test_b0_experiment_phase_guards import experiment_phase_pg as experiment_phase_pg
from tests.integration.investment.test_b0_portfolio_genesis_foreign_keys import (
    portfolio_genesis_pg as portfolio_genesis_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).with_name("fixtures") / "q16_q17_opening" / "p1.sql"
_SOURCE_SHA256 = "2ca7875008c8a3c2bd03af6c7ca4c4fd0841e0c281fcf3b8980c7f3126ffd58b"
_CASH = "dayu_platform.shadow_cash_accounts"
_LOT = "dayu_platform.shadow_position_lots"
_TABLES = (genesis._PORTFOLIO, _CASH, _LOT, genesis._RECEIPT)
_IDENTITY_COLUMNS = ", ".join(genesis._IDENTITY)
_SCOPE = " AND ".join(f"c.{name}=:{name}" for name in genesis._IDENTITY)
_READ_OPENING = text(f"""
    SELECT c.cash_account_id, c.balance_minor, c.reserved_minor, c.ledger_cursor, c.creation_origin,
           l.lot_id, l.security_id, l.quantity, l.settled_quantity, l.reserved_quantity,
           l.unit_cost_minor, l.creation_origin, l.lot_creation_sha256, l.projection_sha256,
           r.projection_receipt_id, r.economic_commit_ordinal, r.observed_projection_sha256
    FROM {_CASH} AS c
    JOIN {_LOT} AS l USING ({_IDENTITY_COLUMNS})
    JOIN {genesis._RECEIPT} AS r USING ({_IDENTITY_COLUMNS}, lot_id, lot_creation_sha256)
    JOIN {genesis._PORTFOLIO} AS p USING ({_IDENTITY_COLUMNS})
    WHERE {_SCOPE} AND r.subject_kind='LOT' AND r.lot_security_id=l.security_id
      AND ROW(r.economic_commit_ordinal, r.economic_manifest_root_sha256, r.economic_commit_sha256)
        = ROW(p.head_economic_commit_ordinal, p.head_economic_manifest_root_sha256, p.head_economic_commit_sha256)
""")


@pytest.fixture(scope="module")
def cash_lot_pg(portfolio_genesis_pg: Engine) -> Engine:
    """参数为组合原生引擎。安装已核验的开仓 SQL 后返回同一引擎，摘要或安装失败时抛异常。"""
    content = _SOURCE.read_bytes()
    assert sha256(content).hexdigest() == _SOURCE_SHA256
    with portfolio_genesis_pg.begin() as connection:
        connection.exec_driver_sql(content.decode("utf-8"), execution_options={"no_parameters": True})
    return portfolio_genesis_pg


def _insert_resource(connection: Connection, table: str, row: dict[str, SqlScalar]) -> None:
    """参数为测试连接、资源表和合成行。插入资源，无返回值，表名非法或写入失败时抛异常。"""
    assert table in {_CASH, _LOT}
    columns = ", ".join(row)
    values = ", ".join(
        "CAST(:acquired_market_date AS date)" if name == "acquired_market_date" else f":{name}" for name in row
    )
    connection.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({values})"), row)


def _seed_second_arm(
    engine: Engine, q0: dict[str, SqlScalar], q0_economic: dict[str, SqlScalar], tenant: UUID
) -> tuple[dict[str, SqlScalar], dict[str, SqlScalar], UUID]:
    """参数为引擎、首组组合及其回执和租户。返回第二组合、回执及证券标识，写入失败时抛异常。"""
    experiment = {name: q0[name] for name in genesis._IDENTITY[:4]}
    arm = {**phase._arm(experiment), "arm_code": "A1", "cost_allocation_weight_ppm": 0}
    company, security = uuid4(), uuid4()
    with engine.begin() as connection:
        phase.snapshots._set_tenant(connection, tenant)
        phase._insert(connection, phase._ARMS, arm)
        opening = genesis._typed_artifact(connection, tenant, "opening")
        connection.execute(
            text("INSERT INTO dayu_platform.companies (id, legal_name) VALUES (:id, 'Opening fixture')"),
            {"id": company},
        )
        connection.execute(
            text("""
                INSERT INTO dayu_platform.securities (id, company_id, ticker, exchange_mic, security_type, currency)
                VALUES (:id, :company, :ticker, 'XNYS', 'equity', 'USD')
            """),
            {"id": security, "company": company, "ticker": f"FIXTURE-{security.hex}"},
        )
    root = phase._named_digest("A1-opening-economic-root")
    commit = phase._named_digest("A1-opening-economic-commit")
    portfolio: dict[str, SqlScalar] = {
        **q0,
        **opening,
        "arm_id": arm["arm_id"],
        "arm_code": "A1",
        "portfolio_id": uuid4(),
        "portfolio_sha256": phase._named_digest("A1-opening-portfolio"),
        "opening_manifest_sha256": phase._named_digest("A1-opening-manifest"),
        "head_economic_manifest_root_sha256": root,
        "head_economic_commit_sha256": commit,
    }
    economic: dict[str, SqlScalar] = {
        **q0_economic,
        **{name: portfolio[name] for name in genesis._IDENTITY},
        "projection_receipt_id": uuid4(),
        "economic_manifest_root_sha256": root,
        "economic_commit_sha256": commit,
        "authority_manifest_root_sha256": root,
        "authority_commit_sha256": commit,
    }
    return portfolio, economic, security


def _open_arm(
    connection: Connection,
    portfolio: dict[str, SqlScalar],
    economic: dict[str, SqlScalar],
    security: UUID,
    cash_balance: int,
    lot_quantity: int,
) -> tuple[dict[str, SqlScalar], dict[str, SqlScalar], dict[str, SqlScalar]]:
    """参数为连接、组合、经济回执、证券和开仓数量。返回现金、持仓和观察回执，写入失败时抛异常。"""
    identity = {name: portfolio[name] for name in genesis._IDENTITY}
    opening = {
        **identity,
        "creation_origin": "OPENING",
        "currency": "USD",
        "row_version": 0,
        "created_at": phase._STAMP,
    }
    cash: dict[str, SqlScalar] = {
        **opening,
        "cash_account_id": uuid4(),
        "balance_minor": cash_balance,
        "reserved_minor": 0,
        "ledger_cursor": 0,
        "projection_sha256": phase._named_digest(f"{portfolio['arm_code']}-cash"),
    }
    lot: dict[str, SqlScalar] = {
        **opening,
        "lot_id": uuid4(),
        "security_id": security,
        "acquired_market_date": phase._STAMP.date().isoformat(),
        "quantity": lot_quantity,
        "settled_quantity": lot_quantity,
        "reserved_quantity": 0,
        "unit_cost_minor": 137,
        "lot_creation_sha256": phase._named_digest(f"{portfolio['arm_code']}-lot-created"),
        "projection_sha256": phase._named_digest(f"{portfolio['arm_code']}-lot"),
    }
    observation: dict[str, SqlScalar] = {
        **identity,
        "projection_receipt_id": uuid4(),
        "projection_receipt_version": 1,
        "subject_kind": "LOT",
        "economic_operation_key_sha256": economic["economic_operation_key_sha256"],
        "economic_commit_ordinal": economic["economic_commit_ordinal"],
        "economic_manifest_root_sha256": economic["economic_manifest_root_sha256"],
        "economic_commit_sha256": economic["economic_commit_sha256"],
        "observed_row_version": 0,
        "observed_projection_sha256": lot["projection_sha256"],
        "lot_id": lot["lot_id"],
        "lot_security_id": lot["security_id"],
        "lot_creation_sha256": lot["lot_creation_sha256"],
        "projection_receipt_sha256": phase._named_digest(f"{portfolio['arm_code']}-lot-receipt"),
        "observed_at": phase._STAMP,
        "created_at": phase._STAMP,
    }
    genesis._insert(connection, genesis._PORTFOLIO, portfolio)
    genesis._insert(connection, genesis._RECEIPT, economic)
    _insert_resource(connection, _CASH, cash)
    _insert_resource(connection, _LOT, lot)
    genesis._insert(connection, genesis._RECEIPT, observation)
    return cash, lot, observation


def _count(connection: Connection, tenant: UUID) -> tuple[int, ...]:
    """参数为测试连接和租户。按固定表序返回行数，读取失败时抛异常。"""
    counts = ", ".join(f"(SELECT count(*) FROM {table} WHERE tenant_id=:tenant_id)" for table in _TABLES)
    return tuple(connection.execute(text(f"SELECT {counts}"), {"tenant_id": tenant}).one())


def _assert_readback(
    connection: Connection,
    portfolio: dict[str, SqlScalar],
    cash: dict[str, SqlScalar],
    lot: dict[str, SqlScalar],
    observation: dict[str, SqlScalar],
) -> None:
    """参数为连接、组合、现金、持仓及观察回执。核验持久化关联，无返回值，漂移时抛断言。"""
    assert tuple(connection.execute(_READ_OPENING, portfolio).one()) == (
        cash["cash_account_id"],
        cash["balance_minor"],
        0,
        0,
        "OPENING",
        lot["lot_id"],
        lot["security_id"],
        lot["quantity"],
        lot["quantity"],
        0,
        lot["unit_cost_minor"],
        "OPENING",
        lot["lot_creation_sha256"],
        lot["projection_sha256"],
        observation["projection_receipt_id"],
        0,
        lot["projection_sha256"],
    )


@pytest.mark.parametrize("fail_second_arm", (False, True), ids=("commits-both-arms", "second-arm-rolls-back-all"))
def test_q16_q17_opening_resources_and_q74_lot_commit_atomically(cash_lot_pg: Engine, fail_second_arm: bool) -> None:
    """参数为开仓引擎及第二组合失败标志。核验资源和回执的原子提交，无返回值，漂移时抛断言。"""
    q0, q0_economic = genesis._parents_and_genesis(cash_lot_pg)
    tenant = q0["tenant_id"]
    assert isinstance(tenant, UUID)
    a1, a1_economic, security = _seed_second_arm(cash_lot_pg, q0, q0_economic, tenant)
    a1_rows = None
    with cash_lot_pg.connect() as writer, writer.begin() as transaction:
        phase.snapshots._set_tenant(writer, tenant)
        q0_rows = _open_arm(writer, q0, q0_economic, security, cash_balance=2500, lot_quantity=7)
        assert _count(writer, tenant) == (1, 1, 1, 2)
        with cash_lot_pg.connect() as observer:
            phase.snapshots._set_tenant(observer, tenant)
            assert _count(observer, tenant) == (0, 0, 0, 0)
        if fail_second_arm:
            with pytest.raises(DBAPIError) as rejected:
                _open_arm(writer, a1, a1_economic, security, cash_balance=0, lot_quantity=0)
            cause = rejected.value.orig
            assert isinstance(cause, CheckViolation)
            assert (cause.sqlstate, cause.diag.constraint_name) == ("23514", "ck_q17_inline_01")
            transaction.rollback()
        else:
            a1_rows = _open_arm(writer, a1, a1_economic, security, cash_balance=0, lot_quantity=3)
            q0_cash, q0_lot, q0_observation = q0_rows
            _, a1_lot, _ = a1_rows
            for table, row, id_field, fk in (
                (_CASH, q0_cash, "cash_account_id", "fk_cash_portfolio"),
                (_LOT, q0_lot, "lot_id", "fk_lot_portfolio"),
            ):
                substituted = {**row, id_field: uuid4(), "portfolio_sha256": a1["portfolio_sha256"]}
                with pytest.raises(DBAPIError) as rejected, writer.begin_nested():
                    _insert_resource(writer, table, substituted)
                genesis._assert_fk(rejected.value, fk)
            for substitution in (
                {"lot_creation_sha256": a1_lot["lot_creation_sha256"]},
                {"lot_id": a1_lot["lot_id"], "lot_creation_sha256": a1_lot["lot_creation_sha256"]},
            ):
                with pytest.raises(DBAPIError) as rejected, writer.begin_nested():
                    genesis._insert(
                        writer, genesis._RECEIPT, {**q0_observation, **substitution, "projection_receipt_id": uuid4()}
                    )
                genesis._assert_fk(rejected.value, "fk_projection_lot_creation")
            assert _count(writer, tenant) == (2, 2, 2, 4)
            with cash_lot_pg.connect() as observer:
                phase.snapshots._set_tenant(observer, tenant)
                assert _count(observer, tenant) == (0, 0, 0, 0)

    with cash_lot_pg.connect() as observer:
        phase.snapshots._set_tenant(observer, tenant)
        if fail_second_arm:
            assert _count(observer, tenant) == (0, 0, 0, 0)
        else:
            assert a1_rows is not None
            assert _count(observer, tenant) == (2, 2, 2, 4)
            _assert_readback(observer, q0, *q0_rows)
            _assert_readback(observer, a1, *a1_rows)
