"""用隔离 PostgreSQL 的 Q39、Q22/Q23 和 Q09 驱动原三臂处理计算并核对 Q65。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from json import dumps, loads
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from dayu.investment.domain import treatment_reducer as treatment
from dayu.investment.domain.agent_assessment import AssessmentDecisionV1
from dayu.investment.domain.baseline_allocation import AllocationLine, AllocationTerms, CashBudget, EligibleAllocationInput, allocate_baseline_v1
from dayu.investment.domain.execution_math import ExecutionPrice, FeeSchedule, buy_cash_ceiling
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.native_proposal_constructor import (
    PopulationLineInputV1,
    construct_proposal_v1,
    construct_risk_content_v1,
    construct_treatment_content_v1,
)
from dayu.investment.storage._shadow_buy_digests import NativeValue, _verify_single_buy_digests, read_and_verify_single_buy_digests
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import o15_admission_history as admission
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_buy_population as population
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.admission_projection_recipe import install_admission_projection_recipe
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_Q22 = "baseline_allocation_batches"
_Q23 = "baseline_allocation_lines"
_Q65 = "treatment_lines"
_PORTFOLIO = (*genesis._IDENTITY, *phase._UNIT_KEY[4:])
_BASELINE = ("baseline_allocation_batch_id", "baseline_version", "baseline_sha256")
_POLICY = ("policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_ELIGIBILITY = (
    "ineligible_reason", "eligibility_policy_version", "eligibility_policy_sha256", "eligibility_input_sha256",
    "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256",
)
_EVIDENCE = (*research._EVIDENCE, "evidence_state", "consumption_disposition", "assessment_present", "assessment_state",
             "assessment_ref_sha256")
_PORTFOLIO_FILTER = " AND ".join(f"{key}=:{key}" for key in _PORTFOLIO)


@dataclass(frozen=True, slots=True)
class RetainedA2Fill:
    """保留已提交的 A2 FILL 及其研究、提案和接纳父键。"""

    chain: research.AssessmentChain
    portfolios: tuple[Row, ...]
    proposal: Row
    admission: admission.AdmissionHistory
    fill: Row
    obligation: Row
    before_settlement: Row


@dataclass(frozen=True, slots=True)
class RetainedA2Execution(RetainedA2Fill):
    """保留真实 O15 结算结果及提交前的 FILL 键。"""

    settled_result: str


def _id(row: Mapping[str, c0.FixtureValue], key: str) -> UUID:
    """读取原生 UUID 列，类型失配时抛断言。"""
    value = row[key]
    assert isinstance(value, UUID)
    return value


def _integer(row: Mapping[str, c0.FixtureValue], key: str) -> int:
    """读取原生整数或整数 numeric，类型或精度失配时抛断言。"""
    value = row[key]
    assert isinstance(value, (Decimal, int)) and not isinstance(value, bool) and value == int(value)
    return int(value)


def _str(row: Mapping[str, c0.FixtureValue], key: str) -> str:
    """读取原生文本列，类型失配时抛断言。"""
    value = row[key]
    assert isinstance(value, str)
    return value


def _open_with_o44(conn: Connection, portfolio: Row) -> tuple[Row, Row]:
    """对隔离组合用原 O44 创建创世及开仓头，返回已推进组合和开仓回执。"""
    planned = dict(conn.execute(runtime._PLAN, {**portfolio, **runtime._GENESIS.params()}).mappings().one())
    portfolio = {**portfolio, **{head: planned[field] for head, field in zip(genesis._HEAD, genesis._AUTHORITY, strict=True)}}
    conn.execute(runtime._SET_HEAD, portfolio)
    assert runtime._append(conn, portfolio, runtime._GENESIS) == planned
    return runtime._advance(conn, portfolio, runtime._OPENING)


def _seed_portfolio(conn: Connection, chain: research.AssessmentChain, arm: str) -> Row:
    """复制隔离创世夹具的形状，为同一证券写入该臂自己的组合、现金与持仓。"""
    assert arm in {"Q0", "A1", "A2"}
    window = chain.scope["execution_window_id"]
    if arm == "Q0":
        portfolio, opening_authority = chain.portfolio, chain.opening
    else:
        opening_lot: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_position_lots WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
        """), chain.portfolio).mappings().one())
        portfolio = {
            **chain.portfolio, "arm_id": chain.binding[f"{arm.lower()}_arm_id"], "arm_code": arm,
            "portfolio_id": uuid4(), "portfolio_sha256": research._digest(f"portfolio:{arm}"),
            "head_economic_commit_ordinal": 0, "row_version": 0,
        }
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        opening._insert_resource(conn, opening._LOT, {
            **opening_lot, **{name: portfolio[name] for name in genesis._IDENTITY}, "lot_id": uuid4(),
        })
        window = uuid4()
        phase._insert(conn, phase._SLOTS, {
            **{name: chain.scope[name] for name in phase._UNIT_KEY},
            **{name: portfolio[name] for name in ("arm_id", "arm_code")},
            "decision_slot_id": uuid4(), "execution_window_id": window,
            "slot_policy_sha256": research._digest(f"slot-policy:{arm}"),
            "slot_sha256": research._digest(f"slot:{arm}"), "created_at": phase._STAMP,
        })
        portfolio, opening_authority = _open_with_o44(conn, portfolio)
    cash = admission.seed_cash(conn, portfolio)
    seed_opening_cash_ledger(conn, opening_authority, cash)
    return {**chain.scope, **portfolio, "execution_window_id": window}


