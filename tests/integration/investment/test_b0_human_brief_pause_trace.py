"""核验同一封存 Q68 的安全事件首因和原生阈值首因。"""

from functools import partial
from json import loads
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_incident_items as safety
from tests.integration.investment import test_b0_human_brief_input_seal as sealing
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_PATH = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_PIN = "a46f0bea3f4a39e7e77b6245258328cb71187798939d0c4d9a22d700c14f6a42"
_THRESHOLD_PIN = "f0c76831ee862c39fb68b8b92248becdc83c3473ac2b6898b74357cf4caf2e3d"
_ENTRY = "_derive_proven_brief_pause_trace_v1"
_CALL = text(f"""
    SELECT t.* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform.{_ENTRY}(b) t
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
        =(:tenant_id,:brief_input_id,:brief_input_version)
""")
_NO_WRITES = text("""
    SELECT (SELECT count(*) FROM dayu_platform.human_decision_brief_precedence_traces),
           (SELECT count(*) FROM dayu_platform.human_decision_briefs)
""")
_Row = final._Row


def _derive(conn: Connection, brief: _Row) -> _Row:
    """以冻结 owner 读取草算的 Q69 形状，来源不符时抛异常。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    got = dict(conn.execute(_CALL, brief).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return got


@pytest.mark.parametrize("case", ["incident", "threshold", "unproven"])
def test_o42_derives_only_proven_first_pause_without_writing_q69_or_q60(
    shadow_v6_candidate_pg: tuple[Engine, Engine], case: str,
) -> None:
    """用实际 Q68 封存和既有回执复原首因，缺证据时保持关闭。"""
    admin, _ = shadow_v6_candidate_pg
    rules = () if case == "unproven" else policy._RULES
    unit = publication._install_and_seed(admin, prepare_brief_policy=partial(
        policy.prepare_brief_policy_fixture, threshold_rules=rules, security_audit_required=case == "incident",
    ))
    with admin.begin() as conn:
        sealing.install_human_brief_input_seal_fixture(conn)
        for filename, digest in (("human-brief-thresholds.sql", _THRESHOLD_PIN), ("human-brief-pause-trace.sql", _PIN)):
            conn.exec_driver_sql(codec._pinned(_PATH / filename, digest).decode(), execution_options=archive._NO_PARAMETERS)
        v6._tenant(conn, unit)
        head, _ = sealing.settlement.seed_settlement_knowledge_genesis(conn, unit)
        sealing.settlement._insert(conn, "settlement_knowledge_heads", head)
        assert conn.execute(text(f"""
            SELECT has_function_privilege(role_name,p.oid,'EXECUTE') FROM pg_catalog.pg_proc p
            CROSS JOIN unnest(ARRAY['dayu_platform_app','dayu_platform_audit','dayu_platform_system_executor']) role_name
            WHERE p.oid=to_regprocedure('dayu_platform.{_ENTRY}(dayu_platform.human_decision_brief_inputs)')
        """)).scalars().all() == [False, False, False]
    with system.staged_system_engine(admin) as executor:
        first: _Row | None = None
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as writer:
            v6._tenant(writer, keys)
            writer.execute(final._FINAL, keys).one()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            prior = incident.seed_brief_incident_genesis_fixture(conn, keys)
            if case == "incident":
                first = safety._append_fixture(conn, keys, prior, kind="REVERSAL_GAP")
        with rr.begin() as writer:
            v6._tenant(writer, keys)
            brief = dict(writer.execute(sealing._SEAL, keys).mappings().one())

    read_rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with read_rr.begin() as conn:
        v6._tenant(conn, keys)
        source_items = [dict(r) for r in conn.execute(sealing._READ, brief).mappings()]
        if case == "unproven":
            with pytest.raises(DBAPIError) as refused, conn.begin_nested():
                _derive(conn, brief)
            o44._assert_rejection(refused.value, "55000", "BRIEF_PAUSE_TRACE_UNPROVEN")
            assert conn.execute(_NO_WRITES).one() == (0, 0)
            return
        got = _derive(conn, brief)
        assert (got["precedence_ordinal"], got["condition_code"], got["matched"]) == (
            0, "PAUSE_SAFETY_OR_INTEGRITY", True,
        )
        assert got["created_at"] == brief["sealed_at"]
        ordinal = got["input_item_ordinal"]
        assert isinstance(ordinal, int)
        witness = source_items[ordinal]
        assert got["input_item_sha256"] == witness["input_item_sha256"]
        observed_raw = got["observed_value_bytes"]
        assert isinstance(observed_raw, bytes)
        observed: JsonValue = loads(observed_raw)
        assert isinstance(observed, dict)
        if case == "incident":
            assert witness == next(i for i in source_items if i["source_kind"] == "SAFETY_INCIDENT")
            assert observed["cause"] == "SAFETY_INCIDENT" and got["incident_sha256"] == witness["si_incident_sha256"]
            assert brief["safety_incident_item_count"] == 1
        else:
            assert witness["source_kind"] == "POLICY_SNAPSHOT"
            assert observed["cause"] == "STOP_THRESHOLD" and got["incident_id"] is None
            assert observed["source_item_sha256"] == next(i["input_item_sha256"] for i in source_items
                                                        if i["source_kind"] == "COST_SET")
        assert conn.execute(_NO_WRITES).one() == (0, 0)
        with pytest.raises(DBAPIError) as altered, conn.begin_nested():
            conn.exec_driver_sql("""
                ALTER TABLE dayu_platform.human_decision_brief_input_items DISABLE TRIGGER trg_brief_input_item_seal_v1
            """)
            assert conn.execute(text("""
                UPDATE dayu_platform.human_decision_brief_input_items SET source_sha256=repeat('f',64)
                WHERE tenant_id=:tenant_id AND brief_input_id=:brief_input_id AND input_item_ordinal=0
            """), brief).rowcount == 1
            _derive(conn, brief)
        o44._assert_rejection(altered.value, "23514", "BRIEF_PAUSE_TRACE_AUTHORITY_INVALID")
    if case == "incident":
        assert first is not None
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            later = safety._append_fixture(conn, keys, first, kind="POSTING_IMBALANCE")
            assert later["incident_commit_ordinal"] == 2
    with read_rr.begin() as readback:
        v6._tenant(readback, keys)
        assert _derive(readback, brief) == got
        assert readback.execute(_NO_WRITES).one() == (0, 0)
