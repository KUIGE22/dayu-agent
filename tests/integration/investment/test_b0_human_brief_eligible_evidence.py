"""在隔离库中核对原生合成结算截点的简报证据正文。"""

from json import loads
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as genesis
from tests.integration.investment import test_b0_human_brief_input_seal as seal
from tests.integration.investment import test_b0_human_brief_outcome_items as items
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_ledger_integrity_t1_publication as q84
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_ledger_safety_incident as q45
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-eligible-evidence.sql"
_PIN = "f29c50bffe0f6833a54da86044e4ce958a4ddc92b09aa654b371df003308ad5d"
_ENTRY = "_build_eligible_brief_evidence_v1"
_READ = text(f"""
    SELECT b.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) b
""")
_LEDGER_TX = text("""
    SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.experiment_id,t.portfolio_id)=(:tenant_id,:experiment_id,:portfolio_id)
        AND t.transaction_kind='T1_RELEASE'
""")
_CLAIMS = text("""
    SELECT c.claim_id,c.display_text,c.claim_sha256,t.citation_ordinal,t.citation_sha256,t.item_sha256
    FROM dayu_platform.agent_assessment_claims c
    JOIN dayu_platform.agent_assessment_citations t USING (tenant_id,assessment_id,assessment_version)
    WHERE c.tenant_id=:tenant_id AND t.target_kind='CLAIM' AND t.target_claim_id=c.claim_id
    ORDER BY c.claim_ordinal,t.citation_ordinal
""")
_Rows = eligible._Row


def _install(conn: Connection) -> None:
    """先安装既有截点读者，再安装私有证据生成器。"""
    conn.exec_driver_sql(codec._pinned(items._SQL, items._PIN).decode(), execution_options=archive._NO_PARAMETERS)
    seal.install_human_brief_input_seal_fixture(conn)
    for source, pin in (
        (trace._PATH / "human-brief-thresholds.sql", trace._THRESHOLD_PIN),
        (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
        (_SQL, _PIN),
    ):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)


def _read(conn: Connection, keys: _Rows) -> tuple[bytes, str]:
    """在租户约束和指定所有者角色下读取正文与摘要。"""
    v6._tenant(conn, keys)
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    raw, digest = conn.execute(_READ, keys).one()
    assert isinstance(raw, bytes) and isinstance(digest, str)
    return raw, digest


