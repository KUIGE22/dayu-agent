-- 隔离候选。依赖原 v6 请求、Q02 配置字节读取器及受信发布证明。
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_FILL_CONFIG_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE SCHEMA dayu_fill_control AUTHORIZATION CURRENT_USER;
REVOKE ALL ON SCHEMA dayu_fill_control FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_fill_control TO dayu_platform_function_owner;

CREATE TABLE dayu_fill_control.producer_config_v1 (
    tenant_id uuid NOT NULL,
    producer_rule_version bigint NOT NULL CHECK (producer_rule_version>0),
    config_version bigint NOT NULL CHECK (config_version>0),
    config_artifact_id uuid NOT NULL,
    config_artifact_version bigint NOT NULL CHECK (config_artifact_version>0),
    config_artifact_content_sha256 char(64) NOT NULL CHECK (config_artifact_content_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    config_schema_name varchar(96) NOT NULL CHECK (config_schema_name='investment.shadow-fill-simulation-config'),
    config_schema_version integer NOT NULL CHECK (config_schema_version=1),
    config_artifact_state varchar(8) NOT NULL CHECK (config_artifact_state='SEALED'),
    producer_receipt_schema_name varchar(96) NOT NULL CHECK (producer_receipt_schema_name='investment.shadow-fill-simulation-config-receipt'),
    producer_receipt_schema_version integer NOT NULL CHECK (producer_receipt_schema_version=1),
    producer_receipt_sha256 char(64) NOT NULL CHECK (producer_receipt_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    producer_body_sha256 char(64) NOT NULL CHECK (producer_body_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    config_hash char(64) NOT NULL CHECK (config_hash COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    is_current boolean NOT NULL,
    row_version bigint NOT NULL CHECK (row_version>=0),
    created_at timestamptz NOT NULL CHECK (pg_catalog.isfinite(created_at)),
    retired_at timestamptz CHECK (retired_at IS NULL OR (pg_catalog.isfinite(retired_at) AND retired_at>=created_at)),
    PRIMARY KEY (tenant_id,producer_rule_version,config_version),
    UNIQUE (tenant_id,producer_rule_version,config_version,config_hash),
    CHECK (NOT is_current OR retired_at IS NULL),
    FOREIGN KEY (tenant_id,config_artifact_id,config_artifact_version,config_artifact_content_sha256,
                 config_schema_name,config_schema_version,config_artifact_state)
        REFERENCES dayu_platform.quant_artifacts (tenant_id,artifact_id,artifact_version,artifact_content_sha256,
                                                schema_name,schema_version,state) MATCH FULL ON DELETE RESTRICT
);
CREATE UNIQUE INDEX producer_config_v1_current ON dayu_fill_control.producer_config_v1 (tenant_id) WHERE is_current;

CREATE TABLE dayu_fill_control.request_config_binding_v1 (
    tenant_id uuid NOT NULL,
    request_id uuid NOT NULL,
    request_record_sha256 char(64) NOT NULL CHECK (request_record_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    binding_kind varchar(8) NOT NULL,
    producer_rule_version bigint,
    config_version bigint,
    config_hash char(64),
    created_at timestamptz NOT NULL CHECK (pg_catalog.isfinite(created_at)),
    PRIMARY KEY (tenant_id,request_id),
    CHECK ((binding_kind='CONFIG' AND producer_rule_version IS NOT NULL AND config_version IS NOT NULL AND config_hash IS NOT NULL)
        OR (binding_kind='LEGACY' AND producer_rule_version IS NULL AND config_version IS NULL AND config_hash IS NULL)),
    FOREIGN KEY (tenant_id,request_id)
        REFERENCES dayu_shadow_execution.shadow_execution_requests (tenant_id,request_id) MATCH FULL ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,producer_rule_version,config_version,config_hash)
        REFERENCES dayu_fill_control.producer_config_v1 (tenant_id,producer_rule_version,config_version,config_hash)
        MATCH SIMPLE ON DELETE RESTRICT
);

ALTER TABLE dayu_fill_control.producer_config_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_fill_control.producer_config_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY producer_config_v1_read ON dayu_fill_control.producer_config_v1 FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
CREATE POLICY producer_config_v1_append ON dayu_fill_control.producer_config_v1 FOR INSERT TO dayu_platform_function_owner
    WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
CREATE POLICY producer_config_v1_activate ON dayu_fill_control.producer_config_v1 FOR UPDATE TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);

ALTER TABLE dayu_fill_control.request_config_binding_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_fill_control.request_config_binding_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY request_config_binding_v1_read ON dayu_fill_control.request_config_binding_v1 FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
CREATE POLICY request_config_binding_v1_append ON dayu_fill_control.request_config_binding_v1 FOR INSERT TO dayu_platform_function_owner
    WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);

REVOKE ALL ON TABLE dayu_fill_control.producer_config_v1,dayu_fill_control.request_config_binding_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT,INSERT ON TABLE dayu_fill_control.producer_config_v1,dayu_fill_control.request_config_binding_v1
    TO dayu_platform_function_owner;
GRANT UPDATE (is_current,row_version,retired_at) ON dayu_fill_control.producer_config_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_fill_control._guard_config_history_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp
AS $body$
DECLARE
    allowed dayu_fill_control.producer_config_v1%ROWTYPE;
BEGIN
    IF TG_TABLE_NAME='producer_config_v1' AND TG_OP='INSERT' THEN
        IF NEW.is_current=false AND NEW.row_version=0 AND NEW.retired_at IS NULL THEN
            RETURN NEW;
        END IF;
    ELSIF TG_TABLE_NAME='producer_config_v1' AND TG_OP='UPDATE' THEN
        allowed:=OLD;
        allowed.is_current:=NEW.is_current;
        allowed.row_version:=NEW.row_version;
        allowed.retired_at:=NEW.retired_at;
        IF NEW IS NOT DISTINCT FROM allowed AND NEW.row_version=OLD.row_version+1
           AND ((NOT OLD.is_current AND OLD.retired_at IS NULL AND NEW.is_current AND NEW.retired_at IS NULL)
                OR (OLD.is_current AND OLD.retired_at IS NULL AND NOT NEW.is_current AND NEW.retired_at IS NOT NULL)) THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_CONFIG_IMMUTABLE';
END;
$body$;

CREATE TRIGGER guard_producer_config_v1 BEFORE INSERT OR UPDATE OR DELETE ON dayu_fill_control.producer_config_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_control._guard_config_history_v1();
CREATE TRIGGER guard_request_config_binding_v1 BEFORE UPDATE OR DELETE ON dayu_fill_control.request_config_binding_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_control._guard_config_history_v1();
CREATE TRIGGER guard_producer_config_v1_truncate BEFORE TRUNCATE ON dayu_fill_control.producer_config_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_fill_control._guard_config_history_v1();
CREATE TRIGGER guard_request_config_binding_v1_truncate BEFORE TRUNCATE ON dayu_fill_control.request_config_binding_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_fill_control._guard_config_history_v1();
ALTER TABLE dayu_fill_control.producer_config_v1 ENABLE ALWAYS TRIGGER guard_producer_config_v1;
ALTER TABLE dayu_fill_control.producer_config_v1 ENABLE ALWAYS TRIGGER guard_producer_config_v1_truncate;
ALTER TABLE dayu_fill_control.request_config_binding_v1 ENABLE ALWAYS TRIGGER guard_request_config_binding_v1;
ALTER TABLE dayu_fill_control.request_config_binding_v1 ENABLE ALWAYS TRIGGER guard_request_config_binding_v1_truncate;

CREATE FUNCTION dayu_fill_control._assert_fill_config_tenant_v1(p_tenant uuid) RETURNS void
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
       OR p_tenant IS DISTINCT FROM NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
EXCEPTION WHEN invalid_text_representation THEN
    RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
END;
$body$;

CREATE FUNCTION dayu_fill_control._lock_fill_config_tenant_v1(p_tenant uuid,p_for_request boolean) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF pg_catalog.current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25000', MESSAGE='SHADOW_FILL_CONFIG_REQUIRES_READ_COMMITTED';
    END IF;
    IF p_for_request THEN
        -- 签发已完成鉴权。避免在绑定时等待激活或发布，让原事务重新鉴权后重试。
        IF NOT pg_catalog.pg_try_advisory_xact_lock_shared(
            pg_catalog.hashtextextended('DAYU_FILL_CONFIG_TENANT_V1:'||p_tenant::text,0)) THEN
            RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SHADOW_FILL_CONFIG_ACTIVATION_CONFLICT';
        END IF;
    ELSE
        PERFORM pg_catalog.pg_advisory_xact_lock(
            pg_catalog.hashtextextended('DAYU_FILL_CONFIG_TENANT_V1:'||p_tenant::text,0));
    END IF;
END;
$body$;

CREATE FUNCTION dayu_fill_control._verified_fill_config_hash_v1(p_config dayu_fill_control.producer_config_v1)
RETURNS char(64)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    sealed record;
    config_doc jsonb;
    q02_receipt char(64);
    invalid constant text:='SHADOW_FILL_CONFIG_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_config.tenant_id);
    SELECT * INTO STRICT sealed FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_config.tenant_id,p_config.config_artifact_id,p_config.config_artifact_version,p_config.config_artifact_content_sha256);
    SELECT a.producer_receipt_sha256 INTO STRICT q02_receipt FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.state,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version)
        = (p_config.tenant_id,p_config.config_artifact_id,p_config.config_artifact_version,
           p_config.config_artifact_content_sha256,p_config.config_schema_name,p_config.config_schema_version,
           p_config.config_artifact_state,p_config.producer_receipt_schema_name,p_config.producer_receipt_schema_version);
    config_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(sealed.config_bytes)::jsonb;
    IF q02_receipt IS DISTINCT FROM p_config.producer_receipt_sha256
       OR (config_doc->>'config_version')::bigint IS DISTINCT FROM p_config.config_version
       OR (config_doc->'producer'->>'rule_version')::bigint IS DISTINCT FROM p_config.producer_rule_version
       OR config_doc->'producer'->>'body_sha256' IS DISTINCT FROM p_config.producer_body_sha256::text
       OR (p_config.config_hash IS NOT NULL AND p_config.config_hash IS DISTINCT FROM sealed.config_sha256)
       OR dayu_shadow_execution._verify_shadow_fill_config_origin_v1(
           p_config.tenant_id,p_config.config_artifact_id,p_config.config_artifact_version,
           p_config.config_artifact_content_sha256,q02_receipt,p_config.producer_rule_version,p_config.producer_body_sha256,
           p_config.config_version,sealed.config_sha256,sealed.issuer_profile_sha256) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    RETURN sealed.config_sha256;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_fill_control._publish_fill_config_v1(
    p_tenant uuid,p_rule_version bigint,p_config_version bigint,p_artifact_id uuid,p_artifact_version bigint,
    p_artifact_sha256 char(64),p_receipt_sha256 char(64),p_body_sha256 char(64)
) RETURNS dayu_fill_control.producer_config_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    candidate dayu_fill_control.producer_config_v1%ROWTYPE;
    stored dayu_fill_control.producer_config_v1%ROWTYPE;
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_tenant);
    IF (p_rule_version>0 AND p_config_version>0 AND p_artifact_id IS NOT NULL AND p_artifact_version>0
        AND p_artifact_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_receipt_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_body_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_CONFIG_INVALID';
    END IF;
    PERFORM dayu_fill_control._lock_fill_config_tenant_v1(p_tenant,false);
    candidate.tenant_id:=p_tenant;
    candidate.producer_rule_version:=p_rule_version;
    candidate.config_version:=p_config_version;
    candidate.config_artifact_id:=p_artifact_id;
    candidate.config_artifact_version:=p_artifact_version;
    candidate.config_artifact_content_sha256:=p_artifact_sha256;
    candidate.config_schema_name:='investment.shadow-fill-simulation-config';
    candidate.config_schema_version:=1;
    candidate.config_artifact_state:='SEALED';
    candidate.producer_receipt_schema_name:='investment.shadow-fill-simulation-config-receipt';
    candidate.producer_receipt_schema_version:=1;
    candidate.producer_receipt_sha256:=p_receipt_sha256;
    candidate.producer_body_sha256:=p_body_sha256;
    candidate.config_hash:=dayu_fill_control._verified_fill_config_hash_v1(candidate);
    candidate.is_current:=false;
    candidate.row_version:=0;
    candidate.created_at:=pg_catalog.clock_timestamp();
    INSERT INTO dayu_fill_control.producer_config_v1 SELECT (candidate).*
    ON CONFLICT (tenant_id,producer_rule_version,config_version) DO NOTHING;
    SELECT c.* INTO STRICT stored FROM dayu_fill_control.producer_config_v1 c
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version)=(p_tenant,p_rule_version,p_config_version);
    candidate.is_current:=stored.is_current;
    candidate.row_version:=stored.row_version;
    candidate.created_at:=stored.created_at;
    candidate.retired_at:=stored.retired_at;
    IF stored IS DISTINCT FROM candidate THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_CONFIG_INVALID';
    END IF;
    RETURN stored;
