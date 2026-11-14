"""Recompute O47 posting evidence from an actual original O15 settlement."""

from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.o28_research_parent import Row

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/ledger-integrity-t1-source.sql"
_PIN = "28d5bb8f69464f030ff75dee4c5522764e995b33d1b9dced2f911bf6449b3238"
_ENTRY = "_inspect_ledger_t1_posting_integrity_v1"
_CALL = text(f"""
    SELECT w.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:ledger_transaction_id,:transaction_version,CAST(:transaction_fingerprint AS char(64))) w
""")


def install_ledger_integrity_t1_source_fixture(conn: Connection) -> None:
    """Install the pinned private native-ledger witness."""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _inspect_source(conn: Connection, keys: Row) -> Row:
    """Read the exact scoped witness as the original function owner."""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    fields = dict(conn.execute(_CALL, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return fields


def test_original_o15_posting_verifier_distinguishes_real_source_drift(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """Exercise healthy, corrupted and missing retained postings without minting Q84."""
    admin, app = shadow_v6_candidate_pg
    cuts.deployment._install(admin)
    unit = settlement._seed_obligation(admin, full_history=True)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        cuts.install_common_outcome_cut_fixture(conn)
        conn.exec_driver_sql(f"""
            GRANT UPDATE (economic_state,closed_at,continuation_sha256,{cuts.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{cuts.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        assert settlement._settle(conn, unit)
        install_ledger_integrity_t1_source_fixture(conn)
        retained = dict(conn.execute(text("""
            SELECT t.tenant_id,t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,
                   t.transaction_amount_minor,t.effect_effect_bundle_id
            FROM dayu_platform.shadow_ledger_transactions t
            WHERE t.tenant_id=:tenant_id AND t.portfolio_id=:portfolio_id AND t.transaction_kind='T1_RELEASE'
        """), unit).mappings().one())
    keys = {**retained, "tenant": retained["tenant_id"]}
    v6._assert_rejected(app, _CALL, keys, "42501", f"permission denied for function {_ENTRY}")

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        healthy = _inspect_source(conn, keys)
        assert healthy["verification_kind"] is None
        assert healthy["expected_posting_count"] == healthy["observed_posting_count"] == 2
        assert healthy["expected_posting_root_sha256"] == healthy["observed_posting_root_sha256"]
        assert healthy["expected_posting_root_sha256"] == healthy["stored_posting_root_sha256"]
        assert healthy["observed_debit"] == healthy["observed_credit"] == keys["transaction_amount_minor"]
        for wrong, code in (
            ({"transaction_fingerprint": "a" * 64}, "23514"), ({"tenant_id": uuid4()}, "42501"),
        ):
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                _inspect_source(conn, {**keys, **wrong})
            o44._assert_rejection(rejected.value, code, (
                "SHADOW_AUTHORIZATION_DENIED" if code == "42501" else "LEDGER_T1_INTEGRITY_AUTHORITY_INVALID"
            ))
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as direct, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.shadow_ledger_postings SET created_at=created_at
                WHERE tenant_id=:tenant_id AND ledger_transaction_id=:ledger_transaction_id
            """), keys)
        assert isinstance(direct.value.orig, InsufficientPrivilege)
        assert direct.value.orig.sqlstate == "42501"
        conn.exec_driver_sql("RESET ROLE")
        with conn.begin_nested() as damage:
            # This isolated admin injection changes native data, not the fixture
            # verifier's expected source or its retained Q20 posting digest.
            changed = conn.execute(text("""
                UPDATE dayu_platform.shadow_ledger_postings SET debit=debit+1
                WHERE (tenant_id,ledger_transaction_id,transaction_version,posting_ordinal)
                    =(:tenant_id,:ledger_transaction_id,:transaction_version,0)
            """), keys)
            assert changed.rowcount == 1
            witness = _inspect_source(conn, keys)
            assert witness["verification_kind"] == "POSTING_IMBALANCE"
            assert witness["expected_posting_count"] == witness["observed_posting_count"] == 2
            assert witness["expected_posting_root_sha256"] == healthy["expected_posting_root_sha256"]
            assert witness["stored_posting_root_sha256"] == healthy["expected_posting_root_sha256"]
            assert witness["observed_posting_root_sha256"] != witness["expected_posting_root_sha256"]
            debit = witness["observed_debit"]
            credit = witness["observed_credit"]
            assert debit != credit and credit == healthy["observed_credit"]
            damage.rollback()
        with conn.begin_nested() as missing:
            deleted = conn.execute(text("""
                DELETE FROM dayu_platform.shadow_ledger_postings
                WHERE (tenant_id,ledger_transaction_id,transaction_version,posting_ordinal)
                    =(:tenant_id,:ledger_transaction_id,:transaction_version,1)
            """), keys)
            assert deleted.rowcount == 1
            witness = _inspect_source(conn, keys)
            assert witness["verification_kind"] == "POSTING_IMBALANCE"
            assert witness["expected_posting_count"] == 2 and witness["observed_posting_count"] == 1
            missing.rollback()
        with conn.begin_nested() as wrong_parent:
            assert conn.execute(text("""
                UPDATE dayu_platform.execution_effect_bundles SET child_manifest_root_sha256=repeat('b',64)
                WHERE tenant_id=:tenant_id AND execution_effect_bundle_id=:effect_effect_bundle_id
            """), keys).rowcount == 1
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                _inspect_source(conn, keys)
            o44._assert_rejection(invalid.value, "23514", "LEDGER_T1_INTEGRITY_AUTHORITY_INVALID")
            wrong_parent.rollback()
        assert _inspect_source(conn, keys) == healthy
        assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.ledger_integrity_incident_verifier_receipts").scalar_one() == 0
