-- 私有已批准行情。使用已封存单元和 Q0 槽，允许 O16 在 Q22/Q23 首写前核验。
CREATE FUNCTION dayu_shadow_execution._read_shadow_q0_approved_market_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,p_slot uuid
) RETURNS TABLE (
    market_artifact json,market_event_snapshot_sha256 character,quote json,quote_raw_bytes bytea,
    reference_price_minor numeric,lot_size numeric,quote_event_at timestamptz,config_hash character,
    calendar_artifact json,unit_policy_artifact json,knowledge_cutoff_at timestamptz
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    selected record;
    manifest record;
    config_doc json;
    market_doc json;
    policy_doc json;
    market_receipt json;
    manifest_receipt json;
    market_roster json[];
    manifest_roster json[];
    source json;
    unit_source json;
    unit_policy json;
    market_source json;
    calendar_source json;
    config_window json;
    raw_record json;
    cutoff timestamptz;
    event_at timestamptz;
    published_at timestamptz;
    max_age_us bigint;
    invalid constant text:='SHADOW_Q0_APPROVED_MARKET_INVALID';
BEGIN
    IF CURRENT_USER<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    SELECT c.* INTO STRICT config FROM dayu_fill_control.producer_config_v1 c
    WHERE c.tenant_id=p_tenant AND c.is_current AND c.retired_at IS NULL;
    IF dayu_fill_control._verified_fill_config_hash_v1(config) IS DISTINCT FROM config.config_hash THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(c.config_bytes) INTO STRICT config_doc
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_tenant,config.config_artifact_id,config.config_artifact_version,config.config_artifact_content_sha256) c
    WHERE c.config_sha256=config.config_hash;
    market_source:=config_doc->'selection'->'market_price_source';
    calendar_source:=config_doc->'calendar';
    config_window:=config_doc->'window';
    cutoff:=(config_window->>'knowledge_cutoff')::timestamptz;
    max_age_us:=(config_doc->'selection'->>'max_quote_age_us')::bigint;

    SELECT a.artifact_content_sha256,a.inline_bytes,a.producer_receipt_bytes,a.media_type,a.content_mode,
           m.market_event_snapshot_sha256,m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256,
           d.timezone_name,u.security_id,s.currency,slot.execution_window_id,p.policy_bytes,p.sealed_at AS policy_sealed_at
    INTO STRICT selected
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_decision_slots slot USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id
    )
    JOIN dayu_platform.quant_input_snapshots i USING (
        tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
        market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256
    )
    JOIN dayu_platform.quant_data_snapshots d USING (
        tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256
    )
    JOIN dayu_platform.quant_market_event_snapshots m USING (
        tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256
    )
    JOIN dayu_platform.quant_artifacts a
      ON (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
       = (m.tenant_id,m.artifact_id,m.artifact_version,m.artifact_content_sha256)
     AND (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
       = (d.tenant_id,d.artifact_id,d.artifact_version,d.artifact_content_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_o08_policy_source.seal_receipts_v1 sealed
      ON (sealed.tenant_id,sealed.policy_snapshot_id,sealed.policy_snapshot_version,sealed.policy_snapshot_sha256)
       = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
     AND sealed.sealed_policy IS NOT DISTINCT FROM p
    JOIN dayu_platform.securities s ON s.id=u.security_id AND s.currency=p.currency
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND slot.decision_slot_id=p_slot AND slot.arm_code='Q0'
      AND u.unit_state='ELIGIBLE' AND u.eligibility_result='ELIGIBLE'
      AND i.state='SEALED' AND d.state='SEALED' AND m.state='SEALED'
      AND p.state='SEALED' AND p.row_version=1 AND p.sealed_at IS NOT NULL
      AND (d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256)=(m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256)
      AND a.content_mode='INLINE' AND a.media_type='application/json' AND a.state='SEALED'
      AND a.schema_name='investment.market-price-input' AND a.schema_version=1
      AND (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.state,a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        = (p_tenant,(market_source->>'artifact_id')::uuid,(market_source->>'artifact_version')::bigint,
           market_source->>'artifact_content_sha256',market_source->>'schema_name',
           (market_source->>'schema_version')::integer,market_source->>'state',market_source->>'producer_receipt_schema_name',
           (market_source->>'producer_receipt_schema_version')::integer,market_source->>'producer_receipt_sha256');

    -- 原审批绑定实际行情和每个来源成员的原始字节及配置摘要。
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,market_source,config.config_hash);
    market_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.inline_bytes);
    market_receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',market_source,'producer_receipt_bytes_hex',encode(selected.producer_receipt_bytes,'hex'),
        'media_type',selected.media_type,'content_mode',selected.content_mode));
    market_roster:=dayu_platform.sources_pg_retained_market_price_input_v1(market_doc,market_source,market_receipt);
    FOREACH source IN ARRAY market_roster LOOP
        PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
            p_tenant,dayu_platform.intrinsic_pg_retained_source_v1(source),config.config_hash);
    END LOOP;

    policy_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.policy_bytes);
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(policy_doc->'reference_max_age_microseconds');
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(market_roster),1)
         IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(market_receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(market_source,market_doc,'INLINE',NULL,market_roster)
         IS DISTINCT FROM selected.artifact_content_sha256::text
       OR (market_doc->'knowledge')::jsonb IS DISTINCT FROM (policy_doc->'knowledge')::jsonb
       OR (market_doc->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM selected.as_of_at
       OR (market_doc->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM selected.cutoff_at
       OR market_doc->'knowledge'->>'timezone_name' IS DISTINCT FROM selected.timezone_name
       OR (market_doc->'knowledge'->'window')::jsonb IS DISTINCT FROM (config_window::jsonb-'knowledge_cutoff')
       OR (config_window->>'execution_window_id')::uuid IS DISTINCT FROM selected.execution_window_id
       OR (market_doc->'knowledge'->'calendar')::jsonb IS DISTINCT FROM calendar_source::jsonb
       OR calendar_source->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
       OR cutoff>LEAST(selected.as_of_at,selected.cutoff_at)
       OR max_age_us>(policy_doc->>'reference_max_age_microseconds')::bigint
       OR config_doc->'selection'->>'quote_purpose' IS DISTINCT FROM 'OFFICIAL_UNADJUSTED_CLOSE' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 原封存 Q09 的单元清单独立提供证券映射、价格单位、数量单位和 lot size。
    unit_source:=policy_doc->'unit_policy_manifest';
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(unit_source);
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) AS document,
           a.producer_receipt_bytes,a.media_type,a.content_mode
    INTO STRICT manifest FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.state,a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        = (p_tenant,(unit_source->>'artifact_id')::uuid,(unit_source->>'artifact_version')::bigint,
           unit_source->>'artifact_content_sha256','investment.execution-unit-policy-manifest',1,'SEALED',
           unit_source->>'producer_receipt_schema_name',(unit_source->>'producer_receipt_schema_version')::integer,
           unit_source->>'producer_receipt_sha256')
      AND a.content_mode='INLINE' AND a.media_type='application/json' AND a.sealed_at<=selected.policy_sealed_at;
    manifest_receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',unit_source,'producer_receipt_bytes_hex',encode(manifest.producer_receipt_bytes,'hex'),
        'media_type',manifest.media_type,'content_mode',manifest.content_mode));
    manifest_roster:=dayu_platform.sources_pg_retained_execution_unit_policy_manifest_v1(
        manifest.document,unit_source,manifest_receipt);
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(manifest_roster),1)
         IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(manifest_receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
            unit_source,manifest.document,'INLINE',NULL,manifest_roster)
         IS DISTINCT FROM policy_doc->>'unit_policy_manifest_root_sha256'
       OR (manifest.document->'knowledge')::jsonb IS DISTINCT FROM (policy_doc->'knowledge')::jsonb
       OR (manifest.document->'currency_unit')::jsonb IS DISTINCT FROM (policy_doc->'currency_unit')::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT entry.value INTO STRICT unit_policy FROM json_array_elements(manifest.document->'unit_policies') entry
    WHERE entry.value->>'security_id'=selected.security_id::text;

    -- 原 BUY 参考价要求唯一正式收盘报价，再应用 FILL 的日期、时窗与新鲜度规则。
    SELECT q.value INTO STRICT quote
    FROM json_array_elements(market_doc->'quotes') q
    WHERE q.value->>'security_id'=selected.security_id::text AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE';
    event_at:=(quote->>'event_at')::timestamptz;
    published_at:=(quote->>'published_at')::timestamptz;
    reference_price_minor:=(quote->>'price_minor')::numeric;
    lot_size:=(unit_policy->>'lot_size')::numeric;
    IF (reference_price_minor>0 AND lot_size>0
        AND quote->'currency_unit'->>'currency'=selected.currency::text
        AND quote->'quantity_unit'->>'security_id'=selected.security_id::text
        AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
        AND (quote->'currency_unit')::jsonb=(unit_policy->'currency_unit')::jsonb
        AND (quote->'quantity_unit')::jsonb=(unit_policy->'quantity_unit')::jsonb
        AND (quote->'instrument')::jsonb=(unit_policy->'execution_instrument')::jsonb
        AND event_at>=(config_window->>'window_start')::timestamptz
        AND event_at<(config_window->>'window_end')::timestamptz
        AND event_at<=published_at AND published_at<=cutoff
        AND EXTRACT(EPOCH FROM (cutoff-event_at))*1000000<=max_age_us
       ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 原日历入口复核当前配置的审批、会话 ordinal/ID 及报价所在开盘区间。
    PERFORM 1 FROM dayu_shadow_execution._read_shadow_fill_calendar_session_v1(
        p_tenant,config.config_hash,calendar_source,quote,
        (config_doc->'settlement'->>'deadline_after_open_us')::bigint);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    raw_record:=quote->'source_record'->'raw_record';
    IF raw_record->>'kind'='INLINE' THEN
        quote_raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw_record->>'bytes_base64');
    ELSE
        quote_raw_bytes:=dayu_shadow_execution._read_shadow_fill_source_slice_v1(p_tenant,raw_record);
    END IF;
    IF quote_raw_bytes IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    market_artifact:=market_source;
    market_event_snapshot_sha256:=selected.market_event_snapshot_sha256;
    quote_event_at:=event_at;
    config_hash:=config.config_hash;
    calendar_artifact:=calendar_source;
    unit_policy_artifact:=unit_source;
    knowledge_cutoff_at:=cutoff;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_shadow_q0_approved_market_v1(uuid,uuid,bigint,character,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_shadow_q0_approved_market_v1(uuid,uuid,bigint,character,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

-- O26 对已封存 Q22/Q23 增加独立回显约束，价格/整手仍源于同一个批准行情入口。
CREATE FUNCTION dayu_shadow_execution._read_o26_eligible_market_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,
    p_slot uuid,p_baseline uuid,p_baseline_version bigint,p_baseline_sha character,
    p_line_ordinal integer,p_line_sha character
) RETURNS TABLE (
    market_artifact json,market_event_snapshot_sha256 character,quote json,quote_raw_bytes bytea,
    reference_price_minor numeric,lot_size numeric,quote_event_at timestamptz,config_hash character
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved record;
    retained record;
    invalid constant text:='O26_ELIGIBLE_MARKET_SOURCE_INVALID';
BEGIN
    BEGIN
        SELECT * INTO STRICT approved FROM dayu_shadow_execution._read_shadow_q0_approved_market_v1(
            p_tenant,p_unit,p_unit_version,p_unit_sha,p_slot);
    EXCEPTION WHEN check_violation THEN
        IF SQLERRM<>'SHADOW_Q0_APPROVED_MARKET_INVALID' THEN RAISE; END IF;
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END;
    SELECT l.reference_price_minor,l.lot_size INTO STRICT retained
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_decision_slots s USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id
    )
    JOIN dayu_platform.baseline_allocation_lines l USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code
    )
    JOIN dayu_platform.baseline_allocation_batches b USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
        baseline_allocation_batch_id,baseline_version,baseline_sha256
    )
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND s.decision_slot_id=p_slot AND s.arm_code='Q0'
      AND (l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,l.line_ordinal,l.line_sha256)
        = (p_baseline,p_baseline_version,p_baseline_sha,p_line_ordinal,p_line_sha)
      AND (b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
        = (u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
      AND b.state='SEALED' AND b.row_version=1 AND b.sealed_at IS NOT NULL;
    IF (retained.reference_price_minor,retained.lot_size)
       IS DISTINCT FROM (approved.reference_price_minor,approved.lot_size) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN QUERY SELECT approved.market_artifact,approved.market_event_snapshot_sha256,approved.quote,
        approved.quote_raw_bytes,approved.reference_price_minor,approved.lot_size,approved.quote_event_at,approved.config_hash;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_o26_eligible_market_v1(uuid,uuid,bigint,character,uuid,uuid,bigint,character,integer,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_o26_eligible_market_v1(
    uuid,uuid,bigint,character,uuid,uuid,bigint,character,integer,character
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
