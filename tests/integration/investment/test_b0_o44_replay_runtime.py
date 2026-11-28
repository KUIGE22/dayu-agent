"""隔离 PG16 上运行 O44 完整经济链及提交确认丢失后的重放。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.test_b0_o44_replay import _OWNER
from tests.integration.investment.test_b0_o44_replay import economic_replay_pg as economic_replay_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_ACK_LOSS = "synthetic O44 COMMIT acknowledgement loss"
_APPEND = text("""
    SELECT r.* FROM dayu_platform._append_shadow_projection_receipt_v1_internal(
        :tenant_id, :portfolio_id, :portfolio_version, :subject_kind, :subject_id,
        CAST(:operation_key AS char(64)), :operation_kind, :manifest, :operation_time
    ) AS r
""")
_PLAN = text(f"""
    SELECT r.* FROM {genesis._PORTFOLIO} AS p
    CROSS JOIN LATERAL dayu_platform._economic_plan_authority_v1_internal(
        p, CAST(:operation_key AS char(64)), :operation_kind, :manifest, :operation_time
    ) AS r
    WHERE p.tenant_id=:tenant_id AND p.portfolio_id=:portfolio_id AND p.portfolio_version=:portfolio_version
""")
_SET_HEAD = text(f"""
    UPDATE {genesis._PORTFOLIO} SET
        head_economic_commit_ordinal=:head_economic_commit_ordinal,
        head_economic_manifest_root_sha256=:head_economic_manifest_root_sha256,
        head_economic_commit_sha256=:head_economic_commit_sha256
    WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id AND portfolio_version=:portfolio_version
""")
_READ_RECEIPTS = text(f"""
    SELECT * FROM {genesis._RECEIPT} WHERE tenant_id=:tenant_id
    ORDER BY economic_commit_ordinal, subject_kind, projection_receipt_id
