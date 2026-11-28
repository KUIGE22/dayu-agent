"""在原生 O08 首笔 BUY 的同一批次建立评估、A1/A2 VETO 与原 O28 终态。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.agent_assessment import (
    AssessmentDecisionV1,
    AssessmentParseError,
    AssessmentRejectionCode,
    ParsedAgentAssessmentV1,
    parse_agent_assessment_v1,
)
from dayu.investment.domain.evidence import JsonValue

from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_native_assessment_lineage as assessment
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as veto
from tests.integration.investment import test_b0_shadow_buy_digests as proposals
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_research_continuation_worker as worker
from tests.integration.investment import test_b0_staged_assessment_rejection as continuation
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_staged_cost_cuts as costs
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o08_native_buy_evidence_fixture import read_native_buy_evidence_fixture
from tests.integration.investment.o08_native_buy_m1_assessment_fixture import read_native_buy_m1_assessment_context
from tests.integration.investment.o10_buy_veto_assessed_cost_fixture import (
    _complete_reject_outcome,
    prepare_o10_buy_veto_assessed_source,
)
from tests.integration.investment.o28_no_effect import read_financial_rows
from tests.integration.investment.o28_research_parent import Row, install_fixture_research_routines
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import (
    install_research_owner_coinstall_fixture,
)

_PEERS = ("A1", "A2")
_PRE_SETTLEMENT_EFFECTS = [("Q0", "ADMISSION", 2), ("Q0", "FILL", 3)]
_PEER_TERMINALS = [(arm, "ADMISSION", 2) for arm in _PEERS]

_UNIT_WHERE = " AND ".join(f"u.{key}=:{key}" for key in phase._UNIT_KEY)
_INVOCATION_SCOPE = ("tenant_id", *assessment._INVOCATION)
_INVOCATION_JOIN = ",".join(_INVOCATION_SCOPE)
_RESULT = text(f"""
    SELECT * FROM dayu_platform.agent_research_invocation_results
    WHERE {" AND ".join(f"{key}=:{key}" for key in _INVOCATION_SCOPE)}
""")
_WORKER_COUNTS = text(f"""
    SELECT
        (SELECT count(*) FROM dayu_platform.agent_research_invocations u
         JOIN dayu_platform.agent_research_invocation_results USING ({_INVOCATION_JOIN}) WHERE {_UNIT_WHERE}),
        (SELECT count(*) FROM dayu_platform.{assessment._Q34} u WHERE {_UNIT_WHERE}),
        (SELECT count(*) FROM dayu_platform.{assessment._Q37} u WHERE {_UNIT_WHERE}),
        (SELECT count(*) FROM dayu_platform.{assessment._Q39} u WHERE {_UNIT_WHERE})
""")
_WORKER_BINDING = text(f"""
    SELECT u.*,e.raw_result_sha256,e.result_id,e.result_version,e.result_sha256,
           a.decision,a.expected_citation_count
    FROM dayu_platform.{assessment._Q39} u
    JOIN dayu_platform.{assessment._Q34} e USING (
        {",".join((*assessment._SCOPE, *assessment._EVIDENCE, "evidence_state", "consumption_disposition"))}
    )
    JOIN dayu_platform.{assessment._Q37} a USING (
        {",".join((*assessment._SCOPE, *assessment._EVIDENCE, *assessment._ASSESSMENT))}
    )
    WHERE {_UNIT_WHERE} AND a.state='SEALED' AND u.assessment_state=a.state
""")
_Q38_SCOPE = (*assessment._SCOPE, *assessment._EVIDENCE, *assessment._ASSESSMENT)
_WORKER_CITATIONS = text(f"""
    SELECT c.citation_ordinal,c.bundle_item_ordinal,c.artifact_id,c.artifact_version,c.artifact_content_sha256,
           c.target_kind,c.target_claim_id,c.target_risk_flag,i.item_sha256 AS member_sha256
    FROM dayu_platform.{assessment._Q38} c
    LEFT JOIN dayu_platform.quant_evidence_bundle_items i
      ON (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256,
          i.item_ordinal,i.artifact_id,i.artifact_version,i.artifact_content_sha256,i.item_sha256)
       =(c.tenant_id,c.evidence_bundle_id,c.evidence_bundle_version,c.evidence_bundle_sha256,
          c.bundle_item_ordinal,c.artifact_id,c.artifact_version,c.artifact_content_sha256,c.item_sha256)
    WHERE {" AND ".join(f"c.{key}=:{key}" for key in _Q38_SCOPE)}
