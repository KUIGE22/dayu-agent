-- 隔离首次开仓发行者。应用角色不得执行，写权限限定在这一工件形状。
CREATE ROLE dayu_o16_capture_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_o16_capture_writer;
CREATE POLICY o16_capture_writer_scope ON dayu_platform.quant_artifacts
FOR ALL TO dayu_o16_capture_writer USING (
    tenant_id::text=current_setting('app.tenant_id',true)
    AND schema_name='investment.own-economic-capture' AND schema_version=1 AND artifact_version=1
    AND content_mode='INLINE' AND media_type='application/json')
WITH CHECK (
    tenant_id::text=current_setting('app.tenant_id',true)
    AND schema_name='investment.own-economic-capture' AND schema_version=1 AND artifact_version=1
    AND content_mode='INLINE' AND media_type='application/json');
GRANT SELECT,INSERT,UPDATE (state,row_version,sealed_at) ON dayu_platform.quant_artifacts TO dayu_o16_capture_writer;

CREATE FUNCTION dayu_platform._write_staged_o16_capture_q02_v1(p_final dayu_platform.quant_artifacts)
RETURNS dayu_platform.quant_artifacts LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    planned dayu_platform.quant_artifacts%ROWTYPE:=p_final;
    stored dayu_platform.quant_artifacts%ROWTYPE;
BEGIN
    IF (p_final.state,p_final.row_version) IS DISTINCT FROM ('SEALED',2)
       OR p_final.sealed_at IS DISTINCT FROM p_final.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_INVALID';
    END IF;
    planned.state:='CREATED';
    planned.row_version:=0;
    planned.sealed_at:=NULL;
    INSERT INTO dayu_platform.quant_artifacts SELECT (planned).* RETURNING * INTO STRICT stored;
    IF stored IS DISTINCT FROM planned THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_INVALID'; END IF;
    planned.state:='VERIFIED';
    planned.row_version:=1;
    UPDATE dayu_platform.quant_artifacts a SET state=planned.state,row_version=planned.row_version
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.state,a.row_version)
        =(planned.tenant_id,planned.artifact_id,1,'CREATED',0) RETURNING a.* INTO STRICT stored;
    IF stored IS DISTINCT FROM planned THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_INVALID'; END IF;
    UPDATE dayu_platform.quant_artifacts a SET state=p_final.state,row_version=p_final.row_version,sealed_at=p_final.sealed_at
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.state,a.row_version)
        =(p_final.tenant_id,p_final.artifact_id,1,'VERIFIED',1) RETURNING a.* INTO STRICT stored;
    IF stored IS DISTINCT FROM p_final THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_INVALID'; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O16_CAPTURE_Q02_CAS';
