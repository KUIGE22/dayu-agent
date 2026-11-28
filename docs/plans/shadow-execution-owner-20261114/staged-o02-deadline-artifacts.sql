-- 隔离 C-profile 候选。复用原 Q02 lifecycle 与冻结的 execution/common receipt 编码。
CREATE POLICY staged_o02_deadline_insert_v1 ON dayu_platform.quant_artifacts
FOR INSERT TO dayu_platform_function_owner WITH CHECK (
    tenant_id::text=current_setting('app.tenant_id',true)
    AND schema_name IN ('investment.c9-settlement-failure-witness','investment.c9-checkpoint-transition-witness'));
CREATE POLICY staged_o02_deadline_update_v1 ON dayu_platform.quant_artifacts
FOR UPDATE TO dayu_platform_function_owner USING (
    tenant_id::text=current_setting('app.tenant_id',true)
    AND schema_name IN ('investment.c9-settlement-failure-witness','investment.c9-checkpoint-transition-witness'))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true)
    AND schema_name IN ('investment.c9-settlement-failure-witness','investment.c9-checkpoint-transition-witness'));
GRANT INSERT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
    media_type,content_mode,inline_bytes,resource_reference_bytes,producer_receipt_schema_name,
    producer_receipt_schema_version,producer_receipt_bytes,producer_receipt_sha256,state,row_version,created_at,sealed_at),
    UPDATE (state,row_version,sealed_at) ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._staged_deadline_identity_v1(p_routine regprocedure)
RETURNS TABLE (identity_sha character(64),body_sha character(64))
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'namespace',n.nspname,'name',p.proname,'input_types',
        coalesce((SELECT json_agg(tn.nspname||'.'||t.typname ORDER BY x.ordinality)
            FROM unnest(p.proargtypes::oid[]) WITH ORDINALITY x(typ,ordinality)
            JOIN pg_type t ON t.oid=x.typ JOIN pg_namespace tn ON tn.oid=t.typnamespace),'[]'::json)
    ),1)),'hex')::character(64),encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')::character(64)
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE p.oid=p_routine::oid AND p.proowner='dayu_platform_function_owner'::regrole;
$body$;

CREATE FUNCTION dayu_platform._staged_deadline_receipt_v1(
    p_tenant uuid,p_payload bytea,p_trace boolean
) RETURNS bytea LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved dayu_shadow_execution.settlement_deadline_releases_v1%ROWTYPE;
    root_sig constant text:='dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text)';
    producer_sig text;
    root_identity record;
    producer_identity record;
    config character(64);
    profile character(64);
    authority character(64);
    execution_bytes bytea;
    login_oid oid:=SESSION_USER::regrole::oid;
    owner_oid oid:=CURRENT_USER::regrole::oid;
    route constant varchar:='STAGED_O15_DEADLINE_V1';
BEGIN
    approved:=dayu_shadow_execution._require_settlement_deadline_release_v1(p_tenant);
    producer_sig:=CASE WHEN p_trace THEN
        'dayu_platform._seal_o02_deadline_trace_v1(uuid,bytea,timestamptz,uuid,character)'
        ELSE 'dayu_platform._write_staged_deadline_artifact_v1(uuid,bytea,timestamptz,boolean)' END;
    SELECT * INTO STRICT root_identity FROM dayu_platform._staged_deadline_identity_v1(to_regprocedure(root_sig));
    SELECT * INTO STRICT producer_identity FROM dayu_platform._staged_deadline_identity_v1(to_regprocedure(producer_sig));
    config:=encode(sha256(convert_to(jsonb_build_array(approved.tenant_id,approved.deployment_id,
        approved.system_login,approved.system_login_oid,approved.catalogue_sha256,
        approved.reviewer_oid,approved.reviewed_at)::text,'UTF8')),'hex');
    profile:=encode(sha256(convert_to(jsonb_build_array(config,p_trace,producer_identity.identity_sha,
        producer_identity.body_sha)::text,'UTF8')),'hex');
    authority:=encode(sha256(convert_to(jsonb_build_array(profile,route,login_oid,owner_oid,
        root_identity.identity_sha,root_identity.body_sha,approved.catalogue_sha256)::text,'UTF8')),'hex');
    IF p_trace THEN
        execution_bytes:=dayu_platform.c9_trace_execution_bytes_v1(p_payload,login_oid,owner_oid,
            producer_identity.identity_sha,producer_identity.body_sha,root_identity.identity_sha,
            root_identity.body_sha,approved.catalogue_sha256);
        RETURN dayu_platform.c9_trace_common_receipt_bytes_v1(p_payload,execution_bytes,
            approved.deployment_id,config,profile,route,authority);
    END IF;
    execution_bytes:=dayu_platform.c9_failure_execution_bytes_v1(p_payload,login_oid,owner_oid,
        producer_identity.identity_sha,producer_identity.body_sha,root_identity.identity_sha,
        root_identity.body_sha,approved.catalogue_sha256);
    RETURN dayu_platform.c9_failure_common_receipt_bytes_v1(p_payload,execution_bytes,
        approved.deployment_id,config,profile,route,authority);
