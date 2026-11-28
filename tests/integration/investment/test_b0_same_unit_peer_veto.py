"""在公开 Q0 BUY 的同一实际单元验证 A1/A2 评估和零增量父链。"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from json import loads
from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from dayu.contracts.agent_execution import RunOutcomeEnvelopeV1
from dayu.investment.domain.agent_assessment import AssessmentDecisionV1, parse_agent_assessment_v1
from dayu.investment.domain.baseline_allocation import (
    AllocationLine,
    AllocationTerms,
    CashBudget,
    EligibleAllocationInput,
    allocate_baseline_v1,
)
from dayu.investment.domain.execution_math import ExecutionPrice, FeeSchedule
from dayu.investment.storage._shadow_buy_digests import _verify_single_buy_digests
from tests.integration.investment import test_b0_buy_fill_review_same_cut as same_cut
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_assessment_lineage as assessment
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as funding
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_no_effect import read_financial_rows
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    seed_bound_research_invocation,
    seed_invocation_result,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_ARM_CODES = ("A1", "A2")
_CURRENCY = "USD"
_UNIT_FILTER = " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY)
_PORTFOLIO_FILTER = " AND ".join(f"{key}=:{key}" for key in genesis._IDENTITY)
_EXPERIMENT_FILTER = " AND ".join(f"{key}=:{key}" for key in phase._EXPERIMENT_KEY)
_OPENING_LOT = text(f"""
    SELECT * FROM dayu_platform.shadow_position_lots
    WHERE {_PORTFOLIO_FILTER} AND security_id=:security_id AND creation_origin='OPENING'
