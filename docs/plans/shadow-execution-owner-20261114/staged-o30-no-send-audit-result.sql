-- 合成候选。仅在准确的 O20 关闭、O01 回调和 O32 结算后投影原生 Q31 审计行。
-- NOT_SENT 使用以下独立的规范摘要域。它是已认证关闭的零计数投影，没有 Host 使用回执。
CREATE FUNCTION dayu_platform._staged_o30_no_send_usage_v1(
    invocation dayu_platform.agent_research_invocations,
    close_event dayu_platform.agent_research_invocation_events,
    outcome dayu_platform.agent_run_outcome_commits
) RETURNS bytea
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-no-send-usage-observation','schema_version',1,'usage_kind','NOT_SENT',
        'tenant_id',invocation.tenant_id,'invocation_id',invocation.invocation_id,
        'invocation_version',invocation.invocation_version,'intent_sha256',invocation.intent_sha256,
        'binding_fingerprint',invocation.binding_fingerprint,'event_ordinal',close_event.event_ordinal,
        'event_sha256',close_event.event_sha256,'sink_key_sha256',outcome.sink_key_sha256,
        'generic_envelope_sha256',outcome.envelope_sha256,'generic_result_document_sha256',outcome.result_document_sha256,
        'request_count',0,'usage_report_count',0,'uncached_input_tokens',0,'cached_read_input_tokens',0,
        'cache_creation_input_tokens',0,'ordinary_output_tokens',0,'reasoning_tokens',0,
        'input_tokens',0,'output_tokens',0,'total_tokens',0),1)
$body$;

CREATE FUNCTION dayu_platform._staged_o30_no_send_result_preimage_v1(
    result dayu_platform.agent_research_invocation_results,
    cost dayu_platform.model_invocation_cost_resolutions
) RETURNS bytea
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT convert_to('DAYU_STAGED_Q31_NO_SEND_RESULT_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            result.tenant_id,result.invocation_id,result.invocation_version,result.intent_sha256,result.sink_key_sha256,
            result.generic_envelope_sha256,result.generic_result_document_sha256,result.original_invocation_attempt_id,
            result.completing_attempt_id,result.result_id,result.result_version,result.host_outcome,
            replace(encode(result.result_bytes,'base64'),chr(10),''),
            result.usage_observation_sha256,result.consumption_disposition,
            dayu_platform.knowledge_timestamp_json_v1(result.committed_at)::json,
            cost.cost_resolution_id,cost.cost_resolution_version,cost.cost_resolution_sha256),1)
$body$;

