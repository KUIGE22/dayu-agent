-- 分事务结算已由 O20 关闭的未发送调用。费用源为持久的 Q30，而非账单缺失。
CREATE FUNCTION dayu_platform._staged_o32_no_send_effect_v1(
    resolution dayu_platform.model_invocation_cost_resolutions
) RETURNS dayu_platform.model_budget_effects
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT jsonb_populate_record(NULL::dayu_platform.model_budget_effects,
        (to_jsonb(resolution)-ARRAY['cost_resolution_id','cost_resolution_version','cost_resolution_sha256'])
        ||jsonb_build_object('effect_ordinal',1,'effect_kind','NO_SEND_RELEASED','amount_minor',0,
            'effect_fingerprint',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O32_NO_SEND_EFFECT_V1',
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                    resolution.tenant_id,resolution.budget_account_id,resolution.budget_account_version,
                    resolution.reservation_id,resolution.reservation_fingerprint,resolution.budget_subject_id,
                    resolution.budget_subject_version,resolution.budget_subject_sha256,resolution.cost_resolution_id,
                    resolution.cost_resolution_version,resolution.cost_resolution_sha256),1))))
$body$;

CREATE FUNCTION dayu_platform.settle_staged_invocation_cost_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character
) RETURNS dayu_platform.model_invocation_cost_resolutions
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    observed dayu_platform.agent_research_invocations%ROWTYPE;
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    account dayu_platform.model_budget_accounts%ROWTYPE;
    reservation dayu_platform.model_budget_reservations%ROWTYPE;
    close_event dayu_platform.agent_research_invocation_events%ROWTYPE;
    head dayu_platform.cost_resolution_knowledge_heads%ROWTYPE;
    parent dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    next_commit dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    existing dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    target dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    effect dayu_platform.model_budget_effects%ROWTYPE;
    committed_effect dayu_platform.model_budget_effects%ROWTYPE;
    cost_id uuid;
    writer_xid text;
    stamp timestamptz;
    transition_domain constant text:='DAYU_C9_INVOCATION_TRANSITION_EVENT_V1';
    invalid constant text:='STAGED_COST_NO_SEND_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O32_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version=1
        AND p_intent_sha::text COLLATE "C" ~ '^[0-9a-f]{64}$' AND pg_my_temp_schema()=0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('_assert_staged_o20_no_send_guards_v1()',
             '0a61c0f388d4b16e61b1626394accd1bc884a8a7b6014c5cec59960d3782d51e','void','s','plpgsql',false,false),
            ('_read_staged_o20_no_send_v1(dayu_platform.agent_research_invocations)',
             'd86d60338403202820980b9d033d8fa95f3a74a3fb471b3762fdbf88b0d47c9c',
             'dayu_platform.agent_research_invocation_events','s','plpgsql',true,false),
            ('_staged_o20_wire_fields_v1(jsonb,text[])',
             '706a3df4507531850313cba4cb7fa70864470668c0fd2e0137416b5aff9d0e40','text','i','sql',true,false),
            ('_staged_o20_capture_fields_v1(jsonb)',
             '978ad9d55a97160803cfeca42d37debeb0b6e21f72da5ec430886916f22570ea','jsonb','i','sql',true,false),
            ('_staged_o20_no_send_bytes_v1(dayu_platform.agent_research_invocations,'
                ||'dayu_platform.agent_run_correlations,dayu_platform.agent_run_correlations,dayu_platform.job_runs,'
                ||'dayu_platform.job_attempts,dayu_platform.job_leases,timestamptz,text,text)',
             'fd29a6261fe727fcd70f7e522d5af2cab23c2268090d8ebf37c164d153c28aa1','bytea','i','sql',true,false),
            ('_staged_o20_no_send_cause_v1(dayu_platform.agent_research_invocations,'
                ||'dayu_platform.agent_run_correlations,dayu_platform.job_runs,dayu_platform.job_attempts,'
                ||'dayu_platform.job_leases,timestamptz)',
             '1756152b85153a4d8e48f233175ae58beb2812490bee8efc94568abd11c695b4','text','s','plpgsql',true,false),
            ('close_staged_no_send_authority_v1(uuid,uuid,bigint,character)',
             '9ed6c67a10e732f3c644c06cefb43a395fc1a2b702a714390e3b92b63018b153',
             'dayu_platform.agent_research_invocation_events','v','plpgsql',true,true),
            ('_assert_staged_o32_cost_guards_v1()',
             'afb92bffee7d9587d1a2eeeeb90f268c82aa2b9ac530681678f77f537cf7b062','void','s','plpgsql',false,false),
            ('_check_staged_o32_cost_readback_v1(dayu_platform.model_invocation_cost_resolutions,'
                ||'dayu_platform.cost_resolution_knowledge_heads)',
             'a4e0da62e090545ead05750a1032692ba498a6ba97d4ddac471cbbe6e8d16b4f','void','s','plpgsql',true,false)
        ) AS expected(signature,body_sha,result_type,volatility,language,uses_utc,system_api)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||expected.signature)
        WHERE (p.proowner='dayu_platform_function_owner'::regrole::oid AND p.prokind='f'
               AND p.provolatile::text=expected.volatility AND p.proparallel='u'
               AND p.prosecdef=expected.system_api AND NOT (p.proisstrict OR p.proleakproof OR p.proretset)
               AND p.prolang=(SELECT oid FROM pg_language WHERE lanname=expected.language)
               AND p.prorettype=to_regtype(expected.result_type)
               AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                   ||CASE WHEN expected.uses_utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
               AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                   WHERE a.grantee<>p.proowner AND NOT (expected.system_api
                       AND a.grantee='dayu_platform_system_executor'::regrole::oid
                       AND a.privilege_type='EXECUTE' AND NOT a.is_grantable))
               AND (NOT expected.system_api OR has_function_privilege(
                   'dayu_platform_system_executor',p.oid,'EXECUTE'))) IS NOT TRUE
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O32_NO_SEND_GUARDS_UNAVAILABLE'; END IF;
    PERFORM dayu_platform._assert_staged_o32_cost_guards_v1();
    SELECT i.* INTO STRICT observed FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    -- O01 提交持 Job 写锁。先锁定同一 Job，使相斥结果无法在费用事务等待知识头时落库。
    PERFORM 1 FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant,observed.job_run_id) FOR SHARE OF j;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    -- 预算锁仍按账户、预约、调用排序。O20 的不可变证明只读，不反向加锁。
    SELECT a.* INTO STRICT account FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,
           a.budget_policy_sha256,a.provider_billing_account_id,a.provider_account_version,a.provider_account_digest,a.route_digest)
        =(observed.tenant_id,observed.budget_account_id,observed.budget_account_version,observed.period_start,
          observed.period_end,observed.currency,observed.budget_policy_sha256,observed.provider_billing_account_id,
          observed.provider_account_version,observed.provider_account_digest,observed.route_digest)
    FOR UPDATE OF a;
    SELECT r.* INTO STRICT reservation FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.budget_account_id,r.budget_account_version,r.period_start,r.period_end,r.currency,
           r.budget_policy_sha256,r.reservation_id,r.reservation_fingerprint,r.budget_subject_id,
           r.budget_subject_version,r.budget_subject_sha256)
        =(observed.tenant_id,observed.budget_account_id,observed.budget_account_version,observed.period_start,
          observed.period_end,observed.currency,observed.budget_policy_sha256,observed.reservation_id,
          observed.reservation_fingerprint,observed.budget_subject_id,observed.budget_subject_version,observed.budget_subject_sha256)
    FOR UPDATE OF r;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha) FOR UPDATE OF i;
    IF invocation IS DISTINCT FROM observed THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY';
    END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    close_event:=dayu_platform._read_staged_o20_no_send_v1(invocation);
    writer_xid:=convert_from(substr(close_event.event_bytes,octet_length(convert_to(transition_domain,'UTF8'))+2),'UTF8')
        ::jsonb->>'writer_xid';
    IF (close_event.event_kind='NO_SEND' AND close_event.event_ordinal=1
        AND (close_event.tenant_id,close_event.invocation_id,close_event.invocation_version,close_event.intent_sha256)
            =(p_tenant,p_invocation,p_invocation_version,p_intent_sha)
        AND isfinite(close_event.occurred_at) AND close_event.occurred_at>=invocation.created_at
        AND writer_xid COLLATE "C" ~ '^[1-9][0-9]{0,19}$'
        AND writer_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()::text) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.agent_run_outcome_commits o
          WHERE (o.tenant_id,o.sink_key_sha256)=(p_tenant,invocation.sink_key_sha256)
            AND o.host_outcome IS DISTINCT FROM 'NO_SEND_PROVEN')
       OR EXISTS (SELECT 1 FROM dayu_platform.agent_research_invocation_results r
          WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
              =(p_tenant,p_invocation,p_invocation_version,p_intent_sha)
            AND r.host_outcome IS DISTINCT FROM 'NO_SEND_PROVEN')
       OR EXISTS (SELECT 1 FROM dayu_platform.model_provider_request_receipts r
          WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
              =(p_tenant,p_invocation,p_invocation_version,p_intent_sha))
       OR EXISTS (SELECT 1 FROM dayu_platform.provider_bill_matches b
          WHERE (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256)
              =(p_tenant,p_invocation,p_invocation_version,p_intent_sha)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO existing FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.invocation_id,c.invocation_version,c.intent_sha256)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha)
    ORDER BY c.cost_resolution_version DESC LIMIT 1 FOR KEY SHARE OF c;
    IF existing.cost_resolution_id IS NULL THEN
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256)
        FOR UPDATE OF h;
    ELSE
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256);
    END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    cost_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'EFFECTIVE_PROVIDER_COST',invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,
        invocation.experiment_config_sha256,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256),1));
    target:=jsonb_populate_record(NULL::dayu_platform.model_invocation_cost_resolutions,to_jsonb(invocation)
        ||jsonb_build_object('cost_resolution_id',cost_id,'cost_resolution_version',1,
            'billing_status','MATCHED','effective_cost_basis','NO_SEND','source_kind','RESERVATION_TERMINAL',
            'terminal_reservation_charged_minor',0,'effective_charge_minor',0,'adjustment_minor',0));
    target.resolution_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_O32_NO_SEND_V1',p_tenant,p_invocation,p_invocation_version,p_intent_sha,
        close_event.event_ordinal,close_event.event_sha256,close_event.occurred_at,
        reservation.reservation_id,reservation.reservation_fingerprint,reservation.max_hold_minor),1);

    IF existing.cost_resolution_id IS NOT NULL THEN
        target.created_at:=existing.created_at;
        target.cost_knowledge_commit_ordinal:=existing.cost_knowledge_commit_ordinal;
        target.cost_knowledge_manifest_root_sha256:=existing.cost_knowledge_manifest_root_sha256;
        target.cost_knowledge_commit_sha256:=existing.cost_knowledge_commit_sha256;
        target.cost_resolution_sha256:=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(target)),'hex');
        PERFORM dayu_platform._check_staged_o32_cost_readback_v1(existing,head);
        effect:=dayu_platform._staged_o32_no_send_effect_v1(existing);
        SELECT e.* INTO STRICT committed_effect FROM dayu_platform.model_budget_effects e
        WHERE (e.tenant_id,e.reservation_id,e.reservation_fingerprint,e.effect_kind)
            =(reservation.tenant_id,reservation.reservation_id,reservation.reservation_fingerprint,'NO_SEND_RELEASED');
        IF existing IS DISTINCT FROM target OR committed_effect IS DISTINCT FROM effect
           OR existing.created_at<close_event.occurred_at
           OR NOT EXISTS (SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits k
              WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
                     k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256,
                     k.created_at)
                  =(existing.tenant_id,existing.experiment_id,existing.experiment_version,existing.experiment_config_sha256,
                    existing.cost_knowledge_commit_ordinal,existing.cost_knowledge_manifest_root_sha256,
                    existing.cost_knowledge_commit_sha256,existing.created_at))
           OR (reservation.state,reservation.row_version,reservation.charged_minor,reservation.released_minor,reservation.settled_at)
             IS DISTINCT FROM ('NO_SEND_RELEASED',1::bigint,0::numeric,reservation.max_hold_minor,existing.created_at)
           OR EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects e
              WHERE (e.tenant_id,e.reservation_id,e.reservation_fingerprint)
                  =(reservation.tenant_id,reservation.reservation_id,reservation.reservation_fingerprint)
                AND e.effect_kind='ACTUAL_SIGNED_ADJUSTMENT') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN existing;
    END IF;

    SELECT k.* INTO STRICT parent FROM dayu_platform.cost_resolution_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,
          head.head_cost_knowledge_commit_ordinal,head.head_cost_knowledge_manifest_root_sha256,head.head_cost_knowledge_commit_sha256);
    stamp:=clock_timestamp();
    IF (isfinite(stamp) AND close_event.occurred_at<=stamp
        AND head.row_version=head.head_cost_knowledge_commit_ordinal AND head.row_version<9223372036854775807
        AND account.state='ACTIVE' AND account.row_version<9223372036854775807
        AND account.open_hold_minor>=reservation.max_hold_minor
        AND account.effective_committed_minor=account.terminal_charged_minor+account.applied_adjustment_minor
        AND account.effective_committed_minor+account.open_hold_minor<=account.limit_minor
        AND reservation.state='HOLD_COMMITTED' AND reservation.row_version=0 AND reservation.settled_at IS NULL
        AND reservation.max_hold_minor>0 AND reservation.charged_minor=0 AND reservation.released_minor=0) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.agent_research_invocation_results r
          WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
              =(p_tenant,p_invocation,p_invocation_version,p_intent_sha)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    target.created_at:=stamp;
    target.cost_knowledge_commit_ordinal:=parent.cost_knowledge_commit_ordinal+1;
    target.cost_resolution_sha256:=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(target)),'hex');
    target.cost_knowledge_manifest_root_sha256:=encode(sha256(dayu_platform.knowledge_cost_manifest_preimage_v1(head,parent,target)),'hex');
    target.cost_knowledge_commit_sha256:=encode(sha256(dayu_platform.knowledge_cost_commit_preimage_v1(head,parent,target)),'hex');
    next_commit:=jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_commits,to_jsonb(target)
        ||jsonb_build_object('invocation_intent_sha256',target.intent_sha256,
            'prior_cost_knowledge_commit_ordinal',parent.cost_knowledge_commit_ordinal,
            'prior_cost_knowledge_manifest_root_sha256',parent.cost_knowledge_manifest_root_sha256,
            'prior_cost_knowledge_commit_sha256',parent.cost_knowledge_commit_sha256));
    effect:=dayu_platform._staged_o32_no_send_effect_v1(target);
    UPDATE dayu_platform.model_budget_reservations r
    SET state='NO_SEND_RELEASED',charged_minor=0,released_minor=reservation.max_hold_minor,row_version=1,settled_at=stamp
    WHERE (r.tenant_id,r.reservation_id)=(reservation.tenant_id,reservation.reservation_id) AND r IS NOT DISTINCT FROM reservation;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    INSERT INTO dayu_platform.model_budget_effects SELECT (effect).*;
    UPDATE dayu_platform.model_budget_accounts a
    SET open_hold_minor=a.open_hold_minor-reservation.max_hold_minor,row_version=a.row_version+1
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version)
        =(account.tenant_id,account.budget_account_id,account.budget_account_version) AND a IS NOT DISTINCT FROM account;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    INSERT INTO dayu_platform.cost_resolution_knowledge_commits SELECT (next_commit).*;
    INSERT INTO dayu_platform.model_invocation_cost_resolutions SELECT (target).*;
    UPDATE dayu_platform.cost_resolution_knowledge_heads h
    SET head_cost_knowledge_commit_ordinal=target.cost_knowledge_commit_ordinal,
        head_cost_knowledge_manifest_root_sha256=target.cost_knowledge_manifest_root_sha256,
        head_cost_knowledge_commit_sha256=target.cost_knowledge_commit_sha256,row_version=h.row_version+1,updated_at=stamp
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256) AND h IS NOT DISTINCT FROM head;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    RETURN target;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN deadlock_detected OR unique_violation OR serialization_failure THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._staged_o32_no_send_effect_v1(dayu_platform.model_invocation_cost_resolutions)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.settle_staged_invocation_cost_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o32_no_send_effect_v1(dayu_platform.model_invocation_cost_resolutions),
    dayu_platform.settle_staged_invocation_cost_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.settle_staged_invocation_cost_v1(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;
