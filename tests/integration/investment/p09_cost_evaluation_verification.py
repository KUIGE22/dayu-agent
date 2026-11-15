"""逐份验证双评估的合成费用谱系、P09 简报及应用确认。"""

from dataclasses import dataclass, field
from datetime import datetime
from json import loads
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.postgres_published_briefs import (
    BriefKey,
    PostgresPublishedBriefs,
    PublishedBrief,
    PublishedBriefAcknowledgement,
    PublishedBriefError,
)
from tests.integration.investment import test_b0_human_brief_eligible_pause as publication
from tests.integration.investment import test_b0_human_brief_input_seal as brief
from tests.integration.investment import test_b0_human_brief_open_settlement as opened
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_deadline_observation as deadline
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_cost_cuts as cuts
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

Row = deadline._Row
_BOUNDARY = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "outcome_snapshot_id",
    "outcome_snapshot_version", "outcome_snapshot_sha256", "horizon_id", "cost_cutoff_at", "cost_set_id",
    "cost_set_version", "cost_set_sha256", "evaluation_version",
)
_CUT = (
    "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_cut_sha256",
    "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256",
)
_RESOLUTION = ("cost_resolution_id", "cost_resolution_version", "cost_resolution_sha256")
_ALLOCATION = ("allocation_set_id", "allocation_set_version", "allocation_sha256")
_Q88 = text("""
    SELECT c.*
    FROM dayu_platform.model_cost_sets s
    JOIN dayu_platform.model_cost_knowledge_cuts c USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,horizon_id,evaluation_version,
        cost_cutoff_at,cost_set_id,cost_set_version,cost_knowledge_cut_id,cost_knowledge_cut_version,
        cost_knowledge_cut_sha256,cost_knowledge_commit_ordinal,cost_knowledge_manifest_root_sha256,
        cost_knowledge_commit_sha256,idempotency_request_id,request_identity_sha256
    )
    JOIN dayu_platform.cost_resolution_knowledge_commits k USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,cost_knowledge_commit_ordinal,
        cost_knowledge_manifest_root_sha256,cost_knowledge_commit_sha256
    )
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,s.horizon_id,
           s.evaluation_version,s.cost_cutoff_at,s.cost_set_id,s.cost_set_version,s.cost_set_sha256,s.state)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:horizon_id,
          :evaluation_version,:cost_cutoff_at,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED')
""")
_Q71 = text("""
    SELECT e.*
    FROM dayu_platform.model_cost_set_entries e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.horizon_id,
           e.evaluation_version,e.cost_cutoff_at,e.cost_set_id,e.cost_set_version,e.cost_set_sha256,e.cost_set_state)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:horizon_id,
          :evaluation_version,:cost_cutoff_at,:cost_set_id,:cost_set_version,:cost_set_sha256,'SEALED')
    ORDER BY e.entry_ordinal
""")
_ACTUAL_SOURCE = text("""
    SELECT l.*
    FROM dayu_platform.agent_research_invocations i
    JOIN dayu_platform.provider_bill_matches b USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,invocation_id,invocation_version,intent_sha256
    )
    CROSS JOIN LATERAL dayu_platform._read_staged_o31_actual_v1(i,b) l
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.invocation_id,
           b.invocation_version,b.intent_sha256,b.bill_match_generation,b.match_id,b.match_version,b.match_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:bs_invocation_id,
          :bs_invocation_version,:bs_invocation_intent_sha256,:bs_bill_match_generation,:bs_match_id,
          :bs_match_version,:bs_match_sha256)
""")
_ACK_ROWS = text("""
    SELECT operation_id,actor_id,brief_input_id,brief_input_version,brief_input_sha256,brief_id,brief_version,
           brief_sha256,recorded_at
    FROM dayu_shadow_execution.published_brief_acknowledgements_v1
    WHERE (tenant_id,actor_id,operation_id)=(:tenant,:actor,:operation)
""")


