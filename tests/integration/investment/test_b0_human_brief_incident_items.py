"""Exercise bounded native incident history across different database cuts."""

from pathlib import Path
from uuid import NAMESPACE_OID, uuid5

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_human_brief_incident_genesis as genesis
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-incident-items.sql"
_PIN = "9b8d27e7c82cbb32f760c3c5e4ec241643d14c751c5fc99f8dc33a9c1648f4ef"
_ENTRY = "_read_brief_safety_incident_items_v1"
_CAPTURER = "_capture_brief_incident_cut_v1"
_Q53 = "dayu_platform.common_outcome_snapshots"
_Q80 = "dayu_platform.human_decision_safety_incident_receipts"
_Q81 = genesis._GENESIS
_Q82 = genesis._HEAD
_SCOPE = "(tenant_id,experiment_id,experiment_version,experiment_config_sha256)"
_SCOPE_KEYS = "(:tenant_id,:experiment_id,:experiment_version,CAST(:experiment_config_sha256 AS char(64)))"
_COMMON = """
    (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
"""
_CUT_FILTER = ("incident_commit_ordinal", "incident_commit_sha256")
_INVALID = "SAFETY_INCIDENT_KNOWLEDGE_CUTOFF_INVALID"
_CAPTURE = text(f"""
    SELECT k.* FROM {_Q53} s CROSS JOIN LATERAL dayu_platform.{_CAPTURER}(s) k WHERE {_COMMON}
""")
_READ = text(f"""
    SELECT i.* FROM {_Q53} s JOIN {_Q81} c USING {_SCOPE}
    CROSS JOIN LATERAL dayu_platform.{_ENTRY}(s,
        jsonb_populate_record(c,jsonb_build_object('incident_commit_sha256',CAST(:incident_commit_sha256 AS text)))) i
    WHERE {_COMMON} AND c.incident_commit_ordinal=:incident_commit_ordinal ORDER BY i.si_incident_commit_ordinal
""")
_PREIMAGES = (
    ("knowledge_q080_content_json_v1", "knowledge_q052_content_json_v1"),
    ("knowledge_incident_subject_json_v1", "knowledge_settlement_genesis_root_preimage_v1"),
    ("knowledge_incident_manifest_preimage_v1", "knowledge_cost_genesis_root_preimage_v1"),
)


def install_brief_incident_items_fixture(conn: Connection) -> None:
    """Compare exact native codecs and install the private staged source."""
    genesis.install_brief_incident_genesis_fixture(conn)
    frozen = archive._archived_sql(genesis._ARCHIVE, genesis._ARCHIVE_PIN)
    sql = codec._pinned(_SQL, _PIN)
    for first, last in _PREIMAGES:
        begin = frozen.index(f"CREATE FUNCTION dayu_platform.{first}(".encode())
        end = frozen.index(f"CREATE FUNCTION dayu_platform.{last}(".encode())
        assert frozen[begin:end] in sql
    conn.exec_driver_sql(sql.decode(), execution_options=archive._NO_PARAMETERS)


