-- 严格 COMPLETE 候选的晚到实际账单。保留原配置估算和预约终态。
CREATE FUNCTION dayu_platform._plan_staged_o32_actual_v1(
    invocation dayu_platform.agent_research_invocations,
    prior dayu_platform.model_invocation_cost_resolutions,
    matched dayu_platform.provider_bill_matches,
    line dayu_platform.provider_bill_lines,stamp timestamptz,ordinal bigint
) RETURNS dayu_platform.model_invocation_cost_resolutions
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    result dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    delta numeric:=line.net_minor-prior.effective_charge_minor;
BEGIN
    result:=jsonb_populate_record(NULL::dayu_platform.model_invocation_cost_resolutions,to_jsonb(invocation)
        ||jsonb_build_object('cost_resolution_id',prior.cost_resolution_id,'cost_resolution_version',2,
            'effective_cost_basis','ACTUAL','billing_status','MATCHED','source_kind','BILLING_SOURCE',
            'billing_source_id',matched.match_id,'billing_source_version',matched.match_version,
            'billing_source_sha256',matched.match_sha256,'billing_source_generation',matched.bill_match_generation,
            'billing_source_status',matched.billing_status,'terminal_reservation_charged_minor',prior.terminal_reservation_charged_minor,
            'prior_cost_resolution_id',prior.cost_resolution_id,'prior_cost_resolution_version',prior.cost_resolution_version,
            'prior_cost_resolution_sha256',prior.cost_resolution_sha256,'prior_effective_charge_minor',prior.effective_charge_minor,
            'effective_charge_minor',line.net_minor,'adjustment_minor',delta,
            'created_at',stamp,'cost_knowledge_commit_ordinal',ordinal));
    result.resolution_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.staged-o32-actual-cost-resolution','version',1,
        'prior_cost_resolution_sha256',prior.cost_resolution_sha256,'billing_source_sha256',matched.match_sha256,
        'bill_line_sha256',line.line_sha256,'currency',line.currency,
        'effective_cost_basis','ACTUAL','effective_charge_minor',line.net_minor::text,'adjustment_minor',delta::text),1);
    result.cost_resolution_sha256:=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(result)),'hex');
    RETURN result;
END;
$body$;

CREATE FUNCTION dayu_platform._plan_staged_o32_actual_effect_v1(
    resolution dayu_platform.model_invocation_cost_resolutions
) RETURNS dayu_platform.model_budget_effects
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT jsonb_populate_record(NULL::dayu_platform.model_budget_effects,to_jsonb(resolution)
        ||jsonb_build_object('effect_ordinal',2,'effect_kind','ACTUAL_SIGNED_ADJUSTMENT','amount_minor',resolution.adjustment_minor,
            'resolution_experiment_id',resolution.experiment_id,'resolution_experiment_version',resolution.experiment_version,
            'resolution_experiment_config_sha256',resolution.experiment_config_sha256,
            'resolution_invocation_id',resolution.invocation_id,'resolution_invocation_version',resolution.invocation_version,
            'resolution_intent_sha256',resolution.intent_sha256,
            'effect_fingerprint',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O32_ACTUAL_EFFECT_V1',
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                    resolution.tenant_id,resolution.budget_account_id,resolution.budget_account_version,
                    resolution.reservation_id,resolution.reservation_fingerprint,resolution.budget_subject_id,
                    resolution.budget_subject_version,resolution.budget_subject_sha256,resolution.cost_resolution_id,
                    resolution.cost_resolution_version,resolution.cost_resolution_sha256,resolution.adjustment_minor::text),1))))
$body$;

