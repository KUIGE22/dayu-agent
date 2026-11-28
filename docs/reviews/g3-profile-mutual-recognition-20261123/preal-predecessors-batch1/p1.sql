-- P1:9 table dayu_platform.quant_evidence_bundles
CREATE TABLE "dayu_platform"."quant_evidence_bundles" (
  "tenant_id" uuid NOT NULL,
  "evidence_bundle_id" uuid NOT NULL,
  "evidence_bundle_version" bigint NOT NULL,
  "evidence_bundle_sha256" char(64) NOT NULL,
  "expected_item_count" integer NOT NULL,
  "manifest_bytes" bytea NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:11 table dayu_platform.quant_policy_snapshots
CREATE TABLE "dayu_platform"."quant_policy_snapshots" (
  "tenant_id" uuid NOT NULL,
  "policy_snapshot_id" uuid NOT NULL,
  "policy_snapshot_version" bigint NOT NULL,
  "policy_snapshot_sha256" char(64) NOT NULL,
  "policy_bytes" bytea NOT NULL,
  "lot_rounding" varchar(16) NOT NULL,
  "caution_cap_ppm" integer NOT NULL,
  "currency" char(3) NOT NULL,
  "fee_tax_slippage_sha256" char(64) NOT NULL,
  "risk_t1_fallback_sha256" char(64) NOT NULL,
  "threshold_policy_version" bigint NOT NULL,
  "threshold_policy_sha256" char(64) NOT NULL,
  "return_method_version" bigint NOT NULL,
  "return_window_seconds" bigint NOT NULL,
  "return_anchor_kind" varchar(24) NOT NULL,
  "return_anchor_timezone" varchar(64) NOT NULL,
  "brief_policy_version" bigint NOT NULL,
  "brief_policy_sha256" char(64) NOT NULL,
  "billing_limitation_mode" varchar(40) NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:12 table dayu_platform.quant_experiments
CREATE TABLE "dayu_platform"."quant_experiments" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "policy_snapshot_id" uuid NOT NULL,
  "policy_snapshot_version" bigint NOT NULL,
  "policy_snapshot_sha256" char(64) NOT NULL,
  "cost_base_currency" char(3) NOT NULL,
  "eligibility_sha256" char(64) NOT NULL,
  "assignment_mode" varchar(24) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "minimum_window_seconds" bigint NOT NULL,
  "stop_policy_sha256" char(64) NOT NULL,
  "cost_allocation_policy_version" bigint NOT NULL,
  "cost_allocation_policy_sha256" char(64) NOT NULL,
  "cost_recipient_manifest_sha256" char(64) NOT NULL,
  "shared_pool_recipient_id" uuid NOT NULL,
  "shared_pool_recipient_sha256" char(64) NOT NULL,
  "shared_pool_weight_ppm" integer NOT NULL,
  "positive_cost_weight_recipient_count" integer NOT NULL,
  "frozen_materialized_unit_count" integer NULL,
  "frozen_materialized_unit_manifest_root_sha256" char(64) NULL,
  "state" varchar(12) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:13 table dayu_platform.quant_experiment_arms
CREATE TABLE "dayu_platform"."quant_experiment_arms" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "treatment_policy_sha256" char(64) NOT NULL,
  "cost_allocation_weight_ppm" integer NOT NULL,
  "cost_recipient_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:14 table dayu_platform.quant_experiment_units
CREATE TABLE "dayu_platform"."quant_experiment_units" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "decision_batch_id" uuid NOT NULL,
  "decision_batch_version" bigint NOT NULL,
  "decision_batch_sha256" char(64) NOT NULL,
  "unit_id" uuid NOT NULL,
  "unit_version" bigint NOT NULL,
  "unit_sha256" char(64) NOT NULL,
  "candidate_id" uuid NOT NULL,
  "security_id" uuid NOT NULL,
  "input_snapshot_id" uuid NOT NULL,
  "input_snapshot_version" bigint NOT NULL,
  "input_snapshot_sha256" char(64) NOT NULL,
  "valuation_snapshot_id" uuid NOT NULL,
  "valuation_snapshot_version" bigint NOT NULL,
  "valuation_snapshot_sha256" char(64) NOT NULL,
  "market_event_snapshot_id" uuid NOT NULL,
  "market_event_snapshot_version" bigint NOT NULL,
  "market_event_snapshot_sha256" char(64) NOT NULL,
  "evidence_bundle_id" uuid NOT NULL,
  "evidence_bundle_version" bigint NOT NULL,
  "evidence_bundle_sha256" char(64) NOT NULL,
  "policy_snapshot_id" uuid NOT NULL,
  "policy_snapshot_version" bigint NOT NULL,
  "policy_snapshot_sha256" char(64) NOT NULL,
  "unit_ordinal" integer NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "unit_state" varchar(16) NOT NULL,
  "eligibility_result" varchar(12) NULL,
  "ineligible_reason" varchar(48) NULL,
  "eligibility_policy_version" bigint NULL,
  "eligibility_policy_sha256" char(64) NULL,
  "eligibility_input_sha256" char(64) NULL,
  "eligibility_receipt_id" uuid NULL,
  "eligibility_receipt_version" bigint NULL,
  "eligibility_receipt_sha256" char(64) NULL,
  "last_transition_source_kind" varchar(32) NOT NULL,
  "transition_source_manifest_sha256" char(64) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "evaluated_at" timestamptz NULL
);

-- P1:15 table dayu_platform.quant_decision_batches
CREATE TABLE "dayu_platform"."quant_decision_batches" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "decision_batch_id" uuid NOT NULL,
  "decision_batch_version" bigint NOT NULL,
  "decision_batch_sha256" char(64) NOT NULL,
  "expected_unit_count" integer NOT NULL,
  "eligible_unit_count" integer NOT NULL,
  "ineligible_unit_count" integer NOT NULL,
  "expected_slot_count" integer NOT NULL,
  "unit_manifest_root_sha256" char(64) NOT NULL,
  "slot_manifest_root_sha256" char(64) NOT NULL,
  "batch_cutoff_at" timestamptz NOT NULL,
  "input_state" varchar(20) NOT NULL,
  "execution_state" varchar(24) NOT NULL,
  "execution_failure_code" varchar(64) NULL,
  "ineligible_finalization_state" varchar(8) NOT NULL,
  "ineligible_expected_treatment_count" integer NOT NULL,
  "ineligible_expected_proposal_line_count" integer NOT NULL,
  "ineligible_treatment_root_sha256" char(64) NULL,
  "ineligible_proposal_line_root_sha256" char(64) NULL,
  "ineligible_finalization_receipt_id" uuid NULL,
  "ineligible_finalization_receipt_version" bigint NULL,
  "ineligible_finalization_receipt_sha256" char(64) NULL,
  "ineligible_finalized_at" timestamptz NULL,
  "input_row_version" bigint NOT NULL,
  "execution_row_version" bigint NOT NULL,
  "ineligible_finalization_row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL,
  "execution_closed_at" timestamptz NULL
);

