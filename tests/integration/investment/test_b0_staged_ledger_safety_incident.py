"""用经原账本复算的源回执推进隔离 O45 和 Q68/Q72。"""

from pathlib import Path
from uuid import UUID, uuid4, uuid5

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_eligible_outcome_publication as outcomes
from tests.integration.investment import test_b0_human_brief_incident_genesis as genesis
from tests.integration.investment import test_b0_human_brief_input_seal as seal
from tests.integration.investment import test_b0_human_brief_outcome_items as items
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_ledger_integrity_t1_publication as source
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/staged-ledger-safety-incident.sql"
_PIN = "32c9f55c046a665954894a02d3c80ea8133534e8ae6eaefad54f02665500aea5"
_GUARD_ARCHIVE = "full88-knowledge-SQL-performance-and-install-fix-20261024"
_GUARD_PIN = "edba0563cef706798c3aa9ebf072e880c8873613868268cc0f7f2997ba32947d"
_TRIGGERS_PIN = "ecc74874428b0a49ebcc84532579d6ef6f210157175be08ae17396735a622f10"
_NAMESPACE = UUID("ba6c4d3b-8100-5be9-bb32-16fe3d2641cc")
_ENTRY = "append_staged_ledger_safety_incident_v1"
_APPEND = text(f"""
    SELECT r.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:ledger_receipt_id,CAST(:ledger_receipt_version AS bigint),CAST(:ledger_receipt_sha256 AS char(64))) r
""")
_COUNTS = text("""
    SELECT (SELECT count(*) FROM dayu_platform.human_decision_safety_incident_receipts),
           (SELECT count(*) FROM dayu_platform.human_decision_safety_incident_commits),
           (SELECT head_incident_commit_ordinal FROM dayu_platform.human_decision_safety_incident_heads)
""")
_ACK = "synthetic O45 COMMIT acknowledgement loss"


