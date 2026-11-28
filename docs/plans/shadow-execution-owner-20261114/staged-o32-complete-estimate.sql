-- 合成候选。只规划已认证 C1 COMPLETE 的 Q33；原 O32 事务负责持久化和结算。
-- 本候选用独立的 Q33 UUID 与内容摘要域。没有为 NOT_SENT 创设准入估算。
CREATE FUNCTION dayu_platform._assert_staged_q33_complete_sources_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF current_user<>'dayu_platform_function_owner'
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role')<>'origin'
       OR EXISTS (
           SELECT 1
           FROM (VALUES
              ('dayu_platform.model_pricing_snapshots'::regclass,'tr_q025_storage_v1','guard_q025_storage_v1()',
                 'fd57655ebc6807c2b8fc240de1eee396f05dbdb5310b7ce0eb0acb1dde4675e7'),
              ('dayu_platform.agent_research_invocation_results'::regclass,'tr_q031_storage_v1','guard_q031_storage_v1()',
                 '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'),
              ('dayu_platform.configured_cost_estimates'::regclass,'tr_q033_storage_v1','guard_q033_storage_v1()',
                 '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152')
           ) expected(rel,name,signature,body_sha)
           JOIN pg_class c ON c.oid=expected.rel
           LEFT JOIN pg_trigger t ON (t.tgrelid,t.tgname)=(expected.rel,expected.name)
           LEFT JOIN pg_proc p ON p.oid=t.tgfoid
           WHERE (c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(expected.rel)
                  AND t.tgenabled='A' AND t.tgtype=27 AND t.tgparentid=0 AND t.tgconstraint=0
                  AND t.tgnargs=0 AND t.tgqual IS NULL AND t.tgattr::text=''
                  AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
                  AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
                  AND p.oid=to_regprocedure('dayu_platform.'||expected.signature)
                  AND p.proowner=current_user::regrole::oid AND p.prorettype='trigger'::regtype
                  AND p.prokind='f' AND p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
                  AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
                  AND NOT (p.proisstrict OR p.proretset OR p.proleakproof)
                  AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
                  AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
                  AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                                  WHERE a.grantee<>p.proowner)) IS NOT TRUE
       )
       OR EXISTS (
           SELECT 1
           FROM (VALUES ('dayu_platform.configured_cost_estimates'::regclass),
                        ('dayu_platform.agent_research_invocation_results'::regclass)) rel(id)
           CROSS JOIN (VALUES ('dayu_platform_app'::regrole),('dayu_platform_audit'::regrole),
                              ('dayu_platform_system_executor'::regrole)) actor(role)
           WHERE has_any_column_privilege(actor.role,rel.id,'INSERT,UPDATE')
              OR has_table_privilege(actor.role,rel.id,'DELETE,TRUNCATE')
       )
       OR EXISTS (
           SELECT 1 FROM (VALUES
               ('_read_staged_o31_billing_source_v1(dayu_platform.agent_research_invocations)',
                'b7119530afdeec121c5eb0def2c44d35a27d215f88727d179f7bb3fcc16f2555','record',true,true),
               ('_assert_staged_o31_native_v1()',
                '1b93a9f0afdcb05026d336942497200dce15209681dac480b2adb3cec4aab554','void',false,false)
           ) expected(signature,body_sha,type_name,returns_set,uses_utc)
           LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||expected.signature)
           WHERE (p.proowner=current_user::regrole::oid AND p.prorettype=to_regtype(expected.type_name)
                  AND p.prokind='f' AND p.provolatile='s' AND p.proparallel='u' AND p.proretset=expected.returns_set
                  AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
                  AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof)
                  AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                     ||CASE WHEN expected.uses_utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
                  AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
                  AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                                  WHERE a.grantee<>p.proowner)) IS NOT TRUE
       ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_Q33_COMPLETE_GUARDS_INVALID'; END IF;
    PERFORM dayu_platform._assert_staged_o31_native_v1();
END;
$body$;

