-- O32 后继入口依已提交 C1 选择结算分支。COMPLETE 在原账本守卫下原子写 Q33 和预算后像。
CREATE FUNCTION dayu_platform._staged_o32_complete_resolution_v1(
    invocation dayu_platform.agent_research_invocations,
    bill dayu_platform.provider_bill_matches,
    prior_cost dayu_platform.model_invocation_cost_resolutions,
    estimate dayu_platform.configured_cost_estimates,
    reservation dayu_platform.model_budget_reservations,
    cost_id uuid,stamp timestamptz,ordinal bigint
) RETURNS dayu_platform.model_invocation_cost_resolutions
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    result dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    priced constant boolean:=estimate.estimate_kind='POST_USAGE_ESTIMATE';
    has_initial_estimate constant boolean:=priced AND prior_cost.cost_resolution_id IS NULL;
    basis constant text:=CASE WHEN priced THEN 'ESTIMATE' ELSE 'MAX' END;
    charge constant numeric:=CASE WHEN priced THEN estimate.estimate_minor ELSE reservation.max_hold_minor END;
BEGIN
    result:=jsonb_populate_record(NULL::dayu_platform.model_invocation_cost_resolutions,to_jsonb(invocation)
        ||jsonb_build_object('cost_resolution_id',cost_id,'cost_resolution_version',bill.bill_match_generation,
            'billing_source_generation',bill.bill_match_generation,'billing_source_id',bill.match_id,
            'billing_source_version',bill.match_version,'billing_source_sha256',bill.match_sha256,
            'billing_source_status',bill.billing_status,'billing_status',bill.billing_status,
            'effective_cost_basis',basis,'source_kind',CASE WHEN prior_cost.cost_resolution_id IS NOT NULL THEN 'BILLING_SOURCE'
                WHEN priced THEN 'CONFIGURED_ESTIMATE' ELSE 'RESERVATION_TERMINAL' END,
            'estimate_id',CASE WHEN has_initial_estimate THEN estimate.estimate_id END,
            'estimate_version',CASE WHEN has_initial_estimate THEN estimate.estimate_version END,
            'estimate_sha256',CASE WHEN has_initial_estimate THEN estimate.estimate_sha256 END,
            'prior_cost_resolution_id',prior_cost.cost_resolution_id,'prior_cost_resolution_version',prior_cost.cost_resolution_version,
            'prior_cost_resolution_sha256',prior_cost.cost_resolution_sha256,'prior_effective_charge_minor',prior_cost.effective_charge_minor,
            'terminal_reservation_charged_minor',charge,'effective_charge_minor',charge,
            'adjustment_minor',0,'created_at',stamp,'cost_knowledge_commit_ordinal',ordinal));
    result.resolution_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.staged-o32-complete-cost-resolution','version',1,
        'billing_source_sha256',bill.match_sha256,'configured_estimate_sha256',estimate.estimate_sha256,
        'usage_observation_sha256',estimate.usage_observation_sha256,
        'effective_cost_basis',basis,'effective_charge_minor',charge::text,'adjustment_minor','0'),1);
    result.cost_resolution_sha256:=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(result)),'hex');
    RETURN result;
END;
$body$;

CREATE FUNCTION dayu_platform._staged_o32_complete_effect_v1(
    resolution dayu_platform.model_invocation_cost_resolutions
) RETURNS dayu_platform.model_budget_effects
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT CASE WHEN resolution.effective_cost_basis='MAX' THEN dayu_platform._staged_o32_max_effect_v1(resolution)
        ELSE jsonb_populate_record(NULL::dayu_platform.model_budget_effects,
            (to_jsonb(resolution)-ARRAY['cost_resolution_id','cost_resolution_version','cost_resolution_sha256'])
            ||jsonb_build_object('effect_ordinal',1,'effect_kind','ESTIMATE_CHARGED',
                'amount_minor',resolution.terminal_reservation_charged_minor,
                'effect_fingerprint',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O32_ESTIMATE_EFFECT_V1',
                    dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                        resolution.tenant_id,resolution.budget_account_id,resolution.budget_account_version,
                        resolution.reservation_id,resolution.reservation_fingerprint,resolution.budget_subject_id,
                        resolution.budget_subject_version,resolution.budget_subject_sha256,resolution.cost_resolution_id,
                        resolution.cost_resolution_version,resolution.cost_resolution_sha256),1)))) END