CREATE FUNCTION dayu_platform.settle_staged_invocation_actual_cost_v1(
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
    prior_cost dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    latest dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    actual dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    expected dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    no_prior dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    pending dayu_platform.provider_bill_matches%ROWTYPE;
    matched dayu_platform.provider_bill_matches%ROWTYPE;
    no_bill dayu_platform.provider_bill_matches%ROWTYPE;
    line dayu_platform.provider_bill_lines%ROWTYPE;
    request dayu_platform.model_provider_request_receipts%ROWTYPE;
    source record;
    estimate dayu_platform.configured_cost_estimates%ROWTYPE;
    head dayu_platform.cost_resolution_knowledge_heads%ROWTYPE;
    parent dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    next_commit dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    stored_commit dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    effect dayu_platform.model_budget_effects%ROWTYPE;
    stored_effect dayu_platform.model_budget_effects%ROWTYPE;
    cost_id uuid;
    new_applied numeric;
    new_effective numeric;
    freeze_account boolean;
    stamp timestamptz;
    minor_limit constant numeric:=99999999999999999999999999999999999999;
    invalid constant text:='STAGED_ACTUAL_COST_SOURCE_INVALID';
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
             'dayu_platform.configured_cost_estimates','s','plpgsql',true,false),
            ('_staged_o32_complete_resolution_v1(dayu_platform.agent_research_invocations,dayu_platform.provider_bill_matches,'
                 ||'dayu_platform.model_invocation_cost_resolutions,dayu_platform.configured_cost_estimates,'
                 ||'dayu_platform.model_budget_reservations,uuid,timestamptz,bigint)',
             'b2aaabc64e59cf97421437d7d046774f630ee16f573d54a0027b580420141a7e',
             'dayu_platform.model_invocation_cost_resolutions','i','plpgsql',true,false),
            ('_staged_o32_complete_effect_v1(dayu_platform.model_invocation_cost_resolutions)',
             '8179669663a02e92394fa502c4766224b57aa341f3f8ec3120ae6c36c100cfdd',
             'dayu_platform.model_budget_effects','i','sql',true,false),
            ('_check_staged_o32_complete_retained_v1(dayu_platform.model_invocation_cost_resolutions,'
                 ||'dayu_platform.model_invocation_cost_resolutions,dayu_platform.cost_resolution_knowledge_heads)',
             '78481b4886beff922d00b6bf3da38430b2ee3ceab8652968ecce5a3795405be2','void','s','plpgsql',true,false),
            ('_assert_staged_o31_actual_sources_v1()','02156e26294f754fb8306a480ed513964e18f1d8ae5e385110110cc0c5a40166',
             'void','s','plpgsql',false,false),
            ('_read_staged_o31_actual_v1(dayu_platform.agent_research_invocations,dayu_platform.provider_bill_matches)',
             'fa91b30ef3ef728aa41559debd48f304e37ea735c798e63a6d0ae2aa8b34c379',
             'dayu_platform.provider_bill_lines','s','plpgsql',true,false)
        ) AS pin(signature,body_sha,result_type,volatility,language,uses_utc,returns_set)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||pin.signature)
        WHERE (p.proowner='dayu_platform_function_owner'::regrole::oid AND p.prokind='f'
               AND p.provolatile::text=pin.volatility AND p.proparallel='u'
               AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof) AND p.proretset=pin.returns_set
               AND p.prolang=(SELECT oid FROM pg_language WHERE lanname=pin.language)
               AND p.prorettype=to_regtype(pin.result_type)
               AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                   ||CASE WHEN pin.uses_utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
               AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=pin.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                               WHERE a.grantee<>p.proowner)) IS NOT TRUE
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_ACTUAL_COST_SOURCE_GUARDS_UNAVAILABLE'; END IF;
    PERFORM dayu_platform._assert_staged_o32_cost_guards_v1();
    PERFORM dayu_platform._assert_staged_o31_actual_sources_v1();
    SELECT i.* INTO STRICT observed FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    -- 锁序沿用原 O32。组合读取来源时不反向锁定账单或 Job。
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

    cost_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'EFFECTIVE_PROVIDER_COST',invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,
        invocation.experiment_config_sha256,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256),1));
    SELECT c.* INTO STRICT prior_cost FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.cost_resolution_id,c.cost_resolution_version,c.billing_status)
        =(p_tenant,cost_id,1,'PENDING') FOR KEY SHARE OF c;
    SELECT c.* INTO STRICT latest FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.invocation_id,c.invocation_version,c.intent_sha256)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha)
    ORDER BY c.cost_resolution_version DESC LIMIT 1 FOR KEY SHARE OF c;
    IF latest IS DISTINCT FROM prior_cost THEN
        IF (latest.cost_resolution_id,latest.cost_resolution_version,latest.effective_cost_basis,latest.billing_status)
            IS DISTINCT FROM (cost_id,2::bigint,'ACTUAL','MATCHED') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        actual:=latest;
    END IF;
    SELECT b.* INTO STRICT pending FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation)
        =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha,1) FOR KEY SHARE OF b;
    SELECT s.* INTO STRICT source FROM dayu_platform._read_staged_o31_billing_source_v1(invocation) s;
    request:=source.request;
    IF pending IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(invocation,request,no_bill,
        'PENDING_RECEIPT',pending.pending_receipt_bytes,pending.pending_observed_at,pending.pending_valid_until,
        pending.pending_next_check_at,pending.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF p_bill_generation=2 OR actual.cost_resolution_id IS NOT NULL THEN
        SELECT b.* INTO STRICT matched FROM dayu_platform.provider_bill_matches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,b.billing_status)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
              p_invocation,p_invocation_version,p_intent_sha,2,'MATCHED') FOR KEY SHARE OF b;
        line:=dayu_platform._read_staged_o31_actual_v1(invocation,matched);
        IF (matched.prior_match_id,matched.prior_match_version,matched.prior_match_sha256,matched.prior_billing_status,
            line.currency,matched.bill_line_sha256) IS DISTINCT FROM
           (pending.match_id,pending.match_version,pending.match_sha256,'PENDING',prior_cost.currency,line.line_sha256)
           OR (line.net_minor BETWEEN 0 AND minor_limit) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    IF p_bill_sha IS DISTINCT FROM (CASE WHEN p_bill_generation=1 THEN pending.match_sha256 ELSE matched.match_sha256 END) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF p_bill_generation=2 AND actual.cost_resolution_id IS NULL THEN
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256)
        FOR UPDATE OF h;
    ELSE
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(p_tenant,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256);
    END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    -- 旧版按原 O32 COMPLETE 计划完整复算，原 Q33、Q27 和首条 Q28 保留。
    estimate:=dayu_platform._plan_staged_q33_complete_v1(invocation,request,source.terminal_receipt,
        source.terminal_usage_sha256,reservation,account,prior_cost.created_at);
    IF (estimate.estimate_id IS NOT NULL AND estimate.usage_kind='COMPLETE' AND estimate.created_at>=pending.created_at)
        IS NOT TRUE OR NOT EXISTS (SELECT 1 FROM dayu_platform.configured_cost_estimates e
          WHERE (e.tenant_id,e.estimate_id,e.estimate_version)=(p_tenant,estimate.estimate_id,estimate.estimate_version)
            AND e IS NOT DISTINCT FROM estimate) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=dayu_platform._staged_o32_complete_resolution_v1(invocation,pending,no_prior,estimate,reservation,cost_id,
        prior_cost.created_at,prior_cost.cost_knowledge_commit_ordinal);
    PERFORM dayu_platform._check_staged_o32_complete_retained_v1(expected,prior_cost,head);
    effect:=dayu_platform._staged_o32_complete_effect_v1(prior_cost);
    IF (reservation.state,reservation.row_version,reservation.charged_minor,reservation.released_minor,reservation.settled_at)
        IS DISTINCT FROM (effect.effect_kind,1::bigint,effect.amount_minor,reservation.max_hold_minor-effect.amount_minor,prior_cost.created_at)
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects e
           WHERE (e.tenant_id,e.reservation_id,e.effect_ordinal)=(p_tenant,reservation.reservation_id,1)
             AND e IS NOT DISTINCT FROM effect) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO stored_effect FROM dayu_platform.model_budget_effects e
    WHERE (e.tenant_id,e.reservation_id,e.effect_ordinal)=(p_tenant,reservation.reservation_id,2);
    IF EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects e
        WHERE (e.tenant_id,e.reservation_id)=(p_tenant,reservation.reservation_id) AND e.effect_ordinal>2) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF actual.cost_resolution_id IS NOT NULL THEN
        IF (actual.created_at>=greatest(prior_cost.created_at,matched.created_at)
            AND actual.cost_knowledge_commit_ordinal>prior_cost.cost_knowledge_commit_ordinal) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=dayu_platform._plan_staged_o32_actual_v1(invocation,prior_cost,matched,line,
            actual.created_at,actual.cost_knowledge_commit_ordinal);
        PERFORM dayu_platform._check_staged_o32_complete_retained_v1(expected,actual,head);
        IF actual.adjustment_minor<>0 THEN
            effect:=dayu_platform._plan_staged_o32_actual_effect_v1(actual);
            IF stored_effect IS DISTINCT FROM effect THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        ELSIF stored_effect.effect_kind IS NOT NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN CASE WHEN p_bill_generation=1 THEN prior_cost ELSE actual END;
    END IF;
    IF stored_effect.effect_kind IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF p_bill_generation=1 THEN RETURN prior_cost; END IF;

    SELECT k.* INTO STRICT parent FROM dayu_platform.cost_resolution_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,
          head.head_cost_knowledge_commit_ordinal,head.head_cost_knowledge_manifest_root_sha256,head.head_cost_knowledge_commit_sha256);
    stamp:=clock_timestamp();
    IF (isfinite(stamp) AND stamp>=greatest(prior_cost.created_at,matched.created_at)
        AND head.row_version=head.head_cost_knowledge_commit_ordinal
        AND head.row_version<9223372036854775807 AND account.state IN ('ACTIVE','FROZEN','CLOSED')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=dayu_platform._plan_staged_o32_actual_v1(invocation,prior_cost,matched,line,stamp,parent.cost_knowledge_commit_ordinal+1);
    new_applied:=account.applied_adjustment_minor+expected.adjustment_minor;
    new_effective:=account.terminal_charged_minor+new_applied;
    IF (new_applied BETWEEN -minor_limit AND minor_limit AND new_effective BETWEEN 0 AND minor_limit
        AND (expected.adjustment_minor=0 OR account.row_version<9223372036854775807)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_ACTUAL_ACCOUNT_RANGE_INVALID';
    END IF;
    -- 迟到实付沿用原账户。Q26 允许关账后的差额，超限时转为冻结。
    freeze_account:=account.state IN ('ACTIVE','CLOSED') AND new_effective+account.open_hold_minor>account.limit_minor;
    expected.cost_knowledge_manifest_root_sha256:=encode(sha256(dayu_platform.knowledge_cost_manifest_preimage_v1(head,parent,expected)),'hex');
    expected.cost_knowledge_commit_sha256:=encode(sha256(dayu_platform.knowledge_cost_commit_preimage_v1(head,parent,expected)),'hex');
    next_commit:=jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_commits,to_jsonb(expected)
        ||jsonb_build_object('invocation_intent_sha256',expected.intent_sha256,
            'prior_cost_knowledge_commit_ordinal',parent.cost_knowledge_commit_ordinal,
            'prior_cost_knowledge_manifest_root_sha256',parent.cost_knowledge_manifest_root_sha256,
            'prior_cost_knowledge_commit_sha256',parent.cost_knowledge_commit_sha256));
    INSERT INTO dayu_platform.cost_resolution_knowledge_commits SELECT (next_commit).* RETURNING * INTO STRICT stored_commit;
    INSERT INTO dayu_platform.model_invocation_cost_resolutions SELECT (expected).* RETURNING * INTO STRICT actual;
    IF stored_commit IS DISTINCT FROM next_commit OR actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF actual.adjustment_minor<>0 THEN
        effect:=dayu_platform._plan_staged_o32_actual_effect_v1(actual);
        INSERT INTO dayu_platform.model_budget_effects SELECT (effect).* RETURNING * INTO STRICT stored_effect;
        IF stored_effect IS DISTINCT FROM effect THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        UPDATE dayu_platform.model_budget_accounts a
        SET applied_adjustment_minor=new_applied,effective_committed_minor=new_effective,
            state=CASE WHEN freeze_account THEN 'FROZEN' ELSE account.state END,
            freeze_reason=CASE WHEN freeze_account THEN 'BUDGET_LIMIT_EXCEEDED' ELSE account.freeze_reason END,
            row_version=a.row_version+1
        WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version)
            =(account.tenant_id,account.budget_account_id,account.budget_account_version) AND a IS NOT DISTINCT FROM account;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    END IF;
    UPDATE dayu_platform.cost_resolution_knowledge_heads h
    SET head_cost_knowledge_commit_ordinal=actual.cost_knowledge_commit_ordinal,
        head_cost_knowledge_manifest_root_sha256=actual.cost_knowledge_manifest_root_sha256,
        head_cost_knowledge_commit_sha256=actual.cost_knowledge_commit_sha256,row_version=h.row_version+1,updated_at=stamp
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256) AND h IS NOT DISTINCT FROM head;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    RETURN actual;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN deadlock_detected OR unique_violation OR serialization_failure THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._plan_staged_o32_actual_v1(dayu_platform.agent_research_invocations,
    dayu_platform.model_invocation_cost_resolutions,dayu_platform.provider_bill_matches,
    dayu_platform.provider_bill_lines,timestamptz,bigint) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._plan_staged_o32_actual_effect_v1(dayu_platform.model_invocation_cost_resolutions)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.settle_staged_invocation_actual_cost_v1(uuid,uuid,bigint,character,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._plan_staged_o32_actual_v1(dayu_platform.agent_research_invocations,
    dayu_platform.model_invocation_cost_resolutions,dayu_platform.provider_bill_matches,dayu_platform.provider_bill_lines,timestamptz,bigint),
    dayu_platform._plan_staged_o32_actual_effect_v1(dayu_platform.model_invocation_cost_resolutions),
    dayu_platform.settle_staged_invocation_actual_cost_v1(uuid,uuid,bigint,character,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.settle_staged_invocation_actual_cost_v1(uuid,uuid,bigint,character,bigint,character)
    TO dayu_platform_system_executor;
GRANT UPDATE (applied_adjustment_minor,effective_committed_minor,state,freeze_reason,row_version)
    ON dayu_platform.model_budget_accounts TO dayu_platform_function_owner;
