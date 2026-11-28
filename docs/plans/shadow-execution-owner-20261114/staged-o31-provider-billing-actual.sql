-- 隔离候选。O31 只从已认证的 O30 导入追加原生 Q51 MATCHED，不改较早账单或费用。
CREATE FUNCTION dayu_platform._assert_staged_o31_actual_sources_v1()
RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    owner_id constant oid:='dayu_platform_function_owner'::regrole;
    invalid constant text:='STAGED_O31_ACTUAL_GUARDS_UNAVAILABLE';
BEGIN
    IF current_user::regrole::oid<>owner_id OR pg_my_temp_schema()<>0
       OR EXISTS (
           SELECT 1 FROM (VALUES
               ('_assert_staged_o31_native_v1()','1b93a9f0afdcb05026d336942497200dce15209681dac480b2adb3cec4aab554',
                's',false,'void',false),
               ('_read_staged_o31_billing_source_v1(dayu_platform.agent_research_invocations)',
                'b7119530afdeec121c5eb0def2c44d35a27d215f88727d179f7bb3fcc16f2555','s',true,'record',true),
               ('_plan_staged_o31_bill_v1(dayu_platform.agent_research_invocations,'
                   ||'dayu_platform.model_provider_request_receipts,dayu_platform.provider_bill_matches,'
                   ||'text,bytea,timestamptz,timestamptz,timestamptz,timestamptz)',
                '74602a6d97677c352dcdfd04f7133cb72b830673784a63568b8881702ab520c3',
                'i',false,'dayu_platform.provider_bill_matches',true),
               ('_seal_staged_o31_bill_v1(dayu_platform.provider_bill_matches)',
                '240129d9ce821fc104684d0915421b2a0c1d9e8c43b40469aa07aaa01737a127',
                'i',false,'dayu_platform.provider_bill_matches',true),
               ('_read_staged_o30_bill_line_v1(dayu_platform.provider_bill_lines)',
                '9f3263831ce0a5fe13d2cd998a4dc405f4cedeec10ed7db313f66a89fb7c70e7',
                's',false,'dayu_platform.provider_bill_import_batches',true)
           ) expected(signature,digest,volatility,returns_set,result_type,uses_utc)
           LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||expected.signature)
           WHERE (p.proowner=owner_id AND p.prokind='f' AND p.provolatile::text=expected.volatility
                  AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
                  AND p.proparallel='u' AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof)
                  AND p.proretset=expected.returns_set AND p.prorettype=to_regtype(expected.result_type)
                  AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                     ||CASE WHEN expected.uses_utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
                  AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.digest
                  AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                                  WHERE a.grantee<>owner_id)) IS NOT TRUE
       ) OR NOT EXISTS (
           SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
           WHERE t.tgrelid='dayu_platform.provider_bill_matches'::regclass AND t.tgname='tr_q051_storage_v1'
             AND t.tgtype=27 AND t.tgenabled='A' AND t.tgparentid=0 AND t.tgconstraint=0
             AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
             AND t.tgqual IS NULL AND t.tgnargs=0 AND t.tgattr::text=''
             AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
             AND p.oid=to_regprocedure('dayu_platform.guard_q051_storage_v1()')
             AND p.proowner=owner_id AND p.prorettype='trigger'::regtype AND p.prosecdef AND p.provolatile='v'
             AND p.proparallel='u' AND NOT (p.proisstrict OR p.proretset OR p.proleakproof)
             AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
             AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                 ='647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'
       ) OR NOT EXISTS (
           SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
           WHERE i.indrelid='dayu_platform.provider_bill_matches'::regclass AND c.relname='uq_bill_line_single_consumer'
             AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive AND i.indimmediate
             AND NOT i.indnullsnotdistinct AND i.indexprs IS NULL
             AND i.indnkeyatts=8 AND i.indnatts=8
             AND (SELECT array_agg(a.attname::text ORDER BY k.n)
                  FROM unnest(i.indkey::smallint[]) WITH ORDINALITY k(attnum,n)
                  JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum)
                 =ARRAY['tenant_id','provider_billing_account_id','provider_account_version',
                        'provider_account_digest','route_digest','bill_batch_id',
                        'bill_batch_version','provider_bill_line_id']
             AND regexp_replace(pg_get_expr(i.indpred,i.indrelid),'[()[:space:]]','','g')
                 ='source_kind::text=''BILL_LINE''::text'
       ) OR EXISTS (
           SELECT 1 FROM (VALUES ('dayu_platform.provider_bill_matches'::regclass),
                                 ('dayu_platform.provider_bill_lines'::regclass),
                                 ('dayu_platform.provider_bill_import_batches'::regclass)) rel(id)
           JOIN pg_class c ON c.oid=rel.id
           WHERE NOT (c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(rel.id))
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._assert_staged_o31_native_v1();
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o31_actual_pending_v1(
    invocation dayu_platform.agent_research_invocations,request dayu_platform.model_provider_request_receipts,
    expected_sha character
) RETURNS dayu_platform.provider_bill_matches
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    pending dayu_platform.provider_bill_matches%ROWTYPE;
    invalid constant text:='STAGED_O31_ACTUAL_SOURCE_INVALID';
BEGIN
    SELECT b.* INTO STRICT pending FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,b.match_sha256)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256,1,expected_sha);
    IF pending IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(invocation,request,NULL,'PENDING_RECEIPT',
        pending.pending_receipt_bytes,pending.pending_observed_at,pending.pending_valid_until,
        pending.pending_next_check_at,pending.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN pending;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._build_staged_o31_actual_v1(
    invocation dayu_platform.agent_research_invocations,request dayu_platform.model_provider_request_receipts,
    pending dayu_platform.provider_bill_matches,line dayu_platform.provider_bill_lines,stamp timestamptz
) RETURNS dayu_platform.provider_bill_matches
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    imported dayu_platform.provider_bill_import_batches%ROWTYPE;
    wanted dayu_platform.provider_bill_matches%ROWTYPE;
    invalid constant text:='STAGED_O31_ACTUAL_SOURCE_INVALID';
BEGIN
    imported:=dayu_platform._read_staged_o30_bill_line_v1(line);
    IF ((request.tenant_id,request.invocation_id,request.invocation_version,request.intent_sha256,
         request.request_ordinal,request.host_lifecycle_state,request.provider_operation_identity_state)
          =(invocation.tenant_id,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256,
            0,'PROVIDER_IO_ENTERED','OBSERVED')
        AND request.provider_operation_id IS NOT NULL
        AND (line.tenant_id,line.provider_billing_account_id,line.provider_account_version,line.provider_account_digest,
             line.route_digest,line.logical_model,line.physical_model,line.currency,line.operation_id)
          =(invocation.tenant_id,invocation.provider_billing_account_id,invocation.provider_account_version,
            invocation.provider_account_digest,invocation.route_digest,invocation.logical_model,invocation.physical_model,
            invocation.currency,request.provider_operation_id)
        AND (line.tenant_id,line.bill_batch_id,line.bill_batch_version,line.batch_sha256,line.provider_billing_account_id,
             line.provider_account_version,line.provider_account_digest,line.route_digest,line.currency)
          =(imported.tenant_id,imported.bill_batch_id,imported.bill_batch_version,imported.batch_sha256,
            imported.provider_billing_account_id,imported.provider_account_version,imported.provider_account_digest,
            imported.route_digest,imported.currency)
        AND imported.state='IMPORTED' AND isfinite(imported.period_start) AND isfinite(imported.period_end)
        AND imported.period_start<=request.occurred_at AND request.occurred_at<imported.period_end
        AND isfinite(stamp) AND isfinite(line.created_at) AND line.created_at=imported.created_at
        AND request.occurred_at<=line.created_at AND line.created_at<=stamp AND pending.created_at<=stamp
        AND (pending.bill_match_generation,pending.match_version,pending.billing_status)=(1,1,'PENDING')
        AND line.net_minor>=0 AND line.net_minor=line.gross_minor+line.tax_minor-line.discount_minor-line.credit_minor)
        IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    wanted:=jsonb_populate_record(wanted,to_jsonb(invocation));
    wanted.provider_code:=pending.provider_code;
    wanted.request_ordinal:=request.request_ordinal;
    wanted.request_lifecycle_ordinal:=request.lifecycle_ordinal;
    wanted.request_lifecycle_state:=request.host_lifecycle_state;
    wanted.provider_operation_identity_state:=request.provider_operation_identity_state;
    wanted.provider_operation_id:=request.provider_operation_id;
    wanted.provider_operation_identity_sha256:=request.provider_operation_identity_sha256;
    wanted.request_receipt_sha256:=request.receipt_sha256;
    wanted.bill_match_generation:=2;
    wanted.match_version:=2;
    wanted.prior_match_id:=pending.match_id;
    wanted.prior_match_version:=pending.match_version;
    wanted.prior_match_sha256:=pending.match_sha256;
    wanted.prior_billing_status:=pending.billing_status;
    wanted.source_kind:='BILL_LINE';
    wanted.bill_batch_id:=line.bill_batch_id;
    wanted.bill_batch_version:=line.bill_batch_version;
    wanted.provider_bill_line_id:=line.provider_bill_line_id;
    wanted.bill_operation_id:=line.operation_id;
    wanted.bill_line_sha256:=line.line_sha256;
    wanted.billing_status:='MATCHED';
    wanted.created_at:=stamp;
    wanted.match_id:=dayu_platform._economic_uuid_v1_internal(
        convert_to('DAYU_STAGED_O31_ACTUAL_MATCH_ID_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
            invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256,request.receipt_sha256,
            wanted.bill_match_generation,pending.match_sha256,line.bill_batch_id,line.bill_batch_version,
            line.batch_sha256,line.provider_bill_line_id,line.line_sha256),1));
    wanted.match_sha256:=encode(sha256(dayu_platform.provider_bill_match_preimage_v1(
        wanted.tenant_id,wanted.experiment_id,wanted.experiment_version,wanted.experiment_config_sha256,
        wanted.invocation_id,wanted.invocation_version,wanted.intent_sha256,wanted.pricing_snapshot_id,
        wanted.pricing_snapshot_version,wanted.pricing_snapshot_sha256,wanted.provider_billing_account_id,
        wanted.provider_account_version,wanted.provider_account_digest,wanted.route_digest,wanted.provider_code,
        wanted.logical_model,wanted.physical_model,wanted.request_ordinal,wanted.request_lifecycle_ordinal,
        wanted.request_lifecycle_state,wanted.provider_operation_identity_state,wanted.provider_operation_id,
        wanted.provider_operation_identity_sha256,wanted.request_receipt_sha256,wanted.bill_match_generation,
        wanted.match_id,wanted.match_version,wanted.prior_match_id,wanted.prior_match_version,wanted.prior_match_sha256,
        wanted.prior_billing_status,wanted.source_kind,wanted.bill_batch_id,wanted.bill_batch_version,
        wanted.provider_bill_line_id,wanted.bill_operation_id,wanted.bill_line_sha256,wanted.pending_receipt_id,
        wanted.pending_receipt_version,wanted.pending_poll_generation,wanted.pending_observed_at,wanted.pending_valid_until,
        wanted.pending_next_check_at,wanted.pending_receipt_bytes,wanted.pending_receipt_sha256,wanted.availability_receipt_id,
        wanted.availability_receipt_version,wanted.availability_kind,wanted.availability_receipt_bytes,
        wanted.availability_receipt_sha256,wanted.availability_observed_at,wanted.availability_valid_until,
        wanted.billing_status,wanted.created_at)),'hex');
    RETURN wanted;
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o31_actual_v1(
    p_inv dayu_platform.agent_research_invocations,p_bill dayu_platform.provider_bill_matches
) RETURNS dayu_platform.provider_bill_lines
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    matched dayu_platform.provider_bill_matches%ROWTYPE;
    pending dayu_platform.provider_bill_matches%ROWTYPE;
    request dayu_platform.model_provider_request_receipts%ROWTYPE;
    line dayu_platform.provider_bill_lines%ROWTYPE;
    invalid constant text:='STAGED_O31_ACTUAL_SOURCE_INVALID';