def _allocation(conn: Connection, row: c0.FixtureRow) -> AllocationLine:
    """从该臂实际 Q16/Q17 余额和合成价格/整手策略重算原分配结果。"""
    resources: c0.FixtureRow = dict(conn.execute(text("""
        SELECT c.cash_account_id, c.currency, c.balance_minor-c.reserved_minor AS available_minor,
               l.settled_quantity, l.settled_quantity-l.reserved_quantity AS sellable_quantity
        FROM dayu_platform.shadow_cash_accounts c JOIN dayu_platform.shadow_position_lots l
        USING (tenant_id, experiment_id, experiment_version, experiment_config_sha256, arm_id, arm_code,
               portfolio_id, portfolio_version, portfolio_sha256)
        WHERE c.tenant_id=:tenant_id AND c.portfolio_id=:portfolio_id AND l.security_id=:security_id
    """), row).mappings().one())
    account, currency = _id(resources, "cash_account_id"), _str(resources, "currency")
    fees = FeeSchedule(currency, ())
    terms = AllocationTerms(account, _integer(resources, "sellable_quantity"), _integer(row, "lot_size"),
                            ExecutionPrice(_integer(row, "reference_price_minor"), currency), fees, fees, 0)
    request = EligibleAllocationInput(0, _id(row, "security_id"), _integer(resources, "settled_quantity"), 30, terms)
    result = allocate_baseline_v1((request,), (CashBudget(account, currency, _integer(resources, "available_minor")),))
    assert len(result.lines) == 1
    return result.lines[0]


def _seed_baseline(conn: Connection, chain: research.AssessmentChain, keys: Row) -> None:
    """按原分配结果持久化受控 Q22/Q23，所有外键由 PostgreSQL 检查。"""
    baseline: Row = {
        "baseline_allocation_batch_id": uuid4(), "baseline_version": 1,
        "baseline_sha256": research._digest(f"baseline:{keys['arm_code']}"),
    }
    batch_scope = {name: keys[name] for name in (*genesis._IDENTITY, *phase._BATCH_KEY[4:])}
    physical._insert(conn, _Q22, {
        **batch_scope, **baseline, **chain.policy, **physical._baseline_artifact(conn, keys["tenant_id"]),
        "expected_line_count": 1, "input_fingerprint": research._digest(f"baseline-input:{keys['arm_code']}"),
        "state": "SEALED", "row_version": 1, "created_at": phase._STAMP, "sealed_at": phase._STAMP,
    })
    eligibility: Row = dict(conn.execute(text(f"""
        SELECT eligibility_result AS eligibility_disposition, {', '.join(_ELIGIBILITY)}
        FROM dayu_platform.quant_experiment_units WHERE tenant_id=:tenant_id AND unit_id=:unit_id
    """), keys).mappings().one())
    price: Row = {"lot_size": 1, "reference_price_minor": 20}
    allocation = _allocation(conn, {**keys, **price})
    assert (allocation.input.current_quantity, allocation.target_quantity, allocation.cash_ceiling_minor) == (10, 30, 400)
    physical._insert(conn, _Q23, {
        **{key: keys[key] for key in _PORTFOLIO}, **baseline, **eligibility, **price,
        "line_ordinal": 0, "line_sha256": research._digest(f"baseline-line:{keys['arm_code']}"),
        "current_quantity": allocation.input.current_quantity, "baseline_target_quantity": allocation.target_quantity,
        "delta_quantity": allocation.delta_quantity, "side": allocation.side.value, "risk_direction": "INCREASING",
        "required_cash_minor": allocation.cash_ceiling_minor, "created_at": phase._STAMP,
    })


def _baseline(conn: Connection, keys: Mapping[str, c0.FixtureValue]) -> c0.FixtureRow:
    """通过所有 Q22/Q23 与 Q09 父键读取精确封存的基线及策略。"""
    batch = (*genesis._IDENTITY, *phase._BATCH_KEY[4:], *_BASELINE)
    return dict(conn.execute(text(f"""
        SELECT l.*, {', '.join(f'b.{key}' for key in _POLICY)}, p.caution_cap_ppm, p.lot_rounding
        FROM (SELECT * FROM dayu_platform.{_Q23} WHERE {_PORTFOLIO_FILTER}) l
        JOIN dayu_platform.{_Q22} b USING ({', '.join(batch)})
        JOIN dayu_platform.quant_policy_snapshots p ON
            (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256)
            =(b.tenant_id, b.policy_snapshot_id, b.policy_snapshot_version, b.policy_snapshot_sha256)
        WHERE b.state='SEALED' AND p.state='SEALED' AND b.expected_line_count=1
    """), keys).mappings().one())


def _assessment(conn: Connection, keys: Row) -> c0.FixtureRow:
    """通过原合成 Q39 的完整父键从 Q34 和 Q37 读取封存评估。"""
    return dict(conn.execute(text(f"""
        SELECT b.*, e.raw_result_sha256, a.decision FROM dayu_platform.{research._Q39} b
        JOIN dayu_platform.{research._Q34} e USING (
            {', '.join((*research._SCOPE, *research._EVIDENCE, 'evidence_state', 'consumption_disposition'))}
        )
        JOIN dayu_platform.{research._Q37} a USING ({', '.join((*research._SCOPE, *research._EVIDENCE, *research._ASSESSMENT))})
        WHERE b.tenant_id=:tenant_id AND b.binding_id=:binding_id AND b.binding_sha256=:binding_sha256
          AND b.assessment_state=a.state AND a.state='SEALED'
    """), keys).mappings().one())