END;
$body$;

CREATE FUNCTION dayu_platform._write_staged_deadline_artifact_v1(
    p_tenant uuid,p_payload bytea,p_issued timestamptz,p_trace boolean
) RETURNS dayu_platform.quant_artifacts
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.quant_artifacts%ROWTYPE;
    stored dayu_platform.quant_artifacts%ROWTYPE;
    retry constant text:='SETTLEMENT_DEADLINE_ARTIFACT_CAS';
BEGIN
    expected.tenant_id:=p_tenant;
    expected.artifact_id:=CASE WHEN p_trace THEN dayu_platform.c9_trace_artifact_id_v1(p_payload)
        ELSE dayu_platform.c9_failure_artifact_id_v1(p_payload) END;
    expected.artifact_content_sha256:=CASE WHEN p_trace THEN dayu_platform.c9_trace_content_sha256_v1(p_payload)
        ELSE dayu_platform.c9_failure_content_sha256_v1(p_payload) END;
    expected.schema_name:=CASE WHEN p_trace THEN 'investment.c9-checkpoint-transition-witness'
        ELSE 'investment.c9-settlement-failure-witness' END;
    expected.artifact_version:=1;
    expected.schema_version:=1;
    expected.media_type:='application/json';
    expected.content_mode:='INLINE';
    expected.inline_bytes:=p_payload;
    expected.producer_receipt_schema_name:='investment.artifact-producer-receipt';
    expected.producer_receipt_schema_version:=1;
    expected.producer_receipt_bytes:=dayu_platform._staged_deadline_receipt_v1(p_tenant,p_payload,p_trace);
    expected.producer_receipt_sha256:=encode(sha256(expected.producer_receipt_bytes),'hex');
    expected.state:='CREATED';
    expected.row_version:=0;
    expected.created_at:=p_issued;
    INSERT INTO dayu_platform.quant_artifacts SELECT (expected).* RETURNING * INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=retry; END IF;
    expected.state:='VERIFIED';
    expected.row_version:=1;
    UPDATE dayu_platform.quant_artifacts a SET state=expected.state,row_version=expected.row_version
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.state,a.row_version)
        =(expected.tenant_id,expected.artifact_id,1,'CREATED',0) RETURNING a.* INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=retry; END IF;
    expected.state:='SEALED';
    expected.row_version:=2;
    expected.sealed_at:=p_issued;
    UPDATE dayu_platform.quant_artifacts a SET state=expected.state,row_version=expected.row_version,sealed_at=expected.sealed_at
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.state,a.row_version)
        =(expected.tenant_id,expected.artifact_id,1,'VERIFIED',1) RETURNING a.* INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=retry; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry;
END;
$body$;

CREATE FUNCTION dayu_platform._seal_o02_deadline_trace_v1(
    p_tenant uuid,p_payload bytea,p_issued timestamptz,p_parent uuid,p_parent_sha character
) RETURNS dayu_platform.quant_artifacts LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    PERFORM 1 FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_content_sha256,a.artifact_version,a.schema_name,a.state,a.row_version,a.created_at)
        =(p_tenant,p_parent,p_parent_sha,1,'investment.c9-settlement-failure-witness','SEALED',2,p_issued);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_WITNESS_INVALID'; END IF;
    RETURN dayu_platform._write_staged_deadline_artifact_v1(p_tenant,p_payload,p_issued,true);
