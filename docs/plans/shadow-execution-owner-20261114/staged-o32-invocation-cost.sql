-- 合成已发送调用的 MAX 首次结算与零调整 CONFLICT 后继。
CREATE FUNCTION dayu_platform._check_staged_o32_cost_readback_v1(
    event dayu_platform.model_invocation_cost_resolutions,
    head dayu_platform.cost_resolution_knowledge_heads
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    commit_row dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    parent dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    invalid constant text:='STAGED_COST_READBACK_INVALID';
BEGIN
    SELECT k.* INTO STRICT commit_row FROM dayu_platform.cost_resolution_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256,
           k.invocation_id,k.invocation_version,k.invocation_intent_sha256,
           k.cost_resolution_id,k.cost_resolution_version,k.cost_resolution_sha256)
        =(event.tenant_id,event.experiment_id,event.experiment_version,event.experiment_config_sha256,
          event.cost_knowledge_commit_ordinal,event.cost_knowledge_manifest_root_sha256,event.cost_knowledge_commit_sha256,
          event.invocation_id,event.invocation_version,event.intent_sha256,
          event.cost_resolution_id,event.cost_resolution_version,event.cost_resolution_sha256);
    SELECT k.* INTO STRICT parent FROM dayu_platform.cost_resolution_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
        =(commit_row.tenant_id,commit_row.experiment_id,commit_row.experiment_version,commit_row.experiment_config_sha256,
          commit_row.prior_cost_knowledge_commit_ordinal,
          commit_row.prior_cost_knowledge_manifest_root_sha256,commit_row.prior_cost_knowledge_commit_sha256);
    IF (event.cost_resolution_sha256::text=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(event)),'hex')
        AND commit_row.cost_knowledge_commit_ordinal=parent.cost_knowledge_commit_ordinal+1
        AND commit_row.cost_knowledge_manifest_root_sha256::text
            =encode(sha256(dayu_platform.knowledge_cost_manifest_preimage_v1(head,parent,event)),'hex')
        AND commit_row.cost_knowledge_commit_sha256::text
            =encode(sha256(dayu_platform.knowledge_cost_commit_preimage_v1(head,parent,event)),'hex')
        AND head.head_cost_knowledge_commit_ordinal>=event.cost_knowledge_commit_ordinal) IS NOT TRUE
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits k
          WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
                 k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
              =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,
                head.head_cost_knowledge_commit_ordinal,head.head_cost_knowledge_manifest_root_sha256,head.head_cost_knowledge_commit_sha256))
       OR EXISTS (
          SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits k
          LEFT JOIN dayu_platform.cost_resolution_knowledge_commits p
            ON (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
                p.cost_knowledge_commit_ordinal,p.cost_knowledge_manifest_root_sha256,p.cost_knowledge_commit_sha256)
              =(k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
                k.prior_cost_knowledge_commit_ordinal,k.prior_cost_knowledge_manifest_root_sha256,k.prior_cost_knowledge_commit_sha256)
          WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
              =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256)
            AND k.cost_knowledge_commit_ordinal>event.cost_knowledge_commit_ordinal
            AND k.cost_knowledge_commit_ordinal<=head.head_cost_knowledge_commit_ordinal
            AND (p.cost_knowledge_commit_ordinal IS DISTINCT FROM k.cost_knowledge_commit_ordinal-1)
       ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._staged_o32_max_effect_v1(
    terminal dayu_platform.model_invocation_cost_resolutions
) RETURNS dayu_platform.model_budget_effects
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT jsonb_populate_record(NULL::dayu_platform.model_budget_effects,
        (to_jsonb(terminal)-ARRAY['cost_resolution_id','cost_resolution_version','cost_resolution_sha256'])
        ||jsonb_build_object('effect_ordinal',1,'effect_kind','MAX_CHARGED',
            'amount_minor',terminal.terminal_reservation_charged_minor,
            'effect_fingerprint',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O32_MAX_EFFECT_V1',
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                  terminal.tenant_id,terminal.budget_account_id,terminal.budget_account_version,
                  terminal.reservation_id,terminal.reservation_fingerprint,terminal.budget_subject_id,
                  terminal.budget_subject_version,terminal.budget_subject_sha256,terminal.cost_resolution_id,
                  terminal.cost_resolution_version,terminal.cost_resolution_sha256),1))))
