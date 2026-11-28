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

-- P1:10 table dayu_platform.quant_evidence_bundle_items
CREATE TABLE "dayu_platform"."quant_evidence_bundle_items" (
  "tenant_id" uuid NOT NULL,
  "evidence_bundle_id" uuid NOT NULL,
  "evidence_bundle_version" bigint NOT NULL,
  "evidence_bundle_sha256" char(64) NOT NULL,
  "item_ordinal" integer NOT NULL,
  "artifact_id" uuid NOT NULL,
  "artifact_version" bigint NOT NULL,
  "artifact_content_sha256" char(64) NOT NULL,
  "extraction_identity_bytes" bytea NOT NULL,
  "extraction_identity_sha256" char(64) NOT NULL,
  "evidence_at" timestamptz NOT NULL,
  "item_sha256" char(64) NOT NULL,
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

-- P1:168 constraint dayu_platform.quant_evidence_bundle_items.pk_quant_evidence_bundle_items
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "pk_quant_evidence_bundle_items" PRIMARY KEY ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "item_ordinal") NOT DEFERRABLE;

-- P1:169 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_evidence_bundle_sha256
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_evidence_bundle_sha256" CHECK (evidence_bundle_sha256 ~ '^[0-9a-f]{64}$');

-- P1:170 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_artifact_content_sha256
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_artifact_content_sha256" CHECK (artifact_content_sha256 ~ '^[0-9a-f]{64}$');

-- P1:171 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_extraction_identity_sha256
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_extraction_identity_sha256" CHECK (extraction_identity_sha256 ~ '^[0-9a-f]{64}$');

-- P1:172 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_item_sha256
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_item_sha256" CHECK (item_sha256 ~ '^[0-9a-f]{64}$');

-- P1:173 constraint dayu_platform.quant_evidence_bundle_items.uq_qebi_exact
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "uq_qebi_exact" UNIQUE ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256", "item_ordinal", "artifact_id", "artifact_version", "artifact_content_sha256", "item_sha256") NOT DEFERRABLE;

-- P1:174 constraint dayu_platform.quant_evidence_bundle_items.uq_qebi_extraction_digest
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "uq_qebi_extraction_digest" UNIQUE ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "artifact_id", "artifact_version", "extraction_identity_sha256") NOT DEFERRABLE;

-- P1:175 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_evidence_bundle_version
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_evidence_bundle_version" CHECK (evidence_bundle_version > 0);

-- P1:176 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_item_ordinal
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_item_ordinal" CHECK (item_ordinal >= 0);

-- P1:177 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_artifact_version
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_artifact_version" CHECK (artifact_version > 0);

-- P1:178 constraint dayu_platform.quant_evidence_bundle_items.ck_q08_extraction_identity_bytes
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "ck_q08_extraction_identity_bytes" CHECK (octet_length(extraction_identity_bytes) BETWEEN 1 AND 4096);

-- P1:2058 constraint dayu_platform.quant_evidence_bundles.fk_quant_evidence_bundles_tenant_organizations
ALTER TABLE "dayu_platform"."quant_evidence_bundles" ADD CONSTRAINT "fk_quant_evidence_bundles_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2059 constraint dayu_platform.quant_evidence_bundle_items.fk_quant_evidence_bundle_items_tenant_organizations
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "fk_quant_evidence_bundle_items_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2060 constraint dayu_platform.quant_evidence_bundle_items.fk_evidence_item_bundle
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "fk_evidence_item_bundle" FOREIGN KEY ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256") REFERENCES "dayu_platform"."quant_evidence_bundles" ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

-- P1:2061 constraint dayu_platform.quant_evidence_bundle_items.fk_evidence_item_artifact
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ADD CONSTRAINT "fk_evidence_item_artifact" FOREIGN KEY ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") REFERENCES "dayu_platform"."quant_artifacts" ("tenant_id", "artifact_id", "artifact_version", "artifact_content_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;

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

-- P1:2513 explicit_index dayu_platform.ix_quant_evidence_bundle_items_artifact
CREATE INDEX "ix_quant_evidence_bundle_items_artifact" ON "dayu_platform"."quant_evidence_bundle_items" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "artifact_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "artifact_version" "pg_catalog"."int8_ops" ASC NULLS LAST, "artifact_content_sha256" COLLATE "pg_catalog"."default" "pg_catalog"."bpchar_ops" ASC NULLS LAST);

-- P1:2514 table_owner dayu_platform.quant_evidence_bundle_items
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" OWNER TO CURRENT_USER;

-- P1:2515 rls dayu_platform.quant_evidence_bundle_items
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" ENABLE ROW LEVEL SECURITY;

-- P1:2516 force_rls dayu_platform.quant_evidence_bundle_items
ALTER TABLE "dayu_platform"."quant_evidence_bundle_items" FORCE ROW LEVEL SECURITY;

-- P1:2517 policy dayu_platform.quant_evidence_bundle_items.tenant_isolation
CREATE POLICY "tenant_isolation" ON "dayu_platform"."quant_evidence_bundle_items" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));

-- P1:2518 base_acl_reset dayu_platform.quant_evidence_bundle_items:PUBLIC
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_evidence_bundle_items" FROM PUBLIC;

-- P1:2519 base_acl_reset dayu_platform.quant_evidence_bundle_items:dayu_platform_app
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_evidence_bundle_items" FROM "dayu_platform_app";

-- P1:2520 base_acl_grant dayu_platform.quant_evidence_bundle_items:dayu_platform_app
GRANT SELECT ON TABLE "dayu_platform"."quant_evidence_bundle_items" TO "dayu_platform_app";

-- P1:2521 base_acl_reset dayu_platform.quant_evidence_bundle_items:dayu_platform_audit
REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."quant_evidence_bundle_items" FROM "dayu_platform_audit";

-- P1:2522 base_acl_grant dayu_platform.quant_evidence_bundle_items:dayu_platform_audit
GRANT SELECT ON TABLE "dayu_platform"."quant_evidence_bundle_items" TO "dayu_platform_audit";