-- P1:16 table dayu_platform.quant_decision_slots
CREATE TABLE "dayu_platform"."quant_decision_slots" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "decision_batch_id" uuid NOT NULL,
  "decision_batch_version" bigint NOT NULL,
  "decision_batch_sha256" char(64) NOT NULL,
  "unit_id" uuid NOT NULL,
  "unit_version" bigint NOT NULL,
  "unit_sha256" char(64) NOT NULL,
  "candidate_id" uuid NOT NULL,
  "security_id" uuid NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "decision_slot_id" uuid NOT NULL,
  "execution_window_id" uuid NOT NULL,
  "slot_policy_sha256" char(64) NOT NULL,
  "slot_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:161 constraint dayu_platform.quant_evidence_bundles.pk_quant_evidence_bundles
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "pk_quant_evidence_bundles" PRIMARY KEY ("tenant_id", "evidence_bundle_id", "evidence_bundle_version") NOT DEFERRABLE;

-- P1:162 constraint dayu_platform.quant_evidence_bundles.ck_q07_evidence_bundle_sha256
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "ck_q07_evidence_bundle_sha256" CHECK (evidence_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:163 constraint dayu_platform.quant_evidence_bundles.uq_qeb_exact
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "uq_qeb_exact" UNIQUE ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256") NOT DEFERRABLE;

-- P1:164 constraint dayu_platform.quant_evidence_bundles.ck_q07_evidence_bundle_version
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "ck_q07_evidence_bundle_version" CHECK (evidence_bundle_version > 0);

-- P1:165 constraint dayu_platform.quant_evidence_bundles.ck_q07_expected_item_count
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "ck_q07_expected_item_count" CHECK (expected_item_count >= 0);

-- P1:166 constraint dayu_platform.quant_evidence_bundles.ck_q07_state
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "ck_q07_state" CHECK (state IN ('DRAFT', 'SEALED'));

-- P1:167 constraint dayu_platform.quant_evidence_bundles.ck_q07_seal_time
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "ck_q07_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:179 constraint dayu_platform.quant_policy_snapshots.pk_quant_policy_snapshots
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "pk_quant_policy_snapshots" PRIMARY KEY ("tenant_id", "policy_snapshot_id", "policy_snapshot_version") NOT DEFERRABLE;

-- P1:180 constraint dayu_platform.quant_policy_snapshots.ck_q09_policy_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_policy_snapshot_sha256" CHECK (policy_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:181 constraint dayu_platform.quant_policy_snapshots.ck_q09_fee_tax_slippage_sha256
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_fee_tax_slippage_sha256" CHECK (fee_tax_slippage_sha256 ~ '^[0-9a-f]{64}$');

-- P1:182 constraint dayu_platform.quant_policy_snapshots.ck_q09_risk_t1_fallback_sha256
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_risk_t1_fallback_sha256" CHECK (risk_t1_fallback_sha256 ~ '^[0-9a-f]{64}$');

-- P1:183 constraint dayu_platform.quant_policy_snapshots.ck_q09_threshold_policy_sha256
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_threshold_policy_sha256" CHECK (threshold_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:184 constraint dayu_platform.quant_policy_snapshots.ck_q09_brief_policy_sha256
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_brief_policy_sha256" CHECK (brief_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:185 constraint dayu_platform.quant_policy_snapshots.uq_policy_exact
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "uq_policy_exact" UNIQUE ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256") NOT DEFERRABLE;

-- P1:186 constraint dayu_platform.quant_policy_snapshots.uq_policy_cost_currency
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "uq_policy_cost_currency" UNIQUE ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256", "currency") NOT DEFERRABLE;

-- P1:187 constraint dayu_platform.quant_policy_snapshots.uq_policy_evaluation_brief_exact
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "uq_policy_evaluation_brief_exact" UNIQUE ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256", "threshold_policy_version", "threshold_policy_sha256", "return_method_version", "return_window_seconds", "return_anchor_kind", "return_anchor_timezone", "brief_policy_version", "brief_policy_sha256", "billing_limitation_mode") NOT DEFERRABLE;

-- P1:188 constraint dayu_platform.quant_policy_snapshots.ck_q09_policy_snapshot_version
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_policy_snapshot_version" CHECK (policy_snapshot_version > 0);

-- P1:189 constraint dayu_platform.quant_policy_snapshots.ck_q09_lot_rounding
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_lot_rounding" CHECK (lot_rounding = 'TOWARD_ZERO');

-- P1:190 constraint dayu_platform.quant_policy_snapshots.ck_q09_caution_cap_ppm
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_caution_cap_ppm" CHECK (caution_cap_ppm BETWEEN 0 AND 1000000);

-- P1:191 constraint dayu_platform.quant_policy_snapshots.ck_q09_threshold_policy_version
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_threshold_policy_version" CHECK (threshold_policy_version > 0);

-- P1:192 constraint dayu_platform.quant_policy_snapshots.ck_q09_return_method_version
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_return_method_version" CHECK (return_method_version > 0);

-- P1:193 constraint dayu_platform.quant_policy_snapshots.ck_q09_return_window_seconds
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_return_window_seconds" CHECK (return_window_seconds > 0);

-- P1:194 constraint dayu_platform.quant_policy_snapshots.ck_q09_return_anchor_kind
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_return_anchor_kind" CHECK (return_anchor_kind IN ('OUTCOME_AS_OF', 'MARKET_CLOSE'));

-- P1:195 constraint dayu_platform.quant_policy_snapshots.ck_q09_brief_policy_version
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_brief_policy_version" CHECK (brief_policy_version > 0);

-- P1:196 constraint dayu_platform.quant_policy_snapshots.ck_q09_billing_limitation_mode
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_billing_limitation_mode" CHECK (billing_limitation_mode IN ('REQUIRE_ACTUAL_ALWAYS', 'REQUIRE_ACTUAL_FOR_PROMOTION', 'ALLOW_ESTIMATE_ONLY_WITH_DISCLOSURE'));

-- P1:197 constraint dayu_platform.quant_policy_snapshots.ck_q09_state
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_state" CHECK (state IN ('DRAFT', 'SEALED'));

-- P1:198 constraint dayu_platform.quant_policy_snapshots.ck_q09_seal_time
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:199 constraint dayu_platform.quant_policy_snapshots.ck_q09_policy_bytes_length
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "ck_q09_policy_bytes_length" CHECK (octet_length(policy_bytes) BETWEEN 1 AND 131072);

-- P1:200 constraint dayu_platform.quant_experiments.pk_quant_experiments
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "pk_quant_experiments" PRIMARY KEY ("tenant_id", "experiment_id", "experiment_version") NOT DEFERRABLE;

-- P1:201 constraint dayu_platform.quant_experiments.ck_q10_experiment_config_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:202 constraint dayu_platform.quant_experiments.ck_q10_policy_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_policy_snapshot_sha256" CHECK (policy_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:203 constraint dayu_platform.quant_experiments.ck_q10_eligibility_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_eligibility_sha256" CHECK (eligibility_sha256 ~ '^[0-9a-f]{64}$');

-- P1:204 constraint dayu_platform.quant_experiments.ck_q10_stop_policy_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_stop_policy_sha256" CHECK (stop_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:205 constraint dayu_platform.quant_experiments.ck_q10_cost_allocation_policy_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_cost_allocation_policy_sha256" CHECK (cost_allocation_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:206 constraint dayu_platform.quant_experiments.ck_q10_cost_recipient_manifest_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_cost_recipient_manifest_sha256" CHECK (cost_recipient_manifest_sha256 ~ '^[0-9a-f]{64}$');

-- P1:207 constraint dayu_platform.quant_experiments.ck_q10_shared_pool_recipient_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_shared_pool_recipient_sha256" CHECK (shared_pool_recipient_sha256 ~ '^[0-9a-f]{64}$');

-- P1:208 constraint dayu_platform.quant_experiments.ck_q10_frozen_materialized_unit_manifest_root_sha256
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_frozen_materialized_unit_manifest_root_sha256" CHECK (frozen_materialized_unit_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:209 constraint dayu_platform.quant_experiments.uq_experiment_exact
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "uq_experiment_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") NOT DEFERRABLE;

-- P1:210 constraint dayu_platform.quant_experiments.uq_experiment_outcome_population
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "uq_experiment_outcome_population" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "frozen_materialized_unit_count", "frozen_materialized_unit_manifest_root_sha256") NOT DEFERRABLE;