def _append_fixture(conn: Connection, keys: Row, prior: Row, *, kind: str) -> Row:
    """Persist synthetic Q84 evidence and an exact-codec Q80/Q81/Q82 append."""
    # The ledger transaction is real in this synthetic DB. The reported
    # mismatch and owner append below are explicit fixtures pending native O45.
    ledger_id = uuid5(NAMESPACE_OID, f"synthetic-ledger-verifier:{keys['experiment_id']}:{kind}")
    parent = dict(conn.execute(text(f"""
        INSERT INTO dayu_platform.ledger_integrity_incident_verifier_receipts
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,ledger_transaction_id,transaction_version,
         transaction_fingerprint,ledger_receipt_id,ledger_receipt_version,verification_kind,
         expected_posting_count,observed_posting_count,expected_posting_root_sha256,observed_posting_root_sha256,
         verification_algorithm_version,ledger_receipt_sha256,observed_at,created_at)
        SELECT l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.arm_id,l.arm_code,
               l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.ledger_transaction_id,l.transaction_version,
               l.transaction_fingerprint,:id,1,:kind,2,1,repeat('1',64),repeat('2',64),1,repeat('3',64),
               s.cut_sealed_at-interval '1 day',statement_timestamp()
        FROM dayu_platform.common_outcome_ledger_cuts l JOIN {_Q53} s USING
          (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
           outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        WHERE {_COMMON} AND l.arm_code='Q0' RETURNING *
    """), {**keys, "id": ledger_id, "kind": kind}).mappings().one())
    event_id = uuid5(NAMESPACE_OID, f"synthetic-safety-event:{ledger_id}")
    values = {**keys, **parent, **{f"prior_{key}": prior[key] for key in (
        "incident_commit_ordinal", "incident_manifest_root_sha256", "incident_commit_sha256",
    )}, "event": event_id}
    cut = dict(conn.execute(text(f"""
        WITH base(e) AS (
            SELECT jsonb_populate_record(NULL::{_Q80},jsonb_build_object(
                'tenant_id',CAST(:tenant_id AS uuid),'experiment_id',CAST(:experiment_id AS uuid),
                'experiment_version',CAST(:experiment_version AS bigint),'experiment_config_sha256',CAST(:experiment_config_sha256 AS text),
                'incident_id',CAST(:event AS uuid),'incident_version',1,'incident_kind','LEDGER_INTEGRITY','incident_state','OPEN',
                'ledger_receipt_id',CAST(:ledger_receipt_id AS uuid),'ledger_receipt_version',CAST(:ledger_receipt_version AS bigint),
                'ledger_receipt_sha256',CAST(:ledger_receipt_sha256 AS text),'ledger_verification_kind',CAST(:verification_kind AS text),
                'observed_at',CAST(:observed_at AS timestamptz),'created_at',statement_timestamp()))
        ), subject(e) AS (
            SELECT jsonb_populate_record(e,jsonb_build_object('incident_subject_sha256',
                encode(sha256(dayu_platform.knowledge_incident_subject_preimage_v1(e)),'hex'))) FROM base
        ), event(e) AS (
            SELECT jsonb_populate_record(e,jsonb_build_object('incident_sha256',
                encode(sha256(dayu_platform.knowledge_incident_content_preimage_v1(e)),'hex'))) FROM subject
        ), hashed AS (
            SELECT e, p.incident_commit_ordinal+1 AS ordinal,
                encode(sha256(dayu_platform.knowledge_incident_manifest_preimage_v1(h,p,e)),'hex') AS root,
                encode(sha256(dayu_platform.knowledge_incident_commit_preimage_v1(h,p,e)),'hex') AS commitment
            FROM {_Q82} h JOIN {_Q81} p USING {_SCOPE} CROSS JOIN event
            WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)={_SCOPE_KEYS}
              AND (p.incident_commit_ordinal,p.incident_manifest_root_sha256,p.incident_commit_sha256)
               =(:prior_incident_commit_ordinal,:prior_incident_manifest_root_sha256,:prior_incident_commit_sha256)
        ), commit AS (
            INSERT INTO {_Q81} (tenant_id,experiment_id,experiment_version,experiment_config_sha256,incident_commit_ordinal,
                prior_incident_commit_ordinal,prior_incident_manifest_root_sha256,prior_incident_commit_sha256,
                incident_id,incident_version,incident_sha256,incident_manifest_root_sha256,incident_commit_sha256,created_at)
            SELECT (e).tenant_id,(e).experiment_id,(e).experiment_version,(e).experiment_config_sha256,ordinal,
                :prior_incident_commit_ordinal,:prior_incident_manifest_root_sha256,:prior_incident_commit_sha256,
                (e).incident_id,(e).incident_version,(e).incident_sha256,root,commitment,(e).created_at FROM hashed
            RETURNING *
        ), receipt AS (
            INSERT INTO {_Q80} SELECT (jsonb_populate_record(h.e,jsonb_build_object(
                'incident_commit_ordinal',h.ordinal,'incident_manifest_root_sha256',h.root,'incident_commit_sha256',h.commitment))).*
            FROM hashed h JOIN commit c ON c.incident_commit_ordinal=h.ordinal RETURNING incident_id
        )
        SELECT c.* FROM commit c JOIN receipt r USING (incident_id)
    """), values).mappings().one())
    assert conn.execute(text(f"""
        UPDATE {_Q82} SET head_incident_commit_ordinal=:incident_commit_ordinal,
            head_incident_manifest_root_sha256=:incident_manifest_root_sha256,head_incident_commit_sha256=:incident_commit_sha256,
            row_version=row_version+1,updated_at=:created_at
        WHERE {_SCOPE}={_SCOPE_KEYS} AND row_version=:prior_incident_commit_ordinal
    """), {**values, **cut}).rowcount == 1
    return cut