END;
$body$;

CREATE FUNCTION dayu_fill_control._activate_fill_config_v1(
    p_tenant uuid,p_rule_version bigint,p_config_version bigint,p_expected_current_rule_version bigint,
    p_expected_current_config_version bigint,p_expected_row_version bigint
) RETURNS dayu_fill_control.producer_config_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    current_config dayu_fill_control.producer_config_v1%ROWTYPE;
    target dayu_fill_control.producer_config_v1%ROWTYPE;
    conflict constant text:='SHADOW_FILL_CONFIG_ACTIVATION_CONFLICT';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_tenant);
    PERFORM dayu_fill_control._lock_fill_config_tenant_v1(p_tenant,false);
    SELECT c.* INTO current_config FROM dayu_fill_control.producer_config_v1 c
    WHERE c.tenant_id=p_tenant AND c.is_current FOR UPDATE;
    IF ROW(current_config.producer_rule_version,current_config.config_version,current_config.row_version)
       IS DISTINCT FROM ROW(p_expected_current_rule_version,p_expected_current_config_version,p_expected_row_version) THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=conflict;
    END IF;
    SELECT c.* INTO target FROM dayu_fill_control.producer_config_v1 c
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version)=(p_tenant,p_rule_version,p_config_version) FOR UPDATE;
    IF NOT FOUND OR target.retired_at IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=conflict;
    END IF;
    PERFORM dayu_fill_control._verified_fill_config_hash_v1(target);
    IF target.is_current THEN
        RETURN target;
    END IF;

    IF current_config.tenant_id IS NOT NULL THEN
        UPDATE dayu_fill_control.producer_config_v1 c
        SET is_current=false,row_version=c.row_version+1,retired_at=pg_catalog.clock_timestamp()
        WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.row_version,c.is_current)
            = (p_tenant,p_expected_current_rule_version,p_expected_current_config_version,p_expected_row_version,true);
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=conflict;
        END IF;
    END IF;
    UPDATE dayu_fill_control.producer_config_v1 c
    SET is_current=true,row_version=c.row_version+1
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.row_version,c.is_current)
        = (p_tenant,p_rule_version,p_config_version,target.row_version,false)
    RETURNING c.* INTO target;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=conflict;
    END IF;
    RETURN target;
