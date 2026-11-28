"""在隔离数据库验证使用原生阈值与已审核账本来源派生暂停证据。"""

from base64 import b64decode, b64encode
from hashlib import sha256
from json import loads
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_incident_items as safety
from tests.integration.investment import test_b0_human_brief_input_seal as sealing
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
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
_SOURCE = trace._PATH / "human-brief-threshold-pause-witness.sql"
_PIN = "f05c2031effb0b8fbb5b77bea73e3c7c14baa88f182a2f4af9eb55e24125bb68"
_ENTRY = "_read_brief_threshold_pause_witness_v1"
_READ = text(f"""
    SELECT (w.trace).*,w.observations_bytes,w.observations_sha256,w.ledger_gate_evidence_sha256
    FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform.{_ENTRY}(b) w
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
        =(:tenant_id,:brief_input_id,:brief_input_version)
""")
_Row = final._Row


def _read(conn: Connection, brief: _Row) -> _Row:
    """使用原函数 owner 读取封存 Q68 的证据，权限或源不符时传播异常。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    row = dict(conn.execute(_READ, brief).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return row


def _prepare(conn: Connection, scope: _Row, *, rules: tuple[JsonValue, ...] = policy._RULES) -> _Row:
    """给合成 Q09 设置明确的阈值规则与独立审核所用账本门槛声明。"""
    row = policy.prepare_brief_policy_fixture(conn, scope, threshold_rules=rules)
    wire = row["policy_bytes"]
    assert isinstance(wire, bytes)
    document: JsonValue = loads(wire)
    assert isinstance(document, dict) and isinstance(envelope := document["brief_policy"], dict)
    raw = envelope["canonical_bytes_base64"]
    assert isinstance(raw, str)
    body: JsonValue = loads(b64decode(raw, validate=True))
    assert isinstance(body, dict)
    body["required_external_gate_codes"] = [gate._GATE]
    encoded = codec._canonical(body)
    digest = sha256(encoded).hexdigest()
    envelope.update(byte_length=len(encoded), canonical_bytes_base64=b64encode(encoded).decode(), raw_sha256=digest)
    document["brief_policy_sha256"] = digest
    updated = codec._canonical(document)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire,brief_policy_sha256=:digest
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), {**row, "wire": updated, "digest": digest}).rowcount == 1
    return {**row, "policy_bytes": updated, "policy_bytes_sha256": sha256(updated).hexdigest(),
            "brief_policy_sha256": digest}


@pytest.mark.parametrize("case", ["threshold", "earlier_incident", "unreviewed"])
def test_native_threshold_pause_requires_proven_precedence_and_retains_all_observations(
    shadow_v6_candidate_pg: tuple[Engine, Engine], case: str,
) -> None:
    """用真实 O33 与 O42 产出验证原生阈值、拒绝优先事件及零 Q69/Q60 写入。"""
    admin, _ = shadow_v6_candidate_pg
    unit = publication._install_and_seed(admin, prepare_brief_policy=_prepare)
    with admin.begin() as conn:
        sealing.install_human_brief_input_seal_fixture(conn)
        for file, digest in (
            (trace._PATH / "human-brief-thresholds.sql", trace._THRESHOLD_PIN),
            (gate._SOURCE, gate._PIN), (_SOURCE, _PIN),
        ):
            conn.exec_driver_sql(codec._pinned(file, digest).decode(), execution_options=archive._NO_PARAMETERS)
        v6._tenant(conn, unit)
        head, _ = sealing.settlement.seed_settlement_knowledge_genesis(conn, unit)
        sealing.settlement._insert(conn, "settlement_knowledge_heads", head)
        authority = dict(conn.execute(policy._POLICY, unit).mappings().one())
        wire = authority["policy_bytes"]
        assert isinstance(wire, bytes)
        assert conn.execute(text(f"""
            SELECT has_function_privilege(r, p.oid, 'EXECUTE')
            FROM pg_proc p CROSS JOIN unnest(ARRAY['dayu_platform_app','dayu_platform_audit',
                'dayu_platform_system_executor','dayu_brief_gate_reviewer']) r
            WHERE p.oid=to_regprocedure('dayu_platform.{_ENTRY}(dayu_platform.human_decision_brief_inputs)')
        """)).scalars().all() == [False, False, False, False]

    if case != "unreviewed":
        review = {**authority, **unit, "profile_code": gate._PROFILE, "gate_code": gate._GATE, "review_id": uuid4(),
                  "review_sha256": sha256(b"synthetic threshold observation ledger review").hexdigest(),
                  "policy_bytes_sha256": sha256(wire).hexdigest()}
        with gate._reviewer(admin) as reviewer, reviewer.begin() as conn:
            v6._tenant(conn, review)
            assert conn.execute(gate._INSERT, review).rowcount == 1
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as writer:
            v6._tenant(writer, keys)
            writer.execute(final._FINAL, keys).one()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            genesis = incident.seed_brief_incident_genesis_fixture(conn, keys)
            if case == "earlier_incident":
                safety._append_fixture(conn, keys, genesis, kind="REVERSAL_GAP")
        with rr.begin() as writer:
            v6._tenant(writer, keys)
            brief = dict(writer.execute(sealing._SEAL, keys).mappings().one())

    read_rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with read_rr.begin() as conn:
        v6._tenant(conn, keys)
        if case != "threshold":
            expected_error = ("BRIEF_EXTERNAL_GATE_APPROVAL_UNAVAILABLE" if case == "unreviewed"
                              else "BRIEF_THRESHOLD_PAUSE_WITNESS_UNPROVEN")
            with pytest.raises(DBAPIError) as refused, conn.begin_nested():
                _read(conn, brief)
            o44._assert_rejection(refused.value, "55000", expected_error)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
            return
        got = _read(conn, brief)
        assert (got["precedence_ordinal"], got["condition_code"], got["matched"], got["incident_id"]) == (
            0, "PAUSE_SAFETY_OR_INTEGRITY", True, None,
        )
        kept = {r["source_kind"]: dict(r) for r in conn.execute(sealing._READ, brief).mappings()}
        policy_item = kept["POLICY_SNAPSHOT"]
        assert (got["input_item_ordinal"], got["input_item_sha256"]) == (
            policy_item["input_item_ordinal"], policy_item["input_item_sha256"],
        )
        raw = got["observations_bytes"]
        assert isinstance(raw, bytes)
        observations: JsonValue = loads(raw)
        assert isinstance(observations, list) and len(observations) == 2
        stop, promotion = observations
        assert isinstance(stop, dict) and isinstance(promotion, dict)
        assert (stop["rule_ordinal"], stop["threshold_code"], stop["requirement_met"], stop["pause_required"]) == (
            0, "ABOVE_MIN_COST", False, True,
        )
        assert stop["source_item_sha256"] == kept["COST_SET"]["input_item_sha256"]
        assert (promotion["rule_ordinal"], promotion["threshold_code"], promotion["requirement_met"],
                promotion["pause_required"]) == (1, "A1_RETURN_MIN", True, False)
        selected_raw = got["observed_value_bytes"]
        assert isinstance(selected_raw, bytes)
        selected: JsonValue = loads(selected_raw)
        assert isinstance(selected, dict)
        assert (selected["rule_ordinal"], selected["all_observations_sha256"], selected["ledger_gate_evidence_sha256"]) == (
            0, got["observations_sha256"], got["ledger_gate_evidence_sha256"],
        )
        receipt = gate._read(conn, keys)
        assert receipt["evidence_sha256"] == got["ledger_gate_evidence_sha256"]
        assert conn.execute(trace._NO_WRITES).one() == (0, 0)
    with read_rr.begin() as replay:
        v6._tenant(replay, keys)
        assert _read(replay, brief) == got
        assert replay.execute(trace._NO_WRITES).one() == (0, 0)
