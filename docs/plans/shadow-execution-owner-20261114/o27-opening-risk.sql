-- 隔离首开仓风险写入。Q42 只承接完整、已封存的 C13 提案人口。
GRANT SELECT,INSERT ON dayu_platform.risk_verdicts TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._read_staged_o27_retained_v1(
    p_tenant uuid,p_artifact uuid,p_version bigint,p_sha character,p_schema text
) RETURNS TABLE (identity json,document json,raw_bytes bytea)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    row dayu_platform.quant_artifacts%ROWTYPE;
    receipt json;
    refs json[];
    invalid constant text:='O27_RISK_SOURCE_INVALID';
BEGIN
    SELECT a.* INTO STRICT row FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
        =(p_tenant,p_artifact,p_version,p_sha)
      AND (a.schema_name,a.schema_version,a.state,a.row_version,a.media_type,a.content_mode)
        =(p_schema,1,'SEALED',2,'application/json','INLINE');
    identity:=json_build_object('tenant_id',row.tenant_id,'artifact_id',row.artifact_id,'artifact_version',row.artifact_version,
        'artifact_content_sha256',row.artifact_content_sha256,'schema_name',row.schema_name,'schema_version',row.schema_version,
        'state',row.state,'producer_receipt_schema_name',row.producer_receipt_schema_name,
        'producer_receipt_schema_version',row.producer_receipt_schema_version,'producer_receipt_sha256',row.producer_receipt_sha256);
    raw_bytes:=row.inline_bytes;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object('source',identity,
        'producer_receipt_bytes_hex',encode(row.producer_receipt_bytes,'hex'),'content_mode','INLINE','media_type','application/json'));
    refs:=ARRAY(SELECT value FROM json_array_elements(document->'sources'->'sources') WITH ORDINALITY j ORDER BY j.ordinality);
    IF receipt->'source_refs' IS NULL OR (receipt->'source_refs')::jsonb IS DISTINCT FROM to_jsonb(refs)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(identity,document,'INLINE',NULL,refs)
              IS DISTINCT FROM row.artifact_content_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 这里只比对当前账本。历史幂等回显使用已封存的首次输入。
CREATE FUNCTION dayu_platform._assert_staged_o27_opening_current_v1(
    p_baseline dayu_platform.baseline_allocation_batches,p_policy dayu_platform.quant_policy_snapshots,p_capture json
) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    current_capture json;
BEGIN
    SELECT c.capture_document INTO STRICT current_capture
    FROM dayu_platform._capture_o16_portfolio_opening_physical_v1(
        p_baseline.tenant_id,p_baseline.experiment_id,p_baseline.experiment_version,p_baseline.experiment_config_sha256,
        p_baseline.arm_id,p_baseline.arm_code,p_baseline.portfolio_id,p_baseline.portfolio_version,p_baseline.portfolio_sha256,p_policy) c;
    IF current_capture::jsonb-'captured_at' IS DISTINCT FROM p_capture::jsonb-'captured_at' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O27_RISK_SNAPSHOT_DRIFT';
    END IF;
EXCEPTION WHEN check_violation OR no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O27_RISK_SNAPSHOT_DRIFT';
END;
$body$;

