-- 原 BUY 写者读取已签发的混合成员。旧配置继续使用原目录身份。
CREATE FUNCTION dayu_shadow_execution._read_mixed_buy_population_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (proposal dayu_platform.trade_proposals,line dayu_platform.trade_proposal_lines,risk dayu_platform.risk_verdicts)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests;
    member dayu_shadow_execution.request_members_v1;
    invalid constant text:='SHADOW_BUY_POPULATION_INVALID';
BEGIN
    SELECT q.* INTO STRICT request_row FROM dayu_shadow_execution.shadow_execution_requests q
    WHERE (q.tenant_id,q.request_id)=(p_tenant,p_request)
      AND q.request_record_sha256=dayu_shadow_execution._request_hash_v1(q);
    member:=dayu_shadow_execution._read_request_member_v1(request_row);
    IF member.side IS DISTINCT FROM 'BUY' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN QUERY SELECT s.proposal,s.line,s.risk
    FROM dayu_platform._read_staged_o27_execution_member_v1(
        p_tenant,request_row.proposal_id,request_row.proposal_version,request_row.proposal_sha256,
        member.proposal_line_ordinal,member.proposal_line_sha256,member.risk_verdict_id,member.verdict_sha256,member.side) s
    WHERE (s.proposal).expected_line_count>1
      AND (((s.line).arm_code IN ('Q0','A1','A2') AND ((s.line).treatment_reason,(s.line).line_disposition)=('BASELINE','ACTIONABLE'))
           OR ((s.line).arm_code IN ('A1','A2') AND ((s.line).treatment_reason,(s.line).line_disposition)=('FALLBACK','FALLBACK')))
      AND (s.risk).verdict='ACCEPT';
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- RC 执行读取已封存的 R21 选择。R21 发布仍使用原 RR 校验与审批。
CREATE FUNCTION dayu_shadow_execution._read_mixed_buy_reference_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (market_artifact_sha256 character,quote_price_minor numeric,quote_event_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    selected record;
    source_input record;
    source_market record;
    member json;
    ref json;
    quote json;
    invalid constant text:='SHADOW_MARKET_REFERENCE_MISMATCH';
BEGIN
    SELECT u AS unit_row,b.reference_price_minor,security.currency,l.baseline_line_ordinal,
           batch.baseline_input_artifact_id,batch.baseline_input_artifact_version,batch.baseline_input_artifact_content_sha256
    INTO STRICT selected
    FROM dayu_shadow_execution._read_mixed_buy_population_v1(p_tenant,p_request) m
    CROSS JOIN LATERAL (SELECT (m.line).*) l
    JOIN dayu_platform.quant_experiment_units u USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
    JOIN dayu_platform.baseline_allocation_batches batch USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,baseline_allocation_batch_id,baseline_version,baseline_sha256)
    JOIN dayu_platform.baseline_allocation_lines b
      ON (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256,b.line_ordinal,b.line_sha256)
       = (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,l.baseline_line_ordinal,l.baseline_line_sha256)
    JOIN dayu_platform.securities security ON security.id=l.security_id
    WHERE batch.state='SEALED' AND batch.baseline_input_artifact_content_sha256=(m.risk).portfolio_snapshot_sha256
      AND b.lot_size=(m.risk).lot_size AND b.reference_price_minor>0;
    SELECT * INTO STRICT source_input FROM dayu_platform._read_staged_o27_retained_v1(
        p_tenant,selected.baseline_input_artifact_id,selected.baseline_input_artifact_version,
        selected.baseline_input_artifact_content_sha256,'investment.baseline-input-snapshot');
    member:=source_input.document->'units'->selected.baseline_line_ordinal;
    ref:=member->'reference'->'value';
    IF (member->>'ordinal'=(selected.unit_row).unit_ordinal::text
        AND (member->'unit')::jsonb=dayu_platform._encode_o16_opening_physical_row_v1(12,to_json(selected.unit_row))::jsonb
        AND member->'reference'->>'kind'='VALUE' AND ref->>'security_id'=(selected.unit_row).security_id::text
        AND ref->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT source_market FROM dayu_platform._read_staged_o27_retained_v1(
        p_tenant,(ref->'source'->>'artifact_id')::uuid,(ref->'source'->>'artifact_version')::bigint,
        (ref->'source'->>'artifact_content_sha256')::character(64),'investment.market-price-input');
    SELECT q.value INTO STRICT quote FROM json_array_elements(source_market.document->'quotes') q
    WHERE q.value->>'ordinal'=ref->>'record_ordinal' AND q.value->>'security_id'=ref->>'security_id'
      AND q.value->>'purpose'=ref->>'purpose';
    IF (source_market.identity::jsonb=(ref->'source')::jsonb
        AND (quote->>'price_minor')::numeric=selected.reference_price_minor
        AND quote->'currency_unit'->>'currency'=selected.currency::text
        AND (quote->>'event_at')::timestamptz IS NOT NULL) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN QUERY SELECT (source_market.identity->>'artifact_content_sha256')::character(64),
                        selected.reference_price_minor,(quote->>'event_at')::timestamptz;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 复核风险作出时的现金、持仓、对象观察和原 Q15 前像。调用方已取得原资源锁。
CREATE FUNCTION dayu_shadow_execution._assert_mixed_buy_opening_v1(p_risk dayu_platform.risk_verdicts)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $body$
DECLARE
    baseline dayu_platform.baseline_allocation_batches;
    input record;
    capture record;
    ref json;
    prior json;
    physical record;
    invalid constant text:='SHADOW_MIXED_BUY_OPENING_STALE';
BEGIN
    SELECT b.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256,b.baseline_input_artifact_content_sha256)
        =(p_risk.tenant_id,p_risk.baseline_allocation_batch_id,p_risk.baseline_version,p_risk.baseline_sha256,p_risk.portfolio_snapshot_sha256)
      AND b.state='SEALED' AND b.expected_line_count>1;
    SELECT * INTO STRICT input FROM dayu_platform._read_staged_o27_retained_v1(
        baseline.tenant_id,baseline.baseline_input_artifact_id,baseline.baseline_input_artifact_version,
        baseline.baseline_input_artifact_content_sha256,'investment.baseline-input-snapshot');
    ref:=input.document->'own_economic_capture';
    SELECT * INTO STRICT capture FROM dayu_platform._read_staged_o27_retained_v1(
        baseline.tenant_id,(ref->>'artifact_id')::uuid,(ref->>'artifact_version')::bigint,
        (ref->>'artifact_content_sha256')::character(64),'investment.own-economic-capture');
    IF capture.identity::jsonb IS DISTINCT FROM ref::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    prior:=capture.document->'economic_commits'->1;
    -- 本语句共享一个 MVCC 快照，原调用方持有 Q15、Q16 和全部 Q17 锁。
    SELECT dayu_platform._encode_o16_opening_physical_row_v1(15,to_json(p)) AS head,
           dayu_platform._o16_opening_rowset_v1(16,ARRAY(
               SELECT dayu_platform._encode_o16_opening_physical_row_v1(16,to_json(c))
               FROM dayu_platform.shadow_cash_accounts c
               WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version)=(p.tenant_id,p.portfolio_id,p.portfolio_version)
               ORDER BY c.cash_account_id)) AS cash,
           dayu_platform._o16_opening_rowset_v1(17,ARRAY(
               SELECT dayu_platform._encode_o16_opening_physical_row_v1(17,to_json(l))
               FROM dayu_platform.shadow_position_lots l
               WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version)=(p.tenant_id,p.portfolio_id,p.portfolio_version)
               ORDER BY l.lot_id)) AS lots,
           dayu_platform._o16_opening_rowset_v1(19,ARRAY(
               SELECT dayu_platform._encode_o16_opening_physical_row_v1(19,to_json(t))
               FROM dayu_platform.shadow_ledger_transactions t
               WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version)=(p.tenant_id,p.portfolio_id,p.portfolio_version)
               ORDER BY t.economic_transaction_ordinal)) AS transactions,
           dayu_platform._o16_opening_rowset_v1(20,ARRAY(
               SELECT dayu_platform._encode_o16_opening_physical_row_v1(20,to_json(x))
               FROM dayu_platform.shadow_ledger_transactions t
               JOIN dayu_platform.shadow_ledger_postings x USING (tenant_id,ledger_transaction_id,transaction_version)
               WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version)=(p.tenant_id,p.portfolio_id,p.portfolio_version)
               ORDER BY t.economic_transaction_ordinal,x.posting_ordinal)) AS postings,
           dayu_platform._o16_opening_rowset_v1(74,ARRAY(
               SELECT dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(r))
               FROM dayu_platform.shadow_projection_receipts r
               WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version)=(p.tenant_id,p.portfolio_id,p.portfolio_version)
               ORDER BY r.projection_receipt_id,r.projection_receipt_version)) AS receipts
    INTO STRICT physical
    FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256,p.state,p.head_economic_commit_ordinal)
        =(baseline.tenant_id,baseline.portfolio_id,baseline.portfolio_version,baseline.portfolio_sha256,'OPEN',1);
    IF ROW(physical.head::jsonb,physical.cash::jsonb,physical.lots::jsonb,physical.transactions::jsonb,
           physical.postings::jsonb,physical.receipts::jsonb)
       IS DISTINCT FROM ROW((capture.document->'economic_head')::jsonb,(capture.document->'cash_accounts')::jsonb,
           (capture.document->'position_lots')::jsonb,(prior->'transactions')::jsonb,(prior->'postings')::jsonb,
           (capture.document->'projection_receipts')::jsonb) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_mixed_buy_reference_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_mixed_buy_population_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_mixed_buy_opening_v1(dayu_platform.risk_verdicts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_mixed_buy_reference_v1(uuid,uuid),
    dayu_shadow_execution._read_mixed_buy_population_v1(uuid,uuid),
    dayu_shadow_execution._assert_mixed_buy_opening_v1(dayu_platform.risk_verdicts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

DO $install$
DECLARE
    item record;
    edit jsonb;
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    registry pg_proc%ROWTYPE;
    successor text;
    definition text;
    before_text text;
    after_text text;
    legacy_rows text:='';
    successor_hashes jsonb:='{}';
    registrar_anchor constant text:=E'    VALUES\n';
    registrar_sig constant text:='dayu_shadow_execution._sell_t0_legacy_routines_v1()';
    old_sell_profile text;
    invalid constant text:='SHADOW_MIXED_BUY_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role')<>'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT registry FROM pg_proc WHERE oid=to_regprocedure(registrar_sig);
    IF encode(sha256(convert_to(registry.prosrc,'UTF8')),'hex')
       IS DISTINCT FROM '36de239cd32930b335406d80c32951e2025b5b24661952ac2544289a3116fe39'
       OR length(registry.prosrc)-length(replace(registry.prosrc,registrar_anchor,''))<>length(registrar_anchor) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=registrar_sig;
    END IF;
    old_sell_profile:=dayu_shadow_execution._verify_sell_t0_deployment_v1();
    PERFORM dayu_shadow_execution._verify_buy_combined_deployment_v1();

    FOR item IN SELECT * FROM (VALUES
        (1,'dayu_shadow_execution._read_single_buy_population_v1(uuid,uuid)',
         '6c88c58ddae3a16392865c73de4988e990be1849d9fac1cdcb4d2c9a3e2fe0db',
         jsonb_build_array(jsonb_build_array($before$    RETURN QUERY
    SELECT p, l, v$before$,$after$    IF EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
               WHERE (b.tenant_id,b.request_id)=(p_tenant,p_request)) THEN
        RETURN QUERY SELECT m.* FROM dayu_shadow_execution._read_mixed_buy_population_v1(p_tenant,p_request) m;
        RETURN;
    END IF;
    RETURN QUERY
    SELECT p, l, v$after$))),
        (2,'dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(uuid,uuid)',
         '8c70039abcb7646e88942ae15a9cc95db3f0e1d49e81118312f9b8b7c13ed21a',
         jsonb_build_array(
             jsonb_build_array($before$l.arm_code='Q0' AND b.state='SEALED' AND b.expected_line_count=1$before$,
                 $after$l.arm_code IN ('Q0','A1','A2') AND b.state='SEALED'
        AND b.expected_line_count=(pop.proposal).expected_line_count$after$),
             jsonb_build_array($before$      AND t.ineligible_reason IS NULL AND t.treatment_reason='BASELINE' AND l.treatment_reason='BASELINE'
      AND t.fallback_marker IS NULL AND t.closed_reason IS NULL$before$,$after$      AND t.ineligible_reason IS NULL AND t.closed_reason IS NULL
      AND t.treatment_reason=l.treatment_reason
      AND ((l.arm_code IN ('Q0','A1','A2') AND (l.treatment_reason,l.line_disposition)=('BASELINE','ACTIONABLE')
            AND t.fallback_marker IS NULL)
           OR l.arm_code IN ('A1','A2') AND (l.treatment_reason,l.line_disposition)=('FALLBACK','FALLBACK')
              AND t.fallback_marker=t.evidence_state)$after$),
             jsonb_build_array($before$      AND t.primary_invocation_id IS NULL AND t.primary_invocation_version IS NULL AND t.primary_intent_sha256 IS NULL
      AND t.assessment_execution_evidence_id IS NULL AND t.evidence_version IS NULL AND t.evidence_sha256 IS NULL
      AND t.evidence_state IS NULL AND t.consumption_disposition IS NULL
      AND t.assessment_present IS NULL AND t.assessment_state IS NULL AND t.assessment_ref_sha256 IS NULL
      AND t.a1_binding_id IS NULL AND t.a1_binding_sha256 IS NULL
      AND t.a2_binding_id IS NULL AND t.a2_binding_sha256 IS NULL$before$,$after$      AND ((l.arm_code='Q0'
        AND num_nonnulls(t.a2_binding_id,t.a2_binding_sha256)=0
        AND t.primary_invocation_id IS NULL AND t.primary_invocation_version IS NULL AND t.primary_intent_sha256 IS NULL
        AND t.assessment_execution_evidence_id IS NULL AND t.evidence_version IS NULL AND t.evidence_sha256 IS NULL
        AND t.evidence_state IS NULL AND t.consumption_disposition IS NULL
        AND t.assessment_present IS NULL AND t.assessment_state IS NULL AND t.assessment_ref_sha256 IS NULL
        AND t.a1_binding_id IS NULL AND t.a1_binding_sha256 IS NULL)
        OR (l.arm_code IN ('A1','A2') AND b.expected_line_count>1
            AND CASE l.arm_code
                WHEN 'A1' THEN num_nonnulls(t.a1_binding_id,t.a1_binding_sha256)=2
                           AND num_nonnulls(t.a2_binding_id,t.a2_binding_sha256)=0
                WHEN 'A2' THEN num_nonnulls(t.a2_binding_id,t.a2_binding_sha256)=2
                           AND num_nonnulls(t.a1_binding_id,t.a1_binding_sha256)=0
                ELSE false END
            AND t.consumption_disposition='USABLE'
            AND ((t.treatment_reason,t.evidence_state,t.assessment_present,t.assessment_state)
                    IN (('BASELINE','VALIDATED',true,'SEALED'),('FALLBACK','ABSTAINED',true,'SEALED'))
                OR (t.treatment_reason='FALLBACK' AND t.evidence_state IN ('OUTPUT_REJECTED','NO_USABLE_RESULT')
                    AND t.assessment_present=false AND t.assessment_state IS NULL))
            AND num_nonnulls(t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256,
                             t.primary_invocation_id,t.primary_invocation_version,t.primary_intent_sha256,
                             t.assessment_ref_sha256)=7))$after$))),
        (3,'dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,uuid)',
         '32d991f7965d1ae614d06180eb574e159dc338e10cd58656423e0212ec87e909',
         jsonb_build_array(jsonb_build_array($before$ AND p.expected_line_count=1
      AND l.line_ordinal=0 AND l.line_disposition='ACTIONABLE'$before$,$after$
      AND ((l.arm_code IN ('Q0','A1') AND l.line_disposition='ACTIONABLE')
           OR (p.expected_line_count>1 AND l.arm_code='A2'
               AND (l.treatment_reason,l.line_disposition)=('BASELINE','ACTIONABLE'))
           OR p.expected_line_count>1 AND l.arm_code IN ('A1','A2')
              AND (l.line_disposition,l.treatment_reason)=('FALLBACK','FALLBACK'))$after$),
             jsonb_build_array($before$      AND NOT EXISTS (
          SELECT 1 FROM dayu_platform.trade_proposal_lines AS extra
          WHERE (extra.tenant_id,extra.proposal_id,extra.proposal_version)
              = (l.tenant_id,l.proposal_id,l.proposal_version) AND extra.line_ordinal<>l.line_ordinal
      );$before$,$after$      AND ((p.expected_line_count=1 AND l.line_ordinal=0 AND NOT EXISTS (
          SELECT 1 FROM dayu_platform.trade_proposal_lines AS extra
          WHERE (extra.tenant_id,extra.proposal_id,extra.proposal_version)
              = (l.tenant_id,l.proposal_id,l.proposal_version) AND extra.line_ordinal<>l.line_ordinal
      )) OR (p.expected_line_count>1 AND EXISTS (
          SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
          WHERE (b.tenant_id,b.proposal_line_ordinal,b.proposal_line_sha256,b.risk_verdict_id,b.verdict_sha256,b.side)
              =(l.tenant_id,l.line_ordinal,l.line_sha256,r.risk_verdict_id,r.verdict_sha256,'BUY')
      )));$after$))),
        (4,'dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(uuid,uuid,uuid,uuid,bigint)',
         '119a8e5fd484760be77babdebb294ae6545db1ab9740d7730a5519c6183020f7',
         jsonb_build_array(jsonb_build_array('b.expected_line_count=1','b.expected_line_count=(pop.proposal).expected_line_count'),
             jsonb_build_array($before$OR (simulation_wire->'market'->'artifact'->>'artifact_content_sha256',
           (simulation_wire->'market'->'quote'->>'price_minor')::numeric,
           dayu_platform.knowledge_timestamp_json_v1((simulation_wire->'market'->'quote'->>'event_at')::timestamptz)::json #>> '{}')
          IS DISTINCT FROM (reserve_wire->'market'->>'artifact_sha256',
                            (reserve_wire->'market'->>'price_minor')::numeric,reserve_wire->'market'->>'event_at')$before$,$after$OR (CASE WHEN (source.proposal).expected_line_count>1 THEN
           ((simulation_wire->'market'->'quote'->>'price_minor')::numeric
                BETWEEN 1 AND (reserve_wire->'market'->>'upper_price_minor')::numeric
            AND (dayu_platform.knowledge_timestamp_json_v1(
                (simulation_wire->'market'->'quote'->>'event_at')::timestamptz)::json #>> '{}')::bigint
                >=(reserve_wire->'market'->>'event_at')::bigint) IS NOT TRUE
          ELSE (simulation_wire->'market'->'artifact'->>'artifact_content_sha256',
           (simulation_wire->'market'->'quote'->>'price_minor')::numeric,
           dayu_platform.knowledge_timestamp_json_v1((simulation_wire->'market'->'quote'->>'event_at')::timestamptz)::json #>> '{}')
          IS DISTINCT FROM (reserve_wire->'market'->>'artifact_sha256',
                            (reserve_wire->'market'->>'price_minor')::numeric,reserve_wire->'market'->>'event_at')
          END)$after$))),
        (5,'dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots[],character,uuid,numeric,timestamp with time zone)',
         'e61ef3f9de1ee0c67a0aa7ba8bf8a6a4a215883a146976c2deec123def1d52a2',
         jsonb_build_array(jsonb_build_array($before$p_line.line_ordinal=0 AND p_line.line_disposition='ACTIONABLE'$before$,
            $after$p_line.line_ordinal>=0 AND ((p_line.arm_code IN ('Q0','A1') AND p_line.line_disposition='ACTIONABLE')
            OR (p_line.arm_code='A2' AND (p_line.treatment_reason,p_line.line_disposition)=('BASELINE','ACTIONABLE'))
            OR (p_line.arm_code IN ('A1','A2') AND (p_line.line_disposition,p_line.treatment_reason)=('FALLBACK','FALLBACK')))$after$))),
        (6,'dayu_shadow_execution._capture_locked_buy_admission_v1(uuid,uuid,uuid,uuid,bigint)',
         'a69f50117e989765a977569a4c40680f4b833ba3fbbdd2e92d597b750f10f474',
         jsonb_build_array(jsonb_build_array('    reserve_plan:=pg_catalog.row_to_json(planned);',$after$    IF (observed.proposal).expected_line_count>1 THEN
        PERFORM dayu_shadow_execution._assert_mixed_buy_opening_v1(observed.risk);
    END IF;
    reserve_plan:=pg_catalog.row_to_json(planned);$after$))),
        (0,'dayu_shadow_execution._check_buy_market_reference_v1(uuid,uuid)',
         'c647d5e0b16b28910a7250f901fdfc43226ce965ac21bf031d2604936e183564',
         jsonb_build_array(jsonb_build_array($before$    SELECT a.artifact_content_sha256,$before$,$after$    IF EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
               WHERE (b.tenant_id,b.request_id)=(p_tenant,p_request)) THEN
        RETURN QUERY SELECT r.* FROM dayu_shadow_execution._read_mixed_buy_reference_v1(p_tenant,p_request) r;
        RETURN;
    END IF;
    SELECT a.artifact_content_sha256,$after$))),
        (7,'dayu_shadow_execution._verify_sell_t0_deployment_v1()',
         '08cf06d3e2a8c57d932842e468733bb9d03956d1dfeb98d60418c323698db35f',
         jsonb_build_array(jsonb_build_array('pg_get_functiondef(p.oid),pg_get_userbyid(p.proowner)',$after$CASE WHEN n.nspname='dayu_shadow_execution' AND p.proname IN ('execute_request_v1','_sell_t0_legacy_routines_v1')
                   THEN dayu_shadow_execution._mixed_buy_prior_route_definition_v1(p.oid)
                   WHEN n.nspname='dayu_shadow_execution' AND p.proname IN (
                   '_verify_sell_t0_deployment_v1','_dispatch_deployed_sell_t0_v1')
                   THEN (SELECT d.definition FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d)
                   ELSE pg_get_functiondef(p.oid) END,pg_get_userbyid(p.proowner)$after$))),
        (8,'dayu_shadow_execution._dispatch_deployed_sell_t0_v1(uuid,uuid,uuid,uuid,bigint)',
         'c3db2685bdaaa2301d874acb67516b93ca0a6455edcde513bbdb9606c6b41d45',
         jsonb_build_array(jsonb_build_array($before$    legacy_profile:=dayu_shadow_execution._verify_sell_admission_deployment_v1();$before$,$after$    IF config.producer_body_sha256::text IN (
        '11929544f27bf6f21cabe06c7926109f28b272c507ca3a091d130a4388474290',
        '7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517')
       AND EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
                   WHERE (b.tenant_id,b.request_id)=(p_tenant,p_request)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_POPULATION_INVALID';
    END IF;
    legacy_profile:=dayu_shadow_execution._verify_sell_admission_deployment_v1();$after$),
         jsonb_build_array($before$        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1$before$,$after$        IF NOT EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
                        WHERE (b.tenant_id,b.request_id,b.side)=(p_tenant,p_request,'BUY'))
           OR config.producer_body_sha256::text IS DISTINCT FROM dayu_shadow_execution._verify_mixed_buy_deployment_v1() THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        RETURN dayu_shadow_execution._execute_locked_buy_admission_fill_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    END IF;
    RETURN dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1$after$))),
        (10,'dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,bigint)',
         'd753fad968a69d53e110b43f7022a4f2398d1f73b0035ce40e2289596725770c',
         jsonb_build_array(
             jsonb_build_array($before$    source_line dayu_platform.trade_proposal_lines%ROWTYPE;$before$,$after$    source_line dayu_platform.trade_proposal_lines%ROWTYPE;
    source_treatment dayu_platform.treatment_lines%ROWTYPE;$after$),
             jsonb_build_array($before$    window_id:=source.execution_window_id;$before$,$after$    window_id:=source.execution_window_id;
    -- 来源字节的第四项是完整 Q65。锁后重算并逐字节比较同一来源。
    source_treatment:=pg_catalog.json_populate_record(NULL::dayu_platform.treatment_lines,source.source_bytes::json->3);$after$),
             jsonb_build_array($before$    expected.supersession_version:=0;$before$,$after$    expected.supersession_version:=0;
    expected.assessment_execution_evidence_id:=source_treatment.assessment_execution_evidence_id;
    expected.evidence_version:=source_treatment.evidence_version;
    expected.evidence_sha256:=source_treatment.evidence_sha256;$after$),
             jsonb_build_array($before$        state,supersession_version,checkpoint_sha256,row_version,created_at$before$,$after$        assessment_execution_evidence_id,evidence_version,evidence_sha256,
        state,supersession_version,checkpoint_sha256,row_version,created_at$after$),
             jsonb_build_array($before$        expected.execution_window_id,expected.checkpoint_id,expected.checkpoint_version,expected.state,$before$,$after$        expected.execution_window_id,expected.checkpoint_id,expected.checkpoint_version,
        expected.assessment_execution_evidence_id,expected.evidence_version,expected.evidence_sha256,expected.state,$after$),
             jsonb_build_array($before$    END IF;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF before_row$before$,$after$    END IF;
    expected.consumption_disposition:=CASE WHEN expected.row_version>0 THEN source_treatment.consumption_disposition END;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF before_row$after$),
             jsonb_build_array($before$    -- C_FIRST_TREATMENT。Q0 无 consumption，保留原初始列及 owner 时钟。$before$,$after$    -- C_FIRST_TREATMENT 保留 Q65 已验证的消费结论和原 owner 时钟。
    expected.consumption_disposition:=source_treatment.consumption_disposition;$after$),
             jsonb_build_array($before$    SET state=expected.state,row_version=expected.row_version,checkpoint_sha256=expected.checkpoint_sha256$before$,$after$    SET state=expected.state,row_version=expected.row_version,checkpoint_sha256=expected.checkpoint_sha256,
        consumption_disposition=expected.consumption_disposition$after$))),
        (11,'dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)',
         '156801b2712c5408aa7f62d775d9c18fd49e4554ee8aed0ec3713e1268b57a45',
         jsonb_build_array(
             jsonb_build_array($before$(plan.line).arm_code='Q0'$before$,$after$(plan.line).arm_code IN ('Q0','A1','A2')$after$))),
        (12,'dayu_shadow_execution._plan_buy_fill_native_leaves_v1(dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,pg_catalog.bpchar,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.bpchar,pg_catalog.bpchar,pg_catalog.date,pg_catalog.timestamptz)',
         '9a42661667ab9017ea8e8e437bff19c2ee70a611de1ddff27defd977f6223205',
         jsonb_build_array(
             jsonb_build_array($before$p_order.arm_code='Q0'$before$,$after$p_order.arm_code IN ('Q0','A1','A2')$after$))),
        (13,'dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints)',
         '0d219b925931439930bbd8564f6f6283cf4d16a44a791041556e6ea4755832ad',
         jsonb_build_array(
             jsonb_build_array($before$p_effect.arm_code='Q0'$before$,$after$p_effect.arm_code IN ('Q0','A1','A2')$after$),
             jsonb_build_array($before$           AND p_before.closed_at IS NULL AND p_before.failure_code IS NULL$before$,$after$           AND ((p_before.arm_code='Q0' AND p_before.consumption_disposition IS NULL)
             OR (p_before.arm_code IN ('A1','A2') AND p_before.consumption_disposition='USABLE'
                 AND num_nonnulls(p_before.assessment_execution_evidence_id,p_before.evidence_version,p_before.evidence_sha256)=3))
           AND p_before.closed_at IS NULL AND p_before.failure_code IS NULL$after$))),
        (14,'dayu_shadow_execution._buy_fill_transition_order_child_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform._shadow_order_events,dayu_platform.shadow_fills)',
         '473295b814c05885949eefea0660d6330ded7ab1d46cf2f383ed6a2877135a7f',
         jsonb_build_array(
             jsonb_build_array($before$p_effect.arm_code='Q0'$before$,$after$p_effect.arm_code IN ('Q0','A1','A2')$after$))),
        (15,'dayu_shadow_execution._plan_buy_fill_state_roots_v1(dayu_platform.execution_effect_bundles,dayu_platform._shadow_cash_accounts,dayu_platform._shadow_position_lots,dayu_platform.shadow_reservations,dayu_platform.shadow_position_lots,pg_catalog.numeric,pg_catalog.numeric,pg_catalog.int4)',
         '985d11c43b701389cec9e31f1a5983d271e8eead8e9f9b00d764b57ba78a909f',
         jsonb_build_array(
             jsonb_build_array($before$p_effect.arm_code='Q0'$before$,$after$p_effect.arm_code IN ('Q0','A1','A2')$after$))),
        (16,'dayu_shadow_execution._plan_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations)',
         '25bafebc73329ecd32a898f0abb9fce4e7cd73fe1e7518d672d84d6dcf5a27d2',
         jsonb_build_array(
             jsonb_build_array($before$p_effect.arm_code='Q0'$before$,$after$p_effect.arm_code IN ('Q0','A1','A2')$after$))),
        (9,'dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)',
         'e3d33e467295e847467d8e2e31ab5a50e4388383a9b9a96dce4da8be52c29c77',
         jsonb_build_array(
             jsonb_build_array('c3db2685bdaaa2301d874acb67516b93ca0a6455edcde513bbdb9606c6b41d45',8),
             jsonb_build_array('08cf06d3e2a8c57d932842e468733bb9d03956d1dfeb98d60418c323698db35f',7),
             jsonb_build_array('36de239cd32930b335406d80c32951e2025b5b24661952ac2544289a3116fe39',0)))
    ) entries(sequence,signature,predecessor,edits) ORDER BY (sequence=9),sequence
    LOOP
        IF item.sequence=9 THEN
            successor:=replace(registry.prosrc,registrar_anchor,registrar_anchor||legacy_rows);
            INSERT INTO dayu_shadow_execution.sell_t0_legacy_source_v1(signature,source)
            VALUES(registrar_sig,registry.prosrc);
            EXECUTE replace(pg_get_functiondef(registry.oid),registry.prosrc,successor);
            successor_hashes:=successor_hashes||jsonb_build_object('0',encode(sha256(convert_to(successor,'UTF8')),'hex'));
        END IF;
        SELECT * INTO original FROM pg_proc WHERE oid=to_regprocedure(item.signature);
        IF NOT FOUND OR original.proowner<>'dayu_platform_function_owner'::regrole
           OR encode(sha256(convert_to(original.prosrc,'UTF8')),'hex') IS DISTINCT FROM item.predecessor THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
        successor:=original.prosrc;
        FOR edit IN SELECT value FROM jsonb_array_elements(item.edits) LOOP
            before_text:=edit->>0;
            after_text:=CASE jsonb_typeof(edit->1) WHEN 'number' THEN successor_hashes->>(edit->>1)
                        ELSE edit->>1 END;
            IF after_text IS NULL OR length(successor)-length(replace(successor,before_text,''))<>length(before_text) THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
            END IF;
            successor:=replace(successor,before_text,after_text);
        END LOOP;
        definition:=pg_get_functiondef(original.oid);
        IF length(definition)-length(replace(definition,original.prosrc,''))<>length(original.prosrc) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
        successor_hashes:=successor_hashes||jsonb_build_object(item.sequence::text,encode(sha256(convert_to(successor,'UTF8')),'hex'));
        IF item.sequence<>9 THEN
            legacy_rows:=legacy_rows||format('        (%L,%L,%L),%s',item.signature,item.predecessor,
                successor_hashes->>item.sequence::text,chr(10));
        END IF;
        INSERT INTO dayu_shadow_execution.sell_t0_legacy_source_v1(signature,source) VALUES(item.signature,original.prosrc);
        EXECUTE replace(definition,original.prosrc,successor);
        SELECT * INTO STRICT installed FROM pg_proc WHERE oid=original.oid;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
    END LOOP;
    -- 原入口校验注册器本身。以独立描述符验证入口后继，避免两个摘要相互引用。
    EXECUTE replace(replace($function$
CREATE FUNCTION dayu_shadow_execution._mixed_buy_prior_route_definition_v1(p_oid oid)
RETURNS text LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    actual pg_proc%ROWTYPE;
    prior text;
    definition text;
    routine_signature text;
    expected_live text;
    expected_prior text;
BEGIN
    IF p_oid='dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure THEN
        routine_signature:='dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)';
        expected_live:='@SUCCESSOR@';
        expected_prior:='e3d33e467295e847467d8e2e31ab5a50e4388383a9b9a96dce4da8be52c29c77';
    ELSIF p_oid='dayu_shadow_execution._sell_t0_legacy_routines_v1()'::regprocedure THEN
        routine_signature:='dayu_shadow_execution._sell_t0_legacy_routines_v1()';
        expected_live:='@REGISTRY@';
        expected_prior:='36de239cd32930b335406d80c32951e2025b5b24661952ac2544289a3116fe39';
    ELSE
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_MIXED_BUY_INSTALL_CONFLICT';
    END IF;
    SELECT p.* INTO STRICT actual FROM pg_proc p WHERE p.oid=p_oid;
    SELECT r.source INTO STRICT prior FROM dayu_shadow_execution.sell_t0_legacy_source_v1 r WHERE r.signature=routine_signature;
    definition:=pg_get_functiondef(p_oid);
    IF encode(sha256(convert_to(actual.prosrc,'UTF8')),'hex')<>expected_live
       OR encode(sha256(convert_to(prior,'UTF8')),'hex')<>expected_prior
       OR length(definition)-length(replace(definition,actual.prosrc,''))<>length(actual.prosrc) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_MIXED_BUY_INSTALL_CONFLICT';
    END IF;
    RETURN replace(definition,actual.prosrc,prior);
END;
$body$
$function$,'@SUCCESSOR@',successor_hashes->>'9'),'@REGISTRY@',successor_hashes->>'0');
    ALTER FUNCTION dayu_shadow_execution._mixed_buy_prior_route_definition_v1(oid) OWNER TO dayu_platform_function_owner;
    REVOKE ALL ON FUNCTION dayu_shadow_execution._mixed_buy_prior_route_definition_v1(oid)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

    IF dayu_shadow_execution._verify_sell_t0_deployment_v1() IS DISTINCT FROM old_sell_profile THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='prior SELL profile';
    END IF;
    PERFORM dayu_shadow_execution._verify_buy_combined_deployment_v1();
END;
$install$;

CREATE FUNCTION dayu_shadow_execution._verify_mixed_buy_deployment_v1()
RETURNS text LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
    SELECT encode(sha256(convert_to(jsonb_build_array('DAYU_SHADOW_MIXED_BUY_DEPLOYMENT_V1',
        dayu_shadow_execution._verify_buy_combined_deployment_v1(),
        dayu_shadow_execution._verify_sell_t0_deployment_v1(),
        jsonb_agg(jsonb_build_array(e.signature,pg_get_functiondef(p.oid),pg_get_userbyid(p.proowner),p.proacl::text)
                  ORDER BY e.signature COLLATE "C"))::text,'UTF8')),'hex')
    FROM (
        SELECT signature FROM dayu_shadow_execution._sell_t0_legacy_routines_v1()
        UNION ALL VALUES
            ('dayu_shadow_execution._read_mixed_buy_population_v1(uuid,uuid)'),
            ('dayu_shadow_execution._read_mixed_buy_reference_v1(uuid,uuid)'),
            ('dayu_platform._o16_opening_rowset_v1(integer,json[])'),
            ('dayu_platform._encode_o16_opening_physical_row_v1(integer,json)'),
            ('dayu_shadow_execution._assert_mixed_buy_opening_v1(dayu_platform.risk_verdicts)'),
            ('dayu_shadow_execution._verify_mixed_buy_deployment_v1()'),
            ('dayu_shadow_execution._mixed_buy_prior_route_definition_v1(oid)')
    ) e JOIN pg_proc p ON p.oid=to_regprocedure(e.signature);
$body$;

ALTER FUNCTION dayu_shadow_execution._verify_mixed_buy_deployment_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_mixed_buy_deployment_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