""")


@dataclass(frozen=True)
class _Operation:
    """每次重放使用同一合成语义键、字节和时间。"""

    kind: str
    ordinal: int

    def params(self) -> dict[str, SqlScalar]:
        """返回合成函数参数，无外部依赖。"""
        return {
            "operation_key": phase._named_digest(f"o44-{self.kind}"),
            "operation_kind": self.kind,
            "operation_time": phase._STAMP + timedelta(seconds=self.ordinal),
            "manifest": f'{{"case":"{self.kind}","label":"模拟回执"}}'.encode(),
        }


_GENESIS = _Operation("ECONOMIC_GENESIS", 0)
_OPENING = _Operation("OPENING", 1)
_SETTLEMENT = _Operation("SETTLEMENT", 2)
_REVERSAL = _Operation("REVERSAL", 3)


def _append(
    conn: Connection,
    portfolio: dict[str, SqlScalar],
    operation: _Operation,
    *,
    subject_kind: str = "ECONOMIC_COMMIT",
    subject_id: SqlScalar = None,
    overrides: dict[str, SqlScalar] | None = None,
) -> dict[str, SqlScalar]:
    """以原函数 owner 调用 O44，返回完整回执，数据库拒绝时传播异常。"""
    params = {**operation.params(), **(overrides or {})}
    conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
    receipt = dict(conn.execute(_APPEND, {
        **portfolio, **params, "subject_kind": subject_kind, "subject_id": subject_id,
    }).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return receipt


def _genesis(engine: Engine) -> tuple[dict[str, SqlScalar], dict[str, SqlScalar]]:
    """在同一事务用延迟外键初始化 Q15 和真实 O44 创世回执。"""
    portfolio, _ = genesis._parents_and_genesis(engine)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, portfolio["tenant_id"])
        genesis._insert(writer, genesis._PORTFOLIO, portfolio)
        planned = dict(writer.execute(_PLAN, {**portfolio, **_GENESIS.params()}).mappings().one())
        portfolio.update({
            head: planned[field] for head, field in zip(genesis._HEAD, genesis._AUTHORITY, strict=True)
        })
        writer.execute(_SET_HEAD, portfolio)
        receipt = _append(writer, portfolio, _GENESIS)
        assert receipt == planned
    return portfolio, receipt


def _advance(
    conn: Connection, portfolio: dict[str, SqlScalar], operation: _Operation,
    *, overrides: dict[str, SqlScalar] | None = None,
) -> tuple[dict[str, SqlScalar], dict[str, SqlScalar]]:
    """执行 O44 和夹具 Q15 CAS，返回头和回执，失配时抛断言。"""
    receipt = _append(conn, portfolio, operation, overrides=overrides)
    updated = genesis._cas_head(conn, portfolio, receipt)
    assert updated is not None
    assert receipt["economic_commit_ordinal"] == operation.ordinal
    return updated, receipt


def _lot(conn: Connection, portfolio: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """插入合成开仓持仓供 LOT 回执引用，返回持仓，失败时传播数据库异常。"""
    company, security = uuid4(), uuid4()
    conn.execute(
        text("INSERT INTO dayu_platform.companies (id, legal_name) VALUES (:id, 'O44 fixture')"),
        {"id": company},
    )
    conn.execute(text("""
        INSERT INTO dayu_platform.securities (id, company_id, ticker, exchange_mic, security_type, currency)
        VALUES (:id, :company, :ticker, 'XNYS', 'equity', 'USD')
    """), {"id": security, "company": company, "ticker": f"O44-{security.hex}"})
    lot: dict[str, SqlScalar] = {
        **{key: portfolio[key] for key in genesis._IDENTITY},
        "lot_id": uuid4(),
        "security_id": security,
        "acquired_market_date": phase._STAMP.date().isoformat(),
        "creation_origin": "OPENING",
        "quantity": 10,
        "settled_quantity": 10,
        "reserved_quantity": 0,
        "unit_cost_minor": 137,
        "currency": "USD",
        "row_version": 0,
        "lot_creation_sha256": phase._named_digest("o44-opening-lot-creation"),
        "projection_sha256": phase._named_digest("o44-opening-lot-projection"),
        "created_at": phase._STAMP,
    }
    opening._insert_resource(conn, opening._LOT, lot)
    return lot


def _snapshot(
    conn: Connection, scope: dict[str, SqlScalar],
) -> tuple[dict[str, SqlScalar], list[dict[str, SqlScalar]]]:
    """按合成组合读回完整 Q15/Q74 状态，缺少组合时抛异常。"""
    portfolio = dict(conn.execute(genesis._READ_PORTFOLIO, scope).mappings().one())
    receipts = [dict(row) for row in conn.execute(_READ_RECEIPTS, scope).mappings()]
    return portfolio, receipts


def _assert_rejection(error: DBAPIError, sqlstate: str, message: str) -> None:
    """核验数据库 SQLSTATE 与诊断消息，失配时抛断言。"""
    cause = error.orig
    from psycopg import Error

    assert isinstance(cause, Error)
    assert (cause.sqlstate, cause.diag.message_primary) == (sqlstate, message)


@pytest.mark.parametrize("later_head", (False, True), ids=("current-head", "later-head"))
def test_o44_commit_ack_loss_replays_retained_winner(
    economic_replay_pg: Engine, monkeypatch: pytest.MonkeyPatch, later_head: bool,
) -> None:
    """真实 COMMIT 后丢弃第一次响应，独立连接重试并保持原回执和头。"""
    engine = economic_replay_pg
    original, genesis_receipt = _genesis(engine)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, original["tenant_id"])
        opened, opening_receipt = _advance(writer, original, _OPENING)
        lot = _lot(writer, opened)
        opening_lot = _append(writer, opened, _OPENING, subject_kind="LOT", subject_id=lot["lot_id"])

    original_commit = engine.dialect.do_commit
    with engine.connect() as operator, engine.connect() as observer:
        operator_driver = operator.connection.driver_connection
        assert observer.connection.driver_connection is not operator_driver

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """在服务器提交成功后令初始调用端收到合成连接异常。"""
            original_commit(connection)
            if connection.driver_connection is operator_driver:
                raise OSError(_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"), operator.begin():
                phase.snapshots._set_tenant(operator, original["tenant_id"])
                settled, _ = _advance(operator, opened, _SETTLEMENT)
                _append(operator, settled, _SETTLEMENT, subject_kind="LOT", subject_id=lot["lot_id"])
        operator.invalidate()
        with observer.begin():
            phase.snapshots._set_tenant(observer, original["tenant_id"])
            committed_head, committed = _snapshot(observer, original)
        assert [r["economic_commit_ordinal"] for r in committed] == [0, 1, 1, 2, 2]
        assert committed[:3] == [genesis_receipt, opening_receipt, opening_lot]
        winner, lot_winner = committed[3:5]
        assert tuple(committed_head[name] for name in genesis._HEAD) == tuple(
            winner[name] for name in genesis._AUTHORITY
        )
        assert lot_winner["lot_id"] == lot["lot_id"] and lot_winner["authority_commit_ordinal"] is None

        if later_head:
            with engine.begin() as successor:
                phase.snapshots._set_tenant(successor, original["tenant_id"])
                _advance(successor, committed_head, _REVERSAL)
                successor.execute(text(f"""
                    UPDATE {opening._LOT} SET row_version=row_version+1, projection_sha256=:new_hash
                    WHERE tenant_id=:tenant_id AND lot_id=:lot_id
                """), {**lot, "new_hash": phase._named_digest("later-lot-projection")})
        with observer.begin():
            phase.snapshots._set_tenant(observer, original["tenant_id"])
            before = _snapshot(observer, original)
            observer.exec_driver_sql("SET LOCAL bytea_output='escape'")
            assert _append(observer, original, _SETTLEMENT) == winner
            assert _append(observer, original, _SETTLEMENT, subject_kind="LOT", subject_id=lot["lot_id"]) == lot_winner
            assert _append(observer, original, _GENESIS) == genesis_receipt
            assert _append(observer, original, _OPENING) == opening_receipt
            assert _snapshot(observer, original) == before
            with pytest.raises(DBAPIError) as caught, observer.begin_nested():
                _append(observer, original, _SETTLEMENT, overrides={"manifest": b'{"changed":true}'})
            _assert_rejection(caught.value, "23505", "ECONOMIC_IDEMPOTENCY_CONFLICT")

    with engine.begin() as independent:
        phase.snapshots._set_tenant(independent, original["tenant_id"])
        assert _snapshot(independent, original) == before
        assert [row[1] for row in independent.execute(genesis._ANCESTRY, original)] == (
            [3, 2, 1, 0] if later_head else [2, 1, 0]
        )


def test_o44_replay_rejects_stale_head_without_appending(economic_replay_pg: Engine) -> None:
    """Q15 指向合法旧回执时，拒绝把更晚提交当成可重放的祖先。"""
    engine = economic_replay_pg
    original, _ = _genesis(engine)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, original["tenant_id"])
        opened, _ = _advance(writer, original, _OPENING)
        _advance(writer, opened, _SETTLEMENT)
        writer.execute(_SET_HEAD, opened)
    with engine.begin() as reader:
        phase.snapshots._set_tenant(reader, original["tenant_id"])
        before = _snapshot(reader, original)
        with pytest.raises(DBAPIError) as caught, reader.begin_nested():
            _append(reader, original, _SETTLEMENT)
        _assert_rejection(caught.value, "23514", "ECONOMIC_COMMIT_CHAIN_INVALID")
        assert _snapshot(reader, original) == before


def _invalid_opening_ancestor(
    conn: Connection, portfolio: dict[str, SqlScalar], defect: str,
) -> dict[str, SqlScalar]:
    """按缺陷类型构造满足物理约束且摘要自洽的合成前驱，SQL 或形状错误时抛异常。"""
    receipt = dict(conn.execute(_PLAN, {**portfolio, **_OPENING.params()}).mappings().one())
    if defect == "receipt-id":
        receipt["projection_receipt_id"] = uuid4()
    else:
        scope: dict[str, JsonValue] = {name: planner._wire_value(portfolio[name]) for name in genesis._IDENTITY}
        key = receipt["economic_operation_key_sha256"]
        kind = "UNSUPPORTED"
        business = receipt["economic_business_manifest_sha256"]
        created_at = receipt["created_at"]
        assert isinstance(created_at, datetime)
        prior = [receipt[name] for name in genesis._PRIOR]
        root = planner._domain_hash(
            "DAYU_ECONOMIC_MANIFEST_ROOT_V1",
            planner._canonical([scope, *prior, key, kind, business, planner._epoch_microseconds(created_at)]),
        )
        commit = planner._domain_hash(
            "DAYU_ECONOMIC_COMMIT_V1",
            planner._canonical([scope, receipt["economic_commit_ordinal"], root, key, kind, business]),
        )
        receipt.update({
            "economic_operation_kind": kind,
            "economic_manifest_root_sha256": root,
            "economic_commit_sha256": commit,
            "authority_manifest_root_sha256": root,
            "authority_commit_sha256": commit,
            "observed_projection_sha256": root,
        })
    columns = conn.execute(planner._Q74_COLUMNS)
    wire = planner._canonical(
        [
            {
                "name": name,
                "sql_type": sql_type.replace("character varying", "varchar")
                .replace("character", "char")
                .replace("timestamp with time zone", "timestamptz"),
                "value": planner._wire_value(receipt[name]),
            }
            for name, sql_type in columns
            if name != "projection_receipt_sha256"
        ],
        sorted_keys=False,
    )
    receipt["projection_receipt_sha256"] = planner._domain_hash("DAYU_SHADOW_PROJECTION_RECEIPT_V1", wire)
    return receipt


@pytest.mark.parametrize("defect", ("receipt-id", "operation-kind"))
def test_o44_new_commit_rejects_invalid_existing_ancestor(economic_replay_pg: Engine, defect: str) -> None:
    """参数为独占库和前驱缺陷，验收拒绝新提交及状态保留，失配时抛断言。"""
    engine = economic_replay_pg
    original, _ = _genesis(engine)
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, original["tenant_id"])
        ancestor = _invalid_opening_ancestor(writer, original, defect)
        genesis._insert(writer, genesis._RECEIPT, ancestor)
        head = genesis._cas_head(writer, original, ancestor)
        assert head is not None
        retained = dict(writer.execute(_PLAN, {**head, **_SETTLEMENT.params()}).mappings().one())
        genesis._insert(writer, genesis._RECEIPT, retained)
        assert genesis._cas_head(writer, head, retained) is not None

    with engine.begin() as reader:
        phase.snapshots._set_tenant(reader, original["tenant_id"])
        before = _snapshot(reader, original)
        assert before[1][1:] == [ancestor, retained]
        for operation in (_REVERSAL, _SETTLEMENT):
            with pytest.raises(DBAPIError) as caught, reader.begin_nested():
                _append(reader, original, operation)
            _assert_rejection(caught.value, "23514", "ECONOMIC_COMMIT_CHAIN_INVALID")
        assert _snapshot(reader, original) == before


@pytest.mark.parametrize("stage", ("first", "replay"))
@pytest.mark.parametrize("field", ("operation_kind", "manifest", "operation_time"))
def test_o44_lot_matches_economic_anchor_before_head_cas(
    economic_replay_pg: Engine, stage: str, field: str,
) -> None:
    """参数为独占库及篡改阶段和字段，验收锚点匹配与推进顺序，失配时抛断言。"""
    engine = economic_replay_pg
    original, _ = _genesis(engine)
    mismatches: dict[str, SqlScalar] = {
        "operation_kind": _REVERSAL.kind,
        "manifest": b'{"changed":true}',
        "operation_time": _REVERSAL.params()["operation_time"],
    }
    with engine.begin() as writer:
        phase.snapshots._set_tenant(writer, original["tenant_id"])
        opened, _ = _advance(writer, original, _OPENING)
        lot = _lot(writer, opened)
        anchor = _append(writer, opened, _SETTLEMENT)
        assert _snapshot(writer, original)[0] == opened
        winner = None
        if stage == "replay":
            winner = _append(writer, opened, _SETTLEMENT, subject_kind="LOT", subject_id=lot["lot_id"])
            assert genesis._cas_head(writer, opened, anchor) is not None
        before = _snapshot(writer, original)
        with pytest.raises(DBAPIError) as caught, writer.begin_nested():
            _append(
                writer, opened, _SETTLEMENT, subject_kind="LOT", subject_id=lot["lot_id"],
                overrides={field: mismatches[field]},
            )
        _assert_rejection(caught.value, "23505", "PROJECTION_IDEMPOTENCY_CONFLICT")
        assert _snapshot(writer, original) == before
        projection = _append(writer, opened, _SETTLEMENT, subject_kind="LOT", subject_id=lot["lot_id"])
        assert projection["economic_commit_sha256"] == anchor["economic_commit_sha256"]
        if stage == "first":
            assert _snapshot(writer, original)[0] == opened
            assert genesis._cas_head(writer, opened, anchor) is not None
        else:
            assert projection == winner
