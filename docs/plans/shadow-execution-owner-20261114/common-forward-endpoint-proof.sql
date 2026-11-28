-- O41 候选前置证据。仅证明已绑定目标和基准的四个精确原始报价端点。
-- 计算方法、公司行动和 FX 权威仍独立；本入口不封存 Q67，也不计算收益。
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    body text;
    start_at integer;
    end_at integer;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role',true) IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='COMMON_FORWARD_ENDPOINT_INSTALL_CONFLICT';
    END IF;
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p WHERE p.oid=
        'dayu_platform._common_forward_missing_source_v1(dayu_platform.common_outcome_snapshots,dayu_platform.quant_experiment_units,dayu_platform.staged_forward_market_bindings_v1)'::pg_catalog.regprocedure;
    IF original.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
       OR original.prosecdef OR original.provolatile<>'s'
       OR original.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')<>
          '4416d646db24b44f3f2292b45651a13b83fc79bdb31c85233ee3e9fcc9202e2c' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_FORWARD_ENDPOINT_INSTALL_CONFLICT';
    END IF;
    -- 保留 70fb849 的原 Q04/Q02、批准字节、覆盖、厂商回执和 roster 检查。只替换缺失分支。
    start_at:=pg_catalog.strpos(original.prosrc,'    -- This slice intentionally');
    end_at:=pg_catalog.strpos(original.prosrc,'EXCEPTION WHEN');
    body:=pg_catalog.substr(original.prosrc,1,start_at-1)||
        $replacement$    RETURN json_build_object('document',document,'artifact',identity,'market',to_jsonb(market));
$replacement$||pg_catalog.substr(original.prosrc,end_at);
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')<>
       'db1ea39cd1ee052bd370bcbe5bd0907acfbc6554f9fd52d9ca75ca11a710b806' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_FORWARD_ENDPOINT_INSTALL_CONFLICT';
    END IF;
    EXECUTE pg_catalog.format(
        'CREATE FUNCTION dayu_platform._read_common_forward_endpoint_parent_v1('
        'p_common dayu_platform.common_outcome_snapshots,p_unit dayu_platform.quant_experiment_units,'
        'p_binding dayu_platform.staged_forward_market_bindings_v1) RETURNS json '
        'LANGUAGE plpgsql STABLE SECURITY INVOKER '
        'SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L',body);
END;
$install$;