-- P1:211 constraint dayu_platform.quant_experiments.uq_experiment_cost_manifest
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "uq_experiment_cost_manifest" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256") NOT DEFERRABLE;

-- P1:212 constraint dayu_platform.quant_experiments.uq_experiment_cost_currency
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "uq_experiment_cost_currency" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "cost_base_currency") NOT DEFERRABLE;

-- P1:213 constraint dayu_platform.quant_experiments.uq_shared_pool_cost_recipient
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "uq_shared_pool_cost_recipient" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256", "shared_pool_weight_ppm") NOT DEFERRABLE;

-- P1:214 constraint dayu_platform.quant_experiments.ck_q10_experiment_version
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_experiment_version" CHECK (experiment_version > 0);

-- P1:215 constraint dayu_platform.quant_experiments.ck_q10_policy_snapshot_version
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_policy_snapshot_version" CHECK (policy_snapshot_version > 0);

-- P1:216 constraint dayu_platform.quant_experiments.ck_experiment_paired_mode
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_experiment_paired_mode" CHECK (assignment_mode = 'PAIRED_WITHIN_UNIT');

-- P1:217 constraint dayu_platform.quant_experiments.ck_q10_minimum_window_seconds
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_minimum_window_seconds" CHECK (minimum_window_seconds > 0);

-- P1:218 constraint dayu_platform.quant_experiments.ck_q10_cost_allocation_policy_version
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_cost_allocation_policy_version" CHECK (cost_allocation_policy_version > 0);

-- P1:219 constraint dayu_platform.quant_experiments.ck_q10_shared_pool_weight_ppm
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_shared_pool_weight_ppm" CHECK (shared_pool_weight_ppm BETWEEN 0 AND 1000000);

-- P1:220 constraint dayu_platform.quant_experiments.ck_q10_positive_cost_weight_recipient_count
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_positive_cost_weight_recipient_count" CHECK (positive_cost_weight_recipient_count > 0);

-- P1:221 constraint dayu_platform.quant_experiments.ck_q10_frozen_materialized_unit_count
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_frozen_materialized_unit_count" CHECK (frozen_materialized_unit_count >= 0);

-- P1:222 constraint dayu_platform.quant_experiments.ck_q10_state
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_q10_state" CHECK (state IN ('DRAFT', 'ADMITTED', 'RUNNING', 'FROZEN', 'EVALUATED'));

-- P1:223 constraint dayu_platform.quant_experiments.ck_experiment_state_time
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "ck_experiment_state_time" CHECK ((CASE WHEN state IN ('DRAFT','ADMITTED','RUNNING') THEN frozen_materialized_unit_count IS NULL AND frozen_materialized_unit_manifest_root_sha256 IS NULL WHEN state IN ('FROZEN','EVALUATED') THEN frozen_materialized_unit_count IS NOT NULL AND frozen_materialized_unit_manifest_root_sha256 IS NOT NULL ELSE FALSE END) IS TRUE);

-- P1:224 constraint dayu_platform.quant_experiment_arms.pk_quant_experiment_arms
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "pk_quant_experiment_arms" PRIMARY KEY ("tenant_id", "experiment_id", "experiment_version", "arm_id") NOT DEFERRABLE;

-- P1:225 constraint dayu_platform.quant_experiment_arms.ck_q11_experiment_config_sha256
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "ck_q11_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:226 constraint dayu_platform.quant_experiment_arms.ck_q11_treatment_policy_sha256
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "ck_q11_treatment_policy_sha256" CHECK (treatment_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:227 constraint dayu_platform.quant_experiment_arms.ck_q11_cost_recipient_sha256
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "ck_q11_cost_recipient_sha256" CHECK (cost_recipient_sha256 ~ '^[0-9a-f]{64}$');

-- P1:228 constraint dayu_platform.quant_experiment_arms.uq_arm_exact
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "uq_arm_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") NOT DEFERRABLE;

-- P1:229 constraint dayu_platform.quant_experiment_arms.uq_arm_code_exact
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "uq_arm_code_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") NOT DEFERRABLE;

-- P1:230 constraint dayu_platform.quant_experiment_arms.uq_arm_cost_recipient
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "uq_arm_cost_recipient" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "cost_allocation_weight_ppm", "cost_recipient_sha256") NOT DEFERRABLE;

-- P1:231 constraint dayu_platform.quant_experiment_arms.ck_q11_experiment_version
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "ck_q11_experiment_version" CHECK (experiment_version > 0);

-- P1:232 constraint dayu_platform.quant_experiment_arms.ck_q11_arm_code
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "ck_q11_arm_code" CHECK (arm_code IN ('Q0', 'A1', 'A2'));