END;
$body$;
ALTER FUNCTION dayu_platform._write_staged_o16_capture_q02_v1(dayu_platform.quant_artifacts) OWNER TO dayu_o16_capture_writer;
REVOKE ALL ON FUNCTION dayu_platform._write_staged_o16_capture_q02_v1(dayu_platform.quant_artifacts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform._write_staged_o16_capture_q02_v1(dayu_platform.quant_artifacts)
TO dayu_platform_function_owner;

-- 只有已核验的组合捕获才由内部调用方送入原 Q02 写入及重放。
CREATE FUNCTION dayu_platform._seal_staged_o16_capture_document_v1(
    p_tenant uuid,p_capture json,scope_bytes bytea,p_publish boolean
) RETURNS dayu_platform.quant_artifacts LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    waiting dayu_platform.quant_artifacts%ROWTYPE;
    expected dayu_platform.quant_artifacts%ROWTYPE;
    document json;
    stamp text;
    present boolean;
    scope_sha character(64);
    source_refs json[];
    identity json;
    profile json;
    receipt json;
BEGIN
    PERFORM dayu_o08_policy_source._assert_native_q02_guard_v1();
    scope_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_CAPTURE_ISSUANCE_V1',scope_bytes);
    expected.tenant_id:=p_tenant;
    expected.artifact_id:=dayu_platform._economic_uuid_v1_internal(convert_to('O16_OWN_ECONOMIC_CAPTURE_V1:'||scope_sha,'UTF8'));
    expected.artifact_version:=1;
    expected.schema_name:='investment.own-economic-capture';
    expected.schema_version:=1;
    SELECT a.* INTO waiting FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version)=(p_tenant,expected.artifact_id,1);
    present:=FOUND;
    IF NOT present AND p_publish IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_SEALED_CAPTURE_REQUIRED';
    END IF;
    expected.created_at:=CASE WHEN present THEN waiting.created_at ELSE transaction_timestamp() END;
    IF expected.created_at IS NULL OR expected.created_at>transaction_timestamp() THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_INVALID';
    END IF;
    stamp:=to_char(expected.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    document:=jsonb_set(p_capture::jsonb,ARRAY['captured_at'],to_jsonb(stamp),false)::json;
    profile:=document->'header'->'profile';
    source_refs:=ARRAY(SELECT value FROM json_array_elements(document->'sources'->'sources') WITH ORDINALITY s ORDER BY s.ordinality);
    expected.state:='SEALED';
    expected.row_version:=2;
    expected.sealed_at:=expected.created_at;
    expected.media_type:='application/json';
    expected.content_mode:='INLINE';
    expected.inline_bytes:=dayu_platform.encode_pg_retained_json_value_v1(document,1);
    -- 原内容前像先于工件身份和回执。身份完整后，再用原解析器独立核验同一摘要。
    expected.artifact_content_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_PG_RETAINED_BUSINESS_CONTENT_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_object('schema_name',expected.schema_name,
            'schema_version',1,'profile_name',profile->'profile_name','profile_version',1),1)||decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(json_build_object('logical_document',document,
            'storage',json_build_object('kind','INLINE'),'source_refs',to_json(source_refs)),1));
    expected.producer_receipt_schema_name:='investment.artifact-producer-receipt';
    expected.producer_receipt_schema_version:=1;
    receipt:=json_build_object('receipt_schema',json_build_object('name',expected.producer_receipt_schema_name,'version',1),
        'tenant_id',p_tenant,'artifact',json_build_object('artifact_id',expected.artifact_id,'artifact_version',1,
            'artifact_content_sha256',expected.artifact_content_sha256,'schema_name',expected.schema_name,'schema_version',1,
            'media_type',expected.media_type,'content_mode',expected.content_mode),
        'producer',profile::jsonb||jsonb_build_object('producer_id',dayu_platform._economic_uuid_v1_internal(
            convert_to('O16_CAPTURE_PRODUCER_V1:'||p_tenant::text,'UTF8'))),'issued_at',stamp,'source_refs',to_json(source_refs),
        'authentication',json_build_object('kind','INTERNAL_PRODUCER','authority_route','investment.staged-o16-capture',
            'authority_binding_sha256',scope_sha,'execution_schema_name','investment.staged-o16-capture-execution',
            'execution_schema_version',1,'execution_bytes_base64',replace(encode(scope_bytes,'base64'),chr(10),'')));
    expected.producer_receipt_bytes:=dayu_platform.encode_pg_retained_json_value_v1(receipt,1);
    expected.producer_receipt_sha256:=encode(sha256(expected.producer_receipt_bytes),'hex');
    identity:=json_build_object('tenant_id',p_tenant,'artifact_id',expected.artifact_id,'artifact_version',1,
        'artifact_content_sha256',expected.artifact_content_sha256,'schema_name',expected.schema_name,'schema_version',1,
        'state','SEALED','producer_receipt_schema_name',expected.producer_receipt_schema_name,'producer_receipt_schema_version',1,
        'producer_receipt_sha256',expected.producer_receipt_sha256);
    PERFORM dayu_platform.check_pg_retained_original_receipt_v1(json_build_object('source',identity,
        'producer_receipt_bytes_hex',encode(expected.producer_receipt_bytes,'hex'),'content_mode','INLINE','media_type','application/json'));
    IF dayu_platform.hash_pg_retained_candidate_business_content_v1(identity,document,'INLINE',NULL,source_refs)
        IS DISTINCT FROM expected.artifact_content_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_INVALID';
    END IF;
    IF present THEN
        IF waiting IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_CAPTURE_Q02_REPLAY_INVALID'; END IF;
        RETURN waiting;
    END IF;
    RETURN dayu_platform._write_staged_o16_capture_q02_v1(expected);
END;
$body$;
ALTER FUNCTION dayu_platform._seal_staged_o16_capture_document_v1(uuid,json,bytea,boolean)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._seal_staged_o16_capture_document_v1(uuid,json,bytea,boolean)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._seal_staged_o16_economic_capture_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character,p_publish boolean DEFAULT true
) RETURNS dayu_platform.quant_artifacts LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    capture record;
    scope_bytes bytea;
BEGIN
    SELECT * INTO STRICT capture FROM dayu_platform._capture_o16_opening_physical_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha);
    scope_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha),1);
    RETURN dayu_platform._seal_staged_o16_capture_document_v1(p_tenant,capture.capture_document,scope_bytes,p_publish);
END;
$body$;
ALTER FUNCTION dayu_platform._seal_staged_o16_economic_capture_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character,boolean)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._seal_staged_o16_economic_capture_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character,boolean)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