BEGIN
    PERFORM b.tenant_id FROM dayu_platform.provider_bill_matches b WHERE false;
    PERFORM q.tenant_id FROM dayu_platform.model_provider_request_receipts q WHERE false;
    PERFORM dayu_platform._assert_staged_o31_actual_sources_v1();
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version,p_inv.intent_sha256,'PRIMARY');
    SELECT b.* INTO STRICT matched FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,b.source_kind,b.billing_status)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256,2,'BILL_LINE','MATCHED');
    IF invocation IS DISTINCT FROM p_inv OR matched IS DISTINCT FROM p_bill
       OR EXISTS (SELECT 1 FROM dayu_platform.provider_bill_matches b
          WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
                 b.invocation_id,b.invocation_version,b.intent_sha256)
              =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,
                invocation.experiment_config_sha256,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256)
            AND b.bill_match_generation>2) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT (s.request).* INTO STRICT request FROM dayu_platform._read_staged_o31_billing_source_v1(invocation) s;
    pending:=dayu_platform._read_staged_o31_actual_pending_v1(invocation,request,matched.prior_match_sha256);
    SELECT l.* INTO STRICT line FROM dayu_platform.provider_bill_lines l
    WHERE (l.tenant_id,l.bill_batch_id,l.bill_batch_version,l.provider_bill_line_id,l.line_sha256)
        =(matched.tenant_id,matched.bill_batch_id,matched.bill_batch_version,matched.provider_bill_line_id,matched.bill_line_sha256);
    IF matched IS DISTINCT FROM dayu_platform._build_staged_o31_actual_v1(invocation,request,pending,line,matched.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN line;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.append_staged_provider_billing_actual_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,
    p_pending_match_sha character,p_batch uuid,p_batch_version bigint,p_line_id text,p_line_sha character
) RETURNS dayu_platform.provider_bill_matches
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    request dayu_platform.model_provider_request_receipts%ROWTYPE;
    pending dayu_platform.provider_bill_matches%ROWTYPE;
    kept dayu_platform.provider_bill_matches%ROWTYPE;
    wanted dayu_platform.provider_bill_matches%ROWTYPE;
    line dayu_platform.provider_bill_lines%ROWTYPE;
    stamp timestamptz;
    constraint_name text;
    invalid constant text:='STAGED_O31_ACTUAL_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O31_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version=1 AND p_batch IS NOT NULL AND p_batch_version>0
        AND octet_length(convert_to(p_line_id,'UTF8')) BETWEEN 1 AND 160
        AND p_intent_sha::text COLLATE "C"~'^[0-9a-f]{64}$' AND p_pending_match_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_line_sha::text COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 复用原 O31 的 Q29 行锁。O30 导入行和 Q51 历史仅作不可变读取。
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha,'PRIMARY') FOR UPDATE;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    PERFORM b.tenant_id FROM dayu_platform.provider_bill_matches b WHERE false;
    PERFORM q.tenant_id FROM dayu_platform.model_provider_request_receipts q WHERE false;
    PERFORM dayu_platform._assert_staged_o31_actual_sources_v1();
    -- 在读取换账来源之前检查原调用已提交的账单状态，含首代不可用。
    SELECT b.* INTO kept FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha)
      AND b.bill_match_generation IN (1,2)
    ORDER BY b.bill_match_generation DESC LIMIT 1;
    IF kept.match_id IS NOT NULL THEN
        IF (kept.bill_match_generation,kept.billing_status)=(2,'MATCHED') THEN
            IF (kept.prior_match_sha256,kept.bill_batch_id,kept.bill_batch_version,kept.provider_bill_line_id,kept.bill_line_sha256)
                IS DISTINCT FROM (p_pending_match_sha,p_batch,p_batch_version,p_line_id,p_line_sha) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BILLING_MATCHED_TERMINAL_CORRECTION_INVALID';
            END IF;
            PERFORM dayu_platform._read_staged_o31_actual_v1(invocation,kept);
            RETURN kept;
        ELSIF kept.billing_status IN ('CONFLICT','UNAVAILABLE') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BILLING_STATUS_TERMINAL_REOPEN';
        ELSIF (kept.bill_match_generation,kept.billing_status) IS DISTINCT FROM (1,'PENDING') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;

    -- 与 O30 导入互锁，等待后按同一账户重读候选账单范围。
    PERFORM pg_advisory_xact_lock_shared(hashtextextended(
        'DAYU_STAGED_O30_BILL_IMPORT_V1:'||p_tenant::text||':'||invocation.provider_billing_account_id::text,0));
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT (s.request).* INTO STRICT request FROM dayu_platform._read_staged_o31_billing_source_v1(invocation) s;
    pending:=dayu_platform._read_staged_o31_actual_pending_v1(invocation,request,p_pending_match_sha);
    SELECT l.* INTO STRICT line FROM dayu_platform.provider_bill_lines l
    WHERE (l.tenant_id,l.bill_batch_id,l.bill_batch_version,l.provider_bill_line_id,l.line_sha256)
        =(p_tenant,p_batch,p_batch_version,p_line_id,p_line_sha);
    IF EXISTS (SELECT 1 FROM dayu_platform.provider_bill_lines l
          WHERE (l.tenant_id,l.provider_billing_account_id,l.provider_account_version,l.provider_account_digest,l.route_digest,
                 l.operation_id,l.logical_model,l.physical_model,l.currency)
              =(line.tenant_id,line.provider_billing_account_id,line.provider_account_version,line.provider_account_digest,
                line.route_digest,line.operation_id,line.logical_model,line.physical_model,line.currency)
            AND (l.bill_batch_id,l.bill_batch_version,l.provider_bill_line_id)
                IS DISTINCT FROM (line.bill_batch_id,line.bill_batch_version,line.provider_bill_line_id))
       OR EXISTS (SELECT 1 FROM dayu_platform.provider_bill_matches b
          WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
                 b.invocation_id,b.invocation_version,b.intent_sha256)
              =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
                p_invocation,p_invocation_version,p_intent_sha)
            AND b.bill_match_generation>2) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    stamp:=clock_timestamp();
    wanted:=dayu_platform._build_staged_o31_actual_v1(invocation,request,pending,line,stamp);
    INSERT INTO dayu_platform.provider_bill_matches SELECT (wanted).* RETURNING * INTO STRICT kept;
    IF kept IS DISTINCT FROM wanted THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN kept;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN unique_violation THEN
    GET STACKED DIAGNOSTICS constraint_name=CONSTRAINT_NAME;
    IF constraint_name='uq_bill_line_single_consumer' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BILLING_LINE_ALREADY_CONSUMED';
    END IF;
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O31_BILLING_RETRY';
WHEN serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O31_BILLING_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o31_actual_sources_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o31_actual_pending_v1(
    dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_staged_o31_actual_v1(
    dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,
    dayu_platform.provider_bill_matches,dayu_platform.provider_bill_lines,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o31_actual_v1(
    dayu_platform.agent_research_invocations,dayu_platform.provider_bill_matches)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.append_staged_provider_billing_actual_v1(
    uuid,uuid,bigint,character,character,uuid,bigint,text,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o31_actual_sources_v1(),
    dayu_platform._read_staged_o31_actual_pending_v1(
        dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,character),
    dayu_platform._build_staged_o31_actual_v1(
        dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,
        dayu_platform.provider_bill_matches,dayu_platform.provider_bill_lines,timestamptz),
    dayu_platform._read_staged_o31_actual_v1(dayu_platform.agent_research_invocations,dayu_platform.provider_bill_matches),
    dayu_platform.append_staged_provider_billing_actual_v1(uuid,uuid,bigint,character,character,uuid,bigint,text,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.append_staged_provider_billing_actual_v1(
    uuid,uuid,bigint,character,character,uuid,bigint,text,character) TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.provider_bill_lines,dayu_platform.provider_bill_import_batches
    TO dayu_platform_function_owner;