-- 先核验原始已可行的 Q23 上限，再将 proposal 目标限制在同一预计现金和整手范围。
-- 卖出只消费源捕获里已结算的单批次数量及分配给这一行的费用现金。
CREATE FUNCTION dayu_platform._bound_staged_o27_opening_v1(
    p_line dayu_platform.trade_proposal_lines,p_baseline dayu_platform.baseline_allocation_lines,
    p_policy dayu_platform.quant_policy_snapshots,p_limits json,p_sellable numeric
) RETURNS TABLE (accepted_target numeric,verdict text,reason text)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $body$
DECLARE
    current_qty numeric:=p_line.current_quantity;
    requested numeric:=p_line.proposed_target_quantity;
    candidate numeric;
    cash_cap numeric:=p_baseline.required_cash_minor;
    baseline_calc record;
    result record;
    invalid constant text:='O27_RISK_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._rr_t_unitexecutionlimitsv1_c827c97c(p_limits);
    IF (p_line.line_disposition IN ('ACTIONABLE','FALLBACK') AND p_baseline.eligibility_disposition='ELIGIBLE'
        AND requested BETWEEN least(current_qty,p_baseline.baseline_target_quantity)
                          AND greatest(current_qty,p_baseline.baseline_target_quantity)
        AND p_line.baseline_target_quantity=p_baseline.baseline_target_quantity
        AND current_qty=p_baseline.current_quantity
        AND p_baseline.lot_size>0 AND mod(requested-current_qty,p_baseline.lot_size)=0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT baseline_calc FROM dayu_platform._allocate_staged_o16_opening_v1(
        p_policy,current_qty,p_baseline.baseline_target_quantity,p_baseline.lot_size,p_baseline.reference_price_minor,
        cash_cap,p_sellable);
    IF (baseline_calc.quantity,baseline_calc.required_cash) IS DISTINCT FROM
        (p_baseline.delta_quantity,p_baseline.required_cash_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    candidate:=requested;
    IF requested>current_qty THEN
        candidate:=current_qty+div(greatest(0,least(requested-current_qty,
            (p_limits->>'maximum_target_quantity')::numeric-current_qty,
            (p_limits->>'maximum_incremental_buy_quantity')::numeric)),p_baseline.lot_size)*p_baseline.lot_size;
        cash_cap:=least(cash_cap,(p_limits->>'maximum_incremental_buy_cash_minor')::numeric);
    END IF;
    SELECT * INTO STRICT result FROM dayu_platform._allocate_staged_o16_opening_v1(
        p_policy,current_qty,candidate,p_baseline.lot_size,p_baseline.reference_price_minor,cash_cap,p_sellable);
    accepted_target:=current_qty+result.quantity;
    IF requested<current_qty AND accepted_target IS DISTINCT FROM requested THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    verdict:=CASE WHEN accepted_target=requested THEN 'ACCEPT' WHEN accepted_target=current_qty THEN 'REJECT' ELSE 'REDUCE' END;
    reason:=CASE WHEN verdict='ACCEPT' THEN 'ACCEPTED' WHEN accepted_target<candidate THEN 'CASH_LIMIT' ELSE 'POSITION_LIMIT' END;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform.materialize_staged_o27_opening_risk_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,p_proposal uuid,p_proposal_version bigint,p_proposal_sha character
) RETURNS SETOF dayu_platform.risk_verdicts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    parent dayu_platform.trade_proposals%ROWTYPE;
    baseline dayu_platform.baseline_allocation_batches%ROWTYPE;
    original dayu_platform.baseline_allocation_lines%ROWTYPE;
    originals dayu_platform.baseline_allocation_lines[];
    original_digests record;
    source record;
    checked record;
    input_artifact record;
    capture_artifact record;
    encoded record;
    market record;
    document json;
    unit_input json;
    policy_doc json;
    risk_raw bytea;
    risk_doc json;
    unit_policy json;
    limits json;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    slot dayu_platform.quant_decision_slots%ROWTYPE;
    line dayu_platform.trade_proposal_lines%ROWTYPE;
    expected dayu_platform.risk_verdicts%ROWTYPE;
    written dayu_platform.risk_verdicts%ROWTYPE;
    derived dayu_platform.risk_verdicts[]:=ARRAY[]::dayu_platform.risk_verdicts[];
    kept dayu_platform.risk_verdicts[];
    calculation record;
    original_cash numeric;
    sellable numeric;
    stamp timestamptz;
    invalid constant text:='O27_RISK_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT p.* INTO STRICT parent FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.proposal_id,p.proposal_version,p.proposal_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
          p_proposal,p_proposal_version,p_proposal_sha) AND (p.state,p.row_version)=('SEALED',1);
    SELECT array_agg(r ORDER BY r.proposal_line_ordinal),min(r.created_at) INTO kept,stamp
    FROM dayu_platform.risk_verdicts r
    WHERE (r.tenant_id,r.proposal_id,r.proposal_version,r.proposal_sha256)
        =(p_tenant,p_proposal,p_proposal_version,p_proposal_sha);
    SELECT * INTO STRICT source FROM dayu_platform._read_o16_baseline_cohort_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,kept IS NOT NULL);
    IF (source.batch).ineligible_finalization_state<>'SEALED'
       OR source.batch IS DISTINCT FROM dayu_platform._staged_o26_finalize_expected_v1(source.batch) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT checked FROM dayu_platform._assert_staged_o26_prefix_v1(source.batch,parent);
    SELECT b.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
        =(p_tenant,parent.baseline_allocation_batch_id,parent.baseline_version,parent.baseline_sha256);
    originals:=ARRAY(SELECT l FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
            =(p_tenant,baseline.baseline_allocation_batch_id,baseline.baseline_version,baseline.baseline_sha256)
        ORDER BY l.line_ordinal);
    SELECT * INTO STRICT original_digests FROM dayu_platform._derive_o16_baseline_digests_v2(baseline,originals);
    IF original_digests.baseline_sha256 IS DISTINCT FROM baseline.baseline_sha256
       OR original_digests.line_sha256s IS DISTINCT FROM ARRAY(SELECT l.line_sha256 FROM unnest(originals) l ORDER BY l.line_ordinal) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT input_artifact FROM dayu_platform._read_staged_o27_retained_v1(
        p_tenant,baseline.baseline_input_artifact_id,baseline.baseline_input_artifact_version,
        baseline.baseline_input_artifact_content_sha256,'investment.baseline-input-snapshot');
    document:=input_artifact.document;
    SELECT * INTO STRICT capture_artifact FROM dayu_platform._read_staged_o27_retained_v1(
        p_tenant,(document->'own_economic_capture'->>'artifact_id')::uuid,
        (document->'own_economic_capture'->>'artifact_version')::bigint,
        (document->'own_economic_capture'->>'artifact_content_sha256')::character(64),
        'investment.own-economic-capture');
    IF capture_artifact.identity::jsonb IS DISTINCT FROM (document->'own_economic_capture')::jsonb
       OR source.policy_artifact::jsonb IS DISTINCT FROM (document->'policy')::jsonb
       OR (document->'scope'->>'baseline_allocation_batch_id',document->'scope'->>'baseline_version')
          IS DISTINCT FROM (baseline.baseline_allocation_batch_id::text,baseline.baseline_version::text)
       OR (document->'scope'->'portfolio')::jsonb IS DISTINCT FROM (capture_artifact.document->'economic_head')::jsonb
       OR json_array_length(document->'units') IS DISTINCT FROM cardinality(originals) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT encoded FROM dayu_platform._encode_staged_o16_baseline_input_v1(
        p_tenant,(document::jsonb||jsonb_build_object('baseline_scope',document->'scope','retained_capture',capture_artifact.document))::json,
        document->'units',input_artifact.raw_bytes);
    IF encoded.input_fingerprint IS DISTINCT FROM baseline.input_fingerprint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT sum((c.value->'value'->>'value')::numeric*CASE c.value->>'column_name' WHEN 'balance_minor' THEN 1 ELSE -1 END)
      INTO original_cash FROM json_array_elements(capture_artifact.document->'cash_accounts'->'rows'->0->'columns') c
      WHERE c.value->>'column_name' IN ('balance_minor','reserved_minor');
    IF ((SELECT sum(l.required_cash_minor) FROM unnest(originals) l)<=original_cash) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    policy_doc:=dayu_platform.parse_pg_retained_canonical_document_v1((source.policy).policy_bytes);
    risk_raw:=dayu_platform.decode_pg_retained_canonical_base64_v1(policy_doc->'risk_t1_fallback'->>'canonical_bytes_base64');
    risk_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(risk_raw);
    IF octet_length(risk_raw) IS DISTINCT FROM (policy_doc->'risk_t1_fallback'->>'byte_length')::int
       OR encode(sha256(risk_raw),'hex') IS DISTINCT FROM (source.policy).risk_t1_fallback_sha256::text
       OR (risk_doc->>'schema_name',risk_doc->>'schema_version',risk_doc->>'risk_algorithm',
           risk_doc->>'risk_limit_source',risk_doc->>'quantity_rounding',
           json_typeof(risk_doc->'recompute_on_snapshot_drift'),risk_doc->>'recompute_on_snapshot_drift',
           json_typeof(risk_doc->'zero_delta_creates_order'),risk_doc->>'zero_delta_creates_order')
          IS DISTINCT FROM ('investment.risk-t1-fallback-policy','1','PROPOSAL_BOUNDED_INTEGER_RESOURCES_V1',
                            'COMPLETE_UNIT_POLICY_MANIFEST','TOWARD_ZERO','boolean','true','boolean','false') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF kept IS NULL THEN
        PERFORM dayu_platform._assert_staged_o27_opening_current_v1(baseline,source.policy,capture_artifact.document);
        stamp:=clock_timestamp();
    END IF;
    IF NOT isfinite(stamp) OR stamp<parent.sealed_at OR stamp>clock_timestamp() THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOREACH line IN ARRAY checked.stored_lines LOOP
        CONTINUE WHEN line.line_disposition NOT IN ('ACTIONABLE','FALLBACK');
        original:=originals[line.baseline_line_ordinal+1];
        unit:=(source.members)[line.baseline_line_ordinal+1];
        unit_input:=document->'units'->line.baseline_line_ordinal;
        IF (unit.unit_id,unit.unit_version,unit.unit_sha256,unit.eligibility_result)
             IS DISTINCT FROM (line.unit_id,line.unit_version,line.unit_sha256,'ELIGIBLE')
           OR (unit_input->'unit')::jsonb IS DISTINCT FROM dayu_platform._encode_o16_opening_physical_row_v1(12,to_json(unit))::jsonb
              AND kept IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT q.value INTO STRICT unit_policy FROM json_array_elements(source.unit_policy_document->'unit_policies') q
        WHERE q.value->>'security_id'=line.security_id::text;
        limits:=unit_policy->'execution_limits';
        IF (unit_policy->>'lot_size')::numeric IS DISTINCT FROM original.lot_size THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF kept IS NULL THEN
            SELECT s.* INTO STRICT slot FROM unnest(source.slots) s
            WHERE (s.unit_id,s.unit_version,s.unit_sha256,s.arm_id,s.arm_code)
                =(unit.unit_id,unit.unit_version,unit.unit_sha256,line.arm_id,line.arm_code);
            SELECT * INTO STRICT market FROM dayu_platform._read_o16_unit_market_evidence_v1(unit,slot.decision_slot_id);
            IF market.reference_price_minor IS DISTINCT FROM original.reference_price_minor
               OR market.reference_selection::jsonb IS DISTINCT FROM (unit_input->'reference'->'value')::jsonb
               OR market.mark_selection::jsonb IS DISTINCT FROM (unit_input->'mark'->'value')::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
        sellable:=coalesce((unit_input->'selected_sell_lot'->>'available_quantity')::numeric,0);
        SELECT * INTO STRICT calculation FROM dayu_platform._bound_staged_o27_opening_v1(line,original,source.policy,limits,sellable);
        expected:=jsonb_populate_record(NULL::dayu_platform.risk_verdicts,to_jsonb(line)||jsonb_build_object(
            'proposal_line_ordinal',line.line_ordinal,'proposal_line_sha256',line.line_sha256,
            'verdict',calculation.verdict,'reason_code',calculation.reason,
            'accepted_target_quantity',calculation.accepted_target,'accepted_delta_quantity',calculation.accepted_target-line.current_quantity,
            'lot_size',original.lot_size,'portfolio_snapshot_sha256',baseline.baseline_input_artifact_content_sha256,
            'market_snapshot_sha256',unit.market_event_snapshot_sha256,'risk_policy_sha256',(source.policy).risk_t1_fallback_sha256,
            'created_at',stamp));
        expected.risk_verdict_id:=dayu_platform._economic_uuid_v1_internal(
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_STAGED_O27_RISK_ID_V1',
                to_jsonb(expected)-ARRAY['risk_verdict_id','verdict_sha256','created_at']),1));
        expected.verdict_sha256:=dayu_platform._ineligible_proposal_digest_v1('risk-content',
            to_jsonb(expected)-ARRAY['verdict_sha256','created_at']);
        derived:=array_append(derived,expected);
    END LOOP;
    IF kept IS NOT NULL AND kept IS DISTINCT FROM derived THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O27_RISK_REPLAY_CONFLICT';
    ELSIF kept IS NULL THEN
        FOREACH expected IN ARRAY derived LOOP
            INSERT INTO dayu_platform.risk_verdicts SELECT (expected).* RETURNING * INTO written;
            IF NOT FOUND OR written IS DISTINCT FROM expected THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O27_RISK_WRITE_INVALID';
            END IF;
        END LOOP;
    END IF;
    RETURN QUERY SELECT d.* FROM unnest(derived) d;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O27_RISK_RETRY';
