"""在隔离 PostgreSQL 核对候选 O15 首次创建 PENDING 义务和知识提交。"""

from json import dumps
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o14_t1_parent as o14
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql"
_SHA = "27489b14d093fcb3b4e5b7ee8bb487312927c8ecc560c2f5ba35b3d666f97482"
_CREATE = "dayu_shadow_execution._create_o15_buy_t1_obligation_v1"
_LOCK = "dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1"
_INVALID = "SHADOW_T1_OBLIGATION_SOURCE_INVALID"
_CALL_CREATE = text(f"""
    SELECT x.obligation_id,x.continuation_sha256,x.enqueue_state,x.economic_state,x.row_version
    FROM {_CREATE}(
        pg_catalog.json_populate_record(NULL::dayu_platform.shadow_settlement_obligations,CAST(:ob AS json)),
        ARRAY(SELECT pg_catalog.json_populate_record(NULL::dayu_platform.shadow_ledger_postings,item)
              FROM pg_catalog.json_array_elements(CAST(:posts AS json)) item)
    ) x
""")
_CALL_LOCK = text(f"""
    SELECT x.row_version FROM {_LOCK}(
        :tenant_id,:experiment_id,:experiment_version,CAST(:experiment_config_sha256 AS char(64))
    ) x
""")
_STATE = text("""
    SELECT
      (SELECT count(*) FROM dayu_platform.shadow_settlement_obligations WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.shadow_settlement_obligation_events WHERE tenant_id=:tenant_id),
      (SELECT count(*) FROM dayu_platform.settlement_knowledge_commits WHERE tenant_id=:tenant_id),
      (SELECT row_version FROM dayu_platform.settlement_knowledge_heads
       WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id),
      (SELECT count(*) FROM dayu_platform.job_runs WHERE tenant_id=:tenant_id AND definition_id=:continuation_job_definition_id),
      (SELECT count(*) FROM dayu_platform.settlement_job_request_receipts WHERE tenant_id=:tenant_id)
""")


def _install(admin: Engine) -> None:
    """装入固定候选并核对创建和知识锁入口的私有权限。"""
    with admin.begin() as conn:
        conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        for signature in (
            f"{_LOCK}(uuid,uuid,bigint,char(64))",
            f"{_CREATE}(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_ledger_postings[])",
        ):
            actual = conn.execute(text("""
                SELECT p.prosecdef,p.provolatile,pg_catalog.pg_get_userbyid(p.proowner),
                       ARRAY(SELECT g.grantee FROM pg_catalog.aclexplode(p.proacl) g
                             WHERE g.privilege_type='EXECUTE'),p.proowner
                FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
            """), {"signature": signature}).one()
            assert actual[:4] == (True, "v", v6._OWNER, [actual[4]])


def _create(conn: Connection, obligation: Row, posts: tuple[Row, ...]) -> Row:
    """调用候选并保留其原生 Q21 结果字段。"""
    return dict(conn.execute(_CALL_CREATE, {
        "ob": o15._row_json(obligation), "posts": dumps(posts, default=str),
    }).mappings().one())


def _prepare(conn: Connection, scope: Row) -> None:
    """在 FILL 经济操作前建立合成 Q78 创世并调用候选锁住 Q79。"""
    head, _ = o15.seed_settlement_knowledge_genesis(conn, scope)
    o15._insert(conn, "settlement_knowledge_heads", head)
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    assert conn.execute(_CALL_LOCK, scope).scalar_one() == 0
    conn.exec_driver_sql("RESET ROLE")


