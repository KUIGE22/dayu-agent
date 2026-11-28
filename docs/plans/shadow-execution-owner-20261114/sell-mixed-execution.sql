-- 混合 SELL 发行。新目录从既有 SELL 发行演进，原经济写者继续由原入口调用。
CREATE FUNCTION dayu_shadow_execution._read_mixed_sell_population_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (proposal dayu_platform.trade_proposals,line dayu_platform.trade_proposal_lines,risk dayu_platform.risk_verdicts)
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests;
    member dayu_shadow_execution.request_members_v1;
BEGIN
    SELECT q.* INTO STRICT request_row FROM dayu_shadow_execution.shadow_execution_requests q
    WHERE (q.tenant_id,q.request_id)=(p_tenant,p_request)
      AND q.request_record_sha256=dayu_shadow_execution._request_hash_v1(q);
    member:=dayu_shadow_execution._read_request_member_v1(request_row);
    IF member.side<>'SELL' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_SOURCE_INVALID';
    END IF;
    RETURN QUERY SELECT s.proposal,s.line,s.risk FROM dayu_platform._read_staged_o27_execution_member_v1(
        p_tenant,request_row.proposal_id,request_row.proposal_version,request_row.proposal_sha256,member.proposal_line_ordinal,
        member.proposal_line_sha256,member.risk_verdict_id,member.verdict_sha256,member.side) s
    WHERE (s.risk).verdict='ACCEPT'
      AND (((s.line).arm_code='Q0' AND (s.line).line_disposition='ACTIONABLE') OR (
          (s.line).arm_code IN ('A1','A2') AND (s.proposal).expected_line_count>1
          AND ((s.line).line_disposition,(s.line).treatment_reason) IN (('ACTIONABLE','RISK_REDUCING'),('FALLBACK','FALLBACK'))
          -- O27 复算 O26 的全人口及 O29 父链。执行层复核本臂 Q65 的可消费证据。
          AND EXISTS (
              SELECT 1 FROM dayu_platform.treatment_lines t
              WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
                     t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256,
                     t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
                     t.unit_id,t.unit_version,t.unit_sha256,t.candidate_id,t.security_id,
                     t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
                 = ((s.line).tenant_id,(s.line).experiment_id,(s.line).experiment_version,(s.line).experiment_config_sha256,
                    (s.line).decision_batch_id,(s.line).decision_batch_version,(s.line).decision_batch_sha256,
                    (s.line).arm_id,(s.line).arm_code,(s.line).portfolio_id,(s.line).portfolio_version,(s.line).portfolio_sha256,
                    (s.line).unit_id,(s.line).unit_version,(s.line).unit_sha256,(s.line).candidate_id,(s.line).security_id,
                    (s.line).treatment_line_id,(s.line).treatment_line_version,(s.line).treatment_line_sha256)
                AND t.treatment_reason=(s.line).treatment_reason AND t.consumption_disposition='USABLE'
                AND ((t.treatment_reason,t.evidence_state,t.assessment_present,t.assessment_state)
                      IN (('RISK_REDUCING','VALIDATED',true,'SEALED'),('FALLBACK','ABSTAINED',true,'SEALED'))
                     OR (t.treatment_reason='FALLBACK' AND t.evidence_state IN ('OUTPUT_REJECTED','NO_USABLE_RESULT')
                         AND NOT t.assessment_present AND t.assessment_state IS NULL))
                AND CASE WHEN t.treatment_reason='FALLBACK' THEN t.fallback_marker=t.evidence_state
                         ELSE t.fallback_marker IS NULL END
                AND num_nonnulls(t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256)=3
          )));
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_SOURCE_INVALID';
    END IF;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_SOURCE_INVALID';
END;
$body$;