END;
$body$;

-- 执行层按显式 Q41/Q42 身份取一名成员。只读已封存的人口，保留原执行层的锁顺序。
CREATE FUNCTION dayu_platform._read_staged_o27_execution_member_v1(
    p_tenant uuid,p_proposal uuid,p_version bigint,p_proposal_sha character,
    p_ordinal integer,p_line_sha character,p_risk uuid,p_risk_sha character,p_side text
) RETURNS TABLE (proposal dayu_platform.trade_proposals,line dayu_platform.trade_proposal_lines,
    risk dayu_platform.risk_verdicts,slot dayu_platform.quant_decision_slots)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    baseline dayu_platform.baseline_allocation_batches%ROWTYPE;
    policy_sha character(64);
    member dayu_platform.risk_verdicts%ROWTYPE;
    sibling dayu_platform.trade_proposal_lines%ROWTYPE;
    checked record;
    population_count bigint;
    invalid constant text:='O27_EXECUTION_MEMBER_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL OR pg_my_temp_schema()<>0
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT v.* INTO STRICT risk FROM dayu_platform.risk_verdicts v
    WHERE (v.tenant_id,v.proposal_id,v.proposal_version,v.proposal_sha256,
           v.proposal_line_ordinal,v.proposal_line_sha256,v.risk_verdict_id,v.verdict_sha256)
        =(p_tenant,p_proposal,p_version,p_proposal_sha,p_ordinal,p_line_sha,p_risk,p_risk_sha)
      AND v.verdict IN ('ACCEPT','REDUCE')
      AND CASE p_side WHEN 'BUY' THEN v.accepted_delta_quantity>0 WHEN 'SELL' THEN v.accepted_delta_quantity<0 ELSE false END;
    SELECT p.* INTO STRICT proposal FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256,p.state,p.row_version)
        =(p_tenant,p_proposal,p_version,p_proposal_sha,'SEALED',1);
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(proposal.tenant_id,proposal.experiment_id,proposal.experiment_version,proposal.experiment_config_sha256,
          proposal.decision_batch_id,proposal.decision_batch_version,proposal.decision_batch_sha256)
      AND b.ineligible_finalization_state='SEALED'
      AND b.ineligible_finalized_at>=proposal.sealed_at;
    SELECT * INTO STRICT checked FROM dayu_platform._assert_staged_o26_prefix_v1(batch,proposal);
    line:=(checked.stored_lines)[p_ordinal+1];
    SELECT b.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
        =(p_tenant,proposal.baseline_allocation_batch_id,proposal.baseline_version,proposal.baseline_sha256);
    SELECT p.risk_t1_fallback_sha256 INTO STRICT policy_sha FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.state)
        =(p_tenant,baseline.policy_snapshot_id,baseline.policy_snapshot_version,baseline.policy_snapshot_sha256,'SEALED');
    SELECT s.* INTO STRICT slot FROM dayu_platform.quant_decision_slots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
           s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code)
        =(line.tenant_id,line.experiment_id,line.experiment_version,line.experiment_config_sha256,
          line.decision_batch_id,line.decision_batch_version,line.decision_batch_sha256,
          line.unit_id,line.unit_version,line.unit_sha256,line.candidate_id,line.security_id,line.arm_id,line.arm_code);

    -- 每条 Q42 以原生完整外键引用对应的 Q41。额外验证只有可判定行进入风险人口。
    population_count:=0;
    FOR member IN
        SELECT v.* FROM dayu_platform.risk_verdicts v
        WHERE (v.tenant_id,v.proposal_id,v.proposal_version)=(p_tenant,p_proposal,p_version)
        ORDER BY v.proposal_line_ordinal
    LOOP
        sibling:=(checked.stored_lines)[member.proposal_line_ordinal+1];
        IF (sibling.line_disposition IN ('ACTIONABLE','FALLBACK')
            AND (member.proposal_sha256,member.proposal_line_sha256,member.current_quantity)
                =(proposal.proposal_sha256,sibling.line_sha256,sibling.current_quantity)
            AND (member.baseline_allocation_batch_id,member.baseline_version,member.baseline_sha256,
                 member.baseline_line_ordinal,member.baseline_line_sha256,
                 member.treatment_line_id,member.treatment_line_version,member.treatment_line_sha256)
                =(sibling.baseline_allocation_batch_id,sibling.baseline_version,sibling.baseline_sha256,
                  sibling.baseline_line_ordinal,sibling.baseline_line_sha256,
                  sibling.treatment_line_id,sibling.treatment_line_version,sibling.treatment_line_sha256)
            AND (member.portfolio_snapshot_sha256,member.risk_policy_sha256)
                =(baseline.baseline_input_artifact_content_sha256,policy_sha)
            AND EXISTS (
                SELECT 1 FROM dayu_platform.baseline_allocation_lines l
                JOIN dayu_platform.quant_experiment_units u USING (
                    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id
                )
                WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,l.line_ordinal,l.line_sha256,
                       l.lot_size,u.market_event_snapshot_sha256,u.eligibility_result)
                    =(p_tenant,member.baseline_allocation_batch_id,member.baseline_version,member.baseline_sha256,
                      member.baseline_line_ordinal,member.baseline_line_sha256,member.lot_size,member.market_snapshot_sha256,'ELIGIBLE')
            )
            AND member.accepted_target_quantity BETWEEN least(sibling.current_quantity,sibling.proposed_target_quantity)
                                                    AND greatest(sibling.current_quantity,sibling.proposed_target_quantity)
            AND CASE member.verdict
                WHEN 'ACCEPT' THEN member.accepted_target_quantity=sibling.proposed_target_quantity
                WHEN 'REDUCE' THEN member.accepted_target_quantity NOT IN (sibling.current_quantity,sibling.proposed_target_quantity)
                WHEN 'REJECT' THEN member.accepted_target_quantity=sibling.current_quantity
            END
            AND member.created_at BETWEEN batch.ineligible_finalized_at AND statement_timestamp()
            AND member.verdict_sha256=dayu_platform._ineligible_proposal_digest_v1('risk-content',
                to_jsonb(member)-ARRAY['verdict_sha256','created_at'])) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        population_count:=population_count+1;
    END LOOP;
    IF population_count<>(SELECT count(*) FROM unnest(checked.stored_lines) AS item
                          WHERE item.line_disposition IN ('ACTIONABLE','FALLBACK')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_staged_o27_retained_v1(uuid,uuid,bigint,character,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_staged_o27_opening_current_v1(
    dayu_platform.baseline_allocation_batches,dayu_platform.quant_policy_snapshots,json)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._bound_staged_o27_opening_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.baseline_allocation_lines,dayu_platform.quant_policy_snapshots,json,numeric)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.materialize_staged_o27_opening_risk_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o27_execution_member_v1(uuid,uuid,bigint,character,integer,character,uuid,character,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_o27_retained_v1(uuid,uuid,bigint,character,text),
    dayu_platform._assert_staged_o27_opening_current_v1(dayu_platform.baseline_allocation_batches,dayu_platform.quant_policy_snapshots,json),
    dayu_platform._bound_staged_o27_opening_v1(dayu_platform.trade_proposal_lines,dayu_platform.baseline_allocation_lines,
        dayu_platform.quant_policy_snapshots,json,numeric),
    dayu_platform.materialize_staged_o27_opening_risk_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character),
    dayu_platform._read_staged_o27_execution_member_v1(uuid,uuid,bigint,character,integer,character,uuid,character,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.materialize_staged_o27_opening_risk_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
TO dayu_platform_system_executor;

CREATE TRIGGER staged_o27_risk_immutable_v1 BEFORE UPDATE OR DELETE ON dayu_platform.risk_verdicts
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_o27_risk_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.risk_verdicts
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.risk_verdicts ENABLE ALWAYS TRIGGER staged_o27_risk_immutable_v1;
ALTER TABLE dayu_platform.risk_verdicts ENABLE ALWAYS TRIGGER staged_o27_risk_no_truncate_v1;
