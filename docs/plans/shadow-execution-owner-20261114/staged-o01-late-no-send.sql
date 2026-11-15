-- 隔离 O01 入库保护。沿用原 owner 的 Job/ARC 锁、写入与重放。
CREATE FUNCTION dayu_platform._verify_staged_late_no_send_o01_v1(
    invocation dayu_platform.agent_research_invocations,
    outcome dayu_platform.agent_run_outcome_commits
) RETURNS dayu_platform.agent_research_invocation_events
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    close_event dayu_platform.agent_research_invocation_events%ROWTYPE;
    prefix constant bytea:=convert_to('DAYU_C9_INVOCATION_TRANSITION_EVENT_V1','UTF8')||decode('00','hex');
    separator constant bytea:=decode('00','hex');
    schema_name constant text:='dayu.agent.no-send-audit';
    host_outcome constant text:='NO_SEND_PROVEN';
    conflict constant text:='AGENT_OUTCOME_INTEGRITY_CONFLICT';
    original_identity jsonb;
    identity jsonb;
    proof jsonb;
    envelope jsonb;
    expected_envelope bytea;
    receipt_set bytea;
    receipt_set_hash text;
    result_body bytea;
    result_b64 text;
    result_hash text;
    closed_at_us numeric;
    terminal_ordinal bigint;
    cause text;
    reason text;
BEGIN
    IF (outcome.host_outcome=host_outcome AND outcome.result_schema_name=schema_name
        AND outcome.result_schema_version=1 AND isfinite(outcome.committed_at)
        AND (outcome.tenant_id,outcome.job_run_id,outcome.correlation_id,outcome.reserved_host_run_id,
             outcome.sink_key_sha256,outcome.original_invocation_attempt_id,outcome.original_invocation_attempt_fence,
             outcome.original_invocation_attempt_token_sha256)
            =(invocation.tenant_id,invocation.job_run_id,invocation.correlation_id,invocation.reserved_host_run_id,
              invocation.sink_key_sha256,invocation.original_invocation_attempt_id,invocation.original_invocation_attempt_fence,
              invocation.original_invocation_attempt_token_sha256)
        AND outcome.completing_attempt_id IS NOT NULL AND outcome.completing_attempt_fence>0
        AND outcome.completing_attempt_token_sha256::text COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
    END IF;
    close_event:=dayu_platform._read_staged_o20_no_send_v1(invocation);
    cause:=convert_from(substr(close_event.event_bytes,octet_length(prefix)+1),'UTF8')::jsonb
        #>>'{fields,21,value,records,0,fields,0,value}';
    reason:=CASE cause
        WHEN 'CANCEL_REQUESTED' THEN 'CANCELLED_BEFORE_SEND'
        WHEN 'DEADLINE_REACHED' THEN 'DEADLINE_BEFORE_SEND'
        WHEN 'LEASE_EXPIRED' THEN 'OWNER_CLOSED_BEFORE_SEND'
    END;
    closed_at_us:=extract(epoch FROM close_event.occurred_at)*1000000;
    envelope:=dayu_platform.parse_pg_retained_canonical_document_v1(outcome.envelope_bytes)::jsonb;
    IF (reason IS NOT NULL AND close_event.occurred_at<=outcome.committed_at
        AND closed_at_us BETWEEN 0 AND 253402300799999999 AND closed_at_us=trunc(closed_at_us)
        AND jsonb_typeof(envelope->'terminal_ordinal')='number'
        AND (envelope->>'terminal_ordinal') COLLATE "C" ~ '^[1-9][0-9]{0,18}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
    END IF;
    terminal_ordinal:=(envelope->>'terminal_ordinal')::bigint;

    original_identity:=jsonb_build_object(
        'tenant_id',replace(invocation.tenant_id::text,'-',''),
        'job_run_id',replace(invocation.job_run_id::text,'-',''),
        'correlation_id',replace(invocation.correlation_id::text,'-',''),
        'reserved_host_run_id',invocation.reserved_host_run_id,
        'sink_key_sha256',invocation.sink_key_sha256::text,
        'original_attempt_id',replace(invocation.original_invocation_attempt_id::text,'-',''),
        'original_fence',invocation.original_invocation_attempt_fence,
        'original_token_sha256',invocation.original_invocation_attempt_token_sha256::text);
    identity:=original_identity||jsonb_build_object(
        'initial_completing_attempt_id',replace(outcome.completing_attempt_id::text,'-',''),
        'initial_completing_fence',outcome.completing_attempt_fence,
        'initial_completing_token_sha256',outcome.completing_attempt_token_sha256::text);
    proof:=original_identity||jsonb_build_object(
        'schema_version',1,'prior_authority_state','UNISSUED','closed_state','NO_SEND_CLOSED_UNISSUED',
        'send_authority_id',NULL,'send_authority_fence',NULL,'authority_fingerprint',NULL,
        'closed_at_utc_us',closed_at_us::bigint);
    proof:=proof||jsonb_build_object('close_decision_sha256',encode(sha256(
        convert_to('dayu.agent.no-send-close/v1','UTF8')||separator
        ||dayu_platform.encode_pg_retained_json_value_v1(proof::json,1)),'hex'));
    receipt_set:=dayu_platform.encode_pg_retained_json_value_v1(
        ((original_identity-ARRAY['original_fence','original_token_sha256'])
            ||jsonb_build_object('schema_version',1,'entries','[]'::jsonb))::json,1);
    receipt_set_hash:=encode(sha256(convert_to('dayu.agent.provider-receipt-set/v1','UTF8')||separator||receipt_set),'hex');
    result_body:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_version',1,'identity',identity,'host_invocation_outcome',host_outcome,
        'terminal_ordinal',terminal_ordinal,'lifecycle_receipt_set_sha256',receipt_set_hash,
        'evidence',json_build_object('reason',reason,'authority_close_proof',proof)),1);
    result_b64:=replace(encode(result_body,'base64'),chr(10),'');
    result_hash:=encode(sha256(convert_to('dayu.agent.outcome-document/v1','UTF8')||separator
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'schema_name',schema_name,'schema_version',1,'canonical_bytes',result_b64),1)),'hex');
    expected_envelope:=dayu_platform.encode_pg_retained_json_value_v1((identity||jsonb_build_object(
        'schema_version',1,'host_invocation_outcome',host_outcome,'result_schema_name',schema_name,
        'result_schema_version',1,'result_canonical_bytes',result_b64,'result_sha256',result_hash,
        'lifecycle_receipt_set_canonical_bytes',replace(encode(receipt_set,'base64'),chr(10),''),
        'lifecycle_receipt_set_sha256',receipt_set_hash,'terminal_ordinal',terminal_ordinal))::json,1);
    IF (outcome.result_document_bytes,outcome.result_document_sha256::text,outcome.envelope_bytes,outcome.envelope_sha256::text)
        IS DISTINCT FROM (result_body,result_hash,expected_envelope,
            encode(sha256(convert_to('dayu.agent.outcome-envelope/v1','UTF8')||separator||expected_envelope),'hex')) THEN
        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
    END IF;
    RETURN close_event;
