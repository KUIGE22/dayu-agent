-- SELL FILL 沿用配置绑定下的原行情、可交易性和日历读取，只切换已封存的来源人口。
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    body text;
    owner_oid constant oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    invalid constant text:='SHADOW_SELL_FILL_SOURCE_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p
    WHERE p.oid=pg_catalog.to_regprocedure('dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(uuid,uuid)');
    IF original.proowner<>owner_oid OR original.prokind<>'f' OR NOT original.proretset
       OR original.prosecdef OR original.prorettype<>'pg_catalog.record'::pg_catalog.regtype
       OR original.provolatile<>'s' OR original.proisstrict OR original.proparallel<>'u'
       OR original.prolang IS DISTINCT FROM (SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
       OR original.proconfig IS DISTINCT FROM ARRAY[
           'search_path=pg_catalog, dayu_shadow_execution, dayu_fill_control, dayu_platform, pg_temp',
           'row_security=on','TimeZone=UTC']
       OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
           COALESCE(original.proacl,pg_catalog.acldefault('f',owner_oid))) a
           WHERE a.grantee<>owner_oid AND a.privilege_type='EXECUTE')
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
            IS DISTINCT FROM '9e09a1c5f28ac63d3e1514c8929d94b0c576b1fbf29fc24b343775d046772bef' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    body:=pg_catalog.replace(pg_catalog.replace(original.prosrc,
        '_read_single_buy_population_v1','_read_single_sell_population_v1'),
        '_resolve_shadow_fill_market_source_v1','_resolve_shadow_sell_admission_market_v1');
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')
         IS DISTINCT FROM '9c126a9a41926398dc3878664b6c3eebd2c2c0f7c3314d4259998c0340f0a590' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE pg_catalog.format(
        'CREATE FUNCTION dayu_shadow_execution._select_shadow_sell_fill_sources_snapshot_v1(p_tenant uuid,p_request uuid) '
        'RETURNS TABLE (config_sha256 character(64),decision text,quote json,quote_raw_bytes bytea,market_artifact json, '
        'market_event_snapshot_sha256 character(64),tradability json,tradability_raw_bytes bytea, '
        'market_date date,next_open_at timestamptz,settlement_deadline_at timestamptz) '
        'LANGUAGE plpgsql STABLE SECURITY INVOKER '
        'SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp '
        'SET row_security=on SET TimeZone=''UTC'' AS %L',body);
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

