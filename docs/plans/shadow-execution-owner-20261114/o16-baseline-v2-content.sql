-- O16 V2 原生行内容摘要。列序固定于 v7459f，封存事务须先独立认证输入与求解结果。
CREATE FUNCTION dayu_platform._o16_hash_fields_v2(p_row json,p_fields text[][])
RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    field text[];
    raw json;
    value json;
    field_kind text;
    result json[]:=ARRAY[]::json[];
BEGIN
    FOREACH field SLICE 1 IN ARRAY p_fields LOOP
        raw:=p_row->field[1];
        field_kind:=rtrim(field[2],'?');
        IF json_typeof(raw)='null' AND field[2]<>field_kind THEN
            value:=json_build_object('kind','NULL');
        ELSIF raw IS NULL OR json_typeof(raw)='null' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_CONTENT_INVALID';
        ELSIF field_kind='TEXT_UTF8' THEN
            value:=json_build_object('kind',field_kind,'utf8_base64',
                replace(encode(convert_to(p_row->>field[1],'UTF8'),'base64'),chr(10),''));
        ELSE
            value:=json_build_object('kind',field_kind,'value',raw);
        END IF;
        PERFORM dayu_platform._rr_t_physicalvaluev1_e130ba70(value);
        result:=array_append(result,json_build_object('column_name',field[1],'value',value));
    END LOOP;
    RETURN to_json(result);
END;
$body$;

CREATE FUNCTION dayu_platform._o16_baseline_scope_v2(p_row json)
RETURNS json LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
    SELECT dayu_platform._o16_hash_fields_v2(p_row,ARRAY[
        ARRAY['tenant_id','UUID'],
        ARRAY['experiment_id','UUID'],
        ARRAY['experiment_version','I64'],
        ARRAY['experiment_config_sha256','TEXT_UTF8'],
        ARRAY['decision_batch_id','UUID'],
        ARRAY['decision_batch_version','I64'],
        ARRAY['decision_batch_sha256','TEXT_UTF8'],
        ARRAY['arm_id','UUID'],
        ARRAY['arm_code','TEXT_UTF8'],
        ARRAY['portfolio_id','UUID'],
        ARRAY['portfolio_version','I64'],
        ARRAY['portfolio_sha256','TEXT_UTF8']
    ])
$body$;

CREATE FUNCTION dayu_platform._o16_baseline_key_v2(p_row json)
RETURNS json LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
    SELECT dayu_platform._o16_hash_fields_v2(p_row,ARRAY[
        ARRAY['baseline_allocation_batch_id','UUID'],
        ARRAY['baseline_version','I64']
    ])
$body$;

CREATE FUNCTION dayu_platform._o16_uuid_v2(p_domain text,p_name json)
RETURNS uuid LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    namespace constant uuid:='6ba93d85-2094-42d9-a3cd-ecebae93edae';
    digits bytea;