def _calculate(
    conn: Connection, baseline: c0.FixtureRow, source: c0.FixtureRow, *, allocation: AllocationLine | None = None,
) -> treatment.UnverifiedTreatmentCalculationV1:
    """将持久父行映射到原纯计算器的封闭输入，并重新核对原分配结果。"""
    experiment = treatment.ExperimentIdentityV1(
        _id(baseline, "experiment_id"), _integer(baseline, "experiment_version"), _str(baseline, "experiment_config_sha256"))
    batch = treatment.DecisionBatchIdentityV1(
        _id(baseline, "decision_batch_id"), _integer(baseline, "decision_batch_version"), _str(baseline, "decision_batch_sha256"))
    unit = treatment.UnitIdentityV1(_id(baseline, "unit_id"), _integer(baseline, "unit_version"), _str(baseline, "unit_sha256"),
                                   _id(baseline, "candidate_id"), _id(baseline, "security_id"))
    arm = treatment.ArmIdentityV1(_id(baseline, "arm_id"), treatment.TreatmentArmCodeV1(_str(baseline, "arm_code")))
    policy_id = treatment.PolicySnapshotIdentityV1(_id(baseline, _POLICY[0]), _integer(baseline, _POLICY[1]), _str(baseline, _POLICY[2]))
    identity = treatment.TreatmentBaselineIdentityV1(
        _id(baseline, "tenant_id"), experiment, batch, unit, arm,
        treatment.PortfolioIdentityV1(_id(baseline, "portfolio_id"), _integer(baseline, "portfolio_version"), _str(baseline, "portfolio_sha256")),
        treatment.BaselineAllocationIdentityV1(_id(baseline, _BASELINE[0]), _integer(baseline, _BASELINE[1]), _str(baseline, _BASELINE[2])),
        policy_id, treatment.BaselineLineIdentityV1(_integer(baseline, "line_ordinal"), _str(baseline, "line_sha256")),
    )
    assert baseline["ineligible_reason"] is None
    eligibility = treatment.TreatmentEligibilityV1(
        treatment.EligibilityResultV1(_str(baseline, "eligibility_disposition")), None,
        _integer(baseline, "eligibility_policy_version"), _str(baseline, "eligibility_policy_sha256"),
        _str(baseline, "eligibility_input_sha256"), _id(baseline, "eligibility_receipt_id"),
        _integer(baseline, "eligibility_receipt_version"), _str(baseline, "eligibility_receipt_sha256"),
    )
    policy = treatment.TreatmentPolicyV1(policy_id, _integer(baseline, "caution_cap_ppm"),
                                        treatment.TreatmentRoundingV1(_str(baseline, "lot_rounding")))
    evidence = None
    if arm.arm_code is not treatment.TreatmentArmCodeV1.Q0:
        assert all(source[key] == baseline[key] for key in phase._UNIT_KEY)
        assert source["assessment_present"] is True and source["failure_code"] is None
        evidence = treatment.TreatmentEvidenceV1(
            treatment.EvidenceScopeV1(_id(source, "tenant_id"), experiment, batch, unit),
            treatment.EvidenceBundleIdentityV1(_id(source, research._BUNDLE[0]), _integer(source, research._BUNDLE[1]), _str(source, research._BUNDLE[2])),
            treatment.UnitPrimaryTreatmentBindingV1(
                treatment.ArmIdentityV1(_id(source, "a1_arm_id"), treatment.TreatmentArmCodeV1.A1),
                treatment.ArmIdentityV1(_id(source, "a2_arm_id"), treatment.TreatmentArmCodeV1.A2),
                _id(source, "binding_id"), _str(source, "binding_sha256"),
            ),
            treatment.InvocationIdentityV1(_id(source, research._INVOCATION[0]), _integer(source, research._INVOCATION[1]), _str(source, research._INVOCATION[2])),
            treatment.AssessmentExecutionIdentityV1(_id(source, research._EVIDENCE[0]), _integer(source, research._EVIDENCE[1]), _str(source, research._EVIDENCE[2])),
            treatment.EvidenceStateV1(_str(source, "evidence_state")), treatment.ConsumptionDispositionV1(_str(source, "consumption_disposition")),
            None, True, _str(source, "assessment_ref_sha256"),
            treatment.AssessmentIdentityV1(
                _id(source, research._ASSESSMENT[0]), _integer(source, research._ASSESSMENT[1]), _str(source, research._ASSESSMENT[2]),
                treatment.AssessmentStateV1(_str(source, "assessment_state")), treatment.AssessmentDecisionV1(_str(source, "decision")),
            ),
        )
    line = _allocation(conn, baseline) if allocation is None else allocation
    assert (line.input.current_quantity, line.target_quantity, line.cash_ceiling_minor, line.delta_quantity, line.side.value) == (
        baseline["current_quantity"], baseline["baseline_target_quantity"], baseline["required_cash_minor"],
        baseline["delta_quantity"], baseline["side"],
    )
    return treatment.reduce_treatment_line_v1(identity, line, eligibility, policy, evidence)


