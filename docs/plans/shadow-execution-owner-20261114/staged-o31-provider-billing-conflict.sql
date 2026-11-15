-- 仅用于隔离合成账单；原 C1/Q51 原像、写入守卫和历史继续生效。
CREATE FUNCTION dayu_platform._seal_staged_o31_bill_v1(p_row dayu_platform.provider_bill_matches)
RETURNS dayu_platform.provider_bill_matches
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF p_row.source_kind='PENDING_RECEIPT' THEN
        p_row.pending_receipt_sha256:=encode(sha256(dayu_platform.provider_bill_pending_preimage_v1(
            p_row.tenant_id, p_row.experiment_id, p_row.experiment_version,
            p_row.experiment_config_sha256, p_row.invocation_id, p_row.invocation_version,
            p_row.intent_sha256, p_row.pricing_snapshot_id, p_row.pricing_snapshot_version,
            p_row.pricing_snapshot_sha256, p_row.provider_billing_account_id, p_row.provider_account_version,
            p_row.provider_account_digest, p_row.route_digest, p_row.provider_code,
            p_row.logical_model, p_row.physical_model, p_row.request_ordinal,
            p_row.request_lifecycle_ordinal, p_row.request_lifecycle_state, p_row.provider_operation_identity_state,
            p_row.provider_operation_id, p_row.provider_operation_identity_sha256, p_row.request_receipt_sha256,
            p_row.source_kind, p_row.pending_receipt_id, p_row.pending_receipt_version,
            p_row.pending_poll_generation, p_row.pending_observed_at, p_row.pending_valid_until,
            p_row.pending_next_check_at, p_row.pending_receipt_bytes
        )),'hex');
    ELSIF p_row.source_kind='CONFLICT_RECEIPT' THEN
        p_row.availability_receipt_sha256:=encode(sha256(dayu_platform.provider_bill_availability_preimage_v1(
            p_row.tenant_id, p_row.experiment_id, p_row.experiment_version,
            p_row.experiment_config_sha256, p_row.invocation_id, p_row.invocation_version,
            p_row.intent_sha256, p_row.pricing_snapshot_id, p_row.pricing_snapshot_version,
            p_row.pricing_snapshot_sha256, p_row.provider_billing_account_id, p_row.provider_account_version,
            p_row.provider_account_digest, p_row.route_digest, p_row.provider_code,
            p_row.logical_model, p_row.physical_model, p_row.request_ordinal,
            p_row.request_lifecycle_ordinal, p_row.request_lifecycle_state, p_row.provider_operation_identity_state,
            p_row.provider_operation_id, p_row.provider_operation_identity_sha256, p_row.request_receipt_sha256,
            p_row.source_kind, p_row.availability_receipt_id, p_row.availability_receipt_version,
            p_row.availability_kind, p_row.availability_receipt_bytes, p_row.availability_observed_at,
            p_row.availability_valid_until
        )),'hex');
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O31_BILLING_SOURCE_INVALID';
    END IF;
    p_row.match_sha256:=encode(sha256(dayu_platform.provider_bill_match_preimage_v1(
            p_row.tenant_id, p_row.experiment_id, p_row.experiment_version,
            p_row.experiment_config_sha256, p_row.invocation_id, p_row.invocation_version,
            p_row.intent_sha256, p_row.pricing_snapshot_id, p_row.pricing_snapshot_version,
            p_row.pricing_snapshot_sha256, p_row.provider_billing_account_id, p_row.provider_account_version,
            p_row.provider_account_digest, p_row.route_digest, p_row.provider_code,
            p_row.logical_model, p_row.physical_model, p_row.request_ordinal,
            p_row.request_lifecycle_ordinal, p_row.request_lifecycle_state, p_row.provider_operation_identity_state,
            p_row.provider_operation_id, p_row.provider_operation_identity_sha256, p_row.request_receipt_sha256,
            p_row.bill_match_generation, p_row.match_id, p_row.match_version,
            p_row.prior_match_id, p_row.prior_match_version, p_row.prior_match_sha256,
            p_row.prior_billing_status, p_row.source_kind, p_row.bill_batch_id,
            p_row.bill_batch_version, p_row.provider_bill_line_id, p_row.bill_operation_id,
            p_row.bill_line_sha256, p_row.pending_receipt_id, p_row.pending_receipt_version,
            p_row.pending_poll_generation, p_row.pending_observed_at, p_row.pending_valid_until,
            p_row.pending_next_check_at, p_row.pending_receipt_bytes, p_row.pending_receipt_sha256,
            p_row.availability_receipt_id, p_row.availability_receipt_version, p_row.availability_kind,
            p_row.availability_receipt_bytes, p_row.availability_receipt_sha256, p_row.availability_observed_at,
            p_row.availability_valid_until, p_row.billing_status, p_row.created_at
    )),'hex');
    RETURN p_row;
