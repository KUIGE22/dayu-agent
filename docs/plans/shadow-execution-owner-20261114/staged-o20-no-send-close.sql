-- 隔离候选。O20 只关闭真实研究 Job 的未签发权限，并提交原 Q29、ARC 与 Q30 行。
-- 冻结 C9 全局部署未改动。此版本在原 Q30 文档后追加 writer_xid，再计算整行摘要。
CREATE FUNCTION dayu_platform._assert_staged_o20_no_send_guards_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role')<>'origin'
       OR EXISTS (
          SELECT 1
          FROM (VALUES
              ('dayu_platform.agent_research_invocations'::regclass,'tr_q029_storage_v1',
               'dayu_platform.guard_q029_storage_v1()'::regprocedure,27,true,
               'c1d3a3529c9341a53de788058eadd1eb709c12ed4a348080c95206d88e46508c',NULL),
              ('dayu_platform.agent_research_invocation_events'::regclass,'tr_q030_storage_v1',
               'dayu_platform.guard_q030_storage_v1()'::regprocedure,27,true,
               '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152',NULL),
              ('dayu_platform.agent_run_correlations'::regclass,'guard_agent_run_correlations_immutable_columns_trigger',
               'dayu_platform.guard_agent_run_correlations_immutable_columns()'::regprocedure,19,false,
               'bed0f642778916ebe934743ea4e05f20cf01a10d03d96a908dae7eb6ac8480fe',
               'd211178580ed7e47123da10669e9c71679024624e2b2300b1b428b967372c8a3')
          ) AS pin(rel,name,routine,timing,protected,body_sha,alternate_sha)
          JOIN pg_class c ON c.oid=pin.rel
          LEFT JOIN pg_trigger t ON (t.tgrelid,t.tgname)=(pin.rel,pin.name)
          LEFT JOIN pg_proc p ON p.oid=pin.routine
          WHERE (c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(c.oid)
                 AND t.tgfoid=pin.routine AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
                 AND t.tgtype=pin.timing AND t.tgnargs=0 AND t.tgattr::text='' AND t.tgqual IS NULL
                 AND t.tgparentid=0 AND t.tgconstraint=0 AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
                 AND (t.tgenabled='A' OR (NOT pin.protected AND t.tgenabled='O'))
                 AND p.prosecdef=pin.protected AND p.provolatile='v' AND p.proparallel='u'
                 AND p.prorettype='pg_catalog.trigger'::regtype AND NOT (p.proisstrict OR p.proretset)
                 AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
                 AND p.proowner=CASE WHEN pin.protected THEN current_user::regrole::oid ELSE c.relowner END
                 AND p.proconfig IS NOT DISTINCT FROM CASE WHEN pin.protected
                     THEN ARRAY['search_path=pg_catalog, dayu_platform','row_security=on'] END
                 AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IN (pin.body_sha,pin.alternate_sha))
                IS NOT TRUE
       )
       OR EXISTS (
          SELECT 1 FROM (VALUES
             ('dayu_platform.agent_research_invocations'::regclass),
             ('dayu_platform.agent_research_invocation_events'::regclass),
             ('dayu_platform.agent_run_correlations'::regclass)
          ) rel(id)
          CROSS JOIN (VALUES ('dayu_platform_app'::regrole),('dayu_platform_audit'::regrole),
                             ('dayu_platform_system_executor'::regrole)) actor(role)
          WHERE has_any_column_privilege(actor.role,rel.id,'INSERT,UPDATE')
             OR has_table_privilege(actor.role,rel.id,'DELETE,TRUNCATE')
       )
       OR EXISTS (
          SELECT 1 FROM (VALUES
              ('dayu_platform.job_runs'::regclass),('dayu_platform.job_attempts'::regclass),
              ('dayu_platform.job_leases'::regclass),('dayu_platform.job_definitions'::regclass),
              ('dayu_platform.model_budget_accounts'::regclass),('dayu_platform.model_budget_reservations'::regclass),
              ('dayu_platform.model_provider_request_receipts'::regclass),
              ('dayu_platform.agent_run_outcome_commits'::regclass),
              ('dayu_platform.agent_research_invocation_results'::regclass),
              ('dayu_platform.provider_bill_matches'::regclass)
          ) rel(id) JOIN pg_class c ON c.oid=rel.id
          WHERE NOT (c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(rel.id))
       )
       OR EXISTS (
          SELECT 1
          FROM (VALUES
             ('dayu_platform._stage_o15_assert_system_v1(uuid)',
              'b62dda1586c256ad544c31b431e1853cb993a9ccb4e0bcbf78013660ec6a8c14','s',false),
             ('dayu_platform._stage_o15_job_utc_isoformat_v1(timestamptz)',
              '234355be7cc39c6ba8564009f681543b5392afc95bf938f8b5d667686a055f5e','i',false),
             ('dayu_platform.knowledge_text_json_v1(text)',
              '7240967c1127fa5cf8a11eef8274a70ac7a79230947a75ca15089d2e36e68a30','i',true),
             ('dayu_platform.knowledge_timestamp_json_v1(timestamptz)',
              '95ea0c23f8acbddd906f2f09527a3a2dbd8627c8ae417c73bf488ec48a119b93','i',true),
             ('dayu_platform.knowledge_bpchar_json_v1(character)',
              '0f9eed1723a4b57ff48de2d2bdc92ef132e1c8a16112ca30a9d5c56d192163fa','i',true),
             ('dayu_platform.knowledge_int8_json_v1(bigint)',
              'feb40b61defa07340d7b9e15a510c2a25f2e9022b7dc50d2ccb4aa9a61c09fc8','i',true),
             ('dayu_platform.knowledge_int4_json_v1(integer)',
              'feb40b61defa07340d7b9e15a510c2a25f2e9022b7dc50d2ccb4aa9a61c09fc8','i',true),
             ('dayu_platform.knowledge_bytea_json_v1(bytea)',
              '3811fd67e4f5418cc71b1ffaf4920b4614cfebc07ee3d26af9f5a3d5aebfe567','i',true)
          ) pin(signature,body_sha,vol,definer)
          LEFT JOIN pg_proc p ON p.oid=to_regprocedure(pin.signature)
          WHERE (p.proowner=current_user::regrole AND p.provolatile::text=pin.vol AND p.prosecdef=pin.definer
                 AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=pin.body_sha) IS NOT TRUE
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O20_NATIVE_GUARDS_INVALID';
    END IF;
END;
$body$;

-- Native fields preserve array order and scalar encodings (UTC epoch us, bytea base64, char padding).
CREATE FUNCTION dayu_platform._staged_o20_wire_fields_v1(p_row jsonb,p_fields text[]) RETURNS text
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT string_agg('{"name":'||dayu_platform.knowledge_text_json_v1(field.name)
        ||',"sql_type":'||dayu_platform.knowledge_text_json_v1(field.kind)||',"value":'||
        CASE field.kind
            WHEN 'bigint' THEN dayu_platform.knowledge_int8_json_v1(field.value::bigint)
            WHEN 'integer' THEN dayu_platform.knowledge_int4_json_v1(field.value::integer)
            WHEN 'char(64)' THEN dayu_platform.knowledge_bpchar_json_v1(field.value::character(64))
            WHEN 'timestamptz' THEN dayu_platform.knowledge_timestamp_json_v1(field.value::timestamptz)
            WHEN 'bytea' THEN dayu_platform.knowledge_bytea_json_v1(field.value::bytea)
            WHEN 'boolean' THEN COALESCE(field.value,'null')
            ELSE dayu_platform.knowledge_text_json_v1(field.value)
        END||'}',',' ORDER BY slot.ordinality)
    FROM unnest(p_fields) WITH ORDINALITY AS slot(spec,ordinality)
    CROSS JOIN LATERAL (SELECT split_part(slot.spec,':',1) AS name,split_part(slot.spec,':',2) AS kind,
                              p_row->>split_part(slot.spec,':',1) AS value) field
$body$;

CREATE FUNCTION dayu_platform._staged_o20_capture_fields_v1(p_fields jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT jsonb_object_agg(field.value->>'name',CASE field.value->>'sql_type'
        WHEN 'timestamptz' THEN to_jsonb(CASE
            WHEN field.value->>'value' IN ('infinity','-infinity') THEN (field.value->>'value')::timestamptz
            ELSE '2000-01-01 00:00:00+00'::timestamptz
                 +make_interval(days=>div((field.value->>'value')::numeric,86400000000)::integer)
                 +mod((field.value->>'value')::numeric,86400000000)::double precision*interval '1 microsecond'
            END)
        WHEN 'bytea' THEN to_jsonb(decode(field.value->>'value','base64'))
        ELSE field.value->'value' END)
    FROM jsonb_array_elements(p_fields) field(value)
$body$;

CREATE FUNCTION dayu_platform._staged_o20_no_send_bytes_v1(
    p_inv dayu_platform.agent_research_invocations,
    p_before dayu_platform.agent_run_correlations,p_after dayu_platform.agent_run_correlations,
    p_job dayu_platform.job_runs,p_attempt dayu_platform.job_attempts,p_lease dayu_platform.job_leases,
    p_at timestamptz,p_cause text,p_writer_xid text
) RETURNS bytea
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    WITH specs AS (
        SELECT ARRAY[
            'id:uuid','tenant_id:uuid','job_run_id:uuid',
            'attempt_id:uuid','idempotency_key:text','reserved_host_run_id:text',
            'state:text','observed_at:timestamptz','created_at:timestamptz',
            'updated_at:timestamptz','version:integer','original_invocation_attempt_id:uuid',
            'original_invocation_attempt_fence:bigint','original_invocation_attempt_token_sha256:char(64)','send_authority_id:uuid',
            'send_authority_fence:bigint','send_authority_issued_at:timestamptz','send_authority_expires_at:timestamptz',
            'send_authority_request_fingerprint:char(64)','send_authority_state:text','send_authority_fingerprint:char(64)',
            'sink_key_sha256:char(64)','start_dispatch_version:bigint','invocation_authority_slot_active:boolean',
            'invocation_authority_slot_fingerprint:char(64)','last_observation_sha256:char(64)'
        ] AS arc_fields
    )
    SELECT convert_to('DAYU_C9_INVOCATION_TRANSITION_EVENT_V1','UTF8')||decode('00','hex')
        ||convert_to('{"fields":['||dayu_platform._staged_o20_wire_fields_v1(
          to_jsonb(p_inv)||jsonb_build_object('event_ordinal',1,'event_kind','NO_SEND','occurred_at',p_at),ARRAY[
            'tenant_id:uuid','invocation_id:uuid','invocation_version:bigint',
            'intent_sha256:char(64)','event_ordinal:bigint','event_kind:varchar(32)',
            'occurred_at:timestamptz','job_run_id:uuid','correlation_id:uuid',
            'reserved_host_run_id:text','original_invocation_attempt_id:uuid','original_invocation_attempt_fence:bigint',
            'original_invocation_attempt_token_sha256:char(64)','send_authority_id:uuid','send_authority_fence:bigint',
            'send_authority_issued_at:timestamptz','send_authority_expires_at:timestamptz','send_authority_request_fingerprint:char(64)',
            'send_authority_fingerprint:char(64)','authority_sink_key_sha256:char(64)','start_dispatch_version:bigint'
          ])||',{"name":"source","sql_type":"record:investment.invocation-transition-source:v1",'
          ||'"value":{"records":[{"fields":['||dayu_platform._staged_o20_wire_fields_v1(
               jsonb_build_object('cause',p_cause),ARRAY['cause:varchar(32)'])
          ||'],"record":"NO_SEND_CAUSE"},{"fields":['
          ||dayu_platform._staged_o20_wire_fields_v1(to_jsonb(p_before),specs.arc_fields)
          ||'],"record":"CORRELATION_PRIOR_CAPTURE"},{"fields":['
          ||dayu_platform._staged_o20_wire_fields_v1(to_jsonb(p_job),ARRAY[
            'id:uuid','tenant_id:uuid','definition_id:uuid',
            'idempotency_key:text','request_fingerprint:char(64)','payload_bytes:bytea',
            'payload_sha256:char(64)','state:text','available_at:timestamptz',
            'deadline_at:timestamptz','current_attempt_number:integer','next_event_sequence:bigint',
            'cancel_requested_at:timestamptz','cancel_reason:text','completed_at:timestamptz',
            'safe_failure_code:text','created_at:timestamptz','updated_at:timestamptz',
            'version:integer'
          ])||'],"record":"JOB_RUN_FULL_CAPTURE"},{"fields":['
          ||dayu_platform._staged_o20_wire_fields_v1(to_jsonb(p_attempt),ARRAY[
            'id:uuid','tenant_id:uuid','job_run_id:uuid',
            'attempt_number:integer','worker_id:text','state:text',
            'fence:bigint','lease_token_sha256:char(64)','claimed_at:timestamptz',
            'lease_expires_at:timestamptz','last_heartbeat_at:timestamptz','finished_at:timestamptz',
            'safe_failure_code:text','created_at:timestamptz','updated_at:timestamptz',
            'version:integer'
          ])||'],"record":"JOB_ATTEMPT_FULL_CAPTURE"},{"fields":['
          ||dayu_platform._staged_o20_wire_fields_v1(to_jsonb(p_lease),ARRAY[
            'id:uuid','tenant_id:uuid','job_run_id:uuid',
            'attempt_id:uuid','fence:bigint','token_sha256:char(64)',
            'acquired_at:timestamptz','expires_at:timestamptz','released_at:timestamptz',
            'release_reason:text','created_at:timestamptz','updated_at:timestamptz',
            'version:integer'
          ])||'],"record":"JOB_LEASE_FULL_CAPTURE"},{"fields":['
          ||dayu_platform._staged_o20_wire_fields_v1(to_jsonb(p_after),specs.arc_fields)
          ||'],"record":"CORRELATION_CAPTURE"}],"tag":"AFFIRMATIVE_NO_SEND_V1"}}],'
          ||'"schema_name":"investment.invocation-transition-event","schema_version":1,"writer_xid":'
          ||dayu_platform.knowledge_text_json_v1(p_writer_xid)||'}','UTF8')
    FROM specs
$body$;

CREATE FUNCTION dayu_platform._staged_o20_no_send_cause_v1(
    p_inv dayu_platform.agent_research_invocations,p_arc dayu_platform.agent_run_correlations,
    p_job dayu_platform.job_runs,p_attempt dayu_platform.job_attempts,p_lease dayu_platform.job_leases,
    p_at timestamptz
) RETURNS text
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    definition dayu_platform.job_definitions%ROWTYPE;
    material bytea;
BEGIN
    SELECT d.* INTO STRICT definition FROM dayu_platform.job_definitions d
    WHERE (d.tenant_id,d.id)=(p_job.tenant_id,p_job.definition_id);
    IF (ROW(definition.job_type,definition.payload_schema_name,definition.payload_schema_version,
            definition.max_attempts,definition.retry_base_seconds,definition.retry_max_seconds,definition.lease_duration_seconds)
        =ROW('fixture_research_primary','fixture.research-primary',1,1,1,1,300)
        AND ROW(p_job.request_payload_schema_name,p_job.request_payload_schema_version)
        =ROW(definition.payload_schema_name,definition.payload_schema_version)
        AND p_job.tenant_id=p_inv.tenant_id AND p_job.id=p_inv.job_run_id
        AND p_arc.tenant_id=p_inv.tenant_id AND p_arc.id=p_inv.correlation_id AND p_arc.job_run_id=p_inv.job_run_id
        AND p_arc.reserved_host_run_id=p_inv.reserved_host_run_id AND p_arc.attempt_id=p_inv.original_invocation_attempt_id
        AND ROW(p_arc.original_invocation_attempt_id,p_arc.original_invocation_attempt_fence,p_arc.original_invocation_attempt_token_sha256)
           =ROW(p_inv.original_invocation_attempt_id,p_inv.original_invocation_attempt_fence,p_inv.original_invocation_attempt_token_sha256)
        AND ROW(p_attempt.tenant_id,p_attempt.job_run_id,p_attempt.id,p_attempt.fence,p_attempt.lease_token_sha256)
           =ROW(p_inv.tenant_id,p_inv.job_run_id,p_inv.original_invocation_attempt_id,
                p_inv.original_invocation_attempt_fence,p_inv.original_invocation_attempt_token_sha256)
        AND ROW(p_lease.tenant_id,p_lease.job_run_id,p_lease.attempt_id,p_lease.fence,p_lease.token_sha256)
           =ROW(p_attempt.tenant_id,p_attempt.job_run_id,p_attempt.id,p_attempt.fence,p_attempt.lease_token_sha256)
        AND p_arc.invocation_authority_slot_active AND p_arc.invocation_authority_slot_fingerprint IS NOT NULL
        AND p_arc.start_dispatch_version=0
        AND ROW(p_arc.send_authority_id,p_arc.send_authority_fence,p_arc.send_authority_issued_at,
                p_arc.send_authority_expires_at,p_arc.send_authority_request_fingerprint,
                p_arc.send_authority_fingerprint,p_arc.sink_key_sha256) IS NULL
        AND ROW(p_inv.send_authority_id,p_inv.send_authority_fence,p_inv.send_authority_issued_at,
                p_inv.send_authority_expires_at,p_inv.send_authority_request_fingerprint,
                p_inv.send_authority_fingerprint,p_inv.authority_sink_key_sha256,p_inv.start_dispatch_version) IS NULL
        AND isfinite(p_at) AND isfinite(p_job.deadline_at) AND isfinite(p_job.original_available_at)
        AND p_job.original_available_at<p_job.deadline_at AND p_job.created_at<=p_at AND p_job.updated_at<=p_at
        AND isfinite(p_attempt.lease_expires_at) AND p_attempt.claimed_at<p_attempt.lease_expires_at
        AND p_attempt.claimed_at<=p_at AND p_attempt.updated_at<=p_at
        AND p_lease.acquired_at<p_lease.expires_at AND p_lease.acquired_at<=p_at AND p_lease.updated_at<=p_at
        AND p_arc.created_at<=p_at AND p_inv.created_at<=p_at
        AND octet_length(p_job.payload_bytes) BETWEEN 1 AND 65536
        AND encode(sha256(p_job.payload_bytes),'hex')=p_job.payload_sha256) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O20_NO_SEND_SOURCE_INVALID';
    END IF;

    material:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'job_type',definition.job_type,'payload_schema_name',definition.payload_schema_name,
        'payload_schema_version',definition.payload_schema_version,'max_attempts',definition.max_attempts,
        'retry_base_seconds',definition.retry_base_seconds,'retry_max_seconds',definition.retry_max_seconds,
        'lease_duration_seconds',definition.lease_duration_seconds,
        'request_payload_schema_name',p_job.request_payload_schema_name,
        'request_payload_schema_version',p_job.request_payload_schema_version,'request_payload_sha256',p_job.payload_sha256::text,
        'available_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p_job.original_available_at),
        'deadline_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p_job.deadline_at)),1);
    IF encode(sha256(material),'hex') IS DISTINCT FROM p_job.request_fingerprint::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O20_NO_SEND_SOURCE_INVALID';
    END IF;

    -- The native attempt expiry is renewable. The initial Q07 lease expiry is retained evidence.
    RETURN CASE
        WHEN p_job.cancel_requested_at<=p_at THEN 'CANCEL_REQUESTED'
        WHEN p_job.deadline_at<=p_at THEN 'DEADLINE_REACHED'
        WHEN p_attempt.lease_expires_at<=p_at THEN 'LEASE_EXPIRED'
    END;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O20_NO_SEND_SOURCE_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o20_no_send_v1(p_inv dayu_platform.agent_research_invocations)
RETURNS dayu_platform.agent_research_invocation_events
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    event dayu_platform.agent_research_invocation_events%ROWTYPE;
    arc dayu_platform.agent_run_correlations%ROWTYPE;
    before_arc dayu_platform.agent_run_correlations%ROWTYPE;
    after_arc dayu_platform.agent_run_correlations%ROWTYPE;
    expected_arc dayu_platform.agent_run_correlations%ROWTYPE;
    job dayu_platform.job_runs%ROWTYPE;
    captured_job dayu_platform.job_runs%ROWTYPE;
    attempt dayu_platform.job_attempts%ROWTYPE;
    lease dayu_platform.job_leases%ROWTYPE;
    document jsonb;
    records jsonb;
    writer_xid text;
    cause text;
    prefix constant bytea:=convert_to('DAYU_C9_INVOCATION_TRANSITION_EVENT_V1','UTF8')||decode('00','hex');
    invalid constant text:='STAGED_O20_NO_SEND_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._assert_staged_o20_no_send_guards_v1();
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version)=(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version);
    IF invocation IS DISTINCT FROM p_inv OR (p_inv.state,p_inv.row_version) IS DISTINCT FROM ('NO_SEND_CLOSED_UNISSUED',1::bigint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT event FROM dayu_platform.agent_research_invocation_events e
    WHERE (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256,e.event_ordinal,e.event_kind)
        =(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version,p_inv.intent_sha256,1,'NO_SEND');
    IF (octet_length(event.event_bytes) BETWEEN octet_length(prefix)+1 AND 131072
        AND substr(event.event_bytes,1,octet_length(prefix))=prefix AND isfinite(event.occurred_at)
        AND encode(sha256(event.event_bytes),'hex')=event.event_sha256) IS NOT TRUE
        OR EXISTS (SELECT 1 FROM dayu_platform.agent_research_invocation_events e
          WHERE (e.tenant_id,e.invocation_id,e.invocation_version)=(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version)
            AND NOT ((e.event_ordinal,e.event_kind) IN ((0,'BOUND'),(1,'NO_SEND'))))
        OR EXISTS (SELECT 1 FROM dayu_platform.model_provider_request_receipts r
          WHERE (r.tenant_id,r.invocation_id,r.invocation_version)=(p_inv.tenant_id,p_inv.invocation_id,p_inv.invocation_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    document:=convert_from(substr(event.event_bytes,octet_length(prefix)+1),'UTF8')::jsonb;
    writer_xid:=document->>'writer_xid';
    IF (jsonb_typeof(document->'writer_xid')='string' AND writer_xid COLLATE "C"~'^[1-9][0-9]{0,19}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF writer_xid::numeric>18446744073709551615 OR writer_xid IS NOT DISTINCT FROM pg_current_xact_id_if_assigned()::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O20_NO_SEND_UNCOMMITTED';
    END IF;
    records:=document->'fields'->21->'value'->'records';
    IF jsonb_array_length(records) IS DISTINCT FROM 6 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    before_arc:=jsonb_populate_record(NULL::dayu_platform.agent_run_correlations,dayu_platform._staged_o20_capture_fields_v1(records->1->'fields'));
    captured_job:=jsonb_populate_record(NULL::dayu_platform.job_runs,dayu_platform._staged_o20_capture_fields_v1(records->2->'fields'));
    attempt:=jsonb_populate_record(NULL::dayu_platform.job_attempts,dayu_platform._staged_o20_capture_fields_v1(records->3->'fields'));
    lease:=jsonb_populate_record(NULL::dayu_platform.job_leases,dayu_platform._staged_o20_capture_fields_v1(records->4->'fields'));
    after_arc:=jsonb_populate_record(NULL::dayu_platform.agent_run_correlations,dayu_platform._staged_o20_capture_fields_v1(records->5->'fields'));
    expected_arc:=before_arc;
    expected_arc.send_authority_state:='NO_SEND_CLOSED_UNISSUED';
    expected_arc.version:=before_arc.version+1;
    expected_arc.updated_at:=event.occurred_at;
    IF after_arc IS DISTINCT FROM expected_arc OR before_arc.send_authority_state IS DISTINCT FROM 'UNISSUED'
        OR (before_arc.version>=0 AND before_arc.updated_at<=event.occurred_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT arc FROM dayu_platform.agent_run_correlations c
    WHERE (c.tenant_id,c.id)=(p_inv.tenant_id,p_inv.correlation_id);
    IF ((to_jsonb(arc)-ARRAY['state','observed_at','last_observation_sha256','version','updated_at'])
            =(to_jsonb(after_arc)-ARRAY['state','observed_at','last_observation_sha256','version','updated_at'])
        AND arc.version>=after_arc.version AND arc.updated_at>=after_arc.updated_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT j.* INTO STRICT job FROM dayu_platform.job_runs j WHERE (j.tenant_id,j.id)=(p_inv.tenant_id,p_inv.job_run_id);
    IF ROW(job.id,job.tenant_id,job.definition_id,job.idempotency_key,job.request_fingerprint,
           job.payload_bytes,job.payload_sha256,job.deadline_at,job.created_at)
      IS DISTINCT FROM ROW(captured_job.id,captured_job.tenant_id,captured_job.definition_id,captured_job.idempotency_key,
           captured_job.request_fingerprint,captured_job.payload_bytes,captured_job.payload_sha256,
           captured_job.deadline_at,captured_job.created_at)
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.job_attempts a
         WHERE (a.tenant_id,a.job_run_id,a.id,a.fence,a.lease_token_sha256,a.claimed_at)
            =(attempt.tenant_id,attempt.job_run_id,attempt.id,attempt.fence,attempt.lease_token_sha256,attempt.claimed_at))
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.job_leases l
         WHERE (l.tenant_id,l.job_run_id,l.id,l.attempt_id,l.fence,l.token_sha256,l.acquired_at)
            =(lease.tenant_id,lease.job_run_id,lease.id,lease.attempt_id,lease.fence,lease.token_sha256,lease.acquired_at)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    captured_job.original_available_at:=job.original_available_at;
    captured_job.request_payload_schema_name:=job.request_payload_schema_name;
    captured_job.request_payload_schema_version:=job.request_payload_schema_version;
    cause:=dayu_platform._staged_o20_no_send_cause_v1(p_inv,before_arc,captured_job,attempt,lease,event.occurred_at);
    IF cause IS NULL OR event.event_bytes IS DISTINCT FROM dayu_platform._staged_o20_no_send_bytes_v1(
        p_inv,before_arc,after_arc,captured_job,attempt,lease,event.occurred_at,cause,writer_xid) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN event;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.close_staged_no_send_authority_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character
) RETURNS dayu_platform.agent_research_invocation_events
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    route dayu_platform.agent_research_invocations%ROWTYPE;
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    expected_invocation dayu_platform.agent_research_invocations%ROWTYPE;
    job dayu_platform.job_runs%ROWTYPE;
    attempt dayu_platform.job_attempts%ROWTYPE;
    lease dayu_platform.job_leases%ROWTYPE;
    arc dayu_platform.agent_run_correlations%ROWTYPE;
    expected_arc dayu_platform.agent_run_correlations%ROWTYPE;
    closed_arc dayu_platform.agent_run_correlations%ROWTYPE;
    account dayu_platform.model_budget_accounts%ROWTYPE;
    reservation dayu_platform.model_budget_reservations%ROWTYPE;
    event dayu_platform.agent_research_invocation_events%ROWTYPE;
    persisted dayu_platform.agent_research_invocation_events%ROWTYPE;
    stamp timestamptz;
    cause text;
    invalid constant text:='STAGED_O20_NO_SEND_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._assert_staged_o20_no_send_guards_v1();
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O20_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version=1 AND p_intent_sha::text COLLATE "C"~'^[0-9a-f]{64}$')
        IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT i.* INTO STRICT route FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);

    SELECT j.* INTO STRICT job FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant,route.job_run_id) FOR UPDATE;
    SELECT a.* INTO STRICT attempt FROM dayu_platform.job_attempts a
    WHERE (a.tenant_id,a.job_run_id,a.id,a.fence,a.lease_token_sha256)
        =(p_tenant,job.id,route.original_invocation_attempt_id,route.original_invocation_attempt_fence,
          route.original_invocation_attempt_token_sha256) FOR UPDATE;
    SELECT l.* INTO STRICT lease FROM dayu_platform.job_leases l
    WHERE (l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256)
        =(p_tenant,job.id,attempt.id,attempt.fence,attempt.lease_token_sha256) FOR UPDATE;
    SELECT c.* INTO STRICT arc FROM dayu_platform.agent_run_correlations c
    WHERE (c.tenant_id,c.id,c.job_run_id)=(p_tenant,route.correlation_id,job.id) FOR UPDATE;
    SELECT a.* INTO STRICT account FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,a.budget_policy_sha256)
        =(p_tenant,route.budget_account_id,route.budget_account_version,route.period_start,route.period_end,
          route.currency,route.budget_policy_sha256) FOR SHARE;
    SELECT r.* INTO STRICT reservation FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.reservation_id,r.reservation_fingerprint,r.budget_account_id,r.budget_account_version,
           r.period_start,r.period_end,r.currency,r.budget_policy_sha256,r.budget_subject_id,r.budget_subject_version,r.budget_subject_sha256)
        =(p_tenant,route.reservation_id,route.reservation_fingerprint,account.budget_account_id,account.budget_account_version,
          account.period_start,account.period_end,account.currency,account.budget_policy_sha256,
          route.budget_subject_id,route.budget_subject_version,route.budget_subject_sha256) FOR SHARE;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha) FOR UPDATE;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF (to_jsonb(route)-ARRAY['state','row_version']) IS DISTINCT FROM (to_jsonb(invocation)-ARRAY['state','row_version']) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF invocation.state='NO_SEND_CLOSED_UNISSUED' THEN
        RETURN dayu_platform._read_staged_o20_no_send_v1(invocation);
    END IF;
    IF ((invocation.state,invocation.row_version,arc.send_authority_state)
        =('BOUND_HOLD_COMMITTED',0,'UNISSUED') AND arc.version BETWEEN 0 AND 2147483646
        AND reservation.state='HOLD_COMMITTED' AND reservation.row_version=0
        AND reservation.charged_minor=0 AND reservation.released_minor=0 AND reservation.settled_at IS NULL
        AND reservation.max_hold_minor>0 AND account.open_hold_minor>=reservation.max_hold_minor) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.agent_research_invocation_events e
          WHERE (e.tenant_id,e.invocation_id,e.invocation_version)=(p_tenant,p_invocation,p_invocation_version)
            AND (e.event_ordinal,e.event_kind)<>(0,'BOUND'))
       OR EXISTS (SELECT 1 FROM dayu_platform.model_provider_request_receipts r
          WHERE (r.tenant_id,r.invocation_id,r.invocation_version)=(p_tenant,p_invocation,p_invocation_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- A pre-result close also accepts a compatible previously committed host NO_SEND.
    -- C1 and provider bills describe a different path. Do not change either authority marker if they exist.
    IF EXISTS (
        SELECT 1 FROM dayu_platform.agent_run_outcome_commits o
        WHERE o.tenant_id=p_tenant
            AND (o.sink_key_sha256=invocation.sink_key_sha256
                 OR (o.job_run_id,o.correlation_id)=(invocation.job_run_id,invocation.correlation_id))
            AND ROW(o.sink_key_sha256,o.job_run_id,o.correlation_id,o.reserved_host_run_id,
                    o.original_invocation_attempt_id,o.original_invocation_attempt_fence,
                    o.original_invocation_attempt_token_sha256,o.host_outcome)
                IS DISTINCT FROM ROW(invocation.sink_key_sha256,invocation.job_run_id,invocation.correlation_id,
                    invocation.reserved_host_run_id,invocation.original_invocation_attempt_id,
                    invocation.original_invocation_attempt_fence,invocation.original_invocation_attempt_token_sha256,
                    'NO_SEND_PROVEN')
       ) OR EXISTS (
        SELECT 1 FROM dayu_platform.agent_research_invocation_results r
        WHERE (r.tenant_id,r.invocation_id,r.invocation_version)=(p_tenant,p_invocation,p_invocation_version)
          AND NOT EXISTS (
              SELECT 1 FROM dayu_platform.agent_run_outcome_commits o
              WHERE (o.tenant_id,o.sink_key_sha256,o.job_run_id,o.correlation_id,o.reserved_host_run_id,
                     o.original_invocation_attempt_id,o.original_invocation_attempt_fence,o.original_invocation_attempt_token_sha256)
                  =(p_tenant,invocation.sink_key_sha256,invocation.job_run_id,invocation.correlation_id,
                    invocation.reserved_host_run_id,invocation.original_invocation_attempt_id,
                    invocation.original_invocation_attempt_fence,invocation.original_invocation_attempt_token_sha256)
                AND (r.intent_sha256,r.sink_key_sha256,r.original_invocation_attempt_id,r.completing_attempt_id,
                     r.generic_envelope_sha256,r.generic_result_document_sha256,r.result_bytes,r.committed_at,r.host_outcome)
                   =(p_intent_sha,o.sink_key_sha256,o.original_invocation_attempt_id,o.completing_attempt_id,
                     o.envelope_sha256,o.result_document_sha256,o.result_document_bytes,o.committed_at,'NO_SEND_PROVEN')
                AND o.host_outcome='NO_SEND_PROVEN'
          )
       ) OR EXISTS (
        SELECT 1 FROM dayu_platform.provider_bill_matches b
        WHERE (b.tenant_id,b.invocation_id,b.invocation_version)=(p_tenant,p_invocation,p_invocation_version)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    stamp:=clock_timestamp();
    cause:=dayu_platform._staged_o20_no_send_cause_v1(invocation,arc,job,attempt,lease,stamp);
    IF cause IS NULL OR (arc.updated_at<=stamp) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O20_NO_SEND_NOT_EVIDENCED';
    END IF;
    expected_arc:=arc;
    expected_arc.send_authority_state:='NO_SEND_CLOSED_UNISSUED';
    expected_arc.version:=arc.version+1;
    expected_arc.updated_at:=stamp;
    UPDATE dayu_platform.agent_run_correlations c SET send_authority_state=expected_arc.send_authority_state,
        version=expected_arc.version,updated_at=expected_arc.updated_at
    WHERE (c.tenant_id,c.id,c.version,c.send_authority_state)=(p_tenant,arc.id,arc.version,'UNISSUED')
    RETURNING c.* INTO STRICT closed_arc;
    expected_invocation:=invocation;
    expected_invocation.state:='NO_SEND_CLOSED_UNISSUED';
    expected_invocation.row_version:=1;
    UPDATE dayu_platform.agent_research_invocations i SET state=expected_invocation.state,row_version=expected_invocation.row_version
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.state,i.row_version)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha,'BOUND_HOLD_COMMITTED',0)
    RETURNING i.* INTO STRICT invocation;
    IF closed_arc IS DISTINCT FROM expected_arc OR invocation IS DISTINCT FROM expected_invocation THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    event:=ROW(p_tenant,p_invocation,p_invocation_version,p_intent_sha,1,'NO_SEND',NULL,NULL,stamp);
    event.event_bytes:=dayu_platform._staged_o20_no_send_bytes_v1(
        invocation,arc,closed_arc,job,attempt,lease,stamp,cause,pg_current_xact_id()::text);
    event.event_sha256:=encode(sha256(event.event_bytes),'hex');
    INSERT INTO dayu_platform.agent_research_invocation_events
        (tenant_id,invocation_id,invocation_version,intent_sha256,event_ordinal,event_kind,event_bytes,event_sha256,occurred_at)
    VALUES (event.tenant_id,event.invocation_id,event.invocation_version,event.intent_sha256,event.event_ordinal,
            event.event_kind,event.event_bytes,event.event_sha256,event.occurred_at)
    RETURNING * INTO STRICT persisted;
    IF persisted IS DISTINCT FROM event THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN persisted;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o20_no_send_guards_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o20_wire_fields_v1(jsonb,text[]) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o20_capture_fields_v1(jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o20_no_send_bytes_v1(dayu_platform.agent_research_invocations,
    dayu_platform.agent_run_correlations,dayu_platform.agent_run_correlations,dayu_platform.job_runs,
    dayu_platform.job_attempts,dayu_platform.job_leases,timestamptz,text,text) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o20_no_send_cause_v1(dayu_platform.agent_research_invocations,
    dayu_platform.agent_run_correlations,dayu_platform.job_runs,dayu_platform.job_attempts,dayu_platform.job_leases,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o20_no_send_v1(dayu_platform.agent_research_invocations)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.close_staged_no_send_authority_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o20_no_send_guards_v1(),
    dayu_platform._staged_o20_wire_fields_v1(jsonb,text[]),dayu_platform._staged_o20_capture_fields_v1(jsonb),
    dayu_platform._staged_o20_no_send_bytes_v1(dayu_platform.agent_research_invocations,
      dayu_platform.agent_run_correlations,dayu_platform.agent_run_correlations,dayu_platform.job_runs,
      dayu_platform.job_attempts,dayu_platform.job_leases,timestamptz,text,text),
    dayu_platform._staged_o20_no_send_cause_v1(dayu_platform.agent_research_invocations,
      dayu_platform.agent_run_correlations,dayu_platform.job_runs,dayu_platform.job_attempts,dayu_platform.job_leases,timestamptz),
    dayu_platform._read_staged_o20_no_send_v1(dayu_platform.agent_research_invocations),
    dayu_platform.close_staged_no_send_authority_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.close_staged_no_send_authority_v1(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

GRANT SELECT ON dayu_platform.job_runs,dayu_platform.job_attempts,dayu_platform.job_leases,dayu_platform.job_definitions,
    dayu_platform.agent_research_invocations,dayu_platform.agent_research_invocation_events
    TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,invocation_id,invocation_version)
    ON dayu_platform.model_provider_request_receipts,dayu_platform.provider_bill_matches TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,
    original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,envelope_sha256,
    result_document_sha256,result_document_bytes,committed_at,host_outcome)
    ON dayu_platform.agent_run_outcome_commits TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,invocation_id,invocation_version,intent_sha256,sink_key_sha256,original_invocation_attempt_id,
    completing_attempt_id,generic_envelope_sha256,generic_result_document_sha256,result_bytes,committed_at,host_outcome)
    ON dayu_platform.agent_research_invocation_results TO dayu_platform_function_owner;
GRANT UPDATE (send_authority_state,version,updated_at) ON dayu_platform.agent_run_correlations
    TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version) ON dayu_platform.agent_research_invocations TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,invocation_id,invocation_version,intent_sha256,event_ordinal,event_kind,event_bytes,event_sha256,occurred_at)
    ON dayu_platform.agent_research_invocation_events TO dayu_platform_function_owner;
