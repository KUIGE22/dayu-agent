-- P1:1 role dayu_platform_function_owner
CREATE ROLE dayu_platform_function_owner NOLOGIN NOINHERIT NOBYPASSRLS;

-- P1:55 table dayu_platform.common_outcome_snapshots
CREATE TABLE "dayu_platform"."common_outcome_snapshots" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "as_of_at" timestamptz NOT NULL,
  "cutoff_at" timestamptz NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "calendar_snapshot_sha256" char(64) NOT NULL,
  "market_snapshot_sha256" char(64) NOT NULL,
  "corporate_action_snapshot_sha256" char(64) NOT NULL,
  "fx_snapshot_sha256" char(64) NOT NULL,
  "valuation_method" varchar(48) NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "cost_set_state" varchar(8) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "policy_snapshot_id" uuid NOT NULL,
  "policy_snapshot_version" bigint NOT NULL,
  "policy_snapshot_sha256" char(64) NOT NULL,
  "threshold_policy_version" bigint NOT NULL,
  "threshold_policy_sha256" char(64) NOT NULL,
  "return_method_version" bigint NOT NULL,
  "return_window_seconds" bigint NOT NULL,
  "return_anchor_kind" varchar(24) NOT NULL,
  "return_anchor_timezone" varchar(64) NOT NULL,
  "return_observation_start_at" timestamptz NOT NULL,
  "return_observation_end_at" timestamptz NOT NULL,
  "return_anchor_identity_sha256" char(64) NOT NULL,
  "brief_policy_version" bigint NOT NULL,
  "brief_policy_sha256" char(64) NOT NULL,
  "billing_limitation_mode" varchar(40) NOT NULL,
  "evaluation_policy_sha256" char(64) NOT NULL,
  "snapshot_state" varchar(12) NOT NULL,
  "expected_arm_cut_count" integer NOT NULL,
  "ledger_cut_manifest_root_sha256" char(64) NOT NULL,
  "materialized_unit_count" integer NOT NULL,
  "materialized_unit_manifest_root_sha256" char(64) NOT NULL,
  "expected_portfolio_snapshot_count" integer NOT NULL,
  "portfolio_snapshot_manifest_root_sha256" char(64) NULL,
  "expected_portfolio_outcome_count" integer NOT NULL,
  "portfolio_outcome_manifest_root_sha256" char(64) NULL,
  "expected_unit_outcome_count" integer NOT NULL,
  "unit_outcome_manifest_root_sha256" char(64) NULL,
  "expected_forward_snapshot_count" integer NOT NULL,
  "forward_snapshot_manifest_root_sha256" char(64) NULL,
  "expected_label_count" integer NOT NULL,
  "label_manifest_root_sha256" char(64) NULL,
  "expected_pair_comparison_count" integer NOT NULL,
  "pair_comparison_manifest_root_sha256" char(64) NULL,
  "expected_calibration_metric_count" integer NOT NULL,
  "calibration_metric_manifest_root_sha256" char(64) NULL,
  "row_version" bigint NOT NULL,
  "snapshot_bytes" bytea NOT NULL,
  "created_at" timestamptz NOT NULL,
  "cut_sealed_at" timestamptz NULL,
  "sealed_at" timestamptz NULL
);

-- P1:56 table dayu_platform.shadow_portfolio_snapshots
CREATE TABLE "dayu_platform"."shadow_portfolio_snapshots" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "portfolio_id" uuid NOT NULL,
  "portfolio_version" bigint NOT NULL,
  "portfolio_sha256" char(64) NOT NULL,
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "ledger_cut_sha256" char(64) NOT NULL,
  "economic_commit_ordinal" bigint NOT NULL,
  "economic_manifest_root_sha256" char(64) NOT NULL,
  "economic_commit_sha256" char(64) NOT NULL,
  "cash_minor" numeric(38,0) NOT NULL,
  "market_value_minor" numeric(38,0) NOT NULL,
  "reserved_minor" numeric(38,0) NOT NULL,
  "lots_sha256" char(64) NOT NULL,
  "algorithm_version" bigint NOT NULL,
  "input_manifest_sha256" char(64) NOT NULL,
  "portfolio_snapshot_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:57 table dayu_platform.portfolio_outcomes