-- C1 原用量记录恰含八个计数，先验证原字节和独立摘要，再投影 SQL bigint。
CREATE FUNCTION dayu_platform._read_staged_q33_c1_usage_v1(p_receipt jsonb)
RETURNS TABLE(usage_kind text,counters bigint[])
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    raw bytea;
    usage_document jsonb;
    known bigint;
    keys constant text[]:=ARRAY['uncached_input_tokens','cached_read_input_tokens','cache_creation_input_tokens',
        'ordinary_output_tokens','reasoning_tokens','input_tokens','output_tokens','total_tokens'];
    invalid constant text:='STAGED_Q33_COMPLETE_SOURCE_INVALID';
BEGIN
    raw:=dayu_platform.decode_pg_retained_canonical_base64_v1(p_receipt->>'usage_observation_bytes');
    usage_document:=dayu_platform.parse_pg_retained_canonical_document_v1(raw)::jsonb;
    usage_kind:=usage_document->>'kind';
    IF (jsonb_typeof(usage_document)='object' AND usage_document ?& (keys||ARRAY['schema_version','kind'])
        AND (SELECT count(*) FROM jsonb_object_keys(usage_document))=10
        AND usage_document->'schema_version'='1'::jsonb
        AND usage_kind IN ('NOT_OBSERVED','UNAVAILABLE','PARTIAL','COMPLETE')
        AND encode(sha256(convert_to('dayu.agent.provider-usage/v1','UTF8')||decode('00','hex')||raw),'hex')
            =p_receipt->>'usage_observation_sha256') IS NOT TRUE
       OR EXISTS (SELECT 1 FROM unnest(keys) n(key)
            WHERE jsonb_typeof(usage_document->n.key)<>'null'
              AND (jsonb_typeof(usage_document->n.key)='number'
                   AND (usage_document->>n.key) COLLATE "C"~'^(0|[1-9][0-9]{0,18})$') IS NOT TRUE) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg((usage_document->>n.key)::bigint ORDER BY n.ordinality),
           count(usage_document->>n.key)
        INTO counters,known
    FROM unnest(keys) WITH ORDINALITY n(key,ordinality);
    IF (usage_kind IN ('NOT_OBSERVED','UNAVAILABLE') AND known<>0)
       OR (usage_kind='PARTIAL' AND known NOT BETWEEN 1 AND 7)
       OR (usage_kind='COMPLETE' AND known<>8)
       OR (counters[6]<>counters[1]::numeric+counters[2]::numeric+counters[3]::numeric)
       OR (counters[7]<>counters[4]::numeric+counters[5]::numeric)
       OR (counters[8]<>counters[6]::numeric+counters[7]::numeric) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Canonical Q33 digest fields are ordered native values excluding the digest itself.
-- Decimal amount is emitted as integer text and the timestamp uses native PostgreSQL epoch microseconds.
CREATE FUNCTION dayu_platform._staged_q33_complete_preimage_v1(estimate dayu_platform.configured_cost_estimates)
RETURNS bytea
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT convert_to('DAYU_STAGED_Q33_COMPLETE_ESTIMATE_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
           estimate.tenant_id,estimate.experiment_id,estimate.experiment_version,estimate.experiment_config_sha256,
           estimate.invocation_id,estimate.invocation_version,estimate.intent_sha256,
           estimate.result_id,estimate.result_version,estimate.result_sha256,estimate.usage_observation_sha256,
           estimate.pricing_snapshot_id,estimate.pricing_snapshot_version,estimate.pricing_snapshot_sha256,
           estimate.estimate_id,estimate.estimate_version,estimate.request_count,estimate.usage_report_count,
           estimate.uncached_input_tokens,estimate.cached_read_input_tokens,estimate.cache_creation_input_tokens,
           estimate.ordinary_output_tokens,estimate.reasoning_tokens,estimate.input_tokens,estimate.output_tokens,
           estimate.total_tokens,estimate.usage_kind,estimate.estimate_kind,estimate.estimate_minor::text,
           estimate.currency,estimate.formula_version,dayu_platform.knowledge_timestamp_json_v1(estimate.created_at)::json),1)
$body$;