-- 由已领取的具名 SELL 从原 Q65 建立同一原生 C48 槽。组合写者仍负责 O28 和经济提交。
CREATE FUNCTION dayu_shadow_execution._materialize_assessed_sell_checkpoint_v1(p_tenant uuid,p_request uuid)
RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $peer$
DECLARE
    source record;
    risk dayu_platform.risk_verdicts;
    scope jsonb;
    expected dayu_platform.unit_arm_continuation_checkpoints;
    actual dayu_platform.unit_arm_continuation_checkpoints;
    invalid constant text:='SHADOW_ASSESSED_SELL_CHECKPOINT_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL OR p_request IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_native_v1(true);
    SELECT m.risk,s.execution_window_id,t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256
    INTO STRICT source
    FROM dayu_shadow_execution._read_mixed_sell_population_v1(p_tenant,p_request) m
    CROSS JOIN LATERAL (SELECT (m.line).*) l
    JOIN dayu_platform.treatment_lines t USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,
        portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        treatment_line_id,treatment_line_version,treatment_line_sha256)
    JOIN dayu_platform.quant_decision_slots s USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,unit_id,unit_version,unit_sha256,
        candidate_id,security_id)
    WHERE l.arm_code IN ('A1','A2') AND t.consumption_disposition='USABLE'
      AND num_nonnulls(t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256)=3;
    risk:=source.risk;
    scope:=to_jsonb(risk)-ARRAY['baseline_allocation_batch_id','baseline_version','baseline_sha256',
        'baseline_line_ordinal','baseline_line_sha256','treatment_line_id','treatment_line_version','treatment_line_sha256',
        'proposal_id','proposal_version','proposal_sha256','proposal_line_ordinal','proposal_line_sha256','risk_verdict_id',
        'verdict_sha256','verdict','current_quantity','accepted_target_quantity','accepted_delta_quantity','lot_size',
        'reason_code','portfolio_snapshot_sha256','market_snapshot_sha256','risk_policy_sha256','created_at']
        ||jsonb_build_object('execution_window_id',source.execution_window_id);
    expected:=jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,scope);
    expected.checkpoint_id:=dayu_platform._economic_uuid_v1_internal(convert_to('DAYU_BUY_CONTINUATION_CHECKPOINT_V1','UTF8')
        ||decode('00','hex')||dayu_platform.encode_pg_retained_json_value_v1(scope::json,1));
    expected.checkpoint_version:=1;
    expected.supersession_version:=0;
    expected.assessment_execution_evidence_id:=source.assessment_execution_evidence_id;
    expected.evidence_version:=source.evidence_version;
    expected.evidence_sha256:=source.evidence_sha256;
    expected.state:='PENDING_ASSESSMENT';
    expected.row_version:=0;
    expected.created_at:=clock_timestamp();
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    INSERT INTO dayu_platform.unit_arm_continuation_checkpoints (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,decision_batch_version,
        decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code,portfolio_id,
        portfolio_version,portfolio_sha256,execution_window_id,checkpoint_id,checkpoint_version,
        assessment_execution_evidence_id,evidence_version,evidence_sha256,state,supersession_version,checkpoint_sha256,
        row_version,created_at
    ) VALUES (
        expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
        expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,
        expected.unit_id,expected.unit_version,expected.unit_sha256,expected.candidate_id,expected.security_id,
        expected.arm_id,expected.arm_code,expected.portfolio_id,expected.portfolio_version,expected.portfolio_sha256,
        expected.execution_window_id,expected.checkpoint_id,expected.checkpoint_version,
        expected.assessment_execution_evidence_id,expected.evidence_version,expected.evidence_sha256,expected.state,
        expected.supersession_version,expected.checkpoint_sha256,expected.row_version,expected.created_at
    ) ON CONFLICT ON CONSTRAINT uq_checkpoint_unit_arm_portfolio DO NOTHING;

    SELECT q.* INTO STRICT actual FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(p_tenant,expected.checkpoint_id,1) FOR UPDATE;
    IF ((actual.state,actual.row_version) IN (('PENDING_ASSESSMENT',0),('TREATMENT_TERMINAL',1),('PROPOSAL_INCLUDED',2)))
       IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected.state:=actual.state;
    expected.row_version:=actual.row_version;
    expected.created_at:=actual.created_at;
    expected.consumption_disposition:=CASE WHEN actual.row_version>0 THEN 'USABLE' END;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF actual IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    WHILE actual.row_version<2 LOOP
        expected.row_version:=actual.row_version+1;
        expected.state:=CASE expected.row_version WHEN 1 THEN 'TREATMENT_TERMINAL' ELSE 'PROPOSAL_INCLUDED' END;
        expected.consumption_disposition:='USABLE';
        expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
        UPDATE dayu_platform.unit_arm_continuation_checkpoints q
        SET (state,row_version,consumption_disposition,checkpoint_sha256)=
            (expected.state,expected.row_version,expected.consumption_disposition,expected.checkpoint_sha256)
        WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(p_tenant,expected.checkpoint_id,1)
          AND q IS NOT DISTINCT FROM actual
        RETURNING q.* INTO STRICT actual;
        IF actual IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    END LOOP;
    RETURN actual;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$peer$;

