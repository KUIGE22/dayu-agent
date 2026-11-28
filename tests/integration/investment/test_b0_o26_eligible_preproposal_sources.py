"""在 Q40/Q42 与请求尚未建立时核对合格 BUY 的输入、开仓和行情。"""

from base64 import b64decode, b64encode
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from functools import partial
from decimal import Decimal
from hashlib import sha1, sha256
from json import dumps, loads
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import OperationalError
from psycopg.errors import ActiveSqlTransaction, CheckViolation, InsufficientPrivilege, LockNotAvailable
from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain import treatment_reducer
from dayu.investment.domain.agent_assessment import (
    AssessmentDecisionV1, AssessmentRejectionCode, ParsedAgentAssessmentV1,
)
from dayu.investment.domain.baseline_programme import (
    BaselineProgrammeResult,
    CapturedCashBalance,
    CapturedPositionLot,
    ProgrammeExecutionTerms,
    ProgrammeUnit,
    ValuationMark,
    allocate_nav_weight_baseline_v1,
    weight_plan_sha256_v1,
)
from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.execution_math import ExecutionPrice, FeeComponent, FeeRate, FeeSchedule
from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobClaim, JobRepositoryFailureError, JobStateConflictError
from dayu.investment.domain.native_proposal_constructor import (
    PopulationLineInputV1, ProposalConstructionV1, construct_proposal_v1, construct_risk_content_v1, construct_treatment_content_v1,
)
from dayu.investment.storage._shadow_execution_issue import IssuedShadowExecution, ShadowExecutionMember, issue_shadow_execution_request
from dayu.investment.storage._shadow_execution_runtime import complete_shadow_execution_job, execute_claimed_shadow_request
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment.db_clock_fixture import wait_clock_after
from tests.integration.investment import o08_native_buy_policy_parents as policy_parents
from tests.integration.investment import o08_native_buy_execution_fixture as buy_fixture
from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment import test_b0_buy_combined_public_deployment as buy
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_human_brief_external_gate as reviewers
from tests.integration.investment import test_b0_ineligible_checkpoints as o49_checkpoints
from tests.integration.investment import test_b0_ineligible_proposal_finalization as proposal_fixture
from tests.integration.investment import test_b0_ineligible_treatment_lines as o49
from tests.integration.investment import test_b0_common_outcome_cut as native_cut
from tests.integration.investment import test_b0_ineligible_unit_transitions as ineligible_transitions
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_staged_assessment_rejection as rejected_assessment
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
    installed_research_pg as installed_research_pg,
    run_research_cli_continuation_job,
)
from tests.integration.investment import test_b0_native_o08_buy_initial_parents as parents
from tests.integration.investment import test_b0_native_o08_protected_buy_execution as usd
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as o44
from tests.integration.investment import test_b0_o44_replay_runtime as economic
from tests.integration.investment import test_b0_o44_reservation_runtime as original_scope
from tests.integration.investment import test_b0_p09_o15_terminal_integration as p09_terminal
from tests.integration.investment import test_b0_peer_no_effect as peer_effect
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_fill_source_selection as approvals
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_actual as actual
from tests.integration.investment import test_b0_staged_billing_cost_writers as cost_writers
from tests.integration.investment import test_b0_staged_complete_estimate as complete
from tests.integration.investment import test_b0_human_brief_policy as brief_policy
from tests.integration.investment.o10_buy_veto_assessed_cost_fixture import _complete_reject_outcome
from tests.integration.investment import test_b0_staged_cost_cuts as cost_cuts
from tests.integration.investment import test_b0_staged_o02_o08_publication as o02
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_staged_sell_admission_job as sell_admission
from tests.integration.investment import test_b0_staged_sell_fill_plan as sell_fill
from tests.integration.investment.cancelled_checkpoint_fixture import verify_cancelled_checkpoints
from tests.integration.investment.mixed_billing_brief_fixture import (
    LEDGER_GATE,
    assert_mixed_v9_cold_read,
    publish_and_acknowledge_mixed_billing_brief,
    publish_and_acknowledge_mixed_v9_brief,
)
from tests.integration.investment.mixed_brief_inputs_fixture import seal_mixed_brief_inputs
from tests.integration.investment.mixed_common_outcome_fixture import (
    verify_mixed_common_outcome,
    verify_mixed_ineligible_outcomes,
)
from tests.integration.investment.mixed_evaluation_fixture import evaluate_mixed_outcome, install_mixed_evaluation_fixture
from tests.integration.investment.mixed_unit_outcome_fixture import verify_mixed_eligible_outcomes
from tests.integration.investment.mixed_outcome_publication_fixture import publish_mixed_outcome
from tests.integration.investment.o08_genesis8_coinstall import GENESIS_VERIFY_SHA256, install_genesis8_for_protected_buy
from tests.integration.investment.o08_native_buy_evidence_fixture import install_native_buy_evidence_guards
from tests.integration.investment.o08_native_buy_settlement_fixture import (
    install_native_buy_settlement,
    install_native_settlement_job_routines,
    settle_native_policy_buys,
)
from tests.integration.investment.o08_native_buy_execution_fixture import (
    NativeBuyMarket,
    _activate_buy_config,
    _read_economic_rows,
    _settlement_deadline_us,
    prepare_native_buy_market,
    prepare_native_buy_preproposal_scope,
)
from tests.integration.investment.o08_native_buy_policy_parents import (
    NativeBuyPopulationPlan,
    _seed_security,
    attach_native_buy_policy_parents,
    plan_native_buy_population,
)
from tests.integration.investment.o10_stage_install import install_o10_buy_veto_population_fixture
from tests.integration.investment.o11_stage_install import install_o11_buy_veto_fixture
from tests.integration.investment.o16_r21_mark_fixture import (
    R21MarkFixture,
    R21ReferenceFixture,
    approve_r21_mark,
    approve_r21_prior_close,
    stage_r21_market_mark,
    stage_r21_prior_close,
)
from tests.integration.investment.o16_opening_map_fixture import (
    OpeningLot, OpeningResourceIds, read_typed_funding_identity, read_typed_opening_manifests, stage_typed_opening_map,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.sell_fill_t0_protected_install_fixture import install_sell_fill_t0_protected
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_o44_replay import _NO_PARAMETERS
from tests.integration.investment.test_b0_shadow_buy_claim_economic_inputs import seed_opening_for_portfolio
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

from tests.integration.investment.shadow_execution_cli_fixture import assert_cli_execution_references, run_shadow_execution_cli

from tests.investment import test_treatment_reducer as treatment_oracle

pytestmark = pytest.mark.integration

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_PINS = (
    ("o26-eligible-population-source.sql", "c53680a18588df80f2c04f69887a835e6b759ddfcdc5b00e25e39ed4dce3b5e3"),
    ("o26-eligible-opening-source.sql", "b43dfefe7b507f34dabfa77dd7814b600d88efe2b6aeaa928139fe2462cb1ad2"),
    ("o26-eligible-market-source.sql", "2a3fb3173b3d17be1f4fbce7fbda937697a217d8a8ec501f2c6d0728c70903a1"),
    ("o16-first-opening-sources.sql", "2e25d5659695d30010cc85066721eb538eb683a438b6a46541b18400bedcd997"),
    ("o16-r21-valuation-source.sql", "784bf90226fe771c7148bb3e7bdfec24a787afb79c600bc59e946923c7721877"),
    ("o16-r21-reference-source.sql", "6d09c1b09a386e0f4a9a551847507539ca5c4890f8cdc203e69ad00e08068d96"),
    ("o16-r21-opening-settlement-source.sql", "8b7203cdd01b64ed633f1ce7a52267669730e86b748ead91c2ee5553d93f2d59"),
    ("o16-baseline-v2-content.sql", "ba1095184bfa719e6202362c08d3a1351fc4635ab9a7cbc99d6cebc08b1b913b"),
    ("o16-opening-physical-capture.sql", "893d6bd64430eeefe6a86e845024d84f4a3785c0153af6b00a0b1e3d1b581fa9"),
    ("o16-economic-capture-publication.sql", "70a08c081db27af84dad9a3ef4ce5e670284ffcfd03c5dda5293c9c04cf39d7d"),
    ("o16-baseline-capture-market-context.sql", "fe46949e3fe155891cfd907b9341461145047aa092caa9f33a1f43e17a7abd03"),
    ("o16-baseline-unit-sources.sql", "545818fb6490448535b32f8bb4c4e1c5fc9f38df1693ec490cc7a786020aa22a"),
    ("o16-baseline-input-document.sql", "d5c0531decc8622d726423f9331ab5d6a071ac22db5919f2b7eff1b4d9b79a03"),
    ("o16-baseline-materialization.sql", "2aec8c92efe914f278dd581fc305edee903cc9d02e1728700cab568a7746c712"),
)
_O27_SQL = ("o27-opening-risk.sql", "10fe0b3f5122a36df45cb6a0dbd4416af1480e4c13a03f341ddb75a2179893f9")
_MEMBER_REQUEST_SQL = ("shadow-execution-member-request.sql", "377d6a94cb1c04b0e7d03b99eb1192f89cc8037461ce173c436d5ec0e1288098")
_MIXED_SELL_SQL = ("sell-mixed-execution.sql", "84dbaac985fc106d5688583c456a2b349cf8a8047e843d3cd2ae75ca18a25560")
_O26_MIXED_SQL = ("o26-mixed-proposal.sql", "51f7c9a016b38d9261d14b3d65d719016bbe3806e1aa3d5055cc53ebfad28a9d")
_FUNDING_AUTH_MISSING = (
    "FUNDING_SOURCE_AUTH_MISSING:investment.shadow-funding-snapshot:"
    "independent_fixed_producer_caller_config_context_authorization_bytes_unbound"
)
_G02_AUTH_SQL = ("g02-funding-source-authority.sql", "e5d0784bcfee0f19fbe7a372545f5eaced3e7ebb57e199bbcf7dbe6572f9e671")
_G02_BRIDGE_SQL = ("g02-native-opening-bridge.sql", "0435fc993b01d9adb95bb463241b17811dcd11503b7754b9574f8f0325c4a56c")
_MIXED_BUY_SQL = ("buy-mixed-execution.sql", "0a996e51618e5911722fe607cd5d0737e0662fe9f464b56809077dd87c2c2018")
_A2_BASELINE_BUY_SQL = ("buy-mixed-execution-a2-baseline-v2.sql", "f60c1e5f9eec996c12e7064ccadc3ac829415276442eebf97762162736d8a863")
_MIXED_BATCH_SQL = (('settled-checkpoint-sell-evidence.sql', 'd0db46a5f83aa9c403ed5f216129b667af673d7d81e1d1929c6ce0c856c4ed00'), ('staged-o11-mixed-batch.sql', '628cdf4bd46450c95ccae3cb423d43bc933cb4f8952f8a4cf5e8cb10e9288027'))
_APPROVE_G02 = text("""
    SELECT dayu_g02_funding.approve_funding_v1(
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:policy_snapshot_sha256,
        :funding_artifact_id,:funding_artifact_version,:funding_artifact_content_sha256,:raw_sha,:receipt_sha,:review)
""")
_O29_SQL = ("o29-eligible-treatment.sql", "aa67343d5b6b95d07051d4fa939e35d3c8606bb007e47d0af1710e884510dc0b")
_O16_IDS = text("""
    SELECT * FROM dayu_platform._derive_o16_baseline_ids_v2(
        json_populate_record(NULL::dayu_platform.baseline_allocation_batches,CAST(:batch AS json)))
""")
_O16_DIGESTS = text("""
    SELECT * FROM dayu_platform._derive_o16_baseline_digests_v2(
        json_populate_record(NULL::dayu_platform.baseline_allocation_batches,CAST(:batch AS json)),
        ARRAY(SELECT l FROM json_populate_recordset(
            NULL::dayu_platform.baseline_allocation_lines,CAST(:lines AS json)) l))
""")
_O16_PROTOCOL = Path(__file__).resolve().parents[6] / "docs/reviews" / (
    "root-business-P10B-reference-absence-eligibility-echo-V2-dual0-Root-finite-adoption-original-goal-active-v7459f-20261020.json"
)
_O16_PROTOCOL_SHA = "f0a9cac20eed35c08809889ba444883cd533a8040759d2e0641952896876caef"
_R21_MARK = text("""
    SELECT * FROM dayu_platform._read_o16_r21_valuation_marks_v1(
        :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64))
    )
""")
_R21_REFERENCE = text("""
    SELECT * FROM dayu_platform._read_o16_r21_prior_close_v1(
        :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:decision_slot_id
    )
""")
_O16_ABSENCE_EVIDENCE = text("""
    SELECT * FROM dayu_platform._read_o16_reference_absence_evidence_v1(
        :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64))
    )
""")
_R21_SETTLEMENT = text("""
    SELECT * FROM dayu_platform._resolve_o16_r21_opening_settlement_v1(
        :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:decision_slot_id,
        :portfolio_id,CAST(:portfolio_version AS bigint),CAST(:portfolio_sha256 AS char(64))
    )
""")
_O16_CONTEXT = text("""
    SELECT to_jsonb(c.unit) AS unit,to_jsonb(c.cash) AS cash,to_jsonb(c.lots) AS lots,
           to_jsonb(c.opening_commit) AS opening_commit,c.fee_projection,c.lot_size,
           c.target_weight_ppm,c.normalized_weight_plan_sha256
    FROM dayu_platform._read_o16_first_opening_context_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),
        :unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:candidate_id,:security_id,
        :portfolio_id,CAST(:portfolio_version AS bigint),CAST(:portfolio_sha256 AS char(64))
    ) c
""")
_O16_PHYSICAL_CAPTURE = text("""
    SELECT * FROM dayu_platform._capture_o16_opening_physical_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),
        :unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:candidate_id,:security_id,
        :portfolio_id,CAST(:portfolio_version AS bigint),CAST(:portfolio_sha256 AS char(64))
    )
""")
_SEAL_O16_CAPTURE = text(str(_O16_PHYSICAL_CAPTURE).replace(
    "_capture_o16_opening_physical_v1", "_seal_staged_o16_economic_capture_v1",
))
_O16_BASELINE_CAPTURE_MARKET = text(str(_O16_PHYSICAL_CAPTURE).replace(
    "_capture_o16_opening_physical_v1", "_read_staged_o16_baseline_capture_market_v1",
))
_BUILD_O16_INPUT = text(str(_O16_PHYSICAL_CAPTURE).replace(
    "_capture_o16_opening_physical_v1", "_build_staged_o16_baseline_input_v1",
).replace("    )\n", ", CAST(:expected_input AS bytea)\n    )\n"))
_MATERIALIZE_O16 = text(str(_O16_PHYSICAL_CAPTURE).replace(
    "_capture_o16_opening_physical_v1", "_materialize_staged_o16_baseline_v1",
))
_MATERIALIZE_O16_BATCH = text(str(_MATERIALIZE_O16).replace(
    "_materialize_staged_o16_baseline_v1", "_materialize_staged_o16_opening_batch_v1",
).replace(
    ",:candidate_id,:security_id,\n        :portfolio_id,CAST(:portfolio_version AS bigint),CAST(:portfolio_sha256 AS char(64))",
    ",:candidate_id,:security_id",
))
_BASELINE_ACK_LOSS = "synthetic O16 baseline COMMIT acknowledgement loss"
_READ_BASELINE_Q02 = text("""
    SELECT * FROM dayu_platform.quant_artifacts
    WHERE tenant_id=:tenant_id AND schema_name='investment.baseline-input-snapshot'
""")
_READ_BASELINE_Q22 = text("SELECT * FROM dayu_platform.baseline_allocation_batches WHERE tenant_id=:tenant_id")
_READ_BASELINE_Q23 = text("SELECT * FROM dayu_platform.baseline_allocation_lines WHERE tenant_id=:tenant_id")
_READ_O16_Q02 = text("""
    SELECT * FROM dayu_platform.quant_artifacts
    WHERE tenant_id=:tenant_id AND schema_name='investment.own-economic-capture'
""")
_CAPTURE_ACK_LOSS = "synthetic O16 capture COMMIT acknowledgement loss"
_P1_BOOTSTRAP_SHA = "9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6"
_P08_ADOPTION = Path(__file__).resolve().parents[6] / "docs/reviews" / (
    "root-business-P08-V1a-dual0-final600-Root-finite-complete17-rule-adoption-v7390a-20261019.json"
)
_P08_ADOPTION_SHA = "c0c14b3e4a8acd625c80e8aa3934598b2152b89061b720d95f0366dddb3dc85e"
_Q74_MANIFEST_DIGESTS = text("""
    SELECT economic_operation_kind,economic_business_manifest_sha256
    FROM dayu_platform.shadow_projection_receipts
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        = (:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
      AND subject_kind='ECONOMIC_COMMIT' ORDER BY economic_commit_ordinal
""")
_O16 = text("""
    SELECT to_jsonb(c.unit) AS unit,to_jsonb(c.slot) AS slot,to_jsonb(c.portfolio) AS portfolio,
           to_jsonb(c.opening_commit) AS opening_commit,to_jsonb(c.cash) AS cash,to_jsonb(c.lots) AS lots,
           to_jsonb(c.transactions) AS transactions,to_jsonb(c.postings) AS postings,c.opening_at,
           to_jsonb(c.policy)-'policy_bytes' AS policy,c.policy_artifact,c.weight_artifact,c.weight_document,
           c.target_weight_ppm,c.normalized_weight_plan_sha256,c.fee_projection,c.market_artifact,
           c.market_event_snapshot_sha256,
           c.fill_reference_quote,c.fill_reference_raw_bytes,c.fill_reference_price_minor,c.lot_size,
           c.fill_reference_config_hash,c.fill_reference_knowledge_cutoff_at,c.calendar_artifact,c.unit_policy_artifact
    FROM dayu_platform._read_o16_first_opening_sources_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),
        :unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:candidate_id,:security_id,
        :portfolio_id,CAST(:portfolio_version AS bigint),CAST(:portfolio_sha256 AS char(64))
    ) c
""")
_OPENING = text("""
    SELECT to_jsonb(o.portfolio) AS portfolio,to_jsonb(o.cash) AS cash,to_jsonb(o.lots) AS lots,
           to_jsonb(o.genesis) AS genesis,to_jsonb(o.opening) AS opening,
           to_jsonb(o.transactions) AS transactions,to_jsonb(o.postings) AS postings,o.as_of_at
    FROM dayu_platform._read_o26_eligible_opening_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :arm_id,CAST(:arm_code AS varchar),:portfolio_id,CAST(:portfolio_version AS bigint),
        CAST(:portfolio_sha256 AS char(64))
    ) o
""")
_MARKET = text("""
    SELECT * FROM dayu_shadow_execution._read_o26_eligible_market_v1(
        :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:decision_slot_id,
        :baseline_allocation_batch_id,CAST(:baseline_version AS bigint),CAST(:baseline_sha256 AS char(64)),
        CAST(:baseline_line_ordinal AS integer),CAST(:baseline_line_sha256 AS char(64))
    )
""")
_MATERIALIZE_O27 = text("""
    SELECT * FROM dayu_platform.materialize_staged_o27_opening_risk_v1(
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :decision_batch_id,:decision_batch_version,:decision_batch_sha256,
        :proposal_id,:proposal_version,:proposal_sha256)
""")
_COMMIT_PEER_CAP = text("""
    SELECT to_jsonb(o)::text AS proof FROM dayu_platform.commit_staged_peer_cap_no_effect_v1(
        :tenant_id,:proposal_id,:proposal_version,CAST(:proposal_sha256 AS char(64)),
        :proposal_line_ordinal,CAST(:proposal_line_sha256 AS char(64)),:risk_verdict_id,CAST(:verdict_sha256 AS char(64))
    ) o
""")
_O27_EXECUTION_MEMBER = text("""
    SELECT to_jsonb(x.proposal) AS proposal,to_jsonb(x.line) AS line,
           (x.risk).risk_verdict_id AS risk_id,(x.risk).verdict_sha256 AS verdict_sha,
           (x.slot).unit_id AS slot_unit_id,(x.slot).execution_window_id AS execution_window_id
    FROM dayu_platform._read_staged_o27_execution_member_v1(
        :tenant_id,:proposal_id,:proposal_version,:proposal_sha256,
        :proposal_line_ordinal,:proposal_line_sha256,:risk_verdict_id,:verdict_sha256,:side) x
""")
_BUILD_MIXED_PROPOSAL = text("""
    SELECT * FROM dayu_platform.build_staged_o26_proposal_range_v1(
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :decision_batch_id,:decision_batch_version,:decision_batch_sha256,:arm_code,
        :baseline_allocation_batch_id,:baseline_version,:baseline_sha256,:range_start)
""")
_SEAL_MIXED_PROPOSAL = text("""
    SELECT s.finalization_state,s.receipt_id,(s.proposal).*
    FROM dayu_platform.seal_staged_o26_proposal_v1(
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :decision_batch_id,:decision_batch_version,:decision_batch_sha256,
        :proposal_id,:proposal_version,:proposal_sha256) s
""")
_MATERIALIZE_O29 = text("""
    SELECT * FROM dayu_platform.materialize_staged_o29_eligible_treatment_v1(
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :decision_batch_id,:decision_batch_version,:decision_batch_sha256,
        :unit_id,:unit_version,:unit_sha256,:candidate_id,:security_id)
""")
_O29_BINDING_SOURCE_AT = text("""
    SELECT max(created_at) FROM dayu_platform.unit_primary_treatment_bindings
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
           decision_batch_id,decision_batch_version,decision_batch_sha256,
           unit_id,unit_version,unit_sha256,candidate_id,security_id)
        = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
           :decision_batch_id,:decision_batch_version,:decision_batch_sha256,
           :unit_id,:unit_version,:unit_sha256,:candidate_id,:security_id)
""")
_MATERIALIZE_O16_COHORT = text("""
    SELECT * FROM dayu_platform._materialize_staged_o16_cohort_baselines_v1(
        :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
        :decision_batch_id,:decision_batch_version,:decision_batch_sha256)
""")
_O16_COHORT_PLAN = text("""
    SELECT * FROM dayu_platform._plan_staged_o16_cohort_opening_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),:arm,
        :portfolio_id,CAST(:portfolio_version AS bigint),CAST(:portfolio_sha256 AS char(64))
    )
""")
_O16_COHORT_MARKET = text("""
    SELECT * FROM dayu_platform._read_o16_cohort_market_evidence_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),:arm
    )
""")
_O16_COHORT = text("""
    SELECT to_jsonb(c.members) AS members,to_jsonb(c.slots) AS slots,
           c.weight_document,c.unit_policy_document,c.normalized_weight_plan_sha256
    FROM dayu_platform._read_o16_baseline_cohort_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64))
    ) c
""")
_POPULATION = text("""
    SELECT to_jsonb(p.experiment) AS experiment,to_jsonb(p.batch) AS batch,
           to_jsonb(p.unit) AS unit,to_jsonb(p.slots) AS slots
    FROM dayu_platform._read_o26_eligible_population_v1(
        :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64)),
        :decision_batch_id,CAST(:decision_batch_version AS bigint),CAST(:decision_batch_sha256 AS char(64)),
        :unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),:candidate_id,:security_id
    ) p
""")
_SLOT = text("""
    SELECT decision_slot_id FROM dayu_platform.quant_decision_slots
    WHERE (tenant_id,unit_id,unit_version,unit_sha256,arm_id,arm_code)
        =(:tenant_id,:unit_id,:unit_version,:unit_sha256,:arm_id,:arm_code)
""")
_READ_UNIT = text(f"SELECT * FROM dayu_platform.{phase._UNITS} WHERE "
                  + " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY))
_READ_SLOTS = text(f"SELECT * FROM dayu_platform.{phase._SLOTS} WHERE "
                   + " AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY))
_ABSENT = text("""
    SELECT (SELECT count(*) FROM dayu_platform.trade_proposals WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.risk_verdicts WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_shadow_execution.shadow_execution_requests WHERE tenant_id=:tenant_id),
           (SELECT count(*) FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant_id)
""")
_BASELINE_RELS = (
    "dayu_platform.baseline_allocation_batches", "dayu_platform.baseline_allocation_lines",
    "dayu_platform.treatment_lines",
)
_MARK_RELS = ("dayu_platform.quant_valuation_snapshots", "dayu_platform.staged_r21_mark_approvals_v1")
_DRIFT_MARK_VALUES = text("""
    UPDATE dayu_platform.quant_valuation_snapshots SET values_bytes=decode('7b7d','hex')
    WHERE (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256)
        =(:tenant_id,:valuation_snapshot_id,:valuation_snapshot_version,:valuation_snapshot_sha256)
""")
_O08_ARTIFACT = text("""
    SELECT aggregate_content_sha256,aggregate_receipt_sha256
    FROM dayu_o08_policy_source.seal_receipts_v1
    WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
""")
_LOCK_PORTFOLIO = text("""
    SELECT portfolio_id FROM dayu_platform.shadow_portfolios
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        =(:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256) FOR UPDATE NOWAIT
""")
_ACTIVE = text("SELECT config_hash FROM dayu_fill_control.producer_config_v1 WHERE tenant_id=:tenant_id AND is_current")
_BASELINE_SEAL = text("""
    SELECT sealed_at FROM dayu_platform.baseline_allocation_batches
    WHERE (tenant_id,baseline_allocation_batch_id,baseline_version,baseline_sha256)
        =(:tenant_id,:baseline_allocation_batch_id,:baseline_version,:baseline_sha256)
""")
_DRIFT_CASH = text("""
    UPDATE dayu_platform.shadow_cash_accounts SET balance_minor=balance_minor+1
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        =(:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
    RETURNING balance_minor
""")
_DRIFT_LOT_TIME = text("""
    UPDATE dayu_platform.shadow_position_lots SET created_at=created_at+interval '1 day'
    WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
        =(:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
    RETURNING lot_id
""")
_DRIFT_BASELINE_PRICE = text("""
    UPDATE dayu_platform.baseline_allocation_lines SET reference_price_minor=reference_price_minor+1
    WHERE (tenant_id,baseline_allocation_batch_id,baseline_version,baseline_sha256,line_ordinal,line_sha256)
        =(:tenant_id,:baseline_allocation_batch_id,:baseline_version,:baseline_sha256,
          :baseline_line_ordinal,:baseline_line_sha256)
    RETURNING reference_price_minor
""")
_ECONOMIC = (
    "dayu_platform.shadow_portfolios", "dayu_platform.shadow_cash_accounts", "dayu_platform.shadow_position_lots",
    "dayu_platform.shadow_projection_receipts", "dayu_platform.shadow_ledger_transactions",
    "dayu_platform.shadow_ledger_postings",
)
_MIXED_SELL_RELATIONS = (*_ECONOMIC, "dayu_platform.execution_effect_bundles", "dayu_platform.shadow_orders",
                         "dayu_platform.shadow_order_events", "dayu_platform.shadow_reservations",
                         "dayu_platform.shadow_admission_receipts", "dayu_platform.shadow_fills",
                         "dayu_platform.shadow_fee_accruals", "dayu_platform.shadow_settlement_obligations",
                         "dayu_platform.unit_arm_continuation_checkpoints", sell_admission._RECEIPTS,
                         "dayu_shadow_execution.sell_admission_replay_v1", "dayu_shadow_execution.sell_fill_t0_replay_v1",
                         "dayu_shadow_execution.request_members_v1", v6._JOBS, v6._ATTEMPTS, v6._LEASES)
_INPUTS = tuple(f"dayu_platform.{table}" for table in (
    phase._EXPERIMENTS, phase._BATCHES, phase._UNITS, phase._SLOTS,
))
_INPUT_LOCKS = (
    (phase._EXPERIMENTS, phase._EXPERIMENT_KEY),
    (phase._BATCHES, phase._BATCH_KEY),
    (phase._UNITS, phase._UNIT_KEY),
)


def _stage_preproposal(
    admin: Engine, patch: pytest.MonkeyPatch, *, forward_reference: bool = False,
    wrong_economic_manifest: Literal["ECONOMIC_GENESIS", "OPENING"] | None = None,
    prior_close_minor: int = 100, observe_opening_lot: bool = False,
    opening_lots: tuple[OpeningLot, ...] | None = None, sell_fees: tuple[JsonValue, ...] = (), lot_size: int = 1,
    security_weights: tuple[tuple[UUID, int], ...] | None = None,
    reference_absent: bool = False, incomplete_reference_coverage: bool = False, misproject_reference: bool = False,
    protected_execution_inputs: bool = False, next_open_lead: timedelta | None = None,
    mixed_templates: list[tuple[Row, Row, dict[str, Row]]] | None = None, system_auth_installed: bool = False,
    brief_threshold_rules: tuple[JsonValue, ...] | None = None,
) -> tuple[Row, NativeBuyMarket, NativeBuyPopulationPlan, R21MarkFixture, R21ReferenceFixture | None]:
    """准备尚未完成 C13 转移的合格 BUY 输入。

    Args:
        admin: 独占合成数据库的管理引擎。
        patch: 临时控制市场审批的夹具。
        forward_reference: 使用独立向前执行窗口和 Q03 前一收盘，省略成交配置。
        wrong_economic_manifest: 在指定 Q74 操作中故意引用同一组合的另一段 G02 原字节。
        prior_close_minor: 原行情守卫接收的合成前收盘价。
        observe_opening_lot: 由原 O44 为每个开仓批次写 LOT 观察收据。
        opening_lots: 可选的有序持仓和分录清单，用于同证券批次竞争。
        sell_fees: 原 Genesis8 发布的合成卖出费率。
        lot_size: 原单位策略封存的整手大小。
        security_weights: 原 W01/QP 有序合成证券及权重。
        reference_absent: 原前收盘记录缺失，保留同证券较晚记录和完整覆盖证明。
        incomplete_reference_coverage: 从覆盖期中故意移除原已收盘时点。
        misproject_reference: 原记录为前收盘，但投影故意改成较晚时点。
        protected_execution_inputs: 使用原账本的共同开仓时钟和有效成交报价窗口。
        next_open_lead: 从隔离数据库时钟到合成下一开盘的间隔。
        mixed_templates: 提供时只记录 Q13/Q12/Q14 模板，由调用方直接写入本实验完整人口。
        system_auth_installed: 独立安装已建立原 O15 SYSTEM 授权。
        brief_threshold_rules: 出版前同时封存于 THRESHOLD 和 BRIEF 的原规则。
    Returns:
        Q0 及直接父键、原行情、Q13 清单和独立 Q06 审核摘要。
    Raises:
        AssertionError: 时点、完整父键、资格或前置状态失配。
        DBAPIError: 持久化或源安装触发数据库拒绝。
    """
    tenant = uuid4()
    buy._install(admin)
    with admin.begin() as conn:
        install_genesis8_for_protected_buy(conn)
        o02._install(conn, genesis_verifier_sha=GENESIS_VERIFY_SHA256, system_auth_installed=system_auth_installed)
        snapshot_sql, snapshot_sha = phase.snapshots._SQL_FILES[-1]
        conn.exec_driver_sql(_pinned(phase.snapshots._FIXTURE / snapshot_sql, snapshot_sha).decode(),
                             execution_options=_NO_PARAMETERS)
        phase_source, phase_sha = phase._SQL_FILES[-1]
        conn.exec_driver_sql(_pinned(phase_source, phase_sha).decode(), execution_options=_NO_PARAMETERS)
        conn.exec_driver_sql(_pinned(batch_guard._SOURCE, batch_guard._SOURCE_SHA256).decode(),
                             execution_options=_NO_PARAMETERS)
        o49.install_ineligible_treatment_fixture(conn)
        if forward_reference:
            install_native_buy_evidence_guards(conn)
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
            VALUES (:tenant,:slug,'Synthetic O26 source','active')
        """), {"tenant": tenant, "slug": f"o26-source-{tenant.hex}"})
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
    now = now.astimezone(timezone.utc)
    due = now + (next_open_lead if next_open_lead is not None else timedelta(minutes=20 if protected_execution_inputs else 2))
    cutoff = min(now.replace(microsecond=0) - timedelta(seconds=1),
                 due.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(seconds=1))
    if forward_reference:
        if (due + timedelta(seconds=3)).date() != due.date():
            due = due.replace(hour=0, minute=0, second=10, microsecond=0) + timedelta(days=1)
        cutoff = due.replace(hour=16, minute=0, second=1, microsecond=0) - timedelta(days=1)
    policy, security, _ = usd._commit_policy(
        admin, tenant, cutoff, due, patch, forward_reference=forward_reference, sell_fees=sell_fees, lot_size=lot_size,
        security_weights=security_weights, execution_at_cutoff=protected_execution_inputs,
        required_external_gate_codes=(LEDGER_GATE,) if mixed_templates is not None else (),
        brief_threshold_rules=brief_threshold_rules,
        return_window_seconds=int(timedelta(days=2).total_seconds()) if mixed_templates is not None else 1,
    )
    market = prepare_native_buy_market(admin, policy)
    mark = stage_r21_market_mark(admin, market)
    reference = None
    if forward_reference:
        reference = stage_r21_prior_close(
            admin, market, price_minor=prior_close_minor, absent=reference_absent,
            incomplete_coverage=incomplete_reference_coverage, misproject_reference=misproject_reference,
        )
    plan = plan_native_buy_population()
    arms: tuple[Row, ...] = tuple({
        **phase._arm({}), "arm_code": code, "cost_allocation_weight_ppm": 1_000_000 if code == "Q0" else 0,
    } for code in o11._ARMS)
    q0_arm, *peers = arms
    assert isinstance(q0_arm_id := q0_arm["arm_id"], UUID)
    experiment, unit = attach_native_buy_policy_parents(
        admin, policy, security, market_quote=market.quote, population=plan, planned_arms=arms,
        valuation_selection=mark.values,
        reference_selection=None if reference is None else (reference.artifact, reference.manifest),
        persist_unit=mixed_templates is None,
    )
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        opening_ids = None
        if forward_reference:
            entries = (OpeningLot(uuid4(), uuid4()),) if opening_lots is None else opening_lots
            for entry in entries:
                if entry.security_id is not None:
                    _seed_security(conn, entry.security_id, "USD")
            opening_ids = OpeningResourceIds(uuid4(), uuid4(), entries)
        if mixed_templates is None:
            portfolio, _, scope, stamp = prepare_native_buy_preproposal_scope(
                conn, policy, experiment, unit, market, slot_sha256=plan.slot_sha256["Q0"], registered_arm_id=q0_arm_id,
                opening_ids=opening_ids,
            )
            for arm in peers:
                assert isinstance(code := arm["arm_code"], str)
                phase._insert(conn, phase._SLOTS, {
                    **scope, "arm_id": arm["arm_id"], "arm_code": code, "decision_slot_id": uuid4(),
                    "slot_policy_sha256": phase._named_digest(f"o26-source-{code}-slot-policy"),
                    "slot_sha256": plan.slot_sha256[code], "created_at": stamp,
                })
            decision_slot = conn.execute(_SLOT, {**portfolio, **scope}).scalar_one()
        else:
            assert opening_ids is not None
            stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime)
            portfolio = buy_fixture._seed_portfolio(
                conn, experiment, tenant, stamp, market, registered_arm_id=q0_arm_id, opening_ids=opening_ids,
            )
            buy_fixture._seed_opening_lots(
                conn, portfolio, opening_ids.lots, market.security_id, market.cutoff_at.date().isoformat(), stamp,
            )
            assert isinstance(window := market.window["execution_window_id"], str)
            scope = {**{key: unit[key] for key in phase._UNIT_KEY}, "execution_window_id": UUID(window)}
            slots = {}
            for arm in arms:
                assert isinstance(code := arm["arm_code"], str)
                slots[code] = {
                    **scope, "arm_id": arm["arm_id"], "arm_code": code, "decision_slot_id": uuid4(),
                    "slot_policy_sha256": phase._named_digest(f"o26-source-{code}-slot-policy"),
                    "slot_sha256": plan.slot_sha256[code], "created_at": stamp,
                }
            batch_fields: Row = {
                **{key: unit[key] for key in phase._BATCH_KEY}, "batch_cutoff_at": unit["created_at"],
                "execution_state": "OPEN", "ineligible_finalization_state": "DRAFT",
                "execution_row_version": 0, "ineligible_finalization_row_version": 0, "created_at": unit["created_at"],
            }
            mixed_templates.append((batch_fields, unit, slots))
            decision_slot = slots["Q0"]["decision_slot_id"]
        lineage = {**portfolio, **scope}
        pkeys = {key: policy[key] for key in original_scope._POLICY_KEY}
        if protected_execution_inputs:
            opening_time = stamp
        else:
            assert isinstance(policy_sealed_at := policy["sealed_at"], datetime)
            opening_time = wait_clock_after(conn, max(stamp, policy_sealed_at))
        assert isinstance(opening_time, datetime) and stamp <= opening_time
        operation_manifests = None
        if opening_ids is not None:
            funding_raw, opening_raw = read_typed_opening_manifests(conn, portfolio)
            operation_manifests = (
                opening_raw if wrong_economic_manifest == "ECONOMIC_GENESIS" else funding_raw,
                funding_raw if wrong_economic_manifest == "OPENING" else opening_raw,
            )
        seed_opening_for_portfolio(
            conn, portfolio, balance=1000, opening_time=opening_time,
            cash_account_id=None if opening_ids is None else opening_ids.cash,
            cash_transaction_id=None if opening_ids is None else opening_ids.cash_transaction,
            lot_transactions=None if opening_ids is None else tuple((entry.lot, entry.transaction) for entry in opening_ids.lots),
            opening_manifests=operation_manifests,
        )
        if observe_opening_lot:
            assert operation_manifests is not None and opening_ids is not None
            for entry in opening_ids.lots:
                economic._append(conn, portfolio, economic._OPENING, subject_kind="LOT", subject_id=entry.lot,
                                 overrides={"manifest": operation_manifests[1], "operation_time": opening_time})
        valuation = {k: unit[k] for k in ("valuation_snapshot_id", "valuation_snapshot_version", "valuation_snapshot_sha256")}
        keys = {**lineage, **pkeys, **valuation, "tenant": tenant, "decision_slot_id": decision_slot}
        assert conn.execute(_ABSENT, keys).one() == (0, 0, 0, 0)
    approve = approvals._approve

    def approve_non_quote(conn: Connection, scoped_tenant: UUID, config: str, source: dict[str, JsonValue]) -> None:
        """在实际配置中暂缺报价批准，保留其余来源的同一审核规则。"""
        if source["artifact_id"] != market.quote_source["artifact_id"]:
            approve(conn, scoped_tenant, config, source)

    if reference is None:
        with patch.context() as scoped:
            scoped.setattr(approvals, "_approve", approve_non_quote)
            _activate_buy_config(admin, tenant, market, _settlement_deadline_us(policy), scoped)
    return keys, market, plan, mark, reference


def _install_sources(conn: Connection) -> None:
    """在连接中安装固定的私有读取和摘要函数。原 BUY 身份或源码失配时抛异常。"""
    assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA
    before = parents._protected_routines(conn)
    for name, digest in _PINS:
        conn.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
    after = parents._protected_routines(conn)
    assert all(after.get(oid) == fingerprint for oid, fingerprint in before.items())
    assert conn.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA


def _stage_mixed_inputs(
    conn: Connection, source: Row, complete: Row, *, wrong_root: str | None = None,
    securities: tuple[UUID, UUID, UUID] | None = None, all_ineligible: bool = False,
    ineligible_reason: str = "MARK_QUOTE_MISSING", source_keys_by_security: dict[UUID, Row] | None = None,
    unit_and_slots: tuple[Row, dict[str, Row]] | None = None,
) -> tuple[Row, Row]:
    """在真实守卫下生出三个有原资格的合成单元。

    Args:
        conn: 隔离管理事务，已选择合成租户。
        source: 已在同一 Q10 下登记的单元和三槽，用作物理形状样例。
        complete: 原本已完成的同租户 Q13，用作批次形状样例。
        wrong_root: 首写时故意写错的单元根或槽根字段，正常用例省略。
        securities: 原 W01 中的实际合成证券，省略时独立生成。
        all_ineligible: 将三个成员全部按原入口转到不合格状态。
        ineligible_reason: 写入合成原资格决议的不合格原因。
        source_keys_by_security: 各证券独立首写的实际 Q03–Q08 父键。
        unit_and_slots: 使用未物化的 Q12 和槽位模板，省略时读取已持久化模板。
    Returns:
        新批次后两个单元的原生全键。
    Raises:
        AssertionError: 复制用行或物理状态错误。
        DBAPIError: 原相位、外键或 C13 拒绝候选行。
    """
    if unit_and_slots is None:
        source_unit = dict(conn.execute(_READ_UNIT, source).mappings().one())
        source_slots = {str(slot["arm_code"]): dict(slot) for slot in conn.execute(_READ_SLOTS, source).mappings()}
    else:
        source_unit, source_slots = unit_and_slots
    assert tuple(sorted(source_slots)) == tuple(sorted(o11._ARMS))
    identity = phase.snapshots._ids("decision_batch")
    unit_specs = ("INELIGIBLE",) * 3 if all_ineligible else ("ELIGIBLE", "ELIGIBLE", "INELIGIBLE")
    ineligible_count = unit_specs.count("INELIGIBLE")
    unit_manifest: list[JsonValue] = []
    slot_manifest: list[JsonValue] = []
    units: list[Row] = []
    slots: list[Row] = []
    for ordinal, eligibility in enumerate(unit_specs):
        unit_keys = phase.snapshots._ids("unit")
        security = uuid4() if securities is None else securities[ordinal]
        _seed_security(conn, security, "USD")
        evidence_keys = {} if source_keys_by_security is None else source_keys_by_security[security]
        unit: Row = {
            **source_unit, **evidence_keys, **identity, **unit_keys, "unit_ordinal": ordinal, "security_id": security,
            "candidate_id": uuid4(), "unit_state": "MATERIALIZED", "row_version": 0,
            "last_transition_source_kind": "INITIAL_MATERIALIZATION",
            "transition_source_manifest_sha256": phase._named_digest(f"mixed-unit-{ordinal}"),
            "eligibility_result": None, "ineligible_reason": None,
            **dict.fromkeys(o49._BATCH_ELIGIBILITY),
        }
        assert isinstance(unit_sha := unit["unit_sha256"], str)
        unit_manifest.append([ordinal, unit_sha])
        units.append(unit)
        if eligibility == "ELIGIBLE":
            for arm in o11._ARMS:
                digest = phase._named_digest(f"mixed-{unit_sha}-{arm}")
                slots.append({
                    **source_slots[arm], **{key: unit[key] for key in phase._UNIT_KEY},
                    "decision_slot_id": uuid4(), "slot_sha256": digest, "created_at": unit["created_at"],
                })
                slot_manifest.append([arm, digest])
    batch = {
        **complete, **identity, "expected_unit_count": len(units), "eligible_unit_count": len(units) - ineligible_count,
        "ineligible_unit_count": ineligible_count, "expected_slot_count": len(slots), "input_state": "MATERIALIZING",
        "input_row_version": 0, "ineligible_expected_treatment_count": ineligible_count * len(o11._ARMS),
        "ineligible_expected_proposal_line_count": ineligible_count * len(o11._ARMS),
        "unit_manifest_root_sha256": codec._domain_hash(o11._UNIT_DOMAIN, codec._canonical(unit_manifest)),
        "slot_manifest_root_sha256": codec._domain_hash(o11._SLOT_DOMAIN, codec._canonical(slot_manifest)),
    }
    if wrong_root is not None:
        batch[wrong_root] = phase._named_digest(f"invalid-{wrong_root}")
    phase._insert(conn, phase._BATCHES, batch)
    for unit, eligibility in zip(units, unit_specs, strict=True):
        phase._insert(conn, phase._UNITS, unit)
        phase._seed_unit_eligibility(conn, unit, eligibility, ineligible_reason=ineligible_reason)
    for slot in slots:
        phase._insert(conn, phase._SLOTS, slot)
    # C13 本身仅保护行状态。错误根用真实 CAS 保存，验证 O26 独立重算。
    stored = dict(conn.execute(o11._BATCH, batch).mappings().one())
    assert {key: stored[key] for key in batch} == batch
    assert batch_guard._write_projection(conn, batch, batch_guard._COMPLETE) == {**stored, **batch_guard._COMPLETE}
    return units[1], units[2]


def _verify_r21_opening_allocation(
    capture: RowMapping, mark: RowMapping, security: UUID, reference_minor: int,
    *, settlement_account: UUID | None = None,
) -> BaselineProgrammeResult:
    """将真实开仓、Q06 验证估值及参考价接入完整 R21/R20。

    Args:
        capture: O16 返回的已验证开仓、权重和费用。
        mark: 从独立 Q06 和原 Q02 报价验证后读取的估值。
        security: 本组合的实际合成证券。
        reference_minor: 同一组合的整数参考价。
        settlement_account: 已从原序开仓清单解析的现金账户，旧成交夹具省略。
    Returns:
        已核对的 NAV、请求数量和现金约束后的可行分配。
    Raises:
        AssertionError: 开仓来源、权重规范化、费用或分配错配。
    """
    cash = capture["cash"]
    account = UUID(cash["cash_account_id"])
    if settlement_account is not None:
        assert settlement_account == account
    currency = cash["currency"]
    [lot] = capture["lots"]
    assert UUID(lot["security_id"]) == security and lot["quantity"] == lot["settled_quantity"]
    balances = (CapturedCashBalance(account, currency, cash["balance_minor"], cash["reserved_minor"]),)
    lots = (CapturedPositionLot(
        UUID(lot["lot_id"]), security, currency, date.fromisoformat(lot["acquired_market_date"]),
        lot["settled_quantity"], 0, lot["reserved_quantity"],
    ),)
    fees = capture["fee_projection"]
    assert (fees["buy_fees"], fees["sell_fees"], fees["slippage_ppm"]) == ([], [], 0)
    schedule = FeeSchedule(currency, ())
    execution = ProgrammeExecutionTerms(
        ExecutionPrice(reference_minor, currency), int(capture["lot_size"]), schedule, schedule, 0,
    )
    eligibility = capture["unit"]["eligibility_result"]
    assert eligibility == "ELIGIBLE"
    units = (ProgrammeUnit(security, capture["target_weight_ppm"], eligibility, execution),)
    normalized: list[JsonValue] = [{"security_id": str(security), "target_weight_ppm": 1_000_000}]
    root = sha256(b"DAYU_BASELINE_TARGET_WEIGHT_PLAN_V1\0" + codec._canonical(normalized)).hexdigest()
    assert capture["normalized_weight_plan_sha256"] == root
    assert mark["security_id"] == security and mark["mark_currency"] == currency
    valuations = (ValuationMark(security, ExecutionPrice(int(mark["mark_price_minor"]), currency)),)
    result = allocate_nav_weight_baseline_v1(
        units, balances, lots, valuations, (),
        currency=currency, settlement_cash_account_id=settlement_account or account,
        expected_weight_plan_sha256=capture["normalized_weight_plan_sha256"],
    )
    assert result.nav_minor == 3000
    [target] = result.targets
    assert (target.economic_target_quantity, target.raw_settled_target_quantity) == (30, 30)
    [line] = result.allocation.lines
    assert (line.input.current_quantity, line.target_quantity, line.cash_ceiling_minor) == (10, 20, 1000)
    assert result.allocation.remaining_cash[0].available_minor == 0
    return result


def test_o16_and_o26_read_native_sources_before_baseline_and_proposal(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """经隔离管理及应用引擎验证完整输入、开仓和批准报价，失配时抛断言或数据库异常。"""
    admin, app = shadow_v6_candidate_pg
    keys, market, plan, mark_source, _ = _stage_preproposal(admin, monkeypatch)
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        _install_sources(conn)
        before = _read_economic_rows(conn, tenant, _ECONOMIC)
        active = conn.execute(_ACTIVE, keys).scalar_one()
        aggregate_identity = conn.execute(_O08_ARTIFACT, keys).one()
        assert isinstance(active, str)
        assert not any(_read_economic_rows(conn, tenant, _BASELINE_RELS).values())
    v6._assert_rejected(app, _O16, keys, "42501", "permission denied for function _read_o16_first_opening_sources_v1")
    v6._assert_rejected(app, _R21_MARK, keys, "42501", "permission denied for function _read_o16_r21_valuation_marks_v1")
    for endpoint, suffix in ((_OPENING, "opening"), (_POPULATION, "population")):
        v6._assert_rejected(app, endpoint, keys, "42501", f"permission denied for function _read_o26_eligible_{suffix}_v1")

    with pytest.raises(DBAPIError) as incomplete, admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        owner.execute(_POPULATION, keys).one()
    assert isinstance(incomplete.value.orig, CheckViolation)
    with admin.begin() as writer:
        batch = o11._complete_inputs(writer, keys)
        before_inputs = _read_economic_rows(writer, tenant, _INPUTS)

    with pytest.raises(DBAPIError) as unsupported, admin.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        owner.execute(_POPULATION, keys).one()
    assert isinstance(unsupported.value.orig, ActiveSqlTransaction)

    with pytest.raises(DBAPIError) as no_approval, admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        owner.execute(_O16, keys).one()
    assert isinstance(failure := no_approval.value.orig, CheckViolation)
    assert failure.diag.message_primary == "SHADOW_FILL_SOURCE_APPROVAL_INVALID"
    with admin.begin() as reviewer:
        v6._tenant(reviewer, keys)
        approvals._approve(reviewer, tenant, active, market.quote_source)

    # 审核记录 append-only，错误和缺失两个见证均须在基线首写之前拒绝。
    with pytest.raises(DBAPIError) as app_approval, app.begin() as outsider:
        v6._tenant(outsider, keys)
        approve_r21_mark(outsider, keys, mark_source)
    assert isinstance(app_approval.value.orig, InsufficientPrivilege)

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as fixture:
        v6._tenant(fixture, keys)
        for wrong_roster in (False, True):
            with pytest.raises(DBAPIError) as denied_mark, fixture.begin_nested():
                if wrong_roster:
                    approve_r21_mark(fixture, keys, mark_source, drift=True)
                fixture.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                fixture.execute(_R21_MARK, keys).one()
            assert isinstance(bad_mark := denied_mark.value.orig, CheckViolation)
            assert bad_mark.diag.message_primary == "O16_R21_VALUATION_SOURCE_INVALID"
        approve_r21_mark(fixture, keys, mark_source)
        before_marks = _read_economic_rows(fixture, tenant, _MARK_RELS)
        with pytest.raises(DBAPIError) as immutable_mark, fixture.begin_nested():
            fixture.execute(_DRIFT_MARK_VALUES, keys)
        assert isinstance(blocked_mark := immutable_mark.value.orig, CheckViolation)
        assert blocked_mark.diag.message_primary == "QUANT_STORAGE_PROFILE_VIOLATION"

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        capture = owner.execute(_O16, keys).mappings().one()
        assert capture["target_weight_ppm"] == 1_000_000
        assert capture["weight_document"]["strategy_weight_plan"] == [
            {"security_id": market.security_id.hex, "target_weight_ppm": 1_000_000},
        ]
        assert capture["weight_artifact"] in market.approvals
        assert capture["policy"]["policy_snapshot_sha256"] == keys["policy_snapshot_sha256"]
        assert (capture["policy_artifact"]["artifact_content_sha256"],
                capture["policy_artifact"]["producer_receipt_sha256"]) == aggregate_identity
        assert capture["fee_projection"]["currency_unit"]["currency"] == "USD"
        assert (capture["fill_reference_price_minor"], capture["lot_size"]) == (137, 1)
        assert capture["fill_reference_config_hash"] == active
        assert capture["fill_reference_knowledge_cutoff_at"] == market.cutoff_at
        assert capture["opening_commit"]["economic_commit_ordinal"] == 1
        assert capture["market_artifact"] == market.quote_source and capture["calendar_artifact"] == market.calendar
        assert capture["fill_reference_raw_bytes"] == b'{"fixture":"official-close"}'
        mark = owner.execute(_R21_MARK, keys).mappings().one()
        assert mark["raw_bytes"] == mark_source.raw and mark["market_artifact"] == mark_source.identity
        assert mark["market_artifact"] != capture["market_artifact"]
        assert mark["valuation_snapshot_sha256"] == keys["valuation_snapshot_sha256"]
        _verify_r21_opening_allocation(capture, mark, market.security_id, 100)
        with pytest.raises(DBAPIError) as missing_map, owner.begin_nested():
            owner.execute(_R21_SETTLEMENT, keys).one()
        assert isinstance(missing_source := missing_map.value.orig, CheckViolation)
        assert missing_source.diag.message_primary == "O16_OPENING_SETTLEMENT_SOURCE_INVALID"
        with pytest.raises(DBAPIError) as spliced, owner.begin_nested():
            owner.execute(_O16, {**keys, "portfolio_sha256": "f" * 64}).one()
        assert isinstance(spliced.value.orig, CheckViolation)

    with admin.begin() as writer:
        v6._tenant(writer, keys)
        assert not any(_read_economic_rows(writer, tenant, _BASELINE_RELS).values())
        assert _read_economic_rows(writer, tenant, _ECONOMIC) == before
        baseline_at = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(baseline_at, datetime) and capture["opening_at"] <= baseline_at
        with monkeypatch.context() as patch:
            patch.setattr(original_scope, "_STAMP", baseline_at)
            policy_keys = {key: keys[key] for key in original_scope._POLICY_KEY}
            baseline, _, _ = original_scope._seed_baseline_and_treatment(writer, keys, policy_keys, side="BUY")
        keys.update(baseline)
        assert writer.execute(_BASELINE_SEAL, keys).scalar_one() == baseline_at
    v6._assert_rejected(app, _MARKET, keys, "42501", "permission denied for function _read_o26_eligible_market_v1")

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as fixture:
        v6._tenant(fixture, keys)
        with pytest.raises(DBAPIError) as changed_echo, fixture.begin_nested():
            assert fixture.execute(_DRIFT_BASELINE_PRICE, keys).scalar_one() == 138
            fixture.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            assert fixture.execute(_O16, keys).mappings().one() == capture
            fixture.execute(_MARKET, keys).one()
        assert isinstance(wrong_echo := changed_echo.value.orig, CheckViolation)
        assert wrong_echo.diag.message_primary == "O26_ELIGIBLE_MARKET_SOURCE_INVALID"

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        population = owner.execute(_POPULATION, keys).mappings().one()
        opening = owner.execute(_OPENING, keys).mappings().one()
        quote = owner.execute(_MARKET, keys).mappings().one()
        assert owner.execute(_O16, keys).mappings().one() == capture
        assert owner.execute(_R21_MARK, keys).mappings().one() == mark
        assert quote["quote"] == capture["fill_reference_quote"]
        assert population["experiment"]["state"] == "RUNNING"
        assert population["batch"]["input_state"] == "INPUT_COMPLETE" and population["batch"]["execution_state"] == "OPEN"
        assert (population["batch"]["unit_manifest_root_sha256"], population["batch"]["slot_manifest_root_sha256"]) == (
            batch["unit_manifest_root_sha256"], batch["slot_manifest_root_sha256"],
        ) == plan.manifest_roots()
        assert (population["unit"]["unit_id"], population["unit"]["unit_sha256"], population["unit"]["unit_state"]) == (
            str(keys["unit_id"]), plan.unit_sha256, "ELIGIBLE",
        )
        assert [(slot["arm_code"], slot["slot_sha256"]) for slot in population["slots"]] == list(plan.slot_sha256.items())
        q0 = population["slots"][0]
        assert (q0["decision_slot_id"], q0["arm_id"]) == (str(keys["decision_slot_id"]), str(keys["arm_id"]))
        assert (opening["portfolio"]["portfolio_id"], opening["portfolio"]["head_economic_commit_ordinal"]) == (
            str(keys["portfolio_id"]), 1,
        )
        assert (opening["cash"]["balance_minor"], opening["cash"]["reserved_minor"]) == (1000, 0)
        [lot] = opening["lots"]
        assert (lot["security_id"], lot["quantity"], lot["settled_quantity"]) == (str(market.security_id), 10, 10)
        assert [receipt["economic_commit_ordinal"] for receipt in (opening["genesis"], opening["opening"])] == [0, 1]
        assert opening["portfolio"]["head_economic_commit_sha256"] == opening["opening"]["economic_commit_sha256"]
        assert opening["as_of_at"] == datetime.fromisoformat(opening["opening"]["created_at"])
        assert opening["as_of_at"] <= baseline_at
        assert all(datetime.fromisoformat(row["created_at"]) <= opening["as_of_at"]
                   for row in (opening["portfolio"], opening["cash"], lot))
        assert [row["economic_transaction_ordinal"] for row in opening["transactions"]] == [0, 1]
        assert [row["posting_ordinal"] for row in opening["postings"]] == [0, 1, 0, 1]
        assert (quote["reference_price_minor"], quote["lot_size"], quote["config_hash"]) == (137, 1, active)
        assert quote["market_artifact"] == market.quote_source
        assert isinstance(market_bytes := market.quote["inline_bytes"], bytes)
        [expected_quote] = loads(market_bytes)["quotes"]
        assert quote["quote"] == expected_quote and quote["quote_raw_bytes"] == b'{"fixture":"official-close"}'
        assert quote["quote_event_at"] == datetime.fromisoformat(expected_quote["event_at"])

        with pytest.raises(DBAPIError) as blocked, admin.begin() as observer:
            observer.execute(_LOCK_PORTFOLIO, keys).one()
        assert isinstance(blocked.value.orig, LockNotAvailable)
        for table, names in _INPUT_LOCKS:
            predicate = " AND ".join(f"{name}=:{name}" for name in names)
            lock = text(f"SELECT 1 FROM dayu_platform.{table} WHERE {predicate} FOR UPDATE NOWAIT")
            with pytest.raises(DBAPIError) as input_locked, admin.begin() as observer:
                observer.execute(lock, keys).one()
            assert isinstance(input_locked.value.orig, LockNotAvailable)
        for query, modified in (
            (_OPENING, {"portfolio_sha256": "f" * 64}),
            (_MARKET, {"baseline_line_sha256": "f" * 64}),
            (_POPULATION, {"unit_sha256": "f" * 64}),
            (_POPULATION, {"candidate_id": uuid4()}),
            (_POPULATION, {"decision_batch_sha256": "f" * 64}),
        ):
            with pytest.raises(DBAPIError) as refused, owner.begin_nested():
                owner.execute(query, {**keys, **modified}).one()
            assert isinstance(refused.value.orig, CheckViolation)

    with admin.begin() as fixture:
        v6._tenant(fixture, keys)
        actual_slot = dict(fixture.execute(_READ_SLOTS, keys).mappings().first() or {})
        assert actual_slot
        with pytest.raises(DBAPIError) as after_complete, fixture.begin_nested():
            phase._insert(fixture, phase._SLOTS, {**actual_slot, "decision_slot_id": uuid4()})
        assert isinstance(late_slot := after_complete.value.orig, CheckViolation)
        assert late_slot.diag.message_primary == "QUANT_PARENT_PHASE_INVALID"

    for drift_query, expected in ((_DRIFT_CASH, 1001), (_DRIFT_LOT_TIME, UUID(lot["lot_id"]))):
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as fixture:
            v6._tenant(fixture, keys)
            with pytest.raises(DBAPIError) as imbalanced, fixture.begin_nested():
                assert fixture.execute(drift_query, keys).scalar_one() == expected
                fixture.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                fixture.execute(_OPENING, keys).one()
            assert isinstance(drift := imbalanced.value.orig, CheckViolation)
            assert drift.diag.message_primary == "O26_ELIGIBLE_OPENING_SOURCE_INVALID"

    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.execute(_ABSENT, keys).one() == (0, 0, 0, 0)
        assert _read_economic_rows(observer, tenant, _ECONOMIC) == before
        assert _read_economic_rows(observer, tenant, _INPUTS) == before_inputs
        assert _read_economic_rows(observer, tenant, _MARK_RELS) == before_marks
        assert observer.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA

    with admin.begin() as writer:
        v6._tenant(writer, keys)
        accepted, ineligible = _stage_mixed_inputs(writer, keys, batch)
        mismatches = tuple(_stage_mixed_inputs(writer, keys, batch, wrong_root=field)[0]
                           for field in ("unit_manifest_root_sha256", "slot_manifest_root_sha256"))
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        actual = owner.execute(_POPULATION, accepted).mappings().one()
        assert (actual["batch"]["expected_unit_count"], actual["batch"]["expected_slot_count"]) == (3, 6)
        assert [(slot["arm_code"], slot["unit_id"]) for slot in actual["slots"]] == [
            (arm, str(accepted["unit_id"])) for arm in o11._ARMS
        ]
        for rejected in (ineligible, *mismatches):
            with pytest.raises(DBAPIError) as denied, owner.begin_nested():
                owner.execute(_POPULATION, rejected).one()
            assert isinstance(source_error := denied.value.orig, CheckViolation)
            assert source_error.diag.message_primary == "O26_ELIGIBLE_POPULATION_SOURCE_INVALID"


def test_o16_binds_every_c13_member_to_ordered_w01_and_qp(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用隔离数据库和合成入口验证完整 C13/W01/QP。顺序、资格或来源失配时抛异常。"""
    admin, app = shadow_v6_candidate_pg
    securities = UUID(int=1), UUID(int=2), UUID(int=3)
    weights = tuple(zip(securities, (500_000, 300_000, 0), strict=True))
    keys, _, _, _, _ = _stage_preproposal(admin, monkeypatch, security_weights=weights, lot_size=2)
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        batch = o11._complete_inputs(installer, keys)
        mixed, ineligible = _stage_mixed_inputs(installer, keys, batch, securities=securities)
        no_slots, _ = _stage_mixed_inputs(installer, keys, batch, securities=securities, all_ineligible=True)
        reordered, _ = _stage_mixed_inputs(installer, keys, batch,
                                            securities=(securities[0], securities[2], securities[1]))
        wrong_member, _ = _stage_mixed_inputs(installer, keys, batch,
                                               securities=(securities[0], securities[1], uuid4()))
        wrong_root, _ = _stage_mixed_inputs(installer, keys, batch, securities=securities,
                                            wrong_root="slot_manifest_root_sha256")
        relations = _INPUTS + _BASELINE_RELS + _ECONOMIC + ("dayu_platform.quant_artifacts",)
        before = _read_economic_rows(installer, tenant, relations)
    v6._assert_rejected(app, _O16_COHORT, {**mixed, "tenant": tenant}, "42501",
                        "permission denied for function _read_o16_baseline_cohort_v1")
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        cohort = owner.execute(_O16_COHORT, mixed).mappings().one()
        members = cohort["members"]
        assert [(v["unit_ordinal"], v["security_id"], v["eligibility_result"]) for v in members] == [
            (0, str(securities[0]), "ELIGIBLE"), (1, str(securities[1]), "ELIGIBLE"),
            (2, str(securities[2]), "INELIGIBLE"),
        ]
        assert members[2]["unit_id"] == str(ineligible["unit_id"])
        assert members[2]["ineligible_reason"] == "MARK_QUOTE_MISSING"
        assert all(members[2][field] is not None for field in o49._BATCH_ELIGIBILITY)
        assert [(slot["security_id"], slot["arm_code"]) for slot in cohort["slots"]] == [
            (str(security), arm) for security in securities[:2] for arm in o11._ARMS
        ]
        assert [(unit["ordinal"], unit["security_id"], unit["lot_size"])
                for unit in cohort["unit_policy_document"]["unit_policies"]] == [
            (ordinal, str(security), 2) for ordinal, security in enumerate(securities)
        ]
        assert cohort["weight_document"]["strategy_weight_plan"] == [
            {"security_id": security.hex, "target_weight_ppm": weight} for security, weight in weights
        ]
        normalized: list[JsonValue] = [{"security_id": str(security), "target_weight_ppm": weight}
                                       for security, weight in weights]
        assert cohort["normalized_weight_plan_sha256"] == codec._domain_hash(
            "DAYU_BASELINE_TARGET_WEIGHT_PLAN_V1", codec._canonical(normalized),
        )
        other = owner.execute(_O16_COHORT, reordered).mappings().one()
        assert [member["security_id"] for member in other["members"]] == [
            str(security) for security in (securities[0], securities[2], securities[1])
        ]
        assert other["weight_document"] == cohort["weight_document"]
        assert other["unit_policy_document"] == cohort["unit_policy_document"]
        assert other["normalized_weight_plan_sha256"] == cohort["normalized_weight_plan_sha256"]
        all_rejected = owner.execute(_O16_COHORT, no_slots).mappings().one()
        assert all_rejected["slots"] == []
        assert [member["eligibility_result"] for member in all_rejected["members"]] == ["INELIGIBLE"] * len(securities)
        assert all_rejected["unit_policy_document"] == cohort["unit_policy_document"]
        for source, expected in (
            (keys, "O16_BASELINE_COHORT_INVALID"), (wrong_member, "O16_BASELINE_COHORT_INVALID"),
            (wrong_root, "O26_ELIGIBLE_POPULATION_SOURCE_INVALID"),
        ):
            with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
                owner.execute(_O16_COHORT, source).one()
            assert isinstance(failure := rejected.value.orig, CheckViolation)
            assert failure.diag.message_primary == expected
    with admin.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == before


_MixedCohortMode = Literal[
    "plan", "publish", "treatment", "eligible-treatment", "proposal",
    "fallback-proposal", "cancelled-buy-proposal", "cancelled-sell-proposal", "risk", "member-request",
    "member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell",
    "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "citation-rejected-buy-outcome", "citation-rejected-buy-outcome-actual-v9", "cancelled-buy-batch",
    "cancelled-sell-batch", "assessed-buy", "a2-baseline-buy", "fallback-buy", "fallback-a2-buy", "peer-cap",
    "member-sell", "authorized-sell", "fallback-sell",
]


@pytest.mark.parametrize("mode", ("plan", "publish", "treatment", "eligible-treatment", "proposal", "fallback-proposal", "cancelled-buy-proposal", "cancelled-sell-proposal", "risk", "member-request", "member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "citation-rejected-buy-outcome", "citation-rejected-buy-outcome-actual-v9", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy", "peer-cap", "member-sell", "authorized-sell", "fallback-sell", "a2-baseline-buy"))
def test_o16_assembles_market_evidence_for_complete_mixed_cohort(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    mode: _MixedCohortMode,
) -> None:
    """经隔离原生快照验证完整混合批、发布与处理。父链、覆盖或顺序失配时抛异常。"""
    a2_baseline_buy = mode == "a2-baseline-buy"
    baseline = (
        "installed_research_pg"
        if a2_baseline_buy or mode in ("citation-rejected-buy-outcome", "citation-rejected-buy-outcome-actual-v9")
        else "shadow_v6_candidate_pg"
    )
    engines = request.getfixturevalue(baseline)
    assert type(engines) is tuple and len(engines) == 2
    admin, app = engines
    assert isinstance(admin, Engine) and isinstance(app, Engine)
    verify_mixed_cohort_in_database(admin, app, monkeypatch, tmp_path, mode, research_cli_installed=a2_baseline_buy)


def verify_mixed_cohort_in_database(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    mode: _MixedCohortMode, *, research_cli_installed: bool = False,
) -> None:
    """在指定隔离库核对真实混排经济与产物。

    Args:
        admin: 专用隔离库的管理引擎。
        app: 同库的受限应用引擎。
        monkeypatch: 控制合成市场输入、故障点与 CLI 环境。
        tmp_path: 隔离 worker 临时工作根。
        mode: 原混合批路径；citation 模式使用真实 CLI 已装库。
        research_cli_installed: 当前库已通过原研究安装 CLI 建立研究和结算入口。
    Returns:
        无。
    Raises:
        AssertionError: 合成父链、覆盖或顺序失配。
        DBAPIError: 原生装配或业务入口拒绝。
    """
    actual_v9 = mode == "citation-rejected-buy-outcome-actual-v9"
    citation_case = actual_v9 or mode == "citation-rejected-buy-outcome"
    independent_install = research_cli_installed or citation_case
    a2_baseline_buy = mode == "a2-baseline-buy"
    if a2_baseline_buy:
        assert research_cli_installed
        mode = "assessed-buy"
    native_proof = _read_mixed_native_baseline(admin, app) if actual_v9 else None
    rejected_payload: rejected_assessment.RejectedPayload = "empty"
    if citation_case:
        rejected_payload = "citation-digest"
        mode = "rejected-buy-outcome"
    all_portfolios = mode != "plan"
    protected_mode = mode in ("member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy", "peer-cap", "member-sell", "authorized-sell", "fallback-sell")
    securities = UUID(int=1), UUID(int=2), UUID(int=3)
    semantic_order = securities[1], securities[0], securities[2]
    weights = tuple(zip(securities, (0, 300_000, 0), strict=True))
    held_sell = OpeningLot(uuid4(), uuid4(), quantity=10, security_id=securities[0])
    held_ineligible = OpeningLot(uuid4(), uuid4(), quantity=5, security_id=securities[2])
    fees: tuple[JsonValue, ...] = ({
        "component_key": "commission", "notional_rate": {"numerator": 0, "denominator": 1},
        "quantity_rate": {"numerator": 0, "denominator": 1}, "fixed_minor": 207,
        "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
    },)
    mixed_templates: list[tuple[Row, Row, dict[str, Row]]] | None = [] if mode in ("costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch") else None
    keys, first_market, _, first_mark, first_ref = _stage_preproposal(
        admin, monkeypatch, security_weights=weights, forward_reference=True, lot_size=2,
        opening_lots=(held_sell, held_ineligible), observe_opening_lot=True, sell_fees=fees,
        prior_close_minor=137 if protected_mode else 100,
        protected_execution_inputs=protected_mode, mixed_templates=mixed_templates, system_auth_installed=independent_install,
        brief_threshold_rules=(brief_policy._RULES[0],) if actual_v9 else None,
        next_open_lead=timedelta(minutes=7) if mode in ("settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy") else None,
    )
    assert first_ref is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as reader:
        v6._tenant(reader, keys)
        policy = dict(reader.execute(text("""
            SELECT * FROM dayu_platform.quant_policy_snapshots
            WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                = (:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
        """), keys).mappings().one())
    quotes = {securities[0]: (first_market, first_mark, first_ref)}
    for security in securities[1:]:
        market = prepare_native_buy_market(
            admin, policy, security_id=security, quote_price_minor=200 if mode in ("authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy") and security==securities[1] else None,
        )
        quotes[security] = (
            market, stage_r21_market_mark(admin, market),
            stage_r21_prior_close(admin, market, price_minor=200, absent=security==securities[-1]),
        )
    if mode=="member-request":
        _activate_buy_config(admin, tenant, quotes[securities[1]][0], _settlement_deadline_us(policy), monkeypatch)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        if mixed_templates is None:
            template = o11._complete_inputs(installer, keys)
            unit_and_slots = None
        else:
            (template, source_unit, source_slots), = mixed_templates
            unit_and_slots = (source_unit, source_slots)
        parent_keys: dict[UUID, Row] = {}
        for security, (market, mark, ref) in quotes.items():
            stamp = installer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime)
            parent_keys[security] = {
                **policy_parents._seed_unit_evidence_parents(
                    installer, market.quote, tenant, security, "USD", stamp,
                    quote_knowledge=policy_parents._quote_knowledge(policy, market.quote),
                    assessment_funding=None, retained_evidence=None, valuation_selection=mark.values,
                    reference_selection=(ref.artifact, ref.manifest),
                ),
                "created_at": stamp,
            }
        batch, absent = _stage_mixed_inputs(
            installer, keys, template, securities=semantic_order, source_keys_by_security=parent_keys,
            ineligible_reason="REFERENCE_QUOTE_MISSING", unit_and_slots=unit_and_slots,
        )
        scope = {**keys, **batch, "tenant": tenant, "arm": "Q0"}
        enrolled: dict[UUID, Row] = {}
        for security, (_, mark, ref) in quotes.items():
            unit = dict(installer.execute(text("""
                SELECT * FROM dayu_platform.quant_experiment_units
                WHERE (tenant_id,decision_batch_id,decision_batch_version,decision_batch_sha256,security_id)
                    = (:tenant_id,:decision_batch_id,:decision_batch_version,:decision_batch_sha256,:security)
            """), {**scope, "security": security}).mappings().one())
            enrolled[security] = unit
            approve_r21_mark(installer, unit, mark)
            if security != securities[-1]:
                approve_r21_prior_close(installer, unit, ref)
        crossed = None
        if mixed_templates is None:
            crossed, _ = _stage_mixed_inputs(
                installer, keys, template, securities=semantic_order,
                source_keys_by_security={**parent_keys, securities[2]: parent_keys[securities[0]]},
                ineligible_reason="REFERENCE_QUOTE_MISSING",
            )
        outside = OpeningLot(uuid4(), uuid4(), security_id=uuid4())
        assert outside.security_id is not None
        _seed_security(installer, outside.security_id, "USD")
        portfolios = {"Q0": keys}
        funding = read_typed_funding_identity(installer, keys) if protected_mode else None
        for arm, quantity in (("A1", 4), ("A2", 8)) if all_portfolios else (("A1", 0),):
            peer_lots = (OpeningLot(uuid4(), uuid4(), quantity=quantity, security_id=securities[0]),) if all_portfolios else (outside,)
            if funding is not None:
                peer_lots = tuple(replace(entry, lot=uuid4(), transaction=uuid4()) for entry in (held_sell, held_ineligible))
            ids = OpeningResourceIds(uuid4(), uuid4(), peer_lots)
            arm_id = installer.execute(text("""
                SELECT arm_id FROM dayu_platform.quant_experiment_arms
                WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_code)
                    = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:arm)
            """), {**keys, "arm": arm}).scalar_one()
            stamp = keys["created_at"] if funding is not None else installer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime)
            peer = buy_fixture._seed_portfolio(
                installer, keys, tenant, stamp, first_market, registered_arm_id=arm_id, registered_arm_code=arm,
                opening_ids=ids, shared_funding=funding,
            )
            buy_fixture._seed_opening_lots(installer, peer, ids.lots, first_market.security_id,
                                          first_market.cutoff_at.date().isoformat(), stamp)
            manifests = read_typed_opening_manifests(installer, peer)
            opening_at = stamp if funding is not None else installer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(opening_at, datetime)
            seed_opening_for_portfolio(
                installer, peer, balance=1000, opening_time=opening_at, cash_account_id=ids.cash,
                cash_transaction_id=ids.cash_transaction,
                lot_transactions=tuple((lot.lot, lot.transaction) for lot in ids.lots),
                opening_manifests=manifests,
            )
            if all_portfolios:
                for lot in ids.lots:
                    economic._append(installer, peer, economic._OPENING, subject_kind="LOT", subject_id=lot.lot,
                                     overrides={"manifest": manifests[1], "operation_time": opening_at})
            portfolios[arm] = peer
        if funding is not None:
            for portfolio in portfolios.values():
                with pytest.raises(DBAPIError) as unapproved, installer.begin_nested():
                    installer.execute(text("""
                        SELECT dayu_platform._ledger_opening_plan_v2(:tenant_id,:portfolio_id,:portfolio_version)
                    """), portfolio).one()
                assert isinstance(failure := unapproved.value.orig, CheckViolation)
                assert failure.diag.message_primary == "PG_RETAINED_RESOURCE_CLOSURE_INVALID"
                assert failure.diag.message_detail == _FUNDING_AUTH_MISSING
        before = _read_economic_rows(installer, tenant, _INPUTS + _ECONOMIC + _BASELINE_RELS)
    v6._assert_rejected(app, _O16_COHORT_MARKET, scope, "42501",
                        "permission denied for function _read_o16_cohort_market_evidence_v1")
    v6._assert_rejected(app, _O16_COHORT_PLAN, scope, "42501",
                        "permission denied for function _plan_staged_o16_cohort_opening_v1")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as owner:
        v6._tenant(owner, scope)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as unreviewed, owner.begin_nested():
            owner.execute(_O16_COHORT_MARKET, scope).one()
        assert isinstance(failure := unreviewed.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_R21_REFERENCE_SOURCE_INVALID"
    with admin.begin() as reviewer:
        v6._tenant(reviewer, scope)
        approve_r21_prior_close(reviewer, absent, quotes[securities[-1]][2])
    cancelled_binding: Row | None = None
    if mode in ("cancelled-buy-proposal", "cancelled-sell-proposal", "cancelled-buy-batch", "cancelled-sell-batch"):
        cancelled_security = securities[0] if mode in ("cancelled-sell-proposal", "cancelled-sell-batch") else securities[1]
        with admin.begin() as installer:
            research.install_fixture_research_routines(installer)
        with system.staged_system_engine(admin) as executor:
            cancelled_binding = cost_cuts.late.stage_cancelled_primary_for_unit(
                admin, app, executor, {**enrolled[cancelled_security], "tenant": tenant}, monkeypatch,
            )
    if mode in ("treatment", "eligible-treatment", "proposal", "fallback-proposal", "cancelled-buy-proposal", "cancelled-sell-proposal", "risk", "member-request", "member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy", "peer-cap", "member-sell", "authorized-sell", "fallback-sell"):
        with rr.begin() as owner:
            v6._tenant(owner, scope)
            owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            issued = owner.execute(_MATERIALIZE_O16_COHORT, scope).mappings().all()
            assert [(batch["arm_code"], batch["state"], batch["expected_line_count"]) for batch in issued] == [
                (arm, "SEALED", 3) for arm in o11._ARMS
            ]
        _verify_o49_on_published_o16(
            admin, app, monkeypatch, tenant, {**absent, "tenant": tenant},
            None if crossed is None else {**crossed, "tenant": tenant},
            shared_opening=protected_mode,
        )
        if mode in ("eligible-treatment", "proposal", "fallback-proposal", "cancelled-buy-proposal", "cancelled-sell-proposal", "risk", "member-request", "member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy", "peer-cap", "member-sell", "authorized-sell", "fallback-sell"):
            if mode == "rejected-buy-outcome" and not independent_install:
                install_native_settlement_job_routines(admin)
            with admin.begin() as installer:
                name, digest = _O29_SQL
                installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
                if cancelled_binding is None and not independent_install:
                    research.install_fixture_research_routines(installer)
                if mode == "rejected-buy-outcome" and not independent_install:
                    cost_cuts.late.no_send.install_research_owner_coinstall_fixture(installer)
                    rejected_assessment.install_assessment_rejection(installer)
            first_decision: AssessmentDecisionV1 | None = (
                AssessmentDecisionV1.ABSTAIN if mode in ("fallback-proposal", "fallback-buy", "fallback-a2-buy", "fallback-buy-outcome", "rejected-buy-outcome")
                else AssessmentDecisionV1.CAUTION
            )
            second_decision: AssessmentDecisionV1 | None = (
                AssessmentDecisionV1.ABSTAIN if mode in ("fallback-sell", "fallback-outcome") else AssessmentDecisionV1.REJECT
            )
            if a2_baseline_buy:
                first_decision = AssessmentDecisionV1.SUPPORT
            elif mode in ("cancelled-buy-proposal", "cancelled-buy-batch", "rejected-buy-outcome"):
                first_decision = None
            elif mode in ("cancelled-sell-proposal", "cancelled-sell-batch"):
                second_decision = None
            treatments = [
                _verify_o29_on_published_o16(
                    admin, app, monkeypatch, tenant, {**enrolled[security], "tenant": tenant}, quotes[security][2], decision,
                    shared_opening=protected_mode, cancelled_binding=cancelled_binding if decision is None else None,
                    native_billing=mode == "rejected-buy-outcome" or (
                        mode in ("cancelled-buy-batch", "cancelled-sell-batch") and decision is not None
                    ),
                    rejected_payload=rejected_payload if mode == "rejected-buy-outcome" and decision is None else None,
                    native_accepted=a2_baseline_buy or (mode == "rejected-buy-outcome" and decision is not None),
                    research_cli_workspace=tmp_path / str(security), native_proof=native_proof,
                )
                for security, decision in zip(semantic_order[:2], (first_decision, second_decision),
                                              strict=True)
            ]
            if mode in ("proposal", "fallback-proposal", "cancelled-buy-proposal", "cancelled-sell-proposal", "risk", "member-request", "member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy", "peer-cap", "member-sell", "authorized-sell", "fallback-sell"):
                _verify_mixed_o26_o27(
                    admin, app, monkeypatch, tenant, scope, list(issued), {**absent, "tenant": tenant}, mode=mode,
                    execution_config=(
                        (quotes[securities[1]][0] if mode in ("member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy") else first_market, _settlement_deadline_us(policy))
                        if protected_mode else None
                    ),
                    sibling_sell_market=first_market if mode in ("costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch") else None,
                    settlement_cli_workspace=tmp_path / "settlement" if independent_install else None,
                    native_proof=native_proof, treatments=treatments, original_policy=policy,
                    a2_baseline_buy=a2_baseline_buy,
                )
            else:
                _verify_o29_after_c13_freeze(admin, tenant, scope, treatments)
        return
    with rr.begin() as owner:
        v6._tenant(owner, scope)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        q0, a1, a2 = [owner.execute(_O16_COHORT_MARKET, {**scope, "arm": arm}).mappings().one() for arm in o11._ARMS]
        assert owner.execute(_O16_COHORT_MARKET, scope).mappings().one() == q0
        assert [unit["ordinal"] for unit in q0["units"]] == [0, 1, 2]
        assert [unit["reference_price_minor"] for unit in q0["units"]] == [200, 100, None]
        assert q0["input_snapshot_sources"]["declared_count"] == 9
        assert q0["market_sources"] == a1["market_sources"] == a2["market_sources"]
        assert q0["input_snapshot_sources"] == a1["input_snapshot_sources"] == a2["input_snapshot_sources"]
        for expected, left, middle, right in zip(semantic_order, q0["units"], a1["units"], a2["units"], strict=True):
            assert _physical_column(left["unit"], "unit_id") == str(enrolled[expected]["unit_id"])
            assert left["lot_size"] == 2 and left["mark"]["source"] == quotes[expected][1].identity
            assert left["source_population"]["evidence_bundle"][0] == str(enrolled[expected]["evidence_bundle_id"])
            if expected==securities[-1]:
                assert left == middle == right
                assert left["slot_id"] is None and left["reference"] == {"kind": "NONE"}
                assert left["reference_observation"]["kind"] == "MISSING"
                assert _physical_column(left["unit"], "unit_id") == str(absent["unit_id"])
            else:
                slots = {slot["arm_code"]: slot for slot in owner.execute(_READ_SLOTS, enrolled[expected]).mappings()}
                assert left["slot_id"] == str(slots["Q0"]["decision_slot_id"])
                assert middle["slot_id"] == str(slots["A1"]["decision_slot_id"])
                assert right["slot_id"] == str(slots["A2"]["decision_slot_id"])
                assert left["reference"]["kind"] == "VALUE"
        plan = owner.execute(_O16_COHORT_PLAN, scope).mappings().one()
        assert owner.execute(_O16_COHORT_PLAN, scope).mappings().one() == plan
        assert (plan["derived_nav_minor"], plan["available_cash_minor"], plan["remaining_cash_minor"]) == (4000, 1000, 393)
        assert plan["market_sources"] == q0["market_sources"]
        assert plan["input_snapshot_sources"] == q0["input_snapshot_sources"]
        assert [(line["ordinal"], line["side"], line["raw_settled_target_quantity"], line["baseline_target_quantity"],
                 line["delta_quantity"], line["required_cash_minor"], line["no_trade_reason"])
                for line in plan["units"]] == [
            (0, "BUY", 6, 2, 2, 400, None),
            (1, "SELL", 0, 0, -10, 207, None),
            (2, "HOLD", None, 5, 0, 0, "UNIT_INELIGIBLE"),
        ]
        assert _physical_column(plan["units"][1]["selected_sell_lot"]["lot"], "lot_id") == str(held_sell.lot)
        assert plan["units"][2]["reference_price_minor"] is None
        account = plan["settlement_cash_account_id"]
        zero = FeeRate(0, 1)
        buy_fees = FeeSchedule("USD", ())
        sell_fees = FeeSchedule("USD", (FeeComponent("commission", zero, zero, 207, 0, None),))
        programme = (
            ProgrammeUnit(securities[1], 300_000, "ELIGIBLE", ProgrammeExecutionTerms(
                ExecutionPrice(200, "USD"), 2, buy_fees, sell_fees, 0,
            )),
            ProgrammeUnit(securities[0], 0, "ELIGIBLE", ProgrammeExecutionTerms(
                ExecutionPrice(100, "USD"), 2, buy_fees, sell_fees, 0,
            )),
            ProgrammeUnit(securities[2], 0, "INELIGIBLE", None),
        )
        held = tuple(CapturedPositionLot(
            lot.lot, security, "USD", first_market.cutoff_at.date(), lot.quantity, 0, 0,
        ) for lot, security in ((held_sell, securities[0]), (held_ineligible, securities[2])))
        oracle = allocate_nav_weight_baseline_v1(
            programme, (CapturedCashBalance(account, "USD", 1000, 0),), held,
            tuple(ValuationMark(lot.security_id, ExecutionPrice(200, "USD")) for lot in held), (),
            currency="USD", settlement_cash_account_id=account,
            expected_weight_plan_sha256=weight_plan_sha256_v1(programme),
        )
        assert plan["derived_nav_minor"] == oracle.nav_minor
        assert plan["remaining_cash_minor"] == oracle.allocation.remaining_cash[0].available_minor
        for line, target, expected in zip(plan["units"], oracle.targets, oracle.allocation.lines, strict=True):
            assert (line["raw_settled_target_quantity"], line["baseline_target_quantity"], line["required_cash_minor"]) == (
                target.raw_settled_target_quantity, expected.target_quantity, expected.cash_ceiling_minor,
            )
        with pytest.raises(DBAPIError) as wrong_arm, owner.begin_nested():
            owner.execute(_O16_COHORT_PLAN, {**scope, "arm": "A2"}).one()
        assert isinstance(failure := wrong_arm.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O26_ELIGIBLE_OPENING_SOURCE_INVALID"
        if not all_portfolios:
            with pytest.raises(DBAPIError) as missing_mark, owner.begin_nested():
                owner.execute(_O16_COHORT_PLAN, {**scope, **portfolios["A1"], "arm": "A1"}).one()
            assert isinstance(failure := missing_mark.value.orig, CheckViolation)
            assert failure.diag.message_primary == "O16_COHORT_OPENING_PLAN_INVALID"
        assert crossed is not None
        with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
            owner.execute(_O16_COHORT_MARKET, {**crossed, "arm": "Q0"}).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_R21_REFERENCE_SOURCE_INVALID"
    with admin.begin() as verifier:
        assert _read_economic_rows(verifier, tenant, _INPUTS + _ECONOMIC + _BASELINE_RELS) == before
    if mode == "publish":
        _verify_o16_mixed_cohort_publication(rr, app, monkeypatch, tenant, scope, portfolios)


@dataclass
class _MixedNativeProof:
    """在真实 CLI 安装后记录原数据库、权限及两个 Worker 的证据。"""

    database: tuple[int, str, str]
    admin_pid: int
    app_pid: int
    admin_role: int
    routine_definitions: tuple[str, ...]
    research: list[tuple[Row, Row, bytes, str, str]]


def _mixed_routine_definitions(conn: Connection, *, installed: bool) -> tuple[str, ...]:
    """核查原 O15 例程和计划批准的 O44 版本，保留原定义外壳。"""
    from tests.integration.investment import test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5 as coinstall

    assert conn.execute(coinstall._GUARDS).all() == [
        (name, "w", False, True, "true", "false", True) for name in coinstall._GUARD_TABLES
    ]
    rows = tuple(conn.execute(settlement._READ_ORIGINAL).scalars())
    assert len(rows) == 5
    definitions = tuple(str(definition) for definition in rows)
    first, *rest = definitions
    assert first.startswith(f"CREATE OR REPLACE FUNCTION dayu_platform.{o44._APPEND}(")
    archived = o44._archived_sql(o15._NATIVE, o15._NATIVE_SHA).decode()
    source = codec._pinned(codec._SUCCESSOR, codec._SUCCESSOR_SHA).decode() if installed else archived
    body, *access = conn.execute(coinstall._ROUTINE, {"signature": o44._APPEND_SIGNATURE}).one()
    assert body == coinstall._frozen_body(source, o44._APPEND) and first.count(body) == 1
    assert access == [True, o44._OWNER, False, False, False, False]
    if installed:
        planner, *access = conn.execute(coinstall._ROUTINE, {"signature": coinstall._O44_PLANNER}).one()
        assert planner == coinstall._frozen_body(source, codec._PLANNER)
        assert access == [True, o44._OWNER, False, False, False, False]
        writer, *_ = conn.execute(coinstall._ROUTINE, {"signature": f"dayu_platform.{o15._O15}(uuid,uuid)"}).one()
        assert writer == coinstall._frozen_body(archived, o15._O15)
        assert writer.index("lr:=dayu_platform._append_shadow_projection_receipt_v1_internal(") < writer.index(
            "UPDATE dayu_platform.shadow_portfolios",
        )
    prefix, _, suffix = first.partition(body)
    return prefix, suffix, *rest


def _read_mixed_native_baseline(admin: Engine, app: Engine) -> _MixedNativeProof:
    """在 fixture lanes 前用两个物理登录验证原 CLI 安装属同一真实数据库。"""
    from tests.integration.investment import test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5 as coinstall

    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        oid, name, version, pid, role = conn.execute(coinstall._IDENTITY).one()
        assert isinstance(oid, int) and isinstance(name, str) and isinstance(version, str)
        assert isinstance(pid, int) and isinstance(role, int)
        assert name == admin.url.database == app.url.database and version == "160014"
        routines = _mixed_routine_definitions(conn, installed=False)
    with app.begin() as conn:
        app_oid, app_name, app_version, app_pid, app_role = conn.execute(coinstall._IDENTITY).one()
        assert (app_oid, app_name, app_version) == (oid, name, version)
        assert isinstance(app_pid, int) and app_pid != pid and app_role != role
        assert conn.exec_driver_sql("SELECT current_user").scalar_one() == "dayu_platform_app"
    return _MixedNativeProof((oid, name, version), pid, app_pid, role, routines, [])


def _assert_mixed_native_baseline(conn: Connection, proof: _MixedNativeProof) -> None:
    """在新的只读物理连接对回同库身份、原守卫及经济写入者。"""
    from tests.integration.investment import test_b0_f0_parent_lock_coinstalled_research_deadline_and_b5 as coinstall

    oid, name, version, pid, role = conn.execute(coinstall._IDENTITY).one()
    assert (oid, name, version) == proof.database and role == proof.admin_role
    assert pid not in (proof.admin_pid, proof.app_pid)
    assert _mixed_routine_definitions(conn, installed=True) == proof.routine_definitions


def _assert_mixed_worker_effects(
    conn: Connection, proof: _MixedNativeProof, treatments: list[tuple[Row, list[Row]]], costs: tuple[Row, ...],
) -> None:
    """用两条 Worker 持久回执绑定原评估、各臂 Q65 与实际成交。"""
    assert len(proof.research) == len(treatments) == 2
    source_identity = ("invocation_id", "invocation_version", "intent_sha256")
    assert [tuple(keys[field] for field in source_identity) for keys, *_ in proof.research] == [
        tuple(paid[field] for field in source_identity) for paid in costs[1::2]
    ]
    for ordinal, ((keys, receipt, raw, envelope_sha, usage_sha), (unit, arms)) in enumerate(
        zip(proof.research, treatments, strict=True),
    ):
        v6._tenant(conn, keys)
        is_sell = ordinal == 1
        stored = conn.execute(text("""
            SELECT r.*,b.binding_id,b.binding_sha256,b.assessment_present,b.failure_code,
                   e.assessment_execution_evidence_id,e.evidence_sha256,e.evidence_state,
                   e.consumption_disposition AS evidence_disposition,e.raw_result_sha256,a.decision
            FROM dayu_platform.agent_research_invocations i
            JOIN dayu_platform.agent_research_invocation_results r
                USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            JOIN dayu_platform.unit_primary_treatment_bindings b
                USING (tenant_id,invocation_id,invocation_version,intent_sha256)
            JOIN dayu_platform.agent_assessment_execution_evidence e
              ON (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256,
                  e.assessment_execution_evidence_id,e.evidence_version,e.evidence_sha256,e.evidence_state,e.consumption_disposition)
               = (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,
                  b.assessment_execution_evidence_id,b.evidence_version,b.evidence_sha256,b.evidence_state,b.consumption_disposition)
            LEFT JOIN dayu_platform.agent_assessments a
              ON (a.tenant_id,a.invocation_id,a.invocation_version,a.intent_sha256,a.assessment_execution_evidence_id,
                  a.evidence_version,a.evidence_sha256,a.assessment_id,a.assessment_version,a.assessment_sha256)
               = (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.assessment_execution_evidence_id,
                  b.evidence_version,b.evidence_sha256,b.assessment_id,b.assessment_version,b.assessment_sha256)
            WHERE (i.tenant_id,i.job_run_id,i.unit_id,i.unit_version,i.unit_sha256)
                =(:tenant_id,:job_run_id,:unit_id,:unit_version,:unit_sha256)
              AND i.role='PRIMARY'
              AND (r.result_id,r.result_version,r.result_sha256)=(e.result_id,e.result_version,e.result_sha256)
        """), {**unit, **keys}).mappings().one()
        assert tuple(stored[field] for field in source_identity) == tuple(keys[field] for field in source_identity)
        assert (stored["generic_envelope_sha256"], stored["usage_observation_sha256"]) == (envelope_sha, usage_sha)
        assert research._durable_raw(conn, dict(stored)) == raw
        assert stored["raw_result_sha256"] == sha256(raw).hexdigest()
        assert (stored["evidence_state"], stored["evidence_disposition"], stored["assessment_present"],
                stored["decision"]) == (("VALIDATED", "USABLE", True, "REJECT") if is_sell else (
            "OUTPUT_REJECTED", "USABLE", False, None,
        ))
        assert receipt == {
            "source_job_id": str(keys["job_run_id"]), "result_id": str(stored["result_id"]),
            "result_version": stored["result_version"], "result_sha256": stored["result_sha256"],
            "binding_id": str(stored["binding_id"]), "binding_sha256": stored["binding_sha256"],
            "assessment_execution_evidence_id": str(stored["assessment_execution_evidence_id"]),
            "evidence_sha256": stored["evidence_sha256"], "rejection_code": stored["failure_code"],
        }
        saved, = conn.execute(text("""
            SELECT r.outcome,r.result_bytes
            FROM dayu_platform.job_attempt_receipts r
            JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
            JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
            WHERE (j.tenant_id,d.job_type,j.idempotency_key)
                =(:tenant_id,'investment.shadow.research.continue.v1',:continuation_key)
        """), {**keys, "continuation_key": f"shadow-research-continuation:{keys['job_run_id']}"}).all()
        assert saved.outcome == "succeeded" and isinstance(saved.result_bytes, bytes)
        assert loads(saved.result_bytes) == receipt
        _assert_mixed_worker_fill_lines(conn, unit, arms, stored, sell=is_sell)


def _assert_mixed_worker_fill_lines(
    conn: Connection, unit: Row, expected_lines: list[Row], evidence: RowMapping, *, sell: bool,
) -> None:
    """核对 Q65、提案成员、风险裁决和实际成交的完整有序键。"""
    retained = conn.execute(text("""
        SELECT * FROM dayu_platform.treatment_lines
        WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
               decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
               :decision_batch_id,:decision_batch_version,:decision_batch_sha256,:unit_id,:unit_version,:unit_sha256)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],arm_code::text)
    """), unit).mappings()
    assert [dict(row) for row in retained] == expected_lines
    for index, line in enumerate(expected_lines):
        if index == 0:
            assert line["primary_invocation_id"] is None and line["assessment_execution_evidence_id"] is None
        else:
            assert line["primary_invocation_id"] == evidence["invocation_id"]
            assert line["assessment_execution_evidence_id"] == evidence["assessment_execution_evidence_id"]
            assert line["treatment_reason"] == ("RISK_REDUCING" if sell else "FALLBACK")
        effect = conn.execute(text("""
            SELECT f.fill_side,e.risk_verdict_id,e.verdict_sha256
            FROM dayu_platform.trade_proposal_lines l
            JOIN dayu_platform.risk_verdicts r
              ON (r.tenant_id,r.proposal_id,r.proposal_version,r.proposal_sha256,
                  r.proposal_line_ordinal,r.proposal_line_sha256)
               = (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256,l.line_ordinal,l.line_sha256)
            JOIN dayu_platform.execution_effect_bundles e
              ON (e.tenant_id,e.proposal_id,e.proposal_version,e.proposal_sha256,e.risk_verdict_id,e.verdict_sha256)
               = (r.tenant_id,r.proposal_id,r.proposal_version,r.proposal_sha256,r.risk_verdict_id,r.verdict_sha256)
            JOIN dayu_platform.shadow_fills f
              ON (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
               = (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
            WHERE (l.tenant_id,l.treatment_line_id,l.treatment_line_version,l.treatment_line_sha256)
                =(:tenant_id,:treatment_line_id,:treatment_line_version,:treatment_line_sha256)
              AND e.effect_kind='FILL'
        """), line).one()
        assert effect.fill_side == ("SELL" if sell else "BUY")


def _assert_mixed_cost_history(conn: Connection, scope: Row, committed: list[Row] | tuple[Row, ...]) -> None:
    """从完整实验范围核对 Q52 两对版本、Q86 连续父链和 Q87 当前头。"""
    fields = cost_writers.native_cost._COMMIT
    reader_scope = """(tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                     =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)"""
    commits = conn.execute(text(f"""
        SELECT * FROM dayu_platform.cost_resolution_knowledge_commits
        WHERE {reader_scope} ORDER BY cost_knowledge_commit_ordinal
    """), scope).mappings().all()
    retained = conn.execute(text(f"""
        SELECT * FROM dayu_platform.model_invocation_cost_resolutions
        WHERE {reader_scope} ORDER BY cost_knowledge_commit_ordinal
    """), scope).mappings().all()
    assert len(committed) == len(retained) == 4
    assert [row[fields[0]] for row in commits] == list(range(5))
    assert [dict(row) for row in retained] == list(committed)
    assert len({row["invocation_id"] for row in retained}) == 2
    for ordinal, (entry, source) in enumerate(zip(commits[1:], retained, strict=True), 1):
        assert tuple(entry[f"prior_{key}"] for key in fields) == tuple(commits[ordinal - 1][key] for key in fields)
        assert tuple(entry[key] for key in fields) == tuple(source[key] for key in fields)
        keys = ("invocation_id", "invocation_version", "cost_resolution_id", "cost_resolution_version",
                "cost_resolution_sha256")
        assert tuple(entry[key] for key in keys) == tuple(source[key] for key in keys)
        assert entry["invocation_intent_sha256"] == source["intent_sha256"]
        assert conn.execute(cost_writers._COST_PROOF, {**scope, **source}).one() == (
            True, True, True, True, *(commits[ordinal - 1][key] for key in fields),
            *(commits[-1][key] for key in fields), 4,
        )
    for estimate, paid in zip(retained[::2], retained[1::2], strict=True):
        invocation = ("invocation_id", "invocation_version", "intent_sha256")
        assert tuple(estimate[key] for key in invocation) == tuple(paid[key] for key in invocation)
        assert (estimate["cost_resolution_version"], paid["cost_resolution_version"]) == (1, 2)
        resolution_key = cost_writers.native_cost._RESOLUTION
        assert tuple(paid[f"prior_{field}"] for field in resolution_key) == tuple(estimate[field] for field in resolution_key)
        assert (estimate["effective_charge_minor"], paid["effective_charge_minor"], paid["adjustment_minor"]) == (4, 3, -1)


def _verify_mixed_research_cost(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, scope: Row, *, cancelled_side: Literal["BUY", "SELL"] | None = None,
    native_sent: bool = False, actual_v9: bool = False,
) -> tuple[Row, ...]:
    """对同一混合批的真实 O01/Q31 落下费用知识和原生 O23 分摊。

    参数为隔离双引擎、ACK 夹具、合成租户及实验批次。父链失配、分摊改写账本或读回不符时抛异常。
    """
    has_cancellation = cancelled_side is not None
    sent_sources: list[tuple[Row, Row]] = []
    committed_costs: list[Row] = []
    with admin.begin() as installer:
        v6._tenant(installer, scope)
        units = [dict(row) for row in installer.execute(text("""
            SELECT * FROM dayu_platform.quant_experiment_units
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                   decision_batch_id,decision_batch_version,decision_batch_sha256)
                = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
                   :decision_batch_id,:decision_batch_version,:decision_batch_sha256)
              AND eligibility_result='ELIGIBLE' ORDER BY unit_ordinal
        """), scope).mappings()]
        assert len(units)==2 and len({u["unit_id"] for u in units})==2
        if not has_cancellation:
            billing.install_sent_cost_fixture(installer)
            if native_sent:
                cost_writers._install_original_budget_guards(installer)
                cost_writers._install_writers(installer)
                if actual_v9:
                    complete._install_estimate_lane(installer)
                    actual._install_actual_lane(installer)
            else:
                for ordinal in ("052", "086"):
                    cost_cuts.late._install_original_storage_guard(installer, ordinal)
        cost_cuts._install_cost_cut_owners(installer)
        before = _read_economic_rows(installer, tenant, _ECONOMIC)
        if has_cancellation:
            cancelled_index = 0 if cancelled_side == "BUY" else 1
            # 取消费用已由原 O32 写入，按封存 Q39 的调用身份读取同一条 Q52。
            cancelled = dict(installer.execute(text("""
                SELECT r.* FROM dayu_platform.unit_primary_treatment_bindings b
                JOIN dayu_platform.model_invocation_cost_resolutions r
                  USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                         invocation_id,invocation_version,intent_sha256)
                WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
                       b.unit_id,b.unit_version,b.unit_sha256)
                    = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
                       :unit_id,:unit_version,:unit_sha256)
                  AND b.assessment_present=false AND r.source_kind='RESERVATION_TERMINAL'
            """), units[cancelled_index]).mappings().one())
            resolutions = [cancelled]
            sent_units = [units[1 - cancelled_index]]
        elif native_sent:
            resolutions = []
            sent_units = units
        else:
            resolutions = [billing.prepare_sent_cost_fixture(installer, unit) for unit in units]
            sent_units = []
        for unit in sent_units:
            sent = dict(installer.execute(billing._DURABLE_SOURCE, unit).mappings().one())
            refs = tuple(sent[key] for key in cost_writers.native_cost._EXPERIMENT)
            tenant_id, experiment, version, config = refs
            assert isinstance(tenant_id, UUID) and isinstance(experiment, UUID)
            assert isinstance(version, int) and isinstance(config, str)
            cost_writers.knowledge._ensure(installer, (tenant_id, experiment, version, config))
            raw = sent.pop("envelope_bytes")
            assert isinstance(raw, bytes)
            receipt = billing._q32_from_envelope(sent, raw)
            assert receipt["state"] == "OBSERVED"
            cost_writers._record_initial_hold(installer, sent)
            assert installer.execute(billing._INSERT_Q32, receipt).rowcount == 1
            if actual_v9:
                assert installer.execute(cost_writers._Q32_READ, sent).one() == (
                    "OBSERVED", receipt["operation"], receipt["operation_digest"], receipt["receipt_sha256"],
                    receipt["raw_receipt_bytes"], receipt["occurred_at"],
                )
            sent_sources.append((sent, receipt))
        if actual_v9:
            first, second = sent_sources
            account = ("tenant_id", "provider_billing_account_id", "provider_account_version",
                       "provider_account_digest", "route_digest")
            assert tuple(first[0][key] for key in account) != tuple(second[0][key] for key in account)
            assert first[0]["provider_billing_account_id"] != second[0]["provider_billing_account_id"]
            for field in ("operation", "operation_digest"):
                assert first[1][field] and second[1][field] and first[1][field] != second[1][field]

    with system.staged_system_engine(admin) as executor:
        for sent, receipt in sent_sources:
            sent_keys = {**sent, "tenant": tenant}
            bill_request = cost_writers._bill_request(executor, sent_keys, receipt)
            if actual_v9:
                v6._assert_rejected(app, cost_writers._O31, bill_request, "42501",
                                    f"permission denied for function {cost_writers._O31_ENTRY}")
            pending = cost_writers._commit_and_replay(executor, cost_writers._O31, bill_request, monkeypatch)
            request = {**sent_keys, "bill_match_generation": pending["bill_match_generation"],
                       "match_sha256": pending["match_sha256"]}
            if actual_v9:
                v6._assert_rejected(app, complete._ESTIMATE, request, "42501",
                                    f"permission denied for function {complete._ESTIMATE_ENTRY}")
                cost_writers._check_bill(admin, pending, bill_request, receipt)
                estimate = cost_writers._commit_and_replay(executor, complete._ESTIMATE, request, monkeypatch)
                amount = complete._decimal_estimate(admin, sent_keys, complete._P09_COMPLETE_COUNTS)
                with admin.begin() as reader:
                    v6._tenant(reader, sent_keys)
                    result = dict(reader.execute(text("""
                        SELECT * FROM dayu_platform.agent_research_invocation_results
                        WHERE (tenant_id,invocation_id,invocation_version,intent_sha256)
                            =(:tenant_id,:invocation_id,:invocation_version,:intent_sha256)
                    """), sent_keys).mappings().one())
                complete._check_estimate(admin, sent_keys, result, estimate, complete._P09_COMPLETE_COUNTS, amount)
                assert amount == 4
                assert tuple(estimate[field] for field in (
                    "cost_resolution_version", "effective_cost_basis", "billing_status", "effective_charge_minor",
                    "adjustment_minor",
                )) == (1, "ESTIMATE", "PENDING", 4, 0)
                matched, paid = actual._advance_actual(
                    admin, sent_keys, receipt, monkeypatch=monkeypatch, scope_budget_snapshot=True,
                )
                assert matched["bill_match_generation"] == paid["billing_source_generation"] == 2
                assert matched["match_sha256"] == paid["billing_source_sha256"]
                v6._assert_rejected(
                    app, actual._ACTUAL,
                    {**sent_keys, "bill_match_generation": matched["bill_match_generation"], "match_sha256": matched["match_sha256"]},
                    "42501", f"permission denied for function {actual._ACTUAL_ENTRY}",
                )
                committed_costs.extend((estimate, paid))
                resolutions.append(paid)
            else:
                resolutions.append(cost_writers._commit_and_replay(executor, cost_writers._O32, request, monkeypatch))
        allocations = []
        for resolution in resolutions:
            keys = {**resolution, "tenant": tenant}
            v6._assert_rejected(app, cost_cuts._O23, keys, "42501", "permission denied for function seal_staged_cost_allocation_set_v1")
            allocations.append(cost_writers._commit_and_replay(executor, cost_cuts._O23, keys, monkeypatch))

    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(reader, scope)
        assert _read_economic_rows(reader, tenant, _ECONOMIC)==before
        head = reader.execute(text("""
            SELECT head_cost_knowledge_commit_ordinal,head_cost_knowledge_commit_sha256
            FROM dayu_platform.cost_resolution_knowledge_heads
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
        """), scope).one()
        assert head == (4 if actual_v9 else 2, resolutions[1]["cost_knowledge_commit_sha256"])
        if actual_v9:
            _assert_mixed_cost_history(reader, scope, committed_costs)
        for ordinal, (resolution, allocation) in enumerate(zip(resolutions, allocations, strict=True), 1):
            assert resolution["cost_knowledge_commit_ordinal"] == (ordinal * 2 if actual_v9 else ordinal)
            if actual_v9:
                expected = ("ACTUAL", "MATCHED", 3)
            elif has_cancellation and ordinal == 1:
                expected = ("NO_SEND", "MATCHED", 0)
            else:
                expected = ("MAX", "PENDING" if sent_sources else "UNAVAILABLE", 100)
            assert (resolution["effective_cost_basis"], resolution["billing_status"], resolution["effective_charge_minor"]) == expected
            assert (allocation["state"], allocation["expected_entry_count"], allocation["source_effective_charge_minor"])==(
                "SEALED", 1, resolution["effective_charge_minor"],
            )
            assert all(allocation[key]==resolution[key] for key in ("invocation_id","intent_sha256","cost_resolution_sha256"))
            entry = reader.execute(cost_cuts._Q36_ROWS, allocation).mappings().one()
            assert (entry["recipient_kind"], entry["arm_recipient_arm_code"], entry["arm_allocated_minor"])==("ARM","Q0",expected[2])
    return tuple(committed_costs)



def _verify_mixed_o26_o27(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, scope: Row,
    baselines: list[RowMapping], ineligible: Row, *, mode: Literal["proposal", "fallback-proposal", "cancelled-buy-proposal", "cancelled-sell-proposal", "risk", "member-request", "member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy", "peer-cap", "member-sell", "authorized-sell", "fallback-sell"],
    execution_config: tuple[NativeBuyMarket, int] | None,
    sibling_sell_market: NativeBuyMarket | None = None,
    settlement_cli_workspace: Path | None = None, native_proof: _MixedNativeProof | None = None,
    treatments: list[tuple[Row, list[Row]]] | None = None, original_policy: Row | None = None,
    a2_baseline_buy: bool = False,
) -> None:
    """核对三臂提案构造、原生 Q13 回执与续接。持久身份、摘要或事务失配时抛异常。"""
    actual_v9 = native_proof is not None
    cancelled_ordinal = None
    if mode in ("cancelled-buy-proposal", "cancelled-buy-batch"):
        cancelled_ordinal = 0
    elif mode in ("cancelled-sell-proposal", "cancelled-sell-batch"):
        cancelled_ordinal = 1
    q40 = "dayu_platform.trade_proposals"
    q41 = "dayu_platform.trade_proposal_lines"
    batch_table = "dayu_platform.quant_decision_batches"
    proposal_relations = (q40, q41, batch_table)
    read_header = text(f"SELECT * FROM {q40} WHERE tenant_id=:tenant_id AND arm_code=:arm_code")
    with admin.begin() as installer:
        proposal_fixture.install_ineligible_proposals_fixture(installer)
        name, digest = _O26_MIXED_SQL
        installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        o49_checkpoints.install_ineligible_checkpoints_fixture(installer)
        installer.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._probe_o26_missing_range_tail() RETURNS trigger
            LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
                IF NEW.line_ordinal=2 AND current_setting('fixture.o26_skip_tail',true)='on' THEN
                    RETURN NULL;
                END IF;
                RETURN NEW;
            END;
            $probe$;
            CREATE TRIGGER o26_range_tail_probe BEFORE INSERT ON dayu_platform.trade_proposal_lines
                FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o26_missing_range_tail();
        """, execution_options=_NO_PARAMETERS)
        before_drafts = _read_economic_rows(installer, tenant, proposal_relations)
        econ = _read_economic_rows(installer, tenant, _ECONOMIC)
    args = [{**dict(row), "tenant": tenant, "range_start": 0} for row in baselines]
    v6._assert_rejected(app, _BUILD_MIXED_PROPOSAL, args[0], "42501",
                        "permission denied for function build_staged_o26_proposal_range_v1")
    ranges: list[list[Row]] = []
    drafts: list[Row] = []
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _BUILD_MIXED_PROPOSAL, {**args[0], "range_start": 1}, "23514", "O26_PROPOSAL_RANGE_INVALID")
        with pytest.raises(DBAPIError) as lost_tail, rr.begin() as builder:
            v6._tenant(builder, args[0])
            builder.exec_driver_sql("SET LOCAL fixture.o26_skip_tail='on'")
            builder.execute(_BUILD_MIXED_PROPOSAL, args[0]).all()
        assert isinstance(tail_failure := lost_tail.value.orig, CheckViolation)
        assert tail_failure.diag.message_primary == "O26_PROPOSAL_RANGE_INVALID"
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, proposal_relations) == before_drafts
        for arm_args in args:
            with rr.begin() as builder:
                v6._tenant(builder, arm_args)
                rows = [dict(row) for row in builder.execute(_BUILD_MIXED_PROPOSAL, arm_args).mappings()]
                assert [row["line_ordinal"] for row in rows] == [0, 1, 2]
                ranges.append(rows)
            with admin.begin() as reader:
                draft = dict(reader.execute(read_header, arm_args).mappings().one())
                assert (draft["state"], draft["row_version"], draft["sealed_at"]) == ("DRAFT", 0, None)
                assert all(draft[name] == 0 for name in c0._COUNTS)
                assert all(row["proposal_sha256"] == draft["proposal_sha256"] for row in rows)
                drafts.append({**draft, "tenant": tenant})
            with rr.begin() as retry:
                v6._tenant(retry, arm_args)
                assert [dict(row) for row in retry.execute(_BUILD_MIXED_PROPOSAL, {**arm_args, "range_start": 1}).mappings()] == rows[1:]
                assert not retry.execute(_BUILD_MIXED_PROPOSAL, {**arm_args, "range_start": 3}).all()
        prior_sealed_ats: list[datetime] = []
        for draft in drafts[:2]:
            with rr.begin() as sealer:
                v6._tenant(sealer, draft)
                sealed = sealer.execute(_SEAL_MIXED_PROPOSAL, draft).mappings().one()
                assert (sealed["state"], sealed["ineligible_count"], sealed["finalization_state"], sealed["receipt_id"]) == (
                    "SEALED", 1, "PENDING", None,
                )
                assert isinstance(sealed["sealed_at"], datetime)
                prior_sealed_ats.append(sealed["sealed_at"])
        with admin.begin() as installer:
            installer.exec_driver_sql("""
                CREATE FUNCTION dayu_platform._probe_o26_mixed_receipt() RETURNS trigger
                LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $probe$
                BEGIN
                    IF NEW.ineligible_finalization_state='SEALED'
                       AND current_setting('fixture.o26_mixed_reject',true)='on' THEN
                        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O26_MIXED_RECEIPT_TEST_PROBE';
                    END IF;
                    RETURN NEW;
                END;
                $probe$;
                CREATE TRIGGER o26_mixed_receipt_probe BEFORE UPDATE ON dayu_platform.quant_decision_batches
                    FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o26_mixed_receipt();
            """, execution_options=_NO_PARAMETERS)
            before_final_arm = _read_economic_rows(installer, tenant, proposal_relations)
        with pytest.raises(DBAPIError) as error, rr.begin() as sealer:
            v6._tenant(sealer, scope)
            sealer.exec_driver_sql("SET LOCAL fixture.o26_mixed_reject='on'")
            sealer.execute(_SEAL_MIXED_PROPOSAL, drafts[-1]).one()
        assert isinstance(failure := error.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O26_MIXED_RECEIPT_TEST_PROBE"
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, proposal_relations) == before_final_arm

        final: Row = {}
        ack = "synthetic third arm O26 receipt acknowledgement loss"
        original_commit = executor.dialect.do_commit
        with rr.connect() as sealer:
            backend = sealer.connection.driver_connection

            def lose_ack(conn: PoolProxiedConnection) -> None:
                """提交 A2 和 Q13 后，丢弃指定连接的确认。"""
                original_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(ack)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=ack), sealer.begin():
                    v6._tenant(sealer, scope)
                    wait_clock_after(sealer, max(prior_sealed_ats))
                    final = dict(sealer.execute(_SEAL_MIXED_PROPOSAL, drafts[-1]).mappings().one())
            sealer.invalidate()
        assert final["state"] == final["finalization_state"] == "SEALED" and final["receipt_id"] is not None
        with admin.begin() as reader:
            durable = _read_economic_rows(reader, tenant, proposal_relations)
            constructs = _verify_mixed_c0_proposals(
                reader, args, ranges, final["receipt_id"],
                fallback_ordinal=1 if mode in ("fallback-sell", "fallback-outcome") else (
                    0 if mode in ("fallback-proposal", "fallback-buy", "fallback-a2-buy", "fallback-buy-outcome", "rejected-buy-outcome") else None
                ),
                cancelled_ordinal=cancelled_ordinal,
            )
        with rr.begin() as retry:
            v6._tenant(retry, scope)
            assert retry.connection.driver_connection is not backend
            assert dict(retry.execute(_SEAL_MIXED_PROPOSAL, drafts[-1]).mappings().one()) == final
            for draft, arm_args, lines in zip(drafts, args, ranges, strict=True):
                receipt = retry.execute(_SEAL_MIXED_PROPOSAL, draft).mappings().one()
                assert receipt["receipt_id"] == final["receipt_id"]
                assert [dict(row) for row in retry.execute(_BUILD_MIXED_PROPOSAL, arm_args).mappings()] == lines
        with rr.begin() as continuation:
            v6._tenant(continuation, ineligible)
            checkpoints = continuation.execute(o49_checkpoints._CALL, ineligible).mappings().all()
            assert [(row["arm_code"], row["state"], row["ineligible_finalization_receipt_id"]) for row in checkpoints] == [
                (arm, "INELIGIBLE_NO_EFFECT_CLOSED", final["receipt_id"]) for arm in o11._ARMS
            ]
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, proposal_relations) == durable
        assert _read_economic_rows(reader, tenant, _ECONOMIC) == econ

    if mode in ("risk", "cancelled-buy-proposal", "cancelled-sell-proposal"):
        cancelled_lines = tuple(lines[cancelled_ordinal] for lines in ranges[1:]) if cancelled_ordinal is not None else ()
        _verify_staged_o27_risk(admin, app, monkeypatch, tenant, drafts, constructs, cancelled_lines=cancelled_lines)
        if cancelled_lines:
            verify_cancelled_checkpoints(admin, app, monkeypatch, tenant, cancelled_lines, _ECONOMIC)
    elif mode=="member-request":
        _verify_mixed_member_request(admin, app, monkeypatch, tenant, drafts[0])
    elif mode=="fallback-sell":
        assert execution_config is not None
        sell_profile = _install_mixed_execution_lanes(admin, authorized=True)
        _install_mixed_buy_profile(admin, sell_profile)
        _authorize_mixed_opening(admin, monkeypatch, drafts[1])
        _verify_assessed_sell_sources(admin, app, monkeypatch, tenant, drafts[1:], execution_config, sell_profile,
                                      assessed_treatment=("FALLBACK", "ABSTAINED"), prior_heads=(1, 1))
    elif mode=="peer-cap":
        assert execution_config is not None
        sell_profile = _install_mixed_execution_lanes(admin, authorized=True)
        _install_mixed_buy_profile(admin, sell_profile)
        _authorize_mixed_opening(admin, monkeypatch, drafts[2])
        _verify_mixed_peer_cap(admin, app, monkeypatch, tenant, drafts[2])
        _verify_assessed_sell_sources(admin, app, monkeypatch, tenant, drafts[1:], execution_config, sell_profile)
    elif mode in ("member-buy", "authorized-buy", "settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy"):
        assert execution_config is not None
        cancelled_side: Literal["BUY", "SELL"] | None = (
            "BUY" if mode == "cancelled-buy-batch" else "SELL" if mode == "cancelled-sell-batch" else None
        )
        rejected_buy = mode == "rejected-buy-outcome"
        committed_costs: tuple[Row, ...] = ()
        if rejected_buy or cancelled_side is not None or mode in ("costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome"):
            committed_costs = _verify_mixed_research_cost(
                admin, app, monkeypatch, tenant, drafts[0], cancelled_side=cancelled_side, native_sent=rejected_buy,
                actual_v9=actual_v9,
            )
        cancelled_lines = tuple(lines[cancelled_ordinal] for lines in ranges[1:]) if cancelled_ordinal is not None else ()
        proposal_arm = 2 if a2_baseline_buy else {"assessed-buy": 1, "fallback-buy": 1, "fallback-a2-buy": 2}.get(mode, 0)
        proposal = drafts[proposal_arm]
        _verify_mixed_buy(
            admin, app, monkeypatch, tenant, proposal, execution_config,
            authorized=mode!="member-buy", settle=mode in ("settled-buy", "costed-buy", "costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch", "assessed-buy", "fallback-buy", "fallback-a2-buy"),
            sibling_sell_market=sibling_sell_market,
            peer_proposals=drafts[1:] if mode in ("costed-buy-sell", "fallback-outcome", "fallback-buy-outcome", "rejected-buy-outcome", "cancelled-buy-batch", "cancelled-sell-batch") else None,
            buy_all_peers=mode in ("fallback-buy-outcome", "rejected-buy-outcome"), cancelled_lines=cancelled_lines,
            cancelled_side=cancelled_side,
            job_routines_installed=rejected_buy or bool(cancelled_lines) or settlement_cli_workspace is not None,
            settlement_cli_workspace=settlement_cli_workspace,
            execution_workspace=settlement_cli_workspace.with_name("execution") if settlement_cli_workspace is not None else None,
            mixed_buy_asset=_A2_BASELINE_BUY_SQL if a2_baseline_buy else None,
            sell_treatment=("FALLBACK", "ABSTAINED") if mode == "fallback-outcome" else ("RISK_REDUCING", "VALIDATED"),
            assessed_treatment=("FALLBACK", "OUTPUT_REJECTED") if rejected_buy else ("FALLBACK", "ABSTAINED") if mode in ("fallback-buy", "fallback-a2-buy", "fallback-buy-outcome", "rejected-buy-outcome") else ("BASELINE", "VALIDATED"),
        )
        if rejected_buy or cancelled_side is not None or mode in ("costed-buy-sell", "fallback-outcome", "fallback-buy-outcome"):
            fallback_side: Literal["BUY", "SELL"] | None = None
            if mode in ("fallback-buy-outcome", "rejected-buy-outcome"):
                fallback_side = "BUY"
            elif mode == "fallback-outcome":
                fallback_side = "SELL"
            _freeze_mixed_execution_batch(
                admin, app, monkeypatch, proposal, fallback_side=fallback_side, cancelled_lines=cancelled_lines,
                fallback_marker="OUTPUT_REJECTED" if rejected_buy else "ABSTAINED",
            )
            frozen = _freeze_mixed_experiment_population(admin, app, monkeypatch, proposal)
            cost = _seal_mixed_cost_cut(admin, app, monkeypatch, frozen, cancelled_side=cancelled_side,
                                       native_sent=rejected_buy, committed_costs=committed_costs)
            snapshot, brief_approval = verify_mixed_common_outcome(
                admin, app, monkeypatch, frozen, cost, a2_bought=fallback_side == "BUY", cancelled_side=cancelled_side,
                rejected_buy=rejected_buy, actual_v9=actual_v9,
            )
            verify_mixed_ineligible_outcomes(admin, app, monkeypatch, snapshot)
            verify_mixed_eligible_outcomes(
                admin, app, monkeypatch, snapshot, fallback_side=fallback_side, cancelled_side=cancelled_side, rejected_buy=rejected_buy,
            )
            install_mixed_evaluation_fixture(admin, app, snapshot)
            sealed = publish_mixed_outcome(
                admin, app, monkeypatch, snapshot, fallback_side=fallback_side, cancelled_side=cancelled_side, rejected_buy=rejected_buy,
            )
            evaluate_mixed_outcome(admin, snapshot, sealed, monkeypatch)
            with admin.begin() as reader:
                reader.exec_driver_sql("SET TRANSACTION READ ONLY")
                economics = _read_economic_rows(reader, tenant, _ECONOMIC)
            brief_input = seal_mixed_brief_inputs(
                admin, app, snapshot, sealed, monkeypatch,
                a2_bought=fallback_side == "BUY", cancelled_side=cancelled_side, rejected_buy=rejected_buy, actual_v9=actual_v9,
            )
            if native_proof is not None:
                assert treatments is not None and original_policy is not None
                written = publish_and_acknowledge_mixed_v9_brief(
                    admin, app, brief_input, brief_approval, monkeypatch, policy=original_policy,
                )
                admin.dispose()
                app.dispose()
                with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
                    reader.exec_driver_sql("SET TRANSACTION READ ONLY")
                    assert reader.exec_driver_sql(
                        "SELECT current_setting('transaction_isolation'),current_setting('transaction_read_only')",
                    ).one() == ("repeatable read", "on")
                    assert _read_economic_rows(reader, tenant, _ECONOMIC) == economics
                    _assert_mixed_native_baseline(reader, native_proof)
                    _assert_mixed_worker_effects(reader, native_proof, treatments, committed_costs)
                    _assert_mixed_cost_history(reader, brief_input, committed_costs)
                    cut = cost_cuts._read_verified_native_cost_cut(
                        reader, {**brief_input, "tenant": tenant,
                                 "idempotency_request_id": cost["idempotency_request_id"]}, cost,
                    )
                    assert cut["cost_knowledge_commit_ordinal"] == 4
                    assert_mixed_v9_cold_read(reader, {**brief_input, "tenant": tenant}, written,
                                             committed_costs[1::2], original_policy)
            else:
                publish_and_acknowledge_mixed_billing_brief(
                    admin, app, brief_input, brief_approval, monkeypatch,
                    fallback_side=fallback_side, cancelled_side=cancelled_side, rejected_buy=rejected_buy,
                )
                with admin.begin() as reader:
                    reader.exec_driver_sql("SET TRANSACTION READ ONLY")
                    assert _read_economic_rows(reader, tenant, _ECONOMIC) == economics
    elif mode in ("member-sell", "authorized-sell"):
        assert execution_config is not None
        _verify_mixed_sell(admin, app, monkeypatch, tenant, drafts[0], execution_config, authorized=mode=="authorized-sell")


def _freeze_mixed_execution_batch(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, keys: Row, *,
    fallback_side: Literal["BUY", "SELL"] | None, cancelled_lines: tuple[Row, ...] = (),
    fallback_marker: str = "ABSTAINED",
) -> None:
    """以 SYSTEM 从同批原生效果封存六个槽及 O49 来源；权限、回执或重放不符时抛异常。"""
    entry = text("""
        SELECT p.* FROM dayu_platform.stage_o11_mixed_batch_v1(
            :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
            :decision_batch_id,:decision_batch_version,:decision_batch_sha256) p
    """)
    tables = (
        "dayu_platform.quant_decision_batches", "dayu_platform.quant_decision_disposition_events",
        "dayu_platform.quant_decision_disposition_projections", "dayu_o11_stage.mixed_batch_v1",
    )
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        native_cut.install_common_outcome_cut_fixture(installer)
        install_o11_buy_veto_fixture(installer, use_p09_terminal_clock=True)
        ineligible_transitions.install_ineligible_unit_transitions_fixture(installer)
        for name, digest in _MIXED_BATCH_SQL:
            installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        economics = _read_economic_rows(installer, tenant, _ECONOMIC)
    v6._assert_rejected(app, entry, keys, "42501", "permission denied for function stage_o11_mixed_batch_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(executor, entry, keys, "25001", "O26_ELIGIBLE_POPULATION_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, entry, {**keys, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        actual: list[Row] = []
        message = "synthetic mixed C13 COMMIT acknowledgement loss"
        commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """参数为驱动连接。实际提交后仅丢弃首个写者确认。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(message)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=message), writer.begin():
                    v6._tenant(writer, keys)
                    actual.extend(dict(row) for row in writer.execute(entry, keys).mappings())
                    assert [row["arm_code"] for row in actual] == [*o11._ARMS, *o11._ARMS]
                    assert all(row["disposition"] == "EFFECT_CLOSED" and row["row_version"] == 2 for row in actual)
            writer.invalidate()
        with admin.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            snapshot = _read_economic_rows(reader, tenant, tables)
            assert len(snapshot[tables[1]]) == 18 and len(snapshot[tables[2]]) == 6
            assert len(snapshot[tables[3]]) == 1
            v6._tenant(reader, keys)
            assert reader.execute(text("""
                SELECT d.arm_code,d.fallback_code,f.fill_side
                FROM dayu_platform.quant_decision_disposition_events d
                LEFT JOIN dayu_platform.shadow_fills f
                  USING (tenant_id,decision_batch_id,unit_id,arm_id)
                WHERE d.tenant_id=:tenant_id AND d.decision_batch_id=:decision_batch_id
                  AND d.to_disposition='FALLBACK'
                ORDER BY d.arm_code
            """), keys).all() == (
                [("A1", fallback_marker, fallback_side), ("A2", fallback_marker, fallback_side)] if fallback_side else []
            )
            rows = reader.execute(text("""
                SELECT d.arm_code,d.unit_id,d.closed_reason,d.fallback_code,d.event_ordinal,
                       q.proposal_line_sha256,q.state,q.created_effect_bundle_id,q.last_effect_bundle_id
                FROM dayu_platform.quant_decision_disposition_events d
                JOIN dayu_platform.unit_arm_continuation_checkpoints q
                  USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                         decision_batch_id,decision_batch_version,decision_batch_sha256,
                         unit_id,unit_version,unit_sha256,arm_id,arm_code,execution_window_id)
                WHERE d.tenant_id=:tenant_id AND d.decision_batch_id=:decision_batch_id
                  AND d.to_disposition='CANCELLED'
                ORDER BY d.arm_code
            """), keys).all()
            assert rows == [
                (line["arm_code"], line["unit_id"], "CANCEL_REQUESTED", None, 1,
                 line["line_sha256"], "NO_EFFECT_CLOSED", None, None)
                for line in cancelled_lines
            ]
            assert reader.execute(text("""
                SELECT b.input_state,b.execution_state,b.input_row_version,b.execution_row_version,
                       cardinality(s.checkpoints),jsonb_array_length(s.ineligible_manifest),
                       jsonb_array_length(s.ineligible_manifest->0->2)
                FROM dayu_platform.quant_decision_batches b JOIN dayu_o11_stage.mixed_batch_v1 s
                 USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                        decision_batch_id,decision_batch_version,decision_batch_sha256)
                WHERE b.tenant_id=:tenant_id AND b.decision_batch_id=:decision_batch_id
            """), keys).one() == ("FROZEN", "ALL_SLOTS_TERMINAL", 2, 1, 6, 1, 3)
        with rr.begin() as retry:
            v6._tenant(retry, keys)
            assert retry.connection.driver_connection is not backend
            assert [dict(row) for row in retry.execute(entry, keys).mappings()] == actual
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, tables) == snapshot
        assert _read_economic_rows(reader, tenant, _ECONOMIC) == economics


def _freeze_mixed_experiment_population(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, keys: Row,
) -> Row:
    """用封存的 C13 执行 O10 和 QPOP，核对原生回执、原子回滚、权限及重放。"""
    entry = text("""
        SELECT e.* FROM dayu_platform.freeze_o09_mixed_population_v1(
            :tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
            :decision_batch_id,:decision_batch_version,:decision_batch_sha256) e
    """)
    tables = ("dayu_platform.quant_experiments", "dayu_platform.quant_experiment_units",
              "dayu_o10_stage.mixed_population_v1", "dayu_platform.quant_decision_batches",
              "dayu_o11_stage.mixed_batch_v1", *_ECONOMIC)
    name, digest = ("staged-o10-o09-mixed-population.sql", "3ae80714d47a5287dc8bbfa6ba21d499834c0e8cd9005994eea39bfad6c30487")
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        install_o10_buy_veto_population_fixture(installer)
        installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        before = _read_economic_rows(installer, tenant, tables)
    v6._assert_rejected(app, entry, keys, "42501", "permission denied for function freeze_o09_mixed_population_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(executor, entry, keys, "25001", "O26_ELIGIBLE_POPULATION_REQUIRES_REPEATABLE_READ")
        v6._assert_rejected(rr, entry, {**keys, "tenant": uuid4()}, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")
        with rr.connect() as writer:
            tx = writer.begin()
            v6._tenant(writer, keys)
            assert writer.execute(entry, keys).mappings().one()["state"] == "FROZEN"
            tx.rollback()
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, tables) == before
        frozen = cost_writers._commit_and_replay(rr, entry, keys, monkeypatch)
        assert (frozen["state"], frozen["frozen_materialized_unit_count"]) == ("FROZEN", 3)
        with admin.begin() as reader:
            reader.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(reader, keys)
            assert reader.execute(text("""
                SELECT eligibility_result,unit_state,row_version,last_transition_source_kind
                FROM dayu_platform.quant_experiment_units
                WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                    =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
                ORDER BY unit_ordinal
            """), keys).all() == [
                ("ELIGIBLE", "OUTCOME_PENDING", 3, "CHECKPOINT_COMPLETION"),
                ("ELIGIBLE", "OUTCOME_PENDING", 3, "CHECKPOINT_COMPLETION"),
                ("INELIGIBLE", "OUTCOME_PENDING", 3, "CHECKPOINT_COMPLETION"),
            ]
            root, durable_root, source_count, recorded_at = reader.execute(text("""
                SELECT dayu_platform.experiment_frozen_unit_population_root_v1(tenant_id,experiment_id,experiment_version),
                       population_root_sha256,cardinality(initial_units),recorded_at
                FROM dayu_o10_stage.mixed_population_v1
                WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                    =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
            """), keys).one()
            assert root == durable_root == frozen["frozen_materialized_unit_manifest_root_sha256"]
            assert (source_count, recorded_at) == (3, frozen["sealed_at"])
            durable = _read_economic_rows(reader, tenant, tables)
            assert all(durable[name] == before[name] for name in tables[3:])
        with rr.begin() as retry:
            v6._tenant(retry, keys)
            assert dict(retry.execute(entry, keys).mappings().one()) == frozen
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, tables) == durable
    return frozen


def _seal_mixed_cost_cut(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, frozen: Row, *, cancelled_side: Literal["BUY", "SELL"] | None = None,
    native_sent: bool = False, committed_costs: tuple[Row, ...] = (),
) -> Row:
    """从同批已分摊 Q35/Q36 封存原 O43 成本截点，返回 Q70；来源或回执失配时抛异常。"""
    tenant = frozen["tenant_id"]
    assert isinstance(tenant, UUID)
    request: Row = {**frozen, "tenant": tenant, "evaluation_version": 1, "idempotency_request_id": uuid4()}
    with admin.begin() as reader:
        v6._tenant(reader, request)
        allocations = {row["invocation_id"]: dict(row) for row in reader.execute(text(f"""
            SELECT * FROM dayu_platform.{cost_cuts._Q35}
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
              AND state='SEALED'
        """), request).mappings()}
    assert len(allocations) == 2
    v6._assert_rejected(app, cost_cuts._O43, request, "42501", "permission denied for function seal_model_cost_set_v1")
    with system.staged_system_engine(admin) as executor:
        cost, xid = cost_cuts._seal_with_ack(executor, request, monkeypatch)
    assert (cost["state"], cost["expected_invocation_count"], cost["expected_entry_count"],
            cost["total_effective_cost_minor"]) == ("SEALED", 2, 2, 6 if committed_costs else 100 if cancelled_side is not None else 200)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(reader, request)
        cut = cost_cuts._read_verified_native_cost_cut(reader, request, cost)
        assert (cut["cut_transaction_snapshot_xid"], cut["cost_knowledge_commit_ordinal"]) == (xid, 4 if committed_costs else 2)
        rows = reader.execute(cost_cuts._Q71_ROWS, cost).mappings().all()
        assert len(rows) == 2 and {row["invocation_id"] for row in rows} == set(allocations)
        billing_status = "PENDING" if native_sent or cancelled_side is not None else "UNAVAILABLE"
        sources = {(100, "MAX", billing_status)}
        if committed_costs:
            sources = {(3, "ACTUAL", "MATCHED")}
            _assert_mixed_cost_history(reader, request, committed_costs)
            exact = ("invocation_id", "invocation_version", "intent_sha256", "cost_resolution_id",
                     "cost_resolution_version", "cost_resolution_sha256", *cost_writers.native_cost._COMMIT)
            assert {tuple(row[field] for field in exact) for row in rows} == {
                tuple(row[field] for field in exact) for row in committed_costs[1::2]
            }
        elif cancelled_side is not None:
            sources.add((0, "NO_SEND", "MATCHED"))
        assert {(row["arm_allocated_minor"], row["effective_cost_basis"], row["billing_status"]) for row in rows} == sources
        for row in rows:
            allocation = allocations[row["invocation_id"]]
            source = reader.execute(cost_cuts._Q36_ROWS, allocation).mappings().one()
            assert (row["recipient_kind"], row["arm_recipient_arm_code"]) == ("ARM", "Q0")
            assert row["cost_resolution_sha256"] == allocation["cost_resolution_sha256"]
            assert row["arm_allocated_minor"] == source["arm_allocated_minor"]
    return cost


def _issue_mixed_execution_request(
    admin: Engine, app: Engine, tenant: UUID, proposal: Row, risk: RowMapping, side: Literal["BUY", "SELL"],
    *, bearer: bytes | None = None,
) -> tuple[PostgresJobStore, TenantScope, IssuedShadowExecution]:
    """以合成租户和封存的提案及风险成员签发。返回仓储、范围和真实签发回执，失配时抛异常。"""
    if bearer is None:
        credentials, _ = v6._seed_request(admin, retained_proposal=proposal, enqueue_job=False)
        raw_bearer = credentials["bearer"]
        assert isinstance(raw_bearer, bytes)
        bearer = raw_bearer
    assert isinstance(proposal_id := proposal["proposal_id"], UUID)
    assert isinstance(version := proposal["proposal_version"], int)
    assert isinstance(proposal_sha := proposal["proposal_sha256"], str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=f"synthetic-mixed-{side.lower()}").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    issued = issue_shadow_execution_request(
        store, scope, request_id=uuid4(), proposal_id=proposal_id, proposal_version=version,
        proposal_sha256=proposal_sha, raw_bearer=bearer, member=ShadowExecutionMember(
            risk["proposal_line_ordinal"], risk["proposal_line_sha256"], risk["risk_verdict_id"], risk["verdict_sha256"], side,
        ),
    )
    return store, scope, issued


def _claim_mixed_execution_member(
    app: Engine, store: PostgresJobStore, scope: TenantScope, issued: IssuedShadowExecution, side: Literal["BUY", "SELL"],
) -> tuple[JobClaim, Row]:
    """在隔离应用仓储领取同一已签发成员，再核对无效令牌拒绝。返回领取及调用键，失配时抛断言。"""
    claim = store.claim(scope, f"synthetic-mixed-{side.lower()}")
    assert claim is not None and claim.job_id == issued.job.job_id
    params: Row = {"tenant": UUID(scope.tenant_id.value), "request": issued.request_id, "job": claim.job_id,
                   "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token}
    v6._assert_rejected(app, v6._EXECUTE, {**params, "lease_token": "0" * 64}, "55000", "SHADOW_CLAIM_LOST")
    return claim, params


def _issue_mixed_execution_member(
    admin: Engine, app: Engine, tenant: UUID, proposal: Row, risk: RowMapping, side: Literal["BUY", "SELL"],
    *, bearer: bytes | None = None,
) -> tuple[PostgresJobStore, TenantScope, JobClaim, Row]:
    """签发、领取并返回直接原生故障注入所需的调用键。成员或授权失配时抛异常。"""
    store, scope, issued = _issue_mixed_execution_request(admin, app, tenant, proposal, risk, side, bearer=bearer)
    claim, params = _claim_mixed_execution_member(app, store, scope, issued, side)
    return store, scope, claim, params


def _install_mixed_buy_profile(admin: Engine, sell_profile: str, *, asset: tuple[str, str] | None = None) -> str:
    """在隔离库共装混合 BUY，返回新发行摘要。旧发行或固定安装字节漂移时抛异常。"""
    name, digest = _MIXED_BUY_SQL if asset is None else asset
    with admin.begin() as installer:
        installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        assert installer.exec_driver_sql("SELECT dayu_shadow_execution._verify_sell_t0_deployment_v1()").scalar_one() == sell_profile
        profile = installer.exec_driver_sql("SELECT dayu_shadow_execution._verify_mixed_buy_deployment_v1()").scalar_one()
        assert isinstance(profile, str) and profile not in (buy._COMBINED_BODY_SHA, sell_profile)
        return profile


def _verify_mixed_peer_cap(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, proposal: Row, *,
    sell_cancelled: bool = False,
) -> None:
    """以隔离管理、应用引擎和合成提案验证 A2 关槽及跨连接恢复，失配时抛异常。"""
    with admin.begin() as installer:
        peer_effect.install_peer_no_effect_fixture(installer, guard_installed=True)
    untouched = (*_ECONOMIC[1:3], *_ECONOMIC[4:], "dayu_platform.shadow_orders", "dayu_platform.shadow_reservations",
                 "dayu_platform.shadow_fills", "dayu_platform.shadow_settlement_obligations", "dayu_platform.risk_verdicts")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as materializer:
            v6._tenant(materializer, proposal)
            cap, *sales = materializer.execute(_MATERIALIZE_O27, proposal).mappings()
        assert (cap["proposal_line_ordinal"], cap["accepted_delta_quantity"]) == (0, 0)
        assert len(sales) == int(not sell_cancelled)
        assert all(sale["accepted_delta_quantity"] < 0 for sale in sales)
        cap_keys: Row = {**dict(cap), "tenant": tenant}
        commit_relations = (_ECONOMIC[0], _ECONOMIC[3], "dayu_platform.execution_effect_bundles",
                            "dayu_platform.shadow_admission_receipts", "dayu_platform.unit_arm_continuation_checkpoints")
        with admin.begin() as reader:
            before = _read_economic_rows(reader, tenant, (*untouched, *commit_relations))
        v6._assert_rejected(app, _COMMIT_PEER_CAP, cap_keys, "42501",
                            "permission denied for function commit_staged_peer_cap_no_effect_v1")
        for bad in ({**cap_keys, "verdict_sha256": "0" * 64}, *({**dict(sale), "tenant": tenant} for sale in sales)):
            v6._assert_rejected(rr, _COMMIT_PEER_CAP, bad, "23514", "SHADOW_PEER_NO_EFFECT_INVALID")
        with pytest.raises(DBAPIError) as aborted, rr.begin() as conn:
            v6._tenant(conn, cap_keys)
            conn.exec_driver_sql("SET LOCAL fixture.peer_cas_rollback='on'")
            conn.execute(_COMMIT_PEER_CAP, cap_keys).one()
        v6.runtime._assert_rejection(aborted.value, "23514", "SYNTHETIC_PEER_CAS_ROLLBACK")
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, (*untouched, *commit_relations)) == before
            assert not reader.exec_driver_sql("SELECT 1 FROM public.fixture_peer_cas").all()
        recovered = cost_writers._commit_and_replay(rr, _COMMIT_PEER_CAP, cap_keys, monkeypatch)
    assert isinstance(proof_json := recovered["proof"], str)
    proof: JsonValue = loads(proof_json)
    assert isinstance(proof, dict)
    checkpoint, admission, effect, authority = (proof[key] for key in ("checkpoint", "admission", "effect", "authority"))
    assert isinstance(checkpoint, dict) and isinstance(admission, dict) and isinstance(effect, dict) and isinstance(authority, dict)
    assert (checkpoint["state"], checkpoint["row_version"]) == ("NO_EFFECT_CLOSED", 3)
    assert admission["ordered_quantity"] == 0
    assert effect["expected_ledger_transaction_count"] == 0
    assert effect["risk_verdict_id"] == str(cap["risk_verdict_id"])
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, untouched) == {name: before[name] for name in untouched}
        assert reader.exec_driver_sql("SELECT portfolio_id FROM public.fixture_peer_cas").scalar_one() == cap["portfolio_id"]
        assert reader.execute(text("""
            SELECT p.head_economic_commit_ordinal,r.prior_commit_ordinal,r.economic_commit_sha256
            FROM dayu_platform.shadow_portfolios p JOIN dayu_platform.shadow_projection_receipts r
              ON (p.tenant_id,p.portfolio_id,p.head_economic_commit_sha256)
               = (r.tenant_id,r.portfolio_id,r.economic_commit_sha256)
            WHERE p.tenant_id=:tenant AND p.arm_code='A2' AND r.subject_kind='ECONOMIC_COMMIT'
        """), cap_keys).one() == (2, 1, authority["economic_commit_sha256"])