def _project(
    baseline: c0.FixtureRow, source: c0.FixtureRow, result: treatment.UnverifiedTreatmentCalculationV1,
    *, stamp: datetime = phase._STAMP,
) -> c0.FixtureRow:
    """生成受控 Q65 全列及已采用 C0 算法的内容摘要。"""
    row: c0.FixtureRow = {
        **{key: baseline[key] for key in (*_PORTFOLIO, *_BASELINE, "eligibility_disposition", *_ELIGIBILITY)},
        "baseline_line_ordinal": baseline["line_ordinal"], "baseline_line_sha256": baseline["line_sha256"],
        "treatment_line_id": uuid4(), "treatment_line_version": 1,
        "current_quantity": result.current_quantity, "baseline_target_quantity": result.baseline_target_quantity,
        "treated_target_quantity": result.treated_target_quantity, "treatment_reason": result.treatment_reason.value,
        "fallback_marker": result.fallback_marker, "closed_reason": None, "created_at": stamp,
    }
    row.update({key: None for key in (*_EVIDENCE, "primary_invocation_id", "primary_invocation_version", "primary_intent_sha256",
                                      "a1_binding_id", "a1_binding_sha256", "a2_binding_id", "a2_binding_sha256")})
    if result.evidence is not None:
        arm = result.identity.arm.arm_code.value.lower()
        row.update({key: source[key] for key in _EVIDENCE})
        row.update(primary_invocation_id=source["invocation_id"], primary_invocation_version=source["invocation_version"],
                   primary_intent_sha256=source["intent_sha256"])
        row[f"{arm}_binding_id"] = source["binding_id"]
        row[f"{arm}_binding_sha256"] = source["binding_sha256"]
    row["treatment_line_sha256"] = construct_treatment_content_v1(c0._record(row, "created_at")).sha256
    return row


def _insert(conn: Connection, row: c0.FixtureRow) -> None:
    """通过原生 P1 目录约束插入一条受控 Q65。"""
    conn.execute(text(f"""
        INSERT INTO dayu_platform.{_Q65} ({', '.join(row)}) VALUES ({', '.join(f':{key}' for key in row)})
    """), row)


def _seal_proposal(
    conn: Connection, baseline: c0.FixtureRow, retained: c0.FixtureRow,
    *, risk_input: c0.FixtureRow | None = None, stamp: datetime = phase._STAMP,
) -> Row:
    """由实际 Q65/Q23 构造 C0 摘要并写入受控 Q40/Q41/Q42，父键不符时拒绝。"""
    proposal_key: Row = {"tenant_id": _id(retained, "tenant_id"), "proposal_id": uuid4(), "proposal_version": 1}
    scope = {name: retained[name] for name in (*genesis._IDENTITY, *phase._BATCH_KEY[4:], *_BASELINE)}
    seed = {
        **scope, **proposal_key, "proposal_policy_sha256": research._digest("fixture-proposal-policy"),
        "reducer_version": 1, **dict.fromkeys(c0._COUNTS, 0),
    }
    anchor = {**{key: value for key, value in seed.items() if key not in (*c0._COUNTS, "proposal_id", "proposal_version")},
              **{key: baseline[key] for key in _POLICY}}
    parent = {
        **scope, **proposal_key, **{key: retained[key] for key in phase._UNIT_KEY[7:]},
        **{key: retained[key] for key in ("baseline_line_ordinal", "baseline_line_sha256", "treatment_line_id",
                                        "treatment_line_version", "treatment_line_sha256", "current_quantity")},
    }
    line = {
        **parent, "baseline_target_quantity": retained["baseline_target_quantity"], "line_ordinal": 0,
        "proposed_target_quantity": retained["treated_target_quantity"], "line_disposition": "ACTIONABLE",
        "treatment_reason": retained["treatment_reason"], "fallback_marker": None, "closed_reason": None,
    }
    expected = {**{key: baseline[key] for key in c0._EXPECTED_KEYS},
                "baseline_line_ordinal": baseline["line_ordinal"], "baseline_line_sha256": baseline["line_sha256"]}
    if risk_input is None:
        risk_input = {"lot_size": baseline["lot_size"], "portfolio_snapshot_sha256": research._digest("portfolio-snapshot"),
                      "market_snapshot_sha256": research._digest("market-snapshot"), "risk_policy_sha256": research._digest("risk-policy")}
    calculated = construct_proposal_v1(c0._record(anchor), c0._record(seed), (c0._record(expected),), (
        PopulationLineInputV1(c0._record(retained, "created_at", "treatment_line_sha256"), c0._record(line), c0._record(risk_input)),
    ))
    assert calculated.ordered_treatments[0].sha256 == retained["treatment_line_sha256"]
    proposal_sha = calculated.proposal.sha256
    line_sha = calculated.ordered_lines[0].sha256
    c0._insert(conn, c0._PROPOSAL, {
        **seed, "proposal_sha256": proposal_sha, "expected_line_count": 1, "state": "SEALED", "row_version": 1,
        "created_at": stamp, "sealed_at": stamp,
        **dict(zip(c0._ROOTS, (calculated.input_fingerprint.sha256, calculated.manifests.units.sha256,
                              calculated.manifests.securities.sha256, calculated.manifests.baseline_treatment.sha256,
                              calculated.manifests.lines.sha256), strict=True)),
    })
    with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
        c0._insert(conn, c0._LINE, {**line, "proposal_sha256": proposal_sha, "line_sha256": line_sha,
                                  "treatment_line_sha256": research._digest("wrong-treatment"), "created_at": stamp})
    assert isinstance(rejected.value.orig, ForeignKeyViolation)
    assert rejected.value.orig.diag.constraint_name == "fk_proposal_line_treatment"
    c0._insert(conn, c0._LINE, {**line, "proposal_sha256": proposal_sha, "line_sha256": line_sha, "created_at": stamp})
    target, current = _integer(retained, "treated_target_quantity"), _integer(retained, "current_quantity")
    risk = {
        **parent, **risk_input, "proposal_sha256": proposal_sha, "proposal_line_ordinal": 0, "proposal_line_sha256": line_sha,
        "risk_verdict_id": uuid4(), "verdict": "ACCEPT", "accepted_target_quantity": target,
        "accepted_delta_quantity": target - current, "reason_code": "ACCEPTED",
    }
    verdict = construct_risk_content_v1(c0._record(risk), proposal=calculated)
    c0._insert(conn, c0._RISK, {**risk, "verdict_sha256": verdict.sha256, "created_at": stamp})
    return proposal_key