ALTER FUNCTION dayu_shadow_execution._materialize_assessed_sell_checkpoint_v1(uuid,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._materialize_assessed_sell_checkpoint_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT INSERT (assessment_execution_evidence_id,evidence_version,evidence_sha256), UPDATE (consumption_disposition)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._read_mixed_sell_opening_v1(
    p_risk dayu_platform.risk_verdicts,p_portfolio dayu_platform.shadow_portfolios
) RETURNS TABLE (lot_id uuid,lot_document json,receipt_document json)
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    baseline dayu_platform.baseline_allocation_batches;
    input_artifact record;
    capture record;
    picked json;
    ref json;
    captured_head jsonb;
    opening_ordinal bigint;
    opening dayu_platform.shadow_projection_receipts;
    opening_portfolio dayu_platform.shadow_portfolios:=p_portfolio;
    invalid constant text:='SHADOW_MIXED_SELL_OPENING_STALE';
BEGIN
    SELECT b.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256,b.baseline_input_artifact_content_sha256)
        =(p_risk.tenant_id,p_risk.baseline_allocation_batch_id,p_risk.baseline_version,p_risk.baseline_sha256,p_risk.portfolio_snapshot_sha256)
      AND b.state='SEALED' AND b.expected_line_count>1;
    SELECT * INTO STRICT input_artifact FROM dayu_platform._read_staged_o27_retained_v1(
        baseline.tenant_id,baseline.baseline_input_artifact_id,baseline.baseline_input_artifact_version,
        baseline.baseline_input_artifact_content_sha256,'investment.baseline-input-snapshot');
    ref:=input_artifact.document->'own_economic_capture';
    SELECT * INTO STRICT capture FROM dayu_platform._read_staged_o27_retained_v1(
        baseline.tenant_id,(ref->>'artifact_id')::uuid,(ref->>'artifact_version')::bigint,
        (ref->>'artifact_content_sha256')::character(64),'investment.own-economic-capture');
    picked:=input_artifact.document->'units'->p_risk.baseline_line_ordinal->'selected_sell_lot';
    captured_head:=capture.document->'economic_head';
    IF capture.identity::jsonb IS DISTINCT FROM ref::jsonb
       OR picked->>'kind' IS DISTINCT FROM 'SELECTED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF captured_head IS DISTINCT FROM dayu_platform._encode_o16_opening_physical_row_v1(15,to_json(p_portfolio))::jsonb THEN
        SELECT (c.value->'value'->>'value')::bigint INTO STRICT opening_ordinal
        FROM jsonb_array_elements(captured_head->'columns') c
        WHERE c.value->>'column_name'='head_economic_commit_ordinal';
        SELECT (c.value->'value'->>'value')::bigint INTO STRICT opening_portfolio.row_version
        FROM jsonb_array_elements(captured_head->'columns') c
        WHERE c.value->>'column_name'='row_version';
        IF (opening_ordinal>=1 AND opening_ordinal<p_portfolio.head_economic_commit_ordinal
            AND opening_portfolio.row_version>=0 AND opening_portfolio.row_version<p_portfolio.row_version) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        -- 调用点已锁 Q15。按完整前驱三元组回溯，原 O44 在写入前再校验完整链。
        WITH RECURSIVE scoped AS NOT MATERIALIZED (
            SELECT r AS receipt FROM dayu_platform.shadow_projection_receipts r
            WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
                   r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
                =(p_portfolio.tenant_id,p_portfolio.experiment_id,p_portfolio.experiment_version,
                  p_portfolio.experiment_config_sha256,p_portfolio.arm_id,p_portfolio.arm_code,
                  p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256)
              AND r.subject_kind='ECONOMIC_COMMIT'
              AND (r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256)
                 =(r.authority_commit_ordinal,r.authority_manifest_root_sha256,r.authority_commit_sha256)
        ), chain AS (
            SELECT s.receipt AS r FROM scoped s
            WHERE ((s.receipt).authority_commit_ordinal,(s.receipt).authority_manifest_root_sha256,(s.receipt).authority_commit_sha256)
                =(p_portfolio.head_economic_commit_ordinal,p_portfolio.head_economic_manifest_root_sha256,
                  p_portfolio.head_economic_commit_sha256)
            UNION ALL
            SELECT p.receipt FROM chain c JOIN scoped p
              ON ((p.receipt).authority_commit_ordinal,(p.receipt).authority_manifest_root_sha256,(p.receipt).authority_commit_sha256)
                =((c.r).prior_commit_ordinal,(c.r).prior_manifest_root_sha256,(c.r).prior_commit_sha256)
            WHERE (c.r).authority_commit_ordinal>opening_ordinal
              AND (p.receipt).authority_commit_ordinal=(c.r).authority_commit_ordinal-1
        )
        SELECT (c.r).* INTO STRICT opening FROM chain c WHERE (c.r).authority_commit_ordinal=opening_ordinal
          AND (c.r).economic_operation_kind='OPENING';
        opening_portfolio.head_economic_commit_ordinal:=opening.authority_commit_ordinal;
        opening_portfolio.head_economic_manifest_root_sha256:=opening.authority_manifest_root_sha256;
        opening_portfolio.head_economic_commit_sha256:=opening.authority_commit_sha256;
        IF captured_head IS DISTINCT FROM dayu_platform._encode_o16_opening_physical_row_v1(15,to_json(opening_portfolio))::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    lot_document:=picked->'lot';
    receipt_document:=picked->'projection_receipt';
    SELECT (c.value->'value'->>'value')::uuid INTO STRICT lot_id FROM json_array_elements(lot_document->'columns') c
    WHERE c.value->>'column_name'='lot_id';
    IF lot_id IS NULL OR receipt_document IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_mixed_sell_population_v1(uuid,uuid)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_mixed_sell_opening_v1(dayu_platform.risk_verdicts,dayu_platform.shadow_portfolios)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_mixed_sell_population_v1(uuid,uuid),
    dayu_shadow_execution._read_mixed_sell_opening_v1(dayu_platform.risk_verdicts,dayu_platform.shadow_portfolios)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

