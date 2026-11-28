-- Exact indexed P1 rows against Git 440d247cd9706622cd60facd5aa65d658b90ab76.
-- core-record-index.json SHA256 e5ddb73157b714f969adcefaa322c9ccffc03db347425c9511cafbcba02f1f1c.
-- Q74 FK records P1:2392-2395 need Q17/Q18 LOT/RESERVATION parents and are outside genesis.

-- P1:17 table dayu_platform.shadow_portfolios
CREATE TABLE "dayu_platform"."shadow_portfolios" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "portfolio_id" uuid NOT NULL,
  "portfolio_version" bigint NOT NULL,
  "portfolio_sha256" char(64) NOT NULL,
  "base_currency" char(3) NOT NULL,
  "funding_artifact_id" uuid NOT NULL,
  "funding_artifact_version" bigint NOT NULL,
  "funding_artifact_content_sha256" char(64) NOT NULL,
  "funding_schema_name" varchar(96) NOT NULL,
  "funding_schema_version" integer NOT NULL,
  "funding_artifact_state" varchar(8) NOT NULL,
  "opening_manifest_sha256" char(64) NOT NULL,
  "opening_artifact_id" uuid NOT NULL,
  "opening_artifact_version" bigint NOT NULL,
  "opening_artifact_content_sha256" char(64) NOT NULL,
  "opening_schema_name" varchar(96) NOT NULL,
  "opening_schema_version" integer NOT NULL,
  "opening_artifact_state" varchar(8) NOT NULL,
  "head_economic_commit_ordinal" bigint NOT NULL,
  "head_economic_manifest_root_sha256" char(64) NOT NULL,
  "head_economic_commit_sha256" char(64) NOT NULL,
  "state" varchar(12) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:76 table dayu_platform.shadow_projection_receipts
CREATE TABLE "dayu_platform"."shadow_projection_receipts" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "portfolio_id" uuid NOT NULL,
  "portfolio_version" bigint NOT NULL,
  "portfolio_sha256" char(64) NOT NULL,
  "projection_receipt_id" uuid NOT NULL,
  "projection_receipt_version" bigint NOT NULL,
  "subject_kind" varchar(16) NOT NULL,
  "economic_operation_key_sha256" char(64) NOT NULL,
  "economic_commit_ordinal" bigint NOT NULL,
  "economic_manifest_root_sha256" char(64) NOT NULL,
  "economic_commit_sha256" char(64) NOT NULL,
  "authority_commit_ordinal" bigint NULL,
  "authority_manifest_root_sha256" char(64) NULL,
  "authority_commit_sha256" char(64) NULL,
  "prior_commit_ordinal" bigint NULL,
  "prior_manifest_root_sha256" char(64) NULL,
  "prior_commit_sha256" char(64) NULL,
  "economic_operation_kind" varchar(32) NULL,
  "economic_business_manifest_sha256" char(64) NULL,
  "observed_row_version" bigint NOT NULL,
  "observed_projection_sha256" char(64) NOT NULL,
  "lot_id" uuid NULL,
  "lot_security_id" uuid NULL,
  "lot_creation_sha256" char(64) NULL,
  "reservation_decision_batch_id" uuid NULL,
  "reservation_decision_batch_version" bigint NULL,
  "reservation_decision_batch_sha256" char(64) NULL,
  "reservation_unit_id" uuid NULL,
  "reservation_unit_version" bigint NULL,
  "reservation_unit_sha256" char(64) NULL,
  "reservation_candidate_id" uuid NULL,
  "reservation_security_id" uuid NULL,
  "reservation_execution_window_id" uuid NULL,
  "reservation_id" uuid NULL,
  "reservation_effect_key_sha256" char(64) NULL,
  "reservation_purpose" varchar(32) NULL,
  "reservation_resource_kind" varchar(8) NULL,
  "reservation_cash_account_id" uuid NULL,
  "reservation_cash_currency" char(3) NULL,
  "reservation_position_lot_id" uuid NULL,
  "reservation_position_security_id" uuid NULL,
  "reservation_position_lot_creation_sha256" char(64) NULL,
  "reservation_resource_identity_sha256" char(64) NULL,
  "reservation_creation_sha256" char(64) NULL,
  "projection_receipt_sha256" char(64) NOT NULL,
  "observed_at" timestamptz NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:312 constraint dayu_platform.shadow_portfolios.pk_shadow_portfolios
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "pk_shadow_portfolios" PRIMARY KEY ("tenant_id", "portfolio_id", "portfolio_version") NOT DEFERRABLE;