-- P1:233 constraint dayu_platform.quant_experiment_arms.ck_q11_cost_allocation_weight_ppm
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "ck_q11_cost_allocation_weight_ppm" CHECK (cost_allocation_weight_ppm BETWEEN 0 AND 1000000);

-- P1:234 constraint dayu_platform.quant_experiment_units.pk_quant_experiment_units
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "pk_quant_experiment_units" PRIMARY KEY ("tenant_id", "experiment_id", "experiment_version", "decision_batch_id", "decision_batch_version", "unit_id", "unit_version") NOT DEFERRABLE;

-- P1:235 constraint dayu_platform.quant_experiment_units.ck_q12_experiment_config_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:236 constraint dayu_platform.quant_experiment_units.ck_q12_decision_batch_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_decision_batch_sha256" CHECK (decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:237 constraint dayu_platform.quant_experiment_units.ck_q12_unit_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_unit_sha256" CHECK (unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:238 constraint dayu_platform.quant_experiment_units.ck_q12_input_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_input_snapshot_sha256" CHECK (input_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:239 constraint dayu_platform.quant_experiment_units.ck_q12_valuation_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_valuation_snapshot_sha256" CHECK (valuation_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:240 constraint dayu_platform.quant_experiment_units.ck_q12_market_event_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_market_event_snapshot_sha256" CHECK (market_event_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:241 constraint dayu_platform.quant_experiment_units.ck_q12_evidence_bundle_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_evidence_bundle_sha256" CHECK (evidence_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:242 constraint dayu_platform.quant_experiment_units.ck_q12_policy_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_policy_snapshot_sha256" CHECK (policy_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:243 constraint dayu_platform.quant_experiment_units.ck_q12_eligibility_policy_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_eligibility_policy_sha256" CHECK (eligibility_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:244 constraint dayu_platform.quant_experiment_units.ck_q12_eligibility_input_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_eligibility_input_sha256" CHECK (eligibility_input_sha256 ~ '^[0-9a-f]{64}$');

-- P1:245 constraint dayu_platform.quant_experiment_units.ck_q12_eligibility_receipt_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_eligibility_receipt_sha256" CHECK (eligibility_receipt_sha256 ~ '^[0-9a-f]{64}$');

-- P1:246 constraint dayu_platform.quant_experiment_units.ck_q12_transition_source_manifest_sha256
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_transition_source_manifest_sha256" CHECK (transition_source_manifest_sha256 ~ '^[0-9a-f]{64}$');

-- P1:247 constraint dayu_platform.quant_experiment_units.uq_unit_exact
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "uq_unit_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id") NOT DEFERRABLE;

-- P1:248 constraint dayu_platform.quant_experiment_units.uq_quant_unit_batch_security
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "uq_quant_unit_batch_security" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "security_id") NOT DEFERRABLE;

-- P1:249 constraint dayu_platform.quant_experiment_units.uq_unit_evidence_scope
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "uq_unit_evidence_scope" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256") NOT DEFERRABLE;

-- P1:250 constraint dayu_platform.quant_experiment_units.uq_unit_eligibility_eligible
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "uq_unit_eligibility_eligible" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id", "eligibility_result", "eligibility_policy_version", "eligibility_policy_sha256", "eligibility_input_sha256", "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256") NOT DEFERRABLE;

-- P1:251 constraint dayu_platform.quant_experiment_units.uq_unit_eligibility_ineligible
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "uq_unit_eligibility_ineligible" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id", "eligibility_result", "ineligible_reason", "eligibility_policy_version", "eligibility_policy_sha256", "eligibility_input_sha256", "eligibility_receipt_id", "eligibility_receipt_version", "eligibility_receipt_sha256") NOT DEFERRABLE;

-- P1:252 constraint dayu_platform.quant_experiment_units.ck_q12_experiment_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_experiment_version" CHECK (experiment_version > 0);

-- P1:253 constraint dayu_platform.quant_experiment_units.ck_q12_decision_batch_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_decision_batch_version" CHECK (decision_batch_version > 0);

-- P1:254 constraint dayu_platform.quant_experiment_units.ck_q12_unit_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_unit_version" CHECK (unit_version > 0);

-- P1:255 constraint dayu_platform.quant_experiment_units.ck_q12_input_snapshot_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_input_snapshot_version" CHECK (input_snapshot_version > 0);

-- P1:256 constraint dayu_platform.quant_experiment_units.ck_q12_valuation_snapshot_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_valuation_snapshot_version" CHECK (valuation_snapshot_version > 0);

-- P1:257 constraint dayu_platform.quant_experiment_units.ck_q12_market_event_snapshot_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_market_event_snapshot_version" CHECK (market_event_snapshot_version > 0);

-- P1:258 constraint dayu_platform.quant_experiment_units.ck_q12_evidence_bundle_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_evidence_bundle_version" CHECK (evidence_bundle_version > 0);

-- P1:259 constraint dayu_platform.quant_experiment_units.ck_q12_policy_snapshot_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_policy_snapshot_version" CHECK (policy_snapshot_version > 0);

-- P1:260 constraint dayu_platform.quant_experiment_units.ck_q12_unit_ordinal
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_unit_ordinal" CHECK (unit_ordinal >= 0);

-- P1:261 constraint dayu_platform.quant_experiment_units.ck_q12_unit_state
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_unit_state" CHECK (unit_state IN ('MATERIALIZED', 'ELIGIBLE', 'INELIGIBLE', 'DECIDED', 'OUTCOME_PENDING', 'EVALUATED'));

-- P1:262 constraint dayu_platform.quant_experiment_units.ck_q12_eligibility_result
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_q12_eligibility_result" CHECK (eligibility_result IN ('ELIGIBLE', 'INELIGIBLE'));

-- P1:263 constraint dayu_platform.quant_experiment_units.ck_unit_eligibility_authority
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_eligibility_authority" CHECK ((unit_state = 'MATERIALIZED' AND (eligibility_result IS NULL AND ineligible_reason IS NULL AND eligibility_policy_version IS NULL AND eligibility_policy_sha256 IS NULL AND eligibility_input_sha256 IS NULL AND eligibility_receipt_id IS NULL AND eligibility_receipt_version IS NULL AND eligibility_receipt_sha256 IS NULL)) OR (unit_state IN ('ELIGIBLE','INELIGIBLE','DECIDED','OUTCOME_PENDING','EVALUATED') AND (eligibility_result IS NOT NULL AND eligibility_policy_version IS NOT NULL AND eligibility_policy_sha256 IS NOT NULL AND eligibility_input_sha256 IS NOT NULL AND eligibility_receipt_id IS NOT NULL AND eligibility_receipt_version IS NOT NULL AND eligibility_receipt_sha256 IS NOT NULL) AND eligibility_policy_version > 0 AND eligibility_receipt_version = 1 AND ((eligibility_result = 'ELIGIBLE' AND ineligible_reason IS NULL) OR (eligibility_result = 'INELIGIBLE' AND ineligible_reason IS NOT NULL))));

-- P1:264 constraint dayu_platform.quant_experiment_units.ck_unit_eligibility_state_result
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_eligibility_state_result" CHECK ((unit_state <> 'ELIGIBLE' OR (eligibility_result IS NOT NULL AND eligibility_result = 'ELIGIBLE')) AND (unit_state <> 'INELIGIBLE' OR (eligibility_result IS NOT NULL AND eligibility_result = 'INELIGIBLE')));

-- P1:265 constraint dayu_platform.quant_experiment_units.ck_unit_evaluated_at_state
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_evaluated_at_state" CHECK ((unit_state = 'EVALUATED' AND evaluated_at IS NOT NULL) OR (unit_state <> 'EVALUATED' AND evaluated_at IS NULL));

-- P1:266 constraint dayu_platform.quant_experiment_units.ck_unit_materialization_row_version
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_materialization_row_version" CHECK ((unit_state = 'MATERIALIZED' AND row_version = 0) OR (unit_state <> 'MATERIALIZED' AND row_version > 0));

-- P1:267 constraint dayu_platform.quant_experiment_units.ck_unit_transition_source_kind
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_transition_source_kind" CHECK (last_transition_source_kind IN ('INITIAL_MATERIALIZATION','ELIGIBILITY_RESOLUTION','ELIGIBLE_DECISION','INELIGIBLE_DECISION','CHECKPOINT_COMPLETION','OUTCOME_COMPLETION'));

-- P1:268 constraint dayu_platform.quant_experiment_units.ck_unit_state_transition_source
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_state_transition_source" CHECK ((unit_state = 'MATERIALIZED' AND last_transition_source_kind = 'INITIAL_MATERIALIZATION') OR (unit_state IN ('ELIGIBLE','INELIGIBLE') AND last_transition_source_kind = 'ELIGIBILITY_RESOLUTION') OR (unit_state = 'DECIDED' AND eligibility_result IS NOT NULL AND eligibility_result = 'ELIGIBLE' AND last_transition_source_kind = 'ELIGIBLE_DECISION') OR (unit_state = 'DECIDED' AND eligibility_result IS NOT NULL AND eligibility_result = 'INELIGIBLE' AND last_transition_source_kind = 'INELIGIBLE_DECISION') OR (unit_state = 'OUTCOME_PENDING' AND last_transition_source_kind = 'CHECKPOINT_COMPLETION') OR (unit_state = 'EVALUATED' AND last_transition_source_kind = 'OUTCOME_COMPLETION'));

-- P1:269 constraint dayu_platform.quant_experiment_units.ck_unit_ineligible_reason_v1
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "ck_unit_ineligible_reason_v1" CHECK (ineligible_reason IS NULL OR ineligible_reason IN ('INPUT_REQUIRED_VALUE_MISSING','VALUATION_REQUIRED_VALUE_MISSING','MARK_QUOTE_MISSING','MARK_QUOTE_TOO_OLD','REFERENCE_QUOTE_MISSING','REFERENCE_QUOTE_TOO_OLD','EVIDENCE_MINIMUM_NOT_MET','HISTORY_MINIMUM_NOT_MET','ZERO_PRICE_FOR_TARGET'));

-- P1:270 constraint dayu_platform.quant_decision_batches.pk_quant_decision_batches
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "pk_quant_decision_batches" PRIMARY KEY ("tenant_id", "experiment_id", "experiment_version", "decision_batch_id", "decision_batch_version") NOT DEFERRABLE;

-- P1:271 constraint dayu_platform.quant_decision_batches.ck_q13_experiment_config_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:272 constraint dayu_platform.quant_decision_batches.ck_q13_decision_batch_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_decision_batch_sha256" CHECK (decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:273 constraint dayu_platform.quant_decision_batches.ck_q13_unit_manifest_root_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_unit_manifest_root_sha256" CHECK (unit_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:274 constraint dayu_platform.quant_decision_batches.ck_q13_slot_manifest_root_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_slot_manifest_root_sha256" CHECK (slot_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:275 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_treatment_root_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_treatment_root_sha256" CHECK (ineligible_treatment_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:276 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_proposal_line_root_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_proposal_line_root_sha256" CHECK (ineligible_proposal_line_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:277 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_finalization_receipt_sha256
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_finalization_receipt_sha256" CHECK (ineligible_finalization_receipt_sha256 ~ '^[0-9a-f]{64}$');

-- P1:278 constraint dayu_platform.quant_decision_batches.uq_batch_exact
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "uq_batch_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256") NOT DEFERRABLE;

-- P1:279 constraint dayu_platform.quant_decision_batches.uq_ineligible_batch_finalization_receipt
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "uq_ineligible_batch_finalization_receipt" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "ineligible_finalization_receipt_id", "ineligible_finalization_receipt_version", "ineligible_finalization_receipt_sha256", "ineligible_treatment_root_sha256", "ineligible_proposal_line_root_sha256") NOT DEFERRABLE;

-- P1:280 constraint dayu_platform.quant_decision_batches.ck_q13_experiment_version
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_experiment_version" CHECK (experiment_version > 0);

-- P1:281 constraint dayu_platform.quant_decision_batches.ck_q13_decision_batch_version
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_decision_batch_version" CHECK (decision_batch_version > 0);

-- P1:282 constraint dayu_platform.quant_decision_batches.ck_q13_expected_unit_count
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_expected_unit_count" CHECK (expected_unit_count > 0);

-- P1:283 constraint dayu_platform.quant_decision_batches.ck_q13_eligible_unit_count
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_eligible_unit_count" CHECK (eligible_unit_count >= 0);

-- P1:284 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_unit_count
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_unit_count" CHECK (ineligible_unit_count >= 0);

-- P1:285 constraint dayu_platform.quant_decision_batches.ck_q13_expected_slot_count
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_expected_slot_count" CHECK (expected_slot_count >= 0);

-- P1:286 constraint dayu_platform.quant_decision_batches.ck_q13_input_state
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_input_state" CHECK (input_state IN ('MATERIALIZING', 'INPUT_COMPLETE', 'FROZEN'));

-- P1:287 constraint dayu_platform.quant_decision_batches.ck_q13_execution_state
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_execution_state" CHECK (execution_state IN ('OPEN', 'ALL_SLOTS_TERMINAL', 'FAILED_CLOSED'));

-- P1:288 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_finalization_state
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_finalization_state" CHECK (ineligible_finalization_state IN ('DRAFT', 'SEALED'));

-- P1:289 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_expected_treatment_count
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_expected_treatment_count" CHECK (ineligible_expected_treatment_count >= 0);

-- P1:290 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_expected_proposal_line_count
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_expected_proposal_line_count" CHECK (ineligible_expected_proposal_line_count >= 0);

-- P1:291 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_finalization_receipt_version
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_finalization_receipt_version" CHECK (ineligible_finalization_receipt_version = 1);

-- P1:292 constraint dayu_platform.quant_decision_batches.ck_q13_input_row_version
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_input_row_version" CHECK (input_row_version >= 0);

-- P1:293 constraint dayu_platform.quant_decision_batches.ck_q13_execution_row_version
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_execution_row_version" CHECK (execution_row_version >= 0);

-- P1:294 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_finalization_row_version
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_finalization_row_version" CHECK (ineligible_finalization_row_version >= 0);

-- P1:295 constraint dayu_platform.quant_decision_batches.ck_q13_declared_counts
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_declared_counts" CHECK (eligible_unit_count::numeric + ineligible_unit_count::numeric = expected_unit_count::numeric AND expected_slot_count::numeric = 3::numeric * eligible_unit_count::numeric AND ineligible_expected_treatment_count::numeric = 3::numeric * ineligible_unit_count::numeric AND ineligible_expected_proposal_line_count::numeric = 3::numeric * ineligible_unit_count::numeric);

-- P1:296 constraint dayu_platform.quant_decision_batches.ck_q13_input_seal_time
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_input_seal_time" CHECK ((input_state = 'FROZEN') = (sealed_at IS NOT NULL));

-- P1:297 constraint dayu_platform.quant_decision_batches.ck_q13_execution_closed_time
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_execution_closed_time" CHECK ((execution_state = 'OPEN') = (execution_closed_at IS NULL));

-- P1:298 constraint dayu_platform.quant_decision_batches.ck_q13_execution_failure_shape
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_execution_failure_shape" CHECK ((execution_state = 'FAILED_CLOSED') = (execution_failure_code IS NOT NULL));

-- P1:299 constraint dayu_platform.quant_decision_batches.ck_q13_ineligible_finalization_shape
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "ck_q13_ineligible_finalization_shape" CHECK ((ineligible_finalization_state = 'DRAFT' AND ineligible_treatment_root_sha256 IS NULL AND ineligible_proposal_line_root_sha256 IS NULL AND ineligible_finalization_receipt_id IS NULL AND ineligible_finalization_receipt_version IS NULL AND ineligible_finalization_receipt_sha256 IS NULL AND ineligible_finalized_at IS NULL) OR (ineligible_finalization_state = 'SEALED' AND ineligible_treatment_root_sha256 IS NOT NULL AND ineligible_proposal_line_root_sha256 IS NOT NULL AND ineligible_finalization_receipt_id IS NOT NULL AND ineligible_finalization_receipt_version IS NOT NULL AND ineligible_finalization_receipt_sha256 IS NOT NULL AND ineligible_finalized_at IS NOT NULL AND ineligible_finalization_receipt_version = 1));

-- P1:300 constraint dayu_platform.quant_decision_slots.pk_quant_decision_slots
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "pk_quant_decision_slots" PRIMARY KEY ("tenant_id", "decision_slot_id") NOT DEFERRABLE;

-- P1:301 constraint dayu_platform.quant_decision_slots.ck_q14_experiment_config_sha256
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:302 constraint dayu_platform.quant_decision_slots.ck_q14_decision_batch_sha256
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_decision_batch_sha256" CHECK (decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:303 constraint dayu_platform.quant_decision_slots.ck_q14_unit_sha256
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_unit_sha256" CHECK (unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:304 constraint dayu_platform.quant_decision_slots.ck_q14_slot_policy_sha256
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_slot_policy_sha256" CHECK (slot_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:305 constraint dayu_platform.quant_decision_slots.ck_q14_slot_sha256
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_slot_sha256" CHECK (slot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:306 constraint dayu_platform.quant_decision_slots.uq_quant_decision_slots_unit_arm
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "uq_quant_decision_slots_unit_arm" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id", "arm_id", "arm_code") NOT DEFERRABLE;

-- P1:307 constraint dayu_platform.quant_decision_slots.uq_slot_exact
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "uq_slot_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id", "arm_id", "arm_code", "decision_slot_id", "execution_window_id", "slot_sha256") NOT DEFERRABLE;

-- P1:308 constraint dayu_platform.quant_decision_slots.ck_q14_experiment_version
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_experiment_version" CHECK (experiment_version > 0);

-- P1:309 constraint dayu_platform.quant_decision_slots.ck_q14_decision_batch_version
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_decision_batch_version" CHECK (decision_batch_version > 0);

-- P1:310 constraint dayu_platform.quant_decision_slots.ck_q14_unit_version
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_unit_version" CHECK (unit_version > 0);

-- P1:311 constraint dayu_platform.quant_decision_slots.ck_q14_arm_code
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "ck_q14_arm_code" CHECK (arm_code IN ('Q0', 'A1', 'A2'));

-- P1:2058 constraint dayu_platform.quant_evidence_bundles.fk_quant_evidence_bundles_tenant_organizations
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "fk_quant_evidence_bundles_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2062 constraint dayu_platform.quant_policy_snapshots.fk_quant_policy_snapshots_tenant_organizations
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ADD CONSTRAINT "fk_quant_policy_snapshots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2063 constraint dayu_platform.quant_experiments.fk_quant_experiments_tenant_organizations
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "fk_quant_experiments_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2064 constraint dayu_platform.quant_experiments.fk_experiment_policy
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "fk_experiment_policy" FOREIGN KEY ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256") REFERENCES "dayu_platform"."quant_policy_snapshots" ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2065 constraint dayu_platform.quant_experiments.fk_experiment_cost_currency
ALTER TABLE "dayu_platform"."quant_experiments" ADD CONSTRAINT "fk_experiment_cost_currency" FOREIGN KEY ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256", "cost_base_currency") REFERENCES "dayu_platform"."quant_policy_snapshots" ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256", "currency") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2066 constraint dayu_platform.quant_experiment_arms.fk_quant_experiment_arms_tenant_organizations
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "fk_quant_experiment_arms_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2067 constraint dayu_platform.quant_experiment_arms.fk_arm_experiment
ALTER TABLE "dayu_platform"."quant_experiment_arms" ADD CONSTRAINT "fk_arm_experiment" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") REFERENCES "dayu_platform"."quant_experiments" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2068 constraint dayu_platform.quant_experiment_units.fk_quant_experiment_units_tenant_organizations
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_quant_experiment_units_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2069 constraint dayu_platform.quant_experiment_units.fk_quant_experiment_units_security
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_quant_experiment_units_security" FOREIGN KEY ("security_id") REFERENCES "dayu_platform"."securities" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2070 constraint dayu_platform.quant_experiment_units.fk_unit_experiment
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_experiment" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") REFERENCES "dayu_platform"."quant_experiments" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2071 constraint dayu_platform.quant_experiment_units.fk_unit_batch
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_batch" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256") REFERENCES "dayu_platform"."quant_decision_batches" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2072 constraint dayu_platform.quant_experiment_units.fk_unit_input
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_input" FOREIGN KEY ("tenant_id", "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256") REFERENCES "dayu_platform"."quant_input_snapshots" ("tenant_id", "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2073 constraint dayu_platform.quant_experiment_units.fk_unit_valuation
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_valuation" FOREIGN KEY ("tenant_id", "valuation_snapshot_id", "valuation_snapshot_version", "valuation_snapshot_sha256") REFERENCES "dayu_platform"."quant_valuation_snapshots" ("tenant_id", "valuation_snapshot_id", "valuation_snapshot_version", "valuation_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2074 constraint dayu_platform.quant_experiment_units.fk_unit_market_event
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_market_event" FOREIGN KEY ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") REFERENCES "dayu_platform"."quant_market_event_snapshots" ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2075 constraint dayu_platform.quant_experiment_units.fk_unit_evidence
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_evidence" FOREIGN KEY ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256") REFERENCES "dayu_platform"."quant_evidence_bundles" ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2076 constraint dayu_platform.quant_experiment_units.fk_unit_policy
ALTER TABLE "dayu_platform"."quant_experiment_units" ADD CONSTRAINT "fk_unit_policy" FOREIGN KEY ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256") REFERENCES "dayu_platform"."quant_policy_snapshots" ("tenant_id", "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2077 constraint dayu_platform.quant_decision_batches.fk_quant_decision_batches_tenant_organizations
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "fk_quant_decision_batches_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2078 constraint dayu_platform.quant_decision_batches.fk_batch_experiment
ALTER TABLE "dayu_platform"."quant_decision_batches" ADD CONSTRAINT "fk_batch_experiment" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") REFERENCES "dayu_platform"."quant_experiments" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2079 constraint dayu_platform.quant_decision_slots.fk_quant_decision_slots_tenant_organizations
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "fk_quant_decision_slots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2080 constraint dayu_platform.quant_decision_slots.fk_quant_decision_slots_security
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "fk_quant_decision_slots_security" FOREIGN KEY ("security_id") REFERENCES "dayu_platform"."securities" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2081 constraint dayu_platform.quant_decision_slots.fk_slot_unit
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "fk_slot_unit" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id") REFERENCES "dayu_platform"."quant_experiment_units" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "decision_batch_id", "decision_batch_version", "decision_batch_sha256", "unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2082 constraint dayu_platform.quant_decision_slots.fk_slot_arm
ALTER TABLE "dayu_platform"."quant_decision_slots" ADD CONSTRAINT "fk_slot_arm" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") REFERENCES "dayu_platform"."quant_experiment_arms" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2503 explicit_index dayu_platform.ix_quant_evidence_bundles_hash
CREATE INDEX "ix_quant_evidence_bundles_hash" ON "dayu_platform"."quant_evidence_bundles" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "evidence_bundle_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST);