CREATE FUNCTION dayu_platform._prove_common_forward_exact_endpoints_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64),
    p_unit uuid,p_unit_version bigint,p_unit_hash char(64)
) RETURNS json
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    binding dayu_platform.staged_forward_market_bindings_v1%ROWTYPE;
    policy record;
    policy_wire jsonb;
    parent json;
    document json;
    endpoint record;
    quote json;
    raw json;
    raw_bytes bytea;
    currency_unit jsonb;
    quantity_units jsonb[]:=ARRAY[]::jsonb[];
    members json[]:=ARRAY[]::json[];
    ordinal bigint;
    record_key text;
    ordinals bigint[]:=ARRAY[]::bigint[];
    record_keys text[]:=ARRAY[]::text[];
    invalid constant text:='COMMON_FORWARD_ENDPOINT_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='COMMON_FORWARD_ENDPOINT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') AND s.cut_sealed_at IS NOT NULL
      AND s.expected_forward_snapshot_count>0 AND s.cost_set_state='SEALED'
      AND s.return_anchor_kind='OUTCOME_AS_OF' AND s.return_observation_end_at=s.as_of_at
      AND s.return_observation_start_at<s.return_observation_end_at
      AND extract(epoch FROM s.return_observation_end_at-s.return_observation_start_at)=s.return_window_seconds;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_unit,p_unit_version,p_unit_hash)
      AND u.unit_state='ELIGIBLE' AND u.eligibility_result='ELIGIBLE'
      AND (u.horizon_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
        =(common.horizon_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256);
    SELECT b.* INTO STRICT binding FROM dayu_platform.staged_forward_market_bindings_v1 b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.outcome_snapshot_id,b.outcome_snapshot_version,b.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    SELECT p.policy_bytes,p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,
           p.return_window_seconds,p.return_anchor_kind,p.return_anchor_timezone,p.brief_policy_version,
           p.brief_policy_sha256,p.billing_limitation_mode
    INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_tenant,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256)
      AND p.state='SEALED' AND p.sealed_at<=common.cut_sealed_at;
    policy_wire:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes)::jsonb;
    IF encode(sha256(policy.policy_bytes),'hex') IS DISTINCT FROM binding.policy_bytes_sha256::text
       OR (to_jsonb(policy)-'policy_bytes') IS DISTINCT FROM jsonb_build_object(
            'threshold_policy_version',common.threshold_policy_version,'threshold_policy_sha256',common.threshold_policy_sha256,
            'return_method_version',common.return_method_version,'return_window_seconds',common.return_window_seconds,
            'return_anchor_kind',common.return_anchor_kind,'return_anchor_timezone',common.return_anchor_timezone,
            'brief_policy_version',common.brief_policy_version,'brief_policy_sha256',common.brief_policy_sha256,
            'billing_limitation_mode',common.billing_limitation_mode)
       OR NOT policy_wire @> (to_jsonb(policy)-'policy_bytes') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    parent:=dayu_platform._read_common_forward_endpoint_parent_v1(common,unit,binding);
    document:=parent->'document';

    -- 精确端点是待验证的证据范围，只采集原生 OFFICIAL_UNADJUSTED_CLOSE；不决定正式窗口算法。
    FOR endpoint IN SELECT * FROM (VALUES
        (0,'TARGET_START',unit.security_id,common.return_observation_start_at),
        (1,'TARGET_END',unit.security_id,common.return_observation_end_at),
        (2,'BENCHMARK_START',binding.benchmark_security_id,common.return_observation_start_at),
        (3,'BENCHMARK_END',binding.benchmark_security_id,common.return_observation_end_at)
    ) x(member_order,role,security_id,event_at) ORDER BY member_order LOOP
        SELECT q.value INTO STRICT quote FROM json_array_elements(document->'quotes') q
        WHERE (q.value->>'security_id')::uuid=endpoint.security_id
          AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE'
          AND (q.value->>'event_at')::timestamptz=endpoint.event_at
          AND (q.value->>'published_at')::timestamptz<=common.cutoff_at;
        raw:=quote->'source_record'->'raw_record';
        ordinal:=(quote->>'ordinal')::bigint;
        record_key:=quote->'source_record'->>'source_record_key';
        IF (quote->>'price_minor')::numeric<=0
           OR (quote->>'published_at')::timestamptz<endpoint.event_at
           OR (quote->'quantity_unit'->>'security_id')::uuid IS DISTINCT FROM endpoint.security_id
           OR (quote->'calendar_session'->'source')::jsonb IS DISTINCT FROM (document->'knowledge'->'calendar')::jsonb
           OR ordinal=ANY(ordinals) OR record_key=ANY(record_keys)
           OR 1<>(SELECT count(*) FROM json_array_elements(document->'coverage'->'records') e
                  WHERE e.value::jsonb=(quote->'source_record')::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF raw->>'kind'<>'INLINE' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_FORWARD_ENDPOINT_SLICE_UNAVAILABLE';
        END IF;
        raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
        IF octet_length(raw_bytes)=0 OR octet_length(raw_bytes) IS DISTINCT FROM (raw->>'byte_length')::bigint
           OR encode(sha256(raw_bytes),'hex') IS DISTINCT FROM raw->>'raw_sha256' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        currency_unit:=COALESCE(currency_unit,(quote->'currency_unit')::jsonb);
        quantity_units:=array_append(quantity_units,(quote->'quantity_unit')::jsonb);
        IF (quote->'currency_unit')::jsonb IS DISTINCT FROM currency_unit
           OR (endpoint.member_order IN (1,3) AND quantity_units[endpoint.member_order] IS DISTINCT FROM
                    quantity_units[endpoint.member_order+1]) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        ordinals:=array_append(ordinals,ordinal);
        record_keys:=array_append(record_keys,record_key);
        members:=array_append(members,json_build_object('role',endpoint.role,'quote',quote,'raw_sha256',raw->>'raw_sha256'));
    END LOOP;
    RETURN json_build_object('market_artifact',parent->'artifact','market_event_snapshot_sha256',common.market_snapshot_sha256,
        'policy_wire_sha256',binding.policy_bytes_sha256,'evaluation_policy_sha256',common.evaluation_policy_sha256,
        'return_method_version',common.return_method_version,'members',members);
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation OR datetime_field_overflow THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_common_forward_endpoint_parent_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.quant_experiment_units,dayu_platform.staged_forward_market_bindings_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._prove_common_forward_exact_endpoints_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_common_forward_endpoint_parent_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.quant_experiment_units,dayu_platform.staged_forward_market_bindings_v1),
    dayu_platform._prove_common_forward_exact_endpoints_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