CREATE FUNCTION dayu_platform._assert_staged_o30_no_send_sources_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    protected_result constant regclass:='dayu_platform.agent_research_invocation_results'::regclass;
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role')<>'origin'
       OR NOT EXISTS (
           SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
           WHERE t.tgrelid=protected_result AND t.tgname='tr_q031_storage_v1' AND t.tgtype=27 AND t.tgenabled='A'
             AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
             AND t.tgparentid=0 AND t.tgconstraint=0 AND t.tgnargs=0 AND t.tgqual IS NULL
             AND t.tgattr::text='' AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
             AND p.oid=to_regprocedure('dayu_platform.guard_q031_storage_v1()')
             AND p.proowner=current_user::regrole::oid AND p.prorettype='trigger'::regtype
             AND p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
             AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
             AND NOT (p.proisstrict OR p.proretset OR p.proleakproof)
             AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                 ='647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'
       )
       OR EXISTS (
           SELECT 1 FROM (VALUES ('dayu_platform_app'::regrole),('dayu_platform_audit'::regrole),
                                 ('dayu_platform_system_executor'::regrole)) actor(role)
           WHERE has_any_column_privilege(actor.role,protected_result,'INSERT,UPDATE')
              OR has_table_privilege(actor.role,protected_result,'DELETE,TRUNCATE')
       )
       OR EXISTS (
           SELECT 1 FROM (VALUES (protected_result),('dayu_platform.agent_run_outcome_commits'::regclass),
                                 ('dayu_platform.agent_research_invocations'::regclass),('dayu_platform.job_runs'::regclass))
                    rel(id) JOIN pg_class c ON c.oid=rel.id
           WHERE NOT (c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(rel.id))
       )
       OR EXISTS (
           SELECT 1 FROM (VALUES
             ('_verify_staged_late_no_send_o01_v1(dayu_platform.agent_research_invocations,dayu_platform.agent_run_outcome_commits)',
              '9b9c4785ccb42fe39beb74e468deb632c064157f0b4d85b971658c2cfbee4a39',
              'dayu_platform.agent_research_invocation_events','s','plpgsql',true),
             ('_assert_staged_o01_late_no_send_catalog_v1(boolean)',
              '5ba52ecbefcfa8a20af0dfb009781dfdd9520a7c82ebad483d245899b1eea3b7','void','s','plpgsql',false),
             ('_assert_staged_o32_cost_guards_v1()',
              'afb92bffee7d9587d1a2eeeeb90f268c82aa2b9ac530681678f77f537cf7b062','void','s','plpgsql',false),
             ('_check_staged_o32_cost_readback_v1(dayu_platform.model_invocation_cost_resolutions,dayu_platform.cost_resolution_knowledge_heads)',
              'a4e0da62e090545ead05750a1032692ba498a6ba97d4ddac471cbbe6e8d16b4f','void','s','plpgsql',true),
             ('_staged_o32_no_send_effect_v1(dayu_platform.model_invocation_cost_resolutions)',
              'f97778c72a8a3b36ceb33e149d6d0115eae848b2c8b1fb7411a383fa69c9090f',
              'dayu_platform.model_budget_effects','i','sql',true)
           ) expected(signature,body_sha,type_name,volatility,language,uses_utc)
           LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||expected.signature)
           WHERE (p.proowner=current_user::regrole::oid AND p.prorettype=to_regtype(expected.type_name)
                  AND p.prokind='f' AND p.provolatile::text=expected.volatility AND p.proparallel='u'
                  AND p.prolang=(SELECT oid FROM pg_language WHERE lanname=expected.language)
                  AND NOT (p.prosecdef OR p.proisstrict OR p.proretset OR p.proleakproof)
                  AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                     ||CASE WHEN expected.uses_utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
                  AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
                  AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                                  WHERE a.grantee<>p.proowner)) IS NOT TRUE
       ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O30_NO_SEND_RESULT_GUARDS_INVALID'; END IF;
    PERFORM dayu_platform._assert_staged_o01_late_no_send_catalog_v1(true);
    PERFORM dayu_platform._assert_staged_o32_cost_guards_v1();
END;
$body$;

