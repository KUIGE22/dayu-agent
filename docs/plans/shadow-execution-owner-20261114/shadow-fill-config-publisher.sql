-- 隔离 FILL 配置发行路径。审批由独立部署身份写入，发行者仅能提交获批字节。
DO $install$
BEGIN
    IF EXISTS (SELECT 1 FROM dayu_platform.quant_artifacts
               WHERE schema_name='investment.shadow-fill-simulation-config') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_FILL_PUBLICATION_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE ROLE dayu_shadow_fill_artifact_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform,dayu_shadow_execution TO dayu_shadow_fill_artifact_writer;
CREATE POLICY shadow_fill_artifact_writer_read ON dayu_platform.quant_artifacts
FOR SELECT TO dayu_shadow_fill_artifact_writer
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       AND schema_name='investment.shadow-fill-simulation-config');
CREATE POLICY shadow_fill_artifact_writer_insert ON dayu_platform.quant_artifacts
FOR INSERT TO dayu_shadow_fill_artifact_writer
WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
            AND schema_name='investment.shadow-fill-simulation-config');
CREATE POLICY shadow_fill_artifact_writer_update ON dayu_platform.quant_artifacts
FOR UPDATE TO dayu_shadow_fill_artifact_writer
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       AND schema_name='investment.shadow-fill-simulation-config')
WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
            AND schema_name='investment.shadow-fill-simulation-config');
GRANT INSERT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
              media_type,content_mode,inline_bytes,producer_receipt_schema_name,producer_receipt_schema_version,
              producer_receipt_bytes,producer_receipt_sha256,state,row_version,created_at),
      UPDATE (state,row_version,sealed_at),
      SELECT (tenant_id,artifact_id,artifact_version,state,row_version)
ON dayu_platform.quant_artifacts TO dayu_shadow_fill_artifact_writer;
GRANT SELECT (row_version,created_at,sealed_at)
ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._assert_shadow_fill_publisher_v1(p_tenant uuid,p_login name,p_login_oid oid)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM pg_catalog.current_setting('app.tenant_id',true)
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'dayu_shadow_fill_publisher'
       OR pg_catalog.current_setting('transaction_isolation')<>'read committed'
       OR pg_catalog.pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_roles s
           JOIN pg_catalog.pg_auth_members m ON m.member=s.oid
           WHERE s.rolname=SESSION_USER AND s.rolname=p_login AND s.oid=p_login_oid AND s.rolcanlogin
             AND NOT (s.rolsuper OR s.rolcreaterole OR s.rolcreatedb OR s.rolreplication OR s.rolbypassrls)
             AND m.roleid='dayu_shadow_fill_publisher'::regrole
             AND m.set_option AND NOT (m.inherit_option OR m.admin_option)
             AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members other
                             WHERE other.member=s.oid AND other.roleid<>m.roleid)
             AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members upstream WHERE upstream.member=m.roleid)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_FILL_PUBLISHER_AUTHORIZATION_DENIED';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._shadow_fill_release_for_bytes_v1(
    p_tenant uuid,p_artifact uuid,p_version bigint,p_bytes bytea
) RETURNS dayu_fill_source.release_approvals_v1
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_source,dayu_platform,pg_temp SET row_security=on
AS $body$
DECLARE
    doc json;
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
BEGIN
    SELECT * INTO STRICT approved FROM dayu_fill_source.release_approvals_v1 a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version)=(p_tenant,p_artifact,p_version)
      AND a.config_hash=dayu_platform._economic_hash_v1_internal('DAYU_FILL_PRODUCER_CONFIG_V1',p_bytes);
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(p_bytes);
    IF ROW((doc->'tenant_id')::jsonb,(doc->'producer'->'rule_version')::jsonb,
           (doc->'config_version')::jsonb,(doc->'producer'->'body_sha256')::jsonb)
       IS DISTINCT FROM ROW(pg_catalog.to_jsonb(p_tenant),pg_catalog.to_jsonb(approved.producer_rule_version),
                            pg_catalog.to_jsonb(approved.config_version),
                            pg_catalog.to_jsonb(approved.config_body_sha256::text)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_INVALID';
    END IF;
    RETURN approved;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_INVALID';
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._shadow_fill_config_receipt_v1(
    p_release dayu_fill_source.release_approvals_v1,p_content_sha char(64)
) RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on
AS $body$
    SELECT dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object(
            'schema_name','investment.shadow-fill-simulation-config-receipt','schema_version',1),
        'tenant_id',p_release.tenant_id,
        'profile',pg_catalog.json_build_object('profile_name','SHADOW_FILL_CONFIG_V1','profile_version',1,
            'profile_binding_sha256',p_release.issuer_profile_sha256::text,
            'producer_configuration_sha256',p_release.config_hash::text),
        'artifact',pg_catalog.json_build_object('tenant_id',p_release.tenant_id,'artifact_id',p_release.artifact_id,
            'artifact_version',p_release.artifact_version,'artifact_content_sha256',p_content_sha::text,
            'schema_name','investment.shadow-fill-simulation-config','schema_version',1,'state','SEALED'),
        'producer_body_sha256',p_release.config_body_sha256::text,'config_hash',p_release.config_hash::text),1)