def _verify_assessed_sell_sources(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, proposals: list[Row],
    configuration: tuple[NativeBuyMarket, int], profile: str,
    *, bearer: bytes | None = None, assessed_treatment: tuple[str, str] = ("RISK_REDUCING", "VALIDATED"),
    prior_heads: tuple[int, int] = (1, 2),
    execution_workspace: Path | None = None,
) -> None:
    """以原 Job 验证 A1/A2 研究前驱、准入、持久成交和确认丢失恢复。"""
    market, deadline_us = configuration
    with admin.begin() as installer:
        installer.exec_driver_sql("DROP TRIGGER IF EXISTS fixture_peer_cas_proof ON dayu_platform.shadow_portfolios")
        installer.exec_driver_sql("""
            CREATE FUNCTION dayu_platform.fixture_assessed_sell_admission(
                tnt uuid,req uuid,job uuid,attempt uuid,fence bigint,token text,portfolio uuid,unit uuid
            ) RETURNS TABLE(cp_state text,cp_version bigint,disposition text,same_evidence boolean,
                            economic_ordinal bigint,prior_ordinal bigint,reservations text[])
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on AS $proof$
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1(tnt,req,job,attempt,fence,token);
                PERFORM dayu_shadow_execution._execute_locked_sell_admission_v1(tnt,req,job,attempt,fence);
                RETURN QUERY
                SELECT q.state::text,q.row_version,q.consumption_disposition::text,
                       (q.assessment_execution_evidence_id,q.evidence_version,q.evidence_sha256)
                         =(t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256),
                       a.economic_commit_ordinal,a.prior_commit_ordinal,
                       ARRAY(SELECT r.reservation_purpose::text FROM dayu_platform.shadow_reservations r
                             WHERE (r.tenant_id,r.portfolio_id,r.unit_id)=(tnt,portfolio,unit) ORDER BY 1)
                FROM dayu_platform.unit_arm_continuation_checkpoints q
                JOIN dayu_platform.treatment_lines t USING (tenant_id,portfolio_id,portfolio_version,unit_id,arm_id,arm_code)
                JOIN dayu_platform.shadow_portfolios p USING (tenant_id,portfolio_id,portfolio_version,arm_id,arm_code)
                JOIN dayu_platform.shadow_projection_receipts a
                  ON (a.tenant_id,a.portfolio_id,a.subject_kind,a.economic_commit_sha256)=
                     (p.tenant_id,p.portfolio_id,'ECONOMIC_COMMIT',p.head_economic_commit_sha256)
                WHERE (q.tenant_id,q.portfolio_id,q.unit_id)=(tnt,portfolio,unit);
            END;
            $proof$;
            ALTER FUNCTION dayu_platform.fixture_assessed_sell_admission(uuid,uuid,uuid,uuid,bigint,text,uuid,uuid)
            OWNER TO dayu_platform_function_owner;
            REVOKE ALL ON FUNCTION dayu_platform.fixture_assessed_sell_admission(uuid,uuid,uuid,uuid,bigint,text,uuid,uuid)
            FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION dayu_platform.fixture_assessed_sell_admission(uuid,uuid,uuid,uuid,bigint,text,uuid,uuid)
            TO dayu_platform_app;
        """, execution_options=_NO_PARAMETERS)
    if bearer is None:
        _activate_buy_config(admin, tenant, market, deadline_us, monkeypatch, producer_body_sha256=profile)
        credentials, _ = v6._seed_request(admin, retained_proposal=proposals[0], enqueue_job=False)
        raw_bearer = credentials["bearer"]
        assert isinstance(raw_bearer, bytes)
        bearer = raw_bearer
    with system.staged_system_engine(admin) as executor:
        for proposal, head in zip(proposals, prior_heads, strict=True):
            with executor.execution_options(isolation_level="REPEATABLE READ").begin() as writer:
                v6._tenant(writer, proposal)
                sale, = (row for row in writer.execute(_MATERIALIZE_O27, proposal).mappings()
                         if row["accepted_delta_quantity"] < 0)
            store, scope, issued = _issue_mixed_execution_request(admin, app, tenant, proposal, sale, "SELL", bearer=bearer)
            claimed = _claim_mixed_execution_member(app, store, scope, issued, "SELL") if execution_workspace is None else None
            params: Row = {"tenant": tenant, "request": issued.request_id, "job": issued.job.job_id}
            keys = {**params, "portfolio": sale["portfolio_id"], "unit": sale["unit_id"]}
            with admin.begin() as reader:
                reader.exec_driver_sql("SET TRANSACTION READ ONLY")
                before = _read_economic_rows(reader, tenant, _MIXED_SELL_RELATIONS)
                cash = reader.execute(text("""
                    SELECT balance_minor::bigint FROM dayu_platform.shadow_cash_accounts
                    WHERE (tenant_id,portfolio_id)=(:tenant,:portfolio)
                """), keys).scalar_one()
                assert isinstance(cash, int)
                v6._tenant(reader, params)
                reader.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                assert reader.execute(text("""
                    SELECT (m.risk).risk_verdict_id,(m.line).treatment_reason,p.head_economic_commit_ordinal,
                           o.lot_id IS NOT NULL
                    FROM dayu_shadow_execution._read_mixed_sell_population_v1(:tenant,:request) m
                    JOIN dayu_platform.shadow_portfolios p
                      ON (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)=
                         ((m.risk).tenant_id,(m.risk).portfolio_id,(m.risk).portfolio_version,(m.risk).portfolio_sha256)
                    CROSS JOIN LATERAL dayu_shadow_execution._read_mixed_sell_opening_v1(m.risk,p) o
                """), params).one() == (sale["risk_verdict_id"], assessed_treatment[0], head, True)
            if execution_workspace is None:
                assert claimed is not None
                claim, claimed_params = claimed
                with app.connect() as writer:
                    tx = writer.begin()
                    v6._tenant(writer, claimed_params)
                    assert writer.execute(text("""
                        SELECT * FROM dayu_platform.fixture_assessed_sell_admission(
                            :tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token,:portfolio,:unit)
                    """), {**keys, **claimed_params}).one() == ("PROPOSAL_INCLUDED", 2, "USABLE", True, head+1, head,
                                          ["SELL_FEE_CASH_CEILING", "SELL_QUANTITY"])
                    tx.rollback()
                with admin.begin() as reader:
                    assert _read_economic_rows(reader, tenant, _MIXED_SELL_RELATIONS) == before
                _verify_mixed_sell_ack(admin, app, monkeypatch, store, scope, claim, claimed_params, sale, _MIXED_SELL_RELATIONS,
                                       predecessor=head, expected_cash=cash+137*10-207)
            else:
                _verify_mixed_sell_cli(
                    admin, app, tenant, issued, sale, execution_workspace, predecessor=head, expected_cash=cash + 137 * 10 - 207,
                )
            with admin.begin() as reader:
                assert reader.execute(text("""
                    SELECT q.state,q.consumption_disposition,
                           (q.assessment_execution_evidence_id,q.evidence_version,q.evidence_sha256)=
                           (t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256),
                           t.treatment_reason,t.evidence_state
                    FROM dayu_platform.unit_arm_continuation_checkpoints q
                    JOIN dayu_platform.treatment_lines t USING (tenant_id,portfolio_id,portfolio_version,unit_id,arm_id,arm_code)
                    WHERE (q.tenant_id,q.portfolio_id,q.unit_id)=(:tenant,:portfolio,:unit)
                """), keys).one()==("SETTLED","USABLE",True,*assessed_treatment)