-- 调用方持有资源锁。本读取再次核对原应用领取，然后采样数据库时间。
CREATE FUNCTION dayu_shadow_execution._capture_locked_sell_fill_source_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS TABLE (
    config_sha256 character(64),decision text,quote json,quote_raw_bytes bytea,
    market_event_snapshot_sha256 character(64),tradability json,tradability_raw_bytes bytea,
    market_date date,next_open_at timestamptz,simulation_policy_sha256 character(64),occurred_at timestamptz,
    execution_window_id uuid,config_fill_limit numeric,market_artifact json,
    policy dayu_platform.quant_policy_snapshots,unit_policy_artifact json,unit_fill_limit numeric,
    source_evidence_bytes bytea
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $source$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests;
    cfg dayu_fill_control.producer_config_v1;
    config_doc json;
    selected record;
    policy_source record;
    line dayu_platform.trade_proposal_lines;
    risk dayu_platform.risk_verdicts;
    raw_tradability json;
    invalid constant text:='SHADOW_SELL_FILL_SOURCE_INVALID';
BEGIN
    IF CURRENT_USER<>'dayu_platform_function_owner' OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    cfg:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(c.config_bytes) INTO STRICT config_doc
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_tenant,cfg.config_artifact_id,cfg.config_artifact_version,cfg.config_artifact_content_sha256) c
    WHERE c.config_sha256=cfg.config_hash AND cfg.producer_rule_version=1;

    SELECT s.* INTO STRICT selected
    FROM dayu_shadow_execution._select_shadow_sell_fill_sources_snapshot_v1(p_tenant,p_request) s;
    execution_window_id:=(config_doc->'window'->>'execution_window_id')::uuid;
    config_fill_limit:=(config_doc->'selection'->>'max_fill_quantity_per_event')::numeric;
    IF (selected.config_sha256=cfg.config_hash AND selected.decision IN ('CANDIDATE','NO_FILL')
        AND selected.market_artifact IS NOT NULL AND selected.market_event_snapshot_sha256 IS NOT NULL
        AND selected.tradability IS NOT NULL AND selected.tradability_raw_bytes IS NOT NULL
        AND (selected.quote IS NULL)=(selected.quote_raw_bytes IS NULL)
        AND (selected.tradability->>'execution_window_id')::uuid=execution_window_id
        AND (selected.decision='CANDIDATE')=(selected.quote IS NOT NULL AND (selected.tradability->>'tradable')::boolean)
        AND config_fill_limit>0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p AS policy_row,pop.line AS proposal_line,pop.risk AS verdict INTO STRICT policy_source
    FROM dayu_shadow_execution._read_single_sell_population_v1(p_tenant,p_request) pop
    CROSS JOIN LATERAL (SELECT (pop.line).*) l
    JOIN dayu_platform.quant_experiment_units u USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
    JOIN dayu_platform.quant_experiments e USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_platform.baseline_allocation_batches b USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,baseline_allocation_batch_id,baseline_version,baseline_sha256)
    JOIN dayu_platform.quant_policy_snapshots p ON (
        p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256
    )=(u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    WHERE (p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            =(b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
      AND (p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            =(e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
      AND b.state='SEALED' AND b.row_version=1 AND b.sealed_at IS NOT NULL
      AND p.state='SEALED' AND p.sealed_at IS NOT NULL
      AND u.market_event_snapshot_sha256=selected.market_event_snapshot_sha256;
    policy:=policy_source.policy_row;
    line:=policy_source.proposal_line;
    risk:=policy_source.verdict;

    IF selected.quote IS NOT NULL THEN
        SELECT u.unit_policy_artifact,u.unit_fill_limit INTO STRICT unit_policy_artifact,unit_fill_limit
        FROM dayu_shadow_execution._read_initial_buy_fill_unit_limit_v1(
            p_tenant,cfg.config_hash,policy,line.security_id,risk.lot_size,
            pg_catalog.json_build_object('window',config_doc->'window',
                'market',pg_catalog.json_build_object('quote',selected.quote),
                'calendar',pg_catalog.json_build_object('artifact',config_doc->'calendar'))) u;
        IF (unit_fill_limit>=config_fill_limit AND (selected.quote->>'security_id')::uuid=line.security_id
            AND selected.quote->'currency_unit'->>'currency'=policy.currency::text) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;

    config_sha256:=cfg.config_hash;
    simulation_policy_sha256:=cfg.config_hash;
    decision:=selected.decision;
    quote:=selected.quote;
    quote_raw_bytes:=selected.quote_raw_bytes;
    market_event_snapshot_sha256:=selected.market_event_snapshot_sha256;
    market_artifact:=selected.market_artifact;
    tradability:=selected.tradability;
    tradability_raw_bytes:=selected.tradability_raw_bytes;
    market_date:=selected.market_date;
    next_open_at:=selected.next_open_at;
    raw_tradability:=dayu_platform.parse_pg_retained_canonical_document_v1(tradability_raw_bytes);
    -- 证据字节可重算，执行时间和可变领取令牌不进入经济操作身份。
    source_evidence_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema','investment.shadow-sell-fill-source/v1','tenant_id',p_tenant,
        'request',pg_catalog.json_build_object('request_id',p_request,
            'request_record_sha256',request_row.request_record_sha256,'job_run_id',p_job,
            'proposal_id',request_row.proposal_id,'proposal_version',request_row.proposal_version,
            'proposal_sha256',request_row.proposal_sha256),
        'config',pg_catalog.json_build_object('producer_rule_version',cfg.producer_rule_version,
            'producer_body_sha256',cfg.producer_body_sha256,'config_version',cfg.config_version,'config_hash',cfg.config_hash,
            'artifact_id',cfg.config_artifact_id,'artifact_version',cfg.config_artifact_version,
            'artifact_content_sha256',cfg.config_artifact_content_sha256,'producer_receipt_sha256',cfg.producer_receipt_sha256,
            'fill_limit',dayu_platform.knowledge_numeric_json_v1(config_fill_limit)::json),
        'window',config_doc->'window','decision',decision,
        'market',pg_catalog.json_build_object('snapshot_sha256',market_event_snapshot_sha256,
            'artifact',market_artifact,'quote',quote,'raw_sha256',pg_catalog.encode(pg_catalog.sha256(quote_raw_bytes),'hex')),
        'tradability',pg_catalog.json_build_object('artifact',config_doc->'selection'->'tradability_source',
            'ordinal',tradability->'record_ordinal','record',raw_tradability,'source_record',tradability->'source_record',
            'raw_sha256',pg_catalog.encode(pg_catalog.sha256(tradability_raw_bytes),'hex')),
        'calendar',pg_catalog.json_build_object('artifact',config_doc->'calendar',
            'market_date',pg_catalog.to_char(market_date,'YYYY-MM-DD'),
            'next_open_pg_us',dayu_platform.knowledge_timestamp_json_v1(next_open_at)::json),
        'policy',pg_catalog.json_build_object('policy_snapshot_id',policy.policy_snapshot_id,
            'policy_snapshot_version',policy.policy_snapshot_version,'policy_snapshot_sha256',policy.policy_snapshot_sha256,
            'fee_tax_slippage_sha256',policy.fee_tax_slippage_sha256,'currency',policy.currency,
            'policy_bytes_sha256',pg_catalog.encode(pg_catalog.sha256(policy.policy_bytes),'hex')),
        'unit_policy',pg_catalog.json_build_object('artifact',unit_policy_artifact,
            'fill_limit',dayu_platform.knowledge_numeric_json_v1(unit_fill_limit)::json)),1);

    IF decision='CANDIDATE' THEN
        occurred_at:=pg_catalog.clock_timestamp();
        IF (pg_catalog.isfinite(occurred_at) AND pg_catalog.isfinite(market_date) AND pg_catalog.isfinite(next_open_at)
            AND occurred_at>=(quote->>'published_at')::timestamptz
            AND occurred_at>=(raw_tradability->>'published_at')::timestamptz AND occurred_at<next_open_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_TIME_INVALID';
        END IF;
    END IF;
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$source$;

ALTER FUNCTION dayu_shadow_execution._select_shadow_sell_fill_sources_snapshot_v1(uuid,uuid)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._capture_locked_sell_fill_source_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._select_shadow_sell_fill_sources_snapshot_v1(uuid,uuid),
    dayu_shadow_execution._capture_locked_sell_fill_source_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
