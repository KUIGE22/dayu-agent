-- 部署身份独立批准某一配置下的确切来源字节。运行角色只读自己的租户。
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_FILL_RELEASE_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE TABLE dayu_fill_source.source_approvals_v1 (
    tenant_id uuid NOT NULL,
    config_hash char(64) NOT NULL CHECK (config_hash COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    artifact_id uuid NOT NULL,
    artifact_version bigint NOT NULL CHECK (artifact_version>0),
    artifact_content_sha256 char(64) NOT NULL CHECK (artifact_content_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    schema_name varchar(96) NOT NULL,
    schema_version integer NOT NULL CHECK (schema_version>0),
    artifact_state varchar(8) GENERATED ALWAYS AS ('SEALED'::varchar(8)) STORED,
    producer_receipt_schema_name varchar(96) NOT NULL,
    producer_receipt_schema_version integer NOT NULL CHECK (producer_receipt_schema_version>0),
    producer_receipt_sha256 char(64) NOT NULL CHECK (producer_receipt_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    inline_bytes_sha256 char(64) NOT NULL CHECK (inline_bytes_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,config_hash,artifact_id,artifact_version),
    FOREIGN KEY (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,artifact_state)
        REFERENCES dayu_platform.quant_artifacts (
            tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_fill_source.source_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_fill_source.source_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY source_approval_tenant_read ON dayu_fill_source.source_approvals_v1
FOR SELECT TO dayu_platform_function_owner
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON TABLE dayu_fill_source.source_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT SELECT ON TABLE dayu_fill_source.source_approvals_v1 TO dayu_platform_function_owner;

CREATE TRIGGER source_approval_deny_change BEFORE UPDATE OR DELETE ON dayu_fill_source.source_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
CREATE TRIGGER source_approval_deny_truncate BEFORE TRUNCATE ON dayu_fill_source.source_approvals_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
ALTER TABLE dayu_fill_source.source_approvals_v1 ENABLE ALWAYS TRIGGER source_approval_deny_change;
ALTER TABLE dayu_fill_source.source_approvals_v1 ENABLE ALWAYS TRIGGER source_approval_deny_truncate;

CREATE FUNCTION dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
    p_tenant uuid,p_source json,p_approving_config_sha char(64)
) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_source,dayu_platform,pg_temp SET row_security=on
AS $body$
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(p_source);
    IF p_source->>'tenant_id' IS DISTINCT FROM p_tenant::text OR NOT EXISTS (
        SELECT 1 FROM dayu_fill_source.source_approvals_v1 a
        JOIN dayu_platform.quant_artifacts q USING (tenant_id,artifact_id,artifact_version,
            artifact_content_sha256,schema_name,schema_version,producer_receipt_schema_name,
            producer_receipt_schema_version,producer_receipt_sha256)
        JOIN dayu_fill_source.release_approvals_v1 r USING (tenant_id,config_hash)
        WHERE (a.tenant_id,a.config_hash,a.artifact_id,a.artifact_version,a.artifact_content_sha256,
               a.schema_name,a.schema_version,a.producer_receipt_schema_name,a.producer_receipt_schema_version,
               a.producer_receipt_sha256)
            = (p_tenant,p_approving_config_sha,(p_source->>'artifact_id')::uuid,
               (p_source->>'artifact_version')::bigint,p_source->>'artifact_content_sha256',
               p_source->>'schema_name',(p_source->>'schema_version')::integer,p_source->>'producer_receipt_schema_name',
               (p_source->>'producer_receipt_schema_version')::integer,p_source->>'producer_receipt_sha256')
          AND q.state='SEALED' AND q.content_mode='INLINE'
          AND pg_catalog.encode(pg_catalog.sha256(q.inline_bytes),'hex')=a.inline_bytes_sha256::text
          AND pg_catalog.encode(pg_catalog.sha256(q.producer_receipt_bytes),'hex')=a.producer_receipt_sha256::text
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_APPROVAL_INVALID';
    END IF;
END;
$body$;
ALTER FUNCTION dayu_shadow_execution._assert_shadow_fill_source_approval_v1(uuid,json,char(64))
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_shadow_fill_source_approval_v1(uuid,json,char(64))
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