-- P1:313 constraint dayu_platform.shadow_portfolios.ck_q15_experiment_config_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:314 constraint dayu_platform.shadow_portfolios.ck_q15_portfolio_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_portfolio_sha256" CHECK (portfolio_sha256 ~ '^[0-9a-f]{64}$');

-- P1:315 constraint dayu_platform.shadow_portfolios.ck_q15_funding_artifact_content_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_funding_artifact_content_sha256" CHECK (funding_artifact_content_sha256 ~ '^[0-9a-f]{64}$');

-- P1:316 constraint dayu_platform.shadow_portfolios.ck_q15_opening_manifest_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_opening_manifest_sha256" CHECK (opening_manifest_sha256 ~ '^[0-9a-f]{64}$');

-- P1:317 constraint dayu_platform.shadow_portfolios.ck_q15_opening_artifact_content_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_opening_artifact_content_sha256" CHECK (opening_artifact_content_sha256 ~ '^[0-9a-f]{64}$');

-- P1:318 constraint dayu_platform.shadow_portfolios.ck_q15_head_economic_manifest_root_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_head_economic_manifest_root_sha256" CHECK (head_economic_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:319 constraint dayu_platform.shadow_portfolios.ck_q15_head_economic_commit_sha256
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_head_economic_commit_sha256" CHECK (head_economic_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:320 constraint dayu_platform.shadow_portfolios.ck_q15_opening_artifact_version
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_opening_artifact_version" CHECK (opening_artifact_version = 1);

-- P1:321 constraint dayu_platform.shadow_portfolios.ck_q15_opening_schema_name
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_opening_schema_name" CHECK (opening_schema_name = 'investment.shadow-opening-manifest');

-- P1:322 constraint dayu_platform.shadow_portfolios.ck_q15_opening_schema_version
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_opening_schema_version" CHECK (opening_schema_version = 1);

-- P1:323 constraint dayu_platform.shadow_portfolios.ck_q15_opening_artifact_state
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_opening_artifact_state" CHECK (opening_artifact_state = 'SEALED');

-- P1:324 constraint dayu_platform.shadow_portfolios.uq_portfolio_exact
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "uq_portfolio_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") NOT DEFERRABLE;

-- P1:325 constraint dayu_platform.shadow_portfolios.uq_one_portfolio_per_arm
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "uq_one_portfolio_per_arm" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") NOT DEFERRABLE;

-- P1:326 constraint dayu_platform.shadow_portfolios.uq_portfolio_economic_head
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "uq_portfolio_economic_head" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "head_economic_commit_ordinal", "head_economic_manifest_root_sha256", "head_economic_commit_sha256", "row_version") NOT DEFERRABLE;

-- P1:327 constraint dayu_platform.shadow_portfolios.ck_q15_inline_01
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_inline_01" CHECK (funding_artifact_version > 0);

-- P1:328 constraint dayu_platform.shadow_portfolios.ck_q15_inline_02
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_inline_02" CHECK (head_economic_commit_ordinal >= 0);

-- P1:329 constraint dayu_platform.shadow_portfolios.ck_q15_inline_03
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_inline_03" CHECK (funding_schema_name = 'investment.shadow-funding-snapshot');

-- P1:330 constraint dayu_platform.shadow_portfolios.ck_q15_inline_04
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_inline_04" CHECK (funding_schema_version = 1);

-- P1:331 constraint dayu_platform.shadow_portfolios.ck_q15_inline_05
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_inline_05" CHECK (funding_artifact_state = 'SEALED');

-- P1:332 constraint dayu_platform.shadow_portfolios.ck_q15_inline_06
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "ck_q15_inline_06" CHECK (state IN ('OPEN','FROZEN','CLOSED'));

-- P1:1794 constraint dayu_platform.shadow_projection_receipts.pk_shadow_projection_receipts
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "pk_shadow_projection_receipts" PRIMARY KEY ("tenant_id", "projection_receipt_id", "projection_receipt_version") NOT DEFERRABLE;