def _stored_treatment(conn: Connection, row: c0.FixtureRow) -> c0.FixtureRow:
    """用主键从当前 PostgreSQL 快照读出完整原生 Q65。"""
    return dict(conn.execute(text(f"""
        SELECT * FROM dayu_platform.{_Q65} WHERE tenant_id=:tenant_id AND treatment_line_id=:treatment_line_id
    """), row).mappings().one())


def _native_values(row: c0.FixtureRow) -> dict[str, NativeValue]:
    """从原生行投影参与 C0 核对的有类型列。"""
    values: dict[str, NativeValue] = {}
    for key, value in row.items():
        if key in {"created_at", "sealed_at"}:
            continue
        assert value is None or isinstance(value, (str, int, Decimal, UUID))
        values[key] = value
    return values


def _assert_proposal(conn: Connection, key: Row, retained: c0.FixtureRow) -> None:
    """从独立快照读回原生提案、行、风险和基线，调用现有 BUY 摘要校验器复验。"""
    proposal = c0._native_row(conn, c0._PROPOSAL, c0._PROPOSAL_SCOPE, key)
    line = c0._native_row(conn, c0._LINE, c0._PROPOSAL_SCOPE, key)
    risk = c0._native_row(conn, c0._RISK, c0._PROPOSAL_SCOPE, key)
    batch = c0._native_row(conn, c0._BATCH, c0._BASELINE_SCOPE, proposal)
    member = c0._native_row(conn, c0._MEMBER, c0._BASELINE_SCOPE, proposal)
    assert line["treatment_line_id"] == retained["treatment_line_id"]
    assert (line["proposed_target_quantity"], risk["accepted_target_quantity"], risk["accepted_delta_quantity"]) == (12, 12, 2)
    _verify_single_buy_digests(
        proposal=_native_values(proposal), line=_native_values(line), treatment=_native_values(retained),
        risk=_native_values(risk), baseline=_native_values(batch), baseline_line=_native_values(member),
    )


def _install_execution_fixtures(conn: Connection) -> None:
    """安装已冻结的 O44 后继、ADMISSION 投影及私有 C0 读取器。"""
    successor = planner._pinned(planner._SUCCESSOR, planner._SUCCESSOR_SHA).decode()
    conn.exec_driver_sql(successor.replace("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION "),
                         execution_options=archive._NO_PARAMETERS)
    install_admission_projection_recipe(conn)
    population._install(conn)
    conn.exec_driver_sql(f"""
        GRANT SELECT, UPDATE ON dayu_platform.shadow_portfolios TO {v6._OWNER};
        GRANT SELECT, INSERT ON dayu_platform.shadow_projection_receipts,
            dayu_platform.shadow_ledger_transactions, dayu_platform.shadow_ledger_postings TO {v6._OWNER};
        GRANT UPDATE (projection_receipt_sha256) ON dayu_platform.shadow_projection_receipts TO {v6._OWNER};
        GRANT SELECT, INSERT ON dayu_platform.execution_effect_bundles, dayu_platform.settlement_knowledge_commits,
            dayu_platform.shadow_settlement_obligation_events TO {v6._OWNER};
        GRANT UPDATE (event_sha256) ON dayu_platform.shadow_settlement_obligation_events TO {v6._OWNER};
        GRANT SELECT, UPDATE ON dayu_platform.shadow_settlement_obligations,
            dayu_platform.unit_arm_continuation_checkpoints, dayu_platform.settlement_knowledge_heads TO {v6._OWNER};
        GRANT SELECT, UPDATE (row_version) ON dayu_platform.shadow_reservations,
            dayu_platform.shadow_cash_accounts, dayu_platform.shadow_position_lots,
            dayu_platform.shadow_orders TO {v6._OWNER};
        GRANT UPDATE ON dayu_platform.shadow_position_lots TO {v6._OWNER};
        GRANT SELECT ON dayu_platform.shadow_admission_receipts,
            dayu_platform.shadow_admission_reservation_memberships, dayu_platform.shadow_orders,
            dayu_platform.shadow_order_events, dayu_platform.shadow_fills, dayu_platform.shadow_fee_accruals,
            dayu_platform.quant_artifacts, dayu_platform.quant_policy_snapshots, dayu_platform.risk_verdicts,
            dayu_platform.baseline_allocation_batches, dayu_platform.baseline_allocation_lines,
            dayu_platform.quant_experiment_units TO {v6._OWNER};
    """)


