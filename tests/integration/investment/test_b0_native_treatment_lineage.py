"""用隔离 PostgreSQL 的 Q39、Q22/Q23 和 Q09 驱动原三臂处理计算并核对 Q65。"""

from collections.abc import Mapping
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from dayu.investment.domain import treatment_reducer as treatment
from dayu.investment.domain.agent_assessment import AssessmentDecisionV1
from dayu.investment.domain.baseline_allocation import AllocationLine, AllocationTerms, CashBudget, EligibleAllocationInput, allocate_baseline_v1
from dayu.investment.domain.execution_math import ExecutionPrice, FeeSchedule
from dayu.investment.domain.native_proposal_constructor import (
    PopulationLineInputV1,
    construct_proposal_v1,
    construct_risk_content_v1,
    construct_treatment_content_v1,
)
from dayu.investment.storage._shadow_buy_digests import NativeValue, _verify_single_buy_digests
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_opening_cash_lot_identity as opening
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment.o15_admission_history import seed_cash
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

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


def _id(row: c0.FixtureRow, key: str) -> UUID:
    """读取原生 UUID 列，类型失配时抛断言。"""
    value = row[key]
    assert isinstance(value, UUID)
    return value


def _integer(row: c0.FixtureRow, key: str) -> int:
    """读取原生整数或整数 numeric，类型或精度失配时抛断言。"""
    value = row[key]
    assert isinstance(value, (Decimal, int)) and not isinstance(value, bool) and value == int(value)
    return int(value)


def _str(row: c0.FixtureRow, key: str) -> str:
    """读取原生文本列，类型失配时抛断言。"""
    value = row[key]
    assert isinstance(value, str)
    return value


def _seed_portfolio(conn: Connection, chain: research.AssessmentChain, arm: str) -> Row:
    """复制隔离创世夹具的形状，为同一证券写入该臂自己的组合、现金与持仓。"""
    if arm == "Q0":
        portfolio = chain.portfolio
    else:
        keys: Row = {
            "arm_id": chain.binding[f"{arm.lower()}_arm_id"], "arm_code": arm, "portfolio_id": uuid4(),
            "portfolio_sha256": research._digest(f"portfolio:{arm}"),
            "head_economic_manifest_root_sha256": research._digest(f"economic-manifest:{arm}"),
            "head_economic_commit_sha256": research._digest(f"economic-commit:{arm}"),
        }
        portfolio = {**chain.portfolio, **keys}
        manifest, commit = keys["head_economic_manifest_root_sha256"], keys["head_economic_commit_sha256"]
        receipt: Row = {
            **chain.opening, **{name: portfolio[name] for name in genesis._IDENTITY}, "projection_receipt_id": uuid4(),
            "economic_operation_key_sha256": research._digest(f"economic-operation:{arm}"),
            "economic_manifest_root_sha256": manifest, "economic_commit_sha256": commit,
            "authority_manifest_root_sha256": manifest, "authority_commit_sha256": commit,
            "projection_receipt_sha256": research._digest(f"economic-receipt:{arm}"),
        }
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, receipt)
        lot: Row = dict(conn.execute(text("""
            SELECT * FROM dayu_platform.shadow_position_lots WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id
        """), chain.portfolio).mappings().one())
        opening._insert_resource(conn, opening._LOT, {
            **lot, **{name: portfolio[name] for name in genesis._IDENTITY}, "lot_id": uuid4(),
        })
    seed_cash(conn, portfolio)
    return {**chain.scope, **{name: portfolio[name] for name in genesis._IDENTITY}}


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


def _calculate(conn: Connection, baseline: c0.FixtureRow, source: c0.FixtureRow) -> treatment.UnverifiedTreatmentCalculationV1:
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
    line = _allocation(conn, baseline)
    assert (line.input.current_quantity, line.target_quantity, line.cash_ceiling_minor, line.delta_quantity, line.side.value) == (
        baseline["current_quantity"], baseline["baseline_target_quantity"], baseline["required_cash_minor"],
        baseline["delta_quantity"], baseline["side"],
    )
    return treatment.reduce_treatment_line_v1(identity, line, eligibility, policy, evidence)


def _project(
    baseline: c0.FixtureRow, source: c0.FixtureRow, result: treatment.UnverifiedTreatmentCalculationV1,
) -> c0.FixtureRow:
    """生成受控 Q65 全列及已采用 C0 算法的内容摘要。"""
    row: c0.FixtureRow = {
        **{key: baseline[key] for key in (*_PORTFOLIO, *_BASELINE, "eligibility_disposition", *_ELIGIBILITY)},
        "baseline_line_ordinal": baseline["line_ordinal"], "baseline_line_sha256": baseline["line_sha256"],
        "treatment_line_id": uuid4(), "treatment_line_version": 1,
        "current_quantity": result.current_quantity, "baseline_target_quantity": result.baseline_target_quantity,
        "treated_target_quantity": result.treated_target_quantity, "treatment_reason": result.treatment_reason.value,
        "fallback_marker": result.fallback_marker, "closed_reason": None, "created_at": phase._STAMP,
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


def _seal_proposal(conn: Connection, baseline: c0.FixtureRow, retained: c0.FixtureRow) -> Row:
    """以已提交 Q65 的 CAP 数量和已提交 Q23 构造 C0 摘要，写入受控 Q40/Q41/Q42。"""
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
        "created_at": phase._STAMP, "sealed_at": phase._STAMP,
        **dict(zip(c0._ROOTS, (calculated.input_fingerprint.sha256, calculated.manifests.units.sha256,
                              calculated.manifests.securities.sha256, calculated.manifests.baseline_treatment.sha256,
                              calculated.manifests.lines.sha256), strict=True)),
    })
    with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
        c0._insert(conn, c0._LINE, {**line, "proposal_sha256": proposal_sha, "line_sha256": line_sha,
                                  "treatment_line_sha256": research._digest("wrong-treatment"), "created_at": phase._STAMP})
    assert isinstance(rejected.value.orig, ForeignKeyViolation)
    assert rejected.value.orig.diag.constraint_name == "fk_proposal_line_treatment"
    c0._insert(conn, c0._LINE, {**line, "proposal_sha256": proposal_sha, "line_sha256": line_sha, "created_at": phase._STAMP})
    target, current = _integer(retained, "treated_target_quantity"), _integer(retained, "current_quantity")
    risk = {
        **parent, **risk_input, "proposal_sha256": proposal_sha, "proposal_line_ordinal": 0, "proposal_line_sha256": line_sha,
        "risk_verdict_id": uuid4(), "verdict": "ACCEPT", "accepted_target_quantity": target,
        "accepted_delta_quantity": target - current, "reason_code": "ACCEPTED",
    }
    verdict = construct_risk_content_v1(c0._record(risk), proposal=calculated)
    c0._insert(conn, c0._RISK, {**risk, "verdict_sha256": verdict.sha256, "created_at": phase._STAMP})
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


def test_retained_caution_assessment_drives_shared_treatment_on_both_arms(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """核对原分配与 reducer 计算，三臂持久化后的父键和 C0 字节必须一致。"""
    admin, app = shadow_v6_pg
    chain = research.seed_assessment_chain(admin, app, AssessmentDecisionV1.CAUTION)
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