EXCEPTION WHEN data_exception OR check_violation THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
END;
$body$;

CREATE FUNCTION dayu_platform.guard_staged_o01_late_no_send_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    arc_state text;
    staged_research boolean;
    conflict constant text:='AGENT_OUTCOME_INTEGRITY_CONFLICT';
BEGIN
    IF (TG_OP='INSERT' AND TG_RELID='dayu_platform.agent_run_outcome_commits'::regclass) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
    END IF;
    SELECT c.send_authority_state,
           (j.request_payload_schema_name,j.request_payload_schema_version)=('fixture.research-primary',1)
      INTO STRICT arc_state,staged_research
    FROM dayu_platform.agent_run_correlations c
    JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(c.tenant_id,c.job_run_id)
    WHERE (c.tenant_id,c.id,c.job_run_id,c.reserved_host_run_id,c.original_invocation_attempt_id,
           c.original_invocation_attempt_fence,c.original_invocation_attempt_token_sha256)
        =(NEW.tenant_id,NEW.correlation_id,NEW.job_run_id,NEW.reserved_host_run_id,NEW.original_invocation_attempt_id,
          NEW.original_invocation_attempt_fence,NEW.original_invocation_attempt_token_sha256);
    -- O01 已按原顺序锁住 Job 和 ARC。这里只核对同一关闭状态，不新增行锁。
    IF staged_research IS NOT TRUE OR (arc_state IS DISTINCT FROM 'NO_SEND_CLOSED_UNISSUED' AND NOT EXISTS (
        SELECT 1 FROM dayu_platform.agent_research_invocations i
        WHERE (i.tenant_id,i.job_run_id,i.correlation_id,i.state)
            =(NEW.tenant_id,NEW.job_run_id,NEW.correlation_id,'NO_SEND_CLOSED_UNISSUED')
    )) THEN
        RETURN NEW;
    END IF;
    IF current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
    END IF;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.job_run_id,i.correlation_id,i.sink_key_sha256,i.state)
        =(NEW.tenant_id,NEW.job_run_id,NEW.correlation_id,NEW.sink_key_sha256,'NO_SEND_CLOSED_UNISSUED');
    PERFORM dayu_platform._verify_staged_late_no_send_o01_v1(invocation,NEW);
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict;
END;
$body$;