$body$;

CREATE FUNCTION dayu_shadow_execution._guard_shadow_fill_config_artifact_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_source,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
    expected_receipt bytea;
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.schema_name='investment.shadow-fill-simulation-config' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_ARTIFACT_IMMUTABLE';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='UPDATE' AND OLD.schema_name='investment.shadow-fill-simulation-config' THEN
        IF (OLD.state,OLD.row_version,NEW.state,NEW.row_version) NOT IN
                (('CREATED',0,'VERIFIED',1),('VERIFIED',1,'SEALED',2))
           OR (pg_catalog.to_jsonb(OLD)-ARRAY['state','row_version','sealed_at'])
              IS DISTINCT FROM (pg_catalog.to_jsonb(NEW)-ARRAY['state','row_version','sealed_at'])
           OR NEW.sealed_at IS DISTINCT FROM (CASE WHEN NEW.state='SEALED' THEN NEW.created_at END) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_ARTIFACT_IMMUTABLE';
        END IF;
    ELSIF NEW.schema_name<>'investment.shadow-fill-simulation-config' THEN
        RETURN NEW;
    ELSIF TG_OP<>'INSERT' OR (NEW.state,NEW.row_version) IS DISTINCT FROM ('CREATED'::varchar,0::bigint)
          OR NEW.sealed_at IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_ARTIFACT_IMMUTABLE';
    END IF;

    approved:=dayu_shadow_execution._shadow_fill_release_for_bytes_v1(
        NEW.tenant_id,NEW.artifact_id,NEW.artifact_version,NEW.inline_bytes);
    PERFORM dayu_shadow_execution._assert_shadow_fill_publisher_v1(
        NEW.tenant_id,approved.publisher_login,approved.publisher_login_oid);
    expected_receipt:=dayu_shadow_execution._shadow_fill_config_receipt_v1(approved,NEW.artifact_content_sha256);
    IF (NEW.schema_version,NEW.media_type,NEW.content_mode,NEW.producer_receipt_schema_name,
        NEW.producer_receipt_schema_version) IS DISTINCT FROM
       (1,'application/json'::varchar,'INLINE'::varchar,'investment.shadow-fill-simulation-config-receipt'::varchar,1)
       OR NEW.artifact_content_sha256::text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(NEW.inline_bytes),'hex')
       OR NEW.producer_receipt_bytes IS DISTINCT FROM expected_receipt
       OR NEW.producer_receipt_sha256::text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(expected_receipt),'hex') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_INVALID';
    END IF;
    RETURN NEW;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._verify_shadow_fill_config_origin_v1(
    p_tenant uuid,p_artifact uuid,p_artifact_version bigint,p_artifact_sha char(64),p_receipt_sha char(64),
    p_rule_version bigint,p_body_sha char(64),p_config_version bigint,p_config_hash char(64),p_issuer_profile_sha char(64)
) RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_source,dayu_platform,pg_temp SET row_security=on
AS $body$
    SELECT EXISTS (
        SELECT 1 FROM dayu_fill_source.release_approvals_v1 r
        JOIN dayu_platform.quant_artifacts a USING (tenant_id,artifact_id,artifact_version)
        WHERE (r.tenant_id,r.producer_rule_version,r.config_version,r.artifact_id,r.artifact_version,
               r.config_body_sha256,r.config_hash,r.issuer_profile_sha256)
            = (p_tenant,p_rule_version,p_config_version,p_artifact,p_artifact_version,p_body_sha,
               p_config_hash,p_issuer_profile_sha)
          AND a.state='SEALED' AND a.row_version=2 AND a.sealed_at=a.created_at
          AND a.schema_name='investment.shadow-fill-simulation-config' AND a.schema_version=1
          AND a.artifact_content_sha256=p_artifact_sha AND a.producer_receipt_sha256=p_receipt_sha
          AND a.producer_receipt_bytes=dayu_shadow_execution._shadow_fill_config_receipt_v1(r,p_artifact_sha)
    )