-- P1:2504 table_owner dayu_platform.quant_evidence_bundles
ALTER TABLE "dayu_platform"."quant_evidence_bundles" OWNER TO CURRENT_USER;

-- P1:2505 rls dayu_platform.quant_evidence_bundles
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ENABLE ROW LEVEL SECURITY;

-- P1:2506 force_rls dayu_platform.quant_evidence_bundles
ALTER TABLE "dayu_platform"."quant_evidence_bundles" FORCE ROW LEVEL SECURITY;

-- P1:2507 policy dayu_platform.quant_evidence_bundles.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_evidence_bundles" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2508 base_acl_reset dayu_platform.quant_evidence_bundles:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_evidence_bundles" FROM PUBLIC;

-- P1:2509 base_acl_reset dayu_platform.quant_evidence_bundles:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_evidence_bundles" FROM "dayu_platform_app";

-- P1:2510 base_acl_grant dayu_platform.quant_evidence_bundles:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_evidence_bundles" TO "dayu_platform_app";

-- P1:2511 base_acl_reset dayu_platform.quant_evidence_bundles:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_evidence_bundles" FROM "dayu_platform_audit";

-- P1:2512 base_acl_grant dayu_platform.quant_evidence_bundles:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_evidence_bundles" TO "dayu_platform_audit";