ALTER FUNCTION dayu_platform._verify_staged_late_no_send_o01_v1(dayu_platform.agent_research_invocations,
    dayu_platform.agent_run_outcome_commits) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.guard_staged_o01_late_no_send_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._verify_staged_late_no_send_o01_v1(dayu_platform.agent_research_invocations,
    dayu_platform.agent_run_outcome_commits),dayu_platform.guard_staged_o01_late_no_send_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 这个并装目录只增一条 INSERT 触发器。原 F0 切换/逆向仍使用原目录验证器。
CREATE FUNCTION dayu_platform._assert_staged_o01_late_no_send_catalog_v1(installed boolean) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    subject constant oid:='dayu_platform.agent_run_outcome_commits'::regclass::oid;
    owner_id constant oid:='dayu_platform_function_owner'::regrole::oid;
    app_id constant oid:='dayu_platform_app'::regrole::oid;
    invalid constant text:='STAGED_O01_LATE_NO_SEND_CATALOG_INVALID';
BEGIN
    IF installed IS NULL OR NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid=subject
          AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity)
       OR (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=subject AND NOT t.tgisinternal)
          IS DISTINCT FROM (CASE WHEN installed THEN 2::bigint ELSE 1::bigint END)
       OR EXISTS (
          SELECT 1 FROM (VALUES
              ('tr_q001_storage_v1','guard_q001_storage_v1()',27,'O'),
              ('tr_staged_o01_late_no_send','guard_staged_o01_late_no_send_v1()',7,'A')
          ) AS expected(name,signature,trigger_type,enabled)
          LEFT JOIN pg_trigger t ON (t.tgrelid,t.tgname)=(subject,expected.name)
          WHERE (installed OR expected.trigger_type=27) AND
              (t.tgfoid=to_regprocedure('dayu_platform.'||expected.signature) AND t.tgtype=expected.trigger_type
               AND t.tgenabled::text=expected.enabled AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
               AND t.tgconstraint=0 AND t.tgparentid=0 AND t.tgqual IS NULL AND t.tgnargs=0 AND t.tgattr::text=''
               AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL) IS NOT TRUE
       ) OR EXISTS (
          SELECT 1 FROM (VALUES
              ('guard_q001_storage_v1()',
               '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152','trigger','v',true,false,false,false),
              ('commit_agent_run_outcome_v1(uuid,text,uuid,uuid,text,uuid,bigint,text,uuid,bigint,text,text,'
                  ||'bytea,text,text,integer,bytea,text,uuid,bigint,text)',
               '746652be0bd50ab4346b0fb4699ea97acc0d30d0c2c2d572c7fc5576ee0defb0',
               'dayu_platform.agent_run_outcome_commits','v',true,true,true,false),
              ('read_agent_run_outcome_v1(uuid,text)',
               '7d3ca192e792f303d850c6b2a0f6510ef9d818b8661869311885e523f7fe68d6',
               'dayu_platform.agent_run_outcome_commits','v',true,true,true,false),
              ('guard_staged_o01_late_no_send_v1()',
               '66b948d0ee887d80eded5b74f61971a8757e0ad5c4c4114bc0e3710ed003e545','trigger','v',true,false,false,true),
              ('_verify_staged_late_no_send_o01_v1(dayu_platform.agent_research_invocations,'
                  ||'dayu_platform.agent_run_outcome_commits)',
               '9b9c4785ccb42fe39beb74e468deb632c064157f0b4d85b971658c2cfbee4a39',
               'dayu_platform.agent_research_invocation_events','s',false,false,false,true),
              ('_read_staged_o20_no_send_v1(dayu_platform.agent_research_invocations)',
               'd86d60338403202820980b9d033d8fa95f3a74a3fb471b3762fdbf88b0d47c9c',
               'dayu_platform.agent_research_invocation_events','s',false,false,false,true)
          ) AS expected(signature,body_sha,result_type,volatility,definer,returns_set,app_allowed,staged)
          LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||expected.signature)
          WHERE (p.proowner=owner_id AND p.prokind='f' AND p.provolatile::text=expected.volatility AND p.proparallel='u'
                AND p.prosecdef=expected.definer AND NOT (p.proisstrict OR p.proleakproof)
                AND p.proretset=expected.returns_set AND p.prorettype=to_regtype(expected.result_type)
                AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
                AND p.proconfig=CASE WHEN expected.staged
                    THEN ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
                    ELSE ARRAY['search_path=pg_catalog, dayu_platform','row_security=on'] END
                AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
                AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                    WHERE a.grantee<>owner_id AND NOT (expected.app_allowed AND a.grantee=app_id
                        AND a.privilege_type='EXECUTE' AND NOT a.is_grantable))
                AND (NOT expected.app_allowed OR has_function_privilege(app_id,p.oid,'EXECUTE'))) IS NOT TRUE
       )
       OR EXISTS (SELECT 1 FROM (VALUES (app_id),('dayu_platform_audit'::regrole::oid),
                                        ('dayu_platform_system_executor'::regrole::oid)) AS role_id(id)
          WHERE has_any_column_privilege(role_id.id,subject,'INSERT,UPDATE')
             OR has_table_privilege(role_id.id,subject,'DELETE,TRUNCATE')) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o01_late_no_send_catalog_v1(boolean) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o01_late_no_send_catalog_v1(boolean)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