END;
$body$;

CREATE FUNCTION dayu_platform._plan_staged_o31_bill_v1(
    p_inv dayu_platform.agent_research_invocations,p_io dayu_platform.model_provider_request_receipts,
    p_prior dayu_platform.provider_bill_matches,p_kind text,p_receipt bytea,
    p_observed timestamptz,p_valid_until timestamptz,p_next_check timestamptz,p_created timestamptz
) RETURNS dayu_platform.provider_bill_matches
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    planned dayu_platform.provider_bill_matches%ROWTYPE;
    expected bytea;
    identity_bytes bytea;
    receipt_id uuid;
    invalid constant text:='STAGED_O31_BILLING_SOURCE_INVALID';
BEGIN
    IF (isfinite(p_observed) AND isfinite(p_valid_until) AND isfinite(p_created)
        AND p_io.occurred_at<=p_observed AND p_observed<=p_created AND p_created<=p_valid_until
        AND p_observed<p_valid_until
        AND ((p_kind='PENDING_RECEIPT' AND p_prior.match_id IS NULL AND isfinite(p_next_check)
                 AND p_observed<=p_next_check AND p_next_check<=p_valid_until)
          OR (p_kind='CONFLICT_RECEIPT' AND p_next_check IS NULL AND p_prior.match_id IS NOT NULL
                 AND (p_prior.bill_match_generation,p_prior.source_kind,p_prior.billing_status)=(1,'PENDING_RECEIPT','PENDING')
                 AND p_prior.created_at<=p_observed AND p_prior.pending_next_check_at<=p_observed))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=dayu_platform.encode_pg_retained_json_value_v1(CASE p_kind
        WHEN 'PENDING_RECEIPT' THEN json_build_object('synthetic',true,'state','PENDING',
            'request_receipt_sha256',p_io.receipt_sha256)
        ELSE json_build_object('synthetic',true,'state','CONFLICT','reason','AMBIGUOUS_OPERATION_BILLING',
            'request_receipt_sha256',p_io.receipt_sha256,'prior_match_sha256',p_prior.match_sha256)
        END,1);
    IF p_receipt IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    planned:=jsonb_populate_record(planned,to_jsonb(p_inv));
    planned.provider_code:='CONTROLLED_NO_NETWORK';
    planned.request_ordinal:=p_io.request_ordinal;
    planned.request_lifecycle_ordinal:=p_io.lifecycle_ordinal;
    planned.request_lifecycle_state:=p_io.host_lifecycle_state;
    planned.provider_operation_identity_state:=p_io.provider_operation_identity_state;
    planned.provider_operation_id:=p_io.provider_operation_id;
    planned.provider_operation_identity_sha256:=p_io.provider_operation_identity_sha256;
    planned.request_receipt_sha256:=p_io.receipt_sha256;
    planned.bill_match_generation:=coalesce(p_prior.bill_match_generation,0)+1;
    planned.match_version:=planned.bill_match_generation;
    planned.prior_match_id:=p_prior.match_id;
    planned.prior_match_version:=p_prior.match_version;
    planned.prior_match_sha256:=p_prior.match_sha256;
    planned.prior_billing_status:=p_prior.billing_status;
    planned.source_kind:=p_kind;
    planned.created_at:=p_created;
    identity_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        planned.tenant_id,planned.experiment_id,planned.experiment_version,planned.experiment_config_sha256,
        planned.invocation_id,planned.invocation_version,planned.intent_sha256,planned.provider_operation_identity_sha256,
        planned.request_receipt_sha256,planned.bill_match_generation,planned.prior_match_sha256,p_kind,
        encode(sha256(p_receipt),'hex'),dayu_platform.knowledge_timestamp_json_v1(p_observed)::json,
        dayu_platform.knowledge_timestamp_json_v1(p_valid_until)::json,
        dayu_platform.knowledge_timestamp_json_v1(p_next_check)::json),1);
    planned.match_id:=dayu_platform._economic_uuid_v1_internal(
        convert_to('DAYU_STAGED_O31_MATCH_ID_V1','UTF8')||decode('00','hex')||identity_bytes);
    receipt_id:=dayu_platform._economic_uuid_v1_internal(
        convert_to('DAYU_STAGED_O31_RECEIPT_ID_V1','UTF8')||decode('00','hex')||identity_bytes);
    IF p_kind='PENDING_RECEIPT' THEN
        planned.billing_status:='PENDING';
        planned.pending_receipt_id:=receipt_id;
        planned.pending_receipt_version:=1;
        planned.pending_poll_generation:=1;
        planned.pending_observed_at:=p_observed;
        planned.pending_valid_until:=p_valid_until;
        planned.pending_next_check_at:=p_next_check;
        planned.pending_receipt_bytes:=p_receipt;
    ELSE
        planned.billing_status:='CONFLICT';
        planned.availability_receipt_id:=receipt_id;
        planned.availability_receipt_version:=1;
        planned.availability_kind:=p_kind;
        planned.availability_receipt_bytes:=p_receipt;
        planned.availability_observed_at:=p_observed;
        planned.availability_valid_until:=p_valid_until;
    END IF;
    RETURN dayu_platform._seal_staged_o31_bill_v1(planned);