-- P1:2523 explicit_index dayu_platform.ix_quant_policy_snapshots_hash
CREATE INDEX "ix_quant_policy_snapshots_hash" ON "dayu_platform"."quant_policy_snapshots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "policy_snapshot_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST);

-- P1:2524 table_owner dayu_platform.quant_policy_snapshots
ALTER TABLE "dayu_platform"."quant_policy_snapshots" OWNER TO CURRENT_USER;

-- P1:2525 rls dayu_platform.quant_policy_snapshots
ALTER TABLE "dayu_platform"."quant_policy_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2526 force_rls dayu_platform.quant_policy_snapshots
ALTER TABLE "dayu_platform"."quant_policy_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2527 policy dayu_platform.quant_policy_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_policy_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2528 base_acl_reset dayu_platform.quant_policy_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_policy_snapshots" FROM PUBLIC;

-- P1:2529 base_acl_reset dayu_platform.quant_policy_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_policy_snapshots" FROM "dayu_platform_app";

-- P1:2530 base_acl_grant dayu_platform.quant_policy_snapshots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_policy_snapshots" TO "dayu_platform_app";

-- P1:2531 base_acl_reset dayu_platform.quant_policy_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_policy_snapshots" FROM "dayu_platform_audit";

-- P1:2532 base_acl_grant dayu_platform.quant_policy_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_policy_snapshots" TO "dayu_platform_audit";