CREATE FUNCTION dayu_platform._staged_no_send_invocation_result_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,p_write boolean
) RETURNS dayu_platform.agent_research_invocation_results
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    route dayu_platform.agent_research_invocations%ROWTYPE;
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    outcome dayu_platform.agent_run_outcome_commits%ROWTYPE;
    close_event dayu_platform.agent_research_invocation_events%ROWTYPE;
    cost dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    head dayu_platform.cost_resolution_knowledge_heads%ROWTYPE;
    reservation dayu_platform.model_budget_reservations%ROWTYPE;
    stored dayu_platform.agent_research_invocation_results%ROWTYPE;
    expected dayu_platform.agent_research_invocation_results%ROWTYPE;
    cost_id uuid;
    usage_bytes bytea;
    source_invalid constant text:='STAGED_O30_NO_SEND_RESULT_SOURCE_INVALID';
    cost_not_ready constant text:='STAGED_O30_NO_SEND_COST_NOT_READY';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O30_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version=1
        AND p_intent_sha::text COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=source_invalid;
    END IF;
    PERFORM dayu_platform._assert_staged_o30_no_send_sources_v1();

    SELECT i.* INTO STRICT route FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    -- O01 obtains the same Job lock first. Acquire no budget/knowledge write lock on this readback path.
    PERFORM j.id FROM dayu_platform.job_runs j WHERE (j.tenant_id,j.id)=(p_tenant,route.job_run_id) FOR SHARE OF j;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=source_invalid; END IF;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha) FOR UPDATE OF i;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF invocation IS DISTINCT FROM route OR invocation.state IS DISTINCT FROM 'NO_SEND_CLOSED_UNISSUED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=source_invalid;
    END IF;
    SELECT o.* INTO STRICT outcome FROM dayu_platform.agent_run_outcome_commits o
    WHERE (o.tenant_id,o.sink_key_sha256,o.job_run_id,o.correlation_id,o.reserved_host_run_id,
           o.original_invocation_attempt_id,o.original_invocation_attempt_fence,o.original_invocation_attempt_token_sha256)
        =(p_tenant,invocation.sink_key_sha256,invocation.job_run_id,invocation.correlation_id,invocation.reserved_host_run_id,
          invocation.original_invocation_attempt_id,invocation.original_invocation_attempt_fence,
          invocation.original_invocation_attempt_token_sha256);
    close_event:=dayu_platform._verify_staged_late_no_send_o01_v1(invocation,outcome);
    IF (close_event.tenant_id,close_event.invocation_id,close_event.invocation_version,
        close_event.intent_sha256,close_event.event_ordinal,close_event.event_kind,outcome.host_outcome)
       IS DISTINCT FROM (p_tenant,p_invocation,p_invocation_version,p_intent_sha,1::bigint,'NO_SEND','NO_SEND_PROVEN')
       OR convert_from(substr(close_event.event_bytes,
            octet_length(convert_to('DAYU_C9_INVOCATION_TRANSITION_EVENT_V1','UTF8'))+2),'UTF8')
              ::jsonb->'fields'->21->'value'->'records'->0->'fields'->0->>'value' IS DISTINCT FROM 'CANCEL_REQUESTED'
       OR (isfinite(outcome.committed_at) AND outcome.committed_at>=close_event.occurred_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=source_invalid;
    END IF;

    cost_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'EFFECTIVE_PROVIDER_COST',invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,
        invocation.experiment_config_sha256,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256),1));
    SELECT c.* INTO cost FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.invocation_id,
           c.invocation_version,c.intent_sha256,c.cost_resolution_id,c.cost_resolution_version)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha,cost_id,1);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=cost_not_ready; END IF;
    SELECT r.* INTO STRICT reservation FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.budget_account_id,r.budget_account_version,r.period_start,r.period_end,r.currency,
           r.budget_policy_sha256,r.reservation_id,r.reservation_fingerprint,r.budget_subject_id,r.budget_subject_version,r.budget_subject_sha256)
        =(p_tenant,invocation.budget_account_id,invocation.budget_account_version,invocation.period_start,invocation.period_end,
          invocation.currency,invocation.budget_policy_sha256,invocation.reservation_id,invocation.reservation_fingerprint,
          invocation.budget_subject_id,invocation.budget_subject_version,invocation.budget_subject_sha256);
    IF ROW(cost.effective_cost_basis,cost.billing_status,cost.source_kind,cost.terminal_reservation_charged_minor,
           cost.effective_charge_minor,cost.adjustment_minor)
          IS DISTINCT FROM ROW('NO_SEND','MATCHED','RESERVATION_TERMINAL',0::numeric,0::numeric,0::numeric)
       OR NOT (ROW(cost.estimate_id,cost.estimate_version,cost.estimate_sha256,cost.billing_source_id,cost.billing_source_version,
                   cost.billing_source_sha256,cost.billing_source_generation,cost.billing_source_status,cost.prior_cost_resolution_id,
                   cost.prior_cost_resolution_version,cost.prior_cost_resolution_sha256,cost.prior_effective_charge_minor) IS NULL)
       OR (cost.budget_account_id,cost.budget_account_version,cost.period_start,cost.period_end,cost.currency,
           cost.budget_policy_sha256,cost.reservation_id,cost.reservation_fingerprint,cost.budget_subject_id,
           cost.budget_subject_version,cost.budget_subject_sha256)
          IS DISTINCT FROM (reservation.budget_account_id,reservation.budget_account_version,reservation.period_start,
            reservation.period_end,reservation.currency,reservation.budget_policy_sha256,reservation.reservation_id,
            reservation.reservation_fingerprint,reservation.budget_subject_id,reservation.budget_subject_version,
            reservation.budget_subject_sha256)
       OR (isfinite(cost.created_at) AND cost.created_at>=close_event.occurred_at AND reservation.max_hold_minor>0) IS NOT TRUE
       OR (reservation.state,reservation.row_version,reservation.charged_minor,reservation.released_minor,reservation.settled_at)
          IS DISTINCT FROM ('NO_SEND_RELEASED',1::bigint,0::numeric,reservation.max_hold_minor,cost.created_at)
       OR cost.resolution_bytes IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            'DAYU_STAGED_O32_NO_SEND_V1',p_tenant,p_invocation,p_invocation_version,p_intent_sha,
            close_event.event_ordinal,close_event.event_sha256,close_event.occurred_at,
            reservation.reservation_id,reservation.reservation_fingerprint,reservation.max_hold_minor),1)
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects e
            WHERE (e.tenant_id,e.reservation_id,e.reservation_fingerprint,e.effect_ordinal)
                =(p_tenant,reservation.reservation_id,reservation.reservation_fingerprint,1)
              AND e IS NOT DISTINCT FROM dayu_platform._staged_o32_no_send_effect_v1(cost)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=cost_not_ready;
    END IF;
    SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256);
    PERFORM dayu_platform._check_staged_o32_cost_readback_v1(cost,head);

    usage_bytes:=dayu_platform._staged_o30_no_send_usage_v1(invocation,close_event,outcome);
    expected:=ROW(p_tenant,p_invocation,p_invocation_version,p_intent_sha,outcome.sink_key_sha256,
        outcome.envelope_sha256,outcome.result_document_sha256,outcome.original_invocation_attempt_id,
        outcome.completing_attempt_id,
        dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            'DAYU_STAGED_Q31_NO_SEND_RESULT_ID_V1',p_tenant,p_invocation,p_invocation_version,p_intent_sha),1)),
        1::bigint,'NO_SEND_PROVEN',outcome.result_document_bytes,
        encode(sha256(convert_to('DAYU_STAGED_Q31_NO_SEND_USAGE_V1','UTF8')||decode('00','hex')||usage_bytes),'hex'),
        'AUDIT_ONLY_CANCELLED',NULL,outcome.committed_at);
    expected.result_sha256:=encode(sha256(dayu_platform._staged_o30_no_send_result_preimage_v1(expected,cost)),'hex');
    SELECT r.* INTO stored FROM dayu_platform.agent_research_invocation_results r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    IF NOT FOUND THEN
        IF p_write IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_NO_SEND_RESULT_NOT_COMMITTED';
        END IF;
        INSERT INTO dayu_platform.agent_research_invocation_results SELECT (expected).* RETURNING * INTO STRICT stored;
    END IF;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=source_invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=source_invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.insert_staged_no_send_invocation_result_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character
) RETURNS dayu_platform.agent_research_invocation_results
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._staged_no_send_invocation_result_v1($1,$2,$3,$4,true)
$body$;