CREATE FUNCTION dayu_platform._plan_staged_q33_complete_v1(
    p_inv dayu_platform.agent_research_invocations,p_request dayu_platform.model_provider_request_receipts,
    p_terminal jsonb,p_usage_sha text,p_hold dayu_platform.model_budget_reservations,
    p_account dayu_platform.model_budget_accounts,p_stamp timestamptz
) RETURNS dayu_platform.configured_cost_estimates
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    reservation dayu_platform.model_budget_reservations%ROWTYPE;
    account dayu_platform.model_budget_accounts%ROWTYPE;
    result_source dayu_platform.agent_research_invocation_results%ROWTYPE;
    price dayu_platform.model_pricing_snapshots%ROWTYPE;
    planned dayu_platform.configured_cost_estimates%ROWTYPE;
    source record;
    item record;
    usage record;
    raw_envelope bytea;
    envelope jsonb;
    history jsonb;
    receipt jsonb;
    prior_receipt jsonb;
    terminal_counts bigint[];
    prior_counts bigint[];
    expected_states text[];
    request_fingerprint text;
    not_observed_sha text;
    elapsed_us numeric;
    last_us numeric;
    weighted_units numeric;
    minor_units numeric;
    estimate_minor numeric;
    residue numeric;
    rates numeric[];
    micros_divisor constant numeric:=1000000000000000000000000;
    rate_scale constant numeric:=1000000000000000000;
    major_ceiling_units constant numeric:=99999999999999999999999999999999999999000000;
    minor_scales constant numeric[]:=ARRAY[1,10,100,1000,10000,100000,1000000];
    invalid constant text:='STAGED_Q33_COMPLETE_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._assert_staged_q33_complete_sources_v1();
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version,p_inv.intent_sha256);
    IF invocation IS DISTINCT FROM p_inv THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT r.* INTO STRICT reservation FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.budget_account_id,r.budget_account_version,r.period_start,r.period_end,r.currency,
           r.budget_policy_sha256,r.reservation_id,r.reservation_fingerprint,r.budget_subject_id,
           r.budget_subject_version,r.budget_subject_sha256)
        =(p_inv.tenant_id,p_inv.budget_account_id,p_inv.budget_account_version,p_inv.period_start,p_inv.period_end,
           p_inv.currency,p_inv.budget_policy_sha256,p_inv.reservation_id,p_inv.reservation_fingerprint,
           p_inv.budget_subject_id,p_inv.budget_subject_version,p_inv.budget_subject_sha256);
    SELECT a.* INTO STRICT account FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,
           a.budget_policy_sha256,a.provider_billing_account_id,a.provider_account_version,a.provider_account_digest,a.route_digest)
        =(p_inv.tenant_id,p_inv.budget_account_id,p_inv.budget_account_version,p_inv.period_start,p_inv.period_end,
           p_inv.currency,p_inv.budget_policy_sha256,p_inv.provider_billing_account_id,p_inv.provider_account_version,
           p_inv.provider_account_digest,p_inv.route_digest);
    IF reservation IS DISTINCT FROM p_hold OR account IS DISTINCT FROM p_account
       OR (reservation.max_hold_minor>=0 AND reservation.max_hold_minor NOT IN ('NaN','Infinity','-Infinity')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT s.* INTO STRICT source FROM dayu_platform._read_staged_o31_billing_source_v1(invocation) s;
    IF (source.request,source.terminal_receipt,source.terminal_usage_sha256)
        IS DISTINCT FROM (p_request,p_terminal,p_usage_sha) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO STRICT result_source FROM dayu_platform.agent_research_invocation_results r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.sink_key_sha256,r.original_invocation_attempt_id,
           r.host_outcome,r.consumption_disposition,r.usage_observation_sha256)
        =(invocation.tenant_id,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256,invocation.sink_key_sha256,
          invocation.original_invocation_attempt_id,'RESULT_COMMITTED','USABLE',p_usage_sha);
    SELECT o.envelope_bytes INTO STRICT raw_envelope FROM dayu_platform.agent_run_outcome_commits o
    WHERE (o.tenant_id,o.job_run_id,o.correlation_id,o.reserved_host_run_id,o.sink_key_sha256,
           o.original_invocation_attempt_id,o.original_invocation_attempt_fence,o.original_invocation_attempt_token_sha256,
           o.completing_attempt_id,o.envelope_sha256,o.result_document_sha256,o.host_outcome,o.committed_at,o.result_document_bytes)
        =(invocation.tenant_id,invocation.job_run_id,invocation.correlation_id,invocation.reserved_host_run_id,invocation.sink_key_sha256,
          invocation.original_invocation_attempt_id,invocation.original_invocation_attempt_fence,
          invocation.original_invocation_attempt_token_sha256,result_source.completing_attempt_id,
          result_source.generic_envelope_sha256,result_source.generic_result_document_sha256,'RESULT_COMMITTED',
          result_source.committed_at,result_source.result_bytes);
    IF (isfinite(p_stamp) AND isfinite(p_request.occurred_at) AND isfinite(result_source.committed_at)
        AND invocation.created_at<=p_request.occurred_at AND p_request.occurred_at<=result_source.committed_at
        AND result_source.committed_at<=p_stamp) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    envelope:=dayu_platform.parse_pg_retained_canonical_document_v1(raw_envelope)::jsonb;
    history:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_platform.decode_pg_retained_canonical_base64_v1(envelope->>'lifecycle_receipt_set_canonical_bytes'))::jsonb;
    IF (history ?& ARRAY['schema_version','tenant_id','job_run_id','correlation_id','reserved_host_run_id',
                        'original_attempt_id','sink_key_sha256','entries']
        AND (SELECT count(*) FROM jsonb_object_keys(history))=8
        AND history->'schema_version'='1'::jsonb AND jsonb_typeof(history->'entries')='array'
        AND (history->>'tenant_id',history->>'job_run_id',history->>'correlation_id',
             history->>'reserved_host_run_id',history->>'original_attempt_id',history->>'sink_key_sha256')
          =(replace(invocation.tenant_id::text,'-',''),replace(invocation.job_run_id::text,'-',''),
            replace(invocation.correlation_id::text,'-',''),invocation.reserved_host_run_id,
            replace(invocation.original_invocation_attempt_id::text,'-',''),invocation.sink_key_sha256::text)
        AND jsonb_array_length(history->'entries') IN (4,5)
        AND history->'entries'->-1->'receipt'=p_terminal) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT u.counters INTO STRICT terminal_counts FROM dayu_platform._read_staged_q33_c1_usage_v1(p_terminal) u
    WHERE u.usage_kind='COMPLETE';
    expected_states:=CASE jsonb_array_length(history->'entries')
        WHEN 4 THEN ARRAY['SEND_INTENT','LOGICAL_PONR_CONSUMED','PROVIDER_IO_ENTERED','DONE']
        ELSE ARRAY['SEND_INTENT','LOGICAL_PONR_CONSUMED','PROVIDER_IO_ENTERED','RESPONSE','DONE'] END;
    request_fingerprint:=history->'entries'->0->>'request_fingerprint';
    not_observed_sha:=encode(sha256(dayu_platform._c1_provider_operation_identity_preimage_v1('NOT_OBSERVED',NULL)),'hex');
    last_us:=extract(epoch FROM invocation.created_at)*1000000;
    FOR item IN SELECT e.value,e.ordinality FROM jsonb_array_elements(history->'entries') WITH ORDINALITY e LOOP
        receipt:=item.value->'receipt';
        IF (item.value ?& ARRAY['lifecycle_ordinal','request_fingerprint','provider_operation_identity_state',
                              'provider_operation_identity_sha256','receipt','receipt_sha256']
            AND (SELECT count(*) FROM jsonb_object_keys(item.value))=6
            AND receipt ?& ARRAY['schema_version','run_id','request_ordinal','lifecycle_state','route_sha256','model_sha256',
                                'account_sha256','provider_request_id','usage_observation_bytes','usage_observation_sha256',
                                'occurred_at_utc_us']
            AND (SELECT count(*) FROM jsonb_object_keys(receipt))=11
            AND receipt->'schema_version'='1'::jsonb AND receipt->'request_ordinal'='0'::jsonb
            AND item.value->'lifecycle_ordinal'=to_jsonb(item.ordinality-1)
            AND request_fingerprint COLLATE "C"~'^[0-9a-f]{64}$'
            AND (item.value->>'request_fingerprint',receipt->>'run_id',receipt->>'lifecycle_state')
                 =(request_fingerprint,invocation.reserved_host_run_id,expected_states[item.ordinality])
            AND item.value->>'receipt_sha256'=encode(sha256(convert_to('dayu.agent.provider-receipt/v1','UTF8')
                    ||decode('00','hex')||dayu_platform.encode_pg_retained_json_value_v1(receipt::json,1)),'hex')
            AND jsonb_typeof(receipt->'occurred_at_utc_us')='number'
            AND (receipt->>'occurred_at_utc_us') COLLATE "C"~'^(0|[1-9][0-9]{0,17})$') IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        elapsed_us:=(receipt->>'occurred_at_utc_us')::numeric;
        SELECT u.* INTO STRICT usage FROM dayu_platform._read_staged_q33_c1_usage_v1(receipt) u;
        IF elapsed_us NOT BETWEEN last_us AND extract(epoch FROM result_source.committed_at)*1000000
           OR EXISTS (
              SELECT 1 FROM unnest(ARRAY['route_sha256','model_sha256','account_sha256']) a(key)
              WHERE (receipt->>a.key IS NOT NULL AND (receipt->>a.key) COLLATE "C"!~'^[0-9a-f]{64}$')
                 OR (prior_receipt->>a.key IS NOT NULL AND receipt->>a.key IS DISTINCT FROM prior_receipt->>a.key))
           OR EXISTS (
              SELECT 1 FROM unnest(prior_counts,usage.counters) v(prior,new)
              WHERE v.prior IS NOT NULL AND v.new IS DISTINCT FROM v.prior)
           OR (item.ordinality<3 AND
              (item.value->>'provider_operation_identity_state',item.value->>'provider_operation_identity_sha256',
               receipt->>'provider_request_id',usage.usage_kind)
             IS DISTINCT FROM ('NOT_OBSERVED',not_observed_sha,NULL::text,'NOT_OBSERVED'))
           OR (item.ordinality>=3 AND
              (item.value->>'provider_operation_identity_state',item.value->>'provider_operation_identity_sha256',
               receipt->>'provider_request_id')
              IS DISTINCT FROM (p_request.provider_operation_identity_state,p_request.provider_operation_identity_sha256::text,
                                p_request.provider_operation_id))
           OR (item.ordinality=3 AND (usage.usage_kind NOT IN ('NOT_OBSERVED','UNAVAILABLE')
                OR elapsed_us<>extract(epoch FROM p_request.occurred_at)*1000000))
           OR (item.ordinality>3 AND usage.usage_kind NOT IN ('COMPLETE','PARTIAL','UNAVAILABLE')) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        prior_receipt:=receipt;
        prior_counts:=usage.counters;
        last_us:=elapsed_us;
    END LOOP;

    SELECT p.* INTO price FROM dayu_platform.model_pricing_snapshots p
    WHERE (p.tenant_id,p.pricing_snapshot_id,p.pricing_snapshot_version,p.pricing_snapshot_sha256,
           p.provider_billing_account_id,p.provider_account_version,p.provider_account_digest,p.route_digest,p.logical_model,p.physical_model)
        =(invocation.tenant_id,invocation.pricing_snapshot_id,invocation.pricing_snapshot_version,invocation.pricing_snapshot_sha256,
           invocation.provider_billing_account_id,invocation.provider_account_version,invocation.provider_account_digest,
           invocation.route_digest,invocation.logical_model,invocation.physical_model);
    -- A mutable DRAFT cannot become a different estimate when the same historical settlement is replayed.
    IF (price.state='SEALED' AND price.row_version=1 AND isfinite(price.sealed_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_Q33_PRICING_PARENT_INVALID';
    END IF;
    rates:=ARRAY[price.uncached_input_rate_per_million,price.cached_read_input_rate_per_million,
                 price.cache_creation_input_rate_per_million,price.ordinary_output_rate_per_million,price.reasoning_rate_per_million];
    IF (price.formula_version=2
        AND price.currency=invocation.currency AND price.currency_minor_exponent=account.currency_minor_exponent
        AND price.currency_minor_exponent BETWEEN 0 AND 6
        AND isfinite(price.effective_from) AND isfinite(price.effective_until)
        AND price.created_at<=price.sealed_at AND price.sealed_at<=invocation.created_at
        AND price.effective_from<=invocation.created_at AND p_request.occurred_at<price.effective_until
        AND (price.cache_creation_rate_mode='INDEPENDENT'
             OR (price.cache_creation_rate_mode='SAME_AS_UNCACHED' AND rates[3]=rates[1]))) IS TRUE
        AND NOT EXISTS (SELECT 1 FROM unnest(rates) r(rate)
                        WHERE (r.rate>=0 AND r.rate NOT IN ('NaN','Infinity','-Infinity')) IS NOT TRUE) THEN
        -- Five terms share denominator 10^24 before minor scaling. Never divide or round an individual term.
        SELECT sum(t.tokens::numeric*t.rate*rate_scale) INTO weighted_units
        FROM unnest(terminal_counts[1:5],rates) t(tokens,rate);
        IF weighted_units BETWEEN 0 AND major_ceiling_units THEN
            minor_units:=weighted_units*minor_scales[price.currency_minor_exponent+1];
            estimate_minor:=div(minor_units,micros_divisor);
            residue:=mod(minor_units,micros_divisor);
            IF 2*residue>micros_divisor OR (2*residue=micros_divisor AND mod(estimate_minor,2)=1) THEN
                estimate_minor:=estimate_minor+1;
            END IF;
            IF estimate_minor>reservation.max_hold_minor THEN estimate_minor:=NULL; END IF;
        END IF;
    END IF;

    planned:=jsonb_populate_record(NULL::dayu_platform.configured_cost_estimates,to_jsonb(invocation)
        ||jsonb_build_object('result_id',result_source.result_id,'result_version',result_source.result_version,
            'result_sha256',result_source.result_sha256,'usage_observation_sha256',p_usage_sha,
            'estimate_id',dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                'DAYU_STAGED_Q33_COMPLETE_ESTIMATE_ID_V1',invocation.tenant_id,invocation.experiment_id,
                invocation.experiment_version,invocation.experiment_config_sha256,invocation.invocation_id,
                invocation.invocation_version,invocation.intent_sha256),1)),
            'estimate_version',1,'request_count',1,'usage_report_count',1,
            'uncached_input_tokens',terminal_counts[1],'cached_read_input_tokens',terminal_counts[2],
            'cache_creation_input_tokens',terminal_counts[3],'ordinary_output_tokens',terminal_counts[4],
            'reasoning_tokens',terminal_counts[5],'input_tokens',terminal_counts[6],
            'output_tokens',terminal_counts[7],'total_tokens',terminal_counts[8],
            'usage_kind','COMPLETE','estimate_kind',CASE WHEN estimate_minor IS NULL THEN 'ESTIMATE_UNAVAILABLE' ELSE 'POST_USAGE_ESTIMATE' END,
            'estimate_minor',estimate_minor,'currency',invocation.currency,'formula_version',2,'created_at',p_stamp));
    planned.estimate_sha256:=encode(sha256(dayu_platform._staged_q33_complete_preimage_v1(planned)),'hex');
    RETURN planned;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_q33_complete_sources_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_q33_c1_usage_v1(jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_q33_complete_preimage_v1(dayu_platform.configured_cost_estimates)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._plan_staged_q33_complete_v1(dayu_platform.agent_research_invocations,
    dayu_platform.model_provider_request_receipts,jsonb,text,dayu_platform.model_budget_reservations,
    dayu_platform.model_budget_accounts,timestamptz) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_q33_complete_sources_v1(),
    dayu_platform._read_staged_q33_c1_usage_v1(jsonb),
    dayu_platform._staged_q33_complete_preimage_v1(dayu_platform.configured_cost_estimates),
    dayu_platform._plan_staged_q33_complete_v1(dayu_platform.agent_research_invocations,
        dayu_platform.model_provider_request_receipts,jsonb,text,dayu_platform.model_budget_reservations,
        dayu_platform.model_budget_accounts,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.model_pricing_snapshots TO dayu_platform_function_owner;