def _install(conn: Connection) -> None:
    """安装独占候选并挂载两个原始的延迟配对守卫。"""
    if not conn.exec_driver_sql("SELECT EXISTS (SELECT FROM pg_extension WHERE extname='uuid-ossp')").scalar_one():
        conn.exec_driver_sql("""
            CREATE SCHEMA dayu_ineligible_identity;
            REVOKE ALL ON SCHEMA dayu_ineligible_identity FROM PUBLIC;
            CREATE EXTENSION "uuid-ossp" WITH SCHEMA dayu_ineligible_identity;
        """, execution_options=archive._NO_PARAMETERS)
    assert conn.exec_driver_sql("""
        SELECT EXISTS (
            SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
            JOIN pg_depend d ON (d.refclassid,d.refobjid,d.classid,d.deptype)
                =('pg_extension'::regclass,e.oid,'pg_proc'::regclass,'e')
            JOIN pg_proc p ON p.oid=d.objid AND p.pronamespace=n.oid
            WHERE e.extname='uuid-ossp' AND n.nspname='dayu_ineligible_identity'
              AND p.oid=to_regprocedure('dayu_ineligible_identity.uuid_generate_v5(uuid,text)')
              AND p.prorettype='uuid'::regtype AND p.prokind='f'
        )
    """).scalar_one()
    candidate = codec._pinned(_SQL, _PIN).decode()
    with pytest.raises(DBAPIError) as unguarded, conn.begin_nested():
        conn.exec_driver_sql(candidate, execution_options=archive._NO_PARAMETERS)
    runtime._assert_rejection(unguarded.value, "23514", "STAGED_LEDGER_INCIDENT_NATIVE_GUARD_REQUIRED")
    original = archive._archived_sql(f"{_GUARD_ARCHIVE}/guard_incident_knowledge_exact_one_v1.sql", _GUARD_PIN)
    conn.exec_driver_sql(original.decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(f"""
        ALTER FUNCTION dayu_platform.guard_incident_knowledge_exact_one_v1() OWNER TO {v6._OWNER};
        REVOKE ALL ON FUNCTION dayu_platform.guard_incident_knowledge_exact_one_v1()
            FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
        GRANT SELECT (id) ON dayu_platform.organizations TO {v6._OWNER};
        GRANT SELECT ON dayu_platform.security_database_denial_authorities,
            dayu_platform.model_invocation_cost_resolutions TO {v6._OWNER};
        GRANT UPDATE (incident_version) ON dayu_platform.human_decision_safety_incident_receipts TO {v6._OWNER};
        GRANT UPDATE (incident_commit_ordinal) ON dayu_platform.human_decision_safety_incident_commits TO {v6._OWNER};
    """)
    trigger_bytes = archive._archived_sql(f"{_GUARD_ARCHIVE}/knowledge-triggers.sql", _TRIGGERS_PIN)
    begin = trigger_bytes.index(b"CREATE CONSTRAINT TRIGGER ct_incident_knowledge_exact_one")
    end = trigger_bytes.index(b"CREATE CONSTRAINT TRIGGER ct_cost_resolution_knowledge_exact_one", begin)
    conn.exec_driver_sql(trigger_bytes[begin:end].decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(candidate, execution_options=archive._NO_PARAMETERS)


def test_native_t1_ledger_incident_remains_exact_after_ack_loss_and_reaches_sealed_brief(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实 O15 分录产生 Q84，之后 O45 插入原生知识链，封存简报只读取该确证来源。"""
    admin, app = shadow_v6_candidate_pg
    keys, _ = outcomes.publish_eligible_outcomes(admin, app, monkeypatch, prepare_brief_policy=policy.prepare_brief_policy_fixture)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(codec._pinned(items._SQL, items._PIN).decode(), execution_options=archive._NO_PARAMETERS)
        seal.install_human_brief_input_seal_fixture(conn)
        source.install_ledger_integrity_t1_publication_fixture(conn)
        _install(conn)
        zero = genesis.seed_brief_incident_genesis_fixture(conn, keys)
        ledger = dict(conn.execute(text("""
            SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
            WHERE (t.tenant_id,t.experiment_id,t.portfolio_id)=(:tenant_id,:experiment_id,:portfolio_id)
              AND t.transaction_kind='T1_RELEASE'
        """), keys).mappings().one())

    with system.staged_system_engine(admin) as executor:
        verified = source.publish_staged_t1_imbalance_fixture(admin, executor, {**keys, **ledger})
        args = {**keys, **verified}
        v6._assert_rejected(app, _APPEND, args, "42501", f"permission denied for function {_ENTRY}")
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with pytest.raises(DBAPIError) as wrong, rr.begin() as conn:
            v6._tenant(conn, args)
            conn.execute(_APPEND, {**args, "ledger_receipt_id": uuid4()}).one()
        runtime._assert_rejection(wrong.value, "23514", "STAGED_T1_LEDGER_INTEGRITY_RECEIPT_INVALID")
        other_tenant = uuid4()
        with pytest.raises(DBAPIError) as denied, rr.begin() as conn:
            v6._tenant(conn, {**args, "tenant": other_tenant})
            conn.execute(_APPEND, args).one()
        runtime._assert_rejection(denied.value, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with pytest.raises(DBAPIError) as foreign, rr.begin() as conn:
            v6._tenant(conn, {**args, "tenant": other_tenant})
            conn.execute(_APPEND, {**args, "tenant_id": other_tenant}).one()
        runtime._assert_rejection(foreign.value, "23514", "STAGED_T1_LEDGER_INTEGRITY_RECEIPT_INVALID")
        receipt: Row = {}
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer, rr.begin() as stale:
            v6._tenant(stale, args)
            stale.exec_driver_sql("SELECT pg_current_snapshot()").scalar_one()
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """提交原子链后模拟客户端丢失确认。"""
                real_commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, args)
                    receipt.update(writer.execute(_APPEND, args).mappings().one())
            writer.invalidate()
            with pytest.raises(DBAPIError) as conflict, stale.begin_nested():
                stale.execute(_APPEND, args).one()
            runtime._assert_rejection(conflict.value, "40001", "STAGED_LEDGER_INCIDENT_RETRY")
        assert receipt["incident_commit_ordinal"] == 1
        assert receipt["observed_at"] == verified["observed_at"]
        version = receipt["experiment_version"]
        assert isinstance(version, int)
        assert receipt["incident_id"] == uuid5(_NAMESPACE, codec._canonical([
            "DAYU_STAGED_INCIDENT_V1", str(receipt["tenant_id"]), str(receipt["experiment_id"]),
            version, str(receipt["experiment_config_sha256"]),
            str(receipt["incident_kind"]), str(receipt["incident_subject_sha256"]),
        ]).decode())
        with rr.begin() as independent:
            assert independent.connection.driver_connection is not backend
            v6._tenant(independent, args)
            assert dict(independent.execute(_APPEND, args).mappings().one()) == receipt
            brief = dict(independent.execute(seal._SEAL, keys).mappings().one())
            assert (brief["state"], brief["safety_incident_item_count"], brief["incident_commit_sha256"]) == (
                "SEALED", 1, receipt["incident_commit_sha256"],
            )

    with admin.begin() as conn:
        v6._tenant(conn, args)
        assert conn.execute(_COUNTS).one() == (1, 2, 1)
        assert conn.execute(text("""
            SELECT prior_incident_commit_sha256 FROM dayu_platform.human_decision_safety_incident_commits
            WHERE incident_commit_ordinal=1
        """)).scalar_one() == zero["incident_commit_sha256"]
        saved, = [row for row in conn.execute(seal._READ, brief).mappings() if row["source_kind"] == "SAFETY_INCIDENT"]
        assert (saved["si_incident_id"], saved["si_incident_sha256"]) == (receipt["incident_id"], receipt["incident_sha256"])
        with pytest.raises(DBAPIError) as direct, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.human_decision_safety_incident_receipts SET created_at=created_at
            """))
        runtime._assert_rejection(direct.value, "23514", "STAGED_LEDGER_INCIDENT_IMMUTABLE")
