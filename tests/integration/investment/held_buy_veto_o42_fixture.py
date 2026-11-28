"""从已封存的三臂 BUY/VETO 结果原生封存 P09 Q68/Q72。"""

from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_assessment_claim_items as claims
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as legacy
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_history_capacity as capacity
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row

_ACK = "synthetic held BUY/VETO O42 commit acknowledgement loss"
_BRIEF = text("""
    SELECT b.* FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.outcome_snapshot_id,b.outcome_snapshot_version,b.outcome_snapshot_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_ITEM_COUNT = text("""
    SELECT count(*) FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
           i.outcome_snapshot_id,i.outcome_snapshot_version,i.outcome_snapshot_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_EVENT = text("""
    SELECT e.*,dayu_platform._read_o15_p09_terminal_clock_v2(e,k) AS authenticated
    FROM dayu_platform.shadow_settlement_obligation_events e
    JOIN dayu_platform.settlement_knowledge_commits k USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,knowledge_commit_ordinal,
         knowledge_manifest_root_sha256,knowledge_commit_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
      AND e.event_kind='SETTLED'
""")
_BILL = text("""
    SELECT DISTINCT r.invocation_id,r.invocation_version,r.intent_sha256,r.cost_resolution_id,
        r.cost_resolution_version,r.cost_resolution_sha256,r.effective_cost_basis,r.billing_status,
        r.effective_charge_minor,r.adjustment_minor,b.bill_match_generation,b.match_id,b.match_version,b.match_sha256
    FROM dayu_platform.model_cost_set_entries x
    JOIN dayu_platform.model_invocation_cost_resolutions r USING
        (tenant_id,invocation_id,invocation_version,intent_sha256,cost_resolution_id,
         cost_resolution_version,cost_resolution_sha256,cost_knowledge_commit_ordinal,
         cost_knowledge_manifest_root_sha256,cost_knowledge_commit_sha256)
    JOIN dayu_platform.provider_bill_matches b
      ON (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
          b.match_id,b.match_version,b.match_sha256,b.billing_status)
       = (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.billing_source_generation,
          r.billing_source_id,r.billing_source_version,r.billing_source_sha256,r.billing_status)
    WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version,x.cost_set_sha256)
        =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256)
      AND b.source_kind='BILL_LINE'
""")
_CALIBRATION = text("""
    SELECT metric_sha256 FROM dayu_platform.assessment_calibration_metrics
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_SCOPE = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
    "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256", "horizon_id",
    "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
)
_INCIDENT_COMMIT = ("incident_commit_ordinal", "incident_manifest_root_sha256", "incident_commit_sha256")


def prepare_held_buy_veto_o42_policy_fixture(conn: Connection, scope: Row) -> None:
    """在合成 full34 初次使用前绑定简报规范字节和精确账本门槛。"""
    gate._prepare_policy(conn, scope)


def install_held_buy_veto_o42_fixture(conn: Connection) -> None:
    """三臂原生结果所有者就绪后，安装 V1 和 V2 封存、账本门槛及恢复读取器。"""
    conn.exec_driver_sql(codec._pinned(outcomes._SQL, outcomes._PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)
    legacy.install_human_brief_input_seal_fixture(conn)
    p09.install_p09_brief_input_fixture(conn)
    metrics.install_p09_brief_recovery_metrics_fixture(conn)
    conn.exec_driver_sql(codec._pinned(gate._SOURCE, gate._PIN).decode(),
                         execution_options=archive._NO_PARAMETERS)


def approve_held_buy_veto_ledger_gate_fixture(admin: Engine, scope: Row) -> Row:
    """在首次 Q53 插入前由独立受限审核人批准所选原生账本剖面。"""
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        parent = dict(conn.execute(policy._POLICY, scope).mappings().one())
        assert isinstance(wire := parent["policy_bytes"], bytes)
    params: Row = {**parent, **scope, "policy_bytes_sha256": sha256(wire).hexdigest(),
                   "profile_code": gate._PROFILE, "gate_code": gate._GATE, "review_id": uuid4(),
                   "review_sha256": sha256(b"synthetic held BUY/VETO independent ledger gate").hexdigest()}
    with gate._reviewer(admin) as reviewer, reviewer.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(gate._INSERT, params).rowcount == 1
    return params


def _observe_brief(admin: Engine, keys: Row, writer_pid: int) -> list[Row]:
    """由另一物理数据库后端只读观察同一 Q53 的简报输入。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != writer_pid
        parents = [dict(row) for row in conn.execute(_BRIEF, keys).mappings()]
        assert conn.execute(_ITEM_COUNT, keys).scalar_one() == sum(row["expected_item_count"] for row in parents)
        return parents


def _first_seal(
    admin: Engine, rr: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch, *, expected_count: int,
) -> tuple[Row, int]:
    """先完整执行并回滚，再真实提交且丢失确认，两次均核对外部不可见。"""
    receipt: Row = {}
    pid: int | None = None
    with rr.begin() as trial:
        v6._tenant(trial, keys)
        trial_pid = trial.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        with trial.begin_nested() as scratch:
            pending = dict(trial.execute(p09._SEAL, keys).mappings().one())
            assert (pending["state"], pending["expected_item_count"]) == ("SEALED", expected_count)
            assert _observe_brief(admin, keys, trial_pid) == []
            scratch.rollback()
    assert _observe_brief(admin, keys, trial_pid) == []

    commit = rr.dialect.do_commit
    with rr.connect() as writer:
        backend = writer.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """在服务端已持久提交的准确目标连接上模拟确认丢失。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as fault:
            fault.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, keys)
                pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                assert type(pid) is int
                receipt.update(writer.execute(p09._SEAL, keys).mappings().one())
                assert _observe_brief(admin, keys, pid) == []
        writer.invalidate()
    assert type(pid) is int and receipt
    return receipt, pid


def _verify_sources(conn: Connection, common: Row, retained: Row, safety_event: Row | None) -> None:
    """以物理 Q55/Q56/Q59、原评估主张和 Q51/Q52 核对类型化来源集合与摘要。"""
    items = [dict(row) for row in conn.execute(legacy._READ, retained).mappings()]
    assert [row["input_item_ordinal"] for row in items] == list(range(len(items)))
    assert all(row["brief_input_sha256"] == retained["brief_input_sha256"] for row in items)
    assert len({row["input_item_sha256"] for row in items}) == len(items)
    expected = {
        "PORTFOLIO_OUTCOME": 3, "UNIT_OUTCOME": 3, "PAIR_COMPARISON": 3, "CALIBRATION": 16,
        "COST_SET": 1, "POLICY_SNAPSHOT": 1, "ASSESSMENT_CLAIM": 2, "BILLING_STATUS": 1,
    }
    if safety_event is not None:
        expected["SAFETY_INCIDENT"] = 1
        [item] = [row for row in items if row["source_kind"] == "SAFETY_INCIDENT"]
        assert all(item[f"si_{key}"] == safety_event[key] for key in (
            "incident_id", "incident_version", "incident_kind", "incident_state", "incident_sha256", *_INCIDENT_COMMIT,
        ))
    assert len(items) == retained["expected_item_count"] == sum(expected.values())
    assert Counter(row["source_kind"] for row in items) == expected
    for kind, stem in (("PORTFOLIO_OUTCOME", "po"), ("UNIT_OUTCOME", "uo")):
        assert {row[f"{stem}_arm_code"] for row in items if row["source_kind"] == kind} == {"Q0", "A1", "A2"}
    assert {(row["pd_left_arm_code"], row["pd_right_arm_code"]) for row in items
            if row["source_kind"] == "PAIR_COMPARISON"} == {("Q0", "A1"), ("Q0", "A2"), ("A1", "A2")}
    assert {row["cal_metric_sha256"] for row in items if row["source_kind"] == "CALIBRATION"} == set(
        conn.execute(_CALIBRATION, common).scalars(),
    )
    claim_fields = ("assessment_id", "assessment_version", "assessment_sha256", "claim_id", "claim_sha256")
    assert {tuple(item[f"ac_{key}"] for key in claim_fields) for item in items
            if item["source_kind"] == "ASSESSMENT_CLAIM"} == {
        tuple(row[key] for key in claim_fields) for row in conn.execute(claims._CLAIMS, common).mappings()
    }
    billed, = [row for row in items if row["source_kind"] == "BILLING_STATUS"]
    source = conn.execute(_BILL, common).mappings().one()
    assert (source["effective_cost_basis"], source["billing_status"], source["effective_charge_minor"],
            source["adjustment_minor"], source["bill_match_generation"]) == ("ACTUAL", "MATCHED", 3, -1, 2)
    assert all(billed[f"bs_{key}"] == source[key] for key in (
        "invocation_id", "invocation_version", "cost_resolution_id", "cost_resolution_version", "cost_resolution_sha256",
        "effective_cost_basis", "billing_status", "bill_match_generation", "match_id", "match_version", "match_sha256",
    ))
    assert billed["bs_invocation_intent_sha256"] == source["intent_sha256"]
    p09._verify_staged_hashes(conn, retained)


def _verify_recovery(conn: Connection, event: Row, retained: Row) -> None:
    """用原 O15 实际业务时间和观察策略独立复算单例恢复指标。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = metrics._read(conn, retained)
    wire = result["evidence_bytes"]
    assert isinstance(wire, bytes)
    evidence: JsonValue = loads(wire)
    assert isinstance(evidence, dict) and evidence["complete_obligation_count"] == 1
    members = evidence["members"]
    assert isinstance(members, list) and len(members) == 1 and isinstance(member := members[0], dict)
    assert (member["latest_state"], member["first_terminal_state"], member["first_terminal_event_sha256"],
            member["latest_event_sha256"], member["open_input_item_sha256"]) == (
        "SETTLED", "SETTLED", event["event_sha256"], event["event_sha256"], None,
    )
    assert isinstance(available := event["original_available_at"], datetime)
    assert isinstance(finished := event["business_effective_at"], datetime)
    assert isinstance(deadline := event["deadline_at"], datetime)
    assert isinstance(settings := evidence["policy"], dict) and isinstance(limits := settings["limits"], dict)
    slo = limits["recovery_slo_us"]
    assert type(slo) is int
    success = int((finished - available) // timedelta(microseconds=1) <= slo and finished < deadline)
    assert (result["expected_count"], result["matured_count"], result["successful_count"],
            result["success_rate_ppm"]) == (1, 1, success, success * 1_000_000)


def seal_held_buy_veto_brief_inputs(
    admin: Engine, app: Engine, keys: Row, common: Row, monkeypatch: pytest.MonkeyPatch,
    *, before_seal_incident: Callable[[Engine, Engine, Row], tuple[Row, Row]] | None = None,
) -> tuple[Row, tuple[Row, Row] | None]:
    """经回滚和真实确认丢失后读回封存输入，并返回实际事件及证明（如有）。"""
    assert (common["snapshot_state"], common["row_version"], common["expected_calibration_metric_count"]) == (
        "SEALED", 2, 16,
    )
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        event = dict(conn.execute(_EVENT, keys).mappings().one())
        assert event["authenticated"] is True and event["created_at"] == event["business_effective_at"]
        genesis = incident.seed_brief_incident_genesis_fixture(conn, keys)
    v6._assert_rejected(app, p09._SEAL, keys, "42501", f"permission denied for function {p09._ENTRY}")
    incident_and_proof: tuple[Row, Row] | None = None
    safety_event: Row | None = None
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        if before_seal_incident is not None:
            incident_and_proof = before_seal_incident(admin, executor, keys)
            safety_event, _ = incident_and_proof
            assert safety_event["incident_commit_ordinal"] == 1 and safety_event["incident_state"] == "OPEN"
        v6._assert_rejected(rr, p09._SEAL, keys, "55000", "BRIEF_P09_HISTORY_CAPACITY_UNAVAILABLE")
        if safety_event is None:
            p09._approve_capacity(admin, keys)
        else:
            capacity.approve_p09_capacity_fixture(admin, keys, limits=(5, 4, 2, 1))
        retained, pid = _first_seal(admin, rr, keys, monkeypatch, expected_count=30 + int(safety_event is not None))
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert replay.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
            assert dict(replay.execute(p09._SEAL, keys).mappings().one()) == retained
    assert _observe_brief(admin, keys, pid) == [retained]
    assert all(retained[key] == common[key] for key in _SCOPE)
    assert (retained["state"], retained["row_version"], retained["brief_input_version"],
            retained["open_continuation_item_count"], retained["continuation_incident_item_count"],
            retained["safety_incident_item_count"]) == ("SEALED", 1, 2, 0, 0, int(safety_event is not None))
    assert all(retained[key] == event[key] for key in (
        "knowledge_commit_ordinal", "knowledge_manifest_root_sha256", "knowledge_commit_sha256",
    ))
    assert retained["last_observed_event_ordinal"] == event["event_ordinal"]
    incident_cut = safety_event if safety_event is not None else genesis
    assert all(retained[key] == incident_cut[key] for key in _INCIDENT_COMMIT)
    observation = retained["settlement_observation_cutoff_at"]
    assert retained["created_at"] == retained["sealed_at"] == observation
    assert isinstance(observation, datetime)
    assert all(isinstance(stamp, datetime) and stamp <= observation for stamp in (
        common["sealed_at"], event["created_at"], incident_cut["created_at"],
    ))
    rr_reader = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr_reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        assert dict(conn.execute(publication._ROW, keys).mappings().one()) == common
        assert dict(conn.execute(_EVENT, keys).mappings().one()) == event
        _verify_sources(conn, common, retained, safety_event)
    with rr_reader.begin() as conn:
        v6._tenant(conn, keys)
        _verify_recovery(conn, event, retained)
    return retained, incident_and_proof