def _issue_retained_proposal(admin: Engine, app: Engine, proposal: Row) -> Row:
    """从实际 A2 Q40 签发并领取请求，确认缺失 producer 时原入口无经济写入。"""
    params, _ = v6._seed_request(admin, retained_proposal=proposal)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._LOOKUP, params).one_or_none() is None
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._LOOKUP, params).scalar_one() == params["request"]
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    tenant = params["tenant"]
    assert isinstance(tenant, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-retained-a2-worker").to_scope()
    claim = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True).claim(scope, "synthetic-retained-a2-worker")
    assert claim is not None and claim.job_id == params["job"] and claim.descriptor == v6._DESCRIPTOR
    execution = {**params, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token}
    before = v6._snapshot(admin)
    v6._assert_rejected(app, v6._EXECUTE, execution, "55000", "SHADOW_PRODUCER_UNAVAILABLE")
    assert v6._snapshot(admin) == before
    return params


def _admit_with_original_ledger(admin: Engine, params: Row) -> admission.AdmissionHistory:
    """从已签发请求解析 A2 全键，夹具构造 ADMISSION 父行并调用唯一原 O14 账本。"""
    tenant, request = params["tenant"], params["request"]
    assert isinstance(tenant, UUID) and isinstance(request, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        native = read_and_verify_single_buy_digests(conn, tenant, request)
        conn.exec_driver_sql("RESET ROLE")
        risk: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.risk_verdicts WHERE tenant_id=:tenant AND proposal_id=:proposal
              AND proposal_version=:proposal_version AND proposal_sha256=:proposal_sha
        """), params).mappings().one())
        assert loads(native.risk)["verdict_sha256"] == risk["verdict_sha256"]
        portfolio: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
        """), risk).mappings().one())
        cash: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_cash_accounts WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
        """), risk).mappings().one())
        lot: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_position_lots WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
              AND security_id=:security_id
        """), risk).mappings().one())
        baseline = _baseline(conn, risk)
        slot = conn.execute(text(f"""
            SELECT execution_window_id FROM dayu_platform.quant_decision_slots
            WHERE {' AND '.join(f'{name}=:{name}' for name in (*phase._UNIT_KEY, 'arm_id', 'arm_code'))}
        """), risk).scalar_one()
        assert isinstance(slot, UUID)
        accepted = _integer(risk, "accepted_delta_quantity")
        price = ExecutionPrice(_integer(baseline, "reference_price_minor"), _str(cash, "currency"))
        cash_required = buy_cash_ceiling(FeeSchedule(price.currency, ()), accepted, price, 0)
        assert (risk["arm_code"], accepted, cash_required) == ("A2", 2, 40)
        sizing: Row = {key: _integer(risk, key) for key in (
            "current_quantity", "accepted_target_quantity", "accepted_delta_quantity", "lot_size",
        )}
        sizing.update(side="BUY", ordered_quantity=accepted)
        operation = runtime._Operation("ADMISSION", 2)
        authority = runtime._append(conn, portfolio, operation)
        history = admission.seed_admission_history(
            conn, portfolio, {**risk, "execution_window_id": slot}, authority, lot,
            operation=operation, cash=cash, cash_required=cash_required, sizing=sizing, ledger_as_owner=True,
        )
        assert genesis._cas_head(conn, portfolio, authority) is not None
    return history


def _assert_retained_ledger(admin: Engine, app: Engine, history: admission.AdmissionHistory) -> None:
    """独立事务核对账本借贷、原业务计划和同一账本写入的零新增重放。"""
    admin.dispose()
    ledger = history.ledger_transaction
    replay = {"tx": dumps(ledger, default=str), "posts": dumps(history.ledger_postings, default=str)}
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        phase.snapshots._set_tenant(conn, ledger["tenant_id"])
        conn.execute(admission._POST_LEDGER, replay)
    assert isinstance(denied.value.orig, InsufficientPrivilege)
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(conn, ledger["tenant_id"])
        before = tuple(conn.execute(text("""
            SELECT t.transaction_kind, t.transaction_amount_minor, p.posting_ordinal, p.account_kind, p.debit, p.credit,
                   p.posting_sha256, t.transaction_fingerprint
            FROM dayu_platform.shadow_ledger_transactions t JOIN dayu_platform.shadow_ledger_postings p
                USING (tenant_id, ledger_transaction_id, transaction_version, transaction_fingerprint)
            WHERE t.tenant_id=:tenant_id AND t.ledger_transaction_id=:ledger_transaction_id ORDER BY p.posting_ordinal
        """), ledger).tuples())
        assert [(kind, amount, ordinal, account, debit, credit) for kind, amount, ordinal, account, debit, credit, _, _ in before] == [
            ("RESERVE", 40, 0, "CASH_RESERVED", 40, 0), ("RESERVE", 40, 1, "CASH_AVAILABLE", 0, 40),
        ]
        assert tuple(row[6] for row in before) == tuple(post["posting_sha256"] for post in history.ledger_postings)
        assert all(row[7] == ledger["transaction_fingerprint"] for row in before)
        plan = conn.execute(text("""
            SELECT dayu_platform._ledger_effect_plan_v2(:tenant_id, :execution_effect_bundle_id, :effect_bundle_version)
        """), history.effect).scalar_one()
        assert [(row["role"], row["amount"]) for row in plan] == [("RESERVE_CASH", "40")]
        assert conn.execute(text("""
            SELECT balance_minor, reserved_minor FROM dayu_platform.shadow_cash_accounts
            WHERE tenant_id=:tenant_id AND cash_account_id=:cash_account_id
        """), history.cash).one() == (1000, 40)
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, ledger["tenant_id"])
        before_replay = conn.execute(text("""
            SELECT count(*) FROM dayu_platform.shadow_ledger_postings
            WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
        """), ledger).scalar_one()
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(admission._POST_LEDGER, replay).scalar_one() == 1
        conn.exec_driver_sql("RESET ROLE")
        assert conn.execute(text("""
            SELECT count(*) FROM dayu_platform.shadow_ledger_postings
            WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
        """), ledger).scalar_one() == before_replay


