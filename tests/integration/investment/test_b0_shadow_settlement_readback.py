"""在隔离 PostgreSQL 验证 O15 终态只读核对及坏父键拒绝。"""

from collections.abc import Mapping
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage._shadow_settlement_readback import ShadowSettlementReadbackError, read_shadow_settlement
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_native_treatment_lineage import seed_retained_a2_execution
from tests.integration.investment.test_b0_o15_replay_runtime import (
    _OWNER,
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration


def _identifiers(scope: Mapping[str, SqlScalar]) -> tuple[UUID, UUID]:
    """从隔离义务范围提取原始 UUID，类型偏离时失败。"""
    tenant, obligation = scope["tenant_id"], scope["obligation_id"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID)
    return tenant, obligation


def _owner_reader(connection: Connection, tenant: UUID) -> None:
    """在测试连接上使用原私有核验角色和租户上下文。"""
    phase.snapshots._set_tenant(connection, tenant)
    connection.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")


def test_readback_revalidates_original_o15_in_independent_read_only_transaction(normal_settlement_pg: Engine) -> None:
    """结算后读回相同的 Q48/Q74/Q75/Q78 和两条原生分录，错租户或漂移时拒绝。"""
    engine = normal_settlement_pg
    scope = _seed_obligation(engine, full_history=True)
    tenant, obligation = _identifiers(scope)
    with engine.connect() as conn:
        with pytest.raises(ShadowSettlementReadbackError):
            read_shadow_settlement(conn, tenant, obligation)
    with engine.begin() as conn:
        _owner_reader(conn, tenant)
        with pytest.raises(ShadowSettlementReadbackError):
            read_shadow_settlement(conn, tenant, obligation)
    with engine.begin() as conn:
        _settle(conn, scope)
    engine.dispose()
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        _owner_reader(conn, tenant)
        retained = read_shadow_settlement(conn, tenant, obligation)
        assert retained.arm_code == "Q0" and retained.quantity == Decimal(2)
        assert (retained.economic_ordinal, retained.settlement_event_ordinal, retained.knowledge_ordinal) == (4, 3, 4)
        assert retained.portfolio_id == scope["portfolio_id"] and retained.unit_id == scope["unit_id"]
        assert retained.economic_receipt_id != retained.lot_receipt_id
        with pytest.raises(ShadowSettlementReadbackError):
            read_shadow_settlement(conn, uuid4(), obligation)
    with engine.begin() as conn:
        # 仅隔离库超级用户施加漂移，保存点负责还原同一条真实分录。
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            assert conn.execute(text("""
                UPDATE dayu_platform.shadow_ledger_postings SET posting_sha256=:digest
                WHERE tenant_id=:tenant AND ledger_transaction_id=:transaction AND posting_ordinal=0
            """), {"digest": "e" * 64, "tenant": tenant, "transaction": retained.ledger_transaction_id}).rowcount == 1
            read_shadow_settlement(conn, tenant, obligation)
        assert isinstance(rejected.value.orig, CheckViolation)
        savepoint = conn.begin_nested()
        try:
            assert conn.execute(text("""
                UPDATE dayu_platform.execution_effect_bundles SET child_manifest_root_sha256=:digest
                WHERE tenant_id=:tenant AND portfolio_id=:portfolio AND effect_kind='SETTLEMENT'
                  AND economic_commit_ordinal=:economic_ordinal AND child_manifest_root_sha256<>:digest
            """), {
                "digest": "d" * 64, "tenant": tenant, "portfolio": retained.portfolio_id,
                "economic_ordinal": retained.economic_ordinal,
            }).rowcount == 1
            with pytest.raises(ShadowSettlementReadbackError):
                read_shadow_settlement(conn, tenant, obligation)
        finally:
            savepoint.rollback()
        assert read_shadow_settlement(conn, tenant, obligation) == retained


def test_a2_checkpoint_observation_uses_real_retained_treatment_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """在原 A2 O15 终态读回后，用真实经济尾项固定 Q76 并验证先前截面不含释放。"""
    admin, app = shadow_v6_candidate_pg
    run = seed_retained_a2_execution(admin, app)
    tenant, obligation = _identifiers(run.obligation)
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        _owner_reader(conn, tenant)
        retained = read_shadow_settlement(conn, tenant, obligation)
        assert retained.arm_code == "A2" and retained.quantity == Decimal(2)
        assert (retained.economic_ordinal, retained.settlement_event_ordinal, retained.knowledge_ordinal) == (4, 3, 4)
        assert retained.portfolio_id == run.obligation["portfolio_id"] and retained.unit_id == run.obligation["unit_id"]
    with admin.begin() as conn:
        old_tail = ledger._tail(conn, run.obligation, 3)
        new_tail = ledger._tail(conn, run.obligation, retained.economic_ordinal)
        assert old_tail[-1] == "T1_CREATE" and new_tail[-1] == "T1_RELEASE"
        assert new_tail[:3] == (
            retained.economic_ordinal, retained.economic_manifest_sha256, retained.economic_commit_sha256,
        )
        assert new_tail[7:10] == (retained.ledger_transaction_id, 1, retained.ledger_transaction_sha256)
        checkpoint = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.unit_arm_continuation_checkpoints
            WHERE tenant_id=:tenant AND checkpoint_id=:checkpoint
        """), {"tenant": tenant, "checkpoint": retained.checkpoint_id}).mappings().one())
        assert checkpoint["checkpoint_sha256"] == retained.checkpoint_sha256
        assert checkpoint["portfolio_id"] == retained.portfolio_id and checkpoint["state"] == "SETTLED"
        observed_at = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        observation = terminal._write_observation(conn, checkpoint, observed_at)
    admin.dispose()
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        stored = conn.execute(text("""
            SELECT observed_checkpoint_sha256, observed_checkpoint_state, observed_at, arm_code
            FROM dayu_platform.unit_arm_checkpoint_observation_receipts
            WHERE tenant_id=:tenant AND observation_receipt_id=:receipt
        """), {"tenant": tenant, "receipt": observation["observation_receipt_id"]}).one()
        assert tuple(stored) == (retained.checkpoint_sha256, "SETTLED", observed_at, "A2")
        assert read_shadow_settlement(conn, tenant, obligation) == retained