def test_eligible_evidence_rehydrates_citations_billing_and_native_incident(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用原生 O15、O33、Q84 和 O45 验证规范证据正文与精确重放。"""
    admin, app = shadow_v6_candidate_pg
    keys, outcome = eligible.publish_eligible_outcomes(admin, app, monkeypatch, prepare_brief_policy=policy.prepare_brief_policy_fixture)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        _install(conn)
        q84.install_ledger_integrity_t1_publication_fixture(conn)
        q45._install(conn)
        genesis.seed_brief_incident_genesis_fixture(conn, keys)
        ledger = dict(conn.execute(_LEDGER_TX, keys).mappings().one())
        expected_claims = conn.execute(_CLAIMS, keys).all()

    with system.staged_system_engine(admin) as executor:
        verified = q84.publish_staged_t1_imbalance_fixture(admin, executor, {**keys, **ledger})
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            incident = dict(conn.execute(q45._APPEND, {**keys, **verified}).mappings().one())
            brief = dict(conn.execute(seal._SEAL, keys).mappings().one())
        v6._assert_rejected(executor, _READ, {**keys, **brief}, "42501", f"permission denied for function {_ENTRY}")

    params = {**keys, **brief}
    v6._assert_rejected(app, _READ, params, "42501", f"permission denied for function {_ENTRY}")
    stable = admin.execution_options(isolation_level="REPEATABLE READ")
    with stable.begin() as conn:
        raw, digest = _read(conn, params)
    with stable.begin() as conn:
        assert _read(conn, params) == (raw, digest)
        with pytest.raises(DBAPIError) as wrong, conn.begin_nested():
            conn.execute(_READ, {**params, "brief_input_sha256": "a" * 64}).one()
        o44._assert_rejection(wrong.value, "23514", "ELIGIBLE_BRIEF_EVIDENCE_INVALID")
    with stable.begin() as conn:
        v6._tenant(conn, keys)
        with conn.begin_nested() as tamper:
            # Isolated corruption canary: change text while keeping the Q63/Q72 digest fields.
            conn.exec_driver_sql("ALTER TABLE dayu_platform.agent_assessment_claims DISABLE TRIGGER USER")
            assert conn.execute(text("""
                UPDATE dayu_platform.agent_assessment_claims SET display_text='synthetic corrupted text'
                WHERE tenant_id=:tenant_id AND claim_ordinal=0
            """), keys).rowcount == 1
            with pytest.raises(DBAPIError) as provenance, conn.begin_nested():
                _read(conn, params)
            o44._assert_rejection(provenance.value, "23514", "ELIGIBLE_BRIEF_EVIDENCE_INVALID")
            tamper.rollback()
        assert _read(conn, params) == (raw, digest)
    data: JsonValue = loads(raw)
    assert isinstance(data, dict) and codec._canonical(data) == raw
    boundary = data["common_boundary"]
    assert isinstance(boundary, list) and boundary[6] == outcome["outcome_snapshot_sha256"]
    preimage = boundary + [data["policy_bytes_sha256"], brief["brief_input_sha256"], brief["item_manifest_root_sha256"], data]
    assert digest == codec._domain_hash("DAYU_ELIGIBLE_BRIEF_EVIDENCE_V1", codec._canonical(preimage))

    claims = data["assessment_claims"]
    assert isinstance(claims, list) and len(claims) == 2
    cited: list[tuple[JsonValue, ...]] = []
    for claim in claims:
        assert isinstance(claim, dict) and isinstance(citations := claim["citations"], list) and citations
        for cite in citations:
            assert isinstance(cite, dict)
            cited.append((claim["claim_id"], claim["display_text"], claim["claim_sha256"],
                          cite["citation_ordinal"], cite["citation_sha256"], cite["item_sha256"]))
    assert cited == [tuple(row) for row in expected_claims]
    billing = data["billing"]
    assert isinstance(billing, list)
    bill, = billing
    assert isinstance(bill, dict) and (bill["effective_basis"], bill["billing_status"], bill["billing_limitation"]) == (
        "MAX", "UNAVAILABLE", "ACTUAL_MATCHED_BILL_NOT_AVAILABLE_AT_CUT",
    )
    allocations = bill["allocations"]
    assert isinstance(allocations, list) and allocations
    amounts = [entry["allocated_minor"] for entry in allocations if isinstance(entry, dict)]
    assert len(amounts) == len(allocations) and all(isinstance(amount, int) for amount in amounts)
    assert sum(amount for amount in amounts if isinstance(amount, int)) == bill["effective_minor"]
    events = data["latest_settlement_events"]
    assert isinstance(events, list)
    terminal, = events
    assert isinstance(terminal, dict) and (terminal["economic_state"], terminal["knowledge_commit_ordinal"]) == ("SETTLED", 4)
    safety = data["safety_incidents"]
    assert isinstance(safety, list)
    persisted, = safety
    assert isinstance(persisted, dict) and persisted["incident_sha256"] == incident["incident_sha256"]
    witness = data["matched_precedence_witness"]
    assert isinstance(witness, dict) and witness["kind"] == "DERIVED_INCIDENT_PAUSE_WITNESS"
    outcomes = data["outcomes"]
    assert isinstance(outcomes, dict) and isinstance(pairs := outcomes["pair_comparisons"], list) and len(pairs) == 3
    cohort = data["paired_cohort_counts"]
    assert isinstance(cohort, list) and len(cohort) == 3
    assert all(isinstance(entry, dict) and entry["comparable_count"] == 1 for entry in cohort)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(trace._NO_WRITES).one() == (0, 0)