$body$;

CREATE FUNCTION dayu_platform._check_staged_o32_complete_retained_v1(
    expected dayu_platform.model_invocation_cost_resolutions,
    retained dayu_platform.model_invocation_cost_resolutions,
    head dayu_platform.cost_resolution_knowledge_heads
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    expected.cost_knowledge_manifest_root_sha256:=retained.cost_knowledge_manifest_root_sha256;
    expected.cost_knowledge_commit_sha256:=retained.cost_knowledge_commit_sha256;
    IF expected IS DISTINCT FROM retained OR NOT EXISTS (
        SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
               k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256,k.created_at)
            =(retained.tenant_id,retained.experiment_id,retained.experiment_version,retained.experiment_config_sha256,
              retained.cost_knowledge_commit_ordinal,retained.cost_knowledge_manifest_root_sha256,
              retained.cost_knowledge_commit_sha256,retained.created_at)
    ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_COMPLETE_COST_SOURCE_INVALID'; END IF;
    PERFORM dayu_platform._check_staged_o32_cost_readback_v1(retained,head);
END;
$body$;

CREATE FUNCTION dayu_platform.settle_staged_invocation_cost_v2(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,
    p_bill_generation bigint,p_bill_sha character
) RETURNS dayu_platform.model_invocation_cost_resolutions
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    observed dayu_platform.agent_research_invocations%ROWTYPE;
    invocation dayu_platform.agent_research_invocations%ROWTYPE;
    account dayu_platform.model_budget_accounts%ROWTYPE;
    reservation dayu_platform.model_budget_reservations%ROWTYPE;
    source record;
    usage_kind text;
    request dayu_platform.model_provider_request_receipts%ROWTYPE;
    pending dayu_platform.provider_bill_matches%ROWTYPE;
    conflict_bill dayu_platform.provider_bill_matches%ROWTYPE;
    bill dayu_platform.provider_bill_matches%ROWTYPE;
    no_bill dayu_platform.provider_bill_matches%ROWTYPE;
    estimate dayu_platform.configured_cost_estimates%ROWTYPE;
    retained_estimate dayu_platform.configured_cost_estimates%ROWTYPE;
    first_cost dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    prior_cost dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    latest dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    retained dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    target dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    head dayu_platform.cost_resolution_knowledge_heads%ROWTYPE;
    parent dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    next_commit dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    stored_commit dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    effect dayu_platform.model_budget_effects%ROWTYPE;
    cost_id uuid;
    stamp timestamptz;
    bill_status text:=CASE p_bill_generation WHEN 1 THEN 'PENDING' WHEN 2 THEN 'CONFLICT' END;
    invalid constant text:='STAGED_COMPLETE_COST_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O32_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version=1 AND p_bill_generation IN (1,2)
        AND p_intent_sha::text COLLATE "C" ~ '^[0-9a-f]{64}$' AND p_bill_sha::text COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND pg_my_temp_schema()=0) IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('_assert_staged_o32_cost_guards_v1()','afb92bffee7d9587d1a2eeeeb90f268c82aa2b9ac530681678f77f537cf7b062',
             'void','s','plpgsql',false,false),
            ('_check_staged_o32_cost_readback_v1(dayu_platform.model_invocation_cost_resolutions,'
                ||'dayu_platform.cost_resolution_knowledge_heads)',
             'a4e0da62e090545ead05750a1032692ba498a6ba97d4ddac471cbbe6e8d16b4f','void','s','plpgsql',true,false),
            ('_staged_o32_max_effect_v1(dayu_platform.model_invocation_cost_resolutions)',
             'caa2d2e50312bcaae35426d3b45a8bded7296d33c9649c1f0e81a0d7df14491f',
             'dayu_platform.model_budget_effects','i','sql',true,false),
            ('_assert_staged_q33_complete_sources_v1()','63aa62e8cdabd43e60dd06a8c653f16f7ba78818e03dda3ee073cb23813f2107',
             'void','s','plpgsql',false,false),
            ('_read_staged_q33_c1_usage_v1(jsonb)','c7b2d6c1f3fcc627fc0e66e2a11c7614ed11a84d36abc90957b4d6ac52b4f7c6',
             'record','i','plpgsql',true,true),
            ('_staged_q33_complete_preimage_v1(dayu_platform.configured_cost_estimates)',
             '695852b007a20cbf99c349b71311594e147078d5f4561acc0895271fce040ba7','bytea','i','sql',true,false),
            ('_plan_staged_q33_complete_v1(dayu_platform.agent_research_invocations,dayu_platform.model_provider_request_receipts,'
                 ||'jsonb,text,dayu_platform.model_budget_reservations,dayu_platform.model_budget_accounts,timestamptz)',
             'c15e4dc5498b01afd96a87925f6beb1b0a8b4703ae045647b58ea13ac1ca01f1',
             'dayu_platform.configured_cost_estimates','s','plpgsql',true,false)
        ) AS expected(signature,body_sha,result_type,volatility,language,uses_utc,returns_set)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||expected.signature)
        WHERE (p.proowner='dayu_platform_function_owner'::regrole::oid AND p.prokind='f'
               AND p.provolatile::text=expected.volatility AND p.proparallel='u'
               AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof) AND p.proretset=expected.returns_set
               AND p.prolang=(SELECT oid FROM pg_language WHERE lanname=expected.language)
               AND p.prorettype=to_regtype(expected.result_type)
               AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                   ||CASE WHEN expected.uses_utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
               AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                               WHERE a.grantee<>p.proowner)) IS NOT TRUE
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_COMPLETE_COST_GUARDS_UNAVAILABLE'; END IF;
    PERFORM dayu_platform._assert_staged_o32_cost_guards_v1();
    PERFORM dayu_platform._assert_staged_o31_native_v1();
    SELECT i.* INTO STRICT observed FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    SELECT a.* INTO STRICT account FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,a.budget_policy_sha256,
           a.provider_billing_account_id,a.provider_account_version,a.provider_account_digest,a.route_digest)
        =(observed.tenant_id,observed.budget_account_id,observed.budget_account_version,observed.period_start,
          observed.period_end,observed.currency,observed.budget_policy_sha256,observed.provider_billing_account_id,
          observed.provider_account_version,observed.provider_account_digest,observed.route_digest) FOR UPDATE OF a;
    SELECT r.* INTO STRICT reservation FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.budget_account_id,r.budget_account_version,r.period_start,r.period_end,r.currency,r.budget_policy_sha256,
           r.reservation_id,r.reservation_fingerprint,r.budget_subject_id,r.budget_subject_version,r.budget_subject_sha256)
        =(observed.tenant_id,observed.budget_account_id,observed.budget_account_version,observed.period_start,
          observed.period_end,observed.currency,observed.budget_policy_sha256,observed.reservation_id,
          observed.reservation_fingerprint,observed.budget_subject_id,observed.budget_subject_version,observed.budget_subject_sha256)
        FOR UPDATE OF r;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha) FOR UPDATE OF i;
    IF invocation IS DISTINCT FROM observed THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT s.* INTO STRICT source FROM dayu_platform._read_staged_o31_billing_source_v1(invocation) s;
    request:=source.request;
    usage_kind:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_platform.decode_pg_retained_canonical_base64_v1(source.terminal_receipt->>'usage_observation_bytes'))->>'kind';
    IF usage_kind='UNAVAILABLE' THEN
        RETURN dayu_platform.settle_staged_invocation_cost_v1(
            p_tenant,p_invocation,p_invocation_version,p_intent_sha,p_bill_generation,p_bill_sha);
    END IF;
    IF usage_kind IS DISTINCT FROM 'COMPLETE' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    cost_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'EFFECTIVE_PROVIDER_COST',invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,
        invocation.experiment_config_sha256,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256),1));
    SELECT c.* INTO first_cost FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.invocation_id,c.invocation_version,c.intent_sha256,c.cost_resolution_id,c.cost_resolution_version)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha,cost_id,1) FOR KEY SHARE OF c;
    SELECT c.* INTO retained FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.cost_resolution_id,c.cost_resolution_version)=(p_tenant,cost_id,p_bill_generation)
    FOR KEY SHARE OF c;
    SELECT c.* INTO latest FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.invocation_id,c.invocation_version,c.intent_sha256)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha)
    ORDER BY c.cost_resolution_version DESC LIMIT 1 FOR KEY SHARE OF c;
    IF (p_bill_generation=2 AND first_cost.cost_resolution_id IS NULL)
       OR (retained.cost_resolution_id IS NULL
           AND ((p_bill_generation=1 AND latest.cost_resolution_id IS NOT NULL)
                OR (p_bill_generation=2 AND latest IS DISTINCT FROM first_cost))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.* INTO STRICT pending FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha,1) FOR KEY SHARE OF b;
    IF pending IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(invocation,request,no_bill,
        'PENDING_RECEIPT',pending.pending_receipt_bytes,pending.pending_observed_at,pending.pending_valid_until,
        pending.pending_next_check_at,pending.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- O31 可能先提交冲突。首笔费用仍按已核验的第一代账单结算，第二代需要独立追加。
    IF retained.cost_resolution_id IS NULL OR p_bill_generation=2 THEN
        SELECT b.* INTO conflict_bill FROM dayu_platform.provider_bill_matches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
              p_invocation,p_invocation_version,p_intent_sha,2) FOR KEY SHARE OF b;
        IF conflict_bill.match_id IS NOT NULL AND conflict_bill IS DISTINCT FROM
            dayu_platform._plan_staged_o31_bill_v1(invocation,request,pending,'CONFLICT_RECEIPT',
                conflict_bill.availability_receipt_bytes,conflict_bill.availability_observed_at,conflict_bill.availability_valid_until,
                NULL::timestamptz,conflict_bill.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    bill:=CASE WHEN p_bill_generation=1 THEN pending ELSE conflict_bill END;
    IF (bill.match_sha256,bill.billing_status) IS DISTINCT FROM (p_bill_sha,bill_status)
       OR (retained.cost_resolution_id IS NULL AND EXISTS (SELECT 1 FROM dayu_platform.provider_bill_matches b
           WHERE (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256)=(p_tenant,p_invocation,p_invocation_version,p_intent_sha)
             AND b.bill_match_generation>2)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF retained.cost_resolution_id IS NULL THEN
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256)
        FOR UPDATE OF h;
        PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
        stamp:=clock_timestamp();
        IF (isfinite(stamp) AND stamp>=bill.created_at
            AND (first_cost.created_at IS NULL OR stamp>=first_cost.created_at)
            AND head.row_version=head.head_cost_knowledge_commit_ordinal
            AND head.row_version<9223372036854775807) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256);
        PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    END IF;
    estimate:=dayu_platform._plan_staged_q33_complete_v1(invocation,request,source.terminal_receipt,
        source.terminal_usage_sha256,reservation,account,coalesce(first_cost.created_at,stamp));
    IF (estimate.estimate_id IS NOT NULL AND estimate.usage_kind='COMPLETE' AND estimate.created_at>=pending.created_at
        AND ((estimate.estimate_kind='POST_USAGE_ESTIMATE' AND estimate.estimate_minor BETWEEN 0 AND reservation.max_hold_minor)
             OR (estimate.estimate_kind='ESTIMATE_UNAVAILABLE' AND estimate.estimate_minor IS NULL))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF first_cost.cost_resolution_id IS NOT NULL THEN
        SELECT e.* INTO STRICT retained_estimate FROM dayu_platform.configured_cost_estimates e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
               e.invocation_id,e.invocation_version,e.intent_sha256,e.estimate_version)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
              p_invocation,p_invocation_version,p_intent_sha,1);
        effect:=dayu_platform._staged_o32_complete_effect_v1(first_cost);
        IF retained_estimate IS DISTINCT FROM estimate
           OR (reservation.state,reservation.row_version,reservation.charged_minor,reservation.released_minor,reservation.settled_at)
              IS DISTINCT FROM (effect.effect_kind,1::bigint,effect.amount_minor,
                  reservation.max_hold_minor-effect.amount_minor,first_cost.created_at)
           OR NOT EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects e
               WHERE (e.tenant_id,e.reservation_id,e.reservation_fingerprint,e.effect_ordinal)
                   =(p_tenant,reservation.reservation_id,reservation.reservation_fingerprint,1)
                 AND e IS NOT DISTINCT FROM effect)
           OR EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects e
               WHERE (e.tenant_id,e.reservation_id,e.reservation_fingerprint)
                   =(p_tenant,reservation.reservation_id,reservation.reservation_fingerprint)
                 AND e.effect_kind='ACTUAL_SIGNED_ADJUSTMENT') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        target:=dayu_platform._staged_o32_complete_resolution_v1(invocation,pending,prior_cost,estimate,reservation,cost_id,
            first_cost.created_at,first_cost.cost_knowledge_commit_ordinal);
        PERFORM dayu_platform._check_staged_o32_complete_retained_v1(target,first_cost,head);
        IF p_bill_generation=1 THEN RETURN first_cost; END IF;
        prior_cost:=first_cost;
    END IF;
    IF retained.cost_resolution_id IS NOT NULL THEN
        IF retained.created_at<bill.created_at OR retained.created_at<prior_cost.created_at
           OR retained.cost_knowledge_commit_ordinal<=prior_cost.cost_knowledge_commit_ordinal THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        target:=dayu_platform._staged_o32_complete_resolution_v1(invocation,bill,prior_cost,estimate,reservation,cost_id,
            retained.created_at,retained.cost_knowledge_commit_ordinal);
        PERFORM dayu_platform._check_staged_o32_complete_retained_v1(target,retained,head);
        RETURN retained;
    END IF;
    SELECT k.* INTO STRICT parent FROM dayu_platform.cost_resolution_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,
          head.head_cost_knowledge_commit_ordinal,head.head_cost_knowledge_manifest_root_sha256,head.head_cost_knowledge_commit_sha256);
    target:=dayu_platform._staged_o32_complete_resolution_v1(invocation,bill,prior_cost,estimate,reservation,cost_id,
        stamp,parent.cost_knowledge_commit_ordinal+1);
    target.cost_knowledge_manifest_root_sha256:=encode(sha256(dayu_platform.knowledge_cost_manifest_preimage_v1(head,parent,target)),'hex');
    target.cost_knowledge_commit_sha256:=encode(sha256(dayu_platform.knowledge_cost_commit_preimage_v1(head,parent,target)),'hex');
    next_commit:=jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_commits,to_jsonb(target)
        ||jsonb_build_object('invocation_intent_sha256',target.intent_sha256,
            'prior_cost_knowledge_commit_ordinal',parent.cost_knowledge_commit_ordinal,
            'prior_cost_knowledge_manifest_root_sha256',parent.cost_knowledge_manifest_root_sha256,
            'prior_cost_knowledge_commit_sha256',parent.cost_knowledge_commit_sha256));

    IF p_bill_generation=1 THEN
        IF (reservation.state='HOLD_COMMITTED' AND reservation.row_version=0 AND reservation.settled_at IS NULL
            AND reservation.charged_minor=0 AND reservation.released_minor=0 AND reservation.max_hold_minor>0
            AND account.state='ACTIVE' AND account.open_hold_minor>=reservation.max_hold_minor
            AND account.effective_committed_minor=account.terminal_charged_minor+account.applied_adjustment_minor
            AND account.effective_committed_minor+account.open_hold_minor<=account.limit_minor
            AND account.row_version<9223372036854775807) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF EXISTS (SELECT 1 FROM dayu_platform.configured_cost_estimates e
            WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.invocation_id,e.invocation_version,e.intent_sha256)
                =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
                  p_invocation,p_invocation_version,p_intent_sha)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        INSERT INTO dayu_platform.configured_cost_estimates SELECT (estimate).* RETURNING * INTO STRICT retained_estimate;
        IF retained_estimate IS DISTINCT FROM estimate THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        effect:=dayu_platform._staged_o32_complete_effect_v1(target);
        UPDATE dayu_platform.model_budget_reservations r
        SET state=effect.effect_kind,charged_minor=effect.amount_minor,released_minor=reservation.max_hold_minor-effect.amount_minor,
            row_version=1,settled_at=stamp
        WHERE (r.tenant_id,r.reservation_id)=(reservation.tenant_id,reservation.reservation_id) AND r IS NOT DISTINCT FROM reservation;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
        INSERT INTO dayu_platform.model_budget_effects SELECT (effect).*;
        UPDATE dayu_platform.model_budget_accounts a
        SET open_hold_minor=a.open_hold_minor-reservation.max_hold_minor,
            terminal_charged_minor=a.terminal_charged_minor+effect.amount_minor,
            effective_committed_minor=a.effective_committed_minor+effect.amount_minor,row_version=a.row_version+1
        WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version)
            =(account.tenant_id,account.budget_account_id,account.budget_account_version) AND a IS NOT DISTINCT FROM account;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    END IF;
    INSERT INTO dayu_platform.cost_resolution_knowledge_commits SELECT (next_commit).* RETURNING * INTO STRICT stored_commit;
    INSERT INTO dayu_platform.model_invocation_cost_resolutions SELECT (target).* RETURNING * INTO STRICT retained;
    IF (stored_commit IS DISTINCT FROM next_commit OR retained IS DISTINCT FROM target) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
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

