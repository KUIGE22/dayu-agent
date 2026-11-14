"""Verify the isolated O42 assessment source against persisted native outcome seals."""

from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-assessment-claim-items.sql"
_PIN = "f006deebffc734b7e936e3effd6939cb45e68958559c9f2c8a6807260eae6a34"
_ENTRY = "_read_brief_assessment_claim_items_v1"
_READ = text(f"SELECT b.* FROM dayu_platform.{_ENTRY}({cuts._CUT_ARGS}) b")
_INVALID = "OUTCOME_BRIEF_ASSESSMENT_CLAIM_SOURCE_INVALID"
_Row = three._Row
_CLAIMS = text("""
    SELECT c.assessment_id,c.assessment_version,c.assessment_sha256,
           c.claim_ordinal,c.claim_id,c.claim_sha256,c.display_text,t.citation_ordinal
    FROM dayu_platform.assessment_correctness_labels l
    JOIN dayu_platform.agent_assessment_claims c USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id,
        assessment_execution_evidence_id,evidence_version,evidence_sha256,
        assessment_id,assessment_version,assessment_sha256)
    JOIN dayu_platform.agent_assessment_citations t USING (
        tenant_id,assessment_id,assessment_version,assessment_sha256)
    WHERE (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
      AND t.target_kind='CLAIM' AND t.target_claim_id=c.claim_id
    ORDER BY c.claim_ordinal,t.citation_ordinal
""")


def install_brief_assessment_claim_fixture(conn: Connection) -> None:
    """Install the pinned private assessment source reader."""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def advance_evaluated_assessment_population_fixture(conn: Connection, scope: _Row) -> None:
    """Advance the eligible fixture through its installed exact C12 and C10 guards."""
    v6._tenant(conn, scope)
    units = [dict(row) for row in conn.execute(text("""
        SELECT u.* FROM dayu_platform.quant_experiment_units u
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
    """), scope).mappings()]
    unit, = units
    assert unit["unit_state"] == "OUTCOME_PENDING" and unit["row_version"] == 3
    assert cas._cas(conn, cas._UNIT, unit, cas._unit_step("EVALUATED", "OUTCOME_COMPLETION", 4))
    before = cas._read(conn, cas._EXPERIMENT, scope)
    version = before["row_version"]
    assert before["state"] == "FROZEN" and isinstance(version, int)
    after = cas._cas(conn, cas._EXPERIMENT, before, {"state": "EVALUATED", "row_version": version + 1})
    assert after is not None
    assert after["frozen_materialized_unit_manifest_root_sha256"] == before[
        "frozen_materialized_unit_manifest_root_sha256"
    ]


@pytest.mark.parametrize("has_claims", [False, True], ids=["all-ineligible", "eligible-primary"])
def test_readonly_brief_claim_items_require_exact_outcome_seal_and_citation_census(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, *, has_claims: bool,
) -> None:
    """Reuse the native publication regressions as setup and capture their exact final Q53."""
    admin, app = shadow_v6_candidate_pg
    seen: _Row = {}
    verify_roots = publication._verify_roots

    def capture_cut(engine: Engine, keys: _Row, receipt: _Row) -> None:
        """Run the independent original root check before retaining the cut key."""
        verify_roots(engine, keys, receipt)
        assert not seen
        seen.update(keys)

    with monkeypatch.context() as patch:
        patch.setattr(publication, "_verify_roots", capture_cut)
        if has_claims:
            eligible.test_o33_publishes_eligible_realized_and_forward_outcomes_from_original_buy(
                shadow_v6_candidate_pg, patch,
            )
        else:
            publication.test_o33_publishes_native_all_ineligible_outcomes_and_replays_seven_roots_after_ack_loss(
                shadow_v6_candidate_pg, patch,
            )
    assert seen
    with admin.begin() as conn:
        v6._tenant(conn, seen)
        install_brief_assessment_claim_fixture(conn)
        expected = [dict(row) for row in conn.execute(_CLAIMS, seen).mappings()]
    v6._assert_rejected(app, _READ, seen, "42501", f"permission denied for function {_ENTRY}")

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, seen)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        items = [dict(row) for row in conn.execute(_READ, seen).mappings()]
        assert bool(items) is has_claims
        assert len(items) == len({row["claim_id"] for row in expected})
        assert len({item["source_sha256"] for item in items}) == len(items)
        for item in items:
            assert item["source_kind"] == "ASSESSMENT_CLAIM"
            matches = [c for c in expected if c["claim_id"] == item["ac_claim_id"]]
            assert matches
            for reference in matches:
                assert all(item[f"ac_{name}"] == reference[name] for name in (
                    "assessment_id", "assessment_version", "assessment_sha256", "claim_id", "claim_sha256",
                ))
            assert all(item[column] is None for column in (
                "brief_input_id", "input_item_ordinal", "input_item_sha256", "uo_unit_id", "po_arm_id",
            ))
        with pytest.raises(DBAPIError) as wrong, conn.begin_nested():
            conn.execute(_READ, {**seen, "outcome_snapshot_sha256": "0" * 64}).all()
        o44._assert_rejection(wrong.value, "23514", _INVALID)
    with rr.begin() as conn:
        v6._tenant(conn, seen)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert [dict(row) for row in conn.execute(_READ, seen).mappings()] == items

    if has_claims:
        with admin.begin() as conn:
            advance_evaluated_assessment_population_fixture(conn, seen)
        with rr.begin() as conn:
            v6._tenant(conn, seen)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert [dict(row) for row in conn.execute(_READ, seen).mappings()] == items
        with rr.begin() as conn:
            # Simulate a missing cited child inside a rolled-back test transaction.
            v6._tenant(conn, seen)
            with pytest.raises(DBAPIError) as incomplete, conn.begin_nested():
                citation = expected[0]
                assert conn.execute(text("""
                    DELETE FROM dayu_platform.agent_assessment_citations
                    WHERE (tenant_id,assessment_id,assessment_version,citation_ordinal)
                        =(:tenant_id,:assessment_id,:assessment_version,:citation_ordinal)
                """), {**seen, **citation}).rowcount == 1
                conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                conn.execute(_READ, seen).all()
            o44._assert_rejection(incomplete.value, "23514", _INVALID)
