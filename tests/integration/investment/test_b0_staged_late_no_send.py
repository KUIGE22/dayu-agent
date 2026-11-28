"""验收原生 O01 迟到无发送回执和隔离审计结果。"""

from ast import Call, Name, literal_eval, parse, walk
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from functools import partial
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.contracts import agent_execution as contracts
from dayu.investment.domain import agent_jobs
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_f0_outcome_owner as o01
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_no_send_cost as no_send
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o08_native_buy_settlement_fixture import install_native_settlement_job_routines
from tests.integration.investment.o28_research_parent import (
    Row, _outcome_parameters, enqueue_and_reserve, seed_bound_research_invocation,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration
_O01_FILE = "staged-o01-late-no-send.sql"
_O01_PIN = "e5d7be316b76075120108f52ecca426f19c1645f28a3b108d087a321c0a62164"
_O01_INVALID = "AGENT_OUTCOME_INTEGRITY_CONFLICT"
_O30_FILE = "staged-o30-no-send-audit-result.sql"
_O30_PIN = "6389aba7a7c8e67c561da94f8e2c1b4ffa4b1739e303dc38b03d428a8791d46b"
_O30_ENTRY = "insert_staged_no_send_invocation_result_v1"
_O30 = text(f"SELECT r.* FROM dayu_platform.{_O30_ENTRY}({writers._INVOCATION}) r")
_O30_READ_ENTRY = "read_staged_no_send_invocation_result_v1"
_O30_READ = text(f"SELECT r.* FROM dayu_platform.{_O30_READ_ENTRY}({writers._INVOCATION}) r")
_O30_WRITE_CORE = text(f"""
    SELECT r.* FROM dayu_platform._staged_no_send_invocation_result_v1({writers._INVOCATION},true) r
""")
_CANCEL_BINDING_FILE = "staged-o34-o25-no-send-cancellation.sql"
_CANCEL_BINDING_PIN = "de43aa02c7ea314004d3cc42d8f29ea3f57f651ef013b8d161559ef234b81846"
_CANCEL_BINDING_ENTRY = "stage_no_send_cancelled_assessment_v1"
_CANCEL_BINDING = text(f"SELECT r.* FROM dayu_platform.{_CANCEL_BINDING_ENTRY}({writers._INVOCATION},:intent_bytes) r")
_O29_FILE = "o29-eligible-treatment.sql"
_O29_PIN = "aa67343d5b6b95d07051d4fa939e35d3c8606bb007e47d0af1710e884510dc0b"
_EXPERIMENT_SCOPE = ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256")
_CANCEL_EVIDENCE = text("""
    SELECT to_jsonb(t) FROM dayu_platform.agent_assessment_execution_evidence t
    WHERE (t.tenant_id,t.invocation_id,t.invocation_version,t.intent_sha256)
        =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
""")
_CANCEL_COUNTS = text("""
    SELECT (SELECT count(*) FROM dayu_platform.agent_assessment_execution_evidence WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.unit_primary_treatment_bindings WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.agent_assessments WHERE tenant_id=:tenant_id)
""")
_Q01 = "agent_run_outcome_commits"
_Q31 = "agent_research_invocation_results"
_ZERO_USAGE_FIELDS = (
    "request_count", "usage_report_count", "uncached_input_tokens", "cached_read_input_tokens",
    "cache_creation_input_tokens", "ordinary_output_tokens", "reasoning_tokens", "input_tokens", "output_tokens", "total_tokens",
)
_ORIGINAL_O01 = text("""
    SELECT p.oid,pg_catalog.pg_get_functiondef(p.oid),p.proowner,p.proacl::text
    FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='dayu_platform' AND p.proname IN
        ('commit_agent_run_outcome_v1','read_agent_run_outcome_v1')
    ORDER BY p.proname
""")
_Q01_TRIGGERS = text("""
    SELECT t.tgname,t.tgenabled,t.tgtype,pg_catalog.pg_get_triggerdef(t.oid)
    FROM pg_catalog.pg_trigger t
    WHERE t.tgrelid='dayu_platform.agent_run_outcome_commits'::regclass AND NOT t.tgisinternal
    ORDER BY 1
""")
_DOWNSTREAM_FACT_COUNTS = text("""
    SELECT (SELECT count(*) FROM dayu_platform.configured_cost_estimates WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.agent_assessment_execution_evidence WHERE tenant_id=:tenant_id)
""")
_STAGED_O01_ROUTINES = text("""
    SELECT p.proname FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='dayu_platform' AND p.proname IN (
        '_verify_staged_late_no_send_o01_v1','guard_staged_o01_late_no_send_v1',
        '_assert_staged_o01_late_no_send_catalog_v1')
""")


def _install_candidate(conn: Connection, file: str, pin: str) -> None:
    """按原始文件摘要安装隔离候选。"""
    sql = codec._pinned(billing._CANDIDATE.with_name(file), pin)
    conn.exec_driver_sql(sql.decode(), execution_options=archive._NO_PARAMETERS)


def _install_late_outcome(conn: Connection) -> None:
    """安装新增守卫并核对两个原 O01 入口的定义、身份和授权。"""
    _install_original_storage_guard(conn, "001")
    original = conn.execute(_ORIGINAL_O01).all()
    assert len(original) == 2
    triggers = set(conn.execute(_Q01_TRIGGERS).all())
    _install_candidate(conn, _O01_FILE, _O01_PIN)
    assert conn.execute(_ORIGINAL_O01).all() == original
    installed = set(conn.execute(_Q01_TRIGGERS).all())
    assert triggers < installed
    added, = installed - triggers
    assert added[1:3] == ("A", 7)


def _install_original_storage_guard(conn: Connection, ordinal: str) -> None:
    """按固定源码重用归档物理守卫。"""
    signature = f"dayu_platform.guard_q{ordinal}_storage_v1()"
    catalog = parse(archive._archived_sql(writers._IMMUTABLE, writers._IMMUTABLE_PIN).decode())
    routine: list[str] = []
    trigger: str | None = None
    for node in walk(catalog):
        if not isinstance(node, Call) or not isinstance(node.func, Name):
            continue
        fields = {field.arg: field.value for field in node.keywords}
        if node.func.id == "PhysicalFunctionV1" and literal_eval(fields["signature"]) == signature:
            assert not routine
            create, owner, acl = (literal_eval(fields[key]) for key in ("create_sql", "owner_sql", "acl_sql"))
            assert isinstance(create, str) and isinstance(owner, str) and isinstance(acl, tuple)
            routine.extend((create, owner))
            for statement in acl:
                assert isinstance(statement, str)
                routine.append(statement)
        elif node.func.id == "TriggerV1" and literal_eval(fields["function_signature"]) == signature:
            assert trigger is None
            fragment = literal_eval(fields["create_sql"])
            assert isinstance(fragment, str)
            trigger = fragment
    assert routine and trigger is not None
    conn.exec_driver_sql("\n".join((*routine, trigger)), execution_options=archive._NO_PARAMETERS)


def _install_audit_result(conn: Connection) -> None:
    """加载原 Q31 物理守卫和隔离审计入口。"""
    _install_original_storage_guard(conn, "031")
    conn.exec_driver_sql(f"ALTER TABLE dayu_platform.{_Q31} ENABLE ALWAYS TRIGGER tr_q031_storage_v1")
    _install_candidate(conn, _O30_FILE, _O30_PIN)


def _late_no_send_envelope(
    keys: Row, stamp: datetime, reason: contracts.NoSendReasonV1,
) -> contracts.RunOutcomeEnvelopeV1:
    """用实际 Q29/ARC 原身份和已关闭时刻构造冻结 C1 无发送回执。"""
    tenant, job, arc, attempt = (keys[key] for key in (
        "tenant_id", "job_run_id", "correlation_id", "original_invocation_attempt_id",
    ))
    host, sink, fence, token = (keys[key] for key in (
        "reserved_host_run_id", "sink_key_sha256", "original_invocation_attempt_fence", "original_invocation_attempt_token_sha256",
    ))
    assert isinstance(tenant, UUID) and isinstance(job, UUID) and isinstance(arc, UUID) and isinstance(attempt, UUID)
    assert isinstance(host, str) and isinstance(sink, str) and isinstance(fence, int) and isinstance(token, str)
    micros = (stamp - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
    fields: dict[str, JsonValue] = {
        "schema_version": 1, "tenant_id": tenant.hex, "job_run_id": job.hex, "correlation_id": arc.hex,
        "reserved_host_run_id": host, "sink_key_sha256": sink, "original_attempt_id": attempt.hex,
        "original_fence": fence, "original_token_sha256": token, "closed_state": "NO_SEND_CLOSED_UNISSUED",
        "prior_authority_state": "UNISSUED", "send_authority_id": None, "send_authority_fence": None,
        "authority_fingerprint": None, "closed_at_utc_us": micros,
    }
    decision = sha256(b"dayu.agent.no-send-close/v1\0" + canonical_json_bytes(fields)).hexdigest()
    proof = contracts.parse_no_send_close_proof_v1(canonical_json_bytes({**fields, "close_decision_sha256": decision}))
    history = contracts.ReceiptSetV1(1, tenant, job, arc, host, attempt, sink, ())
    body = contracts.OutcomeDocumentBodyV1(
        1, contracts.OutcomeIdentityV1(tenant, job, arc, host, sink, attempt, fence, token, attempt, fence, token),
        contracts.HostInvocationOutcomeV1.NO_SEND_PROVEN, 1, contracts.hash_receipt_set_v1(history),
        contracts.NoSendEvidenceV1(reason, proof),
    )
    return contracts.build_run_outcome_envelope_v1(contracts.build_outcome_document_v1(body), history)


def _request(arc: Row, envelope: contracts.RunOutcomeEnvelopeV1) -> Row:
    """为原 O01 调用绑定同一个真实领取和冻结信封。"""
    return {
        **_outcome_parameters(arc), "tenant": arc["tenant_id"],
        "host_outcome": envelope.host_invocation_outcome.value,
        "envelope_bytes": envelope.canonical_envelope_bytes, "envelope_sha256": envelope.envelope_sha256,
        "result_schema_name": envelope.result_schema_name, "result_schema_version": envelope.result_schema_version,
        "result_document_bytes": envelope.result_canonical_bytes, "result_document_sha256": envelope.result_sha256,
    }


def _provider_result(arc: Row, keys: Row) -> contracts.RunOutcomeEnvelopeV1:
    """构造同一次实际 Job 的有效合成 C1 已发送结果。"""
    result, _ = writers._provider_outcome(
        arc, keys, canonical_json_bytes({"fixture": "synthetic observed provider result"}),
        usage_kind=contracts.UsageKindV1.UNAVAILABLE,
    )
    return result


def _json_scalar(value: SqlScalar) -> JsonValue:
    """把明确参与规范预像的 SQL 标量映射为原生 JSON 值。"""
    if isinstance(value, UUID):
        return str(value)
    assert value is None or isinstance(value, (str, int))
    return value


def _verify_audit_digests(audit: Row, keys: Row, close: Row, cost: Row) -> None:
    """独立重算 Q31 的 NOT_SENT 及绑定 Q52 的结果摘要。"""
    usage: dict[str, JsonValue] = {
        "schema_name": "investment.staged-no-send-usage-observation", "schema_version": 1, "usage_kind": "NOT_SENT",
        **{key: _json_scalar(keys[key]) for key in (
            "tenant_id", "invocation_id", "invocation_version", "intent_sha256", "binding_fingerprint",
        )},
        **{key: _json_scalar(close[key]) for key in ("event_ordinal", "event_sha256")},
        **{key: _json_scalar(audit[key]) for key in (
            "sink_key_sha256", "generic_envelope_sha256", "generic_result_document_sha256",
        )},
        **dict.fromkeys(_ZERO_USAGE_FIELDS, 0),
    }
    assert codec._domain_hash("DAYU_STAGED_Q31_NO_SEND_USAGE_V1", canonical_json_bytes(usage)) == audit["usage_observation_sha256"]
    assert isinstance(raw := audit["result_bytes"], bytes) and isinstance(stamp := audit["committed_at"], datetime)
    result = [
        *(_json_scalar(audit[key]) for key in (
            "tenant_id", "invocation_id", "invocation_version", "intent_sha256", "sink_key_sha256",
            "generic_envelope_sha256", "generic_result_document_sha256", "original_invocation_attempt_id",
            "completing_attempt_id", "result_id", "result_version", "host_outcome",
        )),
        b64encode(raw).decode("ascii"), _json_scalar(audit["usage_observation_sha256"]),
        _json_scalar(audit["consumption_disposition"]), codec._epoch_microseconds(stamp),
        *(_json_scalar(cost[key]) for key in ("cost_resolution_id", "cost_resolution_version", "cost_resolution_sha256")),
    ]
    assert codec._domain_hash("DAYU_STAGED_Q31_NO_SEND_RESULT_V1", canonical_json_bytes(result)) == audit["result_sha256"]


def _retained_intent(preimages: list[bytes], conn: Connection, row: Row) -> str:
    """用 Q29 待写入行和已持久 Q12 构造合成调用意图，返回原摘要。"""
    input_key = ("input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256")
    source = conn.execute(text("""
        SELECT input_snapshot_id,input_snapshot_version,input_snapshot_sha256 FROM dayu_platform.quant_experiment_units
        WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,unit_id,unit_version,unit_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:unit_id,:unit_version,:unit_sha256)
    """), row).mappings().one()
    scope = {**row, **{key: source[key] for key in input_key}}
    body: dict[str, JsonValue] = {"schema_version": 1}
    for name in ("tenant_id", "job_run_id", "correlation_id", "reserved_host_run_id", "invocation_id",
                 "invocation_version", "sink_key_sha256", "original_invocation_attempt_id"):
        value = scope[name]
        assert isinstance(value, (UUID, str, int))
        field = "original_attempt_id" if name == "original_invocation_attempt_id" else name
        body[field] = value.hex if isinstance(value, UUID) else value
    for group, keys in (
        ("experiment", _EXPERIMENT_SCOPE[1:]),
        ("decision_batch", ("decision_batch_id", "decision_batch_version", "decision_batch_sha256")),
        ("unit", ("unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id")),
        ("input_snapshot", input_key),
        ("evidence_bundle", ("evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256")),
        ("pricing_snapshot", ("pricing_snapshot_id", "pricing_snapshot_version", "pricing_snapshot_sha256")),
        ("budget_account", ("budget_account_id", "budget_account_version", "period_start", "period_end",
                            "currency", "budget_policy_sha256")),
        ("reservation", ("reservation_id", "reservation_fingerprint")),
    ):
        fields: dict[str, JsonValue] = {}
        for name in keys:
            value = scope[name]
            if isinstance(value, datetime):
                fields[f"{name}_utc_us"] = (value - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
            else:
                assert isinstance(value, (UUID, str, int))
                fields[name] = value.hex if isinstance(value, UUID) else value
        body[group] = fields
    for field in ("execution_contract_sha256", "prompt_snapshot_sha256", "schema_snapshot_sha256",
                  "toolset_sha256", "model_snapshot_sha256", "static_plan_sha256", "request_fingerprint"):
        body[field] = sha256(f"synthetic no-send intent {field}".encode()).hexdigest()
    body["intent_idempotency_fingerprint"] = codec._domain_hash(
        "dayu.agent.intent-idempotency/v1", canonical_json_bytes(body),
    )
    wire = canonical_json_bytes(body)
    typed = agent_jobs.parse_agent_invocation_intent_v1(wire)
    assert agent_jobs.encode_agent_invocation_intent_v1(typed) == wire
    preimages.append(wire)
    return agent_jobs.hash_agent_invocation_intent_v1(typed)


def stage_cancelled_primary_for_unit(
    admin: Engine, app: Engine, system: Engine, unit: Row, monkeypatch: pytest.MonkeyPatch,
) -> Row:
    """用已物化 Q12 和原 Job 持久化无发送取消，返回原 Q39；任一父链失配时抛异常。"""
    install_native_settlement_job_routines(admin)
    with admin.begin() as installer:
        no_send.install_research_owner_coinstall_fixture(installer)
    arc = enqueue_and_reserve(admin, app, unit)
    preimages: list[bytes] = []
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        invocation = seed_bound_research_invocation(conn, unit, arc, intent_digest=partial(_retained_intent, preimages))
        writers._seed_budget_hold(conn, invocation)
        billing.install_sent_cost_fixture(conn)
        no_send.install_no_send_writers(conn)
        _install_late_outcome(conn)
        _install_audit_result(conn)
        _install_candidate(conn, _CANCEL_BINDING_FILE, _CANCEL_BINDING_PIN)
        tenant, experiment, version, config = (unit[name] for name in _EXPERIMENT_SCOPE)
        assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
        assert isinstance(version, int) and isinstance(config, str)
        knowledge._ensure(conn, (tenant, experiment, version, config))
    keys = {**unit, **invocation, "tenant": tenant}
    no_send._cancel_original_job(app, keys)
    closed = writers._commit_and_replay(system, no_send._O20, keys, monkeypatch)
    no_send._verify_close_event(closed, keys)
    result = writers._commit_and_replay(system, no_send._COST, keys, monkeypatch)
    assert (result["effective_cost_basis"], result["effective_charge_minor"]) == ("NO_SEND", 0)
    assert isinstance(stamp := closed["occurred_at"], datetime)
    envelope = _late_no_send_envelope(keys, stamp, contracts.NoSendReasonV1.CANCELLED_BEFORE_SEND)
    persisted = writers._commit_and_replay(app, o01._COMMIT, _request(arc, envelope), monkeypatch)
    audit = writers._commit_and_replay(system, _O30, keys, monkeypatch)
    assert audit["generic_envelope_sha256"] == persisted["envelope_sha256"]
    _verify_audit_digests(audit, keys, closed, result)
    [intent] = preimages
    return writers._commit_and_replay(system, _CANCEL_BINDING, {**keys, "intent_bytes": intent}, monkeypatch)


def _verify_cancelled_binding(
    admin: Engine, app: Engine, system: Engine, keys: Row, audit: Row, monkeypatch: pytest.MonkeyPatch, intent: bytes,
) -> None:
    """验收 Q34/Q39 的事务回滚、确认丢失、精确前像和无 AS 形状。"""
    params = {**keys, "intent_bytes": intent}
    v6._assert_rejected(app, _CANCEL_BINDING, params, "42501",
                        f"permission denied for function {_CANCEL_BINDING_ENTRY}")
    v6._assert_rejected(system, _CANCEL_BINDING, {**params, "intent_bytes": intent + b" "},
                        "23514", "STAGED_CANCELLED_ASSESSMENT_SOURCE_INVALID")
    v6._assert_rejected(system, _CANCEL_BINDING, {**params, "tenant": uuid4()},
                        "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
    with system.connect() as writer:
        with writer.begin() as txn:
            v6._tenant(writer, params)
            assert writer.execute(_CANCEL_BINDING, params).mappings().one()["assessment_present"] is False
            with admin.begin() as independent:
                assert independent.execute(_CANCEL_COUNTS, params).one() == (0, 0, 0)
            txn.rollback()
    with admin.begin() as independent:
        assert independent.execute(_CANCEL_COUNTS, params).one() == (0, 0, 0)
    binding = writers._commit_and_replay(system, _CANCEL_BINDING, params, monkeypatch)
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        reader.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        assert reader.execute(_CANCEL_COUNTS, params).one() == (1, 1, 0)
        q34 = reader.execute(_CANCEL_EVIDENCE, params).scalar_one()
        q39 = reader.execute(text("""
            SELECT to_jsonb(t) FROM dayu_platform.unit_primary_treatment_bindings t
            WHERE (t.tenant_id,t.invocation_id,t.invocation_version,t.intent_sha256)
                =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
        """), params).scalar_one()
        arms = dict(reader.execute(text("""
            SELECT arm_code,arm_id FROM dayu_platform.quant_experiment_arms
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
        """), params).tuples().all())
    evidence = ("assessment_execution_evidence_id","evidence_version","evidence_sha256",
                "evidence_state","consumption_disposition","failure_code")
    assert all(str(binding[name]) == str(q34[name]) for name in evidence)
    assert all(str(q34[name]) == str(audit[name]) for name in ("result_id", "result_version", "result_sha256"))
    source_hashes: list[JsonValue] = []
    for field in ("generic_envelope_sha256", "generic_result_document_sha256", "usage_observation_sha256"):
        assert isinstance(digest := audit[field], str)
        source_hashes.append(digest)
    assert q34["evidence_sha256"] == sha256(canonical_json_bytes([
        "DAYU_STAGED_Q34_NO_SEND_CANCELLED_V1", {name: value for name, value in q34.items() if name != "evidence_sha256"},
        *source_hashes,
    ])).hexdigest()
    assert binding["binding_sha256"] == q39["binding_sha256"] == sha256(canonical_json_bytes([
        "DAYU_STAGED_Q39_NO_SEND_CANCELLED_V1", {name: value for name, value in q39.items() if name != "binding_sha256"},
    ])).hexdigest()
    assert tuple(q34[name] for name in evidence[-3:]) == ("NO_USABLE_RESULT", "AUDIT_ONLY_CANCELLED", "CANCEL_REQUESTED")
    assert isinstance(result_bytes := audit["result_bytes"], bytes)
    contract = agent_jobs.parse_agent_invocation_intent_v1(intent)
    body = loads(intent)
    assert q34["execution_contract_sha256"] == contract.execution_contract_sha256
    assert q34["raw_result_sha256"] == sha256(result_bytes).hexdigest()
    assert q34["prompt_schema_sha256"] == sha256(canonical_json_bytes([
        "DAYU_STAGED_Q34_PROMPT_SCHEMA_V1", contract.prompt_snapshot_sha256, contract.schema_snapshot_sha256,
    ])).hexdigest()
    assert q34["model_pricing_budget_sha256"] == sha256(canonical_json_bytes([
        "DAYU_STAGED_Q34_MODEL_PRICING_BUDGET_V1", contract.model_snapshot_sha256,
        body["pricing_snapshot"], body["budget_account"], body["reservation"],
    ])).hexdigest()
    assert (binding["a1_arm_id"],binding["a2_arm_id"]) == (arms["A1"],arms["A2"])
    assert binding["assessment_present"] is False and all(binding[name] is None for name in (
        "assessment_id", "assessment_version", "assessment_sha256", "assessment_state",
    ))
    assert binding["assessment_ref_sha256"] == codec._domain_hash("DAYU_STAGED_Q39_ASSESSMENT_REF_V1", b'"NO_AS"')
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(reader, params)
        reader.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        source = reader.execute(text("""
            SELECT (s.binding).binding_id,(s.binding).binding_sha256,s.decision,s.source_at
            FROM dayu_platform.quant_experiment_units u
            CROSS JOIN LATERAL dayu_platform._read_staged_o29_assessment_v1(u,:a1_arm_id,:a2_arm_id) s
            WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
        """), {**params, **binding}).one()
        assert tuple(source) == (binding["binding_id"], binding["binding_sha256"], None, binding["created_at"])
    for table in ("agent_assessment_execution_evidence", "unit_primary_treatment_bindings"):
        v6._assert_rejected(app, text(f"DELETE FROM dayu_platform.{table}"), params, "42501",
                            f"permission denied for table {table}")
        v6._assert_rejected(admin, text(f"DELETE FROM dayu_platform.{table}"), params, "55000", "SHADOW_REQUEST_IMMUTABLE")


@pytest.mark.parametrize(
    "audit_result,cancel_binding",
    [(False, False), (True, False), (True, True)],
    ids=["native-o01", "native-o01-and-audit", "native-o01-and-cancel-binding"],
)
def test_late_no_send_only_accepts_exact_committed_close_after_cost_release(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, audit_result: bool, cancel_binding: bool,
) -> None:
    """保留原 O01 写入与读回入口，只接纳精确的迟到无发送证据。"""
    admin, app = shadow_v6_candidate_pg
    intent_preimages: list[bytes] = []
    keys, _ = no_send._prepare(
        admin, app, o01_outcome=None, intent_digest=partial(_retained_intent, intent_preimages) if cancel_binding else None,
    )
    with admin.begin() as conn:
        _install_late_outcome(conn)
        if audit_result:
            _install_audit_result(conn)
        if cancel_binding:
            v6._tenant(conn, keys)
            _install_candidate(conn, _CANCEL_BINDING_FILE, _CANCEL_BINDING_PIN)
            _install_candidate(conn, _O29_FILE, _O29_PIN)
            experiment = {name: keys[name] for name in _EXPERIMENT_SCOPE}
            for arm in ("A1", "A2"):
                phase._insert(conn, phase._ARMS, {
                    **phase._arm(experiment), "arm_code": arm, "cost_allocation_weight_ppm": 0,
                })
    no_send._cancel_original_job(app, keys)
    with system_login.staged_system_engine(admin) as system:
        close = writers._call(system, no_send._O20, keys)
        settled = writers._call(system, no_send._COST, keys)
        no_send._verify_close_event(close, keys)
        before = no_send._snapshot_sources(admin, keys)
        costs = writers._snapshot(admin, keys)
        assert before[_Q01] == before[_Q31] == ()
        if audit_result:
            v6._assert_rejected(system, _O30, keys, "23514", "STAGED_O30_NO_SEND_RESULT_SOURCE_INVALID")
        assert isinstance(stamp := close["occurred_at"], datetime) and isinstance(settled_at := settled["created_at"], datetime)
        arc = {**keys, "id": keys["correlation_id"]}
        result = _provider_result(arc, keys)
        matching = _late_no_send_envelope(keys, stamp, contracts.NoSendReasonV1.CANCELLED_BEFORE_SEND)
        wrong_time = _late_no_send_envelope(keys, stamp + timedelta(microseconds=1), contracts.NoSendReasonV1.CANCELLED_BEFORE_SEND)
        wrong_reason = _late_no_send_envelope(keys, stamp, contracts.NoSendReasonV1.DEADLINE_BEFORE_SEND)
        for invalid in (result, wrong_time, wrong_reason):
            assert contracts.parse_run_outcome_envelope_v1(invalid.canonical_envelope_bytes) == invalid
            v6._assert_rejected(app, o01._COMMIT, _request(arc, invalid), "P0001", _O01_INVALID)
        assert no_send._snapshot_sources(admin, keys) == before
        assert writers._snapshot(admin, keys) == costs

        params = _request(arc, matching)
        outcome = writers._commit_and_replay(app, o01._COMMIT, params, monkeypatch)
        assert writers._call(app, o01._READ, params) == outcome
        assert (outcome["host_outcome"], outcome["envelope_bytes"], outcome["result_document_bytes"]) == (
            "NO_SEND_PROVEN", matching.canonical_envelope_bytes, matching.result_canonical_bytes,
        )
        assert isinstance(committed_at := outcome["committed_at"], datetime) and committed_at >= settled_at >= stamp
        after = no_send._snapshot_sources(admin, keys)
        assert len(after[_Q01]) == 1
        assert {key: value for key, value in after.items() if key != _Q01} == {
            key: value for key, value in before.items() if key != _Q01
        }
        if audit_result:
            v6._assert_rejected(app, _O30, keys, "42501", f"permission denied for function {_O30_ENTRY}")
            v6._assert_rejected(app, _O30_READ, keys, "42501", f"permission denied for function {_O30_READ_ENTRY}")
            v6._assert_rejected(system, _O30_WRITE_CORE, keys, "42501",
                                "permission denied for function _staged_no_send_invocation_result_v1")
            v6._assert_rejected(system, _O30_READ, keys, "23514", "STAGED_O30_NO_SEND_RESULT_NOT_COMMITTED")
            assert no_send._snapshot_sources(admin, keys) == after
            assert writers._snapshot(admin, keys) == costs
            if cancel_binding:
                [intent] = intent_preimages
                v6._assert_rejected(system, _CANCEL_BINDING, {**keys, "intent_bytes": intent},
                                    "23514", "STAGED_O30_NO_SEND_RESULT_NOT_COMMITTED")
            audit = writers._commit_and_replay(system, _O30, keys, monkeypatch)
            system.dispose()
            assert writers._call(system, _O30_READ, keys) == audit
            assert (audit["host_outcome"], audit["consumption_disposition"], audit["result_version"]) == (
                "NO_SEND_PROVEN", "AUDIT_ONLY_CANCELLED", 1,
            )
            assert all(audit[key] == outcome[key] for key in (
                "sink_key_sha256", "original_invocation_attempt_id", "completing_attempt_id", "committed_at",
            ))
            assert (audit["result_bytes"], audit["generic_envelope_sha256"], audit["generic_result_document_sha256"]) == (
                matching.result_canonical_bytes, matching.envelope_sha256, matching.result_sha256,
            )
            _verify_audit_digests(audit, keys, close, settled)
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                assert conn.execute(_DOWNSTREAM_FACT_COUNTS, keys).one() == (0, 0)
            audited = no_send._snapshot_sources(admin, keys)
            assert len(audited[_Q31]) == 1
            assert {key: value for key, value in audited.items() if key != _Q31} == {
                key: value for key, value in after.items() if key != _Q31
            }
            after = audited
            assert writers._call(system, _O30_READ, keys) == audit
            assert no_send._snapshot_sources(admin, keys) == after
            if cancel_binding:
                [intent] = intent_preimages
                _verify_cancelled_binding(admin, app, system, keys, audit, monkeypatch, intent)
        assert writers._call(system, no_send._O20, keys) == close
        assert writers._call(system, no_send._COST, keys) == settled
        assert writers._snapshot(admin, keys) == costs and no_send._snapshot_sources(admin, keys) == after


def test_late_no_send_install_refuses_preexisting_contradictory_callback(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """已有真实迟到回执时禁止装入增量守卫，保留现存原生目录及行。"""
    admin, app = shadow_v6_candidate_pg
    keys, _ = no_send._prepare(admin, app, o01_outcome=None)
    with admin.begin() as conn:
        _install_original_storage_guard(conn, "001")
        original = conn.execute(_ORIGINAL_O01).all()
        triggers = conn.execute(_Q01_TRIGGERS).all()
    no_send._cancel_original_job(app, keys)
    with system_login.staged_system_engine(admin) as system:
        close = writers._call(system, no_send._O20, keys)
        settled = writers._call(system, no_send._COST, keys)
    arc = {**keys, "id": keys["correlation_id"]}
    params = _request(arc, _provider_result(arc, keys))
    existing = writers._call(app, o01._COMMIT, params)
    assert existing["host_outcome"] == "RESULT_COMMITTED"
    assert isinstance(recorded := existing["committed_at"], datetime)
    assert isinstance(released := settled["created_at"], datetime) and isinstance(closed := close["occurred_at"], datetime)
    assert recorded >= released >= closed
    before = no_send._snapshot_sources(admin, keys)
    costs = writers._snapshot(admin, keys)
    repeatable_read = admin.execution_options(isolation_level="REPEATABLE READ")
    with pytest.raises(DBAPIError) as stale, repeatable_read.begin() as conn:
        _install_candidate(conn, _O01_FILE, _O01_PIN)
    runtime._assert_rejection(stale.value, "25001", "STAGED_O01_LATE_NO_SEND_PREFLIGHT_REQUIRES_READ_COMMITTED")
    with pytest.raises(DBAPIError) as installed, admin.begin() as conn:
        _install_candidate(conn, _O01_FILE, _O01_PIN)
    runtime._assert_rejection(installed.value, "55000", "STAGED_O01_LATE_NO_SEND_PREEXISTING_OUTCOME")
    with admin.begin() as conn:
        assert conn.execute(_ORIGINAL_O01).all() == original
        assert conn.execute(_Q01_TRIGGERS).all() == triggers
        assert conn.execute(_STAGED_O01_ROUTINES).all() == []
    assert writers._call(app, o01._READ, params) == existing
    assert no_send._snapshot_sources(admin, keys) == before and writers._snapshot(admin, keys) == costs


def test_late_no_send_guard_preserves_open_invocation_outcomes(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """Job 定义对函数所有者不可见时，原 O01 仍接纳尚未关闭的调用。"""
    admin, app = shadow_v6_candidate_pg
    keys, _ = no_send._prepare(admin, app, o01_outcome=None)
    with admin.begin() as conn:
        _install_late_outcome(conn)
        v6._tenant(conn, keys)
        assert isinstance(tenant := keys["tenant_id"], UUID) and isinstance(job := keys["job_run_id"], UUID)
        conn.exec_driver_sql("""
            CREATE POLICY test_hide_outcome_job_definition ON dayu_platform.job_definitions
            AS RESTRICTIVE FOR SELECT TO dayu_platform_function_owner USING (false)
        """)
        # 隔离并装夹具通过 Job 定义筛选租约。这里只保留原 O01 对这条实际领取的可见性。
        for table, policy in (
            ("job_attempts", "staged_o15_attempt_scope_v1"), ("job_leases", "staged_o15_lease_scope_v1"),
        ):
            conn.exec_driver_sql(f"""
                ALTER POLICY {policy} ON dayu_platform.{table}
                USING (tenant_id='{tenant}'::uuid AND job_run_id='{job}'::uuid) WITH CHECK (false)
            """)
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert conn.exec_driver_sql("SELECT count(id) FROM dayu_platform.job_definitions").scalar_one() == 0
        assert conn.execute(text("SELECT id FROM dayu_platform.job_runs WHERE id=:job_run_id"), keys).scalar_one() == job
    before = no_send._snapshot_sources(admin, keys)
    costs = writers._snapshot(admin, keys)
    arc = {**keys, "id": keys["correlation_id"]}
    params = _request(arc, _provider_result(arc, keys))
    outcome = writers._call(app, o01._COMMIT, params)
    assert outcome["host_outcome"] == "RESULT_COMMITTED"
    assert writers._call(app, o01._READ, params) == outcome
    after = no_send._snapshot_sources(admin, keys)
    assert before[_Q01] == () and len(after.pop(_Q01)) == 1
    assert after == {key: value for key, value in before.items() if key != _Q01}
    assert writers._snapshot(admin, keys) == costs