def seed_retained_a2_fill(
    admin: Engine, app: Engine, *,
    stage_t1_parent: Callable[[Connection, Row, Row, tuple[Row, ...]], None] | None = None,
    pending_owner: o15.PendingT1OwnerFixture | None = None, research_installed: bool = False,
) -> RetainedA2Fill:
    """运行留存 A2 研究、提案与原 FILL 账本，返回已提交的原生键。"""
    with admin.begin() as conn:
        _install_execution_fixtures(conn)
    chain = research.seed_assessment_chain(
        admin, app, AssessmentDecisionV1.CAUTION, open_portfolio=_open_with_o44, research_installed=research_installed,
    )
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, chain.scope["tenant_id"])
        portfolios = tuple(_seed_portfolio(conn, chain, arm) for arm in ("Q0", "A1", "A2"))
        for keys in portfolios:
            _seed_baseline(conn, chain, keys)
    admin.dispose()
    with admin.begin() as conn:
        source = _assessment(conn, chain.binding)
        assert source["decision"] == "CAUTION"
        rows = tuple(_project(baseline, source, _calculate(conn, baseline, source))
                     for baseline in (_baseline(conn, keys) for keys in portfolios))
        assert [(r["treated_target_quantity"], r["treatment_reason"]) for r in rows] == [
            (30, "BASELINE"), (30, "BASELINE"), (12, "CAP"),
        ]
        for row in rows:
            arm = _str(row, "arm_code").lower()
            if arm != "q0":
                for column, constraint in (
                    (f"{arm}_binding_sha256", f"fk_treatment_{arm}_binding_core"),
                    ("baseline_line_sha256", "fk_treatment_baseline_line"),
                ):
                    with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
                        _insert(conn, {**row, column: research._digest(f"wrong:{column}")})
                    assert isinstance(rejected.value.orig, ForeignKeyViolation)
                    assert rejected.value.orig.diag.constraint_name == constraint
            else:
                with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
                    _insert(conn, {**row, "assessment_execution_evidence_id": source["assessment_execution_evidence_id"]})
                assert isinstance(rejected.value.orig, CheckViolation)
                assert rejected.value.orig.diag.constraint_name == "ck_treatment_binding_source_shape"
            _insert(conn, row)
    admin.dispose()
    with admin.begin() as conn:
        retained_a2 = _stored_treatment(conn, rows[2])
        proposal = _seal_proposal(conn, _baseline(conn, retained_a2), retained_a2)
    admin.dispose()
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        source = _assessment(observer, chain.binding)
        assert research._durable_raw(observer, chain.result) == chain.raw
        for expected in rows:
            stored = _stored_treatment(observer, expected)
            assert stored == expected
            assert construct_treatment_content_v1(c0._record(stored, "created_at", "treatment_line_sha256")).sha256 == stored["treatment_line_sha256"]
            calculation = _calculate(observer, _baseline(observer, expected), source)
            assert calculation.treated_target_quantity == stored["treated_target_quantity"]
            assert calculation.treatment_reason.value == stored["treatment_reason"]
        _assert_proposal(observer, proposal, _stored_treatment(observer, rows[2]))
    history, fill, obligation, before_settlement = _fill_retained_proposal(
        admin, app, proposal, stage_t1_parent=stage_t1_parent, pending_owner=pending_owner,
    )
    return RetainedA2Fill(chain, portfolios, proposal, history, fill, obligation, before_settlement)


