"""在原 P1 与 O15 历史上验证受保护 O33 截点写入。"""

from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic, sleep

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_buy_combined_public_deployment as deployment
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_no_effect import persist_no_effect, seed_q0_zero_risk
from tests.integration.investment.o15_admission_history import seed_cash
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-cut.sql"
_PIN = "f36e0c5c5a61e1cb461064cc7435cc8ba03c0a1748f50fbca3780defb63b6cb0"
_CUT_ARGS = """
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :outcome_snapshot_id,CAST(:outcome_snapshot_version AS bigint),CAST(:outcome_snapshot_sha256 AS char(64))
"""
_CUT = text(f"SELECT c.* FROM dayu_platform.seal_common_outcome_snapshot_v1({_CUT_ARGS}) c")
_OWNER_CUT = text(f"SELECT c.* FROM dayu_platform._seal_common_outcome_cut_v1({_CUT_ARGS}) c")
_HEAD = text("""
    SELECT snapshot_state,row_version,ledger_cut_manifest_root_sha256,cut_sealed_at
    FROM dayu_platform.common_outcome_snapshots
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
""")
_POLICY = text(f"""
    SELECT p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,
           p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,
           p.return_window_seconds,p.return_anchor_kind,p.return_anchor_timezone,
           p.brief_policy_version,p.brief_policy_sha256,p.billing_limitation_mode
    FROM dayu_platform.quant_experiments AS e JOIN dayu_platform.quant_policy_snapshots AS p
      USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE {" AND ".join(f"e.{key}=:{key}" for key in three._EXPERIMENT)}
""")
_ACK = "synthetic O33 cut commit acknowledgement loss"
_CUT_COUNT = text("""
    SELECT count(*) FROM dayu_platform.common_outcome_ledger_cuts
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
""")


def install_common_outcome_cut_fixture(conn: Connection) -> None:
    """安装固定摘要的 O33 候选，来源漂移时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def make_draft(
    admin: Engine,
    scope: three._Row,
    *,
    cost_at_cut: Callable[[Connection, three._Row, datetime, int], three._Row] = single._empty_cost_set,
    forward_count: int = 0,
) -> tuple[three._Row, datetime, int]:
    """提交完整的合成 DRAFT 和成本父链，保留原 P1 外键。"""
    with admin.begin() as conn:
        return make_draft_in_transaction(conn, scope, cost_at_cut=cost_at_cut, forward_count=forward_count)


def make_draft_in_transaction(
    conn: Connection,
    scope: three._Row,
    *,
    cost_at_cut: Callable[[Connection, three._Row, datetime, int], three._Row],
    forward_count: int,
) -> tuple[three._Row, datetime, int]:
    """在调用者的原事务内保留合成成本和 DRAFT。"""
    experiment = {k: scope[k] for k in three._EXPERIMENT}
    v6._tenant(conn, {"tenant": scope["tenant_id"]})
    policy = dict(conn.execute(_POLICY, experiment).mappings().one())
    seconds = policy["return_window_seconds"]
    assert type(seconds) is int
    observed, xid = conn.exec_driver_sql(
        "SELECT pg_catalog.clock_timestamp(),pg_catalog.pg_current_xact_id()::text::bigint"
    ).one()
    assert isinstance(observed, datetime) and isinstance(xid, int)
    cost = cost_at_cut(conn, experiment, observed, xid)
    draft = three._insert_draft(
        conn,
        experiment,
        policy,
        cost,
        observed - timedelta(seconds=seconds),
        observed,
        observed,
        forward_count=forward_count,
    )
    return draft, observed, xid


def owner_cut_rows(conn: Connection, keys: three._Row) -> list[three._Row]:
    """以现有非登录 owner 在原事务封存，随后交还隔离测试连接。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    rows = [dict(row) for row in conn.execute(_OWNER_CUT, keys).mappings()]
    conn.exec_driver_sql("RESET ROLE")
    return rows