END;
$body$;

CREATE FUNCTION dayu_platform._guard_staged_deadline_artifact_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    reserved constant text[]:=ARRAY['investment.c9-settlement-failure-witness','investment.c9-checkpoint-transition-witness'];
    fields json;
    trace boolean;
    invalid constant text:='SETTLEMENT_DEADLINE_ARTIFACT_INVALID';
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.schema_name=ANY(reserved) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        RETURN OLD;
    END IF;
    IF NEW.schema_name<>ALL(reserved) THEN RETURN NEW; END IF;
    IF CURRENT_USER<>'dayu_platform_function_owner' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SETTLEMENT_DEADLINE_RESERVED_ARTIFACT';
    END IF;
    -- 原 Q02 BEFORE UPDATE 已独立保护全部不可变内容，仅允许两条状态边。
    IF TG_OP='UPDATE' THEN
        IF (NEW.state='VERIFIED' AND NEW.row_version=1 AND NEW.sealed_at IS NULL
            AND OLD.state='CREATED' AND OLD.row_version=0) IS NOT TRUE
           AND (NEW.state='SEALED' AND NEW.row_version=2 AND NEW.sealed_at=NEW.created_at
            AND OLD.state='VERIFIED' AND OLD.row_version=1) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN NEW;
    END IF;
    trace:=NEW.schema_name=reserved[2];
    fields:=convert_from(NEW.inline_bytes,'UTF8')::json->'fields';
    IF (NEW.artifact_version=1 AND NEW.schema_version=1 AND NEW.media_type='application/json' AND NEW.content_mode='INLINE'
        AND NEW.resource_reference_bytes IS NULL AND NEW.producer_receipt_schema_name='investment.artifact-producer-receipt'
        AND NEW.producer_receipt_schema_version=1 AND NEW.created_at<=clock_timestamp()
        AND NEW.tenant_id=(fields->0->>'value')::uuid
        AND pg_current_xact_id_if_assigned()::text::numeric=(fields->5->>'value')::numeric
        AND dayu_platform.knowledge_timestamp_json_v1(NEW.created_at)::json #>> '{}' = fields->4->>'value'
        AND NEW.artifact_id=CASE WHEN trace THEN dayu_platform.c9_trace_artifact_id_v1(NEW.inline_bytes)
            ELSE dayu_platform.c9_failure_artifact_id_v1(NEW.inline_bytes) END
        AND NEW.artifact_content_sha256=CASE WHEN trace THEN dayu_platform.c9_trace_content_sha256_v1(NEW.inline_bytes)
            ELSE dayu_platform.c9_failure_content_sha256_v1(NEW.inline_bytes) END
        AND NEW.producer_receipt_sha256=encode(sha256(NEW.producer_receipt_bytes),'hex')
        AND NEW.producer_receipt_bytes=dayu_platform._staged_deadline_receipt_v1(NEW.tenant_id,NEW.inline_bytes,trace))
        IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF (NEW.state='CREATED' AND NEW.row_version=0 AND NEW.sealed_at IS NULL) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEW;
END;
$body$;

ALTER FUNCTION dayu_platform._staged_deadline_identity_v1(regprocedure) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_deadline_receipt_v1(uuid,bytea,boolean) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._write_staged_deadline_artifact_v1(uuid,bytea,timestamptz,boolean) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._seal_o02_deadline_trace_v1(uuid,bytea,timestamptz,uuid,character)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_staged_deadline_artifact_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_deadline_identity_v1(regprocedure),
    dayu_platform._staged_deadline_receipt_v1(uuid,bytea,boolean),
    dayu_platform._write_staged_deadline_artifact_v1(uuid,bytea,timestamptz,boolean),
    dayu_platform._seal_o02_deadline_trace_v1(uuid,bytea,timestamptz,uuid,character),
    dayu_platform._guard_staged_deadline_artifact_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER staged_deadline_artifact_before_v1 BEFORE INSERT OR UPDATE OR DELETE
ON dayu_platform.quant_artifacts FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_staged_deadline_artifact_v1();
ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER staged_deadline_artifact_before_v1;