def _verify_mixed_buy(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, proposal: Row,
    configuration: tuple[NativeBuyMarket, int], *, authorized: bool, settle: bool,
    sibling_sell_market: NativeBuyMarket | None = None,
    peer_proposals: list[Row] | None = None,
    buy_all_peers: bool = False,
    cancelled_lines: tuple[Row, ...] = (),
    cancelled_side: Literal["BUY", "SELL"] | None = None,
    job_routines_installed: bool = False,
    assessed_treatment: tuple[str, str] = ("BASELINE", "VALIDATED"),
    sell_treatment: tuple[str, str] = ("RISK_REDUCING", "VALIDATED"),
    settlement_cli_workspace: Path | None = None,
    execution_workspace: Path | None = None, mixed_buy_asset: tuple[str, str] | None = None,
) -> None:
    """用合成混合提案及目标证券配置调用原 BUY 入口，确认当前阻断位置和持久状态。

    无返回值。成员选择、拒绝边界或整笔回滚失配时抛出断言或数据库异常。
    """
    profile = buy._COMBINED_BODY_SHA
    sell_profile: str | None = None
    if authorized:
        sell_profile = _install_mixed_execution_lanes(admin, authorized=True)
        profile = _install_mixed_buy_profile(admin, sell_profile, asset=mixed_buy_asset)
        _authorize_mixed_opening(admin, monkeypatch, proposal)
        if cancelled_lines:
            verify_cancelled_checkpoints(admin, app, monkeypatch, tenant, cancelled_lines, _ECONOMIC, guard_installed=True)
    else:
        with admin.begin() as installer:
            for name, digest in (_O27_SQL, _MEMBER_REQUEST_SQL):
                installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as writer:
            v6._tenant(writer, proposal)
            risk, sell_risk = tuple(writer.execute(_MATERIALIZE_O27, proposal).mappings())
    market, deadline_us = configuration
    assert risk["security_id"] == market.security_id and risk["accepted_delta_quantity"] > 0
    if authorized:
        with admin.begin() as seed:
            v6._tenant(seed, proposal)
            due = market.next_open_at
            buy.o15._seed_pending_job_definition(seed, tenant, UUID(int=1), due, due + timedelta(microseconds=deadline_us))
            head, _ = buy.o15.seed_settlement_knowledge_genesis(seed, proposal)
            buy.o15._insert(seed, "settlement_knowledge_heads", head)
    _activate_buy_config(admin, tenant, market, deadline_us, monkeypatch, producer_body_sha256=profile)
    bearer = None
    if sibling_sell_market is not None:
        credentials, _ = v6._seed_request(admin, retained_proposal=proposal, enqueue_job=False)
        assert isinstance(bearer := credentials["bearer"], bytes)
    if authorized:
        params = _execute_mixed_buy_member(
            admin, app, monkeypatch, tenant, proposal, risk,
            bearer=bearer, expected_buys=1, execution_workspace=execution_workspace,
        )
        buy_requests = (params,)
        if peer_proposals is not None and cancelled_side != "BUY":
            assert bearer is not None
            buying_peers = peer_proposals if buy_all_peers else peer_proposals[:1]
            with system.staged_system_engine(admin) as executor:
                for arm, peer in zip(("A1", "A2")[:len(buying_peers)], buying_peers, strict=True):
                    with executor.execution_options(isolation_level="REPEATABLE READ").begin() as writer:
                        v6._tenant(writer, peer)
                        assessed, *sales = writer.execute(_MATERIALIZE_O27, peer).mappings()
                        assert len(sales) == int(cancelled_side != "SELL")
                    assert (assessed["arm_code"], assessed["security_id"], assessed["accepted_delta_quantity"]) == (
                        arm, risk["security_id"], risk["accepted_delta_quantity"],
                    )
                    peer_params = _execute_mixed_buy_member(
                        admin, app, monkeypatch, tenant, peer, assessed, bearer=bearer,
                        expected_buys=len(buy_requests) + 1, execution_workspace=execution_workspace,
                    )
                    buy_requests += (peer_params,)
        if sibling_sell_market is not None:
            assert settle and sell_profile is not None and bearer is not None
            with admin.begin() as observer:
                prior_head, cash = observer.execute(text("""
                    SELECT p.head_economic_commit_ordinal,c.balance_minor::bigint
                    FROM dayu_platform.shadow_portfolios p JOIN dayu_platform.shadow_cash_accounts c
                      USING (tenant_id,portfolio_id,portfolio_version)
                    WHERE p.tenant_id=:tenant AND p.arm_code='Q0'
                """), params).one()
                assert prior_head == 3 and isinstance(cash, int)
            _activate_buy_config(admin, tenant, sibling_sell_market, deadline_us, monkeypatch,
                                 producer_body_sha256=sell_profile, expected=(1, 1, 1))
            if execution_workspace is None:
                sell_store, sell_scope, sell_claim, sell_params = _issue_mixed_execution_member(
                    admin, app, tenant, proposal, sell_risk, "SELL", bearer=bearer,
                )
                _verify_mixed_sell_ack(admin, app, monkeypatch, sell_store, sell_scope, sell_claim, sell_params, sell_risk,
                                       _MIXED_SELL_RELATIONS, predecessor=3, expected_cash=cash + 137 * 10 - 207)
            else:
                _, _, issued = _issue_mixed_execution_request(admin, app, tenant, proposal, sell_risk, "SELL", bearer=bearer)
                _verify_mixed_sell_cli(
                    admin, app, tenant, issued, sell_risk, execution_workspace, predecessor=3, expected_cash=cash + 137 * 10 - 207,
                )
        if peer_proposals is not None:
            assert sibling_sell_market is not None and sell_profile is not None and bearer is not None
            if cancelled_side != "BUY" and not buy_all_peers:
                _verify_mixed_peer_cap(
                    admin, app, monkeypatch, tenant, peer_proposals[1], sell_cancelled=cancelled_side == "SELL",
                )
            if cancelled_side != "SELL":
                prior_heads = (1, 1) if cancelled_side == "BUY" else (3, 3 if buy_all_peers else 2)
                _verify_assessed_sell_sources(
                    admin, app, monkeypatch, tenant, peer_proposals, (sibling_sell_market, deadline_us), sell_profile,
                    bearer=bearer, assessed_treatment=sell_treatment, prior_heads=prior_heads,
                    execution_workspace=execution_workspace,
                )
        if settle:
            _settle_mixed_buys(
                admin, app, monkeypatch, buy_requests, sibling_sell=sibling_sell_market is not None,
                assessed_treatment=assessed_treatment, job_routines_installed=job_routines_installed,
                peer_sell_cancelled=cancelled_side == "SELL",
                settlement_cli_workspace=settlement_cli_workspace,
            )
        return
    _, _, _, params = _issue_mixed_execution_member(admin, app, tenant, proposal, risk, "BUY", bearer=bearer)
    with admin.begin() as reader:
        durable = _read_economic_rows(reader, tenant, buy.fill._TABLES)
    with pytest.raises(DBAPIError) as denied, app.begin() as writer:
        v6._tenant(writer, params)
        writer.exec_driver_sql("SET LOCAL statement_timeout='24s'")
        writer.execute(v6._EXECUTE, params).one()
    assert isinstance(failure := denied.value.orig, CheckViolation)
    assert failure.diag.message_primary == "SHADOW_BUY_POPULATION_INVALID"
    assert "_read_single_buy_population_v1" in (failure.diag.context or "")
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, buy.fill._TABLES) == durable