LOCK TABLE dayu_platform.agent_run_outcome_commits IN ACCESS EXCLUSIVE MODE;
SELECT dayu_platform._assert_staged_o01_late_no_send_catalog_v1(false);
DO $attach$
BEGIN
    -- 旧的 O01 回执从原写入函数直接重放。候选应在首个迟到回执之前装入。
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O01_LATE_NO_SEND_PREFLIGHT_REQUIRES_READ_COMMITTED';
    END IF;
    IF EXISTS (SELECT 1 FROM (VALUES
        ('dayu_platform.agent_run_outcome_commits'::regclass),('dayu_platform.agent_research_invocations'::regclass),
        ('dayu_platform.agent_research_invocation_events'::regclass),('dayu_platform.job_runs'::regclass)
    ) AS required(relation) WHERE row_security_active(required.relation)) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O01_LATE_NO_SEND_PREFLIGHT_REQUIRES_ALL_ROWS';
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.agent_research_invocations i
        JOIN dayu_platform.job_runs j ON (j.tenant_id,j.id)=(i.tenant_id,i.job_run_id)
        JOIN dayu_platform.agent_run_outcome_commits o
          ON (o.tenant_id,o.job_run_id,o.correlation_id,o.sink_key_sha256)
            =(i.tenant_id,i.job_run_id,i.correlation_id,i.sink_key_sha256)
        LEFT JOIN dayu_platform.agent_research_invocation_events e
          ON (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256,e.event_ordinal,e.event_kind)
            =(i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,1,'NO_SEND')
        WHERE (j.request_payload_schema_name,j.request_payload_schema_version)=('fixture.research-primary',1)
          AND i.state='NO_SEND_CLOSED_UNISSUED'
          AND (o.host_outcome IS DISTINCT FROM 'NO_SEND_PROVEN'
               OR e.occurred_at IS NULL OR o.committed_at>=e.occurred_at)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O01_LATE_NO_SEND_PREEXISTING_OUTCOME';
    END IF;
END;
$attach$;
CREATE TRIGGER tr_staged_o01_late_no_send BEFORE INSERT ON dayu_platform.agent_run_outcome_commits
    FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_staged_o01_late_no_send_v1();
ALTER TABLE dayu_platform.agent_run_outcome_commits ENABLE ALWAYS TRIGGER tr_staged_o01_late_no_send;
SELECT dayu_platform._assert_staged_o01_late_no_send_catalog_v1(true);