$body$;

CREATE FUNCTION dayu_shadow_execution._write_shadow_fill_config_artifact_v1(
    p_tenant uuid,p_artifact uuid,p_artifact_version bigint,p_config_bytes bytea,
    p_content_sha char(64),p_receipt bytea,p_receipt_sha char(64)
) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stamp timestamptz:=pg_catalog.clock_timestamp();
BEGIN
    INSERT INTO dayu_platform.quant_artifacts (
        tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,media_type,
        content_mode,inline_bytes,producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_bytes,
        producer_receipt_sha256,state,row_version,created_at
    ) VALUES (
        p_tenant,p_artifact,p_artifact_version,p_content_sha,'investment.shadow-fill-simulation-config',1,'application/json',
        'INLINE',p_config_bytes,'investment.shadow-fill-simulation-config-receipt',1,p_receipt,p_receipt_sha,'CREATED',0,stamp
    ) ON CONFLICT ON CONSTRAINT pk_quant_artifacts DO NOTHING;
    IF NOT FOUND THEN RETURN; END IF;
    UPDATE dayu_platform.quant_artifacts
    SET state='VERIFIED',row_version=1
    WHERE (tenant_id,artifact_id,artifact_version,state,row_version)=(p_tenant,p_artifact,p_artifact_version,'CREATED',0);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_RETRY'; END IF;
    UPDATE dayu_platform.quant_artifacts
    SET state='SEALED',row_version=2,sealed_at=stamp
    WHERE (tenant_id,artifact_id,artifact_version,state,row_version)=(p_tenant,p_artifact,p_artifact_version,'VERIFIED',1);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_RETRY'; END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.publish_shadow_fill_config_v1(
    p_tenant uuid,p_artifact uuid,p_artifact_version bigint,p_config_bytes bytea
) RETURNS dayu_fill_control.producer_config_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_source,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
    content_sha char(64);
    receipt bytea;
    receipt_sha char(64);
