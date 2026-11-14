"""在原 P1 即时外键下核对私有 O14 候选建立成交 T1 父行及延迟完成守卫。"""

from json import dumps
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o14-buy-t1-parent.sql"
_SHA = "b6ebc6097e17586dcc0d8644077f1f6de2979531d790a1fbd574400d3b98350b"
_STAGE = "dayu_shadow_execution._stage_o14_buy_t1_parent_v1"
_GUARD = "dayu_shadow_execution._guard_o14_buy_t1_complete_v1"
_SIGNATURE = f"{_STAGE}(uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])"
_CONSTRAINT = "dayu_platform.ct_staged_o14_buy_t1_complete_v1"
_CALL = text(f"""
    SELECT x.ledger_transaction_id,x.transaction_fingerprint FROM {_STAGE}(
        :request, pg_catalog.json_populate_record(NULL::dayu_platform.shadow_ledger_transactions, CAST(:tx AS json)),
        ARRAY(SELECT pg_catalog.json_populate_record(NULL::dayu_platform.shadow_ledger_postings, item)
              FROM pg_catalog.json_array_elements(CAST(:posts AS json)) AS item)
    ) x
""")
_COUNT = text("""
    SELECT count(*) FROM dayu_platform.shadow_ledger_transactions
    WHERE tenant_id=:tenant_id AND ledger_transaction_id=:ledger_transaction_id AND transaction_version=:transaction_version
""")


def install_staged_o14_fixture(admin: Engine) -> None:
    """装入已固定候选并核对私有函数权限、触发器模式及原 Q21 约束。"""
    sql = _pinned(_SOURCE, _SHA).decode()
    with admin.begin() as conn:
        conn.exec_driver_sql(sql, execution_options=archive._NO_PARAMETERS)
        for signature in (_SIGNATURE, f"{_GUARD}()"):
            actual = conn.execute(text("""
                SELECT p.prosecdef,p.provolatile,pg_catalog.pg_get_userbyid(p.proowner),
                       ARRAY(SELECT g.grantee FROM pg_catalog.aclexplode(p.proacl) g
                             WHERE g.privilege_type='EXECUTE'),p.proowner
                FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
            """), {"signature": signature}).one()
            assert actual[:4] == (True, "v", v6._OWNER, [actual[4]])
        assert conn.exec_driver_sql("""
            SELECT tgdeferrable,tginitdeferred,tgenabled
            FROM pg_catalog.pg_trigger WHERE tgrelid='dayu_platform.shadow_ledger_transactions'::regclass
              AND tgname='ct_staged_o14_buy_t1_complete_v1'
        """).one() == (True, True, "O")
        assert conn.exec_driver_sql("""
            SELECT condeferrable,condeferred FROM pg_catalog.pg_constraint
            WHERE conrelid='dayu_platform.shadow_settlement_obligations'::regclass
              AND conname='fk_obligation_ledger_transaction'
        """).one() == (False, False)


def _execute(conn: Connection, params: Row, tx: Row, posts: tuple[Row, ...]) -> tuple[UUID, str]:
    """把两个原生分录和事务交给实际候选函数，返回其写入的主键与摘要。"""
    identity, fingerprint = conn.execute(
        _CALL, {**params, "tx": dumps(tx, default=str), "posts": dumps(posts, default=str)},
    ).one()
    assert isinstance(identity, UUID) and isinstance(fingerprint, str)
    return identity, fingerprint


def stage_t1_parent_with_mutation_checks(conn: Connection, params: Row, tx: Row, posts: tuple[Row, ...]) -> None:
    """在持锁根事务验证错哈希、错请求和只执行首段均失败，再实际建立父行。"""
    expected = tx["ledger_transaction_id"], tx["transaction_fingerprint"]
    assert conn.execute(_COUNT, tx).scalar_one() == 0
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    for params_attempt, tx_attempt, posts_attempt, message in (
        (params, {**tx, "transaction_fingerprint": "0" * 64}, posts, "SHADOW_STAGED_T1_PARENT_INVALID"),
        (params, tx, ({**posts[0], "obligation_lot_projection_receipt_sha256": "0" * 64}, posts[1]),
         "SHADOW_STAGED_T1_PARENT_INVALID"),
        ({**params, "request": uuid4()}, tx, posts, "SHADOW_STAGED_T1_PARENT_INVALID"),
    ):
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            _execute(conn, params_attempt, tx_attempt, posts_attempt)
        runtime._assert_rejection(rejected.value, "23514", message)
        assert conn.execute(_COUNT, tx).scalar_one() == 0
    with pytest.raises(DBAPIError) as unfinished, conn.begin_nested():
        assert _execute(conn, params, tx, posts) == expected
        conn.exec_driver_sql(f"SET CONSTRAINTS {_CONSTRAINT} IMMEDIATE")
    assert isinstance(unfinished.value.orig, CheckViolation)
    assert conn.execute(_COUNT, tx).scalar_one() == 0
    assert _execute(conn, params, tx, posts) == expected
    assert conn.execute(_COUNT, tx).scalar_one() == 1
    conn.exec_driver_sql("RESET ROLE")


def test_staged_o14_owns_first_parent_insert_and_original_o15_settles(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """应用拒绝直调，候选首次写 Q19，原 O14 完成账本，原 O15 在独立事务真实结算。"""
    admin, app = shadow_v6_candidate_pg
    install_staged_o14_fixture(admin)
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        _execute(conn, {"request": None}, {}, ())
    runtime._assert_rejection(denied.value, "42501", "permission denied for function _stage_o14_buy_t1_parent_v1")
    execution = treatment.seed_retained_a2_execution(admin, app, stage_t1_parent=stage_t1_parent_with_mutation_checks)
    assert execution.obligation["arm_code"] == "A2"
    assert execution.before_settlement["head_economic_commit_ordinal"] == 3
    with admin.begin() as conn:
        assert conn.execute(_COUNT, execution.obligation).scalar_one() == 1
