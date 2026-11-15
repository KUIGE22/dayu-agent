"""验收原生 O01 迟到无发送回执和隔离审计结果。"""

from ast import Call, Name, literal_eval, parse, walk
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.contracts import agent_execution as contracts
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from tests.integration.investment import test_b0_f0_outcome_owner as o01
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_no_send_cost as no_send
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import Row, _outcome_parameters
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration
_O01_FILE = "staged-o01-late-no-send.sql"
_O01_PIN = "e5d7be316b76075120108f52ecca426f19c1645f28a3b108d087a321c0a62164"
_O01_INVALID = "AGENT_OUTCOME_INTEGRITY_CONFLICT"
_O30_FILE = "staged-o30-no-send-audit-result.sql"
_O30_PIN = "5f4a371f6282bcb17f7068ca1bf6a1fe3b04110513e7c38dbb3a7ddaf9c7f994"
_O30_ENTRY = "insert_staged_no_send_invocation_result_v1"
_O30 = text(f"SELECT r.* FROM dayu_platform.{_O30_ENTRY}({writers._INVOCATION}) r")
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


@pytest.mark.parametrize("audit_result", [False, True], ids=["native-o01", "native-o01-and-audit"])
def test_late_no_send_only_accepts_exact_committed_close_after_cost_release(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, audit_result: bool,
) -> None:
    """保留原 O01 写入与读回入口，只接纳精确的迟到无发送证据。"""
    admin, app = shadow_v6_candidate_pg
    keys, _ = no_send._prepare(admin, app, o01_outcome=None)
    with admin.begin() as conn:
        _install_late_outcome(conn)
        if audit_result:
            _install_audit_result(conn)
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
            audit = writers._commit_and_replay(system, _O30, keys, monkeypatch)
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
