-- P1:1 role dayu_platform_function_owner
CREATE ROLE dayu_platform_function_owner NOLOGIN NOINHERIT NOBYPASSRLS;

-- P1:4 table dayu_platform.quant_artifacts
CREATE TABLE "dayu_platform"."quant_artifacts" (
  "tenant_id" uuid NOT NULL,
  "artifact_id" uuid NOT NULL,
  "artifact_version" bigint NOT NULL,
  "artifact_content_sha256" char(64) NOT NULL,
  "schema_name" varchar(96) NOT NULL,
  "schema_version" integer NOT NULL,
  "media_type" varchar(96) NOT NULL,
  "content_mode" varchar(16) NOT NULL,
  "inline_bytes" bytea NULL,
  "resource_reference_bytes" bytea NULL,
  "producer_receipt_schema_name" varchar(96) NOT NULL,
  "producer_receipt_schema_version" integer NOT NULL,
  "producer_receipt_bytes" bytea NOT NULL,
  "producer_receipt_sha256" char(64) NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:5 table dayu_platform.quant_data_snapshots
CREATE TABLE "dayu_platform"."quant_data_snapshots" (
  "tenant_id" uuid NOT NULL,
  "data_snapshot_id" uuid NOT NULL,
  "data_snapshot_version" bigint NOT NULL,
  "data_snapshot_sha256" char(64) NOT NULL,
  "artifact_id" uuid NOT NULL,
  "artifact_version" bigint NOT NULL,
  "artifact_content_sha256" char(64) NOT NULL,
  "as_of_at" timestamptz NOT NULL,
  "cutoff_at" timestamptz NOT NULL,
  "calendar_snapshot_sha256" char(64) NOT NULL,
  "timezone_name" varchar(64) NOT NULL,
  "corporate_action_policy_sha256" char(64) NOT NULL,
  "manifest_bytes" bytea NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:6 table dayu_platform.quant_market_event_snapshots
CREATE TABLE "dayu_platform"."quant_market_event_snapshots" (
  "tenant_id" uuid NOT NULL,
  "market_event_snapshot_id" uuid NOT NULL,
  "market_event_snapshot_version" bigint NOT NULL,
  "market_event_snapshot_sha256" char(64) NOT NULL,
  "artifact_id" uuid NOT NULL,
  "artifact_version" bigint NOT NULL,
  "artifact_content_sha256" char(64) NOT NULL,
  "as_of_at" timestamptz NOT NULL,
  "cutoff_at" timestamptz NOT NULL,
  "calendar_snapshot_sha256" char(64) NOT NULL,
  "event_policy_sha256" char(64) NOT NULL,
  "manifest_bytes" bytea NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:7 table dayu_platform.quant_input_snapshots
CREATE TABLE "dayu_platform"."quant_input_snapshots" (
  "tenant_id" uuid NOT NULL,
  "input_snapshot_id" uuid NOT NULL,
  "input_snapshot_version" bigint NOT NULL,
  "input_snapshot_sha256" char(64) NOT NULL,
  "data_snapshot_id" uuid NOT NULL,
  "data_snapshot_version" bigint NOT NULL,
  "data_snapshot_sha256" char(64) NOT NULL,
  "market_event_snapshot_id" uuid NOT NULL,
  "market_event_snapshot_version" bigint NOT NULL,
  "market_event_snapshot_sha256" char(64) NOT NULL,
  "input_schema_name" varchar(96) NOT NULL,
  "input_schema_version" integer NOT NULL,
  "manifest_bytes" bytea NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:8 table dayu_platform.quant_valuation_snapshots
CREATE TABLE "dayu_platform"."quant_valuation_snapshots" (
  "tenant_id" uuid NOT NULL,
  "valuation_snapshot_id" uuid NOT NULL,
  "valuation_snapshot_version" bigint NOT NULL,
  "valuation_snapshot_sha256" char(64) NOT NULL,
  "input_snapshot_id" uuid NOT NULL,
  "input_snapshot_version" bigint NOT NULL,
  "input_snapshot_sha256" char(64) NOT NULL,
  "market_event_snapshot_id" uuid NOT NULL,
  "market_event_snapshot_version" bigint NOT NULL,
  "market_event_snapshot_sha256" char(64) NOT NULL,
  "valuation_method" varchar(48) NOT NULL,
  "currency" char(3) NOT NULL,
  "values_bytes" bytea NOT NULL,
  "state" varchar(8) NOT NULL,
  "row_version" bigint NOT NULL,
  "created_at" timestamptz NOT NULL,
  "sealed_at" timestamptz NULL
);

-- P1:102 constraint dayu_platform.quant_artifacts.pk_quant_artifacts
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "pk_quant_artifacts" PRIMARY KEY ("tenant_id", "artifact_id", "artifact_version") NOT DEFERRABLE;

-- P1:103 constraint dayu_platform.quant_artifacts.ck_q02_artifact_content_sha256
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_artifact_content_sha256" CHECK (artifact_content_sha256 ~ '^[0-9a-f]{64}$');

-- P1:104 constraint dayu_platform.quant_artifacts.ck_q02_producer_receipt_sha256
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_producer_receipt_sha256" CHECK (producer_receipt_sha256 ~ '^[0-9a-f]{64}$');

-- P1:105 constraint dayu_platform.quant_artifacts.uq_quant_artifact_exact
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "uq_quant_artifact_exact" UNIQUE ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") NOT DEFERRABLE;

-- P1:106 constraint dayu_platform.quant_artifacts.uq_quant_artifact_sealed_typed
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "uq_quant_artifact_sealed_typed" UNIQUE ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256", "schema_name", "schema_version", "state") NOT DEFERRABLE;

-- P1:107 constraint dayu_platform.quant_artifacts.ck_q02_artifact_version
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_artifact_version" CHECK (artifact_version > 0);

-- P1:108 constraint dayu_platform.quant_artifacts.ck_q02_schema_version
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_schema_version" CHECK (schema_version > 0);

-- P1:109 constraint dayu_platform.quant_artifacts.ck_q02_content_mode
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_content_mode" CHECK (content_mode IN ('INLINE', 'RESOURCE_REF'));

-- P1:110 constraint dayu_platform.quant_artifacts.ck_quant_artifact_producer_receipt_schema_name_bytes
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_quant_artifact_producer_receipt_schema_name_bytes" CHECK (octet_length(convert_to(producer_receipt_schema_name,'UTF8')) BETWEEN 1 AND 96);

-- P1:111 constraint dayu_platform.quant_artifacts.ck_quant_artifact_producer_receipt_schema_version_positive
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_quant_artifact_producer_receipt_schema_version_positive" CHECK (producer_receipt_schema_version > 0);

-- P1:112 constraint dayu_platform.quant_artifacts.ck_quant_artifact_producer_receipt_bytes_nonempty
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_quant_artifact_producer_receipt_bytes_nonempty" CHECK (octet_length(producer_receipt_bytes) > 0);

-- P1:113 constraint dayu_platform.quant_artifacts.ck_q02_state
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_state" CHECK (state IN ('CREATED', 'VERIFIED', 'SEALED'));

-- P1:114 constraint dayu_platform.quant_artifacts.ck_q02_row_version
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_row_version" CHECK (row_version >= 0);

-- P1:115 constraint dayu_platform.quant_artifacts.ck_q02_payload_exact_one
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_payload_exact_one" CHECK ((inline_bytes IS NULL) <> (resource_reference_bytes IS NULL));

-- P1:116 constraint dayu_platform.quant_artifacts.ck_q02_seal_time
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "ck_q02_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:117 constraint dayu_platform.quant_data_snapshots.pk_quant_data_snapshots
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "pk_quant_data_snapshots" PRIMARY KEY ("tenant_id", "data_snapshot_id", "data_snapshot_version") NOT DEFERRABLE;

-- P1:118 constraint dayu_platform.quant_data_snapshots.ck_q03_data_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_data_snapshot_sha256" CHECK (data_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:119 constraint dayu_platform.quant_data_snapshots.ck_q03_artifact_content_sha256
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_artifact_content_sha256" CHECK (artifact_content_sha256 ~ '^[0-9a-f]{64}$');

-- P1:120 constraint dayu_platform.quant_data_snapshots.ck_q03_calendar_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_calendar_snapshot_sha256" CHECK (calendar_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:121 constraint dayu_platform.quant_data_snapshots.ck_q03_corporate_action_policy_sha256
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_corporate_action_policy_sha256" CHECK (corporate_action_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:122 constraint dayu_platform.quant_data_snapshots.uq_qds_exact
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "uq_qds_exact" UNIQUE ("tenant_id", "data_snapshot_id", "data_snapshot_version", "data_snapshot_sha256") NOT DEFERRABLE;

-- P1:123 constraint dayu_platform.quant_data_snapshots.ck_q03_data_snapshot_version
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_data_snapshot_version" CHECK (data_snapshot_version > 0);

-- P1:124 constraint dayu_platform.quant_data_snapshots.ck_q03_artifact_version
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_artifact_version" CHECK (artifact_version > 0);

-- P1:125 constraint dayu_platform.quant_data_snapshots.ck_q03_state
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_state" CHECK (state IN ('DRAFT', 'SEALED'));

-- P1:126 constraint dayu_platform.quant_data_snapshots.ck_q03_seal_time
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:127 constraint dayu_platform.quant_data_snapshots.ck_q03_cutoff_asof
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "ck_q03_cutoff_asof" CHECK (cutoff_at <= as_of_at);

-- P1:128 constraint dayu_platform.quant_market_event_snapshots.pk_quant_market_event_snapshots
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "pk_quant_market_event_snapshots" PRIMARY KEY ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version") NOT DEFERRABLE;

-- P1:129 constraint dayu_platform.quant_market_event_snapshots.ck_q04_market_event_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_market_event_snapshot_sha256" CHECK (market_event_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:130 constraint dayu_platform.quant_market_event_snapshots.ck_q04_artifact_content_sha256
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_artifact_content_sha256" CHECK (artifact_content_sha256 ~ '^[0-9a-f]{64}$');

-- P1:131 constraint dayu_platform.quant_market_event_snapshots.ck_q04_calendar_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_calendar_snapshot_sha256" CHECK (calendar_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:132 constraint dayu_platform.quant_market_event_snapshots.ck_q04_event_policy_sha256
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_event_policy_sha256" CHECK (event_policy_sha256 ~ '^[0-9a-f]{64}$');

-- P1:133 constraint dayu_platform.quant_market_event_snapshots.uq_qmes_exact
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "uq_qmes_exact" UNIQUE ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") NOT DEFERRABLE;

-- P1:134 constraint dayu_platform.quant_market_event_snapshots.ck_q04_market_event_snapshot_version
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_market_event_snapshot_version" CHECK (market_event_snapshot_version > 0);

-- P1:135 constraint dayu_platform.quant_market_event_snapshots.ck_q04_artifact_version
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_artifact_version" CHECK (artifact_version > 0);

-- P1:136 constraint dayu_platform.quant_market_event_snapshots.ck_q04_state
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_state" CHECK (state IN ('DRAFT', 'SEALED'));

-- P1:137 constraint dayu_platform.quant_market_event_snapshots.ck_q04_seal_time
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:138 constraint dayu_platform.quant_market_event_snapshots.ck_q04_cutoff_asof
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "ck_q04_cutoff_asof" CHECK (cutoff_at <= as_of_at);

-- P1:139 constraint dayu_platform.quant_input_snapshots.pk_quant_input_snapshots
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "pk_quant_input_snapshots" PRIMARY KEY ("tenant_id", "input_snapshot_id", "input_snapshot_version") NOT DEFERRABLE;

-- P1:140 constraint dayu_platform.quant_input_snapshots.ck_q05_input_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_input_snapshot_sha256" CHECK (input_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:141 constraint dayu_platform.quant_input_snapshots.ck_q05_data_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_data_snapshot_sha256" CHECK (data_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:142 constraint dayu_platform.quant_input_snapshots.ck_q05_market_event_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_market_event_snapshot_sha256" CHECK (market_event_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:143 constraint dayu_platform.quant_input_snapshots.uq_qis_exact
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "uq_qis_exact" UNIQUE ("tenant_id", "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256") NOT DEFERRABLE;

-- P1:144 constraint dayu_platform.quant_input_snapshots.ck_q05_input_snapshot_version
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_input_snapshot_version" CHECK (input_snapshot_version > 0);

-- P1:145 constraint dayu_platform.quant_input_snapshots.ck_q05_data_snapshot_version
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_data_snapshot_version" CHECK (data_snapshot_version > 0);

-- P1:146 constraint dayu_platform.quant_input_snapshots.ck_q05_market_event_snapshot_version
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_market_event_snapshot_version" CHECK (market_event_snapshot_version > 0);

-- P1:147 constraint dayu_platform.quant_input_snapshots.ck_q05_input_schema_version
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_input_schema_version" CHECK (input_schema_version > 0);

-- P1:148 constraint dayu_platform.quant_input_snapshots.ck_q05_state
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_state" CHECK (state IN ('DRAFT', 'SEALED'));

-- P1:149 constraint dayu_platform.quant_input_snapshots.ck_q05_seal_time
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "ck_q05_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:150 constraint dayu_platform.quant_valuation_snapshots.pk_quant_valuation_snapshots
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "pk_quant_valuation_snapshots" PRIMARY KEY ("tenant_id", "valuation_snapshot_id", "valuation_snapshot_version") NOT DEFERRABLE;

-- P1:151 constraint dayu_platform.quant_valuation_snapshots.ck_q06_valuation_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_valuation_snapshot_sha256" CHECK (valuation_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:152 constraint dayu_platform.quant_valuation_snapshots.ck_q06_input_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_input_snapshot_sha256" CHECK (input_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:153 constraint dayu_platform.quant_valuation_snapshots.ck_q06_market_event_snapshot_sha256
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_market_event_snapshot_sha256" CHECK (market_event_snapshot_sha256 ~ '^[0-9a-f]{64}$');

-- P1:154 constraint dayu_platform.quant_valuation_snapshots.uq_qvs_exact
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "uq_qvs_exact" UNIQUE ("tenant_id", "valuation_snapshot_id", "valuation_snapshot_version", "valuation_snapshot_sha256") NOT DEFERRABLE;

-- P1:155 constraint dayu_platform.quant_valuation_snapshots.ck_q06_valuation_snapshot_version
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_valuation_snapshot_version" CHECK (valuation_snapshot_version > 0);

-- P1:156 constraint dayu_platform.quant_valuation_snapshots.ck_q06_input_snapshot_version
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_input_snapshot_version" CHECK (input_snapshot_version > 0);

-- P1:157 constraint dayu_platform.quant_valuation_snapshots.ck_q06_market_event_snapshot_version
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_market_event_snapshot_version" CHECK (market_event_snapshot_version > 0);

-- P1:158 constraint dayu_platform.quant_valuation_snapshots.ck_q06_state
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_state" CHECK (state IN ('DRAFT', 'SEALED'));

-- P1:159 constraint dayu_platform.quant_valuation_snapshots.ck_q06_seal_time
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_seal_time" CHECK ((state = 'SEALED') = (sealed_at IS NOT NULL));

-- P1:160 constraint dayu_platform.quant_valuation_snapshots.ck_q06_currency_uppercase_ascii
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "ck_q06_currency_uppercase_ascii" CHECK (currency COLLATE "C" ~ '^[A-Z]{3}$');

-- P1:2047 constraint dayu_platform.quant_artifacts.fk_quant_artifacts_tenant_organizations
ALTER TABLE "dayu_platform"."quant_artifacts" ADD CONSTRAINT "fk_quant_artifacts_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2048 constraint dayu_platform.quant_data_snapshots.fk_quant_data_snapshots_tenant_organizations
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "fk_quant_data_snapshots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2049 constraint dayu_platform.quant_data_snapshots.fk_data_snapshot_artifact
ALTER TABLE "dayu_platform"."quant_data_snapshots" ADD CONSTRAINT "fk_data_snapshot_artifact" FOREIGN KEY ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") REFERENCES "dayu_platform"."quant_artifacts" ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2050 constraint dayu_platform.quant_market_event_snapshots.fk_quant_market_event_snapshots_tenant_organizations
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "fk_quant_market_event_snapshots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2051 constraint dayu_platform.quant_market_event_snapshots.fk_market_event_snapshot_artifact
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ADD CONSTRAINT "fk_market_event_snapshot_artifact" FOREIGN KEY ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") REFERENCES "dayu_platform"."quant_artifacts" ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2052 constraint dayu_platform.quant_input_snapshots.fk_quant_input_snapshots_tenant_organizations
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "fk_quant_input_snapshots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2053 constraint dayu_platform.quant_input_snapshots.fk_input_snapshot_data
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "fk_input_snapshot_data" FOREIGN KEY ("tenant_id", "data_snapshot_id", "data_snapshot_version", "data_snapshot_sha256") REFERENCES "dayu_platform"."quant_data_snapshots" ("tenant_id", "data_snapshot_id", "data_snapshot_version", "data_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2054 constraint dayu_platform.quant_input_snapshots.fk_input_snapshot_market_event
ALTER TABLE "dayu_platform"."quant_input_snapshots" ADD CONSTRAINT "fk_input_snapshot_market_event" FOREIGN KEY ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") REFERENCES "dayu_platform"."quant_market_event_snapshots" ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2055 constraint dayu_platform.quant_valuation_snapshots.fk_quant_valuation_snapshots_tenant_organizations
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "fk_quant_valuation_snapshots_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2056 constraint dayu_platform.quant_valuation_snapshots.fk_valuation_snapshot_input
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "fk_valuation_snapshot_input" FOREIGN KEY ("tenant_id", "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256") REFERENCES "dayu_platform"."quant_input_snapshots" ("tenant_id", "input_snapshot_id", "input_snapshot_version", "input_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2057 constraint dayu_platform.quant_valuation_snapshots.fk_valuation_snapshot_market_event
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ADD CONSTRAINT "fk_valuation_snapshot_market_event" FOREIGN KEY ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") REFERENCES "dayu_platform"."quant_market_event_snapshots" ("tenant_id", "market_event_snapshot_id", "market_event_snapshot_version", "market_event_snapshot_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2452 explicit_index dayu_platform.ix_quant_artifacts_content
CREATE INDEX "ix_quant_artifacts_content" ON "dayu_platform"."quant_artifacts" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "artifact_content_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST);

-- P1:2453 table_owner dayu_platform.quant_artifacts
ALTER TABLE "dayu_platform"."quant_artifacts" OWNER TO CURRENT_USER;

-- P1:2454 rls dayu_platform.quant_artifacts
ALTER TABLE "dayu_platform"."quant_artifacts" ENABLE ROW LEVEL SECURITY;

-- P1:2455 force_rls dayu_platform.quant_artifacts
ALTER TABLE "dayu_platform"."quant_artifacts" FORCE ROW LEVEL SECURITY;

-- P1:2456 policy dayu_platform.quant_artifacts.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_artifacts" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2457 base_acl_reset dayu_platform.quant_artifacts:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_artifacts" FROM PUBLIC;

-- P1:2458 base_acl_reset dayu_platform.quant_artifacts:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_artifacts" FROM "dayu_platform_app";

-- P1:2459 base_acl_grant dayu_platform.quant_artifacts:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_artifacts" TO "dayu_platform_app";

-- P1:2460 base_acl_reset dayu_platform.quant_artifacts:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_artifacts" FROM "dayu_platform_audit";

-- P1:2461 base_acl_grant dayu_platform.quant_artifacts:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_artifacts" TO "dayu_platform_audit";

-- P1:2462 explicit_index dayu_platform.ix_quant_data_snapshots_asof
CREATE INDEX "ix_quant_data_snapshots_asof" ON "dayu_platform"."quant_data_snapshots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "as_of_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST, "cutoff_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST);

-- P1:2463 table_owner dayu_platform.quant_data_snapshots
ALTER TABLE "dayu_platform"."quant_data_snapshots" OWNER TO CURRENT_USER;

-- P1:2464 rls dayu_platform.quant_data_snapshots
ALTER TABLE "dayu_platform"."quant_data_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2465 force_rls dayu_platform.quant_data_snapshots
ALTER TABLE "dayu_platform"."quant_data_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2466 policy dayu_platform.quant_data_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_data_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2467 base_acl_reset dayu_platform.quant_data_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_data_snapshots" FROM PUBLIC;

-- P1:2468 base_acl_reset dayu_platform.quant_data_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_data_snapshots" FROM "dayu_platform_app";

-- P1:2469 base_acl_grant dayu_platform.quant_data_snapshots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_data_snapshots" TO "dayu_platform_app";

-- P1:2470 base_acl_reset dayu_platform.quant_data_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_data_snapshots" FROM "dayu_platform_audit";

-- P1:2471 base_acl_grant dayu_platform.quant_data_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_data_snapshots" TO "dayu_platform_audit";

-- P1:2472 explicit_index dayu_platform.ix_quant_market_event_snapshots_asof
CREATE INDEX "ix_quant_market_event_snapshots_asof" ON "dayu_platform"."quant_market_event_snapshots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "as_of_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST, "cutoff_at" "pg_catalog"."timestamptz_ops" ASC NULLS LAST);

-- P1:2473 table_owner dayu_platform.quant_market_event_snapshots
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" OWNER TO CURRENT_USER;

-- P1:2474 rls dayu_platform.quant_market_event_snapshots
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2475 force_rls dayu_platform.quant_market_event_snapshots
ALTER TABLE "dayu_platform"."quant_market_event_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2476 policy dayu_platform.quant_market_event_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_market_event_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2477 base_acl_reset dayu_platform.quant_market_event_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_market_event_snapshots" FROM PUBLIC;

-- P1:2478 base_acl_reset dayu_platform.quant_market_event_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_market_event_snapshots" FROM "dayu_platform_app";

-- P1:2479 base_acl_grant dayu_platform.quant_market_event_snapshots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_market_event_snapshots" TO "dayu_platform_app";

-- P1:2480 base_acl_reset dayu_platform.quant_market_event_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_market_event_snapshots" FROM "dayu_platform_audit";

-- P1:2481 base_acl_grant dayu_platform.quant_market_event_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_market_event_snapshots" TO "dayu_platform_audit";

-- P1:2482 explicit_index dayu_platform.ix_quant_input_snapshots_data
CREATE INDEX "ix_quant_input_snapshots_data" ON "dayu_platform"."quant_input_snapshots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "data_snapshot_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "data_snapshot_version" "pg_catalog"."int8_ops" ASC NULLS LAST);

-- P1:2483 explicit_index dayu_platform.ix_quant_input_snapshots_event
CREATE INDEX "ix_quant_input_snapshots_event" ON "dayu_platform"."quant_input_snapshots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "market_event_snapshot_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "market_event_snapshot_version" "pg_catalog"."int8_ops" ASC NULLS LAST);

-- P1:2484 table_owner dayu_platform.quant_input_snapshots
ALTER TABLE "dayu_platform"."quant_input_snapshots" OWNER TO CURRENT_USER;

-- P1:2485 rls dayu_platform.quant_input_snapshots
ALTER TABLE "dayu_platform"."quant_input_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2486 force_rls dayu_platform.quant_input_snapshots
ALTER TABLE "dayu_platform"."quant_input_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2487 policy dayu_platform.quant_input_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_input_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2488 base_acl_reset dayu_platform.quant_input_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_input_snapshots" FROM PUBLIC;

-- P1:2489 base_acl_reset dayu_platform.quant_input_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_input_snapshots" FROM "dayu_platform_app";

-- P1:2490 base_acl_grant dayu_platform.quant_input_snapshots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_input_snapshots" TO "dayu_platform_app";

-- P1:2491 base_acl_reset dayu_platform.quant_input_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_input_snapshots" FROM "dayu_platform_audit";

-- P1:2492 base_acl_grant dayu_platform.quant_input_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_input_snapshots" TO "dayu_platform_audit";

-- P1:2493 explicit_index dayu_platform.ix_quant_valuation_snapshots_input
CREATE INDEX "ix_quant_valuation_snapshots_input" ON "dayu_platform"."quant_valuation_snapshots" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "input_snapshot_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "input_snapshot_version" "pg_catalog"."int8_ops" ASC NULLS LAST);

-- P1:2494 table_owner dayu_platform.quant_valuation_snapshots
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" OWNER TO CURRENT_USER;

-- P1:2495 rls dayu_platform.quant_valuation_snapshots
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" ENABLE ROW LEVEL SECURITY;

-- P1:2496 force_rls dayu_platform.quant_valuation_snapshots
ALTER TABLE "dayu_platform"."quant_valuation_snapshots" FORCE ROW LEVEL SECURITY;

-- P1:2497 policy dayu_platform.quant_valuation_snapshots.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_valuation_snapshots" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2498 base_acl_reset dayu_platform.quant_valuation_snapshots:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_valuation_snapshots" FROM PUBLIC;

-- P1:2499 base_acl_reset dayu_platform.quant_valuation_snapshots:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_valuation_snapshots" FROM "dayu_platform_app";

-- P1:2500 base_acl_grant dayu_platform.quant_valuation_snapshots:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_valuation_snapshots" TO "dayu_platform_app";

-- P1:2501 base_acl_reset dayu_platform.quant_valuation_snapshots:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_valuation_snapshots" FROM "dayu_platform_audit";

-- P1:2502 base_acl_grant dayu_platform.quant_valuation_snapshots:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_valuation_snapshots" TO "dayu_platform_audit";