def _fill_retained_proposal(
    admin: Engine, app: Engine, proposal: Row, *,
    stage_t1_parent: Callable[[Connection, Row, Row, tuple[Row, ...]], None] | None = None,
    pending_owner: o15.PendingT1OwnerFixture | None = None,
) -> tuple[admission.AdmissionHistory, Row, Row, Row]:
    """用原账本写入器发行并成交一份已封存的 A2 提案。

    Args:
        admin: admin 引擎，用于安装与检查原对象。
        app: app 引擎，用于执行受限调用。
        proposal: 已封存的 A2 提案行。
        stage_t1_parent: 可选的 T1 父链安装回调。
        pending_owner: 可选的 PendingT1 夹具所有者。
    Returns:
        准入历史与相关原行元组。
    Raises:
        AssertionError: 原写入路径返回与预期不符。
    """
    params = _issue_retained_proposal(admin, app, proposal)
    history = _admit_with_original_ledger(admin, params)
    _assert_retained_ledger(admin, app, history)

    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, history.effect["tenant_id"])
        admitted = dict(conn.execute(genesis._READ_PORTFOLIO, history.effect).mappings().one())
        opening_lot: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_position_lots
            WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id AND security_id=:security_id
              AND creation_origin='OPENING'
        """), history.effect).mappings().one())
        baseline = _baseline(conn, history.effect)
        price = _integer(baseline, "reference_price_minor")

        def stage_parent(owner_conn: Connection, transaction: Row, postings: tuple[Row, ...]) -> None:
            """把实际签发请求和原计划交给候选 O14 写入入口。"""
            assert stage_t1_parent is not None
            stage_t1_parent(owner_conn, params, transaction, postings)

        obligation, fill, before_settlement = o15.seed_fill_obligation(
            conn, admitted, history.effect, opening_lot, history.admission, history, price_minor=price, ledger_as_owner=True,
            stage_t1_parent=stage_parent if stage_t1_parent is not None else None,
            pending_owner=pending_owner,
        )
        assert (fill["quantity"], fill["price_minor"], fill["notional_minor"]) == (2, 20, 40)
    return history, fill, obligation, before_settlement


def seed_retained_a2_execution(
    admin: Engine, app: Engine, *,
    stage_t1_parent: Callable[[Connection, Row, Row, tuple[Row, ...]], None] | None = None,
) -> RetainedA2Execution:
    """完成已入队 A2 的原 O15 结算并验证终态重放。"""
    staged = seed_retained_a2_fill(admin, app, stage_t1_parent=stage_t1_parent)
    obligation = staged.obligation
    settled = _settle_retained_fill(admin, obligation, staged.admission)
    return RetainedA2Execution(
        staged.chain, staged.portfolios, staged.proposal, staged.admission, staged.fill, obligation,
        staged.before_settlement, settled,
    )


def _settle_retained_fill(admin: Engine, obligation: Row, history: admission.AdmissionHistory) -> str:
    """结清原生 T1 义务，并独立核对账本与重放结果。

    Args:
        admin: admin 引擎，用于结清与独立复核。
        obligation: 原生 T1 义务行。
        history: 准入历史，用于比对结清结果。
    Returns:
        结清后产生的持久标识。
    Raises:
        AssertionError: 账本或重放结果与预期不符。
    """
    with admin.begin() as conn:
        o15._assert_order_at_cas(conn)
        settled = o15._settle(conn, obligation)
    admin.dispose()
    with admin.begin() as conn:
        o15._assert_committed_settlement(conn, obligation)
        fill_ledger = conn.execute(text("""
            SELECT t.transaction_kind, t.transaction_amount_minor,
                   count(*), sum(p.debit), sum(p.credit)
            FROM dayu_platform.shadow_ledger_transactions t JOIN dayu_platform.shadow_ledger_postings p
                USING (tenant_id, ledger_transaction_id, transaction_version, transaction_fingerprint)
            WHERE t.tenant_id=:tenant_id AND t.portfolio_id=:portfolio_id AND t.economic_commit_ordinal=3
            GROUP BY t.economic_transaction_ordinal, t.transaction_kind, t.transaction_amount_minor
            ORDER BY t.economic_transaction_ordinal
        """), obligation).all()
        assert fill_ledger == [("FILL_CASH", 40, 2, 40, 40), ("FILL_POSITION", 2, 2, 2, 2), ("T1_CREATE", 2, 2, 2, 2)]
        assert conn.execute(text("""
            SELECT l.quantity, l.settled_quantity, l.unit_cost_minor, c.balance_minor, c.reserved_minor,
                   r.state, r.filled_amount, r.remaining_amount
            FROM dayu_platform.shadow_position_lots l
            JOIN dayu_platform.shadow_cash_accounts c USING (tenant_id, portfolio_id, portfolio_version)
            JOIN dayu_platform.shadow_reservations r ON r.tenant_id=c.tenant_id AND r.cash_account_id=c.cash_account_id
            WHERE l.tenant_id=:tenant_id AND l.lot_id=:lot_id AND r.reservation_id=:reservation_id
        """), {**obligation, "reservation_id": history.reservation["reservation_id"]}).one() == (
            2, 2, 20, 960, 0, "CONSUMED", 40, 0,
        )
        committed = o15._snapshot(conn, obligation)
        assert o15._settle(conn, obligation) == settled
        assert o15._snapshot(conn, obligation) == committed
        conn.exec_driver_sql("DROP TRIGGER fixture_o15_receipts_before_head ON dayu_platform.shadow_portfolios")
    return settled


def test_retained_caution_assessment_drives_shared_treatment_on_both_arms(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """在独占数据库运行三臂计算及 A2 的成交和原 O15 结算。"""
    admin, app = shadow_v6_candidate_pg
    execution = seed_retained_a2_execution(admin, app)
    assert execution.obligation["arm_code"] == "A2"
    assert execution.before_settlement["head_economic_commit_ordinal"] == 3