-- P1:2533 explicit_index dayu_platform.ix_quant_experiments_state
CREATE INDEX "ix_quant_experiments_state" ON "dayu_platform"."quant_experiments" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "state" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "created_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST) WHERE TRUE;

-- P1:2534 table_owner dayu_platform.quant_experiments
ALTER TABLE "dayu_platform"."quant_experiments" OWNER TO CURRENT_USER;

-- P1:2535 rls dayu_platform.quant_experiments
ALTER TABLE "dayu_platform"."quant_experiments" ENABLE ROW LEVEL SECURITY;

-- P1:2536 force_rls dayu_platform.quant_experiments
ALTER TABLE "dayu_platform"."quant_experiments" FORCE ROW LEVEL SECURITY;

-- P1:2537 policy dayu_platform.quant_experiments.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_experiments" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2538 base_acl_reset dayu_platform.quant_experiments:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiments" FROM PUBLIC;

-- P1:2539 base_acl_reset dayu_platform.quant_experiments:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiments" FROM "dayu_platform_app";

-- P1:2540 base_acl_grant dayu_platform.quant_experiments:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_app";

-- P1:2541 base_acl_reset dayu_platform.quant_experiments:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiments" FROM "dayu_platform_audit";

-- P1:2542 base_acl_grant dayu_platform.quant_experiments:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_experiments" TO "dayu_platform_audit";

