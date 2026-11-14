"""以公开 BUY、真实 Job/Q77 和原 O15 验证结算委托。"""

from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_checkpoint_progression as guard
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql"
_PIN = "51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4"
_CALL = text("""
    SELECT d.* FROM dayu_platform.delegate_settlement_continuation_v1(
        :tenant_id,:obligation_id,CAST(:continuation_request_identity_sha256 AS char(64))) d
""")
_CHECKPOINT = text("""
    SELECT * FROM dayu_platform.unit_arm_continuation_checkpoints
    WHERE (tenant_id,unit_id,arm_code,execution_window_id)=(:tenant_id,:unit_id,:arm_code,:execution_window_id)
""")
_SOURCES = text("""
    SELECT
        (SELECT count(*) FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.shadow_ledger_transactions WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.shadow_projection_receipts WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.settlement_knowledge_commits WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_platform.shadow_settlement_obligation_events WHERE tenant_id=:tenant_id),
        (SELECT count(*) FROM dayu_shadow_execution.settlement_delegation_receipts_v1 WHERE tenant_id=:tenant_id)
""")
_INVALID = "SETTLEMENT_DELEGATION_SOURCE_INVALID"
_ACK = "synthetic native delegation COMMIT acknowledgement loss"


def install_settlement_delegation_fixture(conn: Connection) -> None:
    """安装固定摘要的委托候选，错误向上传递。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def test_o28_delegates_only_exact_queued_q77_and_replays_after_original_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """校验原归属、唯一 Q48 更新、弃失 ACK 及独立原 O15 推进。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=36))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    keys = {**unit, "tenant": unit["tenant_id"]}
    tenant, obligation, identity = unit["tenant_id"], unit["obligation_id"], unit["continuation_request_identity_sha256"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID) and isinstance(identity, str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=settlement._SETTLEMENT_WORKER).to_scope()
    jobs = PostgresJobStore(create_platform_session_factory(app))
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        install_settlement_delegation_fixture(conn)
        source = archive._archived_sql(guard._ARCHIVED_STORAGE_GUARD, guard._ARCHIVED_STORAGE_GUARD_SHA)
        conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql("""
            CREATE TRIGGER fixture_delegation_q48_storage_guard BEFORE UPDATE
            ON dayu_platform.unit_arm_continuation_checkpoints FOR EACH ROW
            EXECUTE FUNCTION dayu_platform.guard_q048_storage_v1()
        """)
        before = dict(conn.execute(_CHECKPOINT, keys).mappings().one())
        assert before["state"] == "FILLED_SETTLEMENT_PENDING" and before["closed_at"] is None
    v6._assert_rejected(app, _CALL, keys, "42501", "permission denied for function delegate_settlement_continuation_v1")
    with confirmation.staged_system_engine(admin) as executor:
        queued = enqueue_settlement_job(jobs, scope, obligation, identity)
        with pytest.raises(DBAPIError) as unconfirmed, executor.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_CALL, keys).one()
        coverage._assert_error(unconfirmed.value, ("23514", _INVALID))

        with executor.begin() as conn:
            v6._tenant(conn, claim)
            q77 = dict(conn.execute(confirmation._CONFIRM, unit).mappings().one())
            assert q77["job_run_id"] == queued.job_id
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            original_counts = tuple(conn.execute(_SOURCES, keys).one())
            assert original_counts[-1] == 0

        with pytest.raises(DBAPIError) as wrong_request, executor.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(_CALL, {**keys, "continuation_request_identity_sha256": "0" * 64}).one()
        coverage._assert_error(wrong_request.value, ("23514", _INVALID))

        delegated: Row = {}
        commit = executor.dialect.do_commit
        with executor.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """当前合成调用真实提交后模拟 ACK 丢失。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    delegated.update(writer.execute(_CALL, keys).mappings().one())
            writer.invalidate()
        old_version = before["row_version"]
        assert isinstance(old_version, int)
        assert (delegated["state"], delegated["row_version"]) == ("SETTLEMENT_DELEGATED", old_version + 1)
        confirmed_at, delegated_at, deadline = q77["created_at"], delegated["closed_at"], unit["deadline_at"]
        assert isinstance(confirmed_at, datetime) and isinstance(delegated_at, datetime) and isinstance(deadline, datetime)
        assert confirmed_at < delegated_at < deadline
        assert {field for field in before if before[field] != delegated[field]} == {
            "state", "row_version", "closed_at", "checkpoint_sha256",
        }
        with executor.begin() as witness:
            v6._tenant(witness, keys)
            assert witness.connection.driver_connection is not backend
            assert dict(witness.execute(_CALL, keys).mappings().one()) == delegated
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert tuple(conn.execute(_SOURCES, keys).one()) == (*original_counts[:-1], 1)
            assert dict(conn.execute(_CHECKPOINT, keys).mappings().one()) == delegated
            # 该历史只验证挂载的原归属边。原 O15 SETTLED 写入使用独立已验收的现有部署。
            conn.exec_driver_sql("""
                DROP TRIGGER fixture_delegation_q48_storage_guard ON dayu_platform.unit_arm_continuation_checkpoints
            """)
        execution._settle_buy(admin, app, unit, claim)
        with executor.begin() as witness:
            v6._tenant(witness, keys)
            assert dict(witness.execute(_CALL, keys).mappings().one()) == delegated
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            current = dict(conn.execute(_CHECKPOINT, keys).mappings().one())
            assert (current["state"], current["row_version"], current["last_effect_kind"]) == (
                "SETTLED", old_version + 2, "SETTLEMENT",
            )
            assert conn.execute(_SOURCES, keys).one()[-1] == 1