@dataclass(frozen=True, slots=True)
class VerifiedCostEvaluation:
    """保存已验证的同一截点、两次服务端封存及应用 ACK。"""

    scope: Row
    cost_set: Row
    resolution: Row
    allocation: Row
    brief_input: Row
    written: Row
    app_brief: PublishedBrief
    acknowledgement: PublishedBriefAcknowledgement
    actor: Row = field(repr=False)


def _identity(payload: Row, names: tuple[str, ...]) -> tuple[SqlScalar, ...]:
    """按已声明的字段顺序提取完整标识。"""
    return tuple(payload[name] for name in names)


def _brief_key(payload: Row, stem: str) -> BriefKey:
    """从持久行构造应用读取或确认所需的受限键。"""
    identifier, version, digest = _identity(payload, tuple(f"{stem}_{name}" for name in ("id", "version", "sha256")))
    assert isinstance(identifier, UUID) and isinstance(version, int) and isinstance(digest, str)
    return BriefKey(identifier, version, digest)


def _boundary_frame(payload: Row) -> list[JsonValue]:
    """按原编解码字段顺序构造独立摘要输入。"""
    frame: list[JsonValue] = []
    for name in _BOUNDARY:
        value = payload[name]
        if isinstance(value, UUID):
            value = str(value)
        if isinstance(value, datetime):
            value = codec._epoch_microseconds(value)
        assert isinstance(value, (int, str))
        frame.append(value)
    return frame


def _verify_cost_lineage(
    conn: Connection, retained: Row, cost_set: Row, resolution: Row, allocation: Row,
    billing_item: Row, cost_item: Row, actual: bool,
) -> None:
    """从同一物理边界读回 Q88/Q71/Q36，并独立复算 Q72 两个来源摘要。"""
    cut = dict(conn.execute(_Q88, retained).mappings().one())
    assert _identity(cut, _CUT) == _identity(cost_set, _CUT)
    assert cut["cost_cutoff_at"] == cut["cut_observed_at"] == cut["created_at"] == retained["cost_cutoff_at"]
    assert cut["cut_transaction_snapshot_xid"] is not None
    assert _identity(cut, _CUT[3:]) == _identity(resolution, _CUT[3:])
    bill_expected = {
        "invocation_id": resolution["invocation_id"], "invocation_version": resolution["invocation_version"],
        "invocation_intent_sha256": resolution["intent_sha256"],
        **{name: resolution[name] for name in _RESOLUTION},
        "effective_cost_basis": resolution["effective_cost_basis"], "billing_status": resolution["billing_status"],
        "bill_match_generation": resolution["billing_source_generation"], "match_id": resolution["billing_source_id"],
        "match_version": resolution["billing_source_version"], "match_sha256": resolution["billing_source_sha256"],
    }
    assert {name: billing_item[f"bs_{name}"] for name in bill_expected} == bill_expected
    frame = _boundary_frame(retained)
    allocation_roots = [cost_set["invocation_population_manifest_root_sha256"], cost_set["entry_manifest_root_sha256"]]
    leaf_fields = [billing_item[f"bs_{name}"] for name in (
        "invocation_id", "invocation_version", "invocation_intent_sha256", *_RESOLUTION,
        "bill_match_generation", "match_id", "match_version", "match_sha256", "billing_status", "effective_cost_basis",
    )]
    bill_frame: list[JsonValue] = list(frame)
    for value in (retained["evaluation_policy_sha256"], *allocation_roots, *leaf_fields):
        if isinstance(value, UUID):
            value = str(value)
        assert isinstance(value, (int, str))
        bill_frame.append(value)
    assert billing_item["source_sha256"] == codec._domain_hash(
        "DAYU_STAGED_OUTCOME_BRIEF_BILLING_SOURCE_V1", codec._canonical(bill_frame),
    )
    evaluation_policy, set_hash, entries_root = (
        retained["evaluation_policy_sha256"], cost_set["cost_set_sha256"], cost_set["entry_manifest_root_sha256"],
    )
    assert isinstance(evaluation_policy, str) and isinstance(set_hash, str) and isinstance(entries_root, str)
    assert cost_item["source_sha256"] == codec._domain_hash(
        "DAYU_STAGED_OUTCOME_BRIEF_SOURCE_V1",
        codec._canonical([*frame, evaluation_policy, "COST_SET", set_hash, entries_root, {}]),
    )

    entries = [dict(row) for row in conn.execute(_Q71, retained).mappings()]
    origins = [dict(row) for row in conn.execute(cuts._Q36_ROWS, allocation).mappings()]
    assert len(entries) == len(origins) == cost_set["expected_entry_count"] == allocation["expected_entry_count"]
    assert len(entries) > 0
    for ordinal, (entry, origin) in enumerate(zip(entries, origins, strict=True)):
        assert entry["entry_ordinal"] == origin["entry_ordinal"] == ordinal
        assert _identity(entry, _ALLOCATION) == _identity(origin, _ALLOCATION) == _identity(allocation, _ALLOCATION)
        assert _identity(entry, _RESOLUTION) == _identity(origin, _RESOLUTION) == _identity(resolution, _RESOLUTION)
        assert _identity(entry, _CUT[:3]) == _identity(cost_set, _CUT[:3])
        assert tuple(entry[f"cut_{name}"] for name in _CUT[3:]) == _identity(cost_set, _CUT[3:])
        assert _identity(entry, _CUT[3:]) == _identity(resolution, _CUT[3:])
        assert _identity(entry, ("effective_minor", "effective_cost_basis", "billing_status", "resolution_delta_minor")) == (
            resolution["effective_charge_minor"], resolution["effective_cost_basis"], resolution["billing_status"],
            resolution["adjustment_minor"],
        )
        assert _identity(entry, ("entry_sha256", "arm_allocated_minor", "shared_allocated_minor")) == _identity(
            origin, ("entry_sha256", "arm_allocated_minor", "shared_allocated_minor"),
        )
    assert _identity(allocation, ("source_effective_charge_minor", "source_effective_cost_basis",
                                  "source_billing_status", "source_adjustment_minor")) == _identity(
        resolution, ("effective_charge_minor", "effective_cost_basis", "billing_status", "adjustment_minor"),
    )
    if actual:
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        line = conn.execute(_ACTUAL_SOURCE, {**retained, **billing_item}).mappings().one()
        conn.exec_driver_sql("RESET ROLE")
        assert line["net_minor"] == resolution["effective_charge_minor"] == 3
        assert line["currency"] == resolution["currency"]
        assert line["net_minor"] == line["gross_minor"] + line["tax_minor"] - line["discount_minor"] - line["credit_minor"]