-- P1:1795 constraint dayu_platform.shadow_projection_receipts.ck_q74_experiment_config_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1796 constraint dayu_platform.shadow_projection_receipts.ck_q74_portfolio_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_portfolio_sha256" CHECK (portfolio_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1797 constraint dayu_platform.shadow_projection_receipts.ck_q74_economic_operation_key_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_economic_operation_key_sha256" CHECK (economic_operation_key_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1798 constraint dayu_platform.shadow_projection_receipts.ck_q74_economic_manifest_root_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_economic_manifest_root_sha256" CHECK (economic_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1799 constraint dayu_platform.shadow_projection_receipts.ck_q74_economic_commit_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_economic_commit_sha256" CHECK (economic_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1800 constraint dayu_platform.shadow_projection_receipts.ck_q74_authority_manifest_root_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_authority_manifest_root_sha256" CHECK (authority_manifest_root_sha256 IS NULL OR authority_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1801 constraint dayu_platform.shadow_projection_receipts.ck_q74_authority_commit_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_authority_commit_sha256" CHECK (authority_commit_sha256 IS NULL OR authority_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1802 constraint dayu_platform.shadow_projection_receipts.ck_q74_prior_manifest_root_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_prior_manifest_root_sha256" CHECK (prior_manifest_root_sha256 IS NULL OR prior_manifest_root_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1803 constraint dayu_platform.shadow_projection_receipts.ck_q74_prior_commit_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_prior_commit_sha256" CHECK (prior_commit_sha256 IS NULL OR prior_commit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1804 constraint dayu_platform.shadow_projection_receipts.ck_q74_economic_business_manifest_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_economic_business_manifest_sha256" CHECK (economic_business_manifest_sha256 IS NULL OR economic_business_manifest_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1805 constraint dayu_platform.shadow_projection_receipts.ck_q74_observed_projection_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_observed_projection_sha256" CHECK (observed_projection_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1806 constraint dayu_platform.shadow_projection_receipts.ck_q74_lot_creation_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_lot_creation_sha256" CHECK (lot_creation_sha256 IS NULL OR lot_creation_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1807 constraint dayu_platform.shadow_projection_receipts.ck_q74_reservation_decision_batch_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_reservation_decision_batch_sha256" CHECK (reservation_decision_batch_sha256 IS NULL OR reservation_decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1808 constraint dayu_platform.shadow_projection_receipts.ck_q74_reservation_unit_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_reservation_unit_sha256" CHECK (reservation_unit_sha256 IS NULL OR reservation_unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1809 constraint dayu_platform.shadow_projection_receipts.ck_q74_reservation_effect_key_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_reservation_effect_key_sha256" CHECK (reservation_effect_key_sha256 IS NULL OR reservation_effect_key_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1810 constraint dayu_platform.shadow_projection_receipts.ck_q74_reservation_position_lot_creation_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_reservation_position_lot_creation_sha256" CHECK (reservation_position_lot_creation_sha256 IS NULL OR reservation_position_lot_creation_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1811 constraint dayu_platform.shadow_projection_receipts.ck_q74_reservation_resource_identity_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_reservation_resource_identity_sha256" CHECK (reservation_resource_identity_sha256 IS NULL OR reservation_resource_identity_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1812 constraint dayu_platform.shadow_projection_receipts.ck_q74_reservation_creation_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_reservation_creation_sha256" CHECK (reservation_creation_sha256 IS NULL OR reservation_creation_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1813 constraint dayu_platform.shadow_projection_receipts.ck_q74_projection_receipt_sha256
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_projection_receipt_sha256" CHECK (projection_receipt_sha256 ~ '^[0-9a-f]{64}$');

-- P1:1814 constraint dayu_platform.shadow_projection_receipts.uq_q74_typed_receipt
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "uq_q74_typed_receipt" UNIQUE ("tenant_id", "subject_kind", "projection_receipt_id", "projection_receipt_version", "projection_receipt_sha256") NOT DEFERRABLE;

-- P1:1815 constraint dayu_platform.shadow_projection_receipts.uq_economic_commit_authority
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "uq_economic_commit_authority" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256") NOT DEFERRABLE;

-- P1:1816 constraint dayu_platform.shadow_projection_receipts.uq_lot_projection_observation
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "uq_lot_projection_observation" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "lot_id", "lot_security_id", "lot_creation_sha256", "projection_receipt_id", "projection_receipt_version", "observed_row_version", "observed_projection_sha256", "projection_receipt_sha256") NOT DEFERRABLE;

-- P1:1817 constraint dayu_platform.shadow_projection_receipts.uq_reservation_cash_observation
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "uq_reservation_cash_observation" UNIQUE ("tenant_id", "reservation_id", "reservation_creation_sha256", "reservation_cash_account_id", "reservation_cash_currency", "reservation_resource_identity_sha256", "projection_receipt_id", "projection_receipt_version", "projection_receipt_sha256") NOT DEFERRABLE;

-- P1:1818 constraint dayu_platform.shadow_projection_receipts.uq_reservation_lot_observation
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "uq_reservation_lot_observation" UNIQUE ("tenant_id", "reservation_id", "reservation_creation_sha256", "reservation_position_lot_id", "reservation_position_security_id", "reservation_position_lot_creation_sha256", "reservation_resource_identity_sha256", "projection_receipt_id", "projection_receipt_version", "projection_receipt_sha256") NOT DEFERRABLE;

-- P1:1819 constraint dayu_platform.shadow_projection_receipts.ck_q74_inline_01
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_inline_01" CHECK (economic_commit_ordinal >= 0);

-- P1:1820 constraint dayu_platform.shadow_projection_receipts.ck_q74_inline_02
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_inline_02" CHECK (observed_row_version >= 0);

-- P1:1821 constraint dayu_platform.shadow_projection_receipts.ck_q74_inline_03
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_inline_03" CHECK (projection_receipt_version = 1);

-- P1:1822 constraint dayu_platform.shadow_projection_receipts.ck_q74_inline_04
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_q74_inline_04" CHECK (subject_kind IN ('ECONOMIC_COMMIT','LOT','RESERVATION'));

-- P1:1823 constraint dayu_platform.shadow_projection_receipts.ck_projection_authority_tuple_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_authority_tuple_complete" CHECK (((authority_commit_ordinal IS NULL AND authority_manifest_root_sha256 IS NULL AND authority_commit_sha256 IS NULL) OR (authority_commit_ordinal IS NOT NULL AND authority_manifest_root_sha256 IS NOT NULL AND authority_commit_sha256 IS NOT NULL)));

-- P1:1824 constraint dayu_platform.shadow_projection_receipts.ck_projection_prior_tuple_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_prior_tuple_complete" CHECK (((prior_commit_ordinal IS NULL AND prior_manifest_root_sha256 IS NULL AND prior_commit_sha256 IS NULL) OR (prior_commit_ordinal IS NOT NULL AND prior_manifest_root_sha256 IS NOT NULL AND prior_commit_sha256 IS NOT NULL)));

-- P1:1825 constraint dayu_platform.shadow_projection_receipts.ck_projection_economic_metadata_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_economic_metadata_complete" CHECK (((economic_operation_kind IS NULL AND economic_business_manifest_sha256 IS NULL) OR (economic_operation_kind IS NOT NULL AND economic_business_manifest_sha256 IS NOT NULL)));

-- P1:1826 constraint dayu_platform.shadow_projection_receipts.ck_projection_lot_subject_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_lot_subject_complete" CHECK (((lot_id IS NULL AND lot_security_id IS NULL AND lot_creation_sha256 IS NULL) OR (lot_id IS NOT NULL AND lot_security_id IS NOT NULL AND lot_creation_sha256 IS NOT NULL)));

-- P1:1827 constraint dayu_platform.shadow_projection_receipts.ck_projection_reservation_lineage_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_reservation_lineage_complete" CHECK (((reservation_decision_batch_id IS NULL AND reservation_decision_batch_version IS NULL AND reservation_decision_batch_sha256 IS NULL AND reservation_unit_id IS NULL AND reservation_unit_version IS NULL AND reservation_unit_sha256 IS NULL AND reservation_candidate_id IS NULL AND reservation_security_id IS NULL AND reservation_execution_window_id IS NULL AND reservation_id IS NULL AND reservation_effect_key_sha256 IS NULL AND reservation_purpose IS NULL AND reservation_resource_kind IS NULL AND reservation_resource_identity_sha256 IS NULL AND reservation_creation_sha256 IS NULL) OR (reservation_decision_batch_id IS NOT NULL AND reservation_decision_batch_version IS NOT NULL AND reservation_decision_batch_sha256 IS NOT NULL AND reservation_unit_id IS NOT NULL AND reservation_unit_version IS NOT NULL AND reservation_unit_sha256 IS NOT NULL AND reservation_candidate_id IS NOT NULL AND reservation_security_id IS NOT NULL AND reservation_execution_window_id IS NOT NULL AND reservation_id IS NOT NULL AND reservation_effect_key_sha256 IS NOT NULL AND reservation_purpose IS NOT NULL AND reservation_resource_kind IS NOT NULL AND reservation_resource_identity_sha256 IS NOT NULL AND reservation_creation_sha256 IS NOT NULL)));

-- P1:1828 constraint dayu_platform.shadow_projection_receipts.ck_projection_reservation_cash_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_reservation_cash_complete" CHECK (((reservation_cash_account_id IS NULL AND reservation_cash_currency IS NULL) OR (reservation_cash_account_id IS NOT NULL AND reservation_cash_currency IS NOT NULL)));

-- P1:1829 constraint dayu_platform.shadow_projection_receipts.ck_projection_reservation_lot_complete
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_reservation_lot_complete" CHECK (((reservation_position_lot_id IS NULL AND reservation_position_security_id IS NULL AND reservation_position_lot_creation_sha256 IS NULL) OR (reservation_position_lot_id IS NOT NULL AND reservation_position_security_id IS NOT NULL AND reservation_position_lot_creation_sha256 IS NOT NULL)));

-- P1:1830 constraint dayu_platform.shadow_projection_receipts.ck_projection_subject_branch_exact
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "ck_projection_subject_branch_exact" CHECK ((subject_kind = 'ECONOMIC_COMMIT' AND economic_commit_ordinal = 0 AND (authority_commit_ordinal IS NOT NULL AND authority_manifest_root_sha256 IS NOT NULL AND authority_commit_sha256 IS NOT NULL AND economic_operation_kind IS NOT NULL AND economic_business_manifest_sha256 IS NOT NULL) AND (prior_commit_ordinal IS NULL AND prior_manifest_root_sha256 IS NULL AND prior_commit_sha256 IS NULL AND lot_id IS NULL AND lot_security_id IS NULL AND lot_creation_sha256 IS NULL AND reservation_decision_batch_id IS NULL AND reservation_decision_batch_version IS NULL AND reservation_decision_batch_sha256 IS NULL AND reservation_unit_id IS NULL AND reservation_unit_version IS NULL AND reservation_unit_sha256 IS NULL AND reservation_candidate_id IS NULL AND reservation_security_id IS NULL AND reservation_execution_window_id IS NULL AND reservation_id IS NULL AND reservation_effect_key_sha256 IS NULL AND reservation_purpose IS NULL AND reservation_resource_kind IS NULL AND reservation_resource_identity_sha256 IS NULL AND reservation_creation_sha256 IS NULL AND reservation_cash_account_id IS NULL AND reservation_cash_currency IS NULL AND reservation_position_lot_id IS NULL AND reservation_position_security_id IS NULL AND reservation_position_lot_creation_sha256 IS NULL) AND authority_commit_ordinal = economic_commit_ordinal AND pg_catalog.convert_to(authority_manifest_root_sha256::text,'UTF8') = pg_catalog.convert_to(economic_manifest_root_sha256::text,'UTF8') AND pg_catalog.convert_to(authority_commit_sha256::text,'UTF8') = pg_catalog.convert_to(economic_commit_sha256::text,'UTF8')) OR (subject_kind = 'ECONOMIC_COMMIT' AND economic_commit_ordinal > 0 AND (authority_commit_ordinal IS NOT NULL AND authority_manifest_root_sha256 IS NOT NULL AND authority_commit_sha256 IS NOT NULL AND prior_commit_ordinal IS NOT NULL AND prior_manifest_root_sha256 IS NOT NULL AND prior_commit_sha256 IS NOT NULL AND economic_operation_kind IS NOT NULL AND economic_business_manifest_sha256 IS NOT NULL) AND (lot_id IS NULL AND lot_security_id IS NULL AND lot_creation_sha256 IS NULL AND reservation_decision_batch_id IS NULL AND reservation_decision_batch_version IS NULL AND reservation_decision_batch_sha256 IS NULL AND reservation_unit_id IS NULL AND reservation_unit_version IS NULL AND reservation_unit_sha256 IS NULL AND reservation_candidate_id IS NULL AND reservation_security_id IS NULL AND reservation_execution_window_id IS NULL AND reservation_id IS NULL AND reservation_effect_key_sha256 IS NULL AND reservation_purpose IS NULL AND reservation_resource_kind IS NULL AND reservation_resource_identity_sha256 IS NULL AND reservation_creation_sha256 IS NULL AND reservation_cash_account_id IS NULL AND reservation_cash_currency IS NULL AND reservation_position_lot_id IS NULL AND reservation_position_security_id IS NULL AND reservation_position_lot_creation_sha256 IS NULL) AND authority_commit_ordinal = economic_commit_ordinal AND pg_catalog.convert_to(authority_manifest_root_sha256::text,'UTF8') = pg_catalog.convert_to(economic_manifest_root_sha256::text,'UTF8') AND pg_catalog.convert_to(authority_commit_sha256::text,'UTF8') = pg_catalog.convert_to(economic_commit_sha256::text,'UTF8') AND prior_commit_ordinal >= 0 AND economic_commit_ordinal::numeric = prior_commit_ordinal::numeric + 1) OR (subject_kind = 'LOT' AND (lot_id IS NOT NULL AND lot_security_id IS NOT NULL AND lot_creation_sha256 IS NOT NULL) AND (authority_commit_ordinal IS NULL AND authority_manifest_root_sha256 IS NULL AND authority_commit_sha256 IS NULL AND prior_commit_ordinal IS NULL AND prior_manifest_root_sha256 IS NULL AND prior_commit_sha256 IS NULL AND economic_operation_kind IS NULL AND economic_business_manifest_sha256 IS NULL AND reservation_decision_batch_id IS NULL AND reservation_decision_batch_version IS NULL AND reservation_decision_batch_sha256 IS NULL AND reservation_unit_id IS NULL AND reservation_unit_version IS NULL AND reservation_unit_sha256 IS NULL AND reservation_candidate_id IS NULL AND reservation_security_id IS NULL AND reservation_execution_window_id IS NULL AND reservation_id IS NULL AND reservation_effect_key_sha256 IS NULL AND reservation_purpose IS NULL AND reservation_resource_kind IS NULL AND reservation_resource_identity_sha256 IS NULL AND reservation_creation_sha256 IS NULL AND reservation_cash_account_id IS NULL AND reservation_cash_currency IS NULL AND reservation_position_lot_id IS NULL AND reservation_position_security_id IS NULL AND reservation_position_lot_creation_sha256 IS NULL)) OR (subject_kind = 'RESERVATION' AND (reservation_decision_batch_id IS NOT NULL AND reservation_decision_batch_version IS NOT NULL AND reservation_decision_batch_sha256 IS NOT NULL AND reservation_unit_id IS NOT NULL AND reservation_unit_version IS NOT NULL AND reservation_unit_sha256 IS NOT NULL AND reservation_candidate_id IS NOT NULL AND reservation_security_id IS NOT NULL AND reservation_execution_window_id IS NOT NULL AND reservation_id IS NOT NULL AND reservation_effect_key_sha256 IS NOT NULL AND reservation_purpose IS NOT NULL AND reservation_resource_kind IS NOT NULL AND reservation_resource_identity_sha256 IS NOT NULL AND reservation_creation_sha256 IS NOT NULL AND reservation_cash_account_id IS NOT NULL AND reservation_cash_currency IS NOT NULL) AND (authority_commit_ordinal IS NULL AND authority_manifest_root_sha256 IS NULL AND authority_commit_sha256 IS NULL AND prior_commit_ordinal IS NULL AND prior_manifest_root_sha256 IS NULL AND prior_commit_sha256 IS NULL AND economic_operation_kind IS NULL AND economic_business_manifest_sha256 IS NULL AND lot_id IS NULL AND lot_security_id IS NULL AND lot_creation_sha256 IS NULL AND reservation_position_lot_id IS NULL AND reservation_position_security_id IS NULL AND reservation_position_lot_creation_sha256 IS NULL) AND reservation_resource_kind = 'CASH' AND reservation_purpose IN ('BUY_CASH_CEILING','SELL_FEE_CASH_CEILING')) OR (subject_kind = 'RESERVATION' AND (reservation_decision_batch_id IS NOT NULL AND reservation_decision_batch_version IS NOT NULL AND reservation_decision_batch_sha256 IS NOT NULL AND reservation_unit_id IS NOT NULL AND reservation_unit_version IS NOT NULL AND reservation_unit_sha256 IS NOT NULL AND reservation_candidate_id IS NOT NULL AND reservation_security_id IS NOT NULL AND reservation_execution_window_id IS NOT NULL AND reservation_id IS NOT NULL AND reservation_effect_key_sha256 IS NOT NULL AND reservation_purpose IS NOT NULL AND reservation_resource_kind IS NOT NULL AND reservation_resource_identity_sha256 IS NOT NULL AND reservation_creation_sha256 IS NOT NULL AND reservation_position_lot_id IS NOT NULL AND reservation_position_security_id IS NOT NULL AND reservation_position_lot_creation_sha256 IS NOT NULL) AND (authority_commit_ordinal IS NULL AND authority_manifest_root_sha256 IS NULL AND authority_commit_sha256 IS NULL AND prior_commit_ordinal IS NULL AND prior_manifest_root_sha256 IS NULL AND prior_commit_sha256 IS NULL AND economic_operation_kind IS NULL AND economic_business_manifest_sha256 IS NULL AND lot_id IS NULL AND lot_security_id IS NULL AND lot_creation_sha256 IS NULL AND reservation_cash_account_id IS NULL AND reservation_cash_currency IS NULL) AND reservation_resource_kind = 'QUANTITY' AND reservation_purpose = 'SELL_QUANTITY' AND reservation_position_security_id = reservation_security_id));

-- P1:2083 constraint dayu_platform.shadow_portfolios.fk_shadow_portfolios_tenant_organizations
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "fk_shadow_portfolios_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2084 constraint dayu_platform.shadow_portfolios.fk_portfolio_opening_manifest_typed
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "fk_portfolio_opening_manifest_typed" FOREIGN KEY ("tenant_id", "opening_artifact_id", "opening_artifact_version", "opening_artifact_content_sha256", "opening_schema_name", "opening_schema_version", "opening_artifact_state") REFERENCES "dayu_platform"."quant_artifacts" ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version", "state") MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2085 constraint dayu_platform.shadow_portfolios.fk_portfolio_arm
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "fk_portfolio_arm" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") REFERENCES "dayu_platform"."quant_experiment_arms" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2086 constraint dayu_platform.shadow_portfolios.fk_portfolio_funding_typed
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "fk_portfolio_funding_typed" FOREIGN KEY ("tenant_id", "funding_artifact_id", "funding_artifact_version", "funding_artifact_content_sha256", "funding_schema_name", "funding_schema_version", "funding_artifact_state") REFERENCES "dayu_platform"."quant_artifacts" ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version", "state") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2087 constraint dayu_platform.shadow_portfolios.fk_portfolio_economic_head
ALTER TABLE "dayu_platform"."shadow_portfolios" ADD CONSTRAINT "fk_portfolio_economic_head" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "head_economic_commit_ordinal", "head_economic_manifest_root_sha256", "head_economic_commit_sha256") REFERENCES "dayu_platform"."shadow_projection_receipts" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED;

-- P1:2388 constraint dayu_platform.shadow_projection_receipts.fk_shadow_projection_receipts_tenant_organizations
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "fk_shadow_projection_receipts_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2389 constraint dayu_platform.shadow_projection_receipts.fk_projection_portfolio
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "fk_projection_portfolio" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") REFERENCES "dayu_platform"."shadow_portfolios" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED;

-- P1:2390 constraint dayu_platform.shadow_projection_receipts.fk_projection_economic_commit
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "fk_projection_economic_commit" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256") REFERENCES "dayu_platform"."shadow_projection_receipts" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2391 constraint dayu_platform.shadow_projection_receipts.fk_economic_commit_prior
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "fk_economic_commit_prior" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "prior_commit_ordinal", "prior_manifest_root_sha256", "prior_commit_sha256") REFERENCES "dayu_platform"."shadow_projection_receipts" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "authority_commit_ordinal", "authority_manifest_root_sha256", "authority_commit_sha256") MATCH SIMPLE ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2583 explicit_index dayu_platform.ix_q15_experiment_arm_state
CREATE INDEX "ix_q15_experiment_arm_state" ON "dayu_platform"."shadow_portfolios" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "arm_code" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "state" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST);

-- P1:2584 table_owner dayu_platform.shadow_portfolios
ALTER TABLE "dayu_platform"."shadow_portfolios" OWNER TO CURRENT_USER;

-- P1:2585 rls dayu_platform.shadow_portfolios
ALTER TABLE "dayu_platform"."shadow_portfolios" ENABLE ROW LEVEL SECURITY;

-- P1:2586 force_rls dayu_platform.shadow_portfolios
ALTER TABLE "dayu_platform"."shadow_portfolios" FORCE ROW LEVEL SECURITY;

-- P1:2587 policy dayu_platform.shadow_portfolios.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."shadow_portfolios" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2588 base_acl_reset dayu_platform.shadow_portfolios:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_portfolios" FROM PUBLIC;

-- P1:2589 base_acl_reset dayu_platform.shadow_portfolios:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_portfolios" FROM "dayu_platform_app";

-- P1:2590 base_acl_grant dayu_platform.shadow_portfolios:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."shadow_portfolios" TO "dayu_platform_app";

-- P1:2591 base_acl_reset dayu_platform.shadow_portfolios:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_portfolios" FROM "dayu_platform_audit";

-- P1:2592 base_acl_grant dayu_platform.shadow_portfolios:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."shadow_portfolios" TO "dayu_platform_audit";

-- P1:3185 explicit_index dayu_platform.uq_economic_operation_commit
CREATE UNIQUE INDEX "uq_economic_operation_commit" ON "dayu_platform"."shadow_projection_receipts" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "experiment_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "experiment_config_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST, "arm_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "arm_code" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "portfolio_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "portfolio_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "portfolio_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST, "economic_operation_key_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST) WHERE subject_kind = 'ECONOMIC_COMMIT';

-- P1:3186 explicit_index dayu_platform.ix_q74_typed_subject_version
CREATE INDEX "ix_q74_typed_subject_version" ON "dayu_platform"."shadow_projection_receipts" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "subject_kind" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST, "projection_receipt_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "projection_receipt_version" "pg_catalog"."int8_ops" ASC NULLS LAST);

-- P1:3187 explicit_index dayu_platform.ix_q74_reservation_cash
CREATE INDEX "ix_q74_reservation_cash" ON "dayu_platform"."shadow_projection_receipts" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_cash_account_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_cash_currency" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST) WHERE subject_kind = 'RESERVATION' AND reservation_resource_kind = 'CASH';

-- P1:3188 explicit_index dayu_platform.ix_q74_reservation_lot
CREATE INDEX "ix_q74_reservation_lot" ON "dayu_platform"."shadow_projection_receipts" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_position_lot_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_position_security_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reservation_position_lot_creation_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST) WHERE subject_kind = 'RESERVATION' AND reservation_resource_kind = 'QUANTITY';

-- P1:3189 table_owner dayu_platform.shadow_projection_receipts
ALTER TABLE "dayu_platform"."shadow_projection_receipts" OWNER TO CURRENT_USER;

-- P1:3190 rls dayu_platform.shadow_projection_receipts
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ENABLE ROW LEVEL SECURITY;

-- P1:3191 force_rls dayu_platform.shadow_projection_receipts
ALTER TABLE "dayu_platform"."shadow_projection_receipts" FORCE ROW LEVEL SECURITY;

-- P1:3192 policy dayu_platform.shadow_projection_receipts.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."shadow_projection_receipts" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:3193 base_acl_reset dayu_platform.shadow_projection_receipts:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_projection_receipts" FROM PUBLIC;

-- P1:3194 base_acl_reset dayu_platform.shadow_projection_receipts:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_projection_receipts" FROM "dayu_platform_app";

-- P1:3195 base_acl_reset dayu_platform.shadow_projection_receipts:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_projection_receipts" FROM "dayu_platform_audit";

-- P1:3196 base_acl_grant dayu_platform.shadow_projection_receipts:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."shadow_projection_receipts" TO "dayu_platform_audit";