$body$;

CREATE FUNCTION dayu_platform.settle_staged_invocation_cost_v1(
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
    search_source record;
    usage_document jsonb;
    settlement_bytes bytea;
    io dayu_platform.model_provider_request_receipts%ROWTYPE;
    bill dayu_platform.provider_bill_matches%ROWTYPE;
    bill_parent dayu_platform.provider_bill_matches%ROWTYPE;
    no_prior_bill dayu_platform.provider_bill_matches%ROWTYPE;
    head dayu_platform.cost_resolution_knowledge_heads%ROWTYPE;
    parent dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    next_commit dayu_platform.cost_resolution_knowledge_commits%ROWTYPE;
    target dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    first_cost dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    prior_cost dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    effect dayu_platform.model_budget_effects%ROWTYPE;
    committed_effect dayu_platform.model_budget_effects%ROWTYPE;
    cost_id uuid;
    bill_status text:=CASE p_bill_generation WHEN 1 THEN 'PENDING' WHEN 2 THEN 'CONFLICT' END;
    stamp timestamptz;
    invalid constant text:='STAGED_COST_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O32_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version=1 AND p_bill_generation IN (1,2)
        AND p_intent_sha::text COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_bill_sha::text COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND pg_my_temp_schema()=0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._assert_staged_o32_cost_guards_v1();
    PERFORM dayu_platform._assert_staged_o31_native_v1();
    SELECT i.* INTO STRICT observed FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    -- 无锁读取仅定位账户和预约。持有账户和预约锁后复核完整调用前像。
    SELECT a.* INTO STRICT account FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,a.budget_policy_sha256,
           a.provider_billing_account_id,a.provider_account_version,a.provider_account_digest,a.route_digest)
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
    IF invocation IS DISTINCT FROM observed THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT s.* INTO STRICT search_source FROM dayu_platform._read_staged_o31_billing_source_v1(invocation) s;
    io:=search_source.request;
    usage_document:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_platform.decode_pg_retained_canonical_base64_v1(search_source.terminal_receipt->>'usage_observation_bytes'))::jsonb;
    IF usage_document IS DISTINCT FROM '{"schema_version":1,"kind":"UNAVAILABLE",
        "uncached_input_tokens":null,"cached_read_input_tokens":null,"cache_creation_input_tokens":null,
        "ordinary_output_tokens":null,"reasoning_tokens":null,"input_tokens":null,"output_tokens":null,"total_tokens":null}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_COST_MAX_USAGE_UNAVAILABLE_REQUIRED';
    END IF;
    cost_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'EFFECTIVE_PROVIDER_COST',invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,
        invocation.experiment_config_sha256,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256),1));
    SELECT c.* INTO prior_cost FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.invocation_id,c.invocation_version,c.intent_sha256)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256)
    ORDER BY c.cost_resolution_version DESC LIMIT 1 FOR KEY SHARE OF c;
    SELECT b.* INTO STRICT bill FROM dayu_platform.provider_bill_matches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.invocation_id,b.invocation_version,
           b.intent_sha256,b.bill_match_generation,b.match_sha256,b.billing_status,b.request_receipt_sha256,b.provider_code)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          p_invocation,p_invocation_version,p_intent_sha,p_bill_generation,p_bill_sha,bill_status,
          io.receipt_sha256,'CONTROLLED_NO_NETWORK') FOR KEY SHARE OF b;
    IF p_bill_generation=2 THEN
        SELECT b.* INTO STRICT bill_parent FROM dayu_platform.provider_bill_matches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,
               b.bill_match_generation,b.match_id,b.match_version,b.match_sha256)
            =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
              p_invocation,p_invocation_version,p_intent_sha,1,bill.prior_match_id,bill.prior_match_version,bill.prior_match_sha256);
        IF bill_parent IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(invocation,io,no_prior_bill,
              'PENDING_RECEIPT',bill_parent.pending_receipt_bytes,bill_parent.pending_observed_at,
              bill_parent.pending_valid_until,bill_parent.pending_next_check_at,bill_parent.created_at)
           OR bill IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(invocation,io,bill_parent,
              'CONFLICT_RECEIPT',bill.availability_receipt_bytes,bill.availability_observed_at,
              bill.availability_valid_until,NULL::timestamptz,bill.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSIF bill IS DISTINCT FROM dayu_platform._plan_staged_o31_bill_v1(invocation,io,no_prior_bill,
              'PENDING_RECEIPT',bill.pending_receipt_bytes,bill.pending_observed_at,
              bill.pending_valid_until,bill.pending_next_check_at,bill.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    settlement_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.staged-o32-cost-resolution','version',1,'billing_source_sha256',bill.match_sha256,
        'usage_observation_sha256',search_source.terminal_usage_sha256,
        'effective_cost_basis','MAX','effective_charge_minor',reservation.max_hold_minor::text,'adjustment_minor','0'),1);
    SELECT c.* INTO target FROM dayu_platform.model_invocation_cost_resolutions c
    WHERE (c.tenant_id,c.cost_resolution_id,c.cost_resolution_version)=(p_tenant,cost_id,p_bill_generation);
    IF prior_cost.cost_resolution_id IS NOT NULL THEN
        SELECT c.* INTO STRICT first_cost FROM dayu_platform.model_invocation_cost_resolutions c
        WHERE (c.tenant_id,c.cost_resolution_id,c.cost_resolution_version)=(p_tenant,cost_id,1);
        effect:=dayu_platform._staged_o32_max_effect_v1(first_cost);
        SELECT e.* INTO STRICT committed_effect FROM dayu_platform.model_budget_effects e
        WHERE (e.tenant_id,e.reservation_id,e.reservation_fingerprint,e.effect_kind)
            =(reservation.tenant_id,reservation.reservation_id,reservation.reservation_fingerprint,'MAX_CHARGED');
        IF committed_effect IS DISTINCT FROM effect
           OR (reservation.state,reservation.row_version,reservation.charged_minor,reservation.released_minor,reservation.settled_at)
              IS DISTINCT FROM ('MAX_CHARGED',1::bigint,first_cost.terminal_reservation_charged_minor,0::numeric,first_cost.created_at)
           OR EXISTS (SELECT 1 FROM dayu_platform.model_budget_effects x
               WHERE (x.tenant_id,x.reservation_id,x.reservation_fingerprint)
                   =(reservation.tenant_id,reservation.reservation_id,reservation.reservation_fingerprint)
                 AND x.effect_kind='ACTUAL_SIGNED_ADJUSTMENT') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    IF target.cost_resolution_id IS NOT NULL THEN
        IF (target.invocation_id,target.invocation_version,target.intent_sha256,target.effective_cost_basis,
            target.billing_source_generation,target.billing_source_id,target.billing_source_version,target.billing_source_sha256,
            target.billing_status,target.effective_charge_minor,target.adjustment_minor,target.resolution_bytes)
            IS DISTINCT FROM (p_invocation,p_invocation_version,p_intent_sha,'MAX',
                bill.bill_match_generation,bill.match_id,bill.match_version,bill.match_sha256,
                bill.billing_status,reservation.max_hold_minor,0::numeric,settlement_bytes) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSIF (p_bill_generation=1 AND prior_cost.cost_resolution_id IS NULL)
       OR (p_bill_generation=2 AND (prior_cost.cost_resolution_id,prior_cost.cost_resolution_version,
           prior_cost.billing_status,prior_cost.effective_cost_basis,prior_cost.billing_source_generation,
           prior_cost.billing_source_id,prior_cost.billing_source_version,prior_cost.billing_source_sha256,
           prior_cost.effective_charge_minor,prior_cost.adjustment_minor)
           =(cost_id,1::bigint,'PENDING','MAX',1::bigint,bill.prior_match_id,bill.prior_match_version,bill.prior_match_sha256,
             reservation.max_hold_minor,0::numeric)) THEN
        IF EXISTS (SELECT 1 FROM dayu_platform.provider_bill_matches later
            WHERE (later.tenant_id,later.invocation_id,later.invocation_version,later.intent_sha256)
                =(p_tenant,p_invocation,p_invocation_version,p_intent_sha)
              AND later.bill_match_generation>p_bill_generation) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 重放读当前知识头。新事件在全部前驱锁之后取得知识头写锁。
    IF target.cost_resolution_id IS NULL THEN
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256)
        FOR UPDATE OF h;
    ELSE
        SELECT h.* INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256);
        PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
        IF p_bill_generation=2 THEN
            PERFORM dayu_platform._check_staged_o32_cost_readback_v1(first_cost,head);
        END IF;
        PERFORM dayu_platform._check_staged_o32_cost_readback_v1(target,head);
        RETURN target;
    END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF p_bill_generation=2 THEN
        PERFORM dayu_platform._check_staged_o32_cost_readback_v1(first_cost,head);
    END IF;
    SELECT k.* INTO STRICT parent FROM dayu_platform.cost_resolution_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,
          head.head_cost_knowledge_commit_ordinal,head.head_cost_knowledge_manifest_root_sha256,head.head_cost_knowledge_commit_sha256);
    stamp:=clock_timestamp();
    IF (isfinite(stamp) AND bill.created_at<=stamp AND reservation.max_hold_minor>0
        AND head.row_version=head.head_cost_knowledge_commit_ordinal AND head.row_version<9223372036854775807) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    target:=jsonb_populate_record(NULL::dayu_platform.model_invocation_cost_resolutions,to_jsonb(invocation)
        ||jsonb_build_object('cost_resolution_id',cost_id,'cost_resolution_version',p_bill_generation,
            'billing_source_generation',bill.bill_match_generation,'billing_source_id',bill.match_id,
            'billing_source_version',bill.match_version,'billing_source_sha256',bill.match_sha256,
            'billing_source_status',bill.billing_status,'billing_status',bill.billing_status,
            'effective_cost_basis','MAX','source_kind',CASE WHEN p_bill_generation=1 THEN 'RESERVATION_TERMINAL' ELSE 'BILLING_SOURCE' END,
            'prior_cost_resolution_id',prior_cost.cost_resolution_id,'prior_cost_resolution_version',prior_cost.cost_resolution_version,
            'prior_cost_resolution_sha256',prior_cost.cost_resolution_sha256,'prior_effective_charge_minor',prior_cost.effective_charge_minor,
            'terminal_reservation_charged_minor',reservation.max_hold_minor,'effective_charge_minor',reservation.max_hold_minor,
            'adjustment_minor',0,'created_at',stamp,'cost_knowledge_commit_ordinal',parent.cost_knowledge_commit_ordinal+1));
    target.resolution_bytes:=settlement_bytes;
    target.cost_resolution_sha256:=encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(target)),'hex');
    target.cost_knowledge_manifest_root_sha256:=encode(sha256(dayu_platform.knowledge_cost_manifest_preimage_v1(head,parent,target)),'hex');
    target.cost_knowledge_commit_sha256:=encode(sha256(dayu_platform.knowledge_cost_commit_preimage_v1(head,parent,target)),'hex');
    next_commit:=jsonb_populate_record(NULL::dayu_platform.cost_resolution_knowledge_commits,to_jsonb(target)
        ||jsonb_build_object('invocation_intent_sha256',target.intent_sha256,
            'prior_cost_knowledge_commit_ordinal',parent.cost_knowledge_commit_ordinal,
            'prior_cost_knowledge_manifest_root_sha256',parent.cost_knowledge_manifest_root_sha256,
            'prior_cost_knowledge_commit_sha256',parent.cost_knowledge_commit_sha256));

    IF p_bill_generation=1 THEN
        IF (reservation.state='HOLD_COMMITTED' AND reservation.row_version=0 AND reservation.settled_at IS NULL
            AND reservation.charged_minor=0 AND reservation.released_minor=0
            AND account.state='ACTIVE' AND account.open_hold_minor>=reservation.max_hold_minor
            AND account.effective_committed_minor=account.terminal_charged_minor+account.applied_adjustment_minor
            AND account.effective_committed_minor+account.open_hold_minor<=account.limit_minor
            AND account.row_version<9223372036854775807) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        UPDATE dayu_platform.model_budget_reservations r
        SET state='MAX_CHARGED',charged_minor=reservation.max_hold_minor,released_minor=0,row_version=1,settled_at=stamp
        WHERE (r.tenant_id,r.reservation_id)=(reservation.tenant_id,reservation.reservation_id) AND r IS NOT DISTINCT FROM reservation;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
        effect:=dayu_platform._staged_o32_max_effect_v1(target);
        INSERT INTO dayu_platform.model_budget_effects SELECT (effect).*;
        UPDATE dayu_platform.model_budget_accounts a
        SET open_hold_minor=a.open_hold_minor-reservation.max_hold_minor,
            terminal_charged_minor=a.terminal_charged_minor+reservation.max_hold_minor,
            effective_committed_minor=a.effective_committed_minor+reservation.max_hold_minor,row_version=a.row_version+1
        WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version)
            =(account.tenant_id,account.budget_account_id,account.budget_account_version) AND a IS NOT DISTINCT FROM account;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_COST_RETRY'; END IF;
    END IF;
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