CREATE TABLE "dayu_platform"."portfolio_outcomes" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "portfolio_id" uuid NOT NULL,
  "portfolio_version" bigint NOT NULL,
  "portfolio_sha256" char(64) NOT NULL,
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "portfolio_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "cost_set_state" varchar(8) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "source_cost_set_expected_invocation_count" integer NOT NULL,
  "source_cost_set_invocation_population_manifest_root_sha256" char(64) NOT NULL,
  "algorithm_version" bigint NOT NULL,
  "input_manifest_sha256" char(64) NOT NULL,
  "return_ppm" integer NOT NULL,
  "drawdown_ppm" integer NOT NULL,
  "turnover_ppm" integer NOT NULL,
  "exposure_ppm" integer NOT NULL,
  "fee_minor" numeric(38,0) NOT NULL,
  "model_cost_minor" numeric(38,0) NOT NULL,
  "arm_cost_allocation_state" varchar(40) NOT NULL,
  "arm_cost_entry_count" integer NOT NULL,
  "arm_cost_entry_manifest_root_sha256" char(64) NOT NULL,
  "effective_cost_basis" varchar(16) NULL,
  "billing_status" varchar(16) NULL,
  "outcome_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:58 table dayu_platform.unit_outcomes
CREATE TABLE "dayu_platform"."unit_outcomes" (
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
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "eligibility_result" varchar(12) NOT NULL,
  "ineligible_reason" varchar(48) NULL,
  "eligibility_policy_version" bigint NOT NULL,
  "eligibility_policy_sha256" char(64) NOT NULL,
  "eligibility_input_sha256" char(64) NOT NULL,
  "eligibility_receipt_id" uuid NOT NULL,
  "eligibility_receipt_version" bigint NOT NULL,
  "eligibility_receipt_sha256" char(64) NOT NULL,
  "eligible_source_portfolio_id" uuid NULL,
  "eligible_source_portfolio_version" bigint NULL,
  "eligible_source_portfolio_sha256" char(64) NULL,
  "eligible_execution_window_id" uuid NULL,
  "eligible_checkpoint_id" uuid NULL,
  "eligible_checkpoint_version" bigint NULL,
  "eligible_observed_checkpoint_sha256" char(64) NULL,
  "eligible_observed_checkpoint_state" varchar(40) NULL,
  "eligible_observed_failure_code" varchar(64) NULL,
  "eligible_observation_receipt_id" uuid NULL,
  "eligible_observation_receipt_version" bigint NULL,
  "eligible_observation_receipt_sha256" char(64) NULL,
  "ineligible_source_portfolio_id" uuid NULL,
  "ineligible_source_portfolio_version" bigint NULL,
  "ineligible_source_portfolio_sha256" char(64) NULL,
  "ineligible_checkpoint_id" uuid NULL,
  "ineligible_checkpoint_version" bigint NULL,
  "ineligible_checkpoint_sha256" char(64) NULL,
  "ineligible_finalization_receipt_id" uuid NULL,
  "ineligible_finalization_receipt_version" bigint NULL,
  "ineligible_finalization_receipt_sha256" char(64) NULL,
  "ineligible_treatment_root_sha256" char(64) NULL,
  "ineligible_proposal_line_root_sha256" char(64) NULL,
  "algorithm_version" bigint NOT NULL,
  "input_manifest_sha256" char(64) NOT NULL,
  "itt_state" varchar(32) NOT NULL,
  "realized_metric_ppm" integer NULL,
  "missing_reason" varchar(48) NULL,
  "outcome_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:59 table dayu_platform.assessment_correctness_labels
CREATE TABLE "dayu_platform"."assessment_correctness_labels" (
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
  "evidence_bundle_id" uuid NOT NULL,
  "evidence_bundle_version" bigint NOT NULL,
  "evidence_bundle_sha256" char(64) NOT NULL,
  "invocation_id" uuid NOT NULL,
  "invocation_version" bigint NOT NULL,
  "intent_sha256" char(64) NOT NULL,
  "assessment_execution_evidence_id" uuid NOT NULL,
  "evidence_version" bigint NOT NULL,
  "evidence_sha256" char(64) NOT NULL,
  "assessment_id" uuid NOT NULL,
  "assessment_version" bigint NOT NULL,
  "assessment_sha256" char(64) NOT NULL,
  "source_evidence_state" varchar(24) NOT NULL,
  "source_consumption_disposition" varchar(32) NOT NULL,
  "source_assessment_state" varchar(8) NOT NULL,
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "policy_snapshot_id" uuid NOT NULL,
  "policy_snapshot_version" bigint NOT NULL,
  "policy_snapshot_sha256" char(64) NOT NULL,
  "return_window_seconds" bigint NOT NULL,
  "return_anchor_kind" varchar(24) NOT NULL,
  "return_anchor_timezone" varchar(64) NOT NULL,
  "return_anchor_identity_sha256" char(64) NOT NULL,
  "brief_policy_version" bigint NOT NULL,
  "brief_policy_sha256" char(64) NOT NULL,
  "billing_limitation_mode" varchar(40) NOT NULL,
  "evaluation_policy_sha256" char(64) NOT NULL,
  "forward_snapshot_id" uuid NOT NULL,
  "forward_snapshot_version" bigint NOT NULL,
  "forward_snapshot_sha256" char(64) NOT NULL,
  "forward_observation_start_at" timestamptz NOT NULL,
  "forward_observation_end_at" timestamptz NOT NULL,
  "forward_return_method_version" bigint NOT NULL,
  "label_id" uuid NOT NULL,
  "label_version" bigint NOT NULL,
  "threshold_policy_version" bigint NOT NULL,
  "threshold_policy_sha256" char(64) NOT NULL,
  "algorithm_version" bigint NOT NULL,
  "input_manifest_sha256" char(64) NOT NULL,
  "assessment_decision" varchar(8) NOT NULL,
  "confidence_ppm" integer NOT NULL,
  "security_return_ppm" integer NULL,
  "benchmark_return_ppm" integer NULL,
  "excess_return_ppm" integer NULL,
  "label" varchar(24) NOT NULL,
  "missing_reason" varchar(48) NULL,
  "label_identity_sha256" char(64) NOT NULL,
  "label_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:60 table dayu_platform.pair_deltas
CREATE TABLE "dayu_platform"."pair_deltas" (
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
  "left_arm_id" uuid NOT NULL,
  "left_arm_code" varchar(2) NOT NULL,
  "left_outcome_sha256" char(64) NOT NULL,
  "left_itt_state" varchar(32) NOT NULL,
  "right_arm_id" uuid NOT NULL,
  "right_arm_code" varchar(2) NOT NULL,
  "right_outcome_sha256" char(64) NOT NULL,
  "right_itt_state" varchar(32) NOT NULL,
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "algorithm_version" bigint NOT NULL,
  "input_manifest_sha256" char(64) NOT NULL,
  "metric_code" varchar(48) NOT NULL,
  "comparison_state" varchar(16) NOT NULL,
  "missing_reason" varchar(48) NULL,
  "delta_value" numeric(38,12) NULL,
  "comparison_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:61 table dayu_platform.assessment_calibration_metrics
CREATE TABLE "dayu_platform"."assessment_calibration_metrics" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "outcome_snapshot_id" uuid NOT NULL,
  "outcome_snapshot_version" bigint NOT NULL,
  "outcome_snapshot_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "policy_snapshot_id" uuid NOT NULL,
  "policy_snapshot_version" bigint NOT NULL,
  "policy_snapshot_sha256" char(64) NOT NULL,
  "threshold_policy_version" bigint NOT NULL,
  "threshold_policy_sha256" char(64) NOT NULL,
  "return_method_version" bigint NOT NULL,
  "return_window_seconds" bigint NOT NULL,
  "return_anchor_kind" varchar(24) NOT NULL,
  "return_anchor_timezone" varchar(64) NOT NULL,
  "return_observation_start_at" timestamptz NOT NULL,
  "return_observation_end_at" timestamptz NOT NULL,
  "return_anchor_identity_sha256" char(64) NOT NULL,
  "brief_policy_version" bigint NOT NULL,
  "brief_policy_sha256" char(64) NOT NULL,
  "billing_limitation_mode" varchar(40) NOT NULL,
  "evaluation_policy_sha256" char(64) NOT NULL,
  "algorithm_version" bigint NOT NULL,
  "input_manifest_sha256" char(64) NOT NULL,
  "metric_code" varchar(48) NOT NULL,
  "decision_bucket" varchar(8) NOT NULL,
  "confidence_lower_ppm" integer NOT NULL,
  "confidence_upper_ppm" integer NOT NULL,
  "bucket_key_sha256" char(64) NOT NULL,
  "denominator_count" bigint NOT NULL,
  "numerator_count" bigint NULL,
  "weighted_error_sum_ppm" numeric(38,0) NULL,
  "metric_value_ppm" integer NULL,
  "metric_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:2976 table_owner dayu_platform.common_outcome_snapshots
ALTER TABLE "dayu_platform"."common_outcome_snapshots" OWNER TO CURRENT_USER;

-- P1:2977 rls dayu_platform.common_outcome_snapshots
ALTER TABLE "dayu_platform"."common_outcome_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2978 force_rls dayu_platform.common_outcome_snapshots
ALTER TABLE "dayu_platform"."common_outcome_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2979 policy dayu_platform.common_outcome_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."common_outcome_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2980 base_acl_reset dayu_platform.common_outcome_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."common_outcome_snapshots" FROM PUBLIC;

-- P1:2981 base_acl_reset dayu_platform.common_outcome_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."common_outcome_snapshots" FROM "dayu_platform_app";

-- P1:2982 base_acl_reset dayu_platform.common_outcome_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."common_outcome_snapshots" FROM "dayu_platform_audit";

-- P1:2983 base_acl_grant dayu_platform.common_outcome_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."common_outcome_snapshots" TO "dayu_platform_audit";

-- P1:2985 table_owner dayu_platform.shadow_portfolio_snapshots
ALTER TABLE "dayu_platform"."shadow_portfolio_snapshots" OWNER TO CURRENT_USER;

-- P1:2986 rls dayu_platform.shadow_portfolio_snapshots
ALTER TABLE "dayu_platform"."shadow_portfolio_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2987 force_rls dayu_platform.shadow_portfolio_snapshots
ALTER TABLE "dayu_platform"."shadow_portfolio_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2988 policy dayu_platform.shadow_portfolio_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."shadow_portfolio_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2989 base_acl_reset dayu_platform.shadow_portfolio_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_portfolio_snapshots" FROM PUBLIC;

-- P1:2990 base_acl_reset dayu_platform.shadow_portfolio_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_portfolio_snapshots" FROM "dayu_platform_app";

-- P1:2991 base_acl_reset dayu_platform.shadow_portfolio_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_portfolio_snapshots" FROM "dayu_platform_audit";

-- P1:2992 base_acl_grant dayu_platform.shadow_portfolio_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."shadow_portfolio_snapshots" TO "dayu_platform_audit";

-- P1:2994 table_owner dayu_platform.portfolio_outcomes
ALTER TABLE "dayu_platform"."portfolio_outcomes" OWNER TO CURRENT_USER;

-- P1:2995 rls dayu_platform.portfolio_outcomes
ALTER TABLE "dayu_platform"."portfolio_outcomes" ENABLE ROW LEVEL SECURITY;

-- P1:2996 force_rls dayu_platform.portfolio_outcomes
ALTER TABLE "dayu_platform"."portfolio_outcomes" FORCE ROW LEVEL SECURITY;

-- P1:2997 policy dayu_platform.portfolio_outcomes.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."portfolio_outcomes" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2998 base_acl_reset dayu_platform.portfolio_outcomes:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."portfolio_outcomes" FROM PUBLIC;

-- P1:2999 base_acl_reset dayu_platform.portfolio_outcomes:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."portfolio_outcomes" FROM "dayu_platform_app";

-- P1:3000 base_acl_reset dayu_platform.portfolio_outcomes:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."portfolio_outcomes" FROM "dayu_platform_audit";

-- P1:3001 base_acl_grant dayu_platform.portfolio_outcomes:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."portfolio_outcomes" TO "dayu_platform_audit";

-- P1:3003 table_owner dayu_platform.unit_outcomes
ALTER TABLE "dayu_platform"."unit_outcomes" OWNER TO CURRENT_USER;

-- P1:3004 rls dayu_platform.unit_outcomes
ALTER TABLE "dayu_platform"."unit_outcomes" ENABLE ROW LEVEL SECURITY;

-- P1:3005 force_rls dayu_platform.unit_outcomes
ALTER TABLE "dayu_platform"."unit_outcomes" FORCE ROW LEVEL SECURITY;

-- P1:3006 policy dayu_platform.unit_outcomes.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."unit_outcomes" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3007 base_acl_reset dayu_platform.unit_outcomes:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."unit_outcomes" FROM PUBLIC;

-- P1:3008 base_acl_reset dayu_platform.unit_outcomes:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."unit_outcomes" FROM "dayu_platform_app";

-- P1:3009 base_acl_reset dayu_platform.unit_outcomes:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."unit_outcomes" FROM "dayu_platform_audit";

-- P1:3010 base_acl_grant dayu_platform.unit_outcomes:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."unit_outcomes" TO "dayu_platform_audit";

-- P1:3012 table_owner dayu_platform.assessment_correctness_labels
ALTER TABLE "dayu_platform"."assessment_correctness_labels" OWNER TO CURRENT_USER;

-- P1:3013 rls dayu_platform.assessment_correctness_labels
ALTER TABLE "dayu_platform"."assessment_correctness_labels" ENABLE ROW LEVEL SECURITY;

-- P1:3014 force_rls dayu_platform.assessment_correctness_labels
ALTER TABLE "dayu_platform"."assessment_correctness_labels" FORCE ROW LEVEL SECURITY;

-- P1:3015 policy dayu_platform.assessment_correctness_labels.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."assessment_correctness_labels" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3016 base_acl_reset dayu_platform.assessment_correctness_labels:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."assessment_correctness_labels" FROM PUBLIC;

-- P1:3017 base_acl_reset dayu_platform.assessment_correctness_labels:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."assessment_correctness_labels" FROM "dayu_platform_app";

-- P1:3018 base_acl_reset dayu_platform.assessment_correctness_labels:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."assessment_correctness_labels" FROM "dayu_platform_audit";

-- P1:3019 base_acl_grant dayu_platform.assessment_correctness_labels:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."assessment_correctness_labels" TO "dayu_platform_audit";

-- P1:3021 table_owner dayu_platform.pair_deltas
ALTER TABLE "dayu_platform"."pair_deltas" OWNER TO CURRENT_USER;

-- P1:3022 rls dayu_platform.pair_deltas
ALTER TABLE "dayu_platform"."pair_deltas" ENABLE ROW LEVEL SECURITY;

-- P1:3023 force_rls dayu_platform.pair_deltas
ALTER TABLE "dayu_platform"."pair_deltas" FORCE ROW LEVEL SECURITY;

-- P1:3024 policy dayu_platform.pair_deltas.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."pair_deltas" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3025 base_acl_reset dayu_platform.pair_deltas:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."pair_deltas" FROM PUBLIC;

-- P1:3026 base_acl_reset dayu_platform.pair_deltas:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."pair_deltas" FROM "dayu_platform_app";

-- P1:3027 base_acl_reset dayu_platform.pair_deltas:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."pair_deltas" FROM "dayu_platform_audit";

-- P1:3028 base_acl_grant dayu_platform.pair_deltas:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."pair_deltas" TO "dayu_platform_audit";

-- P1:3030 table_owner dayu_platform.assessment_calibration_metrics
ALTER TABLE "dayu_platform"."assessment_calibration_metrics" OWNER TO CURRENT_USER;

-- P1:3031 rls dayu_platform.assessment_calibration_metrics
ALTER TABLE "dayu_platform"."assessment_calibration_metrics" ENABLE ROW LEVEL SECURITY;

-- P1:3032 force_rls dayu_platform.assessment_calibration_metrics
ALTER TABLE "dayu_platform"."assessment_calibration_metrics" FORCE ROW LEVEL SECURITY;

-- P1:3033 policy dayu_platform.assessment_calibration_metrics.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."assessment_calibration_metrics" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3034 base_acl_reset dayu_platform.assessment_calibration_metrics:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."assessment_calibration_metrics" FROM PUBLIC;

-- P1:3035 base_acl_reset dayu_platform.assessment_calibration_metrics:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."assessment_calibration_metrics" FROM "dayu_platform_app";

-- P1:3036 base_acl_reset dayu_platform.assessment_calibration_metrics:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."assessment_calibration_metrics" FROM "dayu_platform_audit";

-- P1:3037 base_acl_grant dayu_platform.assessment_calibration_metrics:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."assessment_calibration_metrics" TO "dayu_platform_audit";