def _read(conn: Connection, keys: Row, cut: Row) -> list[Row]:
    """Read the immutable Q81 cut through the owner role."""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    rows = [dict(r) for r in conn.execute(_READ, {**keys, **{name: cut[name] for name in _CUT_FILTER}}).mappings()]
    conn.exec_driver_sql("RESET ROLE")
    return rows


def test_o42_retains_non_genesis_safety_incidents_after_head_advances(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """Capture current Q82 once, then replay an older Q81 during a later append."""
    admin, app = shadow_v6_candidate_pg
    ingress.deployment._install(admin)
    unit = settlement._seed_obligation(admin, full_history=True)
    three._seed_peer_portfolios(admin, unit)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        ingress.install_common_outcome_cut_fixture(conn)
        install_brief_incident_items_fixture(conn)
        conn.exec_driver_sql(f"""
            GRANT UPDATE (economic_state,closed_at,continuation_sha256,{ingress.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{ingress.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        assert settlement._settle(conn, unit)
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        experiment = {key: unit[key] for key in three._EXPERIMENT}
        boundary, arms, stamp = three._seal_fixture_cut(
            conn, experiment, unit, ordinals=(4, 1, 1), tail_kinds=("T1_RELEASE", "OPENING", "OPENING"),
            post_settlement=True, forward_count=1,
        )
        keys = {**boundary, "tenant": unit["tenant_id"]}
        review._seal_common(conn, boundary, unit, arms, stamp)
        zero = genesis.seed_brief_incident_genesis_fixture(conn, keys)
        first = _append_fixture(conn, keys, zero, kind="POSTING_IMBALANCE")

    v6._assert_rejected(
        app, text(f"SELECT dayu_platform.{_CAPTURER}(NULL::{_Q53})"),
        keys, "42501", f"permission denied for function {_CAPTURER}",
    )
    v6._assert_rejected(
        app, text(f"SELECT dayu_platform.{_ENTRY}(NULL::{_Q53},NULL::{_Q81})"),
        keys, "42501", f"permission denied for function {_ENTRY}",
    )
    with rr.begin() as old:
        v6._tenant(old, keys)
        assert _read(old, keys, zero) == []
        initial = _read(old, keys, first)
        assert len(initial) == 1
        item = initial[0]
        assert item["source_kind"] == "SAFETY_INCIDENT"
        assert item["si_incident_kind"] == "LEDGER_INTEGRITY" and item["si_incident_state"] == "OPEN"
        assert all(item[f"si_{name}"] == first[name] for name in (
            "incident_id", "incident_version", "incident_sha256", "incident_commit_ordinal",
            "incident_manifest_root_sha256", "incident_commit_sha256",
        ))
        assert all(item[name] is None for name in ("brief_input_id", "input_item_ordinal", "ac_claim_id", "created_at"))
        with admin.begin() as append:
            v6._tenant(append, keys)
            second = _append_fixture(append, keys, first, kind="REVERSAL_GAP")
            assert _read(old, keys, first) == initial
        with pytest.raises(DBAPIError) as stale, old.begin_nested():
            old.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            old.execute(_CAPTURE, keys).one()
        o44._assert_rejection(stale.value, "40001", "could not serialize access due to concurrent update")

    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(conn.execute(_CAPTURE, keys).mappings().one()) == second
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        assert _read(conn, keys, first) == initial
        assert [row["si_incident_id"] for row in _read(conn, keys, second)] == [first["incident_id"], second["incident_id"]]
        with pytest.raises(DBAPIError) as bad_hash, conn.begin_nested():
            _read(conn, keys, {**first, "incident_commit_sha256": "f" * 64})
        o44._assert_rejection(bad_hash.value, "23514", _INVALID)
