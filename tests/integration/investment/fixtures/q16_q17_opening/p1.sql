-- Exact indexed P1 records from Git 440d247cd9706622cd60facd5aa65d658b90ab76.
-- core-record-index.json SHA256 e5ddb73157b714f969adcefaa322c9ccffc03db347425c9511cafbcba02f1f1c.
-- Genesis only: later Q66/Q46 FKs 2090-2091/2095-2097 and Q18 FKs 2393-2395 absent.

-- P1:18 table dayu_platform.shadow_cash_accounts
CREATE TABLE "dayu_platform"."shadow_cash_accounts" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "portfolio_id" uuid NOT NULL,
  "portfolio_version" bigint NOT NULL,
  "portfolio_sha256" char(64) NOT NULL,
  "cash_account_id" uuid NOT NULL,
  "currency" char(3) NOT NULL,
  "creation_origin" varchar(12) NOT NULL,
  "created_decision_batch_id" uuid NULL,
  "created_decision_batch_version" bigint NULL,
  "created_decision_batch_sha256" char(64) NULL,
  "created_unit_id" uuid NULL,
  "created_unit_version" bigint NULL,
  "created_unit_sha256" char(64) NULL,
  "created_candidate_id" uuid NULL,
  "created_security_id" uuid NULL,
  "created_execution_window_id" uuid NULL,
  "created_effect_kind" varchar(24) NULL,
  "created_effect_ordinal" integer NULL,
  "created_effect_bundle_id" uuid NULL,
  "created_effect_bundle_version" bigint NULL,
  "created_effect_bundle_sha256" char(64) NULL,
  "last_decision_batch_id" uuid NULL,
  "last_decision_batch_version" bigint NULL,
  "last_decision_batch_sha256" char(64) NULL,
  "last_unit_id" uuid NULL,
  "last_unit_version" bigint NULL,
  "last_unit_sha256" char(64) NULL,
  "last_candidate_id" uuid NULL,
  "last_security_id" uuid NULL,
  "last_execution_window_id" uuid NULL,
  "last_effect_kind" varchar(24) NULL,
  "last_effect_ordinal" integer NULL,
  "last_effect_bundle_id" uuid NULL,
  "last_effect_bundle_version" bigint NULL,
  "last_effect_bundle_sha256" char(64) NULL,
  "balance_minor" numeric(38,0) NOT NULL,
  "reserved_minor" numeric(38,0) NOT NULL,
  "ledger_cursor" bigint NOT NULL,
  "projection_sha256" char(64) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:19 table dayu_platform.shadow_position_lots
CREATE TABLE "dayu_platform"."shadow_position_lots" (
  "tenant_id" uuid NOT NULL,
  "experiment_id" uuid NOT NULL,
  "experiment_version" bigint NOT NULL,
  "experiment_config_sha256" char(64) NOT NULL,
  "arm_id" uuid NOT NULL,
  "arm_code" varchar(2) NOT NULL,
  "portfolio_id" uuid NOT NULL,
  "portfolio_version" bigint NOT NULL,
  "portfolio_sha256" char(64) NOT NULL,
  "lot_id" uuid NOT NULL,
  "security_id" uuid NOT NULL,
  "acquired_market_date" date NOT NULL,
  "creation_origin" varchar(12) NOT NULL,
  "created_decision_batch_id" uuid NULL,
  "created_decision_batch_version" bigint NULL,
  "created_decision_batch_sha256" char(64) NULL,
  "created_unit_id" uuid NULL,
  "created_unit_version" bigint NULL,
  "created_unit_sha256" char(64) NULL,
  "created_candidate_id" uuid NULL,
  "created_security_id" uuid NULL,
  "created_execution_window_id" uuid NULL,
  "created_effect_kind" varchar(24) NULL,
  "created_effect_ordinal" integer NULL,
  "created_effect_bundle_id" uuid NULL,
  "created_effect_bundle_version" bigint NULL,
  "created_effect_bundle_sha256" char(64) NULL,
  "last_decision_batch_id" uuid NULL,
  "last_decision_batch_version" bigint NULL,
  "last_decision_batch_sha256" char(64) NULL,
  "last_unit_id" uuid NULL,
  "last_unit_version" bigint NULL,
  "last_unit_sha256" char(64) NULL,
  "last_candidate_id" uuid NULL,
  "last_security_id" uuid NULL,
  "last_execution_window_id" uuid NULL,
  "last_effect_kind" varchar(24) NULL,
  "last_effect_ordinal" integer NULL,
  "last_effect_bundle_id" uuid NULL,
  "last_effect_bundle_version" bigint NULL,
  "last_effect_bundle_sha256" char(64) NULL,
  "creating_order_id" uuid NULL,
  "creating_order_version" bigint NULL,
  "creating_order_sha256" char(64) NULL,
  "creating_fill_id" uuid NULL,
  "creating_fill_ordinal" integer NULL,
  "creating_fill_sha256" char(64) NULL,
  "quantity" numeric(38,0) NOT NULL,
  "settled_quantity" numeric(38,0) NOT NULL,
  "reserved_quantity" numeric(38,0) NOT NULL,
  "unit_cost_minor" numeric(38,0) NOT NULL,
  "currency" char(3) NOT NULL,
  "lot_creation_sha256" char(64) NOT NULL,
  "projection_sha256" char(64) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL
);