BEGIN
    digits:=substr(dayu_platform.sha1_pg_retained_uuid_name_v1(
        uuid_send(namespace)||convert_to(p_domain,'UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(p_name,1)),1,16);
    digits:=set_byte(digits,6,(get_byte(digits,6)&15)|80);
    digits:=set_byte(digits,8,(get_byte(digits,8)&63)|128);
    RETURN encode(digits,'hex')::uuid;
END;
$body$;

CREATE FUNCTION dayu_platform._derive_o16_baseline_ids_v2(p_scope dayu_platform.baseline_allocation_batches)
RETURNS TABLE (baseline_id uuid,input_artifact_id uuid)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    scope_fields json;
    key_fields json;
BEGIN
    PERFORM dayu_platform._rr_t_i64positive_e9bd5965(to_json(p_scope.baseline_version));
    scope_fields:=dayu_platform._o16_baseline_scope_v2(to_json(p_scope));
    baseline_id:=dayu_platform._o16_uuid_v2('DAYU_O16_BASELINE_ID_NAME_V2',
        json_build_object('scope_fields',scope_fields,'baseline_version',p_scope.baseline_version));
    key_fields:=dayu_platform._o16_baseline_key_v2(json_build_object(
        'baseline_allocation_batch_id',baseline_id,'baseline_version',p_scope.baseline_version));
    input_artifact_id:=dayu_platform._o16_uuid_v2('DAYU_O16_BASELINE_INPUT_ARTIFACT_ID_NAME_V2',
        json_build_object('scope_fields',scope_fields,'baseline_key_fields',key_fields));
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform._derive_o16_baseline_digests_v2(
    p_batch dayu_platform.baseline_allocation_batches,p_lines dayu_platform.baseline_allocation_lines[]
) RETURNS TABLE (baseline_sha256 character,line_sha256s character[])
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    ids record;
    line dayu_platform.baseline_allocation_lines%ROWTYPE;
    batch_row json:=to_json(p_batch);
    line_row json;
    scope_fields json;
    key_fields json;
    prefix bytea;
    line_context json;
    body json;
    line_digest character(64);
    members json[]:=ARRAY[]::json[];
    invalid constant text:='O16_BASELINE_CONTENT_INVALID';
BEGIN
    SELECT * INTO STRICT ids FROM dayu_platform._derive_o16_baseline_ids_v2(p_batch);
    IF (p_batch.baseline_allocation_batch_id,p_batch.baseline_input_artifact_id,
        p_batch.baseline_input_artifact_version,p_batch.baseline_input_schema_name,
        p_batch.baseline_input_schema_version,p_batch.baseline_input_artifact_state)
       IS DISTINCT FROM (ids.baseline_id,ids.input_artifact_id,1,'investment.baseline-input-snapshot',1,'SEALED')
       OR p_batch.expected_line_count IS NULL OR p_batch.expected_line_count<=0
       OR cardinality(p_lines) IS DISTINCT FROM p_batch.expected_line_count
       OR (SELECT count(DISTINCT unit_id)=count(*) AND count(DISTINCT candidate_id)=count(*)
                  AND count(DISTINCT security_id)=count(*) FROM unnest(p_lines)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_h_44bd7ae6(to_json(p_batch.input_fingerprint));
    scope_fields:=dayu_platform._o16_baseline_scope_v2(batch_row);
    key_fields:=dayu_platform._o16_baseline_key_v2(batch_row);
    prefix:=dayu_platform.encode_pg_retained_json_value_v1(
        (scope_fields::jsonb||key_fields::jsonb)::json,1)||decode('00','hex');
    line_context:=json_build_object('input_fingerprint',p_batch.input_fingerprint,'policy_fields',
        dayu_platform._o16_hash_fields_v2(batch_row,ARRAY[
        ARRAY['policy_snapshot_id','UUID'],
        ARRAY['policy_snapshot_version','I64'],
        ARRAY['policy_snapshot_sha256','TEXT_UTF8']
    ]));
    line_sha256s:=ARRAY[]::character[];
    -- 顺序由原业务 ordinal 固定。允许调用方按数据库无序读取得到同一序列。
    FOR line IN SELECT u.* FROM unnest(p_lines) u ORDER BY u.line_ordinal LOOP
        line_row:=to_json(line);
        IF dayu_platform._o16_baseline_scope_v2(line_row)::jsonb IS DISTINCT FROM scope_fields::jsonb
           OR dayu_platform._o16_baseline_key_v2(line_row)::jsonb IS DISTINCT FROM key_fields::jsonb
           OR line.line_ordinal IS DISTINCT FROM cardinality(members) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        body:=json_build_object('row',json_build_object('table_ordinal',23,'fields',
            dayu_platform._o16_hash_fields_v2(line_row,ARRAY[
        ARRAY['unit_id','UUID'],
        ARRAY['unit_version','I64'],
        ARRAY['unit_sha256','TEXT_UTF8'],
        ARRAY['candidate_id','UUID'],
        ARRAY['security_id','UUID'],
        ARRAY['line_ordinal','I32'],
        ARRAY['current_quantity','NUMERIC38_0'],
        ARRAY['baseline_target_quantity','NUMERIC38_0'],
        ARRAY['delta_quantity','NUMERIC38_0'],
        ARRAY['side','TEXT_UTF8'],
        ARRAY['risk_direction','TEXT_UTF8'],
        ARRAY['lot_size','NUMERIC38_0'],
        ARRAY['reference_price_minor','NUMERIC38_0?'],
        ARRAY['required_cash_minor','NUMERIC38_0'],
        ARRAY['no_trade_reason','TEXT_UTF8?'],
        ARRAY['eligibility_disposition','TEXT_UTF8'],
        ARRAY['ineligible_reason','TEXT_UTF8?'],
        ARRAY['eligibility_policy_version','I64'],
        ARRAY['eligibility_policy_sha256','TEXT_UTF8'],
        ARRAY['eligibility_input_sha256','TEXT_UTF8'],
        ARRAY['eligibility_receipt_id','UUID'],
        ARRAY['eligibility_receipt_version','I64'],
        ARRAY['eligibility_receipt_sha256','TEXT_UTF8']
    ])),
            'context',line_context);
        line_digest:=dayu_platform._economic_hash_v1_internal('DAYU_O16_BASELINE_LINE_CONTENT_V2',
            prefix||dayu_platform.encode_pg_retained_json_value_v1(body,1));
        line_sha256s:=array_append(line_sha256s,line_digest);
        members:=array_append(members,json_build_object('line_ordinal',line.line_ordinal,'line_sha256',line_digest,
            'unit_fields',dayu_platform._o16_hash_fields_v2(line_row,ARRAY[
        ARRAY['unit_id','UUID'],
        ARRAY['unit_version','I64'],
        ARRAY['unit_sha256','TEXT_UTF8'],
        ARRAY['candidate_id','UUID'],
        ARRAY['security_id','UUID']
    ])));
    END LOOP;
    body:=json_build_object('row',json_build_object('table_ordinal',22,'fields',
        dayu_platform._o16_hash_fields_v2(batch_row,ARRAY[
        ARRAY['policy_snapshot_id','UUID'],
        ARRAY['policy_snapshot_version','I64'],
        ARRAY['policy_snapshot_sha256','TEXT_UTF8'],
        ARRAY['expected_line_count','I32'],
        ARRAY['input_fingerprint','TEXT_UTF8'],
        ARRAY['baseline_input_artifact_id','UUID'],
        ARRAY['baseline_input_artifact_version','I64'],
        ARRAY['baseline_input_artifact_content_sha256','TEXT_UTF8'],
        ARRAY['baseline_input_schema_name','TEXT_UTF8'],
        ARRAY['baseline_input_schema_version','I32'],
        ARRAY['baseline_input_artifact_state','TEXT_UTF8']
    ])),'lines',to_json(members));
    baseline_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_O16_BASELINE_BATCH_CONTENT_V2',
        prefix||dayu_platform.encode_pg_retained_json_value_v1(body,1));
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_platform._o16_hash_fields_v2(json,text[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_hash_fields_v2(json,text[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._o16_baseline_scope_v2(json)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_baseline_scope_v2(json)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._o16_baseline_key_v2(json)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_baseline_key_v2(json)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._o16_uuid_v2(text,json)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o16_uuid_v2(text,json)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._derive_o16_baseline_ids_v2(dayu_platform.baseline_allocation_batches)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_o16_baseline_ids_v2(dayu_platform.baseline_allocation_batches)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

ALTER FUNCTION dayu_platform._derive_o16_baseline_digests_v2(dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_o16_baseline_digests_v2(dayu_platform.baseline_allocation_batches,dayu_platform.baseline_allocation_lines[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