-- P1:2543 explicit_index dayu_platform.ix_quant_experiment_arms_code
CREATE INDEX "ix_quant_experiment_arms_code" ON "dayu_platform"."quant_experiment_arms" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "arm_code" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST);

-- P1:2544 table_owner dayu_platform.quant_experiment_arms
ALTER TABLE "dayu_platform"."quant_experiment_arms" OWNER TO CURRENT_USER;

-- P1:2545 rls dayu_platform.quant_experiment_arms
ALTER TABLE "dayu_platform"."quant_experiment_arms" ENABLE ROW LEVEL SECURITY;

-- P1:2546 force_rls dayu_platform.quant_experiment_arms
ALTER TABLE "dayu_platform"."quant_experiment_arms" FORCE ROW LEVEL SECURITY;

-- P1:2547 policy dayu_platform.quant_experiment_arms.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_experiment_arms" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2548 base_acl_reset dayu_platform.quant_experiment_arms:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiment_arms" FROM PUBLIC;

-- P1:2549 base_acl_reset dayu_platform.quant_experiment_arms:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiment_arms" FROM "dayu_platform_app";

-- P1:2550 base_acl_grant dayu_platform.quant_experiment_arms:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_experiment_arms" TO "dayu_platform_app";

-- P1:2551 base_acl_reset dayu_platform.quant_experiment_arms:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiment_arms" FROM "dayu_platform_audit";

-- P1:2552 base_acl_grant dayu_platform.quant_experiment_arms:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_experiment_arms" TO "dayu_platform_audit";

-- P1:2553 explicit_index dayu_platform.ix_quant_experiment_units_state_ordinal
CREATE INDEX "ix_quant_experiment_units_state_ordinal" ON "dayu_platform"."quant_experiment_units" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "decision_batch_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "decision_batch_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "unit_state" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "unit_ordinal" "pg_catalog"."int4_ops" ASC NULLS LAST);

-- P1:2554 table_owner dayu_platform.quant_experiment_units
ALTER TABLE "dayu_platform"."quant_experiment_units" OWNER TO CURRENT_USER;

-- P1:2555 rls dayu_platform.quant_experiment_units
ALTER TABLE "dayu_platform"."quant_experiment_units" ENABLE ROW LEVEL SECURITY;

-- P1:2556 force_rls dayu_platform.quant_experiment_units
ALTER TABLE "dayu_platform"."quant_experiment_units" FORCE ROW LEVEL SECURITY;

-- P1:2557 policy dayu_platform.quant_experiment_units.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_experiment_units" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2558 base_acl_reset dayu_platform.quant_experiment_units:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiment_units" FROM PUBLIC;

-- P1:2559 base_acl_reset dayu_platform.quant_experiment_units:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiment_units" FROM "dayu_platform_app";

-- P1:2560 base_acl_grant dayu_platform.quant_experiment_units:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_experiment_units" TO "dayu_platform_app";

-- P1:2561 base_acl_reset dayu_platform.quant_experiment_units:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_experiment_units" FROM "dayu_platform_audit";

-- P1:2562 base_acl_grant dayu_platform.quant_experiment_units:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_experiment_units" TO "dayu_platform_audit";

-- P1:2563 explicit_index dayu_platform.ix_quant_decision_batches_states
CREATE INDEX "ix_quant_decision_batches_states" ON "dayu_platform"."quant_decision_batches" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "input_state" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "execution_state" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "batch_cutoff_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST);

-- P1:2564 table_owner dayu_platform.quant_decision_batches
ALTER TABLE "dayu_platform"."quant_decision_batches" OWNER TO CURRENT_USER;

-- P1:2565 rls dayu_platform.quant_decision_batches
ALTER TABLE "dayu_platform"."quant_decision_batches" ENABLE ROW LEVEL SECURITY;

-- P1:2566 force_rls dayu_platform.quant_decision_batches
ALTER TABLE "dayu_platform"."quant_decision_batches" FORCE ROW LEVEL SECURITY;

-- P1:2567 policy dayu_platform.quant_decision_batches.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_decision_batches" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2568 base_acl_reset dayu_platform.quant_decision_batches:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_decision_batches" FROM PUBLIC;

-- P1:2569 base_acl_reset dayu_platform.quant_decision_batches:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_decision_batches" FROM "dayu_platform_app";

-- P1:2570 base_acl_grant dayu_platform.quant_decision_batches:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_decision_batches" TO "dayu_platform_app";

-- P1:2571 base_acl_reset dayu_platform.quant_decision_batches:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_decision_batches" FROM "dayu_platform_audit";

-- P1:2572 base_acl_grant dayu_platform.quant_decision_batches:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_decision_batches" TO "dayu_platform_audit";

-- P1:2573 explicit_index dayu_platform.ix_quant_decision_slots_security_arm
CREATE INDEX "ix_quant_decision_slots_security_arm" ON "dayu_platform"."quant_decision_slots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "decision_batch_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "decision_batch_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "security_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "arm_code" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST);

-- P1:2574 table_owner dayu_platform.quant_decision_slots
ALTER TABLE "dayu_platform"."quant_decision_slots" OWNER TO CURRENT_USER;

-- P1:2575 rls dayu_platform.quant_decision_slots
ALTER TABLE "dayu_platform"."quant_decision_slots" ENABLE ROW LEVEL SECURITY;

-- P1:2576 force_rls dayu_platform.quant_decision_slots
ALTER TABLE "dayu_platform"."quant_decision_slots" FORCE ROW LEVEL SECURITY;

-- P1:2577 policy dayu_platform.quant_decision_slots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_decision_slots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2578 base_acl_reset dayu_platform.quant_decision_slots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_decision_slots" FROM PUBLIC;

-- P1:2579 base_acl_reset dayu_platform.quant_decision_slots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_decision_slots" FROM "dayu_platform_app";

-- P1:2580 base_acl_grant dayu_platform.quant_decision_slots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_decision_slots" TO "dayu_platform_app";

-- P1:2581 base_acl_reset dayu_platform.quant_decision_slots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_decision_slots" FROM "dayu_platform_audit";

-- P1:2582 base_acl_grant dayu_platform.quant_decision_slots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_decision_slots" TO "dayu_platform_audit";
