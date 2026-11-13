-- P1:1 role dayu_platform_function_owner
CREATE ROLE dayu_platform_function_owner NOLOGIN NOINHERIT NOBYPASSRLS;

-- P1:72 table dayu_platform.model_cost_sets
CREATE TABLE "dayu_platform"."model_cost_sets" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "cost_knowledge_cut_id" uuid NOT NULL,
  "cost_knowledge_cut_version" bigint NOT NULL,
  "cost_knowledge_commit_ordinal" bigint NOT NULL,
  "cost_knowledge_manifest_root_sha256" char(64) NOT NULL,
  "cost_knowledge_commit_sha256" char(64) NOT NULL,
  "cost_knowledge_cut_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "idempotency_request_id" uuid NOT NULL,
  "request_identity_sha256" char(64) NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_base_currency" char(3) NOT NULL,
  "cost_allocation_policy_version" bigint NOT NULL,
  "cost_allocation_policy_sha256" char(64) NOT NULL,
  "cost_recipient_manifest_sha256" char(64) NOT NULL,
  "shared_pool_recipient_id" uuid NOT NULL,
  "shared_pool_recipient_sha256" char(64) NOT NULL,
  "expected_invocation_count" integer NOT NULL,
  "invocation_population_manifest_root_sha256" char(64) NOT NULL,
  "expected_entry_count" integer NOT NULL,
  "total_effective_cost_minor" numeric(38,0) NOT NULL,
  "entry_manifest_root_sha256" char(64) NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:73 table dayu_platform.model_cost_set_entries
CREATE TABLE "dayu_platform"."model_cost_set_entries" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "horizon_id" varchar(48) NOT NULL,
  "evaluation_version" bigint NOT NULL,
  "cost_cutoff_at" timestamptz NOT NULL,
  "cost_set_id" uuid NOT NULL,
  "cost_set_version" bigint NOT NULL,
  "cost_set_sha256" char(64) NOT NULL,
  "cost_set_state" varchar(8) NOT NULL,
  "cost_knowledge_cut_id" uuid NOT NULL,
  "cost_knowledge_cut_version" bigint NOT NULL,
  "cost_knowledge_cut_sha256" char(64) NOT NULL,
  "cut_cost_knowledge_commit_ordinal" bigint NOT NULL,
  "cut_cost_knowledge_manifest_root_sha256" char(64) NOT NULL,
  "cut_cost_knowledge_commit_sha256" char(64) NOT NULL,
  "cost_allocation_policy_version" bigint NOT NULL,
  "cost_allocation_policy_sha256" char(64) NOT NULL,
  "cost_recipient_manifest_sha256" char(64) NOT NULL,
  "shared_pool_recipient_id" uuid NOT NULL,
  "shared_pool_recipient_sha256" char(64) NOT NULL,
  "invocation_id" uuid NOT NULL,
  "invocation_version" bigint NOT NULL,
  "intent_sha256" char(64) NOT NULL,
  "cost_resolution_id" uuid NOT NULL,
  "cost_resolution_version" bigint NOT NULL,
  "cost_resolution_sha256" char(64) NOT NULL,
  "cost_knowledge_commit_ordinal" bigint NOT NULL,
  "cost_knowledge_manifest_root_sha256" char(64) NOT NULL,
  "cost_knowledge_commit_sha256" char(64) NOT NULL,
  "cost_base_currency" char(3) NOT NULL,
  "allocation_set_id" uuid NOT NULL,
  "allocation_set_version" bigint NOT NULL,
  "allocation_sha256" char(64) NOT NULL,
  "recipient_kind" varchar(16) NOT NULL,
  "arm_recipient_arm_id" uuid NULL,
  "arm_recipient_arm_code" varchar(2) NULL,
  "arm_recipient_id" uuid NULL,
  "arm_recipient_sha256" char(64) NULL,
  "arm_weight_ppm" integer NULL,
  "arm_allocated_minor" numeric(38,0) NULL,
  "shared_recipient_id" uuid NULL,
  "shared_recipient_sha256" char(64) NULL,
  "shared_weight_ppm" integer NULL,
  "shared_allocated_minor" numeric(38,0) NULL,
  "effective_minor" numeric(38,0) NOT NULL,
  "effective_cost_basis" varchar(16) NOT NULL,
  "billing_status" varchar(16) NOT NULL,
  "resolution_delta_minor" numeric(38,0) NOT NULL,
  "entry_ordinal" integer NOT NULL,
  "entry_sha256" char(64) NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:1627 constraint dayu_platform.model_cost_sets.pk_model_cost_sets
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "pk_model_cost_sets" PRIMARY KEY ("tenant_id", "cost_set_id", "cost_set_version") NOT DEFERRABLE;