def _verify_mixed_buy_ack(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, store: PostgresJobStore, scope: TenantScope,
    claim: JobClaim, params: Row, risk: RowMapping, *, expected_buys: int,
) -> None:
    """用原应用角色提交 BUY 后丢确认，复核同一组合效果与原 Job；不符时抛异常。"""
    assert isinstance(tenant := params["tenant"], UUID)
    with sell_admission._lose_ack(app, monkeypatch) as commits:
        with pytest.raises(DBAPIError, match="synthetic protected SELL commit acknowledgement loss"):
            with app.begin() as writer:
                v6._tenant(writer, params)
                writer.exec_driver_sql("SET LOCAL statement_timeout='24s'")
                writer.execute(v6._EXECUTE, params).one()
    assert len(commits)==1
    durable = _assert_mixed_buy_projection(admin, tenant, risk, expected_buys)
    with app.begin() as reader:
        assert reader.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != commits[0]
    result = execute_claimed_shadow_request(store, scope, claim)
    assert result.replayed
    assert [e["economic_commit_ordinal"] for e in loads(result.document.canonical_bytes)["effects"]]==[2,3]
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, buy.fill._TABLES)==durable
    receipt = complete_shadow_execution_job(store, scope, claim, result)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result==result.document


def _assert_mixed_buy_projection(
    admin: Engine, tenant: UUID, risk: RowMapping, expected_buys: int,
) -> dict[str, tuple[str, ...]]:
    """核对原 BUY 义务数量与风险对应的效果顺序，返回经济快照。账本行失配时抛断言。"""
    with admin.begin() as reader:
        durable = _read_economic_rows(reader, tenant, buy.fill._TABLES)
        assert len(durable["dayu_platform.execution_effect_bundles"])==2*expected_buys
        assert len(durable["dayu_platform.shadow_settlement_obligations"])==expected_buys
        keys = {"tenant": tenant, "portfolio": risk["portfolio_id"], "risk": risk["risk_verdict_id"]}
        assert reader.execute(text("""
            SELECT arm_code,effect_kind,economic_commit_ordinal
            FROM dayu_platform.execution_effect_bundles
            WHERE (tenant_id,portfolio_id,risk_verdict_id)=(:tenant,:portfolio,:risk)
            ORDER BY economic_commit_ordinal
        """), keys).all() == [(risk["arm_code"], "ADMISSION", 2), (risk["arm_code"], "FILL", 3)]
    return durable