END;
$body$;

-- 物理 Q32 必须能在同一 Q31/O01 完成记录中找到原始 C1 I/O 回执。
CREATE FUNCTION dayu_platform._read_staged_o31_billing_source_v1(p_inv dayu_platform.agent_research_invocations)
RETURNS TABLE(request dayu_platform.model_provider_request_receipts,terminal_receipt jsonb,terminal_usage_sha256 text)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    io dayu_platform.model_provider_request_receipts%ROWTYPE;
    envelope_bytes bytea;
    envelope_sha character(64);
    envelope json;
    history_bytes bytea;
    history json;
    entry json;
    entry_ordinal bigint;
    terminal json;
    usage_sha character(64);
    usage_bytes bytea;
    invalid constant text:='STAGED_O31_BILLING_SOURCE_INVALID';
BEGIN
    PERFORM 1 FROM dayu_platform.provider_billing_accounts a
    WHERE (a.tenant_id,a.provider_billing_account_id,a.provider_account_version,a.provider_account_digest,a.route_digest,
           a.provider_code)
        =(p_inv.tenant_id,p_inv.provider_billing_account_id,p_inv.provider_account_version,p_inv.provider_account_digest,
          p_inv.route_digest,'CONTROLLED_NO_NETWORK');
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT r.* INTO STRICT io FROM dayu_platform.model_provider_request_receipts r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.request_ordinal,r.host_lifecycle_state)
        =(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version,p_inv.intent_sha256,0,'PROVIDER_IO_ENTERED')
    ORDER BY r.lifecycle_ordinal LIMIT 1;
    SELECT o.envelope_bytes,o.envelope_sha256,r.usage_observation_sha256 INTO STRICT envelope_bytes,envelope_sha,usage_sha
    FROM dayu_platform.agent_research_invocation_results r
    JOIN dayu_platform.agent_run_outcome_commits o
      ON (o.tenant_id,o.sink_key_sha256,o.envelope_sha256,o.result_document_sha256,
          o.original_invocation_attempt_id,o.completing_attempt_id,o.host_outcome)
        =(r.tenant_id,r.sink_key_sha256,r.generic_envelope_sha256,r.generic_result_document_sha256,
          r.original_invocation_attempt_id,r.completing_attempt_id,r.host_outcome)
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.sink_key_sha256,
           o.job_run_id,o.correlation_id,o.reserved_host_run_id,o.original_invocation_attempt_id)
        =(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version,p_inv.intent_sha256,p_inv.sink_key_sha256,
          p_inv.job_run_id,p_inv.correlation_id,p_inv.reserved_host_run_id,p_inv.original_invocation_attempt_id)
      AND (r.host_outcome,r.consumption_disposition)=('RESULT_COMMITTED','USABLE')
      AND r.result_bytes=o.result_document_bytes;
    envelope:=dayu_platform.parse_pg_retained_canonical_document_v1(envelope_bytes);
    history_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(envelope->>'lifecycle_receipt_set_canonical_bytes');
    history:=dayu_platform.parse_pg_retained_canonical_document_v1(history_bytes);
    SELECT q.value,q.ordinality-1 INTO STRICT entry,entry_ordinal
    FROM json_array_elements(history->'entries') WITH ORDINALITY q
    WHERE q.value->'receipt'->>'lifecycle_state'='PROVIDER_IO_ENTERED'
    ORDER BY q.ordinality LIMIT 1;
    -- 信封的 terminal_ordinal 属于结果域，C1 末条生命周期回执从原始数组取出。
    terminal:=history->'entries'->-1;
    terminal_receipt:=(terminal->'receipt')::jsonb;
    usage_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(terminal_receipt->>'usage_observation_bytes');
    terminal_usage_sha256:=encode(sha256(convert_to('dayu.agent.provider-usage/v1','UTF8')
        ||decode('00','hex')||usage_bytes),'hex');
    IF (encode(sha256(convert_to('dayu.agent.outcome-envelope/v1','UTF8')||decode('00','hex')||envelope_bytes),'hex')
            =envelope_sha::text
        AND encode(sha256(convert_to('dayu.agent.provider-receipt-set/v1','UTF8')||decode('00','hex')||history_bytes),'hex')
            =envelope->>'lifecycle_receipt_set_sha256'
        AND io.host_manifest_root_sha256::text=envelope->>'lifecycle_receipt_set_sha256'
        AND (io.sink_key_sha256,io.binding_fingerprint)=(p_inv.sink_key_sha256,p_inv.binding_fingerprint)
        AND (io.lifecycle_ordinal,io.normalized_lifecycle_code,io.provider_operation_identity_state,io.provider_operation_id)
            =(entry_ordinal,'PROVIDER_IO_ENTERED','OBSERVED','synthetic:p09-billing-conflict:'||p_inv.invocation_id::text)
        AND (entry->>'lifecycle_ordinal',entry->>'provider_operation_identity_state',entry->>'provider_operation_identity_sha256',
             entry->>'receipt_sha256')
            =(io.lifecycle_ordinal::text,io.provider_operation_identity_state,io.provider_operation_identity_sha256::text,io.receipt_sha256::text)
        AND (entry->'receipt'->>'run_id',entry->'receipt'->>'request_ordinal',
             entry->'receipt'->>'provider_request_id',(entry->'receipt'->>'occurred_at_utc_us')::numeric)
            =(p_inv.reserved_host_run_id,io.request_ordinal::text,io.provider_operation_id,
              extract(epoch FROM io.occurred_at)*1000000)
        AND io.raw_receipt_bytes=dayu_platform.encode_pg_retained_json_value_v1(entry->'receipt',1)
        AND io.receipt_sha256::text=encode(sha256(convert_to('dayu.agent.provider-receipt/v1','UTF8')
            ||decode('00','hex')||io.raw_receipt_bytes),'hex')
        AND io.provider_operation_identity_sha256::text=encode(sha256(dayu_platform._c1_provider_operation_identity_preimage_v1(
            io.provider_operation_identity_state,io.provider_operation_id)),'hex')
        AND (terminal->>'lifecycle_ordinal')::integer=json_array_length(history->'entries')-1
        AND (terminal_receipt->>'lifecycle_state',terminal_receipt->>'run_id',terminal_receipt->>'request_ordinal',
             terminal_receipt->>'provider_request_id',terminal->>'provider_operation_identity_state',
             terminal->>'provider_operation_identity_sha256')
            =('DONE',p_inv.reserved_host_run_id,io.request_ordinal::text,io.provider_operation_id,
              io.provider_operation_identity_state,io.provider_operation_identity_sha256::text)
        AND terminal->>'receipt_sha256'=encode(sha256(convert_to('dayu.agent.provider-receipt/v1','UTF8')
            ||decode('00','hex')||dayu_platform.encode_pg_retained_json_value_v1(terminal->'receipt',1)),'hex')
        AND terminal_usage_sha256=usage_sha::text AND terminal_usage_sha256=terminal_receipt->>'usage_observation_sha256'
        ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    request:=io;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._assert_staged_o31_native_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF current_setting('session_replication_role')<>'origin'
       OR EXISTS (
           SELECT 1 FROM (VALUES
              ('guard_provider_bill_chain_relations_v1','04fbfa1e6fd89941af2e5a6218613a8b163aedb9ace1ee520931d77610a46250',
               true,'v',ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
              ('_guard_c1_provider_operation_identity_v1','406f5b3e303ed5c069bbdf8429cf881d363885e11b78867418cbc16e0afb4f15',
               true,'v',ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
              ('_c1_provider_operation_identity_preimage_v1','72502941ee8f538cf337c9229a9c2fb952f7a8426e3f61cf790601eea52d96c2',
               false,'i',ARRAY['search_path=pg_catalog, dayu_platform']),
              ('provider_bill_pending_preimage_v1','dfd2a922ce5276287c42a2489fbd1cdc770db4fe947209a9e6bdbe288bb39a7a',
               true,'i',ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
              ('provider_bill_availability_preimage_v1','41126cb6be936b31e9d42e9059d3baaabcac8476bc223963bac92719c4f11ae5',
               true,'i',ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
              ('provider_bill_match_preimage_v1','cafa3acd067c9afb4b7f0470763ba1622521455f63a53614cce6988c145f848e',
               true,'i',ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
              ('_stage_o15_assert_system_v1','b62dda1586c256ad544c31b431e1853cb993a9ccb4e0bcbf78013660ec6a8c14',
               false,'s',ARRAY['search_path=pg_catalog, dayu_platform, pg_temp','row_security=on'])
           ) x(proc,digest,definer,volatility,settings)
           WHERE (SELECT count(*) FROM pg_proc p
               WHERE p.pronamespace='dayu_platform'::regnamespace AND p.proname::text=x.proc
                 AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f'
                 AND p.prosecdef=x.definer AND p.provolatile::text=x.volatility AND p.proconfig=x.settings
                 AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=x.digest)<>1
       ) OR EXISTS (
           SELECT 1 FROM (VALUES
              ('dayu_platform.provider_bill_matches'::regclass,'tr_provider_bill_digest_chain_v1',
               to_regprocedure('dayu_platform.guard_provider_bill_chain_relations_v1()')),
              ('dayu_platform.model_provider_request_receipts'::regclass,'tr_q032_c1_operation_identity_v1',
               to_regprocedure('dayu_platform._guard_c1_provider_operation_identity_v1()'))
           ) x(relation,trigger_name,routine)
           WHERE NOT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
               WHERE t.tgrelid=x.relation AND t.tgname::text=x.trigger_name AND t.tgfoid=x.routine
                 AND NOT t.tgisinternal AND t.tgtype=7 AND t.tgenabled IN ('O','A') AND t.tgnargs=0
                 AND t.tgqual IS NULL AND t.tgconstraint=0 AND c.relrowsecurity AND c.relforcerowsecurity)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O31_NATIVE_PREDECESSOR_REQUIRED';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform.append_staged_provider_billing_conflict_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,
    p_expected_prior_generation bigint,p_expected_prior_sha character,
    p_source_kind text,p_receipt_bytes bytea,p_observed_at timestamptz,p_valid_until timestamptz,p_next_check_at timestamptz
) RETURNS dayu_platform.provider_bill_matches
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    inv dayu_platform.agent_research_invocations%ROWTYPE;
    io dayu_platform.model_provider_request_receipts%ROWTYPE;
    predecessor dayu_platform.provider_bill_matches%ROWTYPE;
    kept dayu_platform.provider_bill_matches%ROWTYPE;
    wanted dayu_platform.provider_bill_matches%ROWTYPE;
    source record;
    generation bigint;
    created timestamptz;
    invalid constant text:='STAGED_O31_BILLING_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O31_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version>0 AND p_intent_sha ~ '^[0-9a-f]{64}$'
        AND octet_length(p_receipt_bytes) BETWEEN 1 AND 16384
        AND ((p_source_kind='PENDING_RECEIPT' AND p_expected_prior_generation=0 AND p_expected_prior_sha IS NULL)
          OR (p_source_kind='CONFLICT_RECEIPT' AND p_expected_prior_generation=1 AND p_expected_prior_sha ~ '^[0-9a-f]{64}$')))
        IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 与原 Q51 守卫使用同一 Q29 行锁，等待后重验登录与实际前驱。
    SELECT i.* INTO STRICT inv FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha,'PRIMARY')
    FOR UPDATE;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    -- 持有两个关系的 AccessShare 锁直至事务完结，期间守卫不能被改写。
    PERFORM b.tenant_id FROM dayu_platform.provider_bill_matches b WHERE false;
    PERFORM r.tenant_id FROM dayu_platform.model_provider_request_receipts r WHERE false;
    PERFORM dayu_platform._assert_staged_o31_native_v1();
    SELECT * INTO STRICT source FROM dayu_platform._read_staged_o31_billing_source_v1(inv);
    io:=source.request;
    generation:=p_expected_prior_generation+1;

    IF p_expected_prior_generation=1 THEN
        SELECT b.* INTO STRICT predecessor FROM dayu_platform.provider_bill_matches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,b.match_sha256)
            =(inv.tenant_id,inv.experiment_id,inv.experiment_version,inv.experiment_config_sha256,
              inv.invocation_id,inv.invocation_version,inv.intent_sha256,1,p_expected_prior_sha);
        IF predecessor IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(inv,io,NULL,'PENDING_RECEIPT',
            predecessor.pending_receipt_bytes,predecessor.pending_observed_at,predecessor.pending_valid_until,
            predecessor.pending_next_check_at,predecessor.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    SELECT b.* INTO kept FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation)
        =(inv.tenant_id,inv.experiment_id,inv.experiment_version,inv.experiment_config_sha256,
          inv.invocation_id,inv.invocation_version,inv.intent_sha256,generation);
    created:=coalesce(kept.created_at,clock_timestamp());
    wanted:=dayu_platform._plan_staged_o31_bill_v1(
        inv,io,predecessor,p_source_kind,p_receipt_bytes,p_observed_at,p_valid_until,p_next_check_at,created);

    -- 重放先逐列核对原代，后继已存在时仍返回原回执。
    IF kept.match_id IS NOT NULL THEN
        IF kept IS DISTINCT FROM wanted THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        RETURN kept;
    END IF;
    IF (SELECT count(*) FROM dayu_platform.provider_bill_matches b
        WHERE (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256)
            =(inv.tenant_id,inv.invocation_id,inv.invocation_version,inv.intent_sha256))
        IS DISTINCT FROM p_expected_prior_generation THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_platform.provider_bill_matches SELECT (wanted).*
    RETURNING * INTO STRICT kept;
    IF kept IS DISTINCT FROM wanted THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN kept;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O31_BILLING_RETRY';
END;
$body$;

DO $install$
BEGIN
    IF current_user<>session_user OR current_setting('role',true)<>'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O31_NATIVE_PREDECESSOR_REQUIRED';
    END IF;
    PERFORM dayu_platform._assert_staged_o31_native_v1();
END;
$install$;

ALTER FUNCTION dayu_platform._seal_staged_o31_bill_v1(dayu_platform.provider_bill_matches)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._plan_staged_o31_bill_v1(
    dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,
    dayu_platform.provider_bill_matches,text,bytea,timestamptz,timestamptz,timestamptz,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o31_billing_source_v1(dayu_platform.agent_research_invocations)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_staged_o31_native_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.append_staged_provider_billing_conflict_v1(
    uuid,uuid,bigint,character,bigint,character,text,bytea,timestamptz,timestamptz,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._seal_staged_o31_bill_v1(dayu_platform.provider_bill_matches),
    dayu_platform._plan_staged_o31_bill_v1(
        dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,
        dayu_platform.provider_bill_matches,text,bytea,timestamptz,timestamptz,timestamptz,timestamptz),
    dayu_platform._read_staged_o31_billing_source_v1(dayu_platform.agent_research_invocations),
    dayu_platform._assert_staged_o31_native_v1(),
    dayu_platform.append_staged_provider_billing_conflict_v1(
        uuid,uuid,bigint,character,bigint,character,text,bytea,timestamptz,timestamptz,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.append_staged_provider_billing_conflict_v1(
    uuid,uuid,bigint,character,bigint,character,text,bytea,timestamptz,timestamptz,timestamptz)
    TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.provider_bill_matches TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.agent_research_invocations TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,sink_key_sha256,envelope_bytes,envelope_sha256,result_document_bytes,result_document_sha256,
    original_invocation_attempt_id,completing_attempt_id,host_outcome,job_run_id,correlation_id,reserved_host_run_id)
    ON dayu_platform.agent_run_outcome_commits TO dayu_platform_function_owner;