-- 只替换已冻结的精确片段，并核对每个后继的函数体和原目录身份。
DO $install$
DECLARE
    item record;
    change jsonb;
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    successor text;
    anchor text;
    definition text;
    public_entry boolean;
    invalid constant text:='SHADOW_MIXED_SELL_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role')<>'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    FOR item IN SELECT * FROM (VALUES
        ('dayu_shadow_execution._read_single_sell_population_v1(uuid,uuid)',
         '2ba0974ddfaec0befe5e95cb1e88780f895af0d03a041d7c6417c9b8819fc1af','06981bf87d3965cc9c113d90b751c70fa59e7f7c396ff650caf82c789e8c5fd8',
         jsonb_build_array(jsonb_build_array($before$    RETURN QUERY
    SELECT p, l, v$before$,$after$    IF EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
               WHERE (b.tenant_id,b.request_id)=(p_tenant,p_request)) THEN
        RETURN QUERY SELECT s.* FROM dayu_shadow_execution._read_mixed_sell_population_v1(p_tenant,p_request) s;
        RETURN;
    END IF;
    RETURN QUERY
    SELECT p, l, v$after$))),
        ('dayu_shadow_execution._read_sell_checkpoint_treatment_v1(uuid,uuid)',
         '7f8446130039efbf681e98a669f8d4c194afc421c302b27bbfcf7778a99e6ff0','f0c22ad9e08ca1527e18df2ce088cc4c070c6e1cbc0260ac52cb0fd46f54e02a',
         jsonb_build_array(jsonb_build_array($before$      AND l.line_ordinal=0 AND (s.risk).verdict='ACCEPT'$before$,$after$      AND (s.risk).verdict='ACCEPT'$after$),jsonb_build_array($before$      AND b.state='SEALED' AND b.expected_line_count=1$before$,$after$      AND b.state='SEALED'
      AND ((b.expected_line_count=1 AND l.line_ordinal=0)
           OR (b.expected_line_count>1 AND EXISTS (
               SELECT 1 FROM dayu_shadow_execution.request_members_v1 member
               WHERE (member.tenant_id,member.request_id,member.risk_verdict_id,member.verdict_sha256,member.side)
                   =(p_tenant,p_request,(s.risk).risk_verdict_id,(s.risk).verdict_sha256,'SELL')
           )))$after$))),
        ('dayu_shadow_execution._plan_locked_sell_admission_resources_v1(uuid,uuid,character,character,bigint,character,character,uuid,uuid,bigint,character)',
         '363be7f5f36238418a9a094516bcb5c4f4329b2044103d0154f6d576a1b056a2','cc2503b19790b374eacd628d149744b2b75d14b0eadbe5bae512debd4a71dd92',
         jsonb_build_array(jsonb_build_array($before$    source record;$before$,$after$    source record;
    retained_opening record;$after$),jsonb_build_array($before$b.line_sha256 AS baseline_line_sha256,s.execution_window_id$before$,$after$b.line_sha256 AS baseline_line_sha256,s.execution_window_id,p.expected_line_count$after$),jsonb_build_array($before$      AND p.expected_line_count=1 AND l.line_ordinal=0 AND l.line_disposition='ACTIONABLE'
      AND NOT EXISTS (SELECT 1 FROM dayu_platform.trade_proposal_lines other
          WHERE (other.tenant_id,other.proposal_id,other.proposal_version)=(p.tenant_id,p.proposal_id,p.proposal_version)
            AND other.line_ordinal<>l.line_ordinal)$before$,$after$      AND (l.line_disposition='ACTIONABLE'
           OR (p.expected_line_count>1 AND l.arm_code IN ('A1','A2')
               AND (l.line_disposition,l.treatment_reason)=('FALLBACK','FALLBACK')))
      AND ((p.expected_line_count=1 AND l.line_ordinal=0
            AND NOT EXISTS (SELECT 1 FROM dayu_platform.trade_proposal_lines other
                WHERE (other.tenant_id,other.proposal_id,other.proposal_version)=(p.tenant_id,p.proposal_id,p.proposal_version)
                  AND other.line_ordinal<>l.line_ordinal))
           OR (p.expected_line_count>1 AND EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 member
               WHERE (member.tenant_id,member.risk_verdict_id,member.verdict_sha256,member.side)
                   =(p_tenant,p_risk_id,p_risk_sha,'SELL'))))$after$),jsonb_build_array($before$    -- 卖出容量取基准已结算数量，所选批次还要扣掉现有数量预留。$before$,$after$    IF source.expected_line_count>1 THEN
        SELECT * INTO STRICT retained_opening
        FROM dayu_shadow_execution._read_mixed_sell_opening_v1(risk,portfolio_before);
        IF dayu_platform._encode_o16_opening_physical_row_v1(17,to_json(lot_before))::jsonb
                IS DISTINCT FROM retained_opening.lot_document::jsonb
           OR dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(lot_receipt))::jsonb
                IS DISTINCT FROM retained_opening.receipt_document::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_MIXED_SELL_OPENING_STALE';
        END IF;
    END IF;
    -- 卖出容量取基准已结算数量，所选批次还要扣掉现有数量预留。$after$))),
        ('dayu_shadow_execution._execute_locked_sell_admission_v1(uuid,uuid,uuid,uuid,bigint)',
         '2f6bf02bdb5b0ae13905ebe53b64d2b543423aaab206bb2c9b5997dcb8c53952','e801b3e2d39f5cce728a23d7695224b5698015f5da599f3eeb2bc3e6f95472d4',
         jsonb_build_array(jsonb_build_array($before$    operation_key char(64);$before$,$after$    operation_key char(64);
    opening_lot uuid;$after$),jsonb_build_array($before$    FOR UPDATE OF p;$before$,$after$    FOR UPDATE OF p;
    IF EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 b
               WHERE (b.tenant_id,b.request_id)=(p_tenant,p_request)) THEN
        SELECT m.lot_id INTO STRICT opening_lot
        FROM dayu_shadow_execution._read_mixed_sell_opening_v1(risk,portfolio) m;
    END IF;$after$),jsonb_build_array($before$      AND l.settled_quantity-l.reserved_quantity>=-risk.accepted_delta_quantity$before$,$after$      AND (opening_lot IS NULL OR l.lot_id=opening_lot)
      AND l.settled_quantity-l.reserved_quantity>=-risk.accepted_delta_quantity$after$),jsonb_build_array($before$    PERFORM dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(p_tenant,p_request);$before$,$after$    IF risk.arm_code IN ('A1','A2') THEN
        IF NOT EXISTS (
            SELECT 1 FROM pg_proc p
            WHERE p.oid=to_regprocedure('dayu_shadow_execution._materialize_assessed_sell_checkpoint_v1(uuid,uuid)')
              AND p.proowner='dayu_platform_function_owner'::regrole AND NOT p.prosecdef
              AND p.provolatile='v' AND NOT p.proisstrict AND NOT p.proretset AND p.proparallel='u'
              AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
              AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                              WHERE a.grantee<>p.proowner)
              AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                    ='f3b8c1abfe010e964b080d1006e3c9851e21aca4bbc96a94a3f1e71e2902f0a8'
        ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_ASSESSED_SELL_CHECKPOINT_DEPLOYMENT_INVALID'; END IF;
        PERFORM dayu_shadow_execution._materialize_assessed_sell_checkpoint_v1(p_tenant,p_request);
    ELSE
        PERFORM dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(p_tenant,p_request);
    END IF;$after$))),
        ('dayu_shadow_execution._verify_sell_admission_deployment_v1()',
         'e5724866b410d8bb5782eaac10da41cc0057d57a623c3220701ce933dc09b535','985a0ccc2521dc86e2849c756972f63386875bf7b5320f1fe31661911eabe28e',
         jsonb_build_array(jsonb_build_array($before$'_read_single_sell_population_v1','_resolve_shadow_sell_admission_market_v1',$before$,$after$'_read_single_sell_population_v1','_resolve_shadow_sell_admission_market_v1',
            '_read_mixed_sell_population_v1','_read_mixed_sell_opening_v1',
            '_read_request_member_v1','_member_request_id_v1','_guard_mixed_request_member_v1',$after$),jsonb_build_array($before$'guard_q016_storage_v1','guard_q017_storage_v1','guard_q048_storage_v1'))$before$,$after$'guard_q016_storage_v1','guard_q017_storage_v1','guard_q048_storage_v1',
            '_read_staged_o27_execution_member_v1','_read_staged_o27_retained_v1','_assert_staged_o26_prefix_v1'))$after$),jsonb_build_array($before$IS DISTINCT FROM 24 THEN$before$,$after$IS DISTINCT FROM 32 THEN$after$),jsonb_build_array($before$IN ('sell_admission_replay_v1','sell_admission_job_receipts_v1')$before$,$after$IN ('sell_admission_replay_v1','sell_admission_job_receipts_v1','request_members_v1')$after$),jsonb_build_array($before$IF jsonb_array_length(relation_catalog) IS DISTINCT FROM 2$before$,$after$IF jsonb_array_length(relation_catalog) IS DISTINCT FROM 3$after$)))
        ,('dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)',
          '6304f2a1f1f2865b13a3b3c0f23cf75a5b70938a672936b1cbd7f8f241a02edd',
          '3d5db4419c2df6f8841e6242849312a2744afd72ec5af99950332d515f190e9f',
          jsonb_build_array(jsonb_build_array(
              'e5724866b410d8bb5782eaac10da41cc0057d57a623c3220701ce933dc09b535',
              '985a0ccc2521dc86e2849c756972f63386875bf7b5320f1fe31661911eabe28e')))
    ) entries(signature,predecessor_sha256,successor_sha256,changes)
    LOOP
        SELECT p.* INTO STRICT original FROM pg_proc p WHERE p.oid=to_regprocedure(item.signature);
        public_entry:=original.oid='dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure;
        IF original.proowner<>'dayu_platform_function_owner'::regrole
           OR original.prosecdef IS DISTINCT FROM public_entry
           OR has_function_privilege('dayu_platform_app',original.oid,'EXECUTE') IS DISTINCT FROM public_entry
           OR encode(sha256(convert_to(original.prosrc,'UTF8')),'hex')<>item.predecessor_sha256
           OR EXISTS (SELECT 1 FROM aclexplode(coalesce(original.proacl,acldefault('f',original.proowner)))
                      WHERE grantee<>original.proowner
                        AND NOT (public_entry AND grantee='dayu_platform_app'::regrole
                             AND grantor=original.proowner AND privilege_type='EXECUTE' AND NOT is_grantable)) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
        successor:=original.prosrc;
        FOR change IN SELECT value FROM jsonb_array_elements(item.changes) LOOP
            anchor:=change->>0;
            IF length(successor)-length(replace(successor,anchor,''))<>length(anchor) THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
            END IF;
            successor:=replace(successor,anchor,change->>1);
        END LOOP;
        definition:=pg_get_functiondef(original.oid);
        IF length(definition)-length(replace(definition,original.prosrc,''))<>length(original.prosrc)
           OR encode(sha256(convert_to(successor,'UTF8')),'hex')<>item.successor_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
        EXECUTE replace(definition,original.prosrc,successor);
        SELECT p.* INTO STRICT installed FROM pg_proc p WHERE p.oid=original.oid;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
    END LOOP;
END;
$install$;