END;
$body$;

CREATE FUNCTION dayu_fill_control._bind_fill_request_config_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1%ROWTYPE;
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(NEW.tenant_id);
    IF TG_RELID<>'dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regclass OR TG_OP<>'INSERT'
       OR NEW.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(NEW) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_CONFIG_INVALID';
    END IF;
    PERFORM dayu_fill_control._lock_fill_config_tenant_v1(NEW.tenant_id,true);
    SELECT c.* INTO config FROM dayu_fill_control.producer_config_v1 c WHERE c.tenant_id=NEW.tenant_id AND c.is_current;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SHADOW_FILL_CONFIG_UNAVAILABLE';
    END IF;
    PERFORM dayu_fill_control._verified_fill_config_hash_v1(config);
    INSERT INTO dayu_fill_control.request_config_binding_v1 (
        tenant_id,request_id,request_record_sha256,binding_kind,producer_rule_version,config_version,config_hash,created_at
    ) VALUES (
        NEW.tenant_id,NEW.request_id,NEW.request_record_sha256,'CONFIG',
        config.producer_rule_version,config.config_version,config.config_hash,pg_catalog.clock_timestamp()
    );
    RETURN NEW;
END;
$body$;

CREATE FUNCTION dayu_fill_control._resolve_fill_request_config_v1(p_tenant uuid,p_request_id uuid)
RETURNS dayu_fill_control.producer_config_v1
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,dayu_fill_control,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    binding dayu_fill_control.request_config_binding_v1%ROWTYPE;
    config dayu_fill_control.producer_config_v1%ROWTYPE;
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_tenant);
    SELECT q.* INTO request_row FROM dayu_shadow_execution.shadow_execution_requests q
    WHERE (q.tenant_id,q.request_id)=(p_tenant,p_request_id);
    SELECT b.* INTO binding FROM dayu_fill_control.request_config_binding_v1 b
    WHERE (b.tenant_id,b.request_id)=(p_tenant,p_request_id);
    IF request_row.request_id IS NULL OR binding.request_id IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SHADOW_FILL_CONFIG_UNAVAILABLE';
    END IF;
    IF request_row.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(request_row)
       OR binding.request_record_sha256 IS DISTINCT FROM request_row.request_record_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_FILL_CONFIG_INVALID';
    END IF;
    IF binding.binding_kind='LEGACY' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SHADOW_FILL_CONFIG_LEGACY';
    END IF;
    SELECT c.* INTO STRICT config FROM dayu_fill_control.producer_config_v1 c
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.config_hash)
        = (p_tenant,binding.producer_rule_version,binding.config_version,binding.config_hash);
    PERFORM dayu_fill_control._verified_fill_config_hash_v1(config);
    RETURN config;
END;
$body$;

ALTER FUNCTION dayu_fill_control._guard_config_history_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._assert_fill_config_tenant_v1(uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._lock_fill_config_tenant_v1(uuid,boolean) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._verified_fill_config_hash_v1(dayu_fill_control.producer_config_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._publish_fill_config_v1(uuid,bigint,bigint,uuid,bigint,char(64),char(64),char(64))
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._activate_fill_config_v1(uuid,bigint,bigint,bigint,bigint,bigint) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._bind_fill_request_config_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_fill_control._resolve_fill_request_config_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dayu_fill_control
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE TRIGGER bind_fill_request_config_v1 AFTER INSERT ON dayu_shadow_execution.shadow_execution_requests
FOR EACH ROW EXECUTE FUNCTION dayu_fill_control._bind_fill_request_config_v1();
ALTER TABLE dayu_shadow_execution.shadow_execution_requests ENABLE ALWAYS TRIGGER bind_fill_request_config_v1;