-- P1:333 constraint dayu_platform.shadow_cash_accounts.pk_shadow_cash_accounts
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "pk_shadow_cash_accounts" PRIMARY KEY ("tenant_id", "cash_account_id") NOT DEFERRABLE;

-- P1:334 constraint dayu_platform.shadow_cash_accounts.ck_q16_balance_minor_finite
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_balance_minor_finite" CHECK (balance_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:335 constraint dayu_platform.shadow_cash_accounts.ck_q16_reserved_minor_finite
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_reserved_minor_finite" CHECK (reserved_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:336 constraint dayu_platform.shadow_cash_accounts.ck_q16_experiment_config_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:337 constraint dayu_platform.shadow_cash_accounts.ck_q16_portfolio_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_portfolio_sha256" CHECK (portfolio_sha256 ~ '^[0-9a-f]{64}$');

-- P1:338 constraint dayu_platform.shadow_cash_accounts.ck_q16_created_decision_batch_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_created_decision_batch_sha256" CHECK (created_decision_batch_sha256 IS NULL OR created_decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:339 constraint dayu_platform.shadow_cash_accounts.ck_q16_created_unit_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_created_unit_sha256" CHECK (created_unit_sha256 IS NULL OR created_unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:340 constraint dayu_platform.shadow_cash_accounts.ck_q16_created_effect_bundle_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_created_effect_bundle_sha256" CHECK (created_effect_bundle_sha256 IS NULL OR created_effect_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:341 constraint dayu_platform.shadow_cash_accounts.ck_q16_last_decision_batch_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_last_decision_batch_sha256" CHECK (last_decision_batch_sha256 IS NULL OR last_decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:342 constraint dayu_platform.shadow_cash_accounts.ck_q16_last_unit_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_last_unit_sha256" CHECK (last_unit_sha256 IS NULL OR last_unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:343 constraint dayu_platform.shadow_cash_accounts.ck_q16_last_effect_bundle_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_last_effect_bundle_sha256" CHECK (last_effect_bundle_sha256 IS NULL OR last_effect_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:344 constraint dayu_platform.shadow_cash_accounts.ck_q16_projection_sha256
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_projection_sha256" CHECK (projection_sha256 ~ '^[0-9a-f]{64}$');

-- P1:345 constraint dayu_platform.shadow_cash_accounts.uq_cash_exact
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "uq_cash_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "cash_account_id", "currency") NOT DEFERRABLE;

-- P1:346 constraint dayu_platform.shadow_cash_accounts.uq_cash_projection
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "uq_cash_projection" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "cash_account_id", "currency", "projection_sha256") NOT DEFERRABLE;

-- P1:347 constraint dayu_platform.shadow_cash_accounts.ck_q16_inline_01
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_inline_01" CHECK (reserved_minor >= 0);

-- P1:348 constraint dayu_platform.shadow_cash_accounts.ck_q16_inline_02
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_inline_02" CHECK (ledger_cursor >= 0);

-- P1:349 constraint dayu_platform.shadow_cash_accounts.ck_q16_inline_03
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "ck_q16_inline_03" CHECK (creation_origin IN ('OPENING','EXECUTION'));

-- P1:350 constraint dayu_platform.shadow_position_lots.pk_shadow_position_lots
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "pk_shadow_position_lots" PRIMARY KEY ("tenant_id", "lot_id") NOT DEFERRABLE;

-- P1:351 constraint dayu_platform.shadow_position_lots.ck_q17_quantity_finite
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_quantity_finite" CHECK (quantity NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:352 constraint dayu_platform.shadow_position_lots.ck_q17_settled_quantity_finite
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_settled_quantity_finite" CHECK (settled_quantity NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:353 constraint dayu_platform.shadow_position_lots.ck_q17_reserved_quantity_finite
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_reserved_quantity_finite" CHECK (reserved_quantity NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:354 constraint dayu_platform.shadow_position_lots.ck_q17_unit_cost_minor_finite
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_unit_cost_minor_finite" CHECK (unit_cost_minor NOT IN ('NaN'::pg_catalog.numeric, 'Infinity'::pg_catalog.numeric, '-Infinity'::pg_catalog.numeric));

-- P1:355 constraint dayu_platform.shadow_position_lots.ck_q17_experiment_config_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_experiment_config_sha256" CHECK (experiment_config_sha256 ~ '^[0-9a-f]{64}$');

-- P1:356 constraint dayu_platform.shadow_position_lots.ck_q17_portfolio_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_portfolio_sha256" CHECK (portfolio_sha256 ~ '^[0-9a-f]{64}$');

-- P1:357 constraint dayu_platform.shadow_position_lots.ck_q17_created_decision_batch_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_created_decision_batch_sha256" CHECK (created_decision_batch_sha256 IS NULL OR created_decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:358 constraint dayu_platform.shadow_position_lots.ck_q17_created_unit_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_created_unit_sha256" CHECK (created_unit_sha256 IS NULL OR created_unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:359 constraint dayu_platform.shadow_position_lots.ck_q17_created_effect_bundle_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_created_effect_bundle_sha256" CHECK (created_effect_bundle_sha256 IS NULL OR created_effect_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:360 constraint dayu_platform.shadow_position_lots.ck_q17_last_decision_batch_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_last_decision_batch_sha256" CHECK (last_decision_batch_sha256 IS NULL OR last_decision_batch_sha256 ~ '^[0-9a-f]{64}$');

-- P1:361 constraint dayu_platform.shadow_position_lots.ck_q17_last_unit_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_last_unit_sha256" CHECK (last_unit_sha256 IS NULL OR last_unit_sha256 ~ '^[0-9a-f]{64}$');

-- P1:362 constraint dayu_platform.shadow_position_lots.ck_q17_last_effect_bundle_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_last_effect_bundle_sha256" CHECK (last_effect_bundle_sha256 IS NULL OR last_effect_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:363 constraint dayu_platform.shadow_position_lots.ck_q17_creating_order_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_creating_order_sha256" CHECK (creating_order_sha256 IS NULL OR creating_order_sha256 ~ '^[0-9a-f]{64}$');

-- P1:364 constraint dayu_platform.shadow_position_lots.ck_q17_creating_fill_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_creating_fill_sha256" CHECK (creating_fill_sha256 IS NULL OR creating_fill_sha256 ~ '^[0-9a-f]{64}$');

-- P1:365 constraint dayu_platform.shadow_position_lots.ck_q17_lot_creation_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_lot_creation_sha256" CHECK (lot_creation_sha256 ~ '^[0-9a-f]{64}$');

-- P1:366 constraint dayu_platform.shadow_position_lots.ck_q17_projection_sha256
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_projection_sha256" CHECK (projection_sha256 ~ '^[0-9a-f]{64}$');

-- P1:367 constraint dayu_platform.shadow_position_lots.uq_lot_exact
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "uq_lot_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "lot_id", "security_id") NOT DEFERRABLE;

-- P1:368 constraint dayu_platform.shadow_position_lots.uq_lot_creation_exact
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "uq_lot_creation_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "lot_id", "security_id", "lot_creation_sha256") NOT DEFERRABLE;

-- P1:369 constraint dayu_platform.shadow_position_lots.uq_lot_projection
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "uq_lot_projection" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "lot_id", "security_id", "projection_sha256") NOT DEFERRABLE;

-- P1:370 constraint dayu_platform.shadow_position_lots.uq_lot_fill_exact
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "uq_lot_fill_exact" UNIQUE ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "created_decision_batch_id", "created_decision_batch_version", "created_decision_batch_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "created_unit_id", "created_unit_version", "created_unit_sha256", "created_candidate_id", "created_security_id", "created_execution_window_id", "creating_order_id", "creating_order_version", "creating_order_sha256", "creating_fill_id", "creating_fill_ordinal", "creating_fill_sha256", "lot_id", "security_id", "lot_creation_sha256") NOT DEFERRABLE;

-- P1:371 constraint dayu_platform.shadow_position_lots.ck_q17_inline_01
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_inline_01" CHECK (quantity > 0);

-- P1:372 constraint dayu_platform.shadow_position_lots.ck_q17_inline_02
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_inline_02" CHECK (unit_cost_minor >= 0);

-- P1:373 constraint dayu_platform.shadow_position_lots.ck_q17_inline_03
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_inline_03" CHECK (creation_origin IN ('OPENING','EXECUTION'));

-- P1:374 constraint dayu_platform.shadow_position_lots.ck_q17_settled_quantity_range
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_settled_quantity_range" CHECK (settled_quantity BETWEEN 0 AND quantity);

-- P1:375 constraint dayu_platform.shadow_position_lots.ck_q17_reserved_quantity_range
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "ck_q17_reserved_quantity_range" CHECK (reserved_quantity BETWEEN 0 AND settled_quantity);

-- P1:2088 constraint dayu_platform.shadow_cash_accounts.fk_shadow_cash_accounts_tenant_organizations
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "fk_shadow_cash_accounts_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2089 constraint dayu_platform.shadow_cash_accounts.fk_cash_portfolio
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ADD CONSTRAINT "fk_cash_portfolio" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") REFERENCES "dayu_platform"."shadow_portfolios" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2092 constraint dayu_platform.shadow_position_lots.fk_shadow_position_lots_tenant_organizations
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "fk_shadow_position_lots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2093 constraint dayu_platform.shadow_position_lots.fk_shadow_position_lots_security
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "fk_shadow_position_lots_security" FOREIGN KEY ("security_id") REFERENCES "dayu_platform"."securities" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2094 constraint dayu_platform.shadow_position_lots.fk_lot_portfolio
ALTER TABLE "dayu_platform"."shadow_position_lots" ADD CONSTRAINT "fk_lot_portfolio" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") REFERENCES "dayu_platform"."shadow_portfolios" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2392 constraint dayu_platform.shadow_projection_receipts.fk_projection_lot_creation
ALTER TABLE "dayu_platform"."shadow_projection_receipts" ADD CONSTRAINT "fk_projection_lot_creation" FOREIGN KEY ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "lot_id", "lot_security_id", "lot_creation_sha256") REFERENCES "dayu_platform"."shadow_position_lots" ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256", "lot_id", "security_id", "lot_creation_sha256") MATCH SIMPLE ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2593 explicit_index dayu_platform.ix_q16_portfolio_currency
CREATE INDEX "ix_q16_portfolio_currency" ON "dayu_platform"."shadow_cash_accounts" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "portfolio_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "currency" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST);

-- P1:2594 table_owner dayu_platform.shadow_cash_accounts
ALTER TABLE "dayu_platform"."shadow_cash_accounts" OWNER TO CURRENT_USER;

-- P1:2595 rls dayu_platform.shadow_cash_accounts
ALTER TABLE "dayu_platform"."shadow_cash_accounts" ENABLE ROW LEVEL SECURITY;

-- P1:2596 force_rls dayu_platform.shadow_cash_accounts
ALTER TABLE "dayu_platform"."shadow_cash_accounts" FORCE ROW LEVEL SECURITY;

-- P1:2597 policy dayu_platform.shadow_cash_accounts.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."shadow_cash_accounts" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2598 base_acl_reset dayu_platform.shadow_cash_accounts:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_cash_accounts" FROM PUBLIC;

-- P1:2599 base_acl_reset dayu_platform.shadow_cash_accounts:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_cash_accounts" FROM "dayu_platform_app";

-- P1:2600 base_acl_grant dayu_platform.shadow_cash_accounts:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."shadow_cash_accounts" TO "dayu_platform_app";

-- P1:2601 base_acl_reset dayu_platform.shadow_cash_accounts:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_cash_accounts" FROM "dayu_platform_audit";

-- P1:2602 base_acl_grant dayu_platform.shadow_cash_accounts:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."shadow_cash_accounts" TO "dayu_platform_audit";

-- P1:2603 explicit_index dayu_platform.ix_q17_portfolio_security_acquired
CREATE INDEX "ix_q17_portfolio_security_acquired" ON "dayu_platform"."shadow_position_lots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "portfolio_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "portfolio_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "security_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "acquired_market_date" "pg_catalog"."date_ops" ASC NULLS LAST);

-- P1:2604 table_owner dayu_platform.shadow_position_lots
ALTER TABLE "dayu_platform"."shadow_position_lots" OWNER TO CURRENT_USER;

-- P1:2605 rls dayu_platform.shadow_position_lots
ALTER TABLE "dayu_platform"."shadow_position_lots" ENABLE ROW LEVEL SECURITY;

-- P1:2606 force_rls dayu_platform.shadow_position_lots
ALTER TABLE "dayu_platform"."shadow_position_lots" FORCE ROW LEVEL SECURITY;

-- P1:2607 policy dayu_platform.shadow_position_lots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."shadow_position_lots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2608 base_acl_reset dayu_platform.shadow_position_lots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_position_lots" FROM PUBLIC;

-- P1:2609 base_acl_reset dayu_platform.shadow_position_lots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_position_lots" FROM "dayu_platform_app";

-- P1:2610 base_acl_grant dayu_platform.shadow_position_lots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."shadow_position_lots" TO "dayu_platform_app";

-- P1:2611 base_acl_reset dayu_platform.shadow_position_lots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."shadow_position_lots" FROM "dayu_platform_audit";

-- P1:2612 base_acl_grant dayu_platform.shadow_position_lots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."shadow_position_lots" TO "dayu_platform_audit";