def _check_publication(
    conn: Connection, written: Row, retained: Row, cost_set: Row, resolution: Row, allocation: Row, actual: bool,
) -> None:
    """核对特定 Q68 的 typed Q72、Q69 首因以及三臂 Q55 的实际费用。"""
    rows = [dict(row) for row in conn.execute(brief._READ, retained).mappings()]
    assert all(_identity(item, _BOUNDARY) == _identity(retained, _BOUNDARY) for item in rows)
    cost_item, = [item for item in rows if item["source_kind"] == "COST_SET"]
    bill_item, = [item for item in rows if item["source_kind"] == "BILLING_STATUS"]
    failed_item, = [item for item in rows if item["source_kind"] == "OPEN_CONTINUATION"]
    assert (failed_item["continuation_subtype"], failed_item["oc_economic_state"], failed_item["oc_overdue"]) == (
        "FAILED_CLOSED_OBLIGATION", "FAILED_CLOSED", True,
    )
    _verify_cost_lineage(conn, retained, cost_set, resolution, allocation, bill_item, cost_item, actual)
    basis, status, amount, delta, source_kind = ("ACTUAL", "MATCHED", 3, -1, "BILL_LINE") if actual else (
        "ESTIMATE", "PENDING", 4, 0, "PENDING_RECEIPT",
    )
    assert _identity(resolution, ("effective_cost_basis", "billing_status", "effective_charge_minor", "adjustment_minor")) == (
        basis, status, amount, delta,
    )
    original_bill = conn.execute(deadline._Q51, {**retained, **bill_item}).one()
    assert original_bill[0:2] == (source_kind, status)

    raw = written["brief_bytes"]
    assert isinstance(raw, bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and codec._canonical(body) == raw
    assert isinstance(failure := body["failed_open_continuation"], dict)
    assert failure["continuation_subtype"] == failed_item["continuation_subtype"]
    assert failure["economic_state"] == failed_item["oc_economic_state"]
    assert failure["overdue"] == failed_item["oc_overdue"]
    assert failure["obligation_id"] == str(failed_item["oc_obligation_id"])
    assert failure["event_sha256"] == failed_item["oc_obligation_event_sha256"]
    assert failure["checkpoint_observation_receipt_sha256"] == failed_item["oc_checkpoint_observation_receipt_sha256"]
    assert isinstance(disclosure := body["eligible_evidence"], dict)
    assert disclosure["billing_limitation_mode"] == retained["billing_limitation_mode"] == "REQUIRE_ACTUAL_ALWAYS"
    assert isinstance(bills := disclosure["billing"], list)
    bill, = bills
    assert isinstance(bill, dict)
    assert (bill["effective_basis"], bill["billing_status"], bill["effective_minor"], bill["resolution_delta_minor"]) == (
        basis, status, amount, delta,
    )
    assert (bill["billing_source_kind"], bill["request_receipt_sha256"], bill["bill_match_sha256"]) == (
        source_kind, original_bill[2], original_bill[3],
    )
    assert (bill["cost_resolution_version"], bill["cost_resolution_sha256"], bill["cost_knowledge_commit_ordinal"],
            bill["cost_knowledge_commit_sha256"]) == _identity(
        resolution, ("cost_resolution_version", "cost_resolution_sha256", "cost_knowledge_commit_ordinal",
                     "cost_knowledge_commit_sha256"),
    )
    assert bill["billing_limitation"] == (None if actual else "ACTUAL_MATCHED_BILL_NOT_AVAILABLE_AT_CUT")
    assert isinstance(summary := disclosure["cost_set"], dict)
    assert (summary["total_effective_minor"], summary["entry_count"], summary["entry_manifest_root_sha256"],
            summary["invocation_population_root_sha256"]) == (amount, cost_set["expected_entry_count"],
                cost_set["entry_manifest_root_sha256"], cost_set["invocation_population_manifest_root_sha256"])
    allocations = [dict(row) for row in conn.execute(
        deadline._ALLOCATION_DISCLOSURE, {**retained, **resolution, **cost_set},
    ).mappings()]
    assert bill["allocations"] == allocations and len(allocations) == cost_set["expected_entry_count"]
    assert isinstance(outcomes := disclosure["outcomes"], dict)
    assert isinstance(portfolio := outcomes["portfolio_outcomes"], list)
    disclosed_arms = {public["arm_code"]: public for public in portfolio if isinstance(public, dict)}
    assert set(disclosed_arms) == {"Q0", "A1", "A2"} and len(portfolio) == 3
    native_arms = conn.execute(deadline._ARM_MODEL_COST, retained).mappings().all()
    assert len(native_arms) == 3
    for native in native_arms:
        public = disclosed_arms[native["arm_code"]]
        assert public["outcome_sha256"] == native["outcome_sha256"]
        assert public["model_cost_minor"] == native["model_cost_minor"] == native["allocated_minor"]
        item, = [entry for entry in rows if entry["source_kind"] == "PORTFOLIO_OUTCOME"
                 and entry["po_arm_code"] == native["arm_code"]]
        assert item["po_outcome_sha256"] == native["outcome_sha256"]

    traces = conn.execute(deadline._V5_TRACE, retained).all()
    if actual:
        assert [trace[:3] for trace in traces] == [
            (0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True),
        ]
        matched = traces[1]
        assert matched[4:6] == ("OPEN_CONTINUATION", failed_item["input_item_sha256"])
        code = "OPEN_CONTINUATION_OVERDUE"
    else:
        assert [trace[:3] for trace in traces] == [(0, "PAUSE_SAFETY_OR_INTEGRITY", True)]
        matched = traces[0]
        assert matched[4:6] == ("BILLING_STATUS", bill_item["input_item_sha256"])
        assert isinstance(primary := body["primary_billing_pause"], dict)
        assert primary["retained_bill"] == bill
        code = "BILLING_ACTUAL_ALWAYS"
    assert (matched[0], matched[3]) == (written["matched_precedence_ordinal"], written["matched_trace_sha256"])
    evidence: JsonValue = loads(matched[6])
    assert isinstance(evidence, dict) and evidence["primary_predicate"] == {"kind": "SYSTEM_RULE", "code": code}
    assert evidence["condition_value"] is True


def _ack_without_response(
    app: Engine, target: PublishedBrief, actor: Row, monkeypatch: pytest.MonkeyPatch,
) -> PublishedBriefAcknowledgement:
    """丢弃应用实际提交的响应，检查适配器使用另一个后端恢复原 ACK。"""
    operation, bearer = actor["operation"], actor["bearer"]
    assert isinstance(operation, UUID) and isinstance(bearer, bytes)
    commit = app.dialect.do_commit
    backends: list[int] = []

    def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
        """只在首个应用后端实际提交后注入丢失响应。"""
        commit(connection)
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backends.append(driver.info.backend_pid)
        if len(backends) == 1:
            raise OSError("synthetic dual-evaluation human ACK loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", commit_then_lose_ack)
        result = PostgresPublishedBriefs(app).acknowledge(target, operation, bearer)
    assert len(backends) == 2 and backends[0] != backends[1]
    assert (result.actor_id, result.operation_id, result.input_key, result.brief_key) == (
        actor["actor"], operation, target.input_key, target.brief_key,
    )
    return result


def seal_and_verify_cost_evaluation(
    admin: Engine, app: Engine, system_rr: Engine, keys: Row, cost_set: Row, resolution: Row,
    allocation: Row, review: Row, actor: Row, monkeypatch: pytest.MonkeyPatch,
) -> VerifiedCostEvaluation:
    """封存一份评估，恢复两次 SYSTEM 提交和一次应用提交的丢失响应。"""
    actual = resolution["effective_cost_basis"] == "ACTUAL"
    expected = (5, "CONTINUE_SHADOW") if actual else (6, "PAUSE_AND_INVESTIGATE")
    publish = deadline._V5_PUBLISH if actual else deadline._V6_PUBLISH
    other = deadline._V6_PUBLISH if actual else deadline._V5_PUBLISH
    rejection = "P09_BRIEF_BILLING_PAUSE_PROFILE_UNAVAILABLE" if actual else "P09_BRIEF_RECOVERY_PROFILE_UNAVAILABLE"
    retained = publication._commit_replay(system_rr, p09._SEAL, keys, monkeypatch)
    assert _identity(retained, _BOUNDARY) == _identity(keys, _BOUNDARY)
    assert _identity(retained, ("state", "brief_input_version", "open_continuation_item_count",
                                "billing_status_item_count")) == ("SEALED", 2, 1, 1)
    params = {**keys, **retained}
    with admin.begin() as conn:
        v6._tenant(conn, params)
        p09._verify_staged_hashes(conn, retained)
    v6._assert_rejected(system_rr, other, params, "55000", rejection)
    written = publication._commit_replay(system_rr, publish, params, monkeypatch)
    assert _identity(written, _BOUNDARY) == _identity(retained, _BOUNDARY)
    assert (written["algorithm_version"], written["verdict"]) == expected
    assert _identity(written, ("review_status", "executable", "live_activation_allowed", "writes_broker")) == (
        "REVIEW_REQUIRED", False, False, False,
    )
    raw = written["brief_bytes"]
    assert isinstance(raw, bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and body["registry_sha256"] == review["registry_sha256"]
    assert body["global_registry_ready"] is False
    assert body["scope"] == ("P09_RECOVERY_CONTINUE_OPEN_OR_SAMPLE_V5" if actual else "P09_RECOVERY_BILLING_PAUSE_V6")
    recovery = opened._read_p09_metrics(admin, params)
    assert body["p09_recovery_evidence_sha256"] == recovery["evidence_sha256"]
    assert codec._canonical(body["p09_recovery_evidence"]) == recovery["evidence_bytes"]
    with admin.begin() as conn:
        v6._tenant(conn, params)
        _check_publication(conn, written, retained, cost_set, resolution, allocation, actual)
    tenant, bearer = actor["tenant"], actor["bearer"]
    assert isinstance(tenant, UUID) and isinstance(bearer, bytes)
    read = PostgresPublishedBriefs(app).read(tenant, _brief_key(retained, "brief_input"), bearer)
    assert read.brief_key == _brief_key(written, "brief") and read.body == raw
    actor = {**actor, "operation": uuid4()}
    acknowledgement = _ack_without_response(app, read, actor, monkeypatch)
    return VerifiedCostEvaluation(keys, cost_set, resolution, allocation, retained, written, read, acknowledgement, actor)


def verify_cost_evaluation_pair_replay(
    admin: Engine, app: Engine, system_rr: Engine, older: VerifiedCostEvaluation, newer: VerifiedCostEvaluation,
) -> None:
    """冷读两份历史，拒绝互换摘要或复用对方操作键，再精确重放原 ACK。"""
    assert older.scope["outcome_snapshot_id"] != newer.scope["outcome_snapshot_id"]
    assert older.scope["cost_set_sha256"] != newer.scope["cost_set_sha256"]
    assert (older.scope["evaluation_version"], newer.scope["evaluation_version"]) == (1, 2)
    assert (older.cost_set["cost_knowledge_commit_ordinal"], newer.cost_set["cost_knowledge_commit_ordinal"]) == (1, 2)
    assert older.resolution["cost_resolution_id"] == newer.resolution["cost_resolution_id"]
    assert older.acknowledgement.actor_id == newer.acknowledgement.actor_id
    assert older.acknowledgement.operation_id != newer.acknowledgement.operation_id
    app.dispose()
    store = PostgresPublishedBriefs(app)
    for current, other, publish in ((older, newer, deadline._V6_PUBLISH), (newer, older, deadline._V5_PUBLISH)):
        tenant, bearer = current.actor["tenant"], current.actor["bearer"]
        assert isinstance(tenant, UUID) and isinstance(bearer, bytes)
        current_key = current.app_brief.input_key
        with pytest.raises(PublishedBriefError, match="^PUBLISHED_BRIEF_READ_TARGET_INVALID$"):
            store.read(tenant, BriefKey(current_key.id, current_key.version, other.app_brief.input_key.sha256), bearer)
        with pytest.raises(PublishedBriefError, match="^(PUBLISHED_BRIEF_ACK_CONFLICT|SHADOW_REVIEW_ACTION_CONFLICT)$"):
            store.acknowledge(current.app_brief, other.acknowledgement.operation_id, bearer)
        with system_rr.begin() as conn:
            v6._tenant(conn, current.scope)
            assert dict(conn.execute(p09._SEAL, current.scope).mappings().one()) == current.brief_input
            assert dict(conn.execute(publish, current.brief_input).mappings().one()) == current.written
        assert store.read(tenant, current_key, bearer) == current.app_brief
        assert store.acknowledge(current.app_brief, current.acknowledgement.operation_id, bearer) == current.acknowledgement
        with admin.begin() as conn:
            v6._tenant(conn, current.scope)
            ack = conn.execute(_ACK_ROWS, current.actor).one()
            assert ack == (current.acknowledgement.operation_id, current.acknowledgement.actor_id,
                           current_key.id, current_key.version, current_key.sha256, current.app_brief.brief_key.id,
                           current.app_brief.brief_key.version, current.app_brief.brief_key.sha256,
                           current.acknowledgement.recorded_at)
            _check_publication(conn, current.written, current.brief_input, current.cost_set, current.resolution,
                               current.allocation, current is newer)