def _execute_mixed_buy_member(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, proposal: Row, risk: RowMapping,
    *, bearer: bytes | None, expected_buys: int, execution_workspace: Path | None,
) -> Row:
    """签发并执行单个 BUY。返回可独立定位原 Q21 的请求键，回执或经济投影失配时抛断言。"""
    if execution_workspace is None:
        store, scope, claim, params = _issue_mixed_execution_member(admin, app, tenant, proposal, risk, "BUY", bearer=bearer)
        _verify_mixed_buy_ack(admin, app, monkeypatch, store, scope, claim, params, risk, expected_buys=expected_buys)
        return params
    _, _, issued = _issue_mixed_execution_request(admin, app, tenant, proposal, risk, "BUY", bearer=bearer)
    document = run_shadow_execution_cli(admin, app, issued, execution_workspace / issued.request_id.hex)
    _assert_mixed_buy_projection(admin, tenant, risk, expected_buys)
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert assert_cli_execution_references(observer, document, risk, predecessor=1) == ((2, 0), (3, 0), (3, 1), (3, 2))
    return {"tenant": tenant, "request": issued.request_id, "job": issued.job.job_id}


def _verify_mixed_sell_cli(
    admin: Engine, app: Engine, tenant: UUID, issued: IssuedShadowExecution, risk: RowMapping,
    workspace: Path, *, predecessor: int, expected_cash: int,
) -> None:
    """从真实 CLI 完成 SELL，独立核对原生流水、回执和经济投影。失配时抛断言。"""
    document = run_shadow_execution_cli(admin, app, issued, workspace / issued.request_id.hex)
    with admin.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert_cli_execution_references(observer, document, risk, predecessor=predecessor)
    keys: Row = {"tenant": tenant, "unit_id": risk["unit_id"], "portfolio": risk["portfolio_id"], "predecessor": predecessor}
    _assert_mixed_sell_projection(admin, keys, risk, (predecessor + 1, predecessor + 2), expected_cash)


def _settle_mixed_buys(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, requests: tuple[Row, ...], *,
    sibling_sell: bool, assessed_treatment: tuple[str, str], job_routines_installed: bool = False,
    peer_sell_cancelled: bool = False,
    settlement_cli_workspace: Path | None = None,
) -> None:
    """从已提交混合 BUY 的原 Q21 接续 O15，校验确认、到期领取与提交确认恢复。

    入队、日期、原生结算状态或独立读回不匹配时抛出数据库异常或断言。
    """
    with admin.begin() as conn:
        v6._tenant(conn, requests[0])
        pendings: tuple[Row, ...] = tuple(dict(conn.execute(settlement._OBLIGATION, params).mappings().one())
                                          for params in requests)
    install_native_buy_settlement(
        admin, mixed_assessed_buy=any(pending["arm_code"] in ("A1", "A2") for pending in pendings),
        job_routines_installed=job_routines_installed,
    )
    if sibling_sell:
        with admin.begin() as conn:
            p09_terminal.install_terminal_clock_fixture(conn)
    settled = settle_native_policy_buys(
        admin, app, pendings, monkeypatch, p09_terminal_clock=sibling_sell,
        settlement_cli_workspace=settlement_cli_workspace,
        sold_arms=frozenset(("Q0",)) if peer_sell_cancelled else frozenset(("Q0", "A1", "A2")) if sibling_sell else frozenset(),
    )
    for pending, retained in zip(pendings, settled, strict=True):
        assert retained.unit_id == pending["unit_id"] and retained.quantity == pending["quantity"]
        if retained.arm_code not in ("A1", "A2"):
            continue
        with admin.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(conn, requests[0])
            assert conn.execute(text("""
                SELECT q.state,q.consumption_disposition,
                       num_nonnulls(q.assessment_execution_evidence_id,q.evidence_version,q.evidence_sha256),
                       (q.assessment_execution_evidence_id,q.evidence_version,q.evidence_sha256)
                           =(t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256),
                       q.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(q),
                       t.treatment_reason,t.evidence_state,t.consumption_disposition
                FROM dayu_platform.unit_arm_continuation_checkpoints q
                JOIN dayu_platform.treatment_lines t
                  USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                         decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
                         portfolio_id,portfolio_version,portfolio_sha256,unit_id,unit_version,unit_sha256,
                         candidate_id,security_id)
                WHERE (q.tenant_id,q.portfolio_id,q.unit_id)=(:tenant_id,:portfolio_id,:unit_id)
            """), pending).one() == ("SETTLED", "USABLE", 3, True, True, *assessed_treatment, "USABLE")


def _install_mixed_execution_lanes(admin: Engine, *, authorized: bool) -> str:
    """为隔离管理引擎共装成员、SELL 和可选资金授权，返回 SELL 发行摘要。

    冻结字节或安装目录漂移时抛出断言或数据库异常。
    """
    with admin.begin() as installer:
        sell_admission._install(installer)
        for name, digest in sell_fill._PINS:
            installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
    install_sell_fill_t0_protected(admin)
    with admin.begin() as installer:
        for name, digest in (_O27_SQL, _MEMBER_REQUEST_SQL, _MIXED_SELL_SQL):
            installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        if authorized:
            for name, digest in (_G02_AUTH_SQL, _G02_BRIDGE_SQL):
                installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        profile = installer.exec_driver_sql("SELECT dayu_shadow_execution._verify_sell_t0_deployment_v1()").scalar_one()
        assert isinstance(profile, str)
    return profile


def _verify_mixed_sell(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, proposal: Row,
    configuration: tuple[NativeBuyMarket, int], *, authorized: bool,
) -> None:
    """从实际混合 Q42 执行原 SELL，核对资金拒绝回滚或授权后的成交。"""
    profile = _install_mixed_execution_lanes(admin, authorized=authorized)
    if authorized:
        _install_mixed_buy_profile(admin, profile)
        v6._assert_rejected(app, text("""
            UPDATE dayu_platform.unit_arm_continuation_checkpoints SET last_effect_kind='FILL'
            WHERE tenant_id=:tenant
        """), {"tenant": tenant}, "42501", "permission denied for table unit_arm_continuation_checkpoints")
        v6._assert_rejected(app, text("""
            UPDATE dayu_platform.shadow_position_lots SET settled_quantity=0 WHERE tenant_id=:tenant
        """), {"tenant": tenant}, "42501", "permission denied for table shadow_position_lots")
        _verify_native_string_encoding(admin)
        _authorize_mixed_opening(admin, monkeypatch, proposal)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as writer:
            v6._tenant(writer, proposal)
            _, risk = tuple(writer.execute(_MATERIALIZE_O27, proposal).mappings())
    market, deadline_us = configuration
    _activate_buy_config(admin, tenant, market, deadline_us, monkeypatch, producer_body_sha256=profile)
    store, scope, claim, params = _issue_mixed_execution_member(admin, app, tenant, proposal, risk, "SELL")
    native_rows = _MIXED_SELL_RELATIONS
    with admin.begin() as reader:
        before = _read_economic_rows(reader, tenant, native_rows)
        assert not before["dayu_platform.execution_effect_bundles"]
    if authorized:
        _verify_mixed_sell_ack(admin, app, monkeypatch, store, scope, claim, params, risk, native_rows)
        return
    for _ in range(2):
        with pytest.raises(DBAPIError) as denied, app.begin() as writer:
            v6._tenant(writer, params)
            writer.exec_driver_sql("SET LOCAL statement_timeout='24s'")
            writer.execute(v6._EXECUTE, params).one()
        assert isinstance(failure := denied.value.orig, CheckViolation)
        assert failure.diag.message_primary == "PG_RETAINED_RESOURCE_CLOSURE_INVALID"
        assert failure.diag.message_detail == _FUNDING_AUTH_MISSING
        assert "_commit_locked_sell_admission_v1" in (failure.diag.context or "")
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, native_rows)==before


def _verify_native_string_encoding(admin: Engine) -> None:
    """在独立数据库连接逐字节核对新旧 G02 字符串编码和拒绝行为。"""
    with admin.connect() as reader:
        with reader.begin():
            frozen = reader.exec_driver_sql("""
                SELECT source FROM dayu_shadow_execution.sell_t0_legacy_source_v1
                WHERE signature='dayu_platform.quote_pg_retained_canonical_string_v1(text)'
            """).scalar_one()
            assert isinstance(frozen, str)
            reader.exec_driver_sql(f"""
                CREATE FUNCTION pg_temp.original_quote(p_value text) RETURNS text LANGUAGE plpgsql
                SET search_path=pg_catalog,dayu_platform AS $oracle${frozen}$oracle$;
            """, execution_options=_NO_PARAMETERS)
            comparison = reader.exec_driver_sql("""
                WITH sample(value) AS (
                    SELECT chr(n) FROM generate_series(1,127) n
                    UNION ALL VALUES (''),('ASCII \u4e2d\u6587'),('caf\u00e9'),('emoji \U0001f642'),(repeat('a',4096))
                )
                SELECT count(*),bool_and(dayu_platform.quote_pg_retained_canonical_string_v1(value)=pg_temp.original_quote(value))
                FROM sample
            """).one()
            assert comparison==(132,True)
            for function in ("pg_temp.original_quote", "dayu_platform.quote_pg_retained_canonical_string_v1"):
                for invalid in (None, "e\u0301"):
                    with pytest.raises(DBAPIError) as blocked, reader.begin_nested():
                        reader.execute(text(f"SELECT {function}(:value)"), {"value": invalid}).one()
                    v6.runtime._assert_rejection(blocked.value, "23514", "PG_RETAINED_RESOURCE_CLOSURE_INVALID")
        reader.invalidate()


def _authorize_mixed_opening(admin: Engine, monkeypatch: pytest.MonkeyPatch, proposal: Row) -> None:
    """批准同一合成资金并以原开仓计划读取三臂独立资源。"""
    with admin.begin() as reader:
        v6._tenant(reader, proposal)
        portfolios = [dict(row) for row in reader.execute(text("""
            SELECT p.*,e.policy_snapshot_sha256 FROM dayu_platform.shadow_portfolios p
            JOIN dayu_platform.quant_experiments e USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
            WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
            ORDER BY array_position(ARRAY['Q0','A1','A2'],p.arm_code::text)
        """), proposal).mappings()]
        assert [p["arm_code"] for p in portfolios]==["Q0","A1","A2"]
        raw, _ = read_typed_opening_manifests(reader, portfolios[0])
        funding = read_typed_funding_identity(reader, portfolios[0])
    receipt_sha = funding["producer_receipt_sha256"]
    assert isinstance(receipt_sha, str)
    params = {**portfolios[0], "tenant": proposal["tenant"], "review": uuid4(), "raw_sha": sha256(raw).hexdigest(),
              "receipt_sha": receipt_sha}
    with monkeypatch.context() as fixture:
        fixture.setattr(reviewers, "_ROLE", "dayu_g02_funding_reviewer")
        with reviewers._reviewer(admin) as reviewer, reviewer.begin() as writer:
            v6._tenant(writer, params)
            assert len(writer.execute(_APPROVE_G02, params).scalar_one())==64
    with admin.begin() as reader:
        v6._tenant(reader, proposal)
        approval = reader.execute(text("""
            SELECT a.approved_at, pg_catalog.statement_timestamp() AS observed_at,
                   a.approval_sha256 = dayu_g02_funding._approval_sha256_v1(a) AS digest_matches,
                   (a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256)
                     = (e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256) AS policy_matches
            FROM dayu_g02_funding.approvals_v1 AS a
            JOIN dayu_platform.quant_experiments AS e
                USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
            WHERE a.review_id=:review AND a.tenant_id=:tenant_id
        """), params).one()
        assert approval.digest_matches is True and approval.policy_matches is True, (
            "G02 funding approval digest or policy differs from the original source"
        )
        assert approval.approved_at <= approval.observed_at, (
            f"G02 approval approved_at={approval.approved_at!s}, observed_at={approval.observed_at!s}"
        )
        resource_ids: set[str] = set()
        for portfolio in portfolios:
            plan = reader.execute(text("""
                SELECT dayu_platform._ledger_opening_plan_v2(:tenant_id,:portfolio_id,:portfolio_version)
            """), portfolio).scalar_one()
            assert [r["role"] for r in plan]==["OPENING_CASH","OPENING_POSITION","OPENING_POSITION"]
            for item in plan:
                assert item["source_identity"]["funding"]==funding
                resource_ids.add(item["resource_id"])
        assert len(resource_ids)==9


def _verify_mixed_sell_ack(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, store: PostgresJobStore, scope: TenantScope,
    claim: JobClaim, params: Row, risk: RowMapping, native_rows: tuple[str, ...],
    *, predecessor: int = 1, expected_cash: int = 2163,
) -> None:
    """调用原公开入口落地 SELL 后丢确认，核对原经济行和完成回执。"""
    with sell_admission._lose_ack(app, monkeypatch) as commits:
        with pytest.raises(DBAPIError, match="synthetic protected SELL commit acknowledgement loss"):
            with app.begin() as writer:
                v6._tenant(writer, params)
                writer.exec_driver_sql("SET LOCAL statement_timeout='24s'")
                writer.execute(v6._EXECUTE, params).one()
    assert len(commits)==1
    assert isinstance(tenant := params["tenant"], UUID)
    keys = {**params, "unit_id": risk["unit_id"], "portfolio": risk["portfolio_id"], "predecessor": predecessor}
    ordinals = (predecessor+1, predecessor+2)
    with admin.begin() as reader:
        durable = _read_economic_rows(reader, tenant, native_rows)
    with app.begin() as reader:
        assert reader.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()!=commits[0]
    result = execute_claimed_shadow_request(store, scope, claim)
    assert result.replayed
    payload = loads(result.document.canonical_bytes)
    assert [e["economic_commit_ordinal"] for e in payload["effects"]]==list(ordinals)
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, native_rows) == durable
    assert _assert_mixed_sell_projection(admin, keys, risk, ordinals, expected_cash) == [
        t["transaction_fingerprint"] for t in payload["transactions"]
    ]
    assert execute_claimed_shadow_request(store, scope, claim)==result
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, native_rows)==durable
    receipt = complete_shadow_execution_job(store, scope, claim, result)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result==result.document


def _assert_mixed_sell_projection(
    admin: Engine, keys: Row, risk: RowMapping, ordinals: tuple[int, int], expected_cash: int,
) -> list[str]:
    """核对原 SELL 裁决、订单、费用、现金、前驱与检查点，返回有序流水摘要。失配时抛断言。"""
    with admin.begin() as reader:
        effects = reader.execute(text("""
            SELECT effect_kind,unit_id,risk_verdict_id,verdict_sha256,economic_commit_ordinal
            FROM dayu_platform.execution_effect_bundles
            WHERE (tenant_id,portfolio_id,unit_id)=(:tenant,:portfolio,:unit_id) ORDER BY economic_commit_ordinal
        """), keys).all()
        assert effects == [(kind,risk["unit_id"],risk["risk_verdict_id"],risk["verdict_sha256"],ordinal)
                           for kind,ordinal in zip(("ADMISSION","FILL"),ordinals,strict=True)]
        assert reader.execute(text("""
            SELECT side,state,ordered_quantity,filled_quantity FROM dayu_platform.shadow_orders WHERE tenant_id=:tenant
              AND (portfolio_id,unit_id)=(:portfolio,:unit_id)
        """), keys).one()==("SELL","FILLED",10,10)
        assert reader.execute(text("""
            SELECT incremental_fee_minor FROM dayu_platform.shadow_fee_accruals WHERE tenant_id=:tenant
              AND (portfolio_id,unit_id)=(:portfolio,:unit_id)
        """), keys).scalar_one()==207
        assert reader.execute(text("""
            SELECT balance_minor,reserved_minor FROM dayu_platform.shadow_cash_accounts
            WHERE (tenant_id,portfolio_id)=(:tenant,:portfolio)
        """), keys).one()==(expected_cash,0)
        assert reader.execute(text("""
            SELECT economic_commit_ordinal,prior_commit_ordinal FROM dayu_platform.shadow_projection_receipts
            WHERE (tenant_id,portfolio_id)=(:tenant,:portfolio)
              AND subject_kind='ECONOMIC_COMMIT' AND economic_commit_ordinal>:predecessor
            ORDER BY economic_commit_ordinal
        """), keys).all()==[(ordinal,ordinal-1) for ordinal in ordinals]
        assert reader.execute(text("""
            SELECT c.state,c.row_version,c.last_effect_kind,c.last_effect_bundle_sha256=e.effect_bundle_sha256
            FROM dayu_platform.unit_arm_continuation_checkpoints c
            JOIN dayu_platform.execution_effect_bundles e
              ON (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
                =(c.tenant_id,c.last_effect_bundle_id,c.last_effect_bundle_version)
            WHERE (c.tenant_id,c.portfolio_id,c.unit_id)=(:tenant,:portfolio,:unit_id) AND e.effect_kind='FILL'
        """), keys).one()==("SETTLED",3,"FILL",True)
        transactions = list(reader.execute(text("""
            SELECT transaction_fingerprint FROM dayu_platform.shadow_ledger_transactions
            WHERE (tenant_id,portfolio_id)=(:tenant,:portfolio) AND economic_commit_ordinal>:predecessor
            ORDER BY economic_commit_ordinal,economic_transaction_ordinal
        """), keys).scalars())
    return transactions



def _verify_mixed_member_request(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, proposal: Row,
) -> None:
    """对同一实际混合提案验证成员签发、原子 ACK 恢复和原生领取。"""
    member_table = "dayu_shadow_execution.request_members_v1"
    relations = (v6._JOBS, v6._REQUESTS, v6._EVENTS, member_table, approvals.binding._BINDINGS)
    with admin.begin() as installer:
        for name, digest in (_O27_SQL, _MEMBER_REQUEST_SQL):
            installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        installer.exec_driver_sql("""
            CREATE FUNCTION dayu_shadow_execution._probe_member_claim_v1(
                uuid,uuid,uuid,uuid,bigint,text) RETURNS TABLE (risk_id uuid,ordinal integer,unit_id uuid)
            LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on AS $probe$
                SELECT (m.risk).risk_verdict_id,(m.line).line_ordinal,(m.slot).unit_id
                FROM dayu_shadow_execution._admit_member_execution_claim_v1($1,$2,$3,$4,$5,$6) m
            $probe$;
            ALTER FUNCTION dayu_shadow_execution._probe_member_claim_v1(uuid,uuid,uuid,uuid,bigint,text)
            OWNER TO dayu_platform_function_owner;
            REVOKE ALL ON FUNCTION dayu_shadow_execution._probe_member_claim_v1(uuid,uuid,uuid,uuid,bigint,text) FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION dayu_shadow_execution._probe_member_claim_v1(uuid,uuid,uuid,uuid,bigint,text)
            TO dayu_platform_app;
        """, execution_options=_NO_PARAMETERS)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as writer:
            v6._tenant(writer, proposal)
            buy_risk, sell_risk = tuple(writer.execute(_MATERIALIZE_O27, proposal).mappings())
    members: list[ShadowExecutionMember] = []
    for risk_row, side in zip((buy_risk, sell_risk), ("BUY", "SELL"), strict=True):
        members.append(ShadowExecutionMember(
            risk_row["proposal_line_ordinal"], risk_row["proposal_line_sha256"],
            risk_row["risk_verdict_id"], risk_row["verdict_sha256"], side,
        ))
    credentials, _ = v6._seed_request(admin, retained_proposal=proposal, enqueue_job=False)
    assert isinstance(bearer := credentials["bearer"], bytes)
    assert isinstance(proposal_id := proposal["proposal_id"], UUID)
    assert isinstance(version := proposal["proposal_version"], int)
    assert isinstance(proposal_sha := proposal["proposal_sha256"], str)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-member-request").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    nonce = uuid4()

    with admin.begin() as reader:
        before = _read_economic_rows(reader, tenant, relations)
        economic_before = _read_economic_rows(reader, tenant, _ECONOMIC)
    with pytest.raises(JobRepositoryFailureError):
        issue_shadow_execution_request(
            store, scope, request_id=nonce, proposal_id=proposal_id, proposal_version=version,
            proposal_sha256=proposal_sha, raw_bearer=bearer, member=replace(members[0], side="SELL"),
        )
    with pytest.raises(JobRepositoryFailureError):
        issue_shadow_execution_request(
            store, scope, request_id=uuid4(), proposal_id=proposal_id, proposal_version=version,
            proposal_sha256=proposal_sha, raw_bearer=bearer,
        )
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, relations) == before
    commits: list[int] = []
    actual_commit = app.dialect.do_commit

    def lose_first_ack(conn: PoolProxiedConnection) -> None:
        """先执行真实提交，再对第一次调用丢确认。"""
        driver = conn.driver_connection
        assert isinstance(driver, PsycopgConnection)
        commits.append(driver.info.backend_pid)
        actual_commit(conn)
        if len(commits)==1:
            driver.close()
            raise OperationalError("synthetic member request acknowledgement loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", lose_first_ack)
        issued = issue_shadow_execution_request(
            store, scope, request_id=nonce, proposal_id=proposal_id, proposal_version=version,
            proposal_sha256=proposal_sha, raw_bearer=bearer, member=members[0],
        )
    assert issued.replayed and len(set(commits))==2 and issued.request_id!=nonce
    with pytest.raises(JobStateConflictError, match="SHADOW_REQUEST_CONFLICT"):
        issue_shadow_execution_request(
            store, scope, request_id=nonce, proposal_id=proposal_id, proposal_version=version,
            proposal_sha256=proposal_sha, raw_bearer=bearer, member=members[1],
        )
    with admin.begin() as reader:
        rows = _read_economic_rows(reader, tenant, relations)
        assert all(len(rows[name])==len(before[name])+1 for name in relations)
        durable = reader.execute(text("""
            SELECT m.nonce,m.request_record_sha256,m.risk_verdict_id,j.payload_bytes,
                   m.xmin::text,b.xmin::text,q.xmin::text,j.xmin::text,e.xmin::text
            FROM dayu_shadow_execution.request_members_v1 m
            JOIN dayu_shadow_execution.shadow_execution_requests q USING (tenant_id,request_id)
            JOIN dayu_fill_control.request_config_binding_v1 b USING (tenant_id,request_id)
            JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(q.tenant_id,q.job_run_id)
            JOIN dayu_platform.job_events e ON (e.tenant_id,e.job_run_id)=(q.tenant_id,q.job_run_id)
            WHERE (m.tenant_id,m.request_id)=(:tenant,:request)
        """), {"tenant": tenant, "request": issued.request_id}).one()
        assert durable[:4] == (nonce, issued.request_record_sha256, members[0].risk_verdict_id, issued.job.payload.canonical_bytes)
        assert len(set(durable[4:]))==1

    sell_issue = issue_shadow_execution_request(
        store, scope, request_id=uuid4(), proposal_id=proposal_id, proposal_version=version,
        proposal_sha256=proposal_sha, raw_bearer=bearer, member=members[1],
    )
    assert sell_issue.request_id!=issued.request_id and not sell_issue.replayed
    call = text("""
        SELECT * FROM dayu_shadow_execution._probe_member_claim_v1(
            :tenant,:request,:job,:attempt,:fence,:lease_token)
    """)
    expected = {
        issued.job.job_id: (issued.request_id, members[0], buy_risk["unit_id"]),
        sell_issue.job.job_id: (sell_issue.request_id, members[1], sell_risk["unit_id"]),
    }
    for _ in members:
        claim = store.claim(scope, "synthetic-member-request")
        assert claim is not None
        request_id, member, unit_id = expected.pop(claim.job_id)
        keys = {"tenant": tenant, "request": request_id, "job": claim.job_id, "attempt": claim.attempt_id,
                "fence": claim.lease.fence, "lease_token": claim.lease.raw_token}
        v6._assert_rejected(app, call, {**keys, "lease_token": "0"*64}, "55000", "SHADOW_CLAIM_LOST")
        with app.begin() as reader:
            v6._tenant(reader, keys)
            assert reader.execute(call, keys).one() == (member.risk_verdict_id, member.line_ordinal, unit_id)
    assert not expected
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, _ECONOMIC)==economic_before