BEGIN
    -- 先确认会话身份，再从持久审批读租户、版本和确切可发行字节。
    PERFORM dayu_shadow_execution._assert_shadow_fill_publisher_v1(
        p_tenant,SESSION_USER,(SESSION_USER::regrole)::oid);
    PERFORM dayu_fill_control._lock_fill_config_tenant_v1(p_tenant,false);
    approved:=dayu_shadow_execution._shadow_fill_release_for_bytes_v1(p_tenant,p_artifact,p_artifact_version,p_config_bytes);
    PERFORM dayu_shadow_execution._assert_shadow_fill_publisher_v1(
        p_tenant,approved.publisher_login,approved.publisher_login_oid);
    content_sha:=pg_catalog.encode(pg_catalog.sha256(p_config_bytes),'hex');
    receipt:=dayu_shadow_execution._shadow_fill_config_receipt_v1(approved,content_sha);
    receipt_sha:=pg_catalog.encode(pg_catalog.sha256(receipt),'hex');
    PERFORM dayu_shadow_execution._write_shadow_fill_config_artifact_v1(
        p_tenant,p_artifact,p_artifact_version,p_config_bytes,content_sha,receipt,receipt_sha);
    IF NOT dayu_shadow_execution._verify_shadow_fill_config_origin_v1(
        p_tenant,p_artifact,p_artifact_version,content_sha,receipt_sha,approved.producer_rule_version,
        approved.config_body_sha256,approved.config_version,approved.config_hash,approved.issuer_profile_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_INVALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM dayu_platform.quant_artifacts a
        WHERE (a.tenant_id,a.artifact_id,a.artifact_version)=(p_tenant,p_artifact,p_artifact_version)
          AND a.inline_bytes=p_config_bytes AND a.producer_receipt_bytes=receipt
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_INVALID';
    END IF;
    RETURN dayu_fill_control._publish_fill_config_v1(p_tenant,approved.producer_rule_version,approved.config_version,
        p_artifact,p_artifact_version,content_sha,receipt_sha,approved.config_body_sha256);
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.activate_shadow_fill_config_v1(
    p_tenant uuid,p_rule bigint,p_config bigint,p_current_rule bigint,p_current_config bigint,p_row_version bigint
) RETURNS dayu_fill_control.producer_config_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_source,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
BEGIN
    PERFORM dayu_shadow_execution._assert_shadow_fill_publisher_v1(
        p_tenant,SESSION_USER,(SESSION_USER::regrole)::oid);
    PERFORM dayu_fill_control._lock_fill_config_tenant_v1(p_tenant,false);
    SELECT * INTO STRICT approved FROM dayu_fill_source.release_approvals_v1 a
    WHERE (a.tenant_id,a.producer_rule_version,a.config_version)=(p_tenant,p_rule,p_config);
    PERFORM dayu_shadow_execution._assert_shadow_fill_publisher_v1(
        p_tenant,approved.publisher_login,approved.publisher_login_oid);
    RETURN dayu_fill_control._activate_fill_config_v1(p_tenant,p_rule,p_config,p_current_rule,p_current_config,p_row_version);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_CONFIG_PUBLICATION_INVALID';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._assert_shadow_fill_publisher_v1(uuid,name,oid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._shadow_fill_release_for_bytes_v1(uuid,uuid,bigint,bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._shadow_fill_config_receipt_v1(dayu_fill_source.release_approvals_v1,char(64)) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._guard_shadow_fill_config_artifact_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._verify_shadow_fill_config_origin_v1(uuid,uuid,bigint,char(64),char(64),bigint,char(64),bigint,char(64),char(64)) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._write_shadow_fill_config_artifact_v1(uuid,uuid,bigint,bytea,char(64),bytea,char(64))
    OWNER TO dayu_shadow_fill_artifact_writer;
ALTER FUNCTION dayu_shadow_execution.publish_shadow_fill_config_v1(uuid,uuid,bigint,bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution.activate_shadow_fill_config_v1(uuid,bigint,bigint,bigint,bigint,bigint) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_shadow_fill_publisher_v1(uuid,name,oid),
    dayu_shadow_execution._shadow_fill_release_for_bytes_v1(uuid,uuid,bigint,bytea),
    dayu_shadow_execution._shadow_fill_config_receipt_v1(dayu_fill_source.release_approvals_v1,char(64)),
    dayu_shadow_execution._guard_shadow_fill_config_artifact_v1(),
    dayu_shadow_execution._verify_shadow_fill_config_origin_v1(uuid,uuid,bigint,char(64),char(64),bigint,char(64),bigint,char(64),char(64)),
    dayu_shadow_execution._write_shadow_fill_config_artifact_v1(uuid,uuid,bigint,bytea,char(64),bytea,char(64)),
    dayu_shadow_execution.publish_shadow_fill_config_v1(uuid,uuid,bigint,bytea),
    dayu_shadow_execution.activate_shadow_fill_config_v1(uuid,bigint,bigint,bigint,bigint,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution._write_shadow_fill_config_artifact_v1(
    uuid,uuid,bigint,bytea,char(64),bytea,char(64)) TO dayu_platform_function_owner;

CREATE TRIGGER guard_shadow_fill_config_artifact_v1 BEFORE INSERT OR UPDATE OR DELETE ON dayu_platform.quant_artifacts
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._guard_shadow_fill_config_artifact_v1();
ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER guard_shadow_fill_config_artifact_v1;

GRANT USAGE ON SCHEMA dayu_shadow_execution,dayu_fill_control TO dayu_shadow_fill_publisher;
GRANT USAGE ON TYPE dayu_fill_control.producer_config_v1 TO dayu_shadow_fill_publisher;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.publish_shadow_fill_config_v1(uuid,uuid,bigint,bytea),
    dayu_shadow_execution.activate_shadow_fill_config_v1(uuid,bigint,bigint,bigint,bigint,bigint)
TO dayu_shadow_fill_publisher;