ALTER FUNCTION dayu_platform._staged_o32_complete_resolution_v1(dayu_platform.agent_research_invocations,
    dayu_platform.provider_bill_matches,dayu_platform.model_invocation_cost_resolutions,dayu_platform.configured_cost_estimates,
    dayu_platform.model_budget_reservations,uuid,timestamptz,bigint) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o32_complete_effect_v1(dayu_platform.model_invocation_cost_resolutions)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._check_staged_o32_complete_retained_v1(dayu_platform.model_invocation_cost_resolutions,
    dayu_platform.model_invocation_cost_resolutions,dayu_platform.cost_resolution_knowledge_heads) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.settle_staged_invocation_cost_v2(uuid,uuid,bigint,character,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o32_complete_resolution_v1(dayu_platform.agent_research_invocations,
    dayu_platform.provider_bill_matches,dayu_platform.model_invocation_cost_resolutions,dayu_platform.configured_cost_estimates,
    dayu_platform.model_budget_reservations,uuid,timestamptz,bigint),
    dayu_platform._staged_o32_complete_effect_v1(dayu_platform.model_invocation_cost_resolutions),
    dayu_platform._check_staged_o32_complete_retained_v1(dayu_platform.model_invocation_cost_resolutions,
        dayu_platform.model_invocation_cost_resolutions,dayu_platform.cost_resolution_knowledge_heads),
    dayu_platform.settle_staged_invocation_cost_v2(uuid,uuid,bigint,character,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.settle_staged_invocation_cost_v2(uuid,uuid,bigint,character,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.configured_cost_estimates TO dayu_platform_function_owner;