ALTER FUNCTION dayu_platform._check_staged_o32_cost_readback_v1(dayu_platform.model_invocation_cost_resolutions,dayu_platform.cost_resolution_knowledge_heads) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o32_max_effect_v1(dayu_platform.model_invocation_cost_resolutions) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.settle_staged_invocation_cost_v1(uuid,uuid,bigint,character,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._check_staged_o32_cost_readback_v1(dayu_platform.model_invocation_cost_resolutions,dayu_platform.cost_resolution_knowledge_heads),
    dayu_platform._staged_o32_max_effect_v1(dayu_platform.model_invocation_cost_resolutions),
    dayu_platform.settle_staged_invocation_cost_v1(uuid,uuid,bigint,character,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.settle_staged_invocation_cost_v1(uuid,uuid,bigint,character,bigint,character) TO dayu_platform_system_executor;

GRANT SELECT ON dayu_platform.model_budget_accounts,dayu_platform.model_budget_reservations,dayu_platform.model_budget_effects,
    dayu_platform.agent_research_invocations,dayu_platform.provider_bill_matches,dayu_platform.model_invocation_cost_resolutions,
    dayu_platform.cost_resolution_knowledge_commits,dayu_platform.cost_resolution_knowledge_heads TO dayu_platform_function_owner;
GRANT UPDATE (open_hold_minor,terminal_charged_minor,effective_committed_minor,row_version)
    ON dayu_platform.model_budget_accounts TO dayu_platform_function_owner;
GRANT UPDATE (state,charged_minor,released_minor,row_version,settled_at)
    ON dayu_platform.model_budget_reservations TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.agent_research_invocations TO dayu_platform_function_owner;
GRANT UPDATE (created_at) ON dayu_platform.provider_bill_matches,dayu_platform.model_invocation_cost_resolutions
    TO dayu_platform_function_owner;
GRANT INSERT ON dayu_platform.model_budget_effects,dayu_platform.model_invocation_cost_resolutions,
    dayu_platform.cost_resolution_knowledge_commits TO dayu_platform_function_owner;
GRANT UPDATE (head_cost_knowledge_commit_ordinal,head_cost_knowledge_manifest_root_sha256,head_cost_knowledge_commit_sha256,row_version,updated_at)
    ON dayu_platform.cost_resolution_knowledge_heads TO dayu_platform_function_owner;