-- 下游取消证据沿同一锁顺序重验既有 Q31，缺少事务可见的 Q31 时拒绝。
CREATE FUNCTION dayu_platform.read_staged_no_send_invocation_result_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character
) RETURNS dayu_platform.agent_research_invocation_results
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._staged_no_send_invocation_result_v1($1,$2,$3,$4,false)
$body$;

ALTER FUNCTION dayu_platform._staged_o30_no_send_usage_v1(dayu_platform.agent_research_invocations,
    dayu_platform.agent_research_invocation_events,dayu_platform.agent_run_outcome_commits)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o30_no_send_result_preimage_v1(dayu_platform.agent_research_invocation_results,
    dayu_platform.model_invocation_cost_resolutions) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_staged_o30_no_send_sources_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_no_send_invocation_result_v1(uuid,uuid,bigint,character,boolean)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.insert_staged_no_send_invocation_result_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.read_staged_no_send_invocation_result_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o30_no_send_usage_v1(dayu_platform.agent_research_invocations,
        dayu_platform.agent_research_invocation_events,dayu_platform.agent_run_outcome_commits),
    dayu_platform._staged_o30_no_send_result_preimage_v1(dayu_platform.agent_research_invocation_results,
        dayu_platform.model_invocation_cost_resolutions),
    dayu_platform._assert_staged_o30_no_send_sources_v1(),
    dayu_platform._staged_no_send_invocation_result_v1(uuid,uuid,bigint,character,boolean),
    dayu_platform.insert_staged_no_send_invocation_result_v1(uuid,uuid,bigint,character),
    dayu_platform.read_staged_no_send_invocation_result_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.insert_staged_no_send_invocation_result_v1(uuid,uuid,bigint,character),
    dayu_platform.read_staged_no_send_invocation_result_v1(uuid,uuid,bigint,character)
TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.agent_research_invocation_results TO dayu_platform_function_owner;