-- P1:1628 constraint dayu_platform.model_cost_sets.ck_q70_total_effective_cost_minor_finite
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_total_effective_cost_minor_finite" CHECK (total_effective_cost_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:1629 constraint dayu_platform.model_cost_sets.ck_q70_experiment_config_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1630 constraint dayu_platform.model_cost_sets.ck_q70_cost_set_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_cost_set_sha256" CHECK (cost_set_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1631 constraint dayu_platform.model_cost_sets.ck_q70_cost_knowledge_manifest_root_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_cost_knowledge_manifest_root_sha256" CHECK (cost_knowledge_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1632 constraint dayu_platform.model_cost_sets.ck_q70_cost_knowledge_commit_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_cost_knowledge_commit_sha256" CHECK (cost_knowledge_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1633 constraint dayu_platform.model_cost_sets.ck_q70_cost_knowledge_cut_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_cost_knowledge_cut_sha256" CHECK (cost_knowledge_cut_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1634 constraint dayu_platform.model_cost_sets.ck_q70_request_identity_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_request_identity_sha256" CHECK (request_identity_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1635 constraint dayu_platform.model_cost_sets.ck_q70_cost_allocation_policy_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_cost_allocation_policy_sha256" CHECK (cost_allocation_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1636 constraint dayu_platform.model_cost_sets.ck_q70_cost_recipient_manifest_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_cost_recipient_manifest_sha256" CHECK (cost_recipient_manifest_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1637 constraint dayu_platform.model_cost_sets.ck_q70_shared_pool_recipient_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_shared_pool_recipient_sha256" CHECK (shared_pool_recipient_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1638 constraint dayu_platform.model_cost_sets.ck_q70_invocation_population_manifest_root_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_invocation_population_manifest_root_sha256" CHECK (invocation_population_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1639 constraint dayu_platform.model_cost_sets.ck_q70_entry_manifest_root_sha256
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_entry_manifest_root_sha256" CHECK (entry_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1640 constraint dayu_platform.model_cost_sets.uq_cost_set_request_exact
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_request_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "idempotency_request_id", "request_identity_sha256", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256") NOT DEFERRABLE;

-- P1:1641 constraint dayu_platform.model_cost_sets.uq_cost_set_brief_ref
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_brief_ref" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "state") NOT DEFERRABLE;

-- P1:1642 constraint dayu_platform.model_cost_sets.uq_cost_set_invocation_population
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_invocation_population" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "state", "expected_invocation_count", "invocation_population_manifest_root_sha256") NOT DEFERRABLE;

-- P1:1643 constraint dayu_platform.model_cost_sets.uq_cost_set_knowledge_cut
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_knowledge_cut" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "state", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256") NOT DEFERRABLE;

-- P1:1644 constraint dayu_platform.model_cost_sets.uq_cost_set_policy_boundary_unique
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_policy_boundary_unique" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256", "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256", "cost_base_currency") NOT DEFERRABLE;

-- P1:1645 constraint dayu_platform.model_cost_sets.uq_cost_set_policy_cut
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_policy_cut" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "state", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256", "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256", "cost_base_currency") NOT DEFERRABLE;

-- P1:1646 constraint dayu_platform.model_cost_sets.uq_cost_set_request_knowledge_cut
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_cost_set_request_knowledge_cut" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "idempotency_request_id", "request_identity_sha256", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "state", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256") NOT DEFERRABLE;

-- P1:1647 constraint dayu_platform.model_cost_sets.uq_q70_cost_policy_identity
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "uq_q70_cost_policy_identity" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_base_currency", "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_set_sha256") NOT DEFERRABLE;

-- P1:1648 constraint dayu_platform.model_cost_sets.ck_q70_inline_01
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_01" CHECK (evaluation_version > 0);

-- P1:1649 constraint dayu_platform.model_cost_sets.ck_q70_inline_02
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_02" CHECK (cost_allocation_policy_version > 0);

-- P1:1650 constraint dayu_platform.model_cost_sets.ck_q70_inline_03
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_03" CHECK (cost_knowledge_commit_ordinal >= 0);

-- P1:1651 constraint dayu_platform.model_cost_sets.ck_q70_inline_04
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_04" CHECK (expected_invocation_count >= 0);

-- P1:1652 constraint dayu_platform.model_cost_sets.ck_q70_inline_05
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_05" CHECK (expected_entry_count >= 0);

-- P1:1653 constraint dayu_platform.model_cost_sets.ck_q70_inline_06
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_06" CHECK (row_version >= 0);

-- P1:1654 constraint dayu_platform.model_cost_sets.ck_q70_inline_07
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_07" CHECK (total_effective_cost_minor >= 0);

-- P1:1655 constraint dayu_platform.model_cost_sets.ck_q70_inline_08
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_08" CHECK (cost_knowledge_cut_version = 1);

-- P1:1656 constraint dayu_platform.model_cost_sets.ck_q70_inline_09
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_q70_inline_09" CHECK (state IN ('DRAFT','SEALED'));

-- P1:1657 constraint dayu_platform.model_cost_sets.ck_cost_set_count_currency
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_cost_set_count_currency" CHECK (expected_entry_count >= expected_invocation_count AND cost_base_currency ~ '^[A-Z]{3}$');

-- P1:1658 constraint dayu_platform.model_cost_sets.ck_cost_set_sealed_time
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "ck_cost_set_sealed_time" CHECK ((state = 'DRAFT' AND sealed_at IS NULL) OR (state = 'SEALED' AND sealed_at IS NOT NULL));

-- P1:1659 constraint dayu_platform.model_cost_set_entries.pk_model_cost_set_entries
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "pk_model_cost_set_entries" PRIMARY KEY ("tenant_id", "cost_set_id", "cost_set_version", "entry_ordinal") NOT DEFERRABLE;

-- P1:1660 constraint dayu_platform.model_cost_set_entries.ck_q71_arm_allocated_minor_finite
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_arm_allocated_minor_finite" CHECK (arm_allocated_minor IS NULL OR arm_allocated_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:1661 constraint dayu_platform.model_cost_set_entries.ck_q71_shared_allocated_minor_finite
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_shared_allocated_minor_finite" CHECK (shared_allocated_minor IS NULL OR shared_allocated_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:1662 constraint dayu_platform.model_cost_set_entries.ck_q71_effective_minor_finite
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_effective_minor_finite" CHECK (effective_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:1663 constraint dayu_platform.model_cost_set_entries.ck_q71_resolution_delta_minor_finite
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_resolution_delta_minor_finite" CHECK (resolution_delta_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:1664 constraint dayu_platform.model_cost_set_entries.ck_q71_experiment_config_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1665 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_set_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_set_sha256" CHECK (cost_set_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1666 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_knowledge_cut_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_knowledge_cut_sha256" CHECK (cost_knowledge_cut_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1667 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_allocation_policy_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_allocation_policy_sha256" CHECK (cost_allocation_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1668 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_recipient_manifest_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_recipient_manifest_sha256" CHECK (cost_recipient_manifest_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1669 constraint dayu_platform.model_cost_set_entries.ck_q71_shared_pool_recipient_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_shared_pool_recipient_sha256" CHECK (shared_pool_recipient_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1670 constraint dayu_platform.model_cost_set_entries.ck_q71_intent_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_intent_sha256" CHECK (intent_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1671 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_resolution_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_resolution_sha256" CHECK (cost_resolution_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1672 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_knowledge_manifest_root_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_knowledge_manifest_root_sha256" CHECK (cost_knowledge_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1673 constraint dayu_platform.model_cost_set_entries.ck_q71_cost_knowledge_commit_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cost_knowledge_commit_sha256" CHECK (cost_knowledge_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1674 constraint dayu_platform.model_cost_set_entries.ck_q71_allocation_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_allocation_sha256" CHECK (allocation_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1675 constraint dayu_platform.model_cost_set_entries.ck_q71_arm_recipient_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_arm_recipient_sha256" CHECK (arm_recipient_sha256 IS NULL OR arm_recipient_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1676 constraint dayu_platform.model_cost_set_entries.ck_q71_shared_recipient_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_shared_recipient_sha256" CHECK (shared_recipient_sha256 IS NULL OR shared_recipient_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1677 constraint dayu_platform.model_cost_set_entries.ck_q71_entry_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_entry_sha256" CHECK (entry_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1678 constraint dayu_platform.model_cost_set_entries.uq_q71_cost_set_entry
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "uq_q71_cost_set_entry" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "invocation_id", "invocation_version", "intent_sha256", "cost_resolution_id", "cost_resolution_version", "cost_resolution_sha256", "allocation_set_id", "allocation_set_version", "entry_ordinal", "entry_sha256") NOT DEFERRABLE;

-- P1:1679 constraint dayu_platform.model_cost_set_entries.ck_q71_cut_cost_knowledge_manifest_root_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cut_cost_knowledge_manifest_root_sha256" CHECK (cut_cost_knowledge_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1680 constraint dayu_platform.model_cost_set_entries.ck_q71_cut_cost_knowledge_commit_sha256
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cut_cost_knowledge_commit_sha256" CHECK (cut_cost_knowledge_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1681 constraint dayu_platform.model_cost_set_entries.ck_q71_cut_knowledge_commit_ordinal_nonnegative
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_cut_knowledge_commit_ordinal_nonnegative" CHECK (cut_cost_knowledge_commit_ordinal >= 0);

-- P1:1682 constraint dayu_platform.model_cost_set_entries.ck_cost_entry_resolution_at_or_before_cut
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_cost_entry_resolution_at_or_before_cut" CHECK (cost_knowledge_commit_ordinal > 0 AND cost_knowledge_commit_ordinal <= cut_cost_knowledge_commit_ordinal);

-- P1:1683 constraint dayu_platform.model_cost_set_entries.ck_model_cost_recipient_branch_exact_one
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_model_cost_recipient_branch_exact_one" CHECK ((recipient_kind = 'ARM' AND arm_recipient_arm_id IS NOT NULL AND arm_recipient_arm_code IS NOT NULL AND arm_recipient_id IS NOT NULL AND arm_recipient_sha256 IS NOT NULL AND arm_weight_ppm IS NOT NULL AND arm_allocated_minor IS NOT NULL AND shared_recipient_id IS NULL AND shared_recipient_sha256 IS NULL AND shared_weight_ppm IS NULL AND shared_allocated_minor IS NULL AND arm_recipient_id = arm_recipient_arm_id AND arm_weight_ppm BETWEEN 1 AND 1000000 AND arm_allocated_minor >= 0) OR (recipient_kind = 'SHARED_POOL' AND shared_recipient_id IS NOT NULL AND shared_recipient_sha256 IS NOT NULL AND shared_weight_ppm IS NOT NULL AND shared_allocated_minor IS NOT NULL AND arm_recipient_arm_id IS NULL AND arm_recipient_arm_code IS NULL AND arm_recipient_id IS NULL AND arm_recipient_sha256 IS NULL AND arm_weight_ppm IS NULL AND arm_allocated_minor IS NULL AND shared_weight_ppm BETWEEN 1 AND 1000000 AND shared_allocated_minor >= 0));

-- P1:1684 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_01
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_01" CHECK (evaluation_version > 0);

-- P1:1685 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_02
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_02" CHECK (cost_allocation_policy_version > 0);

-- P1:1686 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_03
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_03" CHECK (cost_knowledge_commit_ordinal > 0);

-- P1:1687 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_04
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_04" CHECK (effective_minor >= 0);

-- P1:1688 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_05
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_05" CHECK (entry_ordinal >= 0);

-- P1:1689 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_06
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_06" CHECK (cost_set_state = 'SEALED');

-- P1:1690 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_07
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_07" CHECK (cost_knowledge_cut_version = 1);

-- P1:1691 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_08
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_08" CHECK (recipient_kind IN ('ARM','SHARED_POOL'));

-- P1:1692 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_09
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_09" CHECK (effective_cost_basis IN ('NO_SEND','ESTIMATE','MAX','ACTUAL'));

-- P1:1693 constraint dayu_platform.model_cost_set_entries.ck_q71_inline_10
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "ck_q71_inline_10" CHECK (billing_status IN ('PENDING','UNAVAILABLE','MATCHED','CONFLICT'));

-- P1:2352 constraint dayu_platform.model_cost_sets.fk_model_cost_sets_tenant_organizations
ALTER TABLE "dayu_platform"."model_cost_sets" ADD CONSTRAINT "fk_model_cost_sets_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2356 constraint dayu_platform.model_cost_set_entries.fk_model_cost_set_entries_tenant_organizations
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "fk_model_cost_set_entries_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2357 constraint dayu_platform.model_cost_set_entries.fk_cost_set_entry_policy_cut
ALTER TABLE "dayu_platform"."model_cost_set_entries" ADD CONSTRAINT "fk_cost_set_entry_policy_cut" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "cost_set_state", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cut_cost_knowledge_commit_ordinal", "cut_cost_knowledge_manifest_root_sha256", "cut_cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256", "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256", "cost_base_currency") REFERENCES "dayu_platform"."model_cost_sets" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "state", "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256", "cost_knowledge_cut_sha256", "cost_allocation_policy_version", "cost_allocation_policy_sha256", "cost_recipient_manifest_sha256", "shared_pool_recipient_id", "shared_pool_recipient_sha256", "cost_base_currency") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED;

-- P1:3142 explicit_index dayu_platform.ix_q70_evaluation_request
CREATE INDEX "ix_q70_evaluation_request" ON "dayu_platform"."model_cost_sets" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "horizon_id" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "evaluation_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "idempotency_request_id" "pg_catalog"."uuid_ops" ASC NULLS LAST);

-- P1:3143 explicit_index dayu_platform.ix_q70_experiment_cutoff
CREATE INDEX "ix_q70_experiment_cutoff" ON "dayu_platform"."model_cost_sets" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "cost_cutoff_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST);

-- P1:3144 table_owner dayu_platform.model_cost_sets
ALTER TABLE "dayu_platform"."model_cost_sets" OWNER TO CURRENT_USER;

-- P1:3145 rls dayu_platform.model_cost_sets
ALTER TABLE "dayu_platform"."model_cost_sets" ENABLE ROW LEVEL SECURITY;

-- P1:3146 force_rls dayu_platform.model_cost_sets
ALTER TABLE "dayu_platform"."model_cost_sets" FORCE ROW LEVEL SECURITY;

-- P1:3147 policy dayu_platform.model_cost_sets.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."model_cost_sets" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3148 base_acl_reset dayu_platform.model_cost_sets:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."model_cost_sets" FROM PUBLIC;

-- P1:3149 base_acl_reset dayu_platform.model_cost_sets:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."model_cost_sets" FROM "dayu_platform_app";

-- P1:3150 base_acl_grant dayu_platform.model_cost_sets:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."model_cost_sets" TO "dayu_platform_app";

-- P1:3151 base_acl_reset dayu_platform.model_cost_sets:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."model_cost_sets" FROM "dayu_platform_audit";

-- P1:3152 base_acl_grant dayu_platform.model_cost_sets:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."model_cost_sets" TO "dayu_platform_audit";

-- P1:3153 explicit_index dayu_platform.ix_q71_cost_set_invocation
CREATE INDEX "ix_q71_cost_set_invocation" ON "dayu_platform"."model_cost_set_entries" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "cost_set_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "cost_set_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "invocation_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "invocation_version" "pg_catalog"."int8_ops" ASC NULLS LAST);

-- P1:3154 table_owner dayu_platform.model_cost_set_entries
ALTER TABLE "dayu_platform"."model_cost_set_entries" OWNER TO CURRENT_USER;

-- P1:3155 rls dayu_platform.model_cost_set_entries
ALTER TABLE "dayu_platform"."model_cost_set_entries" ENABLE ROW LEVEL SECURITY;

-- P1:3156 force_rls dayu_platform.model_cost_set_entries
ALTER TABLE "dayu_platform"."model_cost_set_entries" FORCE ROW LEVEL SECURITY;

-- P1:3157 policy dayu_platform.model_cost_set_entries.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."model_cost_set_entries" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3158 base_acl_reset dayu_platform.model_cost_set_entries:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."model_cost_set_entries" FROM PUBLIC;

-- P1:3159 base_acl_reset dayu_platform.model_cost_set_entries:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."model_cost_set_entries" FROM "dayu_platform_app";

-- P1:3160 base_acl_grant dayu_platform.model_cost_set_entries:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."model_cost_set_entries" TO "dayu_platform_app";

-- P1:3161 base_acl_reset dayu_platform.model_cost_set_entries:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."model_cost_set_entries" FROM "dayu_platform_audit";

-- P1:3162 base_acl_grant dayu_platform.model_cost_set_entries:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."model_cost_set_entries" TO "dayu_platform_audit";