def test_g02_funding_approval_binds_exact_native_bytes_and_experiment(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """经独立登录批准原生封存资金，在私有 Q15 读取中检验范围和完整字节。"""
    admin, app = shadow_v6_candidate_pg
    lot = OpeningLot(uuid4(), uuid4())
    keys, market, _, _, _ = _stage_preproposal(
        admin, monkeypatch, forward_reference=True, opening_lots=(lot,), observe_opening_lot=True,
    )
    assert isinstance(tenant := keys["tenant_id"], UUID)
    read = text("""
        SELECT * FROM dayu_platform._read_authorized_g02_funding_v1(
            :tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
    """)
    with admin.begin() as installer:
        _install_sources(installer)
        name, digest = _G02_AUTH_SQL
        installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        v6._tenant(installer, keys)
        funding = read_typed_funding_identity(installer, keys)
        raw, _ = read_typed_opening_manifests(installer, keys)
        arm_rows = installer.execute(text("""
            SELECT arm_code,arm_id FROM dayu_platform.quant_experiment_arms
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
        """), keys).mappings()
        arms = {row["arm_code"]: row["arm_id"] for row in arm_rows}
        peers: dict[str, Row] = {}
        stamp = installer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        for arm in ("A1", "A2"):
            peer = buy_fixture._seed_portfolio(
                installer, keys, tenant, stamp, market, registered_arm_id=arms[arm], registered_arm_code=arm,
                opening_ids=OpeningResourceIds(uuid4(), uuid4(), (replace(lot, lot=uuid4(), transaction=uuid4()),)),
                shared_funding=funding if arm=="A1" else None,
            )
            peers[arm] = {**peer, "tenant": tenant}
        original = _read_economic_rows(installer, tenant, (*_INPUTS, *_ECONOMIC, "dayu_platform.quant_artifacts"))
    assert isinstance(receipt_sha := funding["producer_receipt_sha256"], str)
    params = {**keys, "raw_sha": sha256(raw).hexdigest(), "receipt_sha": receipt_sha, "review": uuid4()}
    v6._assert_rejected(app, _APPROVE_G02, params, "42501", "permission denied for schema dayu_g02_funding")
    v6._assert_rejected(app, read, keys, "42501", "permission denied for function _read_authorized_g02_funding_v1")
    with admin.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as missing, owner.begin_nested():
            owner.execute(read, keys).one()
        v6.runtime._assert_rejection(missing.value, "23514", "G02_FUNDING_APPROVAL_INVALID")
    with monkeypatch.context() as fixture:
        fixture.setattr(reviewers, "_ROLE", "dayu_g02_funding_reviewer")
        with reviewers._reviewer(admin) as reviewer:
            v6._assert_rejected(reviewer, _APPROVE_G02, {**params, "tenant_id": uuid4()}, "42501", "G02_FUNDING_AUTHORIZATION_DENIED")
            for field in ("raw_sha", "receipt_sha", "policy_snapshot_sha256"):
                v6._assert_rejected(reviewer, _APPROVE_G02, {**params, field: "f"*64}, "23514", "G02_FUNDING_APPROVAL_INVALID")
            accepted: str | None = None
            ack = "synthetic G02 funding approval acknowledgement loss"
            original_commit = reviewer.dialect.do_commit
            with reviewer.connect() as writer:
                backend = writer.connection.driver_connection

                def lose_ack(conn: PoolProxiedConnection) -> None:
                    """在第一次实际提交批准后丢弃客户端确认。"""
                    original_commit(conn)
                    if conn.driver_connection is backend:
                        raise OSError(ack)

                with monkeypatch.context() as lost_ack:
                    lost_ack.setattr(reviewer.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=ack), writer.begin():
                        v6._tenant(writer, params)
                        accepted = writer.execute(_APPROVE_G02, params).scalar_one()
                writer.invalidate()
            assert isinstance(accepted, str) and len(accepted)==64
            with reviewer.begin() as retry:
                v6._tenant(retry, params)
                assert retry.connection.driver_connection is not backend
                assert retry.execute(_APPROVE_G02, params).scalar_one()==accepted
            v6._assert_rejected(reviewer, _APPROVE_G02, {**params, "review": uuid4()}, "23505", "G02_FUNDING_APPROVAL_CONFLICT")
    with admin.begin() as owner:
        v6._tenant(owner, keys)
        approval = owner.execute(text("""
            SELECT to_jsonb(a) FROM dayu_g02_funding.approvals_v1 a WHERE a.tenant_id=:tenant
        """), keys).scalar_one()
        assert approval.pop("approval_sha256")==accepted
        assert codec._domain_hash("DAYU_STAGED_G02_FUNDING_APPROVAL_V1", codec._canonical(approval))==accepted
        assert _read_economic_rows(owner, tenant, (*_INPUTS, *_ECONOMIC, "dayu_platform.quant_artifacts"))==original
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        for binding in (keys, peers["A1"]):
            retained = owner.execute(read, binding).mappings().one()
            assert (retained["identity"], retained["raw_bytes"], retained["approval_sha256"]) == (funding, raw, accepted)
        with pytest.raises(DBAPIError) as swapped, owner.begin_nested():
            owner.execute(read, peers["A2"]).one()
        v6.runtime._assert_rejection(swapped.value, "23514", "G02_FUNDING_APPROVAL_INVALID")


def test_staged_o27_uses_original_policy_and_lot_cash_bounds(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用原 Q09、R19 和基线预算验证整手缩量、拒绝与可行卖出。业务值失配时抛异常。"""
    admin, _ = shadow_v6_candidate_pg
    keys, *_ = _stage_preproposal(admin, monkeypatch, forward_reference=True, lot_size=2)
    call = text("""
        SELECT x.* FROM dayu_platform.quant_policy_snapshots p
        CROSS JOIN LATERAL dayu_platform._bound_staged_o27_opening_v1(
            json_populate_record(NULL::dayu_platform.trade_proposal_lines,CAST(:line AS json)),
            json_populate_record(NULL::dayu_platform.baseline_allocation_lines,CAST(:baseline AS json)),p,
            CAST(:limits AS json),CAST(:sellable AS numeric)) x
        WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """)
    with admin.begin() as owner:
        _install_sources(owner)
        name, digest = _O27_SQL
        owner.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        v6._tenant(owner, keys)
        limits = {"maximum_target_quantity": 22, "maximum_incremental_buy_quantity": 8,
                  "maximum_incremental_buy_cash_minor": 650, "maximum_fill_quantity_per_event": 20}
        buy_line = {"current_quantity": 10, "baseline_target_quantity": 30,
                    "proposed_target_quantity": 24, "line_disposition": "ACTIONABLE"}
        buy_basis = {"current_quantity": 10, "baseline_target_quantity": 30, "delta_quantity": 20, "lot_size": 2,
                     "reference_price_minor": 100, "required_cash_minor": 2000, "eligibility_disposition": "ELIGIBLE"}
        args = {**keys, "line": dumps(buy_line), "baseline": dumps(buy_basis), "sellable": 0}
        assert owner.execute(call, {**args, "limits": dumps(limits)}).one() == (16, "REDUCE", "CASH_LIMIT")
        assert owner.execute(call, {**args, "limits": dumps({**limits, "maximum_incremental_buy_quantity": 1})}).one() == (
            10, "REJECT", "POSITION_LIMIT",
        )
        assert owner.execute(call, {**args,
            "line": dumps({**buy_line, "baseline_target_quantity": 2, "proposed_target_quantity": 2}),
            "baseline": dumps({**buy_basis, "baseline_target_quantity": 2, "delta_quantity": -8, "required_cash_minor": 0}),
            "limits": dumps({**limits, "maximum_target_quantity": 1, "maximum_incremental_buy_cash_minor": 0}),
            "sellable": 8,
        }).one() == (2, "ACCEPT", "ACCEPTED")

        for disposition in ("CANCELLED", "FAILED_CLOSED", "INELIGIBLE"):
            with pytest.raises(DBAPIError) as blocked, owner.begin_nested():
                owner.execute(call, {**args, "limits": dumps(limits),
                                     "line": dumps({**buy_line, "line_disposition": disposition})}).one()
            assert isinstance(failure := blocked.value.orig, CheckViolation)
            assert failure.diag.message_primary == "O27_RISK_SOURCE_INVALID"


def _verify_staged_o27_risk(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID,
    proposals: list[Row], constructs: dict[str, ProposalConstructionV1], *, cancelled_lines: tuple[Row, ...] = (),
) -> None:
    """验证混合 Q41 到原生 Q42 的整批风险写入和回执恢复。父键、数量或快照失配时抛异常。"""
    q42 = ("dayu_platform.risk_verdicts",)
    immutable = (*_ECONOMIC, *_INPUTS, *_BASELINE_RELS, "dayu_platform.quant_artifacts",
                 "dayu_platform.trade_proposals", "dayu_platform.trade_proposal_lines",
                 "dayu_platform.shadow_admission_receipts", "dayu_platform.shadow_orders",
                 "dayu_platform.shadow_reservations", "dayu_platform.execution_effect_bundles")
    with admin.begin() as installer:
        name, digest = _O27_SQL
        installer.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        installer.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._probe_o27_missing_verdict() RETURNS trigger
            LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
                IF NEW.proposal_line_ordinal=1 AND current_setting('fixture.o27_skip',true)='on' THEN
                    RETURN NULL;
                END IF;
                RETURN NEW;
            END;
            $probe$;
            CREATE TRIGGER o27_missing_verdict_probe BEFORE INSERT ON dayu_platform.risk_verdicts
                FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o27_missing_verdict();
        """, execution_options=_NO_PARAMETERS)
        before = _read_economic_rows(installer, tenant, immutable)
        no_risk = _read_economic_rows(installer, tenant, q42)
        assert not no_risk[q42[0]]
    _verify_o27_snapshot_drift(admin, proposals[0])
    v6._assert_rejected(app, _MATERIALIZE_O27, proposals[0], "42501",
                        "permission denied for function materialize_staged_o27_opening_risk_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _MATERIALIZE_O27, {**proposals[0], "proposal_sha256": "f"*64}, "23514", "O27_RISK_SOURCE_INVALID")
        with pytest.raises(DBAPIError) as tail, rr.begin() as writer:
            v6._tenant(writer, proposals[0])
            writer.exec_driver_sql("SET LOCAL fixture.o27_skip='on'")
            writer.execute(_MATERIALIZE_O27, proposals[0]).all()
        assert isinstance(failure := tail.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O27_RISK_WRITE_INVALID", failure.diag.context
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, q42) == no_risk
        issued: list[list[Row]] = []
        for proposal in proposals:
            rows: list[Row] = []
            ack = "synthetic O27 risk population acknowledgement loss"
            original_commit = executor.dialect.do_commit
            with rr.connect() as writer:
                backend = writer.connection.driver_connection

                def lose_ack(conn: PoolProxiedConnection) -> None:
                    """实际提交 Q42 后丢弃本物理连接的确认。失配时抛异常。"""
                    original_commit(conn)
                    if conn.driver_connection is backend:
                        raise OSError(ack)

                with monkeypatch.context() as patch:
                    patch.setattr(executor.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=ack), writer.begin():
                        v6._tenant(writer, proposal)
                        rows = [dict(row) for row in writer.execute(_MATERIALIZE_O27, proposal).mappings()]
                writer.invalidate()
            assert isinstance(arm := proposal["arm_code"], str)
            cancelled = {line["line_ordinal"] for line in cancelled_lines if line["arm_code"] == arm}
            expected = [(0, "ACCEPT", 0 if arm == "A2" else 2), (1, "ACCEPT", {"Q0": -10, "A1": -4, "A2": -8}[arm])]
            assert [(row["proposal_line_ordinal"], row["verdict"], row["accepted_delta_quantity"]) for row in rows] == [
                item for item in expected if item[0] not in cancelled
            ]
            for row in rows:
                assert construct_risk_content_v1(c0._record(row, "created_at", "verdict_sha256"),
                                                 proposal=constructs[arm]).sha256 == row["verdict_sha256"]
            issued.append(rows)
            with admin.begin() as reader:
                durable = _read_economic_rows(reader, tenant, q42)
            with rr.begin() as retry:
                v6._tenant(retry, proposal)
                assert retry.connection.driver_connection is not backend
                assert [dict(row) for row in retry.execute(_MATERIALIZE_O27, proposal).mappings()] == rows
            with admin.begin() as reader:
                assert _read_economic_rows(reader, tenant, q42) == durable
    with admin.begin() as reader:
        assert sum(map(len, issued)) == len(_read_economic_rows(reader, tenant, q42)[q42[0]]) == 6 - len(cancelled_lines)
        assert _read_economic_rows(reader, tenant, immutable) == before
    _verify_staged_o27_execution_member(admin, app, tenant, issued, cancelled_lines=cancelled_lines)


def _verify_staged_o27_execution_member(
    admin: Engine, app: Engine, tenant: UUID, issued: list[list[Row]], *, cancelled_lines: tuple[Row, ...],
) -> None:
    """验证原受保护 owner 可按 Q41/Q42 完整键读取混合成员，禁止请求串接及副作用。"""
    buy, sell = ({**row, "tenant": tenant, "side": side} for row, side in zip(issued[0], ("BUY", "SELL"), strict=True))
    function = "_read_staged_o27_execution_member_v1"
    v6._assert_rejected(app, _O27_EXECUTION_MEMBER, buy, "42501", f"permission denied for function {function}")
    # 原 O28 路径用 READ COMMITTED，在获取经济资源锁前后读同一不可变来源。
    with admin.execution_options(isolation_level="READ COMMITTED").begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(reader, buy)
        reader.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        for params in (buy, sell):
            source = reader.execute(_O27_EXECUTION_MEMBER, params).mappings().one()
            assert source["proposal"]["expected_line_count"] == 3
            assert source["line"]["line_ordinal"] == params["proposal_line_ordinal"]
            assert source["line"]["line_sha256"] == params["proposal_line_sha256"]
            assert (source["risk_id"], source["verdict_sha"], source["slot_unit_id"]) == (
                params["risk_verdict_id"], params["verdict_sha256"], params["unit_id"],
            )
            assert isinstance(source["execution_window_id"], UUID)
        with pytest.raises(DBAPIError) as wrong_tenant, reader.begin_nested():
            reader.execute(_O27_EXECUTION_MEMBER, {**buy, "tenant_id": uuid4()}).one()
        v6.runtime._assert_rejection(wrong_tenant.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
        cancelled_splices = tuple(
            {**(buy if line["line_ordinal"] == 0 else sell),
             **{key: line[key] for key in ("proposal_id", "proposal_version", "proposal_sha256")},
             "proposal_line_ordinal": line["line_ordinal"], "proposal_line_sha256": line["line_sha256"]}
            for line in cancelled_lines
        )
        for wrong in (
            *cancelled_splices,
            {**buy, "risk_verdict_id": sell["risk_verdict_id"], "verdict_sha256": sell["verdict_sha256"]},
            {**buy, "proposal_line_sha256": sell["proposal_line_sha256"]},
            {**sell, "side": "BUY"},
            {**issued[2][0], "side": "BUY"},
        ):
            with pytest.raises(DBAPIError) as denied, reader.begin_nested():
                reader.execute(_O27_EXECUTION_MEMBER, wrong).one()
            assert isinstance(failure := denied.value.orig, CheckViolation)
            assert failure.diag.message_primary == "O27_EXECUTION_MEMBER_INVALID"

    # 单条正额 Q42 尚不足以授权。观察缺失兄弟判定后回滚合成故障。
    with admin.begin() as owner:
        v6._tenant(owner, buy)
        with pytest.raises(DBAPIError) as missing, owner.begin_nested():
            owner.exec_driver_sql("""
                ALTER TABLE dayu_platform.risk_verdicts DISABLE TRIGGER staged_o27_risk_immutable_v1
            """)
            removed = owner.execute(text("""
                DELETE FROM dayu_platform.risk_verdicts
                WHERE (tenant_id,risk_verdict_id)=(:tenant_id,:risk_verdict_id) RETURNING risk_verdict_id
            """), sell).scalar_one()
            assert removed == sell["risk_verdict_id"]
            owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            owner.execute(_O27_EXECUTION_MEMBER, buy).one()
        assert isinstance(failure := missing.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O27_EXECUTION_MEMBER_INVALID"


def _verify_o27_snapshot_drift(admin: Engine, proposal: Row) -> None:
    """在回滚前测试当前现金变化能否仍命中原捕获。未拒绝陈旧捕获时抛异常。"""
    capture = text("""
        SELECT dayu_platform._assert_staged_o27_opening_current_v1(
            b,p,dayu_platform.parse_pg_retained_canonical_document_v1(e.inline_bytes))
        FROM dayu_platform.baseline_allocation_batches b
        JOIN dayu_platform.quant_policy_snapshots p USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        JOIN dayu_platform.quant_artifacts a
          ON (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
            =(b.tenant_id,b.baseline_input_artifact_id,b.baseline_input_artifact_version,b.baseline_input_artifact_content_sha256)
        CROSS JOIN LATERAL (
            SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes)->'own_economic_capture' AS identity
        ) c
        JOIN dayu_platform.quant_artifacts e ON
            (e.tenant_id,e.artifact_id,e.artifact_version,e.artifact_content_sha256)
            =(b.tenant_id,(c.identity->>'artifact_id')::uuid,(c.identity->>'artifact_version')::bigint,
              c.identity->>'artifact_content_sha256')
        WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
            =(:tenant_id,:baseline_allocation_batch_id,:baseline_version,:baseline_sha256)
    """)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, proposal)
        with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
            assert owner.execute(_DRIFT_CASH, proposal).scalar_one() is not None
            owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            owner.execute(capture, proposal).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O27_RISK_SNAPSHOT_DRIFT"


def _verify_mixed_c0_proposals(
    reader: Connection, args: list[Row], ranges: list[list[Row]], receipt: c0.FixtureValue,
    *, fallback_ordinal: int | None, cancelled_ordinal: int | None,
) -> dict[str, ProposalConstructionV1]:
    """用独立 C0 构造器核对实际三臂提案，并复算不合格行集合摘要。失配时抛异常。"""
    ineligible_lines: list[Row] = []
    results: dict[str, ProposalConstructionV1] = {}
    for arm_args, lines in zip(args, ranges, strict=True):
        header = dict(reader.execute(text("""
            SELECT * FROM dayu_platform.trade_proposals WHERE tenant_id=:tenant_id AND arm_code=:arm_code
        """), arm_args).mappings().one())
        policy = dict(reader.execute(text("""
            SELECT policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,risk_t1_fallback_sha256
            FROM dayu_platform.quant_policy_snapshots WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
        """), arm_args).mappings().one())
        anchor = {key: header[key] for key in (*proposal_fixture._SCOPE, "proposal_policy_sha256", "reducer_version")}
        anchor.update({name: policy[name] for name in original_scope._POLICY_KEY})
        seed = {key: header[key] for key in (*proposal_fixture._SCOPE, "proposal_id", "proposal_version",
                                            "proposal_policy_sha256", "reducer_version", *c0._COUNTS)}
        expected = []
        entries = []
        for line in lines:
            source = reader.execute(text("""
                SELECT to_jsonb(t) AS treatment,u.market_event_snapshot_sha256,b.lot_size
                FROM dayu_platform.treatment_lines t
                JOIN dayu_platform.quant_experiment_units u USING (
                    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
                JOIN dayu_platform.baseline_allocation_lines b USING (tenant_id,baseline_allocation_batch_id,baseline_version,baseline_sha256,
                    unit_id,unit_version,unit_sha256,candidate_id,security_id)
                WHERE (t.tenant_id,t.treatment_line_id,t.treatment_line_version)
                    =(:tenant_id,:treatment_line_id,:treatment_line_version)
            """), line).mappings().one()
            risk = {"lot_size": source["lot_size"], "market_snapshot_sha256": source["market_event_snapshot_sha256"],
                    "portfolio_snapshot_sha256": arm_args["baseline_input_artifact_content_sha256"],
                    "risk_policy_sha256": policy["risk_t1_fallback_sha256"]}
            expected.append(c0._record({key: line[key] for key in (*c0._EXPECTED_KEYS, "baseline_line_ordinal",
                                                                    "baseline_line_sha256")}))
            entries.append(PopulationLineInputV1(c0._record(source["treatment"], "created_at", "treatment_line_sha256"),
                                                  c0._record(line, "created_at", "line_sha256", "proposal_sha256"), c0._record(risk)))
        result = construct_proposal_v1(c0._record(anchor), c0._record(seed), tuple(expected), tuple(entries))
        assert isinstance(arm := header["arm_code"], str)
        results[arm] = result
        assert result.proposal.sha256 == header["proposal_sha256"]
        assert [entry.sha256 for entry in result.ordered_lines] == [line["line_sha256"] for line in lines]
        assert (result.input_fingerprint.sha256,result.manifests.units.sha256,result.manifests.securities.sha256,
                result.manifests.baseline_treatment.sha256,result.manifests.lines.sha256) == tuple(header[name] for name in c0._ROOTS)
        dispositions = ["ACTIONABLE", "ACTIONABLE", "INELIGIBLE"]
        if fallback_ordinal is not None and arm in ("A1", "A2"):
            dispositions[fallback_ordinal] = "FALLBACK"
            selected = lines[fallback_ordinal]
            assert selected["proposed_target_quantity"] == selected["baseline_target_quantity"]
            assert selected["treatment_reason"] == "FALLBACK"
        if cancelled_ordinal is not None and arm in ("A1", "A2"):
            dispositions[cancelled_ordinal] = "CANCELLED"
            selected = lines[cancelled_ordinal]
            assert selected["proposed_target_quantity"] == selected["current_quantity"] != selected["baseline_target_quantity"]
            assert (selected["treatment_reason"], selected["closed_reason"], selected["fallback_marker"]) == (
                "CANCELLED", "CANCEL_REQUESTED", None,
            )
        assert header["fallback_count"] == dispositions.count("FALLBACK")
        assert header["cancelled_count"] == dispositions.count("CANCELLED")
        assert [line["line_disposition"] for line in lines] == dispositions
        ineligible_lines.append(lines[-1])
    batch = reader.execute(text("""
        SELECT * FROM dayu_platform.quant_decision_batches WHERE (tenant_id,decision_batch_id,decision_batch_version)
            =(:tenant_id,:decision_batch_id,:decision_batch_version)
    """), args[0]).mappings().one()
    shared = ("arm_id","arm_code","portfolio_id","portfolio_version","portfolio_sha256",
              "unit_id","unit_version","unit_sha256","candidate_id","security_id")
    for key, domain, suffix in (
        ("ineligible_treatment_root_sha256","DAYU_O26_INELIGIBLE_TREATMENTS_V1",(
            "baseline_allocation_batch_id","baseline_version","baseline_sha256","baseline_line_ordinal","baseline_line_sha256",
            "treatment_line_id","treatment_line_version","treatment_line_sha256")),
        ("ineligible_proposal_line_root_sha256","DAYU_O26_INELIGIBLE_PROPOSAL_LINES_V1",(
            "proposal_id","proposal_version","proposal_sha256","line_ordinal","line_sha256")),
    ):
        members: list[JsonValue] = [[str(value) if isinstance(value, UUID) else value
                                    for name in (*shared, *suffix) if isinstance(value := line[name], (UUID, str, int))]
                                   for line in ineligible_lines]
        assert all(len(member) == len(shared)+len(suffix) for member in members if isinstance(member, list))
        assert batch[key] == codec._domain_hash(domain, codec._canonical(members))
    assert batch["ineligible_finalization_receipt_id"] == receipt
    return results


def test_staged_o29_projection_matches_original_reducer(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """独立比较 PostgreSQL O29 与 Python reducer 的完整优先级。数量或原因不同时抛异常。"""
    admin, _ = shadow_v6_candidate_pg
    project = text("""
        SELECT treated_target_quantity,treatment_reason,fallback_marker,closed_reason
        FROM dayu_platform._project_staged_o29_treatment_v1(
            json_populate_record(NULL::dayu_platform.baseline_allocation_lines,CAST(:line AS json)),
            json_populate_record(NULL::dayu_platform.quant_policy_snapshots,CAST(:policy AS json)),
            json_populate_record(NULL::dayu_platform.unit_primary_treatment_bindings,CAST(:binding AS json)),:decision)
    """)
    state = treatment_reducer.EvidenceStateV1
    disposition = treatment_reducer.ConsumptionDispositionV1
    choice = treatment_reducer.AssessmentDecisionV1
    cases = (
        (state.VALIDATED, disposition.USABLE, choice.SUPPORT, True),
        (state.VALIDATED, disposition.USABLE, choice.CAUTION, True),
        (state.VALIDATED, disposition.USABLE, choice.REJECT, True),
        (state.ABSTAINED, disposition.USABLE, choice.ABSTAIN, True),
        (state.OUTPUT_REJECTED, disposition.USABLE, choice.SUPPORT, False),
        (state.NO_USABLE_RESULT, disposition.USABLE, choice.SUPPORT, False),
        (state.NO_USABLE_RESULT, disposition.AUDIT_ONLY_CANCELLED, choice.SUPPORT, False),
        (state.NO_USABLE_RESULT, disposition.AUDIT_ONLY_DEADLINE, choice.SUPPORT, False),
        (state.NO_USABLE_RESULT, disposition.AUDIT_ONLY_INTEGRITY, choice.SUPPORT, False),
    )
    with admin.begin() as conn:
        o49.install_ineligible_treatment_fixture(conn)
        name, digest = _O29_SQL
        conn.exec_driver_sql(_pinned(_SQL / name, digest).decode(), execution_options=_NO_PARAMETERS)
        for arm in treatment_reducer.TreatmentArmCodeV1:
            identity = treatment_oracle._identity(arm)
            policy = treatment_oracle._policy()
            eligibility = treatment_oracle._eligible_authority()
            for evidence_state, consumption, decision, present in cases:
                evidence = None if arm is treatment_reducer.TreatmentArmCodeV1.Q0 else treatment_oracle._evidence(
                    identity, evidence_state=evidence_state, disposition=consumption, decision=decision,
                    assessment_present=present, failure_code=None if present else "SYNTHETIC_FAILURE",
                )
                binding: dict[str, JsonValue] = {} if evidence is None else {
                    "binding_id": str(evidence.binding.binding_id), "evidence_state": evidence_state.value,
                    "consumption_disposition": consumption.value, "assessment_present": present,
                }
                for target in (700, 1000, 2000):
                    allocation = treatment_oracle._eligible_line(identity, 1000, target)
                    result = treatment_reducer.reduce_treatment_line_v1(identity, allocation, eligibility, policy, evidence)
                    actual = conn.execute(project, {
                        "line": dumps({"arm_code": arm.value, "current_quantity": 1000, "baseline_target_quantity": target,
                                       "delta_quantity": allocation.delta_quantity, "lot_size": 100,
                                       "eligibility_disposition": eligibility.result.value}),
                        "policy": dumps({"caution_cap_ppm": policy.caution_cap_ppm, "lot_rounding": "TOWARD_ZERO"}),
                        "binding": dumps(binding), "decision": decision.value if present else None,
                    }).one()
                    assert actual == (
                        result.treated_target_quantity, result.treatment_reason.value, result.fallback_marker,
                        None if result.closed_reason is None else result.closed_reason.value,
                    )


def _verify_o29_on_published_o16(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, unit: Row, reference: R21ReferenceFixture,
    decision: AssessmentDecisionV1 | None, *, shared_opening: bool = False, cancelled_binding: Row | None = None,
    native_billing: bool = False, rejected_payload: rejected_assessment.RejectedPayload | None = None,
    native_accepted: bool = False,
    research_cli_workspace: Path, native_proof: _MixedNativeProof | None = None,
) -> tuple[Row, list[Row]]:
    """从 Q23 和原 O01/Q39 执行首次提交及重放。返回原生键和行，父链失配时抛异常。"""
    with admin.begin() as reader:
        v6._tenant(reader, unit)
        arms: Row = {
            f"{row['arm_code'].lower()}_{field}": row[field]
            for row in reader.execute(_READ_SLOTS, unit).mappings()
            if row["arm_code"] != "Q0" for field in ("arm_id", "arm_code")
        }
    v6._assert_rejected(app, _MATERIALIZE_O29, unit, "42501",
                        "permission denied for function materialize_staged_o29_eligible_treatment_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        if cancelled_binding is not None:
            assert decision is None and rejected_payload is None
            binding = cancelled_binding
        else:
            v6._assert_rejected(rr, _MATERIALIZE_O29, unit, "23514", "O29_TREATMENT_ASSESSMENT_INVALID")
            assert isinstance(market_sha := reference.artifact["artifact_content_sha256"], str)
            expected_market = (market_sha, reference.market_bytes_sha256)
            build_outcome = (
                partial(cost_writers._provider_outcome, usage_kind=cost_writers.UsageKindV1.UNAVAILABLE)
                if native_billing else research._typed_outcome
            )
            if native_proof is not None:
                build_outcome = _complete_reject_outcome
            if rejected_payload is not None or native_accepted:
                case = rejected_payload if rejected_payload is not None else decision
                assert case is not None
                keys, raw, _, envelope_sha, usage_sha = rejected_assessment.commit_research_source(
                    admin, app, executor, unit, payload_case=case, expected_market=expected_market,
                    guarded_hold=native_billing, build_outcome=build_outcome,
                )
                completed = run_research_cli_continuation_job(admin, app, executor, keys, research_cli_workspace)
                retained = rejected_assessment.read_assessment(executor, keys)
                if native_proof is not None:
                    native_proof.research.append((keys, completed, raw, envelope_sha, usage_sha))
                assert retained.raw_result_sha256 == sha256(raw).hexdigest()
                assert completed["result_sha256"] == retained.result_sha256
                if rejected_payload is not None:
                    expected_rejection = (
                        AssessmentRejectionCode.CITATION_INVALID if rejected_payload == "citation-digest"
                        else AssessmentRejectionCode.SCHEMA_INVALID
                    )
                    assert retained.assessment is expected_rejection and completed["rejection_code"] == expected_rejection.value
                else:
                    parsed = retained.assessment
                    assert isinstance(parsed, ParsedAgentAssessmentV1) and parsed.assessment.decision is decision
                    assert completed["rejection_code"] is None
                evidence_id = completed["assessment_execution_evidence_id"]
                assert isinstance(evidence_id, str)
                binding = {
                    "assessment_execution_evidence_id": UUID(evidence_id),
                    "evidence_sha256": completed["evidence_sha256"], "binding_sha256": completed["binding_sha256"],
                    "invocation_id": retained.invocation.invocation_id,
                }
            else:
                assert decision is not None
                binding, _, _, parsed, _ = research.commit_fixture_assessment(
                    admin, app, unit, arms, decision, expected_market=expected_market,
                    guarded_hold=native_billing, build_outcome=build_outcome,
                )
                assert parsed.assessment.decision is decision
        relations = _INPUTS + _ECONOMIC + ("dayu_platform.baseline_allocation_batches",
                                          "dayu_platform.baseline_allocation_lines", "dayu_platform.quant_artifacts")
        with admin.begin() as reader:
            before = _read_economic_rows(reader, tenant, relations)
            effects = o49._effects(reader, unit)
            q23 = {row["arm_code"]: row for row in reader.execute(_READ_BASELINE_Q23, unit).mappings()
                   if row["unit_id"] == unit["unit_id"]}
            cap = reader.execute(text("""
                SELECT caution_cap_ppm FROM dayu_platform.quant_policy_snapshots
                WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                    =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
            """), unit).scalar_one()
            assert isinstance(cap, int)
        with admin.begin() as reader:
            source_at = reader.execute(_O29_BINDING_SOURCE_AT, unit).scalar_one()
        assert isinstance(source_at, datetime)
        first: list[Row] = []
        commit = executor.dialect.do_commit
        ack = "synthetic O29 treatment commit acknowledgement loss"
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """真实提交 O29 后仅注入目标连接的传输错误。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(ack)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=ack), writer.begin():
                    v6._tenant(writer, unit)
                    # O29 内部要求首次物化时刻不早于绑定 created_at；虚拟机时钟会小幅回跳，先等库钟追平。
                    wait_clock_after(writer, source_at)
                    first.extend(dict(row) for row in writer.execute(_MATERIALIZE_O29, unit).mappings())
            writer.invalidate()
        q65 = ("dayu_platform.treatment_lines",)
        with admin.begin() as reader:
            q65_after_commit = _read_economic_rows(reader, tenant, q65)
        with rr.begin() as retry:
            v6._tenant(retry, unit)
            assert retry.connection.driver_connection is not backend
            assert [dict(row) for row in retry.execute(_MATERIALIZE_O29, unit).mappings()] == first
        with admin.begin() as reader:
            assert _read_economic_rows(reader, tenant, q65) == q65_after_commit
            assert _read_economic_rows(reader, tenant, relations) == before
            assert o49._effects(reader, unit) == (*effects[:-1], effects[-1] + 3)

    assert [row["arm_code"] for row in first] == list(o11._ARMS)
    for arm, row in zip(o11._ARMS, first, strict=True):
        source = q23[arm]
        assert all(row[key] == source[key] for key in (
            *phase._UNIT_KEY, "arm_id", "portfolio_id", "portfolio_version", "portfolio_sha256",
            "baseline_allocation_batch_id", "baseline_version", "baseline_sha256", *o49._BATCH_ELIGIBILITY,
        ))
        assert row["baseline_line_ordinal"] == source["line_ordinal"] == unit["unit_ordinal"]
        assert row["baseline_line_sha256"] == source["line_sha256"]
        assert (row["current_quantity"], row["baseline_target_quantity"]) == (
            source["current_quantity"], source["baseline_target_quantity"],
        )
        if arm == "Q0":
            assert row["assessment_execution_evidence_id"] is None and row["primary_invocation_id"] is None
        else:
            assert row["assessment_execution_evidence_id"] == binding["assessment_execution_evidence_id"]
            assert row["primary_invocation_id"] == binding["invocation_id"]
            assert row[f"{arm.lower()}_binding_sha256"] == binding["binding_sha256"]
        if cancelled_binding is not None:
            expected_target = source["baseline_target_quantity"] if arm == "Q0" else source["current_quantity"]
            expected_reason = "BASELINE" if arm == "Q0" else "CANCELLED"
            assert row["fallback_marker"] is None
            assert row["closed_reason"] == (None if arm == "Q0" else "CANCEL_REQUESTED")
            if arm != "Q0":
                assert (row["evidence_state"], row["consumption_disposition"], row["assessment_present"]) == (
                    "NO_USABLE_RESULT", "AUDIT_ONLY_CANCELLED", False,
                )
                assert row["evidence_sha256"] == binding["evidence_sha256"]
        elif rejected_payload is not None or decision is AssessmentDecisionV1.ABSTAIN:
            expected_target = source["baseline_target_quantity"]
            expected_reason = "BASELINE" if arm == "Q0" else "FALLBACK"
            expected_marker = "OUTPUT_REJECTED" if rejected_payload is not None else "ABSTAINED"
            assert row["fallback_marker"] == (None if arm == "Q0" else expected_marker)
            if rejected_payload is not None and arm != "Q0":
                assert (row["evidence_state"], row["consumption_disposition"], row["assessment_present"]) == (
                    "OUTPUT_REJECTED", "USABLE", False,
                )
                assert row["evidence_sha256"] == binding["evidence_sha256"]
            assert row["closed_reason"] is None
        elif decision is AssessmentDecisionV1.SUPPORT:
            assert (row["current_quantity"], row["baseline_target_quantity"]) == (0, 2)
            expected_target = 2
            expected_reason = "BASELINE"
            if arm != "Q0":
                assert (row["evidence_state"], row["consumption_disposition"], row["assessment_present"],
                        row["assessment_state"]) == ("VALIDATED", "USABLE", True, "SEALED")
                assert row["evidence_sha256"] == binding["evidence_sha256"]
        elif decision is AssessmentDecisionV1.CAUTION:
            assert (row["current_quantity"], row["baseline_target_quantity"]) == (0, 2)
            expected_target = (cap // 1_000_000) * 2 if arm == "A2" else 2
            expected_reason = "CAP" if arm == "A2" else "BASELINE"
        else:
            expected_current = 10 if shared_opening else {"Q0": 10, "A1": 4, "A2": 8}[arm]
            assert (row["current_quantity"], row["baseline_target_quantity"]) == (expected_current, 0)
            expected_target = 0
            expected_reason = "BASELINE" if arm == "Q0" else "RISK_REDUCING"
        assert (row["treated_target_quantity"], row["treatment_reason"]) == (expected_target, expected_reason)
        assert row["treatment_line_sha256"] == construct_treatment_content_v1(
            c0._record(row, "created_at", "treatment_line_sha256"),
        ).sha256
    return unit, first


def _verify_o29_after_c13_freeze(
    admin: Engine, tenant: UUID, scope: Row, treatments: list[tuple[Row, list[Row]]],
) -> None:
    """在原 Q13 关闭且冻结后重放已持久 Q65。行或物理版本失配时抛异常。"""
    q65 = ("dayu_platform.treatment_lines",)
    with admin.begin() as writer:
        v6._tenant(writer, scope)
        before = _read_economic_rows(writer, tenant, q65)
        assert len(before[q65[0]]) == 9
        stamp = writer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        batch = dict(writer.execute(text("""
            SELECT * FROM dayu_platform.quant_decision_batches
            WHERE (tenant_id,decision_batch_id,decision_batch_version,decision_batch_sha256)
                =(:tenant_id,:decision_batch_id,:decision_batch_version,:decision_batch_sha256)
        """), scope).mappings().one())
        closed = batch_guard._write_projection(
            writer, batch, {**batch_guard._execution_close(True), "execution_closed_at": stamp},
        )
        batch_guard._write_projection(writer, closed, {**batch_guard._FREEZE, "sealed_at": stamp})
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as retry:
            v6._tenant(retry, scope)
            for unit, rows in treatments:
                assert [dict(row) for row in retry.execute(_MATERIALIZE_O29, unit).mappings()] == rows
    with admin.begin() as reader:
        assert _read_economic_rows(reader, tenant, q65) == before


def _verify_o49_on_published_o16(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, unit: Row, other_batch: Row | None,
    *, shared_opening: bool = False,
) -> None:
    """使用原 O49 承接 O16 发布的同臂基线。校验血缘、物理状态、独立摘要和回执，否则抛异常。"""
    # 原 BUY 组合安装已经提供 O49 所用的 SYSTEM 授权函数。
    o49._reject(app, unit, "42501", "permission denied for function materialize_ineligible_treatment_lines_v1")
    treatment_relation = ("dayu_platform.treatment_lines",)
    baseline_relations = tuple(table for table in _BASELINE_RELS if table not in treatment_relation)
    relations = _INPUTS + _ECONOMIC + baseline_relations + ("dayu_platform.quant_artifacts",)
    with admin.begin() as reader:
        v6._tenant(reader, unit)
        before = _read_economic_rows(reader, tenant, relations)
        effects = o49._effects(reader, unit)
        parents = {
            row["arm_code"]: row for row in reader.execute(_READ_BASELINE_Q23, unit).mappings()
            if row["unit_id"] == unit["unit_id"]
        }
        assert set(parents) == set(o11._ARMS)
        assert effects[-1] == 0
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        o49._reject(executor, unit, "25001", "INELIGIBLE_TREATMENT_REQUIRES_REPEATABLE_READ")
        wrong_parent = {**unit, "decision_batch_id": uuid4()} if other_batch is None else {
            **unit, **{key: other_batch[key] for key in phase._BATCH_KEY[4:]},
        }
        o49._reject(rr, wrong_parent, "23514", "INELIGIBLE_TREATMENT_SOURCE_INVALID")
        if other_batch is not None:
            o49._reject(rr, other_batch, "23514", "INELIGIBLE_TREATMENT_SOURCE_INVALID")
        first: list[Row] = []
        original_commit = executor.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                """提交真实 O49 三臂事务后注入目标连接的回执丢失。"""
                original_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(o49._ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=o49._ACK), writer.begin():
                    v6._tenant(writer, unit)
                    first.extend(dict(row) for row in writer.execute(o49._CALL, unit).mappings())
            writer.invalidate()
        with admin.begin() as reader:
            q65_after_commit = _read_economic_rows(reader, tenant, treatment_relation)
        with rr.begin() as retry:
            v6._tenant(retry, unit)
            assert retry.connection.driver_connection is not backend
            assert [dict(row) for row in retry.execute(o49._CALL, unit).mappings()] == first

    assert [row["arm_code"] for row in first] == list(o11._ARMS)
    assert len({row["treatment_line_id"] for row in first}) == 3
    assert len({row["created_at"] for row in first}) == 1
    for arm, treatment in zip(o11._ARMS, first, strict=True):
        line = parents[arm]
        assert all(treatment[key] == line[key] for key in (
            *phase._UNIT_KEY, "arm_id", "portfolio_id", "portfolio_version", "portfolio_sha256",
            "baseline_allocation_batch_id", "baseline_version", "baseline_sha256", *o49._BATCH_ELIGIBILITY,
        ))
        assert treatment["baseline_line_ordinal"] == line["line_ordinal"] == 2
        assert treatment["baseline_line_sha256"] == line["line_sha256"]
        quantity = 5 if shared_opening or arm=="Q0" else 0
        assert treatment["current_quantity"] == treatment["treated_target_quantity"] == quantity
        assert treatment["ineligible_reason"] == "REFERENCE_QUOTE_MISSING"
        assert (treatment["treatment_reason"], treatment["closed_reason"]) == ("INELIGIBLE", "UNIT_INELIGIBLE")
        assert all(treatment[key] is None for key in (
            "primary_invocation_id", "assessment_execution_evidence_id", "assessment_state",
            "assessment_ref_sha256", "a1_binding_id", "a2_binding_id", "fallback_marker",
        ))
        assert treatment["treatment_line_sha256"] == construct_treatment_content_v1(
            c0._record(treatment, "created_at", "treatment_line_sha256"),
        ).sha256
    with admin.begin() as reader:
        v6._tenant(reader, unit)
        persisted = list(reader.execute(text("""
            SELECT t.* FROM dayu_platform.treatment_lines t
            WHERE (t.tenant_id,t.unit_id,t.unit_version,t.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
            ORDER BY array_position(ARRAY['Q0','A1','A2'],t.arm_code::text)
        """), unit).mappings())
        assert persisted == first
        assert o49._effects(reader, unit) == (*effects[:-1], 3)
        assert _read_economic_rows(reader, tenant, relations) == before
        assert _read_economic_rows(reader, tenant, treatment_relation) == q65_after_commit


def _verify_o16_mixed_cohort_publication(
    rr: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, tenant: UUID, scope: Row,
    portfolios: dict[str, Row],
) -> None:
    """验证整批原生封存、末行失败回滚及提交后确认丢失。持久状态失配时抛异常。"""
    v6._assert_rejected(app, _MATERIALIZE_O16_COHORT, scope, "42501",
                        "permission denied for function _materialize_staged_o16_cohort_baselines_v1")
    relations = _ECONOMIC + _BASELINE_RELS + ("dayu_platform.quant_artifacts",)
    with rr.begin() as observer:
        before = _read_economic_rows(observer, tenant, relations)
    with rr.connect() as operator:
        transaction = operator.begin()
        v6._tenant(operator, scope)
        operator.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._probe_o16_cohort_last_line() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
                IF NEW.arm_code='A2' AND NEW.line_ordinal=2 THEN
                    IF (SELECT count(*) FROM dayu_platform.baseline_allocation_batches b
                        WHERE b.tenant_id=NEW.tenant_id AND b.state='SEALED'
                          AND b.expected_line_count=3 AND b.arm_code IN ('Q0','A1'))<>2
                       OR (SELECT count(*) FROM dayu_platform.baseline_allocation_lines l
                        WHERE l.tenant_id=NEW.tenant_id AND l.arm_code='A2')<>2 THEN
                        RAISE EXCEPTION 'O16_COHORT_PREDECESSORS_MISSING';
                    END IF;
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_COHORT_LAST_LINE_TEST_PROBE';
                END IF;
                RETURN NEW;
            END;
            $probe$;
            CREATE TRIGGER o16_cohort_last_line_probe BEFORE INSERT ON dayu_platform.baseline_allocation_lines
                FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o16_cohort_last_line();
        """, execution_options=_NO_PARAMETERS)
        operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as rejected:
            operator.execute(_MATERIALIZE_O16_COHORT, scope).all()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_COHORT_LAST_LINE_TEST_PROBE"
        transaction.rollback()
    with rr.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == before

    issued: list[RowMapping] = []
    original_commit = rr.dialect.do_commit
    with rr.connect() as owner:
        driver = owner.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """实际提交合成批，随后注入回执丢失异常。"""
            original_commit(connection)
            if connection.driver_connection is driver:
                raise OSError(_BASELINE_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_BASELINE_ACK_LOSS), owner.begin():
                v6._tenant(owner, scope)
                owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                issued = list(owner.execute(_MATERIALIZE_O16_COHORT, scope).mappings())
                assert [batch["arm_code"] for batch in issued] == ["Q0", "A1", "A2"]
        owner.invalidate()
    with rr.begin() as observer:
        assert observer.connection.driver_connection is not driver
        v6._tenant(observer, scope)
        artifacts = {row["artifact_id"]: row for row in observer.execute(_READ_BASELINE_Q02, scope).mappings()}
        captures = {row["artifact_id"]: row for row in observer.execute(_READ_O16_Q02, scope).mappings()}
        assert len(artifacts) == len(captures) == 3
        assert {row["baseline_allocation_batch_id"]: row for row in observer.execute(_READ_BASELINE_Q22, scope).mappings()} == {
            row["baseline_allocation_batch_id"]: row for row in issued
        }
        lines = list(observer.execute(_READ_BASELINE_Q23, scope).mappings())
        assert len(lines) == 9
        for batch in issued:
            code = batch["arm_code"]
            portfolio = portfolios[code]
            plan_lines = sorted((row for row in lines if row["arm_code"] == code), key=lambda row: row["line_ordinal"])
            assert batch["state"] == "SEALED" and batch["expected_line_count"] == len(plan_lines) == 3
            assert batch["portfolio_id"] == portfolio["portfolio_id"]
            assert [line["line_ordinal"] for line in plan_lines] == [0, 1, 2]
            assert all(line["baseline_sha256"] == batch["baseline_sha256"] for line in plan_lines)
            assert plan_lines[2]["no_trade_reason"] == "UNIT_INELIGIBLE"
            assert plan_lines[2]["reference_price_minor"] is None
            document = loads(artifacts[batch["baseline_input_artifact_id"]]["inline_bytes"])
            own = captures[UUID(document["own_economic_capture"]["artifact_id"])]
            assert _physical_column(document["scope"]["portfolio"], "portfolio_id") == str(portfolio["portfolio_id"])
            assert _physical_column(loads(own["inline_bytes"])["scope"]["portfolio"], "portfolio_id") == str(portfolio["portfolio_id"])
            assert [unit["ordinal"] for unit in document["units"]] == [0, 1, 2]
            assert document["units"][2]["reference"] == {"kind": "NONE"}
            assert document["derived_nav_minor"] == {"Q0": 4000, "A1": 1800, "A2": 2600}[code]
            sold = {"Q0": -10, "A1": -4, "A2": -8}[code]
            assert [(row["side"], row["delta_quantity"], row["required_cash_minor"]) for row in plan_lines] == [
                ("BUY", 2, 400), ("SELL", sold, 207), ("HOLD", 0, 0),
            ]
        stable = _read_economic_rows(observer, tenant, relations)
        assert all(stable[table] == before[table] for table in _ECONOMIC)
        observer.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert observer.execute(_MATERIALIZE_O16_COHORT, scope).mappings().all() == issued
    with rr.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == stable


def _o16_oracle_fields(row: dict[str, JsonValue], columns: list[dict[str, str]]) -> list[JsonValue]:
    """从固定 V2 清单独立编码候选行的指定列。缺列或数据不能编码时抛异常。"""
    tags = {"uuid": "UUID", "bigint": "I64", "integer": "I32", "numeric(38,0)": "NUMERIC38_0"}
    result: list[JsonValue] = []
    for spec in columns:
        name = spec["name"]
        raw = row[name]
        kind = tags.get(spec["pg_type"], "TEXT_UTF8")
        value: dict[str, JsonValue]
        if raw is None:
            value = {"kind": "NULL"}
        elif kind == "TEXT_UTF8":
            assert isinstance(raw, str)
            value = {"kind": kind, "utf8_base64": b64encode(raw.encode()).decode()}
        else:
            value = {"kind": kind, "value": raw}
        result.append({"column_name": name, "value": value})
    return result


def _verify_o16_native_baseline_digests(
    conn: Connection, keys: Row, unit: dict[str, JsonValue], result: BaselineProgrammeResult,
) -> None:
    """对单位、R21 分配和 V2 规范做跨语言摘要比对。摘要、范围或成员错误时抛异常。"""
    spec = loads(_pinned(_O16_PROTOCOL, _O16_PROTOCOL_SHA))["completeFiniteV2SourceRule"][
        "completeEffectiveConstructorHashIdentityRuleV2"
    ]
    tuples: dict[str, list[dict[str, str]]] = {}
    for identity, columns in spec["literalTupleFieldManifests"].items():
        assert isinstance(identity, str) and isinstance(columns, list)
        tuples[identity] = []
        for column in columns:
            name, pg_type = column["name"], column["pg_type"]
            assert isinstance(name, str) and isinstance(pg_type, str)
            tuples[identity].append({"name": name, "pg_type": pg_type})
    views: dict[str, list[dict[str, str]]] = {}
    for view in spec["completeHashFieldViews"][:2]:
        views[view["kind"]] = view["completeOrderedBodyFields"]
        declared = {col["name"]: (col["pg_type"], col["nullable"]) for group in (
            "completeOrderedPrefixFields", "completeOrderedBodyFields", "completeExcludedFields",
        ) for col in view[group]}
        catalog = conn.execute(text("""
            SELECT attname,format_type(atttypid,atttypmod),NOT attnotnull
            FROM pg_attribute WHERE attrelid=to_regclass(:relation) AND attnum>0 AND NOT attisdropped
        """), {"relation": "dayu_platform." + view["source_table"]}).all()
        assert declared == {
            name: (pg_type.replace("character varying(", "varchar(").replace("character(", "char(")
                   .replace("timestamp with time zone", "timestamptz"), nullable)
            for name, pg_type, nullable in catalog
        }
    batch: dict[str, JsonValue] = {}
    for field in (*tuples["COMMON_SCOPE"], *tuples["POLICY"]):
        name = field["name"]
        value = keys[name] if name in keys else unit[name]
        assert isinstance(value, (UUID, int, str))
        batch[name] = str(value) if isinstance(value, UUID) else value
    batch["baseline_version"] = 1
    scope_fields = _o16_oracle_fields(batch, tuples["COMMON_SCOPE"])
    namespace = UUID(spec["UUIDIdentity"]["namespace"])
    baseline_name: JsonValue = {"scope_fields": scope_fields, "baseline_version": 1}
    baseline_id = UUID(bytes=sha1(
        namespace.bytes + b"DAYU_O16_BASELINE_ID_NAME_V2\x00" + codec._canonical(baseline_name),
    ).digest()[:16], version=5)
    batch["baseline_allocation_batch_id"] = str(baseline_id)
    key_fields = _o16_oracle_fields(batch, tuples["BASELINE_KEY"])
    artifact_name: JsonValue = {"scope_fields": scope_fields, "baseline_key_fields": key_fields}
    artifact_id = UUID(bytes=sha1(
        namespace.bytes + b"DAYU_O16_BASELINE_INPUT_ARTIFACT_ID_NAME_V2\x00" + codec._canonical(artifact_name),
    ).digest()[:16], version=5)
    assert conn.execute(_O16_IDS, {"batch": dumps(batch)}).one() == (baseline_id, artifact_id)
    batch.update({
        "expected_line_count": 2, "input_fingerprint": sha256(b"synthetic retained input vector").hexdigest(),
        "baseline_input_artifact_id": str(artifact_id), "baseline_input_artifact_version": 1,
        "baseline_input_artifact_content_sha256": sha256(b"synthetic typed Q02 locator vector").hexdigest(),
        "baseline_input_schema_name": "investment.baseline-input-snapshot", "baseline_input_schema_version": 1,
        "baseline_input_artifact_state": "SEALED",
    })
    [allocation] = result.allocation.lines
    first: dict[str, JsonValue] = {**batch, **{col["name"]: unit[col["name"]] for col in tuples["UNIT"]}}
    first.update({name: unit[name] for name in (
        "ineligible_reason", "eligibility_policy_version", "eligibility_policy_sha256", "eligibility_input_sha256",
        "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256",
    )})
    first.update({
        "line_ordinal": 0, "current_quantity": allocation.input.current_quantity,
        "baseline_target_quantity": allocation.target_quantity,
        "delta_quantity": allocation.target_quantity - allocation.input.current_quantity, "side": "BUY",
        "risk_direction": "INCREASING", "lot_size": 1, "reference_price_minor": 100,
        "required_cash_minor": allocation.cash_ceiling_minor, "no_trade_reason": None,
        "eligibility_disposition": unit["eligibility_result"],
    })
    second: dict[str, JsonValue] = {**first, **{key: str(uuid4()) for key in ("unit_id", "candidate_id", "security_id")}}
    second.update({
        "line_ordinal": 1, "current_quantity": 0, "baseline_target_quantity": 0, "delta_quantity": 0,
        "side": "HOLD", "risk_direction": "NEUTRAL", "reference_price_minor": None, "required_cash_minor": 0,
        "no_trade_reason": "UNIT_INELIGIBLE", "eligibility_disposition": "INELIGIBLE",
        "ineligible_reason": "REFERENCE_QUOTE_MISSING",
    })
    context: JsonValue = {
        "policy_fields": _o16_oracle_fields(batch, tuples["POLICY"]), "input_fingerprint": batch["input_fingerprint"],
    }
    prefix = codec._canonical(scope_fields + key_fields) + b"\x00"
    members: list[JsonValue] = []
    expected_lines = []
    for line in (first, second):
        body: JsonValue = {"row": {"table_ordinal": 23, "fields": _o16_oracle_fields(line, views["BASELINE_LINE"])},
                           "context": context}
        line_hash = sha256(b"DAYU_O16_BASELINE_LINE_CONTENT_V2\x00" + prefix + codec._canonical(body)).hexdigest()
        members.append({"unit_fields": _o16_oracle_fields(line, tuples["UNIT"]),
                        "line_ordinal": line["line_ordinal"], "line_sha256": line_hash})
        expected_lines.append(line_hash)
    parent: JsonValue = {"row": {"table_ordinal": 22, "fields": _o16_oracle_fields(batch, views["BASELINE_BATCH"])},
                         "lines": members}
    expected_batch = sha256(b"DAYU_O16_BASELINE_BATCH_CONTENT_V2\x00" + prefix + codec._canonical(parent)).hexdigest()
    params = {"batch": dumps(batch), "lines": dumps([second, first])}
    assert conn.execute(_O16_DIGESTS, params).one() == (expected_batch, expected_lines)
    stamp = "2026-01-01T00:00:00+00:00"
    persisted = {**batch, "baseline_sha256": expected_batch, "state": "SEALED", "row_version": 1,
                 "created_at": stamp, "sealed_at": stamp}
    sealed_lines = [{**line, "baseline_sha256": expected_batch, "line_sha256": digest, "created_at": stamp}
                    for line, digest in zip((first, second), expected_lines, strict=True)]
    assert conn.execute(_O16_DIGESTS, {"batch": dumps(persisted), "lines": dumps(sealed_lines)}).one() == (
        expected_batch, expected_lines,
    )
    changed = {**second, "eligibility_receipt_sha256": sha256(b"different eligible receipt").hexdigest()}
    altered = conn.execute(_O16_DIGESTS, {**params, "lines": dumps([first, changed])}).one()
    assert altered[0] != expected_batch and altered[1][0] == expected_lines[0] and altered[1][1] != expected_lines[1]
    for bad in ({**second, "portfolio_id": str(uuid4())}, {**second, "line_ordinal": 2}, first):
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(_O16_DIGESTS, {**params, "lines": dumps([first, bad])}).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_BASELINE_CONTENT_INVALID"


def _physical_oracle_rows(
    conn: Connection, scope: Row, table: str, ordinal: int, order: str,
) -> list[JsonValue]:
    """读取固定原生表与范围并独立构造 P08 行。列序、数值或时间无法编码时抛异常。"""
    shapes = conn.execute(text("""
        SELECT attname,format_type(atttypid,atttypmod),NOT attnotnull
        FROM pg_attribute WHERE attrelid=to_regclass(:relation) AND attnum>0 AND NOT attisdropped ORDER BY attnum
    """), {"relation": f"dayu_platform.{table}"}).all()
    layout: list[JsonValue] = [
        [name, kind.replace("character varying(", "varchar(").replace("character(", "char(")
                    .replace("timestamp with time zone", "timestamptz"), "true" if nullable else "false"]
        for name, kind, nullable in shapes
    ]
    bindings = codec._domain_hash("DAYU_O16_OPENING_PHYSICAL_LAYOUT_V1", codec._canonical([
        _P1_BOOTSTRAP_SHA, ordinal, layout,
    ]))
    # 关系和顺序只来自下方固定原生表清单，读同一个已锁定事务中的实际行。
    read = text(f"""
        SELECT to_json(r)::text FROM dayu_platform.{table} r
        WHERE (tenant_id,portfolio_id,portfolio_version)=(:tenant_id,:portfolio_id,:portfolio_version)
        ORDER BY {order}
    """)
    tags = {"uuid": "UUID", "bigint": "I64", "integer": "I32", "numeric(38,0)": "NUMERIC38_0",
            "numeric(38,12)": "NUMERIC38_12", "date": "DATE", "timestamp with time zone": "TIMESTAMPTZ"}
    rows: list[JsonValue] = []
    for raw in conn.execute(read, scope).scalars():
        native = loads(raw, parse_float=Decimal)
        columns: list[JsonValue] = []
        for index, (name, sql_type, nullable) in enumerate(shapes):
            value = native[name]
            tag = tags.get(sql_type, "TEXT_UTF8")
            item: dict[str, JsonValue]
            if value is None:
                assert nullable
                item = {"kind": "NULL"}
            elif tag == "TEXT_UTF8":
                item = {"kind": tag, "utf8_base64": b64encode(value.encode()).decode()}
            elif tag == "NUMERIC38_12":
                numerator, denominator = Decimal(value).as_integer_ratio()
                unscaled, remainder = divmod(numerator * 10**12, denominator)
                assert remainder == 0
                item = {"kind": tag, "unscaled": unscaled}
            elif tag == "TIMESTAMPTZ":
                stamp = datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                item = {"kind": tag, "value": stamp}
            else:
                item = {"kind": tag, "value": value}
            columns.append({"ordinal": index, "column_name": name, "value": item})
        rows.append({"table_ordinal": ordinal, "row_schema_binding_sha256": bindings, "columns": columns})
    return rows


def _verify_o16_physical_capture(conn: Connection, keys: Row, settlement: RowMapping) -> None:
    """核对持锁的 O16 捕获与独立原生读回、两份已认证工件和规范根，失配时抛异常。"""
    conn.exec_driver_sql("SET LOCAL TimeZone='Asia/Shanghai'")
    capture = conn.execute(_O16_PHYSICAL_CAPTURE, keys).mappings().one()
    assert capture["captured_at"] == conn.exec_driver_sql("SELECT transaction_timestamp()").scalar_one()
    assert capture["settlement_cash_account_id"] == settlement["settlement_cash_account_id"]
    p08 = loads(_pinned(_P08_ADOPTION, _P08_ADOPTION_SHA))
    bindings = {entry["schema_name"]: entry["expectedBindingSha256"] for entry in p08["expectedEntries"]}
    digests = dict(conn.execute(_Q74_MANIFEST_DIGESTS, keys).tuples().all())
    for prefix in ("funding", "opening"):
        assert capture[f"{prefix}_artifact"] == settlement[f"{prefix}_artifact"]
        raw = conn.execute(text("""
            SELECT inline_bytes FROM dayu_platform.quant_artifacts
            WHERE tenant_id=:tenant_id AND artifact_id=:id AND artifact_version=1 AND state='SEALED'
        """), {"tenant_id": keys["tenant_id"], "id": keys[f"{prefix}_artifact_id"]}).scalar_one()
        assert raw == capture[f"{prefix}_bytes"] == settlement[f"{prefix}_bytes"]
        kind, label = ("ECONOMIC_GENESIS", "genesis") if prefix == "funding" else ("OPENING", "opening")
        manifest = capture[f"{label}_manifest"]
        schema = capture[f"{prefix}_artifact"]["schema_name"]
        assert manifest == {
            "schema": {"schema_name": schema, "schema_version": 1},
            "semantic_schema_binding_sha256": bindings[schema],
            "byte_length": len(raw), "raw_sha256": sha256(raw).hexdigest(),
            "canonical_bytes_base64": b64encode(raw).decode(),
        }
        assert digests[kind] == codec._domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", raw)
    [head] = _physical_oracle_rows(conn, keys, "shadow_portfolios", 15, "portfolio_id")
    assert capture["economic_head"] == head
    native_sets: list[JsonValue] = [head]
    for label, table, ordinal, order, expected in (
        ("cash_accounts", "shadow_cash_accounts", 16, "cash_account_id", 1),
        ("position_lots", "shadow_position_lots", 17, "lot_id", 1),
        ("transactions", "shadow_ledger_transactions", 19, "economic_transaction_ordinal", 2),
        ("postings", "shadow_ledger_postings", 20, "posting_ordinal, ledger_transaction_id", 4),
        ("projection_receipts", "shadow_projection_receipts", 74, "projection_receipt_id, projection_receipt_version", 2),
    ):
        rows = _physical_oracle_rows(conn, keys, table, ordinal, order)
        if label == "postings":
            # 从原交易的语义顺序还原分录顺序，无法引用其它切片的同额分录。
            semantic_ids = conn.execute(text("""
                SELECT ledger_transaction_id FROM dayu_platform.shadow_ledger_transactions
                WHERE (tenant_id,portfolio_id,portfolio_version)=(:tenant_id,:portfolio_id,:portfolio_version)
                ORDER BY economic_transaction_ordinal
            """), keys).scalars().all()
            by_tx = {str(identifier): position for position, identifier in enumerate(semantic_ids)}
            rows = sorted(rows, key=lambda row: by_tx[str(_physical_column(row, "ledger_transaction_id"))])
        assert len(rows) == expected
        body: dict[str, JsonValue] = {"table_ordinal": ordinal, "declared_count": expected, "rows": rows}
        root = codec._domain_hash("DAYU_O16_OPENING_ROWSET_V1", codec._canonical(body))
        whole = {**body, "rows_root_sha256": root}
        assert capture[label] == whole
        native_sets.append(whole)
    assert capture["native_rowsets_root_sha256"] == codec._domain_hash(
        "DAYU_O16_OPENING_PHYSICAL_CAPTURE_V1", codec._canonical(native_sets),
    )
    for kind, value in (("genesis", 0), ("opening", 1)):
        authority = capture[f"{kind}_authority"]
        assert _physical_column(authority, "economic_commit_ordinal") == value
        assert authority in capture["projection_receipts"]["rows"]
    _verify_o16_own_capture_document(conn, keys, capture)


def _verify_o16_own_capture_document(conn: Connection, keys: Row, capture: RowMapping) -> None:
    """从同一事务独立核对经济捕获全集和规范字节。人口、字段、顺序或字节失配时抛异常。"""
    doc = capture["capture_document"]
    assert set(doc) == {
        "header", "scope", "captured_at", "funding", "opening", "economic_head", "cash_accounts", "position_lots",
        "reservations", "economic_commits", "settlement_obligations", "settlement_events", "orders", "admissions",
        "reservation_memberships", "order_events", "fills", "fee_accruals", "projection_receipts", "supporting_rows", "sources",
    }
    p08 = loads(_pinned(_P08_ADOPTION, _P08_ADOPTION_SHA))
    [profile] = [item for item in p08["expectedEntries"] if item["schema_name"] == "investment.own-economic-capture"]
    scope_names = ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id",
                   "portfolio_id", "portfolio_version", "portfolio_sha256")
    profile_scope: list[JsonValue] = []
    for name in scope_names:
        value = keys[name]
        assert isinstance(value, (UUID, str, int))
        profile_scope.append(str(value) if isinstance(value, UUID) else value)
    assert doc["header"]["profile"] == {
        "profile_name": "OWN_ECONOMIC_CAPTURE_V1", "profile_version": 1,
        "profile_binding_sha256": profile["expectedBindingSha256"],
        "producer_configuration_sha256": codec._domain_hash("DAYU_STAGED_O16_CAPTURE_SCOPE_V1", codec._canonical(profile_scope)),
    }
    assert [doc[k] for k in ("funding", "opening")] == [capture["funding_artifact"], capture["opening_artifact"]]
    assert doc["supporting_rows"] == []
    assert capture["capture_bytes"] == codec._canonical(doc)
    assert doc["captured_at"] == capture["captured_at"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    assert doc["scope"]["tenant_id"] == str(keys["tenant_id"])
    assert doc["scope"]["portfolio"] == doc["economic_head"] == capture["economic_head"]
    assert _physical_column(doc["scope"]["experiment"], "experiment_id") == str(keys["experiment_id"])
    assert _physical_column(doc["scope"]["arm"], "arm_id") == str(keys["arm_id"])
    genesis, opening = doc["economic_commits"]
    assert (genesis["economic_commit_ordinal"], opening["economic_commit_ordinal"]) == (0, 1)
    for label, commit in (("genesis", genesis), ("opening", opening)):
        assert commit["authority_receipt"] == capture[f"{label}_authority"]
        assert commit["complete_manifest"] == capture[f"{label}_manifest"]
    for label in ("cash_accounts", "position_lots", "projection_receipts"):
        assert doc[label] == capture[label]
    assert [opening[k] for k in ("transactions", "postings")] == [capture["transactions"], capture["postings"]]
    assert opening["supporting_rows"] == [capture["cash_accounts"], capture["position_lots"]]
    for label, table, ordinal in (
        ("reservations", "shadow_reservations", 18),
        ("settlement_obligations", "shadow_settlement_obligations", 21),
        ("settlement_events", "shadow_settlement_obligation_events", 75),
        ("orders", "shadow_orders", 44), ("admissions", "shadow_admission_receipts", 43),
        ("reservation_memberships", "shadow_admission_reservation_memberships", 73),
        ("order_events", "shadow_order_events", 45), ("fills", "shadow_fills", 46),
        ("fee_accruals", "shadow_fee_accruals", 47),
        ("transactions", "shadow_ledger_transactions", 19), ("postings", "shadow_ledger_postings", 20),
    ):
        if ordinal not in (19, 20):
            assert conn.execute(text(f"""SELECT count(*) FROM dayu_platform.{table}
                WHERE (tenant_id,portfolio_id,portfolio_version)=(:tenant_id,:portfolio_id,:portfolio_version)
            """), keys).scalar_one() == 0
        body: dict[str, JsonValue] = {"table_ordinal": ordinal, "declared_count": 0, "rows": []}
        expected = {**body, "rows_root_sha256": codec._domain_hash("DAYU_O16_OPENING_ROWSET_V1", codec._canonical(body))}
        assert (genesis if ordinal in (19, 20) else doc)[label] == expected
    assert isinstance(tenant := keys["tenant_id"], UUID)
    assert doc["sources"] == approvals._source_set(tenant, "investment.own-economic-capture", [
        {**capture["funding_artifact"], "role": "FUNDING", "ordinal": 0},
        {**capture["opening_artifact"], "role": "OPENING", "ordinal": 1},
    ])


def _physical_column(row: JsonValue, name: str) -> str | int:
    """从独立行或 DB 捕获提取指定的 UUID 或整数单元。结构或类型错误时抛异常。"""
    assert isinstance(row, dict) and isinstance(columns := row["columns"], list)
    [column] = [item for item in columns if isinstance(item, dict) and item["column_name"] == name]
    assert isinstance(value := column["value"], dict) and isinstance(atom := value["value"], (str, int))
    return atom


def test_r21_uses_q03_completed_session_and_q06_without_buy_fill_configuration(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在合成独占库从已审核 Q03、Q06 和原账本直接计算 R21。身份漂移时应拒绝。"""
    admin, app = shadow_v6_candidate_pg
    keys, market, _, mark_source, reference_source = _stage_preproposal(admin, monkeypatch, forward_reference=True)
    assert reference_source is not None and isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as writer:
        _install_sources(writer)
        v6._tenant(writer, keys)
        o11._complete_inputs(writer, keys)
        approve_r21_mark(writer, keys, mark_source)
        assert writer.execute(_ACTIVE, keys).scalar_one_or_none() is None
        assert not any(_read_economic_rows(writer, tenant, _BASELINE_RELS).values())

    v6._assert_rejected(app, _R21_REFERENCE, keys, "42501", "permission denied for function _read_o16_r21_prior_close_v1")
    v6._assert_rejected(
        app, _O16_IDS, {**keys, "batch": "{}"}, "42501", "permission denied for function _derive_o16_baseline_ids_v2",
    )
    v6._assert_rejected(
        app, _O16_PHYSICAL_CAPTURE, keys, "42501", "permission denied for function _capture_o16_opening_physical_v1",
    )
    v6._assert_rejected(
        app, _R21_SETTLEMENT, keys, "42501", "permission denied for function _resolve_o16_r21_opening_settlement_v1",
    )
    for bad_approval in (False, True):
        with pytest.raises(DBAPIError) as rejected, admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
            v6._tenant(owner, keys)
            if bad_approval:
                approve_r21_prior_close(owner, keys, reference_source, drift=True)
            owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            owner.execute(_R21_REFERENCE, keys).one()
        assert isinstance(bad_reference := rejected.value.orig, CheckViolation)
        assert bad_reference.diag.message_primary == "O16_R21_REFERENCE_SOURCE_INVALID"

    immutable = _ECONOMIC + _MARK_RELS + (
        "dayu_platform.quant_data_snapshots", "dayu_platform.staged_r21_reference_approvals_v1", "dayu_platform.quant_artifacts",
    )
    with admin.begin() as reviewer:
        v6._tenant(reviewer, keys)
        approve_r21_prior_close(reviewer, keys, reference_source)
        before = _read_economic_rows(reviewer, tenant, immutable)

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        # 原 C13 和 Q15 锁在同一事务内保护两个独立已审核来源的计算。
        capture = owner.execute(_O16_CONTEXT, keys).mappings().one()
        reference = owner.execute(_R21_REFERENCE, keys).mappings().one()
        mark = owner.execute(_R21_MARK, keys).mappings().one()
        settlement = owner.execute(_R21_SETTLEMENT, keys).mappings().one()
        assert reference["security_id"] == market.security_id and reference["reference_currency"] == "USD"
        assert (reference["calendar_session_ordinal"], reference["reference_at"]) == (0, reference_source.close_at)
        assert reference["reference_at"] < market.cutoff_at
        assert reference["session_schedule_artifact"] == reference_source.schedule
        assert reference["market_artifact"] != mark["market_artifact"]
        assert reference["reference_price_minor"] == 100 and reference["raw_bytes"] == reference_source.raw
        assert capture["opening_commit"]["economic_commit_ordinal"] == 1
        assert settlement["funding_ordinal"] == 0
        assert settlement["opening_commit_sha256"] == capture["opening_commit"]["economic_commit_sha256"]
        assert settlement["opening_manifest_sha256"] == keys["opening_manifest_sha256"]
        for prefix in ("funding", "opening"):
            assert settlement[f"{prefix}_artifact"]["artifact_id"] == str(keys[f"{prefix}_artifact_id"])
        account = settlement["settlement_cash_account_id"]
        assert isinstance(account, UUID)
        programme = _verify_r21_opening_allocation(
            capture, mark, market.security_id, int(reference["reference_price_minor"]), settlement_account=account,
        )
        _verify_o16_native_baseline_digests(owner, keys, capture["unit"], programme)
        _verify_o16_physical_capture(owner, keys, settlement)
        with pytest.raises(DBAPIError) as wrong_slot, owner.begin_nested():
            owner.execute(_R21_REFERENCE, {**keys, "decision_slot_id": uuid4()}).one()
        assert isinstance(wrong_slot.value.orig, CheckViolation)
        with pytest.raises(DBAPIError) as foreign_slot, owner.begin_nested():
            owner.execute(_R21_SETTLEMENT, {**keys, "decision_slot_id": uuid4()}).one()
        assert isinstance(unknown_map := foreign_slot.value.orig, CheckViolation)
        assert unknown_map.diag.message_primary == "O16_OPENING_SETTLEMENT_SOURCE_INVALID"

    with admin.begin() as verifier:
        assert _read_economic_rows(verifier, tenant, immutable) == before
        assert not any(_read_economic_rows(verifier, tenant, _BASELINE_RELS).values())
        assert verifier.execute(_ABSENT, keys).one() == (0, 0, 0, 0)
        assert verifier.execute(parents._VERIFY_BUY).scalar_one() == buy._COMBINED_BODY_SHA


@pytest.mark.parametrize("coverage", ("complete", "undercovered", "misprojected", "present"))
def test_r21_proves_reference_absence_for_exact_ineligible_unit(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, coverage: str,
) -> None:
    """隔离引擎和合成报价验证 Q03 缺失证明。来源或原资格不符时抛异常。"""
    admin, app = shadow_v6_candidate_pg
    keys, market, _, mark, reference = _stage_preproposal(
        admin, monkeypatch, forward_reference=True, reference_absent=coverage!="present",
        prior_close_minor=0 if coverage=="present" else 100,
        incomplete_reference_coverage=coverage=="undercovered", misproject_reference=coverage=="misprojected",
    )
    assert reference is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        batch = o11._complete_inputs(installer, keys)
        _, unit = _stage_mixed_inputs(
            installer, keys, batch, securities=(uuid4(), uuid4(), market.security_id),
            ineligible_reason="REFERENCE_QUOTE_MISSING",
        )
        request = {**unit, "tenant": tenant, "decision_slot_id": None}
        retained = installer.execute(_READ_UNIT, request).mappings().one()
    v6._assert_rejected(app, _R21_REFERENCE, request, "42501", "permission denied for function _read_o16_r21_prior_close_v1")
    v6._assert_rejected(app, _O16_ABSENCE_EVIDENCE, request, "42501",
                        "permission denied for function _read_o16_reference_absence_evidence_v1")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
            owner.execute(_R21_REFERENCE, request).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_R21_REFERENCE_SOURCE_INVALID"

    with admin.begin() as installer:
        v6._tenant(installer, keys)
        approve_r21_prior_close(installer, request, reference)
        approve_r21_mark(installer, request, mark)
        relations = _INPUTS + _ECONOMIC + _BASELINE_RELS + ("dayu_platform.quant_artifacts",)
        before = _read_economic_rows(installer, tenant, relations)
    with rr.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        if coverage=="complete":
            observed = owner.execute(_R21_REFERENCE, request).mappings().one()
            assert observed["reference_price_minor"] is None and observed["selected_quote"] is None
            assert observed["reference_at"] == reference.close_at
            assert observed["security_id"] == market.security_id
            proof = observed["reference_observation"]
            assert (proof["kind"], proof["security_id"], proof["purpose"]) == (
                "MISSING", str(market.security_id), "OFFICIAL_UNADJUSTED_CLOSE",
            )
            assert proof["reference_at"] == approvals._wire_timestamp(reference.close_at)
            assert isinstance(market_bytes := reference.artifact["inline_bytes"], bytes)
            coverage_proof = loads(market_bytes)["coverage"]["coverage_assertion"]
            assert proof["coverage_assertion_sha256"] == coverage_proof["raw_sha256"]
            for field in o49._BATCH_ELIGIBILITY:
                expected = retained[field]
                assert proof[field] == (str(expected) if isinstance(expected, UUID) else expected)
            assert owner.execute(_R21_REFERENCE, request).mappings().one() == observed
            evidence = owner.execute(_O16_ABSENCE_EVIDENCE, request).mappings().one()
            assert evidence["reference_observation"] == proof
            assert evidence["mark_selection"]["source"] == mark.identity
            assert evidence["unit_population"]["input_snapshot"] == [
                str(retained["input_snapshot_id"]), retained["input_snapshot_version"], retained["input_snapshot_sha256"],
            ]
            assert evidence["unit_population"]["evidence_bundle"] == [
                str(retained["evidence_bundle_id"]), retained["evidence_bundle_version"], retained["evidence_bundle_sha256"],
            ]
            assert evidence["unit_source_evidence"]["declared_count"] == 3
            assert evidence["input_snapshot_sources"]["declared_count"] == 3
        else:
            with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
                owner.execute(_R21_REFERENCE, request).one()
            assert isinstance(failure := rejected.value.orig, CheckViolation)
            assert failure.diag.message_primary == "O16_R21_REFERENCE_SOURCE_INVALID"
        if coverage=="present":
            priced = owner.execute(_R21_REFERENCE, keys).mappings().one()
            assert priced["reference_price_minor"] == 0
            assert priced["reference_observation"] == {"kind": "VALUE", "value": 0}
        with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
            owner.execute(_R21_REFERENCE, {**request, "decision_slot_id": keys["decision_slot_id"]}).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_R21_REFERENCE_SOURCE_INVALID"
    with admin.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == before


def test_r21_rejects_opening_map_cash_uuid_that_differs_from_native_ledger(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """即使合成工件摘要自洽，只要现金 UUID 与实际开仓不符，结算读取须失败。"""
    admin, _ = shadow_v6_candidate_pg
    unrelated_account = uuid4()

    def unrelated_cash_map(
        conn: Connection, portfolio: Row, ids: OpeningResourceIds, stamp: datetime,
        security: UUID, market_date: str, *, balance: int,
        shared_funding: dict[str, JsonValue] | None = None,
    ) -> Row:
        """在清单首写时替换现金 UUID，返回完整重算的合成工件键，存储失败时传播异常。"""
        return stage_typed_opening_map(
            conn, portfolio, replace(ids, cash=unrelated_account), stamp, security, market_date,
            balance=balance, shared_funding=shared_funding,
        )

    with monkeypatch.context() as patch:
        patch.setattr(buy_fixture, "stage_typed_opening_map", unrelated_cash_map)
        keys, _, _, _, _ = _stage_preproposal(admin, patch, forward_reference=True)
    with admin.begin() as writer:
        _install_sources(writer)
        v6._tenant(writer, keys)
        o11._complete_inputs(writer, keys)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        capture = owner.execute(_O16_CONTEXT, keys).mappings().one()
        assert capture["cash"]["cash_account_id"] != str(unrelated_account)
        for source_reader in (_R21_SETTLEMENT, _O16_PHYSICAL_CAPTURE):
            with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
                owner.execute(source_reader, keys).one()
            assert isinstance(wrong_cash := rejected.value.orig, CheckViolation)
            assert wrong_cash.diag.message_primary == "O16_OPENING_SETTLEMENT_SOURCE_INVALID"


@pytest.mark.parametrize("wrong_kind", ["ECONOMIC_GENESIS", "OPENING"])
def test_o16_rejects_q74_committed_with_other_opening_manifest(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    wrong_kind: Literal["ECONOMIC_GENESIS", "OPENING"],
) -> None:
    """走原 O44 提交另一段有效业务字节，验证原开仓父链仍可读且 O16 捕获拒绝。"""
    admin, _ = shadow_v6_candidate_pg
    keys, _, _, _, _ = _stage_preproposal(
        admin, monkeypatch, forward_reference=True, wrong_economic_manifest=wrong_kind,
    )
    with admin.begin() as writer:
        _install_sources(writer)
        v6._tenant(writer, keys)
        o11._complete_inputs(writer, keys)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        # 原 Q74 重新计算及实际开仓资金、交易、分录均成立，差异只在 O44 收到的原字节。
        settlement = owner.execute(_R21_SETTLEMENT, keys).mappings().one()
        other = settlement["opening_bytes" if wrong_kind == "ECONOMIC_GENESIS" else "funding_bytes"]
        proper = settlement["funding_bytes" if wrong_kind == "ECONOMIC_GENESIS" else "opening_bytes"]
        digests = dict(owner.execute(_Q74_MANIFEST_DIGESTS, keys).tuples().all())
        assert digests[wrong_kind] == codec._domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", other)
        assert digests[wrong_kind] != codec._domain_hash("DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", proper)
        with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
            owner.execute(_O16_PHYSICAL_CAPTURE, keys).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_OPENING_ECONOMIC_MANIFEST_INVALID"
        assert owner.execute(_ABSENT, keys).one() == (0, 0, 0, 0)


def _verify_o16_baseline_capture_market(conn: Connection, keys: Row, artifact: RowMapping, body: dict[str, JsonValue]) -> None:
    """接入已封存捕获、Q13/Q12、真实 Q03/Q06 及独立市场根；身份及内容失配时抛异常。"""
    baseline = conn.execute(_O16_BASELINE_CAPTURE_MARKET, keys).mappings().one()
    economic = baseline["own_economic_capture"]
    assert economic == {name: str(artifact[name]) if isinstance(artifact[name], UUID) else artifact[name] for name in (
        "tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version", "state",
        "producer_receipt_schema_name", "producer_receipt_schema_version", "producer_receipt_sha256",
    )}
    assert baseline["first_capture_at"] == artifact["created_at"]
    scope = baseline["baseline_scope"]
    assert scope["portfolio"] == body["economic_head"]
    assert _physical_column(scope["decision_batch"], "decision_batch_id") == str(keys["decision_batch_id"])
    assert _physical_column(baseline["unit_row"], "unit_id") == str(keys["unit_id"])
    assert baseline["derived_nav_minor"] == 3000
    assert (baseline["current_settled_quantity"], baseline["economic_target_quantity"],
            baseline["raw_settled_target_quantity"]) == (10, 30, 30)
    assert baseline["declared_weight"] == {"security_id": UUID(str(keys["security_id"])).hex, "target_weight_ppm": 1_000_000}
    assert baseline["currency_unit"] == {"currency": "USD", "minor_unit_exponent": 2}
    programme = baseline["programme"]
    assert programme["programme_name"] == "investment.nav-weight-programme-declaration"
    programme_root: JsonValue = {"tenant_id": str(keys["tenant_id"]),
        "enclosing_schema": {"schema_name": "investment.baseline-input-snapshot", "schema_version": 1},
        "field_path": [{"kind": "FIELD", "name": "programme"}, {"kind": "FIELD", "name": "evidence_sources"}],
        "declared_count": 0, "sources": []}
    assert programme["evidence_sources"] == {"declared_count": 0, "sources": [], "sources_root_sha256":
        codec._domain_hash("DAYU_WHOLE_SOURCE_SET_V1", codec._canonical(programme_root))}
    assert baseline["funding"] == body["funding"] and baseline["opening"] == body["opening"]
    assert baseline["settlement_account"]["funding_cash_ordinal"] == 0
    mark = conn.execute(_R21_MARK, keys).mappings().one()
    ref = conn.execute(_R21_REFERENCE, keys).mappings().one()
    refs: list[dict[str, JsonValue]] = []
    for label, selected in (("mark_selection", mark), ("reference_selection", ref)):
        quote = selected["selected_quote"]
        assert baseline[label] == {"source": selected["market_artifact"], "record_ordinal": quote["ordinal"],
                                   "purpose": quote["purpose"], "security_id": str(keys["security_id"])}
        refs.append({**selected["market_artifact"], "role": "MARKET_PRICE"})
        assert baseline["knowledge"] == selected["market_knowledge"]
    refs.extend(mark["market_source_refs"])
    refs.extend(ref["market_source_refs"])
    refs.append({**baseline["execution_instrument"]["source"], "role": "INSTRUMENT"})
    refs.append({**ref["session_schedule_artifact"], "role": "CALENDAR"})
    unique = list({codec._canonical({k: v for k, v in item.items() if k != "ordinal"}): item for item in refs}.values())
    roster: list[JsonValue] = [{**entry, "ordinal": ordinal} for ordinal, entry in enumerate(unique)]
    market: JsonValue = {"tenant_id": str(keys["tenant_id"]),
                         "enclosing_schema": {"schema_name": "investment.baseline-input-snapshot", "schema_version": 1},
                         "field_path": [{"kind": "FIELD", "name": "market_sources"}],
                         "declared_count": len(roster), "sources": roster}
    assert baseline["market_sources"] == {"declared_count": len(roster), "sources": roster,
                                         "sources_root_sha256": codec._domain_hash("DAYU_WHOLE_SOURCE_SET_V1", codec._canonical(market))}

    population = baseline["unit_population"]
    native_unit = conn.execute(_READ_UNIT, keys).mappings().one()
    for prefix in ("input_snapshot", "market_event_snapshot", "valuation_snapshot", "evidence_bundle"):
        assert population[prefix] == [str(native_unit[f"{prefix}_id"]), native_unit[f"{prefix}_version"],
                                      native_unit[f"{prefix}_sha256"]]
    assert population["data_snapshot"][2] == ref["data_snapshot_sha256"]
    assert population["valuation_snapshot"][2] == mark["valuation_snapshot_sha256"]
    evidence = conn.execute(text("""
        SELECT b.manifest_bytes,b.evidence_bundle_sha256,i.item_sha256,i.artifact_id
        FROM dayu_platform.quant_experiment_units u JOIN dayu_platform.quant_evidence_bundles b
         USING (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        JOIN dayu_platform.quant_evidence_bundle_items i
         USING (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
    """), keys).one()
    assert evidence.item_sha256 == population["evidence_item_sha256"]
    assert str(evidence.artifact_id) == ref["market_artifact"]["artifact_id"]
    assert evidence.evidence_bundle_sha256 == codec._domain_hash("DAYU_STAGED_O16_UNIT_EVIDENCE_BUNDLE_V1", evidence.manifest_bytes)
    expected_roster = baseline["input_snapshot_sources"]["sources"]
    assert len(expected_roster) == 3
    event_artifact_id = conn.execute(text("""SELECT artifact_id FROM dayu_platform.quant_market_event_snapshots
        WHERE (tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
            =(:tenant_id,:market_event_snapshot_id,:market_event_snapshot_version,:market_event_snapshot_sha256)
    """), {name: native_unit[name] for name in ("tenant_id", "market_event_snapshot_id",
                                          "market_event_snapshot_version", "market_event_snapshot_sha256")}).scalar_one()
    assert [entry["artifact_id"] for entry in expected_roster] == [ref["market_artifact"]["artifact_id"],
        str(event_artifact_id), mark["market_artifact"]["artifact_id"]]
    assert [(entry["ordinal"], entry["role"]) for entry in expected_roster] == [(n, "INPUT_SNAPSHOT") for n in range(3)]
    paths: tuple[tuple[str, list[JsonValue]], ...] = (
        ("input_snapshot_sources", [{"kind": "FIELD", "name": "input_snapshot_sources"}]),
        ("unit_source_evidence", [{"kind": "FIELD", "name": "units"},
             {"kind": "INDEX", "ordinal": 0}, {"kind": "FIELD", "name": "source_evidence"}]),
    )
    for field, source_path in paths:
        preimage: JsonValue = {"tenant_id": str(keys["tenant_id"]), "enclosing_schema": market["enclosing_schema"],
                               "field_path": source_path, "declared_count": 3, "sources": expected_roster}
        assert baseline[field] == {"declared_count": 3, "sources": expected_roster,
            "sources_root_sha256": codec._domain_hash("DAYU_WHOLE_SOURCE_SET_V1", codec._canonical(preimage))}

    _verify_o16_baseline_input_document(conn, keys, baseline, body)


def _verify_o16_baseline_input_document(conn: Connection, keys: Row, ctx: RowMapping, retained: dict[str, JsonValue]) -> None:
    """独立重算完整基线规范字节、捕获授权根和 V2 指纹，并拒绝两种自洽篡改。"""
    result = conn.execute(_BUILD_O16_INPUT, {**keys, "expected_input": None}).mappings().one()
    doc = result["document"]
    raw = result["canonical_bytes"]
    assert raw == codec._canonical(doc) and result["input_artifact_id"] == ctx["input_artifact_id"]
    assert set(doc) == {"header", "scope", "programme", "knowledge", "units", "input_snapshot_sources", "policy",
                        "strategy_weights", "own_economic_capture", "market_sources", "funding", "opening", "derived_nav_minor",
                        "currency_unit", "sources", "first_capture_at", "capture_authority", "source_decoder", "source_algorithm"}
    assert doc["scope"] == ctx["baseline_scope"] and doc["own_economic_capture"] == ctx["own_economic_capture"]
    assert doc["derived_nav_minor"] == 3000 and doc["first_capture_at"] == retained["captured_at"]
    assert doc["source_algorithm"] == {"schema_name": "investment.o16-baseline-materialization", "schema_version": 2}
    [unit] = doc["units"]
    assert unit["unit"] == ctx["unit_row"] and unit["source_evidence"] == ctx["unit_source_evidence"]
    assert unit["raw_settled_target_quantity"] == {"kind": "VALUE", "value": 30}
    assert unit["selected_sell_lot"] == {"kind": "ABSENT"}
    authority = doc["capture_authority"]
    authority_raw = b64decode(authority["canonical_bytes_base64"], validate=True)
    proof = loads(authority_raw)
    assert proof["scope"] == retained["scope"] and proof["economic_head"] == retained["economic_head"]
    assert authority["byte_length"] == len(authority_raw) and authority["raw_sha256"] == sha256(authority_raw).hexdigest()
    families = ("economic_head", "cash_accounts", "position_lots", "reservations", "economic_commits", "settlement_obligations",
                "settlement_events", "orders", "admissions", "reservation_memberships", "order_events", "fills", "fee_accruals",
                "projection_receipts", "supporting_rows")
    assert proof["native_rowset_root_sha256"] == codec._domain_hash("DAYU_STAGED_O16_RETAINED_ECONOMIC_ROWS_V1",
        codec._canonical([retained[name] for name in families]))
    source_roots: list[JsonValue] = [value["sources_root_sha256"] for value in (
        doc["input_snapshot_sources"], doc["market_sources"], unit["source_evidence"],
        doc["programme"]["evidence_sources"], doc["sources"],
    )]
    assert proof["source_root_manifest_sha256"] == codec._domain_hash("DAYU_STAGED_O16_BASELINE_SOURCE_ROOTS_V1",
        codec._canonical(source_roots))
    fingerprint_document: JsonValue = {"logical_input": {
        "schema": doc["header"]["schema"], "semantic_schema_binding_sha256": doc["header"]["profile"]["profile_binding_sha256"],
        "canonical_bytes_base64": b64encode(raw).decode(), "byte_length": len(raw), "raw_sha256": sha256(raw).hexdigest(),
    }, "storage": {"kind": "INLINE"}}
    assert result["input_fingerprint"] == codec._domain_hash("DAYU_O16_BASELINE_INPUT_FINGERPRINT_V2",
                                                             b"[]\x00" + codec._canonical(fingerprint_document))
    assert conn.execute(_BUILD_O16_INPUT, {**keys, "expected_input": raw}).mappings().one() == result
    altered = codec._canonical({**proof, "source_root_manifest_sha256": "0" * 64})
    forged_authority = {**authority, "canonical_bytes_base64": b64encode(altered).decode(),
                        "byte_length": len(altered), "raw_sha256": sha256(altered).hexdigest()}
    for forged in ({**doc, "capture_authority": forged_authority}, {**doc, "derived_nav_minor": 3001}):
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(_BUILD_O16_INPUT, {**keys, "expected_input": codec._canonical(forged)}).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_BASELINE_CAPTURE_AUTHORITY_INVALID"


def test_o16_seals_real_q02_capture_and_recovers_commit_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证原 Q02 事务回滚、真实 COMMIT 后 ACK 丢失及精确持久读回。"""
    admin, app = shadow_v6_candidate_pg
    keys, _, _, mark_source, reference_source = _stage_preproposal(admin, monkeypatch, forward_reference=True)
    assert reference_source is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        o11._complete_inputs(installer, keys)
        approve_r21_mark(installer, keys, mark_source)
        approve_r21_prior_close(installer, keys, reference_source)
        before = _read_economic_rows(installer, tenant, _ECONOMIC + _BASELINE_RELS)
    v6._assert_rejected(app, _SEAL_O16_CAPTURE, keys, "42501",
                        "permission denied for function _seal_staged_o16_economic_capture_v1")
    v6._assert_rejected(app, _O16_BASELINE_CAPTURE_MARKET, keys, "42501",
                        "permission denied for function _read_staged_o16_baseline_capture_market_v1")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as missing, owner.begin_nested():
            owner.execute(_O16_BASELINE_CAPTURE_MARKET, keys).one()
        assert isinstance(failure := missing.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_SEALED_CAPTURE_REQUIRED"
        assert owner.execute(_READ_O16_Q02, keys).one_or_none() is None
    with rr.connect() as operator:
        transaction = operator.begin()
        v6._tenant(operator, keys)
        operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        abandoned = operator.execute(_SEAL_O16_CAPTURE, keys).mappings().one()
        transaction.rollback()
    with admin.begin() as observer:
        assert observer.execute(_READ_O16_Q02, keys).one_or_none() is None

    issued: RowMapping | None = None
    original_commit = rr.dialect.do_commit
    with rr.connect() as operator, rr.connect() as observer:
        operator_driver = operator.connection.driver_connection
        assert observer.connection.driver_connection is not operator_driver

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """实际提交后向首次调用端丢弃本地返回。驱动或合成传输失败时抛异常。"""
            original_commit(connection)
            if connection.driver_connection is operator_driver:
                raise OSError(_CAPTURE_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_CAPTURE_ACK_LOSS), operator.begin():
                v6._tenant(operator, keys)
                operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                captured = operator.execute(_O16_PHYSICAL_CAPTURE, keys).mappings().one()
                issued = operator.execute(_SEAL_O16_CAPTURE, keys).mappings().one()
                assert issued["inline_bytes"] == captured["capture_bytes"]
                assert issued["artifact_id"] == abandoned["artifact_id"]
        operator.invalidate()
        with observer.begin():
            v6._tenant(observer, keys)
            row = observer.execute(_READ_O16_Q02, keys).mappings().one()
            assert issued is not None and row == issued and (row["state"], row["row_version"]) == ("SEALED", 2)
            assert row["sealed_at"] == row["created_at"]
            body = loads(row["inline_bytes"])
            receipt = loads(row["producer_receipt_bytes"])
            assert sha256(row["producer_receipt_bytes"]).hexdigest() == row["producer_receipt_sha256"]
            assert receipt["source_refs"] == body["sources"]["sources"]
            assert body["captured_at"] == approvals._wire_timestamp(row["created_at"])
            prefix: JsonValue = {**body["header"]["schema"], "profile_name": "OWN_ECONOMIC_CAPTURE_V1", "profile_version": 1}
            preimage: JsonValue = {"logical_document": body, "storage": {"kind": "INLINE"},
                                   "source_refs": receipt["source_refs"]}
            digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1",
                                        codec._canonical(prefix) + b"\x00" + codec._canonical(preimage))
            assert digest == row["artifact_content_sha256"] == receipt["artifact"]["artifact_content_sha256"]
            first_xmin = observer.execute(text("""SELECT xmin::text FROM dayu_platform.quant_artifacts
                WHERE tenant_id=:tenant_id AND artifact_id=:id AND artifact_version=1
            """), {"tenant_id": tenant, "id": row["artifact_id"]}).scalar_one()
            observer.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            assert observer.execute(_SEAL_O16_CAPTURE, keys).mappings().one() == row
            _verify_o16_baseline_capture_market(observer, keys, row, body)
        with observer.begin():
            assert observer.execute(text("""SELECT xmin::text FROM dayu_platform.quant_artifacts
                WHERE tenant_id=:tenant_id AND artifact_id=:id AND artifact_version=1
            """), {"tenant_id": tenant, "id": row["artifact_id"]}).scalar_one() == first_xmin
            assert _read_economic_rows(observer, tenant, _ECONOMIC + _BASELINE_RELS) == before


@pytest.mark.parametrize("allocation_side", ("BUY", "SELL"))
def test_o16_baseline_materialization_rolls_back_and_recovers_commit_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, allocation_side: str,
) -> None:
    """隔离引擎及合成注入器验证 Q02、Q22、Q23 同事务发布。预期不符时抛异常。"""
    admin, app = shadow_v6_candidate_pg
    reducing = allocation_side == "SELL"
    close = 400 if reducing else 100
    keys, _, _, mark_source, reference_source = _stage_preproposal(
        admin, monkeypatch, forward_reference=True, prior_close_minor=close, observe_opening_lot=reducing,
    )
    assert reference_source is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        o11._complete_inputs(installer, keys)
        approve_r21_mark(installer, keys, mark_source)
        approve_r21_prior_close(installer, keys, reference_source)
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        capture = owner.execute(_SEAL_O16_CAPTURE, keys).mappings().one()
        source = owner.execute(_BUILD_O16_INPUT, {**keys, "expected_input": None}).mappings().one()
        unit = source["document"]["units"][0]
        selection = unit["selected_sell_lot"]
        if reducing:
            retained = loads(capture["inline_bytes"])
            [lot] = retained["position_lots"]["rows"]
            lot_receipt_id = owner.execute(text("""
                SELECT projection_receipt_id FROM dayu_platform.shadow_projection_receipts
                WHERE tenant_id=:tenant_id AND portfolio_id=:portfolio_id AND subject_kind='LOT'
            """), keys).scalar_one()
            assert selection["kind"] == "SELECTED" and selection["available_quantity"] == 10
            assert selection["lot"] == lot
            assert selection["projection_receipt"] in retained["projection_receipts"]["rows"]
            assert _physical_column(selection["projection_receipt"], "projection_receipt_id") == str(lot_receipt_id)
            order = selection["creation_lineage"]
            assert [row["table_ordinal"] for row in order] == [19, 20, 20]
            assert [_physical_column(row, "ledger_transaction_id") for row in order] == [
                _physical_column(order[0], "ledger_transaction_id"),
            ] * 3
            assert _physical_column(order[1], "position_lot_id") == _physical_column(lot, "lot_id")
            assert [_physical_column(row, "posting_ordinal") for row in order[1:]] == [0, 1]
            forged = {**source["document"], "units": [{**unit, "selected_sell_lot": {"kind": "ABSENT"}}]}
            with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
                owner.execute(_BUILD_O16_INPUT, {**keys, "expected_input": codec._canonical(forged)}).one()
            assert isinstance(failure := rejected.value.orig, CheckViolation)
            assert failure.diag.message_primary == "O16_BASELINE_CAPTURE_AUTHORITY_INVALID"
        else:
            assert selection == {"kind": "ABSENT"}
    relations = _ECONOMIC + _BASELINE_RELS + ("dayu_platform.quant_artifacts",)
    with admin.begin() as observer:
        before = _read_economic_rows(observer, tenant, relations)
    v6._assert_rejected(app, _MATERIALIZE_O16, keys, "42501",
                        "permission denied for function _materialize_staged_o16_baseline_v1")
    with rr.connect() as operator:
        transaction = operator.begin()
        v6._tenant(operator, keys)
        operator.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._probe_o16_q23_failure() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
                IF NOT EXISTS (
                    SELECT FROM dayu_platform.baseline_allocation_batches b
                    JOIN dayu_platform.quant_artifacts a
                      ON (a.tenant_id,a.artifact_id,a.artifact_version)
                       = (b.tenant_id,b.baseline_input_artifact_id,b.baseline_input_artifact_version)
                    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.state,a.state)
                        = (NEW.tenant_id,NEW.baseline_allocation_batch_id,'DRAFT','SEALED')
                ) THEN
                    RAISE EXCEPTION 'O16_Q23_PROBE_PARENT_MISSING';
                END IF;
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_Q23_TEST_PROBE';
            END;
            $probe$;
            CREATE TRIGGER o16_q23_test_probe BEFORE INSERT ON dayu_platform.baseline_allocation_lines
                FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o16_q23_failure();
        """, execution_options=_NO_PARAMETERS)
        operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as rejected:
            operator.execute(_MATERIALIZE_O16, keys).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_Q23_TEST_PROBE"
        transaction.rollback()
    with admin.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == before

    issued: RowMapping | None = None
    original_commit = rr.dialect.do_commit
    with rr.connect() as operator, rr.connect() as observer:
        operator_driver = operator.connection.driver_connection
        assert observer.connection.driver_connection is not operator_driver

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """提交指定连接后合成丢失回执。参数是池连接，提交或注入失败时抛异常。"""
            original_commit(connection)
            if connection.driver_connection is operator_driver:
                raise OSError(_BASELINE_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_BASELINE_ACK_LOSS), operator.begin():
                v6._tenant(operator, keys)
                operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                issued = operator.execute(_MATERIALIZE_O16, keys).mappings().one()
        operator.invalidate()
        with observer.begin():
            v6._tenant(observer, keys)
            artifact = observer.execute(_READ_BASELINE_Q02, keys).mappings().one()
            batch = observer.execute(_READ_BASELINE_Q22, keys).mappings().one()
            line = observer.execute(_READ_BASELINE_Q23, keys).mappings().one()
            assert issued is not None and batch == issued
            assert (artifact["state"], artifact["row_version"]) == ("SEALED", 2)
            assert (batch["state"], batch["row_version"], batch["expected_line_count"]) == ("SEALED", 1, 1)
            assert artifact["artifact_id"] == source["input_artifact_id"] == batch["baseline_input_artifact_id"]
            assert artifact["inline_bytes"] == source["canonical_bytes"]
            assert batch["input_fingerprint"] == source["input_fingerprint"]
            receipt = loads(artifact["producer_receipt_bytes"])
            doc = loads(artifact["inline_bytes"])
            prefix: JsonValue = {**doc["header"]["schema"], "profile_name": "BASELINE_INPUT_V1", "profile_version": 1}
            preimage: JsonValue = {"logical_document": doc, "storage": {"kind": "INLINE"},
                                   "source_refs": doc["sources"]["sources"]}
            digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1",
                                        codec._canonical(prefix) + b"\x00" + codec._canonical(preimage))
            assert artifact["producer_receipt_sha256"] == sha256(artifact["producer_receipt_bytes"]).hexdigest()
            assert digest == receipt["artifact"]["artifact_content_sha256"] == artifact["artifact_content_sha256"]
            assert digest == batch["baseline_input_artifact_content_sha256"]
            assert (line["baseline_allocation_batch_id"], line["baseline_sha256"]) == (
                batch["baseline_allocation_batch_id"], batch["baseline_sha256"],
            )
            direction = "REDUCING" if reducing else "INCREASING"
            assert (line["side"], line["risk_direction"], line["no_trade_reason"]) == (allocation_side, direction, None)
            expected = (10, 7, -3, 0, close) if reducing else (10, 20, 10, 1000, close)
            assert (line["current_quantity"], line["baseline_target_quantity"], line["delta_quantity"],
                    line["required_cash_minor"], line["reference_price_minor"]) == expected
            committed = _read_economic_rows(observer, tenant, relations)
            assert all(committed[table] == before[table] for table in _ECONOMIC)
            observer.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
            assert observer.execute(_MATERIALIZE_O16, keys).mappings().one() == batch
        with observer.begin():
            assert _read_economic_rows(observer, tenant, relations) == committed


def test_o16_materializes_three_owned_baselines_as_one_transaction(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为独占 PostgreSQL 和合成夹具。验证三臂事务、原生身份及重放。证据不一致时抛异常。"""
    admin, app = shadow_v6_candidate_pg
    keys, market, _, mark, reference = _stage_preproposal(admin, monkeypatch, forward_reference=True)
    assert reference is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    portfolios = {"Q0": keys}
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        for code, quantity in (("A1", 5), ("A2", 15)):
            arm_id = installer.execute(text("""
                SELECT arm_id FROM dayu_platform.quant_experiment_arms
                WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_code)
                    = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,:code)
            """), {**keys, "code": code}).scalar_one()
            stamp = installer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(stamp, datetime)
            lot = OpeningLot(uuid4(), uuid4(), quantity=quantity)
            ids = OpeningResourceIds(uuid4(), uuid4(), (lot,))
            portfolio = buy_fixture._seed_portfolio(
                installer, keys, tenant, stamp, market, registered_arm_id=arm_id, registered_arm_code=code,
                opening_ids=ids,
            )
            buy_fixture._seed_opening_lots(installer, portfolio, ids.lots, market.security_id,
                                          market.cutoff_at.date().isoformat(), stamp)
            raw = read_typed_opening_manifests(installer, portfolio)
            opening_at = installer.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
            assert isinstance(opening_at, datetime)
            seed_opening_for_portfolio(
                installer, portfolio, balance=1000, opening_time=opening_at, cash_account_id=ids.cash,
                cash_transaction_id=ids.cash_transaction, lot_transactions=((lot.lot, lot.transaction),),
                opening_manifests=raw,
            )
            portfolios[code] = portfolio
        o11._complete_inputs(installer, keys)
        approve_r21_mark(installer, keys, mark)
        approve_r21_prior_close(installer, keys, reference)
        relations = _ECONOMIC + _BASELINE_RELS + ("dayu_platform.quant_artifacts",)
        before = _read_economic_rows(installer, tenant, relations)
    v6._assert_rejected(app, _MATERIALIZE_O16_BATCH, keys, "42501",
                        "permission denied for function _materialize_staged_o16_opening_batch_v1")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with admin.begin() as blocker, rr.connect() as operator:
        assert blocker.execute(text("""
            SELECT portfolio_id FROM dayu_platform.shadow_portfolios
            WHERE (tenant_id,portfolio_id,portfolio_version,portfolio_sha256)
                = (:tenant_id,:portfolio_id,:portfolio_version,:portfolio_sha256)
            FOR UPDATE
        """), portfolios["A2"]).scalar_one() == portfolios["A2"]["portfolio_id"]
        transaction = operator.begin()
        v6._tenant(operator, keys)
        operator.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._probe_o16_before_q15_fence() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
                RAISE EXCEPTION 'O16_CAPTURE_BEFORE_ARM_LOCKS';
            END;
            $probe$;
            CREATE TRIGGER o16_early_capture_probe BEFORE INSERT ON dayu_platform.quant_artifacts
                FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o16_before_q15_fence();
        """, execution_options=_NO_PARAMETERS)
        operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        operator.exec_driver_sql("SET LOCAL lock_timeout='250ms'")
        with pytest.raises(DBAPIError) as locked:
            operator.execute(_MATERIALIZE_O16_BATCH, keys).all()
        assert isinstance(failure := locked.value.orig, LockNotAvailable)
        assert failure.diag.context is not None and 'shadow_portfolios' in failure.diag.context
        transaction.rollback()
    with rr.connect() as operator:
        transaction = operator.begin()
        v6._tenant(operator, keys)
        operator.exec_driver_sql("""
            CREATE FUNCTION dayu_platform._probe_o16_third_arm() RETURNS trigger LANGUAGE plpgsql
            SET search_path=pg_catalog,pg_temp AS $probe$
            BEGIN
                IF NEW.arm_code='A2' THEN
                    IF (SELECT count(*) FROM dayu_platform.baseline_allocation_batches b
                        WHERE b.tenant_id=NEW.tenant_id AND b.state='SEALED' AND b.arm_code IN ('Q0','A1'))<>2 THEN
                        RAISE EXCEPTION 'O16_THIRD_ARM_PREDECESSORS_MISSING';
                    END IF;
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_THIRD_ARM_TEST_PROBE';
                END IF;
                RETURN NEW;
            END;
            $probe$;
            CREATE TRIGGER o16_third_arm_probe BEFORE INSERT ON dayu_platform.baseline_allocation_lines
                FOR EACH ROW EXECUTE FUNCTION dayu_platform._probe_o16_third_arm();
        """, execution_options=_NO_PARAMETERS)
        operator.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        with pytest.raises(DBAPIError) as rejected:
            operator.execute(_MATERIALIZE_O16_BATCH, keys).all()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_THIRD_ARM_TEST_PROBE"
        transaction.rollback()
    with admin.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == before

    issued: list[RowMapping] = []
    original_commit = rr.dialect.do_commit
    with rr.connect() as owner:
        driver = owner.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """实际提交指定连接后丢失整批回执。驱动或合成传输失败时抛异常。"""
            original_commit(connection)
            if connection.driver_connection is driver:
                raise OSError(_BASELINE_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_BASELINE_ACK_LOSS), owner.begin():
                v6._tenant(owner, keys)
                owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
                issued = list(owner.execute(_MATERIALIZE_O16_BATCH, keys).mappings())
                assert [batch["arm_code"] for batch in issued] == ["Q0", "A1", "A2"]
        owner.invalidate()
    with rr.begin() as observer:
        assert observer.connection.driver_connection is not driver
        v6._tenant(observer, keys)
        artifacts = {row["artifact_id"]: row for row in observer.execute(_READ_BASELINE_Q02, keys).mappings()}
        captures = {row["artifact_id"]: row for row in observer.execute(_READ_O16_Q02, keys).mappings()}
        assert len(artifacts) == len(captures) == 3
        assert {row["baseline_allocation_batch_id"]: row for row in observer.execute(_READ_BASELINE_Q22, keys).mappings()} == {
            row["baseline_allocation_batch_id"]: row for row in issued
        }
        lines = {row["arm_code"]: row for row in observer.execute(_READ_BASELINE_Q23, keys).mappings()}
        assert set(lines) == set(portfolios)
        for batch in issued:
            code = batch["arm_code"]
            portfolio = portfolios[code]
            assert batch["state"] == "SEALED" and batch["portfolio_id"] == portfolio["portfolio_id"]
            line = lines[code]
            current = {"Q0": 10, "A1": 5, "A2": 15}[code]
            assert (line["current_quantity"], line["baseline_target_quantity"], line["side"]) == (current, current + 10, "BUY")
            assert (line["baseline_sha256"], line["portfolio_id"]) == (batch["baseline_sha256"], portfolio["portfolio_id"])
            artifact = artifacts[batch["baseline_input_artifact_id"]]
            document = loads(artifact["inline_bytes"])
            own = captures[UUID(document["own_economic_capture"]["artifact_id"])]
            assert _physical_column(document["scope"]["portfolio"], "portfolio_id") == str(portfolio["portfolio_id"])
            assert _physical_column(loads(own["inline_bytes"])["scope"]["portfolio"], "portfolio_id") == str(portfolio["portfolio_id"])
        stable = _read_economic_rows(observer, tenant, relations)
        assert all(stable[table] == before[table] for table in _ECONOMIC)
        observer.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert observer.execute(_MATERIALIZE_O16_BATCH, keys).mappings().all() == issued
    with admin.begin() as observer:
        assert _read_economic_rows(observer, tenant, relations) == stable


def test_o16_sell_multi_lot_preserves_fifo_and_positive_fee(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在隔离 PostgreSQL 核对多批次 FIFO、整手和原卖出费。血缘或业务值失配时抛异常。"""
    admin, _ = shadow_v6_candidate_pg
    chosen = OpeningLot(UUID(int=20), uuid4(), quantity=4, days_before_cutoff=1)
    lots = (
        OpeningLot(UUID(int=30), uuid4(), quantity=40, days_before_cutoff=1),
        OpeningLot(UUID(int=5), uuid4(), quantity=5),
        chosen,
        OpeningLot(UUID(int=10), uuid4(), quantity=1, days_before_cutoff=2),
    )
    fees: tuple[JsonValue, ...] = ({
        "component_key": "commission", "notional_rate": {"numerator": 1, "denominator": 100},
        "quantity_rate": {"numerator": 0, "denominator": 1}, "fixed_minor": 7,
        "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
    },)
    keys, _, _, mark, reference = _stage_preproposal(
        admin, monkeypatch, forward_reference=True, prior_close_minor=1000, observe_opening_lot=True,
        opening_lots=lots, sell_fees=fees, lot_size=2,
    )
    assert reference is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        o11._complete_inputs(installer, keys)
        approve_r21_mark(installer, keys, mark)
        approve_r21_prior_close(installer, keys, reference)
        before = _read_economic_rows(installer, tenant, _ECONOMIC)
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        capture = owner.execute(_SEAL_O16_CAPTURE, keys).mappings().one()
        batch = owner.execute(_MATERIALIZE_O16, keys).mappings().one()
        # 用同一封存 Q09 验证费用现金不足时缩到一手或 HOLD。
        cash_bounds = owner.execute(text("""
            SELECT scenario.cash, allocation.quantity, allocation.required_cash, allocation.hold_reason
            FROM dayu_platform.quant_policy_snapshots p
            CROSS JOIN (VALUES (26), (46), (47)) scenario(cash)
            CROSS JOIN LATERAL dayu_platform._allocate_staged_o16_opening_v1(p,50,11,2,1000,scenario.cash,4) allocation
            WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
                = (:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
            ORDER BY scenario.cash
        """), keys).all()
        assert cash_bounds == [(26, 0, 0, "CASH_LIMIT"), (46, -2, 27, None), (47, -4, 47, None)]
    with admin.begin() as observer:
        v6._tenant(observer, keys)
        assert observer.execute(_READ_BASELINE_Q22, keys).mappings().one() == batch
        artifact = observer.execute(_READ_BASELINE_Q02, keys).mappings().one()
        [unit] = loads(artifact["inline_bytes"])["units"]
        [_, opening] = loads(capture["inline_bytes"])["economic_commits"]
        assert opening["transactions"]["declared_count"] == 5 and opening["postings"]["declared_count"] == 10
        selection = unit["selected_sell_lot"]
        assert unit["current_settled_quantity"] == 50 and unit["raw_settled_target_quantity"]["value"] == 11
        assert selection["available_quantity"] == chosen.quantity
        assert _physical_column(selection["lot"], "lot_id") == str(chosen.lot)
        assert _physical_column(selection["projection_receipt"], "lot_id") == str(chosen.lot)
        assert _physical_column(selection["creation_lineage"][0], "ledger_transaction_id") == str(chosen.transaction)
        line = observer.execute(_READ_BASELINE_Q23, keys).mappings().one()
        assert (line["current_quantity"], line["baseline_target_quantity"], line["delta_quantity"], line["lot_size"],
                line["side"], line["risk_direction"], line["reference_price_minor"], line["required_cash_minor"]) == (
            50, 46, -4, 2, "SELL", "REDUCING", 1000, 47,
        )
        assert _read_economic_rows(observer, tenant, _ECONOMIC) == before


def test_o16_sell_without_original_lot_observation_does_not_publish(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数是隔离引擎和合成夹具。缺少原 LOT 收据时拒绝基线发布，失配时抛异常。"""
    admin, _ = shadow_v6_candidate_pg
    keys, _, _, mark, reference = _stage_preproposal(admin, monkeypatch, forward_reference=True, prior_close_minor=400)
    assert reference is not None
    assert isinstance(tenant := keys["tenant_id"], UUID)
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        o11._complete_inputs(installer, keys)
        approve_r21_mark(installer, keys, mark)
        approve_r21_prior_close(installer, keys, reference)
        before = _read_economic_rows(installer, tenant, _ECONOMIC + _BASELINE_RELS)

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        owner.execute(_SEAL_O16_CAPTURE, keys).one()
        with pytest.raises(DBAPIError) as rejected, owner.begin_nested():
            owner.execute(_MATERIALIZE_O16, keys).one()
        assert isinstance(failure := rejected.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_BASELINE_SELL_LOT_LINEAGE_REQUIRED"
    with admin.begin() as observer:
        v6._tenant(observer, keys)
        assert observer.execute(_READ_O16_Q02, keys).one() is not None
        assert observer.execute(_READ_BASELINE_Q02, keys).one_or_none() is None
        assert _read_economic_rows(observer, tenant, _ECONOMIC + _BASELINE_RELS) == before


def test_o16_rejects_sealed_evidence_with_wrong_security(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原 Q07/Q08 封存摘要自洽时，O16 仍拒绝另一证券的提取身份。"""
    admin, _ = shadow_v6_candidate_pg
    original = policy_parents.seal_o16_prior_close_evidence

    def seal_other_security(conn: Connection, tenant: UUID, security: UUID, source: Row, stamp: datetime) -> Row:
        """用另一证券真实封存同一报价证据；数据库拒绝时传播异常。"""
        other = uuid4()
        assert other != security
        return original(conn, tenant, other, source, stamp)

    with monkeypatch.context() as patch:
        patch.setattr(policy_parents, "seal_o16_prior_close_evidence", seal_other_security)
        keys, _, _, mark_source, reference_source = _stage_preproposal(admin, patch, forward_reference=True)
    assert reference_source is not None
    with admin.begin() as installer:
        _install_sources(installer)
        v6._tenant(installer, keys)
        o11._complete_inputs(installer, keys)
        approve_r21_mark(installer, keys, mark_source)
        approve_r21_prior_close(installer, keys, reference_source)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as owner:
        v6._tenant(owner, keys)
        owner.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        assert owner.execute(_SEAL_O16_CAPTURE, keys).mappings().one()["state"] == "SEALED"
        with pytest.raises(DBAPIError) as error, owner.begin_nested():
            owner.execute(_O16_BASELINE_CAPTURE_MARKET, keys).one()
        assert isinstance(failure := error.value.orig, CheckViolation)
        assert failure.diag.message_primary == "O16_UNIT_SOURCE_POPULATION_INVALID"
