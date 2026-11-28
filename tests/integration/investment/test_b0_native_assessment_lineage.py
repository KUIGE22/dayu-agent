"""在隔离 PostgreSQL 中沿 O01 合成结果核对原评估解析器及 P1 父键。"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from dayu.contracts.agent_execution import (
    NativeDocumentV1,
    OutcomeIdentityV1,
    ProviderLifecycleStateV1,
    ProviderOperationIdentityStateV1,
    RunProviderReceiptV1,
    ResultEvidenceV1,
    RunOutcomeEnvelopeV1,
    UsageObservationV1,
    build_result_envelope_v1,
    encode_usage_observation_v1,
    hash_usage_observation_v1,
    hash_run_provider_receipt_v1,
    parse_outcome_document_body_v1,
    parse_receipt_set_v1,
    parse_run_outcome_envelope_v1,
    provider_operation_identity_sha256_v1,
)
from dayu.investment.domain.agent_assessment import (
    AssessmentDecisionV1,
    AssessmentExpectedContext,
    AssessmentParseError,
    AssessmentRejectionCode,
    ExpectedBundleItemV1,
    ParsedAgentAssessmentV1,
    parse_agent_assessment_v1,
)
from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment.db_clock_fixture import wait_clock_after
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
    seed_invocation_result,
)
from tests.integration.investment.test_b0_o44_planner_bytes import _canonical, _domain_hash
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.investment import test_agent_assessment as assessment_golden
from tests.investment.test_agent_execution_outcome_contract import _C1_GOLDENS

pytestmark = pytest.mark.integration

_BUNDLE = ("evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256")
_INVOCATION = ("invocation_id", "invocation_version", "intent_sha256")
_RESULT = ("result_id", "result_version", "result_sha256")
_EVIDENCE = ("assessment_execution_evidence_id", "evidence_version", "evidence_sha256")
_ASSESSMENT = ("assessment_id", "assessment_version", "assessment_sha256")
_SCOPE = (*phase._UNIT_KEY, *_BUNDLE, *_INVOCATION)
_UNIT_FILTER = " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY)
_RESULT_FILTER = " AND ".join(f"{key}=:{key}" for key in ("tenant_id", *_RESULT))
_Q34 = "agent_assessment_execution_evidence"
_Q37 = "agent_assessments"
_Q38 = "agent_assessment_citations"
_Q39 = "unit_primary_treatment_bindings"
_Q63 = "agent_assessment_claims"
_Q64 = "agent_assessment_risk_flags"
_Q08 = "quant_evidence_bundle_items"



@dataclass(frozen=True, slots=True)
class AssessmentChain:
    """保存原生评估父链的键及来源，用于独立读取。"""

    portfolio: Row
    opening: Row
    scope: Row
    policy: Row
    binding: Row
    result: Row
    item: Row
    parsed: ParsedAgentAssessmentV1
    raw: bytes


def _digest(label: str) -> str:
    """参数为固定合成标签，返回夹具专用投影摘要。编码失败时传播异常。"""
    return _domain_hash("FIXTURE_PRIMARY_ASSESSMENT_V1", label.encode())


def _insert(conn: Connection, table: str, row: Row) -> None:
    """参数为连接、固定表及合成行。使用原 P1 约束写入，失败时传播数据库异常。"""
    assert table in {_Q08, _Q34, _Q37, _Q38, _Q39, _Q63, _Q64}
    conn.execute(text(f"""
        INSERT INTO dayu_platform.{table} ({', '.join(row)}) VALUES ({', '.join(f':{k}' for k in row)})
    """), row)


def _seed_source_item(conn: Connection, portfolio: Row, scope: Row) -> None:
    """参数为连接、组合及单元范围。让合成 Q08 引用实际落库的资金工件，外键失配时传播异常。"""
    bundle = dict(conn.execute(text(f"""
        SELECT {', '.join(_BUNDLE)} FROM dayu_platform.quant_experiment_units WHERE {_UNIT_FILTER}
    """), scope).mappings().one())
    updated = conn.execute(text("""
        UPDATE dayu_platform.quant_evidence_bundles SET expected_item_count=1, manifest_bytes=:manifest
        WHERE tenant_id=:tenant_id AND evidence_bundle_id=:evidence_bundle_id
          AND evidence_bundle_version=:evidence_bundle_version AND evidence_bundle_sha256=:evidence_bundle_sha256
    """), {**scope, **bundle, "manifest": b'{"synthetic_assessment_item":0}'})
    assert updated.rowcount == 1
    identity = b'{"synthetic_assessment_funding":true}'
    _insert(conn, _Q08, {
        "tenant_id": scope["tenant_id"], **bundle, "item_ordinal": 0,
        **{name: portfolio[f"funding_{name}"] for name in ("artifact_id", "artifact_version", "artifact_content_sha256")},
        "extraction_identity_bytes": identity, "extraction_identity_sha256": sha256(identity).hexdigest(),
        "item_sha256": _digest("bundle-item"), "evidence_at": phase._STAMP, "created_at": phase._STAMP,
    })


def _read_assessment_context(
    conn: Connection, unit: Row, expected_market: tuple[str, str] | None = None,
) -> tuple[AssessmentExpectedContext, Row]:
    """参数为连接及单元全键。由已封存证据包、单元及工件返回解析上下文和条目，失配时拒绝。"""
    values: Row = dict(conn.execute(text(f"""
        SELECT u.experiment_id, u.unit_id, u.candidate_id, u.security_id, u.horizon_id,
               b.evidence_bundle_id, b.evidence_bundle_version, b.evidence_bundle_sha256, b.expected_item_count,
               i.item_ordinal, i.artifact_id, i.artifact_version, i.artifact_content_sha256, i.item_sha256,
               i.extraction_identity_bytes, i.extraction_identity_sha256, a.inline_bytes, a.schema_name
        FROM (SELECT * FROM dayu_platform.quant_experiment_units WHERE {_UNIT_FILTER}) u
        JOIN dayu_platform.quant_evidence_bundles b USING (tenant_id, {', '.join(_BUNDLE)})
        JOIN dayu_platform.quant_evidence_bundle_items i USING (tenant_id, {', '.join(_BUNDLE)})
        JOIN dayu_platform.quant_artifacts a USING (tenant_id, artifact_id, artifact_version, artifact_content_sha256)
        WHERE b.state='SEALED' AND a.state='SEALED' AND a.content_mode='INLINE' AND u.unit_state='ELIGIBLE'
    """), unit).mappings().one())
    experiment, unit_id, candidate, security, bundle = (
        values["experiment_id"], values["unit_id"], values["candidate_id"], values["security_id"], values["evidence_bundle_id"],
    )
    version, digest, horizon = values["evidence_bundle_version"], values["evidence_bundle_sha256"], values["horizon_id"]
    artifact, av, ah = values["artifact_id"], values["artifact_version"], values["artifact_content_sha256"]
    assert isinstance(experiment, UUID) and isinstance(unit_id, UUID) and isinstance(candidate, UUID)
    assert isinstance(security, UUID) and isinstance(bundle, UUID) and isinstance(version, int)
    assert isinstance(digest, str) and isinstance(horizon, str)
    assert isinstance(artifact, UUID) and isinstance(av, int) and isinstance(ah, str)
    extraction, content = values["extraction_identity_bytes"], values["inline_bytes"]
    assert isinstance(extraction, bytes) and isinstance(content, bytes)
    assert sha256(extraction).hexdigest() == values["extraction_identity_sha256"]
    content_sha = sha256(content).hexdigest()
    if expected_market is None:
        assert content_sha == ah
    else:
        assert values["schema_name"] == "investment.market-price-input" and (ah, content_sha) == expected_market
    assert values["item_ordinal"] == 0 and values["expected_item_count"] == 1
    return AssessmentExpectedContext(
        experiment, unit_id, candidate, str(security), bundle, version, digest, horizon,
        (ExpectedBundleItemV1(0, artifact, av, ah),),
    ), values


def _fixture_raw(context: AssessmentExpectedContext, decision: AssessmentDecisionV1) -> bytes:
    """参数为实际读回的上下文。将独立黄金向量绑定至来源身份并返回字节，形态失配时抛断言。"""
    payload: dict[str, JsonValue] = loads(assessment_golden.GOLDEN)
    payload.update(
        experiment_id=str(context.experiment_id), unit_id=str(context.unit_id), candidate_id=str(context.candidate_id),
        security_id=context.security_id, evidence_bundle_id=str(context.evidence_bundle_id),
        evidence_bundle_version=context.evidence_bundle_version, evidence_bundle_sha256=context.evidence_bundle_sha256,
        horizon_id=context.horizon_id,
    )
    items = payload["citations"]
    assert isinstance(items, list)
    source = context.bundle_items[0]
    for item in items:
        assert isinstance(item, dict)
        item.update(evidence_id=str(source.evidence_id), evidence_version=source.evidence_version,
                    evidence_sha256=source.evidence_sha256)
    payload["risk_flags"] = ["VALUATION_RISK"]
    items.append({
        "citation_ordinal": len(items), "bundle_item_ordinal": 0, "evidence_id": str(source.evidence_id),
        "evidence_version": source.evidence_version, "evidence_sha256": source.evidence_sha256,
        "claim_target": "RISK_FLAG:VALUATION_RISK",
    })
    payload["decision"] = decision.value
    if decision is AssessmentDecisionV1.ABSTAIN:
        payload["confidence_ppm"] = 0
        claims = payload["claims"]
        assert isinstance(claims, list) and len(claims) == 1
        claim = claims[0]
        assert isinstance(claim, dict)
        claim.update(kind="UNCERTAINTY", display_text="合成证据不足以支持判断")
    if decision in (AssessmentDecisionV1.CAUTION, AssessmentDecisionV1.REJECT):
        claims = payload["claims"]
        assert isinstance(claims, list)
        claims.append({"claim_id": "C0001", "claim_ordinal": 1, "display_text": "估值存在不确定性",
                       "kind": "UNCERTAINTY", "citation_ordinals": [len(items)]})
        items.append({"citation_ordinal": len(items), "bundle_item_ordinal": 0, "evidence_id": str(source.evidence_id),
                      "evidence_version": source.evidence_version, "evidence_sha256": source.evidence_sha256,
                      "claim_target": "CLAIM:C0001"})
    return _canonical(payload)


def _typed_outcome(
    arc: Row, invocation: Row, raw: bytes, *,
    first_send: tuple[RunProviderReceiptV1, str] | None = None,
    terminal_usage: UsageObservationV1 | None = None, observed_operation: str | None = None,
) -> tuple[RunOutcomeEnvelopeV1, str]:
    """参数为 ARC、Q29 和载荷。使用冻结的合成 C1 历史生成原信封及用量摘要，失配时拒绝。"""
    tenant, job, correlation, attempt = (
        arc["tenant_id"], arc["job_run_id"], arc["id"], arc["original_invocation_attempt_id"],
    )
    host, fence, token, sink = (
        arc["reserved_host_run_id"], arc["original_invocation_attempt_fence"],
        arc["original_invocation_attempt_token_sha256"], invocation["sink_key_sha256"],
    )
    assert isinstance(tenant, UUID) and isinstance(job, UUID) and isinstance(correlation, UUID)
    assert isinstance(attempt, UUID) and isinstance(host, str) and isinstance(fence, int)
    assert isinstance(token, str) and isinstance(sink, str)
    identity = OutcomeIdentityV1(tenant, job, correlation, host, sink, attempt, fence, token, attempt, fence, token)
    original = parse_run_outcome_envelope_v1(_C1_GOLDENS["G24_NORMAL_ENVELOPE"][0])
    fixture = parse_receipt_set_v1(original.lifecycle_receipt_set_canonical_bytes)
    usage_bytes = encode_usage_observation_v1(terminal_usage) if terminal_usage is not None else None
    usage_sha = hash_usage_observation_v1(terminal_usage) if terminal_usage is not None else None
    entries = []
    for entry in fixture.entries:
        receipt = replace(entry.receipt, run_id=host)
        if usage_bytes is not None and usage_sha is not None and receipt.lifecycle_state in (
            ProviderLifecycleStateV1.RESPONSE, ProviderLifecycleStateV1.DONE,
        ):
            receipt = replace(receipt, usage_observation_bytes=usage_bytes, usage_observation_sha256=usage_sha)
        if (
            observed_operation is not None
            and entry.provider_operation_identity_state is not ProviderOperationIdentityStateV1.NOT_OBSERVED
        ):
            state = ProviderOperationIdentityStateV1.OBSERVED
            receipt = replace(receipt, provider_request_id=observed_operation)
            entry = replace(
                entry, receipt=receipt, receipt_sha256=hash_run_provider_receipt_v1(receipt),
                provider_operation_identity_state=state,
                provider_operation_identity_sha256=provider_operation_identity_sha256_v1(state, observed_operation),
            )
        entries.append(replace(entry, receipt=receipt, receipt_sha256=hash_run_provider_receipt_v1(receipt)))
    if first_send is not None:
        leaf, fingerprint = first_send
        elapsed = leaf.occurred_at_utc_us - entries[0].receipt.occurred_at_utc_us
        for index, entry in enumerate(entries[1:], 1):
            receipt = replace(
                entry.receipt, occurred_at_utc_us=entry.receipt.occurred_at_utc_us + elapsed,
                route_sha256=leaf.route_sha256 or entry.receipt.route_sha256,
                model_sha256=leaf.model_sha256 or entry.receipt.model_sha256,
                account_sha256=leaf.account_sha256 or entry.receipt.account_sha256,
            )
            entries[index] = replace(
                entry, receipt=receipt, receipt_sha256=hash_run_provider_receipt_v1(receipt),
                request_fingerprint=fingerprint,
            )
        entries[0] = replace(
            entries[0], receipt=leaf, receipt_sha256=hash_run_provider_receipt_v1(leaf), request_fingerprint=fingerprint,
        )
    history = replace(fixture, tenant_id=tenant, job_run_id=job, correlation_id=correlation, reserved_host_run_id=host,
                      original_attempt_id=attempt, sink_key_sha256=sink, entries=tuple(entries))
    payload = NativeDocumentV1("AgentAssessmentV1", 1, raw, sha256(raw).hexdigest())
    return build_result_envelope_v1(identity, original.terminal_ordinal, history, payload), entries[-1].receipt.usage_observation_sha256


def _durable_raw(conn: Connection, result: Row) -> bytes:
    """参数为连接及 Q31 键。核对原 O01 文档后用 C1 解析器提取应用载荷，失配时拒绝。"""
    stored: Row = dict(conn.execute(text(f"""
        SELECT r.result_bytes, q.envelope_bytes, q.result_document_bytes, q.host_outcome
        FROM (SELECT * FROM dayu_platform.agent_research_invocation_results WHERE {_RESULT_FILTER}) r
        JOIN dayu_platform.agent_research_invocations i USING (tenant_id, {', '.join(_INVOCATION)})
        JOIN dayu_platform.agent_run_outcome_commits q ON (
            q.tenant_id,q.job_run_id,q.correlation_id,q.reserved_host_run_id,q.sink_key_sha256,
            q.envelope_sha256,q.result_document_sha256,q.original_invocation_attempt_id,q.completing_attempt_id
        )=(r.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,r.sink_key_sha256,
            r.generic_envelope_sha256,r.generic_result_document_sha256,r.original_invocation_attempt_id,r.completing_attempt_id)
        WHERE i.sink_key_sha256=r.sink_key_sha256 AND q.host_outcome=r.host_outcome
          AND r.host_outcome='RESULT_COMMITTED' AND r.consumption_disposition='USABLE'
    """), result).mappings().one())
    document, envelope = stored["result_bytes"], stored["envelope_bytes"]
    assert isinstance(document, bytes) and isinstance(envelope, bytes)
    assert document == stored["result_document_bytes"] == parse_run_outcome_envelope_v1(envelope).result_canonical_bytes
    body = parse_outcome_document_body_v1(document)
    assert isinstance(body.evidence, ResultEvidenceV1)
    assert (body.evidence.payload.schema_name, body.evidence.payload.schema_version) == ("AgentAssessmentV1", 1)
    return body.evidence.payload.canonical_bytes


def _insert_evidence(
    conn: Connection, invocation: Row, result: Row, raw: bytes, parsed: ParsedAgentAssessmentV1, now: datetime,
) -> Row:
    """参数为连接、调用和结果、原字节、解析结果及数据库时间。返回受控 Q34，错接父键时须拒绝。"""
    row: Row = {
        **{key: invocation[key] for key in _SCOPE}, **{key: result[key] for key in _RESULT},
        "assessment_execution_evidence_id": uuid4(), "evidence_version": 1,
        "evidence_sha256": _digest(f"evidence:{parsed.parse_replay_sha256}:{result['result_sha256']}"),
        "validator_version": 1, "execution_contract_sha256": _digest("fixture-contract"),
        "prompt_schema_sha256": _digest("fixture-prompt-schema"), "model_pricing_budget_sha256": _digest("fixture-budget"),
        "raw_result_sha256": sha256(raw).hexdigest(),
        "evidence_state": "ABSTAINED" if parsed.assessment.decision is AssessmentDecisionV1.ABSTAIN else "VALIDATED",
        "consumption_disposition": result["consumption_disposition"], "created_at": now, "failure_code": None,
    }
    for field, constraint in (("result_sha256", "fk_evidence_invocation_result"), ("unit_sha256", "fk_evidence_invocation_scope")):
        with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
            _insert(conn, _Q34, {**row, field: _digest(f"wrong:{field}")})
        assert isinstance(rejected.value.orig, ForeignKeyViolation)
        assert rejected.value.orig.diag.constraint_name == constraint
    _insert(conn, _Q34, row)
    return row


def _insert_assessment(
    conn: Connection, evidence: Row, item: Row, parsed: ParsedAgentAssessmentV1, now: datetime,
) -> Row:
    """参数为连接、评估证据、来源条目、解析结果及时间。写入规范化合成行，返回评估键。"""
    parent: Row = {
        **{key: evidence[key] for key in (*_SCOPE, *_EVIDENCE)}, "assessment_id": uuid4(),
        "assessment_version": 1, "assessment_sha256": _digest(f"assessment:{parsed.parse_replay_sha256}"),
    }
    model = parsed.assessment
    _insert(conn, _Q37, {
        **parent, "decision": model.decision.value, "confidence_ppm": model.confidence_ppm,
        "expected_claim_count": len(model.claims), "expected_citation_count": len(model.citations),
        "expected_risk_flag_count": len(model.risk_flags), "content_root_sha256": parsed.parse_replay_sha256,
        "state": "DRAFT", "row_version": 0, "created_at": now, "sealed_at": None,
    })
    for claim in model.claims:
        _insert(conn, _Q63, {
            **parent, "claim_id": claim.claim_id, "claim_ordinal": claim.claim_ordinal, "claim_kind": claim.kind.value,
            "display_text": claim.display_text, "claim_sha256": _digest(claim.claim_id), "created_at": now,
        })
    for ordinal, flag in enumerate(model.risk_flags):
        _insert(conn, _Q64, {
            **parent, "risk_flag": flag.value, "flag_ordinal": ordinal,
            "flag_sha256": _digest(f"risk:{flag.value}"), "created_at": now,
        })
    for citation in model.citations:
        target, _, suffix = citation.claim_target.partition(":")
        row: Row = {
            **parent, **{key: item[key] for key in ("artifact_id", "artifact_version", "artifact_content_sha256", "item_sha256")},
            "citation_ordinal": citation.citation_ordinal, "bundle_item_ordinal": citation.bundle_item_ordinal,
            "target_kind": "RISK" if target == "RISK_FLAG" else target,
            "target_claim_id": suffix if target == "CLAIM" else None,
            "target_risk_flag": suffix if target == "RISK_FLAG" else None,
            "citation_sha256": _digest(f"citation:{citation.citation_ordinal}:{item['item_sha256']}"), "created_at": now,
        }
        if target == "RISK_FLAG":
            for field, bad, constraint in (
                ("item_sha256", _digest("wrong-bundle-item"), "fk_citation_bundle_item"),
                ("target_risk_flag", "EVENT_RISK", "fk_citation_risk_flag"),
            ):
                with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
                    _insert(conn, _Q38, {**row, field: bad})
                assert isinstance(rejected.value.orig, ForeignKeyViolation)
                assert rejected.value.orig.diag.constraint_name == constraint
        _insert(conn, _Q38, row)
    return parent


def _bind_both_arms(conn: Connection, evidence: Row, assessment: Row, arms: Row, now: datetime) -> Row:
    """参数为连接、证据、评估、实验臂及时间。核对草稿拒绝和封存全键，返回受控绑定。"""
    row: Row = {
        **{key: evidence[key] for key in (*_SCOPE, *_EVIDENCE, "evidence_state", "consumption_disposition", "failure_code")},
        **{key: assessment[key] for key in _ASSESSMENT}, **arms,
        "binding_id": uuid4(), "assessment_present": True, "assessment_state": "SEALED", "created_at": now,
        "assessment_ref_sha256": _digest(f"SEALED:{assessment['assessment_sha256']}"),
        "binding_sha256": _digest(f"SEALED:{assessment['assessment_sha256']}:{arms['a1_arm_id']}:{arms['a2_arm_id']}"),
    }
    with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
        _insert(conn, _Q39, row)
    assert isinstance(rejected.value.orig, ForeignKeyViolation)
    assert rejected.value.orig.diag.constraint_name == "fk_uptb_sealed_assessment"
    updated = conn.execute(text("""
        UPDATE dayu_platform.agent_assessments SET state='SEALED', row_version=1, sealed_at=:now
        WHERE tenant_id=:tenant_id AND assessment_id=:assessment_id AND assessment_version=:assessment_version
          AND assessment_sha256=:assessment_sha256 AND state='DRAFT' AND row_version=0
    """), {**assessment, "now": now})
    assert updated.rowcount == 1
    for changes, kind, constraint in (
        ({"assessment_state": "DRAFT"}, CheckViolation, "ck_q39_inline_03"),
        ({"a1_arm_id": arms["a2_arm_id"]}, ForeignKeyViolation, "fk_uptb_a1_arm"),
        ({"evidence_sha256": _digest("wrong-evidence")}, ForeignKeyViolation, "fk_uptb_complete_evidence"),
        ({"assessment_sha256": _digest("wrong-assessment")}, ForeignKeyViolation, "fk_uptb_sealed_assessment"),
    ):
        with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
            _insert(conn, _Q39, {**row, **changes})
        assert isinstance(rejected.value.orig, kind)
        assert rejected.value.orig.diag.constraint_name == constraint
    _insert(conn, _Q39, row)
    return row


def _seed_assessment_parents(
    engine: Engine, *, open_portfolio: Callable[[Connection, Row], tuple[Row, Row]] | None,
) -> tuple[Row, Row, Row, Row, Row]:
    """从隔离引擎种下组合、单元和已封存证据，并返回两臂及策略父键。失配时传播数据库异常。"""
    with engine.begin() as conn:
        install_fixture_research_routines(conn)
    return _seed_installed_assessment_parents(engine, open_portfolio=open_portfolio)


def _seed_assessment_arms(conn: Connection, portfolio: Row) -> Row:
    """为合成评估保留原 A1 和 A2 实验臂。"""
    arms: Row = {}
    experiment = {key: portfolio[key] for key in phase._EXPERIMENT_KEY}
    for arm in ("A1", "A2"):
        row = {**phase._arm(experiment), "arm_code": arm, "cost_allocation_weight_ppm": 0,
               "cost_recipient_sha256": _digest(arm)}
        phase._insert(conn, phase._ARMS, row)
        arms.update({f"{arm.lower()}_arm_id": row["arm_id"], f"{arm.lower()}_arm_code": arm})
    return arms


def _seed_installed_assessment_parents(
    engine: Engine, *, open_portfolio: Callable[[Connection, Row], tuple[Row, Row]] | None,
) -> tuple[Row, Row, Row, Row, Row]:
    """在已安装研究例程的隔离引擎写入合成父键。安装形状或数据失配时传播数据库异常。"""
    portfolio, opening = genesis._parents_and_genesis(engine)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        if open_portfolio is None:
            genesis._insert(conn, genesis._RECEIPT, opening)
        else:
            portfolio, opening = open_portfolio(conn, portfolio)
        arms = _seed_assessment_arms(conn, portfolio)
        scope, policy = physical._unit_scope(conn, portfolio, runtime._lot(conn, portfolio))
        _seed_source_item(conn, portfolio, scope)
    return portfolio, opening, scope, policy, arms


def seed_assessment_chain(
    engine: Engine, app: Engine, decision: AssessmentDecisionV1,
    *, open_portfolio: Callable[[Connection, Row], tuple[Row, Row]] | None = None, research_installed: bool = False,
) -> AssessmentChain:
    """在隔离引擎中提交指定评估并持久化其父键，失配时传播异常。"""
    seed_parents = _seed_installed_assessment_parents if research_installed else _seed_assessment_parents
    portfolio, opening, scope, policy, arms = seed_parents(engine, open_portfolio=open_portfolio)
    binding, result, item, parsed, raw = commit_fixture_assessment(engine, app, scope, arms, decision)
    return AssessmentChain(portfolio, opening, scope, policy, binding, result, item, parsed, raw)


def commit_fixture_assessment(
    engine: Engine, app: Engine, scope: Row, arms: Row, decision: AssessmentDecisionV1,
    *, expected_market: tuple[str, str] | None = None, guarded_hold: bool = False,
    build_outcome: Callable[[Row, Row, bytes], tuple[RunOutcomeEnvelopeV1, str]] = _typed_outcome,
) -> tuple[Row, Row, Row, ParsedAgentAssessmentV1, bytes]:
    """对已有 Q12 执行合成 O01 持久化。返回绑定、结果、来源与解析证据，失配时抛异常。"""
    arc = enqueue_and_reserve(engine, app, scope)
    with engine.begin() as conn:
        context, _ = _read_assessment_context(conn, scope, expected_market)
        invocation = seed_bound_research_invocation(conn, scope, arc, guarded_hold=guarded_hold)
        # Q01 提交必须晚于本 Q29 的 created_at；虚拟机时钟会小幅回跳，提交前先等库钟追平。
        created_at = invocation["created_at"]
        assert isinstance(created_at, datetime)
        wait_clock_after(conn, created_at)
    raw = _fixture_raw(context, decision)
    envelope, usage_hash = build_outcome(arc, invocation, raw)
    generic = commit_generic_fixture(app, arc, envelope=envelope)
    assert generic["host_outcome"] == "RESULT_COMMITTED" and generic["result_document_bytes"] == envelope.result_canonical_bytes
    with engine.begin() as conn:
        result = seed_invocation_result(conn, invocation, usage_observation_sha256=usage_hash)
    engine.dispose()
    with engine.begin() as conn:
        context, item = _read_assessment_context(conn, scope, expected_market)
        retained = _durable_raw(conn, result)
        assert retained == raw and result["usage_observation_sha256"] == usage_hash
        parsed = parse_agent_assessment_v1(retained, context)
        assert parsed.normalized_bytes == raw and parsed.assessment.decision is decision
        wrong_item = replace(context.bundle_items[0], evidence_sha256=_digest("wrong-item"))
        with pytest.raises(AssessmentParseError) as mismatched:
            parse_agent_assessment_v1(retained, replace(context, bundle_items=(wrong_item,)))
        assert mismatched.value.code is AssessmentRejectionCode.CITATION_INVALID
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        evidence = _insert_evidence(conn, invocation, result, retained, parsed, now)
        assessment = _insert_assessment(conn, evidence, item, parsed, now)
        binding = _bind_both_arms(conn, evidence, assessment, arms, now)
    return binding, result, item, parsed, raw


def test_durable_synthetic_assessment_binds_exact_source_and_both_arms(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """参数为隔离管理和应用引擎。核对 O01 原字节、原解析器和评估父链，偏离时测试失败。"""
    engine, app = shadow_v6_pg
    chain = seed_assessment_chain(engine, app, AssessmentDecisionV1.SUPPORT)
    binding, scope, result = chain.binding, chain.scope, chain.result
    raw, parsed, item = chain.raw, chain.parsed, chain.item
    engine.dispose()
    with engine.begin() as observer:
        row = observer.execute(text(f"""
            SELECT b.*, e.raw_result_sha256, a.decision, a.confidence_ppm, a.content_root_sha256,
                a.expected_claim_count, a.expected_citation_count, a.expected_risk_flag_count
            FROM dayu_platform.{_Q39} b
            JOIN dayu_platform.{_Q34} e USING ({', '.join((*_SCOPE, *_EVIDENCE, 'evidence_state', 'consumption_disposition'))})
            JOIN dayu_platform.{_Q37} a USING ({', '.join((*_SCOPE, *_EVIDENCE, *_ASSESSMENT))})
            WHERE b.tenant_id=:tenant_id AND b.binding_id=:binding_id AND b.assessment_state=a.state
        """), binding).mappings().one()
        assert {key: row[key] for key in binding} == binding
        assert (row["raw_result_sha256"], row["decision"], row["confidence_ppm"], row["content_root_sha256"]) == (
            sha256(raw).hexdigest(), "SUPPORT", 700_000, parsed.parse_replay_sha256,
        )
        assert (row["expected_claim_count"], row["expected_citation_count"], row["expected_risk_flag_count"]) == (1, 3, 1)
        links = observer.execute(text(f"""
            SELECT c.citation_ordinal, c.target_kind, k.claim_id, k.display_text, f.risk_flag, i.item_sha256
            FROM dayu_platform.{_Q38} c
            JOIN dayu_platform.{_Q08} i USING (tenant_id, {', '.join(_BUNDLE)}, artifact_id, artifact_version,
                                               artifact_content_sha256, item_sha256)
            LEFT JOIN dayu_platform.{_Q63} k ON k.tenant_id=c.tenant_id AND k.assessment_id=c.assessment_id
                AND k.assessment_version=c.assessment_version AND k.claim_id=c.target_claim_id
            LEFT JOIN dayu_platform.{_Q64} f ON f.tenant_id=c.tenant_id AND f.assessment_id=c.assessment_id
                AND f.assessment_version=c.assessment_version AND f.risk_flag=c.target_risk_flag
            WHERE c.tenant_id=:tenant_id AND c.assessment_id=:assessment_id AND c.bundle_item_ordinal=i.item_ordinal
            ORDER BY c.citation_ordinal
        """), binding).all()
        assert links == [
            (0, "CLAIM", "C0000", "增长", None, item["item_sha256"]),
            (1, "DECISION", None, None, None, item["item_sha256"]),
            (2, "RISK", None, None, "VALUATION_RISK", item["item_sha256"]),
        ]
        assert _durable_raw(observer, result) == raw
    with app.begin() as reader:
        query = text(f"SELECT binding_id FROM dayu_platform.{_Q39} WHERE binding_id=:binding_id")
        phase.snapshots._set_tenant(reader, uuid4())
        assert reader.execute(query, binding).scalar_one_or_none() is None
        phase.snapshots._set_tenant(reader, scope["tenant_id"])
        assert reader.execute(query, binding).scalar_one() == binding["binding_id"]
        with pytest.raises(DBAPIError) as denied, reader.begin_nested():
            reader.execute(text(f"DELETE FROM dayu_platform.{_Q39} WHERE binding_id=:binding_id"), binding)
        assert isinstance(denied.value.orig, InsufficientPrivilege)