""")
_URL_IDENTITY = text("""
    SELECT d.oid::bigint,current_database(),current_setting('server_version_num')
    FROM pg_catalog.pg_database d WHERE d.datname=current_database()
""")
_PROPOSAL_KEY = ("proposal_id", "proposal_version", "proposal_sha256")
_VERDICT_KEY = ("risk_verdict_id", "verdict_sha256")
_ADMISSION = text("""
    SELECT proposal_id,proposal_version,proposal_sha256,risk_verdict_id,verdict_sha256,
           accepted_delta_quantity,ordered_quantity,side,expected_reservation_member_count
    FROM dayu_platform.shadow_admission_receipts
    WHERE (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
        =(:tenant_id,:execution_effect_bundle_id,:effect_bundle_version,:effect_bundle_sha256)
""")


@dataclass(frozen=True, slots=True)
class NativeBuyAssessedPeers:
    """保留同一原生 USD 义务、已完成输入的 Q13、评估和两臂 VETO 提案。"""

    obligation: Row
    batch: Row
    assessment: veto.RetainedPeerAssessment
    peers: tuple[veto.RetainedPeerProposal, ...]


def install_native_buy_assessed_peers(conn: Connection, *, research_worker: bool = False) -> None:
    """参数为独立管理事务。装入已固定的 C13、研究、计费和同行结算入口，目录冲突时传播异常。"""
    conn.exec_driver_sql(
        codec._pinned(batch_guard._SOURCE, batch_guard._SOURCE_SHA256).decode(),
        execution_options=archive._NO_PARAMETERS,
    )
    install_fixture_research_routines(conn)
    install_research_owner_coinstall_fixture(conn)
    if research_worker:
        continuation.install_assessment_rejection(conn)
    billing.install_sent_cost_fixture(conn)
    effect.install_peer_no_effect_fixture(conn)



def _assert_worker_citations(conn: Connection, binding: Row, parsed: ParsedAgentAssessmentV1) -> None:
    """按完整评估范围读取全部物理引用，并匹配原 M1 成员与解析后的目标。"""
    citations = parsed.assessment.citations
    rows = conn.execute(_WORKER_CITATIONS, binding).mappings().all()
    assert len(rows) > 0 and len(rows) == len(citations) == binding["expected_citation_count"]
    expected = set()
    for citation in citations:
        kind, _, target = citation.claim_target.partition(":")
        expected.add((
            citation.citation_ordinal, citation.bundle_item_ordinal, citation.evidence_id,
            citation.evidence_version, citation.evidence_sha256,
            "RISK" if kind == "RISK_FLAG" else kind,
            target if kind == "CLAIM" else None, target if kind == "RISK_FLAG" else None,
        ))
    assert len(expected) == len(rows)
    assert all(isinstance(row["member_sha256"], str) for row in rows)
    assert {
        (row["citation_ordinal"], row["bundle_item_ordinal"], row["artifact_id"],
         row["artifact_version"], row["artifact_content_sha256"], row["target_kind"],
         row["target_claim_id"], row["target_risk_flag"])
        for row in rows
    } == expected


def _prepare_worker_assessment(
    admin: Engine, app: Engine, unit: Row, scope: Row, *, workspace: Path,
) -> veto.RetainedPeerAssessment:
    """用公开续接 Worker 消费 M1 同单元证据，再提交首代真实估算。"""
    tenant = unit["tenant_id"]
    assert isinstance(tenant, UUID)
    assert all(scope[name] == unit[name] for name in phase._UNIT_KEY)
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, tenant)
        assert reader.execute(_WORKER_COUNTS, unit).one() == (0, 0, 0, 0)
        assert [
            (row["arm_code"], row["effect_kind"], row["economic_commit_ordinal"])
            for row in reader.execute(o11._EFFECTS, unit).mappings()
        ] == _PRE_SETTLEMENT_EFFECTS
        database_identity = reader.execute(_URL_IDENTITY).one()
    with system.staged_system_engine(admin) as executor:
        with executor.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert reader.execute(_URL_IDENTITY).one() == database_identity
        keys, raw, context, envelope_sha, usage_sha = continuation.commit_research_source(
            admin, app, executor, unit, payload_case=AssessmentDecisionV1.REJECT,
            read_assessment_context=read_native_buy_m1_assessment_context,
            build_outcome=_complete_reject_outcome,
        )
        assert isinstance(source := keys["job_run_id"], UUID)
        with admin.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            phase.snapshots._set_tenant(reader, tenant)
            assert reader.execute(_WORKER_COUNTS, unit).one() == (0, 0, 0, 0)
            batch = population._read_batch_projection(reader, unit)
            assert (batch["input_state"], batch["input_row_version"], batch["execution_state"],
                    batch["execution_row_version"], batch["sealed_at"]) == ("MATERIALIZING", 0, "OPEN", 0, None)
        assert worker._read_continuation_receipts(admin, tenant, source) == ()
        receipt = worker.run_research_cli_continuation_job(admin, app, executor, keys, workspace)
        validated = continuation.read_assessment(executor, keys)
        assert isinstance(parsed := validated.assessment, ParsedAgentAssessmentV1)
        assert parsed.assessment.decision is AssessmentDecisionV1.REJECT and parsed.normalized_bytes == raw
        assert receipt["rejection_code"] is None
        assert isinstance(receipt_source := receipt["source_job_id"], str) and UUID(receipt_source) == source
        assert isinstance(receipt_result := receipt["result_id"], str)
        assert isinstance(receipt_binding := receipt["binding_id"], str)
        assert isinstance(receipt_evidence := receipt["assessment_execution_evidence_id"], str)
        result_identity = (UUID(receipt_result), receipt["result_version"], receipt["result_sha256"])
        assert result_identity == (validated.result_id, validated.result_version, validated.result_sha256)

        with admin.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            phase.snapshots._set_tenant(reader, tenant)
            assert reader.execute(_WORKER_COUNTS, unit).one() == (1, 1, 1, 1)
            result = dict(reader.execute(_RESULT, keys).mappings().one())
            binding = dict(reader.execute(_WORKER_BINDING, unit).mappings().one())
            assert tuple(result[name] for name in assessment._RESULT) == result_identity
            assert tuple(binding[name] for name in assessment._RESULT) == result_identity
            assert (binding["binding_id"], binding["binding_sha256"]) == (UUID(receipt_binding), receipt["binding_sha256"])
            assert (binding["assessment_execution_evidence_id"], binding["evidence_sha256"]) == (
                UUID(receipt_evidence), receipt["evidence_sha256"],
            )
            assert all(binding[name] == keys[name] == result[name] for name in _INVOCATION_SCOPE)
            assert all(binding[name] == keys[name] for name in assessment._BUNDLE)
            assert (binding["evidence_state"], binding["consumption_disposition"],
                    binding["assessment_present"], binding["decision"]) == ("VALIDATED", "USABLE", True, "REJECT")
            assert (result["generic_envelope_sha256"], result["usage_observation_sha256"]) == (envelope_sha, usage_sha)
            assert binding["raw_result_sha256"] == validated.raw_result_sha256 == sha256(raw).hexdigest()
            assert assessment._durable_raw(reader, result) == raw
            _assert_worker_citations(reader, binding, parsed)

        altered: JsonValue = loads(raw)
        assert isinstance(altered, dict) and isinstance(citations := altered["citations"], list)
        assert isinstance(first := citations[0], dict)
        forged = sha256(b"synthetic alternate M1 citation").hexdigest()
        assert first["evidence_sha256"] != forged
        first["evidence_sha256"] = forged
        with pytest.raises(AssessmentParseError) as invalid:
            parse_agent_assessment_v1(codec._canonical(altered), context)
        assert invalid.value.code is AssessmentRejectionCode.CITATION_INVALID
        target = {**keys, **result, "replay_sha256": parsed.parse_replay_sha256}
        v6._assert_rejected(app, continuation._ACCEPTED, target, "42501",
                            "permission denied for function stage_accepted_assessment_v1")
        assert forged != parsed.parse_replay_sha256
        v6._assert_rejected(executor, continuation._ACCEPTED, {**target, "replay_sha256": forged},
                            "23514", continuation._ACCEPTED_INVALID)

    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, tenant)
        assert dict(reader.execute(_WORKER_BINDING, unit).mappings().one()) == binding
    (retained_receipt,) = worker._read_continuation_receipts(admin, tenant, source)
    assert retained_receipt["outcome"] == "succeeded"
    assert isinstance(receipt_bytes := retained_receipt["result_bytes"], bytes) and loads(receipt_bytes) == receipt
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        invocation = complete._prepare_p09_complete(conn, unit)
        assert all(invocation[name] == keys[name] for name in _INVOCATION_SCOPE)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        resolution = costs._commit_p09_initial_estimate(conn, unit)
    assert all(resolution[name] == keys[name] for name in _INVOCATION_SCOPE)
    assert complete._decimal_estimate(admin, {**unit, **result, "tenant": tenant}, complete._P09_COMPLETE_COUNTS) == Decimal(4)
    return veto.RetainedPeerAssessment(binding, result, resolution, raw)


def prepare_native_buy_assessed_peers(
    admin: Engine, app: Engine, claim: Row, obligation: Row, monkeypatch: pytest.MonkeyPatch, *,
    slot_sha256: Mapping[str, str], use_m1_evidence: bool = False,
    research_worker_workspace: Path | None = None,
    prepare_assessment: Callable[[Engine, Engine, Row, Row], veto.RetainedPeerAssessment] | None = None,
) -> NativeBuyAssessedPeers:
    """从刚提交的原生 Q0 FILL 建立同单元评估和两臂零增量。

    Args:
        admin: 已安装研究、同行和原生 USD BUY 的隔离管理引擎。
        app: 原受限应用引擎，用于真实 Job、ARC 和 O01。
        claim: 已提交原生 BUY 的真实领取与请求键。
        obligation: 该 FILL 留下的真实初代 Q21 整行。
        monkeypatch: 仅用于将旧夹具复用到现有 BUY 和预声明槽。
        slot_sha256: Q13 首次写入时承诺的三个槽摘要。
        use_m1_evidence: 从首次 Q12 直接读取已核验的 M1 证据。
        research_worker_workspace: 合成 M1 证据的实际续接进程工作目录。
        prepare_assessment: 同一 Q12 的可选受控研究写入流程。
    Returns:
        原 Q21、现有 Q13 的 INPUT_COMPLETE 后像、原生评估及已完成 O28 的两个提案。
    Raises:
        AssertionError: 持久义务、相位、槽、评估费用或同行终态失配。
        SQLAlchemyError: PostgreSQL 拒绝实际研究、C13 推进或原生 O28。
    """
    assert research_worker_workspace is None or (use_m1_evidence and prepare_assessment is None)
    assert set(slot_sha256) == {"Q0", *_PEERS}
    assert (obligation["arm_code"], obligation["economic_state"], obligation["enqueue_state"]) == (
        "Q0", "PENDING_T1", "PENDING",
    )
    assert obligation["tenant_id"] == claim["tenant"]
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, obligation["tenant_id"])
        assert dict(reader.execute(settlement._OBLIGATION, claim).mappings().one()) == obligation
    insert = phase._insert

    def installed(existing: Engine, *, research_installed: bool = False) -> None:
        """复用已装配的数据库。引擎失配或请求 CLI 装配时抛断言。"""
        assert existing is admin and not research_installed

    def read_committed_buy(existing: Engine, restricted: Engine, patch: pytest.MonkeyPatch) -> tuple[Row, Row]:
        """参数为旧夹具引擎及替换范围。返回已提交的同一 BUY 键；重复接线或引擎失配时抛断言。"""
        assert existing is admin and restricted is app and patch is scoped_patch
        return obligation, claim

    def insert_declared_peer_slot(conn: Connection, table: str, row: Row) -> None:
        """参数为写事务、关系和值。按首次声明写同行槽，其它行沿原插入器写入；数据库错误向上传播。"""
        if table == phase._SLOTS:
            assert all(row[key] == obligation[key] for key in phase._UNIT_KEY)
            arm = row["arm_code"]
            assert isinstance(arm, str) and arm in _PEERS
            row = {**row, "slot_sha256": slot_sha256[arm]}
        insert(conn, table, row)

    with monkeypatch.context() as scoped_patch:
        scoped_patch.setattr(same_cut, "_install_lanes", installed)
        scoped_patch.setattr(same_cut, "_fill_buy", read_committed_buy)
        scoped_patch.setattr(phase, "_insert", insert_declared_peer_slot)
        if prepare_assessment is not None:
            pass
        elif research_worker_workspace is not None:
            prepare_assessment = partial(_prepare_worker_assessment, workspace=research_worker_workspace)
        elif use_m1_evidence:
            prepare_assessment = partial(prepare_o10_buy_veto_assessed_source, prepare_source_item=None,
                                         read_assessment_context=read_native_buy_m1_assessment_context)
        else:
            prepare_assessment = partial(prepare_o10_buy_veto_assessed_source,
                                         prepare_source_item=read_native_buy_evidence_fixture)
        retained, observed_claim, assessment, peers = veto.prepare_peer_no_effect(
            admin, app, scoped_patch, prepare_assessment=prepare_assessment,
        )
    assert retained == obligation and observed_claim == claim
    assert tuple(peer.scope["arm_code"] for peer in peers) == _PEERS
    assert assessment.resolution["effective_charge_minor"] == Decimal(4)
    with admin.begin() as conn:
        batch = o11._complete_inputs(conn, obligation)
        for peer in peers:
            assert all(peer.scope[key] == obligation[key] for key in phase._UNIT_KEY)
            effect.commit_peer_no_effect(conn, peer.proposal)
            assert read_financial_rows(conn, peer.scope) == peer.before

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(reader, obligation["tenant_id"])
        assert population._read_batch_projection(reader, obligation) == batch
        assert dict(reader.execute(settlement._OBLIGATION, claim).mappings().one()) == obligation
        assert [(row["arm_code"], row["state"]) for row in reader.execute(o11._CHECKPOINTS, obligation).mappings()] == [
            ("Q0", "FILLED_SETTLEMENT_PENDING"), *[(arm, "NO_EFFECT_CLOSED") for arm in _PEERS],
        ]
        assert [
            (row["arm_code"], row["effect_kind"], row["economic_commit_ordinal"])
            for row in reader.execute(o11._EFFECTS, obligation).mappings()
        ] == [*_PRE_SETTLEMENT_EFFECTS, *_PEER_TERMINALS]
    return NativeBuyAssessedPeers(obligation, batch, assessment, peers)


def read_native_buy_assessed_cohort(admin: Engine, prepared: NativeBuyAssessedPeers) -> o11.O11BuyVetoFixture:
    """参数为隔离管理引擎及到期前已完成输入的同一群体。返回 O11 原生三臂终态，缺少同一 T1 结算时抛异常。"""
    obligation = prepared.obligation
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(conn, obligation["tenant_id"])
        assert population._read_batch_projection(conn, obligation) == prepared.batch
        unit = cas._read(conn, cas._UNIT, obligation)
        assert (unit["unit_state"], unit["row_version"], unit["eligibility_result"]) == ("ELIGIBLE", 1, "ELIGIBLE")
        checkpoints = tuple(dict(row) for row in conn.execute(o11._CHECKPOINTS, obligation).mappings())
        effects = tuple(dict(row) for row in conn.execute(o11._EFFECTS, obligation).mappings())
        assert [(row["arm_code"], row["state"]) for row in checkpoints] == [
            ("Q0", "SETTLED"), *[(arm, "NO_EFFECT_CLOSED") for arm in _PEERS],
        ]
        assert [(row["arm_code"], row["effect_kind"], row["economic_commit_ordinal"]) for row in effects] == [
            *_PRE_SETTLEMENT_EFFECTS, ("Q0", "SETTLEMENT", 4), *_PEER_TERMINALS,
        ]
        terminals = effects[2:]
        for checkpoint, terminal in zip(checkpoints, terminals, strict=True):
            assert all(checkpoint[key] == terminal[key] == obligation[key] for key in phase._UNIT_KEY)
            assert checkpoint["execution_window_id"] == terminal["execution_window_id"]
            last_effect = tuple(checkpoint[key] for key in (
                "last_effect_kind", "last_effect_ordinal", "last_effect_bundle_id",
                "last_effect_bundle_version", "last_effect_bundle_sha256",
            ))
            if checkpoint["arm_code"] == "Q0":
                assert last_effect == tuple(terminal[key] for key in (
                    "effect_kind", "effect_ordinal", "execution_effect_bundle_id",
                    "effect_bundle_version", "effect_bundle_sha256",
                ))
            else:
                # 原 Q48 零增量路径不承诺 last_effect。O11 依原窗口读唯一 ADMISSION。
                assert last_effect == (None, None, None, None, None)
                assert (terminal["effect_kind"], checkpoint["closed_at"]) == ("ADMISSION", terminal["created_at"])
        for peer in prepared.peers:
            assert read_financial_rows(conn, peer.scope) == peer.before
    return o11.O11BuyVetoFixture(unit, prepared.batch, checkpoints, terminals, obligation, prepared.peers)


def assert_m1_worker_peer_lineage(conn: Connection, prepared: NativeBuyAssessedPeers) -> None:
    """从最终只读快照沿原 Worker 结果复核两个 VETO、原 O28 和独立 Q0。"""
    unit, assessed = prepared.obligation, prepared.assessment
    assert conn.execute(_WORKER_COUNTS, unit).one() == (1, 1, 1, 1)
    assert dict(conn.execute(_RESULT, assessed.result).mappings().one()) == assessed.result
    source = dict(conn.execute(_WORKER_BINDING, unit).mappings().one())
    assert source == assessed.binding
    q0, *checkpoints = conn.execute(o11._CHECKPOINTS, unit).mappings()
    assert q0["arm_code"] == "Q0" and q0["state"] == "SETTLED"
    assert all(q0[name] is None for name in assessment._EVIDENCE)
    effects = conn.execute(o11._EFFECTS, unit).mappings().all()
    for peer, checkpoint in zip(prepared.peers, checkpoints, strict=True):
        arm = peer.scope["arm_code"]
        assert isinstance(arm, str) and arm in _PEERS and checkpoint["arm_code"] == arm
        arm_prefix = arm.lower()
        assert (checkpoint["state"], checkpoint["consumption_disposition"]) == ("NO_EFFECT_CLOSED", "USABLE")
        assert all(checkpoint[name] == source[name] for name in assessment._EVIDENCE)
        proposal = proposals._native_row(conn, proposals._PROPOSAL, proposals._PROPOSAL_SCOPE, peer.proposal)
        line = proposals._native_row(conn, proposals._LINE, proposals._PROPOSAL_SCOPE, peer.proposal)
        risk = proposals._native_row(conn, proposals._RISK, proposals._PROPOSAL_SCOPE, peer.proposal)
        retained = treatment._stored_treatment(conn, line)
        assert all(proposal[name] == line[name] == risk[name] == peer.proposal[name] for name in _PROPOSAL_KEY)
        assert all(retained[name] == line[name] == risk[name] for name in (
            "treatment_line_id", "treatment_line_version", "treatment_line_sha256",
        ))
        assert (line["line_ordinal"], line["line_sha256"]) == (risk["proposal_line_ordinal"], risk["proposal_line_sha256"])
        assert all(retained[name] == source[name] for name in assessment._EVIDENCE)
        assert (retained[f"{arm_prefix}_binding_id"], retained[f"{arm_prefix}_binding_sha256"]) == (
            source["binding_id"], source["binding_sha256"],
        )
        assert (retained["primary_invocation_id"], retained["primary_invocation_version"],
                retained["primary_intent_sha256"]) == tuple(source[name] for name in assessment._INVOCATION)
        assert (proposal["state"], line["treatment_reason"], retained["baseline_target_quantity"],
                line["proposed_target_quantity"], risk["accepted_delta_quantity"]) == ("SEALED", "VETO", 12, 10, 0)
        (terminal,) = (row for row in effects if row["arm_code"] == arm)
        assert (terminal["effect_kind"], terminal["expected_ledger_transaction_count"]) == ("ADMISSION", 0)
        assert all(terminal[name] == risk[name] for name in (*_PROPOSAL_KEY, *_VERDICT_KEY))
        admission = conn.execute(_ADMISSION, dict(terminal)).mappings().one()
        assert all(admission[name] == terminal[name] for name in (*_PROPOSAL_KEY, *_VERDICT_KEY))
        assert (admission["accepted_delta_quantity"], admission["ordered_quantity"], admission["side"],
                admission["expected_reservation_member_count"]) == (0, 0, None, 0)
        assert read_financial_rows(conn, peer.scope) == peer.before