def _install_and_seed(admin: Engine) -> tuple[three._Row, three._Row]:
    """安装原历史和 O33，提交待封存的三臂合成边界。"""
    deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            GRANT UPDATE (economic_state,closed_at,continuation_sha256,{settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        install_common_outcome_cut_fixture(conn)
    unit = o15._seed_obligation(admin, full_history=True)
    three._seed_peer_portfolios(admin, unit)
    draft, _, _ = make_draft(admin, unit)
    keys = {**draft, "tenant": unit["tenant_id"]}
    return unit, keys


def test_o33_cut_replays_historical_prefix_after_commit_ack_loss_and_later_o15(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch
) -> None:
    """SYSTEM 封存真实三臂，提交确认丢失后从新连接恢复原截点。"""
    admin, app = shadow_v6_candidate_pg
    unit, keys = _install_and_seed(admin)
    v6._assert_rejected(app, _CUT, keys, "42501", "permission denied for function seal_common_outcome_snapshot_v1")
    with system.staged_system_engine(admin) as executor:
        with pytest.raises(DBAPIError) as wrong_isolation, executor.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_CUT, keys).all()
        error = wrong_isolation.value.orig
        assert isinstance(error, Error)
        assert (error.sqlstate, error.diag.message_primary) == ("25001", "OUTCOME_LEDGER_CUT_REQUIRES_REPEATABLE_READ")

        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        real_commit = executor.dialect.do_commit
        first: list[three._Row] = []
        with rr.connect() as writer:
            first_backend = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """首次实际提交后丢弃确认，其他连接正常提交。"""
                real_commit(connection)
                if connection.driver_connection is first_backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first.extend(conn_rows(writer, keys))
            writer.invalidate()

        with admin.begin() as conn:
            sealed = conn.execute(_HEAD, keys).one()
            assert sealed[:2] == ("CUT_SEALED", 1)
            assert len({row["cut_transaction_snapshot_xid"] for row in first}) == 1
            assert {row["cut_observed_at"] for row in first} == {sealed[3]}
            assert [
                (r["arm_code"], r["economic_commit_ordinal"], r["last_economic_transaction_ordinal"]) for r in first
            ] == [("Q0", 3, 2), ("A1", 1, 0), ("A2", 1, 0)]
            assert first[0]["ledger_transaction_id"] == unit["ledger_transaction_id"]
            o15._settle(conn, unit)
            assert ledger._tail(conn, unit, 4)[-1] == "T1_RELEASE"
        with rr.begin() as observer:
            v6._tenant(observer, keys)
            assert observer.connection.driver_connection is not first_backend
            assert conn_rows(observer, keys) == first
        with admin.begin() as conn:
            assert conn.execute(_HEAD, keys).one() == sealed
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(
                    text("""
                    UPDATE dayu_platform.common_outcome_ledger_cuts SET ledger_cut_sha256=repeat('f',64)
                    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
                """),
                    keys,
                )
            assert isinstance(immutable.value.orig, Error)
            assert (immutable.value.orig.sqlstate, immutable.value.orig.diag.message_primary) == (
                "55000",
                "SHADOW_REQUEST_IMMUTABLE",
            )


def test_o33_rr_conflict_with_real_o15_commit_rolls_back_and_fresh_cut_includes_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """三个后端验证 RR 期间已经推进的经济头不会产生混合截点。"""
    admin, _ = shadow_v6_candidate_pg
    unit, keys = _install_and_seed(admin)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with admin.connect() as economic, admin.connect() as witness, ThreadPoolExecutor(max_workers=1) as pool:
            writer_transaction = economic.begin()
            writer_pid = economic.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert o15._settle(economic, unit)

            def cut_while_locked() -> tuple[str | None, str | None]:
                """等待真实写事务，返回原 SQLSTATE 和安全错误。"""
                try:
                    with rr.begin() as conn:
                        conn.exec_driver_sql("SET LOCAL statement_timeout='10s'")
                        v6._tenant(conn, keys)
                        conn_rows(conn, keys)
                except DBAPIError as exc:
                    assert isinstance(exc.orig, Error)
                    return exc.orig.sqlstate, exc.orig.diag.message_primary
                raise AssertionError("RR conflict did not abort the cut")

            competing = pool.submit(cut_while_locked)
            expires = monotonic() + 5
            while monotonic() < expires:
                blocked = witness.exec_driver_sql(
                    """
                    SELECT a.pid FROM pg_catalog.pg_stat_activity a
                    WHERE a.query LIKE '%%seal_common_outcome_snapshot_v1(%%'
                      AND %s=ANY(pg_catalog.pg_blocking_pids(a.pid))
                    """,
                    (writer_pid,),
                ).scalar_one_or_none()
                if blocked is not None:
                    assert blocked != witness.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                    break
                witness.rollback()
                sleep(0.05)
            else:
                raise AssertionError("O33 did not block on the O15 transaction")
            assert witness.execute(_HEAD, keys).one()[:2] == ("DRAFT", 0)
            assert witness.execute(_CUT_COUNT, keys).scalar_one() == 0
            writer_transaction.commit()
            assert competing.result(timeout=10) == ("40001", "OUTCOME_LEDGER_CUT_INCONSISTENT")
            witness.rollback()
            assert witness.execute(_HEAD, keys).one()[:2] == ("DRAFT", 0)
            assert witness.execute(_CUT_COUNT, keys).scalar_one() == 0
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            current = conn_rows(conn, keys)
        assert [row["economic_commit_ordinal"] for row in current] == [4, 1, 1]
        with admin.begin() as conn:
            assert current[0]["ledger_transaction_id"] == ledger._tail(conn, unit, 4)[7]


@pytest.mark.parametrize("damage", ("authority-preimage", "missing-posting"))
def test_o33_refuses_damaged_prefix_without_advancing_draft(
    shadow_v6_candidate_pg: tuple[Engine, Engine], damage: str
) -> None:
    """重算外层 Q74 后的内层漂移和实际缺分录都不得成为截点。"""
    admin, _ = shadow_v6_candidate_pg
    unit, keys = _install_and_seed(admin)
    with admin.begin() as conn:
        if damage == "authority-preimage":
            conn.execute(
                text("""
                UPDATE dayu_platform.shadow_projection_receipts h
                SET economic_business_manifest_sha256=repeat('f',64)
                WHERE (h.tenant_id,h.portfolio_id) = (:tenant_id,:portfolio_id)
                  AND h.subject_kind='ECONOMIC_COMMIT' AND h.authority_commit_ordinal=3
            """),
                unit,
            )
            conn.execute(
                text("""
                UPDATE dayu_platform.shadow_projection_receipts h SET projection_receipt_sha256=
                    dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
                        convert_to(dayu_platform._economic_q074_hash_json_v1_internal(h),'UTF8'))
                WHERE (h.tenant_id,h.portfolio_id) = (:tenant_id,:portfolio_id)
                  AND h.subject_kind='ECONOMIC_COMMIT' AND h.authority_commit_ordinal=3
            """),
                unit,
            )
        else:
            assert (
                conn.execute(
                    text("""
                DELETE FROM dayu_platform.shadow_ledger_postings
                WHERE (tenant_id,ledger_transaction_id)=(:tenant_id,:ledger_transaction_id) AND posting_ordinal=1
            """),
                    unit,
                ).rowcount
                == 1
            )
    with system.staged_system_engine(admin) as executor, pytest.raises(DBAPIError) as rejected:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            conn_rows(conn, keys)
    error = rejected.value.orig
    assert isinstance(error, Error)
    assert (error.sqlstate, error.diag.message_primary) == (
        "23514",
        "OUTCOME_LEDGER_CUT_INCONSISTENT" if damage == "authority-preimage" else "OUTCOME_LEDGER_CUT_TAIL_INVALID",
    )
    with admin.begin() as conn:
        assert conn.execute(_HEAD, keys).one()[:2] == ("DRAFT", 0)
        assert conn.execute(_CUT_COUNT, keys).scalar_one() == 0


def conn_rows(conn: Connection, keys: three._Row) -> list[three._Row]:
    """通过 SYSTEM 入口读取原生 Q85 列。数据库错误向上传递。"""
    return [dict(row) for row in conn.execute(_CUT, keys).mappings()]


def test_o33_zero_effect_head_retains_prior_ledger_tail(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """有真实零交易效果时，以其经济头封存，尾项仍来自上一次开仓。"""
    admin, _ = shadow_v6_candidate_pg
    deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        install_common_outcome_cut_fixture(conn)
    portfolio, _ = three.runtime._genesis(admin)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": portfolio["tenant_id"]})
        opened, authority = three.runtime._advance(conn, portfolio, three.runtime._OPENING)
        lot = three.runtime._lot(conn, opened)
        seed_opening_cash_ledger(conn, authority, seed_cash(conn, opened))
        risk = seed_q0_zero_risk(conn, opened, lot)
        history = persist_no_effect(conn, opened, risk)
    three._seed_peer_portfolios(admin, history.portfolio)
    draft, _, _ = make_draft(admin, history.portfolio)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, {"tenant": portfolio["tenant_id"]})
            cuts = conn_rows(conn, draft)
    assert [(r["economic_commit_ordinal"], r["last_transaction_economic_commit_ordinal"]) for r in cuts] == [
        (2, 1),
        (1, 1),
        (1, 1),
    ]