def _assert_pending_commit(conn: Connection, obligation: Row) -> None:
    """重算 Q21、CREATED、Q78 和 Q79 的精确摘要与归属。"""
    row = conn.execute(text("""
        SELECT ob.enqueue_state,ob.economic_state,ob.row_version,ob.closed_at,
               ob.continuation_job_run_id,ob.job_request_receipt_id,ob.job_request_receipt_version,ob.job_request_receipt_sha256,
               e.event_kind,e.event_ordinal,e.prior_event_ordinal,e.new_row_version,e.new_enqueue_state,e.new_economic_state,
               e.new_continuation_sha256=ob.continuation_sha256,
               ob.continuation_sha256=dayu_platform._normal_settlement_q021_hash_v1_internal(ob),
               e.event_sha256=pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)),'hex'),
               k.knowledge_manifest_root_sha256=pg_catalog.encode(
                   pg_catalog.sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(h,p,e)),'hex'),
               k.knowledge_commit_sha256=pg_catalog.encode(
                   pg_catalog.sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(h,p,e)),'hex'),
               tx.transaction_kind,tx.economic_transaction_ordinal
        FROM dayu_platform.shadow_settlement_obligations ob
        JOIN dayu_platform.shadow_settlement_obligation_events e USING (tenant_id,obligation_id)
        JOIN dayu_platform.settlement_knowledge_heads h
          ON (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
           = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256)
        JOIN dayu_platform.settlement_knowledge_commits k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
              k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,k.obligation_id,
              k.obligation_event_ordinal,k.obligation_event_sha256)
           = (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,h.head_knowledge_commit_ordinal,
              h.head_knowledge_manifest_root_sha256,h.head_knowledge_commit_sha256,e.obligation_id,e.event_ordinal,e.event_sha256)
        JOIN dayu_platform.settlement_knowledge_commits p
          ON (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.knowledge_commit_ordinal,
              p.knowledge_manifest_root_sha256,p.knowledge_commit_sha256)
           = (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.prior_knowledge_commit_ordinal,
              k.prior_knowledge_manifest_root_sha256,k.prior_knowledge_commit_sha256)
        JOIN dayu_platform.shadow_ledger_transactions tx
          ON (tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint)
           = (ob.tenant_id,ob.ledger_transaction_id,ob.transaction_version,ob.transaction_fingerprint)
        WHERE ob.tenant_id=:tenant_id AND ob.obligation_id=:obligation_id
          AND e.knowledge_commit_ordinal=k.knowledge_commit_ordinal AND e.created_at=ob.created_at
          AND e.knowledge_manifest_root_sha256=k.knowledge_manifest_root_sha256
          AND e.knowledge_commit_sha256=k.knowledge_commit_sha256
    """), obligation).one()
    assert row == (
        "PENDING", "PENDING_T1", 0, None, None, None, None, None,
        "CREATED", 0, None, 0, "PENDING", "PENDING_T1",
        True, True, True, True, True, "T1_CREATE", 2,
    )


def test_staged_o15_creates_pending_t1_with_original_knowledge_preimages(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证实际候选写入、失败回滚及提交后无新增的精确重放。"""
    admin, app = shadow_v6_candidate_pg
    o14.install_staged_o14_fixture(admin)
    _install(admin)
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        _create(conn, {}, ())
    runtime._assert_rejection(denied.value, "42501", "permission denied for function _create_o15_buy_t1_obligation_v1")
    retained_inputs: list[tuple[Row, tuple[Row, ...]]] = []

    def stage(
        conn: Connection, params: Row, transaction: Row, posts: tuple[Row, ...],
    ) -> None:
        """使用同一原账本计划的两笔分录执行候选 O14 首段。"""
        o14.stage_t1_parent_with_mutation_checks(conn, params, transaction, posts)

    def create(conn: Connection, obligation: Row, posts: tuple[Row, ...]) -> Row:
        """用同一真实父链测试候选拒绝及原子回滚，然后首次创建。"""
        assert conn.execute(_STATE, obligation).one() == (0, 0, 1, 0, 0, 0)
        for delta, message in (
            ({"transaction_fingerprint": "0" * 64}, _INVALID),
            ({"continuation_payload_sha256": "0" * 64}, _INVALID),
            ({"lot_projection_receipt_sha256": "0" * 64}, "LEDGER_POSTING_CONSTRAINT_VIOLATION"),
            ({"calendar_snapshot_sha256": "0" * 64}, "SETTLEMENT_CALENDAR_INVALID"),
            ({"enqueue_state": "CONFIRMED"}, _INVALID),
        ):
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                _create(conn, {**obligation, **delta}, posts)
            conn.exec_driver_sql("RESET ROLE")
            assert rejected.value.orig is not None
            assert message in str(rejected.value.orig) or "fk_obligation_lot_observation" in str(rejected.value.orig)
            assert conn.execute(_STATE, obligation).one() == (0, 0, 1, 0, 0, 0)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with conn.begin_nested() as savepoint:
            first = _create(conn, obligation, posts)
            savepoint.rollback()
        conn.exec_driver_sql("RESET ROLE")
        assert conn.execute(_STATE, obligation).one() == (0, 0, 1, 0, 0, 0)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        actual = _create(conn, obligation, posts)
        assert actual == first == _create(conn, obligation, posts)
        conn.exec_driver_sql("RESET ROLE")
        assert conn.execute(_STATE, obligation).one() == (1, 1, 2, 1, 0, 0)
        retained_inputs.append((obligation, posts))
        return {**obligation, **actual}

    execution = treatment.seed_retained_a2_fill(
        admin, app, stage_t1_parent=stage, pending_owner=o15.PendingT1OwnerFixture(_prepare, create),
    )
    ((obligation, postings),) = retained_inputs
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, obligation["tenant_id"])
        _assert_pending_commit(conn, execution.obligation)
        before = o15._snapshot(conn, execution.obligation)
        with pytest.raises(DBAPIError) as unconfirmed, conn.begin_nested():
            o15._settle(conn, execution.obligation)
        runtime._assert_rejection(unconfirmed.value, "23514", "SETTLEMENT_NORMAL_SOURCE_INVALID")
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert _create(conn, obligation, postings)["continuation_sha256"] == execution.obligation["continuation_sha256"]
        conn.exec_driver_sql("RESET ROLE")
        assert o15._snapshot(conn, execution.obligation) == before
        assert execution.before_settlement["head_economic_commit_ordinal"] == 3