""")
_POLICY = text(f"""
    SELECT p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.policy_bytes,
           u.market_event_snapshot_sha256
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_policy_snapshots p
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE {" AND ".join(f"u.{key}=:{key}" for key in phase._UNIT_KEY)} AND p.state='SEALED'
""")


@dataclass(frozen=True, slots=True)
class RetainedPeerAssessment:
    """共享评估与费用沿同一原 Q12 和唯一 PRIMARY 存证。"""

    binding: Row
    result: Row
    resolution: Row
    raw: bytes


@dataclass(frozen=True, slots=True)
class RetainedPeerProposal:
    """保存已验证的单臂提案键、原生范围与经济前像。"""

    scope: Row
    proposal: Row
    before: dict[str, str]


def seed_retained_peer_reject(
    admin: Engine,
    app: Engine,
    unit: Row,
    scope: Row,
    *,
    build_outcome: Callable[[Row, Row, bytes], tuple[RunOutcomeEnvelopeV1, str]] = assessment._typed_outcome,
    prepare_source_item: Callable[[Connection, Row, Row], None] | None = assessment._seed_source_item,
    read_assessment_context: Callable[[Connection, Row], tuple[assessment.AssessmentExpectedContext, Row]] = (
        assessment._read_assessment_context
    ),
    prepare_sent_cost: Callable[[Connection, Row], Row] = billing.prepare_sent_cost_fixture,
    revise_sent_cost: Callable[[Connection, Row], Row] | None = None,
    require_materializing_batch: bool = False,
) -> RetainedPeerAssessment:
    """真实 Job/ARC/O01 提交同一单元 REJECT，保留同一调用的合成已发送费用。

    Args:
        admin: 已完成公开 BUY 的隔离管理引擎。
        app: B1/O01 和结算权限已并存的受限应用引擎。
        unit: 正式成交所属原 Q12 全键。
        scope: 原 Q0 组合全键。
        build_outcome: 生成此原生 O01 调用的合成回执和用量摘要。
        prepare_source_item: 准备旧夹具证据或只读核对已封存的同一来源。
        read_assessment_context: 沿实际 Q12 读取并核对评估来源的回调。
        prepare_sent_cost: 在评估事务中建立该调用的首份费用解析。
        revise_sent_cost: 首份解析提交后可选的独立费用后继。
        require_materializing_batch: 校验原批次仍在初始物化，保持真实 O11 夹具的输入相位。
    Returns:
        持久 Q39、Q31、Q52 和实际解析字节。
    Raises:
        AssertionError: 原生父行、评估或费用身份不一致。
        DBAPIError: 真数据库拒绝父键或权限。
    """
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, unit["tenant_id"])
        if require_materializing_batch:
            batch = conn.execute(text(f"""
                SELECT input_state,input_row_version,execution_state,execution_row_version,sealed_at
                FROM dayu_platform.quant_decision_batches
                WHERE {" AND ".join(f"{key}=:{key}" for key in phase._BATCH_KEY)}
            """), unit).one()
            assert batch == ("MATERIALIZING", 0, "OPEN", 0, None)
        else:
            phase._set_batch_phase(conn, unit, "FROZEN")
        portfolio = dict(conn.execute(genesis._READ_PORTFOLIO, scope).mappings().one())
        if prepare_source_item is not None:
            prepare_source_item(conn, portfolio, unit)
        context, _ = read_assessment_context(conn, unit)
        arms: Row = {}
        for arm in conn.execute(
            text(f"""
            SELECT arm_id,arm_code FROM dayu_platform.quant_experiment_arms
            WHERE {_EXPERIMENT_FILTER} AND arm_code IN ('A1','A2') ORDER BY arm_code
        """),
            unit,
        ).mappings():
            code = arm["arm_code"].lower()
            arms.update({f"{code}_arm_id": arm["arm_id"], f"{code}_arm_code": arm["arm_code"]})
        assert len(arms) == 4
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    # CAUTION 与 REJECT 共用已有的 THESIS、UNCERTAINTY 和风险引用形状。
    payload = loads(assessment._fixture_raw(context, AssessmentDecisionV1.CAUTION))
    payload["decision"] = AssessmentDecisionV1.REJECT.value
    raw = assessment._canonical(payload)
    envelope, usage = build_outcome(arc, invocation, raw)
    generic = commit_generic_fixture(app, arc, envelope=envelope)
    assert generic["host_outcome"] == "RESULT_COMMITTED" and generic["envelope_sha256"] == envelope.envelope_sha256
    with admin.begin() as conn:
        result = seed_invocation_result(conn, invocation, usage_observation_sha256=usage)
        assert assessment._durable_raw(conn, result) == raw
        context, item = read_assessment_context(conn, unit)
        parsed = parse_agent_assessment_v1(raw, context)
        assert parsed.normalized_bytes == raw and parsed.assessment.decision is AssessmentDecisionV1.REJECT
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        evidence = assessment._insert_evidence(conn, invocation, result, raw, parsed, now)
        model = assessment._insert_assessment(conn, evidence, item, parsed, now)
        binding = assessment._bind_both_arms(conn, evidence, model, arms, now)
        resolution = prepare_sent_cost(conn, unit)
        assert resolution["invocation_id"] == binding["invocation_id"] == invocation["invocation_id"]
    if revise_sent_cost is not None:
        with admin.begin() as conn:
            phase.snapshots._set_tenant(conn, unit["tenant_id"])
            resolution = revise_sent_cost(conn, unit)
            assert resolution["invocation_id"] == invocation["invocation_id"]
    return RetainedPeerAssessment(binding, result, resolution, raw)


def _peer_opening(conn: Connection, q0: Row, mark: int) -> tuple[Row, ...]:
    """按同一 Q12 为两臂补实际 Q14、Q17 及相同 Q74 开仓时点的原生分录，失配时拒绝。"""
    source = dict(conn.execute(_OPENING_LOT, q0).mappings().one())
    assert (source["quantity"], source["settled_quantity"], source["unit_cost_minor"]) == (10, 10, mark)
    peers = [
        dict(row)
        for row in conn.execute(
            text(f"""
        SELECT * FROM dayu_platform.shadow_portfolios
        WHERE {_EXPERIMENT_FILTER} AND arm_code IN ('A1','A2') ORDER BY arm_code
    """),
            q0,
        ).mappings()
    ]
    assert tuple(peer["arm_code"] for peer in peers) == _ARM_CODES
    for peer in peers:
        lot = {**source, **{key: peer[key] for key in genesis._IDENTITY}, "lot_id": uuid4()}
        lot.update(
            lot_creation_sha256=three._row_digest("PEER_OPENING_CREATION", lot),
            projection_sha256=three._row_digest("PEER_OPENING_PROJECTION", lot),
        )
        opening._insert_resource(conn, opening._LOT, lot)
        authority = dict(
            conn.execute(
                text(f"""
            SELECT * FROM dayu_platform.shadow_projection_receipts
            WHERE {_PORTFOLIO_FILTER} AND subject_kind='ECONOMIC_COMMIT' AND authority_commit_ordinal=1
        """),
                peer,
            )
            .mappings()
            .one()
        )
        funding._seed_opening_position(conn, authority, peer)
        peer.update({key: q0[key] for key in phase._UNIT_KEY})
        peer["execution_window_id"] = uuid4()
        phase._insert(
            conn,
            phase._SLOTS,
            {
                **{key: peer[key] for key in (*phase._UNIT_KEY, "arm_id", "arm_code", "execution_window_id")},
                "decision_slot_id": uuid4(),
                "slot_policy_sha256": assessment._digest("peer-slot-policy"),
                "slot_sha256": three._row_digest("PEER_SLOT", peer),
                "created_at": phase._STAMP,
            },
        )
    return tuple(peers)


def _peer_allocation(conn: Connection, scope: Row, target: int, mark: int) -> AllocationLine:
    """以真实单臂现金和开仓持仓执行原分配纯核，返回同基线目标的 BUY 结果。"""
    cash = dict(
        conn.execute(
            text(f"""
        SELECT cash_account_id,currency,balance_minor-reserved_minor AS available_minor
        FROM dayu_platform.shadow_cash_accounts WHERE {_PORTFOLIO_FILTER}
    """),
            scope,
        )
        .mappings()
        .one()
    )
    lot = dict(conn.execute(_OPENING_LOT, scope).mappings().one())
    account, security = treatment._id(cash, "cash_account_id"), treatment._id(lot, "security_id")
    current = treatment._integer(lot, "settled_quantity")
    assert cash["currency"] == lot["currency"] == _CURRENCY and lot["reserved_quantity"] == 0
    fees = FeeSchedule(_CURRENCY, ())
    terms = AllocationTerms(account, current, 1, ExecutionPrice(mark, _CURRENCY), fees, fees, 0)
    result = allocate_baseline_v1(
        (EligibleAllocationInput(0, security, current, target, terms),),
        (CashBudget(account, _CURRENCY, treatment._integer(cash, "available_minor")),),
    )
    (line,) = result.lines
    assert (line.input.current_quantity, line.target_quantity, line.delta_quantity, line.cash_ceiling_minor) == (
        10,
        12,
        2,
        274,
    )
    return line


def _write_baseline(conn: Connection, peer: Row, policy: Row, line: AllocationLine, mark: int, stamp: datetime) -> None:
    """按同一策略、真实单臂资源和规范分配结果写受控 Q22/Q23。"""
    batch = {key: peer[key] for key in (*genesis._IDENTITY, *phase._BATCH_KEY[4:])}
    row: Row = {
        **batch,
        "baseline_allocation_batch_id": uuid4(),
        "baseline_version": 1,
        **{key: policy[key] for key in treatment._POLICY},
        **physical._baseline_artifact(conn, peer["tenant_id"]),
        "expected_line_count": 1,
        "state": "SEALED",
        "row_version": 1,
        "created_at": stamp,
        "sealed_at": stamp,
    }
    row["input_fingerprint"] = three._row_digest("PEER_BASELINE_INPUT", row)
    row["baseline_sha256"] = three._row_digest("PEER_BASELINE", row)
    physical._insert(conn, treatment._Q22, row)
    eligibility = dict(
        conn.execute(
            text(f"""
        SELECT eligibility_result AS eligibility_disposition,{", ".join(treatment._ELIGIBILITY)}
        FROM dayu_platform.quant_experiment_units WHERE {_UNIT_FILTER}
    """),
            peer,
        )
        .mappings()
        .one()
    )
    member: Row = {
        **{key: peer[key] for key in treatment._PORTFOLIO},
        **{key: row[key] for key in treatment._BASELINE},
        **eligibility,
        "line_ordinal": 0,
        "current_quantity": line.input.current_quantity,
        "baseline_target_quantity": line.target_quantity,
        "delta_quantity": line.delta_quantity,
        "side": line.side.value,
        "risk_direction": "INCREASING",
        "lot_size": 1,
        "reference_price_minor": mark,
        "required_cash_minor": line.cash_ceiling_minor,
        "created_at": stamp,
    }
    member["line_sha256"] = three._row_digest("PEER_BASELINE_LINE", member)
    physical._insert(conn, treatment._Q23, member)


def _risk_input(conn: Connection, peer: Row, policy: Row) -> c0.FixtureRow:
    """从原生开仓经济头和资源、同单元市场及合成策略构造可独立重算的风险输入。"""
    policy_bytes = policy["policy_bytes"]
    assert isinstance(policy_bytes, bytes)
    return {
        "lot_size": 1,
        "portfolio_snapshot_sha256": three._row_digest(
            "PEER_RISK_PORTFOLIO",
            {
                **{key: peer[key] for key in (*genesis._IDENTITY, *genesis._HEAD)},
                **three._roots(conn, peer, 1),
            },
        ),
        "market_snapshot_sha256": policy["market_event_snapshot_sha256"],
        "risk_policy_sha256": three._digest("PEER_RISK_POLICY", policy_bytes),
    }


def _verify_peer(
    conn: Connection,
    peer: Row,
    proposal_key: Row,
    expected: c0.FixtureRow,
    policy: Row,
    allocation: AllocationLine,
    source: c0.FixtureRow,
    risk_input: c0.FixtureRow,
) -> c0.FixtureRow:
    """从独立 PostgreSQL 快照重算两臂的处理和已封存提案风险，失配时失败。"""
    baseline = treatment._baseline(conn, peer)
    assert all(baseline[key] == policy[key] for key in treatment._POLICY)
    calculated = treatment._calculate(conn, baseline, source, allocation=allocation)
    retained = treatment._stored_treatment(conn, expected)
    assert (calculated.treated_target_quantity, calculated.treatment_reason.value) == (10, "VETO")
    assert retained == expected
    proposal = c0._native_row(conn, c0._PROPOSAL, c0._PROPOSAL_SCOPE, proposal_key)
    line = c0._native_row(conn, c0._LINE, c0._PROPOSAL_SCOPE, proposal_key)
    risk = c0._native_row(conn, c0._RISK, c0._PROPOSAL_SCOPE, proposal_key)
    assert (proposal["arm_code"], proposal["state"], line["treatment_reason"], line["proposed_target_quantity"]) == (
        peer["arm_code"],
        "SEALED",
        "VETO",
        10,
    )
    assert (risk["verdict"], risk["accepted_target_quantity"], risk["accepted_delta_quantity"]) == ("ACCEPT", 10, 0)
    assert all(risk[key] == risk_input[key] for key in c0._RISK_INPUT)
    batch = c0._native_row(conn, c0._BATCH, c0._BASELINE_SCOPE, proposal)
    member = c0._native_row(conn, c0._MEMBER, c0._BASELINE_SCOPE, proposal)
    _verify_single_buy_digests(
        proposal=treatment._native_values(proposal),
        line=treatment._native_values(line),
        treatment=treatment._native_values(retained),
        risk=treatment._native_values(risk),
        baseline=treatment._native_values(batch),
        baseline_line=treatment._native_values(member),
    )
    return risk


def prepare_peer_no_effect(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch,
    *,
    prepare_assessment: Callable[[Engine, Engine, Row, Row], RetainedPeerAssessment] = seed_retained_peer_reject,
    research_installed: bool = False,
) -> tuple[Row, Row, RetainedPeerAssessment, tuple[RetainedPeerProposal, ...]]:
    """准备公开 BUY 的同一 Q12 和两条跨臂 C0 零增量来源。

    Args:
        admin: 隔离管理引擎。
        app: 同库的受限应用引擎。
        monkeypatch: 固定合成成交配置。
        prepare_assessment: 写入实际研究回执及成本的夹具。
        research_installed: 研究 CLI 已安装原研究与 Job 授权。
    Returns:
        原义务、实际领取键、研究回执及两臂提案。
    Raises:
        AssertionError: 合成父链或跨臂核验失配。
        DBAPIError: PostgreSQL 拒绝装配或业务调用。
    """
    same_cut._install_lanes(admin, research_installed=research_installed)
    q0, claim = same_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, q0)
    prepared = prepare_assessment(admin, app, q0, q0)
    execution: list[tuple[Row, Row, c0.FixtureRow, c0.FixtureRow, dict[str, str]]] = []
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, q0["tenant_id"])
        source = treatment._assessment(conn, prepared.binding)
        assert source["decision"] == "REJECT" and source["raw_result_sha256"] == sha256(prepared.raw).hexdigest()
        policy: Row = dict(conn.execute(_POLICY, q0).mappings().one())
        mark = same_cut._durable_mark(conn, claim)
        target = treatment._integer(treatment._baseline(conn, q0), "baseline_target_quantity")
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        for peer in _peer_opening(conn, q0, mark):
            before = read_financial_rows(conn, peer)
            allocation = _peer_allocation(conn, peer, target, mark)
            _write_baseline(conn, peer, policy, allocation, mark, stamp)
            baseline = treatment._baseline(conn, peer)
            calculation = treatment._calculate(conn, baseline, source, allocation=allocation)
            projected = treatment._project(baseline, source, calculation, stamp=stamp)
            sibling = "a2" if peer["arm_code"] == "A1" else "a1"
            own = "a1" if peer["arm_code"] == "A1" else "a2"
            with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
                treatment._insert(conn, {**projected, f"{own}_binding_id": source[f"{sibling}_arm_id"]})
            assert isinstance(rejected.value.orig, ForeignKeyViolation)
            assert rejected.value.orig.diag.constraint_name == f"fk_treatment_{own}_binding_core"
            treatment._insert(conn, projected)
            risk = _risk_input(conn, peer, policy)
            proposal_key = treatment._seal_proposal(conn, baseline, projected, risk_input=risk, stamp=stamp)
            execution.append((peer, proposal_key, projected, risk, before))
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert assessment._durable_raw(conn, prepared.result) == prepared.raw
        source = treatment._assessment(conn, prepared.binding)
        (primary,) = conn.execute(
            text(f"""
            SELECT invocation_id,invocation_version,intent_sha256 FROM dayu_platform.agent_research_invocations
            WHERE {_UNIT_FILTER} AND role='PRIMARY'
        """),
            q0,
        ).all()
        assert tuple(primary) == tuple(source[key] for key in assessment._INVOCATION)
        mark = same_cut._durable_mark(conn, claim)
        policy = dict(conn.execute(_POLICY, q0).mappings().one())
        verdicts = []
        for peer, proposal_key, expected, risk, before in execution:
            allocation = _peer_allocation(conn, peer, target, mark)
            verdicts.append(_verify_peer(conn, peer, proposal_key, expected, policy, allocation, source, risk))
            assert read_financial_rows(conn, peer) == before
        assert tuple(verdict["arm_code"] for verdict in verdicts) == _ARM_CODES
        assert verdicts[0]["portfolio_snapshot_sha256"] != verdicts[1]["portfolio_snapshot_sha256"]
    proposals = tuple(
        RetainedPeerProposal(peer, {**proposal, "proposal_sha256": verdict["proposal_sha256"]}, before)
        for (peer, proposal, _, _, before), verdict in zip(execution, verdicts, strict=True)
    )
    return q0, claim, prepared, proposals


def test_same_unit_reject_binds_both_peer_zero_delta_proposals(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证公开成交的两臂零增量证据及随后 Q0 原结算，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    q0, claim, _, peers = prepare_peer_no_effect(admin, app, monkeypatch)
    same_cut._settle_buy(admin, app, q0, claim)
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        for peer in peers:
            assert read_financial_rows(conn, peer.scope) == peer.before
