-- 隔离首笔 A1/A2 VETO 或混合批 A2 零增量 CAP。复用 C48、O44 和 G04。
GRANT SELECT ON dayu_platform.unit_primary_treatment_bindings,dayu_platform.agent_assessments
TO dayu_platform_function_owner;
GRANT INSERT (assessment_execution_evidence_id,evidence_version,evidence_sha256),
      UPDATE (consumption_disposition,closed_at)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._peer_no_effect_child_manifest_v1(
    p_effect dayu_platform.execution_effect_bundles,p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    p_prior_version bigint
) RETURNS bytea LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object('schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1),
        'operation',operation.identity,
        'families',pg_catalog.json_build_object(
            'order_events','[]'::json,'fills','[]'::json,'fees','[]'::json,'admission_members','[]'::json,
            'reservation_deltas','[]'::json,'ledger_transactions','[]'::json,'ledger_postings','[]'::json,
            'settlement_obligations','[]'::json,'reversal_manifests','[]'::json,'cash_created','[]'::json,
            'cash_updated','[]'::json,'lots_created','[]'::json,'lots_updated','[]'::json,
            'checkpoints',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',operation.identity-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id',
                    'effect_bundle_version']||pg_catalog.jsonb_build_object('checkpoint_id',p_checkpoint.checkpoint_id,
                                                                          'checkpoint_version',p_checkpoint.checkpoint_version),
                'detail',pg_catalog.json_build_object('checkpoint_id',p_checkpoint.checkpoint_id,
                    'prior_row_version',p_prior_version,'new_row_version',p_prior_version+1,'edge','C_NO_EFFECT')))),
        'transaction_plan','[]'::json),1)
    FROM (SELECT dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect) AS identity) operation
$body$;

CREATE FUNCTION dayu_shadow_execution._read_peer_no_effect_source_v1(
    p_tenant uuid,p_proposal uuid,p_proposal_version bigint,p_proposal_sha256 char(64),
    p_ordinal integer,p_line_sha256 char(64),p_risk uuid,p_risk_sha256 char(64)
) RETURNS TABLE(risk dayu_platform.risk_verdicts,execution_window_id uuid,assessment_execution_evidence_id uuid,
    evidence_version bigint,evidence_sha256 char(64),source_bytes bytea)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT r,s.execution_window_id,t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256,
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        p,l,r,t,u.eligibility_receipt_sha256,m.line_sha256,a.baseline_input_artifact_id,a.baseline_input_artifact_content_sha256,
        a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256,
        q.assessment_id,q.assessment_version,q.assessment_sha256,q.decision,
        b.binding_id,b.binding_sha256,s.decision_slot_id,s.slot_sha256,s.execution_window_id),1)
    FROM dayu_platform.trade_proposals p
    JOIN dayu_platform.trade_proposal_lines l USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,
        portfolio_sha256,proposal_id,proposal_version,proposal_sha256)
    JOIN dayu_platform.risk_verdicts r USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,
        portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,proposal_id,proposal_version,proposal_sha256,
        treatment_line_id,treatment_line_version,treatment_line_sha256)
    JOIN dayu_platform.treatment_lines t USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,
        portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,treatment_line_id,treatment_line_version,
        treatment_line_sha256)
    JOIN dayu_platform.quant_decision_slots s USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,
        security_id,arm_id,arm_code)
    JOIN dayu_platform.unit_primary_treatment_bindings b USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        assessment_execution_evidence_id,evidence_version,evidence_sha256,evidence_state,consumption_disposition)
    JOIN dayu_platform.agent_assessments q USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,
        security_id,assessment_execution_evidence_id,evidence_version,evidence_sha256,assessment_id,assessment_version,assessment_sha256)
    JOIN dayu_platform.quant_experiment_units u USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
    JOIN dayu_platform.baseline_allocation_batches a
      ON (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.decision_batch_id,
          a.decision_batch_version,a.decision_batch_sha256,a.arm_id,a.arm_code,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
          a.baseline_allocation_batch_id,a.baseline_version,a.baseline_sha256,a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256)
       = (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.decision_batch_id,
          p.decision_batch_version,p.decision_batch_sha256,p.arm_id,p.arm_code,p.portfolio_id,p.portfolio_version,p.portfolio_sha256,
          p.baseline_allocation_batch_id,p.baseline_version,p.baseline_sha256,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_platform.baseline_allocation_lines m
      ON (m.tenant_id,m.baseline_allocation_batch_id,m.baseline_version,m.baseline_sha256,m.line_ordinal,m.line_sha256) =
         (a.tenant_id,a.baseline_allocation_batch_id,a.baseline_version,a.baseline_sha256,l.baseline_line_ordinal,l.baseline_line_sha256)
    WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256)=(p_tenant,p_proposal,p_proposal_version,p_proposal_sha256)
      AND (p.state,p.row_version)=('SEALED',1) AND p.sealed_at IS NOT NULL
      AND (a.state,a.row_version)=('SEALED',1) AND a.sealed_at IS NOT NULL
      AND CASE WHEN p_ordinal IS NULL THEN
          p.arm_code IN ('A1','A2') AND p.expected_line_count=1 AND a.expected_line_count=1
          AND (p.fallback_count,p.cancelled_count,p.failed_closed_count,p.ineligible_count)=(0,0,0,0)
          AND (SELECT pg_catalog.count(*) FROM dayu_platform.trade_proposal_lines extra
                WHERE (extra.tenant_id,extra.proposal_id,extra.proposal_version)=(p.tenant_id,p.proposal_id,p.proposal_version))=1
          AND (SELECT pg_catalog.count(*) FROM dayu_platform.baseline_allocation_lines extra
                WHERE (extra.tenant_id,extra.baseline_allocation_batch_id,extra.baseline_version)=
                      (a.tenant_id,a.baseline_allocation_batch_id,a.baseline_version))=1
          AND (t.treatment_reason,l.treatment_reason,q.decision)=('VETO','VETO','REJECT')
        ELSE p.arm_code='A2' AND p.expected_line_count>1
          AND (t.treatment_reason,l.treatment_reason,q.decision)=('CAP','CAP','CAUTION')
          AND (l.line_ordinal,l.line_sha256,r.risk_verdict_id,r.verdict_sha256)=(p_ordinal,p_line_sha256,p_risk,p_risk_sha256)
        END
      AND u.unit_state IN ('ELIGIBLE','OUTCOME_PENDING')
      AND (u.eligibility_result,m.eligibility_disposition)=('ELIGIBLE','ELIGIBLE')
      AND (u.eligibility_policy_version,u.eligibility_policy_sha256,u.eligibility_input_sha256,u.eligibility_receipt_id,
           u.eligibility_receipt_version,u.eligibility_receipt_sha256)=
          (m.eligibility_policy_version,m.eligibility_policy_sha256,m.eligibility_input_sha256,m.eligibility_receipt_id,
           m.eligibility_receipt_version,m.eligibility_receipt_sha256)
      AND (r.baseline_allocation_batch_id,r.baseline_version,r.baseline_sha256,r.baseline_line_ordinal,r.baseline_line_sha256)
          =(a.baseline_allocation_batch_id,a.baseline_version,a.baseline_sha256,m.line_ordinal,m.line_sha256)
      AND (m.current_quantity,m.baseline_target_quantity,m.lot_size,m.side,m.risk_direction)=
          (t.current_quantity,t.baseline_target_quantity,r.lot_size,'BUY','INCREASING')
      AND (r.proposal_line_ordinal,r.proposal_line_sha256)=(l.line_ordinal,l.line_sha256)
      AND (t.eligibility_disposition,l.line_disposition)=('ELIGIBLE','ACTIONABLE')
      AND t.fallback_marker IS NULL AND t.closed_reason IS NULL AND l.fallback_marker IS NULL AND l.closed_reason IS NULL
      AND (t.primary_invocation_id,t.primary_invocation_version,t.primary_intent_sha256)=(b.invocation_id,b.invocation_version,b.intent_sha256)
      AND (t.assessment_present,t.assessment_state,t.assessment_ref_sha256)=(true,'SEALED',b.assessment_ref_sha256)
      AND (b.evidence_state,b.consumption_disposition,b.assessment_present,b.assessment_state)=('VALIDATED','USABLE',true,'SEALED')
      AND ((t.arm_id,t.arm_code,t.a1_binding_id,t.a1_binding_sha256)=(b.a1_arm_id,b.a1_arm_code,b.binding_id,b.binding_sha256)
        OR (t.arm_id,t.arm_code,t.a2_binding_id,t.a2_binding_sha256)=(b.a2_arm_id,b.a2_arm_code,b.binding_id,b.binding_sha256))
      AND q.state='SEALED' AND q.sealed_at IS NOT NULL AND b.failure_code IS NULL
      AND t.baseline_target_quantity>t.current_quantity AND t.baseline_target_quantity=l.baseline_target_quantity
      AND t.current_quantity=t.treated_target_quantity AND t.current_quantity=l.current_quantity
      AND l.current_quantity=l.proposed_target_quantity AND l.current_quantity=r.current_quantity
      AND r.current_quantity=r.accepted_target_quantity AND r.accepted_delta_quantity=0
      AND r.current_quantity>=0 AND r.current_quantity<'Infinity'::numeric AND r.lot_size>0 AND r.lot_size<'Infinity'::numeric
      AND r.verdict='ACCEPT' AND r.reason_code='ACCEPTED'
$body$;

CREATE FUNCTION dayu_shadow_execution._read_peer_no_effect_source_v1(
    p_tenant uuid,p_proposal uuid,p_proposal_version bigint,p_proposal_sha256 char(64)
) RETURNS TABLE(risk dayu_platform.risk_verdicts,execution_window_id uuid,assessment_execution_evidence_id uuid,
    evidence_version bigint,evidence_sha256 char(64),source_bytes bytea)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT * FROM dayu_shadow_execution._read_peer_no_effect_source_v1($1,$2,$3,$4,NULL,NULL,NULL,NULL)
$body$;

CREATE FUNCTION dayu_shadow_execution._commit_peer_no_effect_v1(
    p_tenant uuid,p_proposal uuid,p_proposal_version bigint,p_proposal_sha256 char(64),
    p_ordinal integer,p_line_sha256 char(64),p_risk uuid,p_risk_sha256 char(64)
) RETURNS TABLE(checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    effect dayu_platform.execution_effect_bundles,admission dayu_platform.shadow_admission_receipts,
    authority dayu_platform.shadow_projection_receipts)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    reread record;
    risk dayu_platform.risk_verdicts%ROWTYPE;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    planned dayu_platform.shadow_projection_receipts%ROWTYPE;
    stored_effect dayu_platform.execution_effect_bundles%ROWTYPE;
    stored_admission dayu_platform.shadow_admission_receipts%ROWTYPE;
    expected dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    scope jsonb;
    document bytea;
    operation_key char(64);
    stamp timestamptz;
    cash_rows json;
    lot_rows json;
    step integer;
    replay boolean;
    invalid constant text:='SHADOW_PEER_NO_EFFECT_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_peer_no_effect_source_v1(
        p_tenant,p_proposal,p_proposal_version,p_proposal_sha256,p_ordinal,p_line_sha256,p_risk,p_risk_sha256);
    risk:=source.risk;
    -- 原 O44 会重取组合锁。所有后续观察按 Q15、Q48、现金、持仓顺序获取。
    SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)=
          (risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
           risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256) AND p.state='OPEN' FOR UPDATE;
    SELECT * INTO STRICT reread FROM dayu_shadow_execution._read_peer_no_effect_source_v1(
        p_tenant,p_proposal,p_proposal_version,p_proposal_sha256,p_ordinal,p_line_sha256,p_risk,p_risk_sha256);
    IF reread.source_bytes IS DISTINCT FROM source.source_bytes THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid;
    END IF;

    scope:=pg_catalog.to_jsonb(risk)-ARRAY['baseline_allocation_batch_id','baseline_version','baseline_sha256',
        'baseline_line_ordinal','baseline_line_sha256','treatment_line_id','treatment_line_version','treatment_line_sha256',
        'proposal_id','proposal_version','proposal_sha256','proposal_line_ordinal','proposal_line_sha256','risk_verdict_id',
        'verdict_sha256','verdict','current_quantity','accepted_target_quantity','accepted_delta_quantity','lot_size',
        'reason_code','portfolio_snapshot_sha256','market_snapshot_sha256','risk_policy_sha256','created_at']
        ||pg_catalog.jsonb_build_object('execution_window_id',source.execution_window_id);
    expected:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,scope);
    expected.checkpoint_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
        pg_catalog.json_build_array('DAYU_PEER_CONTINUATION_CHECKPOINT_V1',scope),1));
    expected.checkpoint_version:=1;
    expected.supersession_version:=0;
    expected.assessment_execution_evidence_id:=source.assessment_execution_evidence_id;
    expected.evidence_version:=source.evidence_version;
    expected.evidence_sha256:=source.evidence_sha256;
    document:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema','investment.peer-no-effect-candidate/v1','scope',scope,'checkpoint_id',expected.checkpoint_id,
        'source_sha256',pg_catalog.encode(pg_catalog.sha256(source.source_bytes),'hex')),1);
    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_PEER_NO_EFFECT_OPERATION_V1',document);
    effect:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,
        pg_catalog.to_jsonb(risk)||scope||pg_catalog.jsonb_build_object('effect_kind','ADMISSION','effect_ordinal',0,
            'effect_bundle_version',1,'effect_key_sha256',operation_key,'execution_effect_bundle_id',
            dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('PEER_NO_EFFECT:'||operation_key::text,'UTF8'))));
    SELECT e.* INTO stored_effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)=(p_tenant,effect.execution_effect_bundle_id,1);
    replay:=FOUND;
    SELECT q.* INTO checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(p_tenant,expected.checkpoint_id,1) FOR UPDATE;

    IF replay THEN
        IF checkpoint.checkpoint_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        stamp:=stored_effect.created_at;
        expected.created_at:=checkpoint.created_at;
        expected.row_version:=3;
        expected.state:='NO_EFFECT_CLOSED';
        expected.closed_at:=stamp;
        expected.consumption_disposition:='USABLE';
        expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
        IF checkpoint IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        SELECT a.* INTO STRICT planned FROM dayu_platform.shadow_projection_receipts a
        WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version,a.subject_kind,a.economic_operation_key_sha256)=
             (p_tenant,portfolio.portfolio_id,portfolio.portfolio_version,'ECONOMIC_COMMIT',operation_key);
        effect.cash_projection_before_root_sha256:=stored_effect.cash_projection_before_root_sha256;
        effect.lot_projection_before_root_sha256:=stored_effect.lot_projection_before_root_sha256;
    ELSE
        IF NOT EXISTS (
            SELECT 1 FROM dayu_platform.quant_experiment_units u
            WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                   u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256)
                =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,
                  risk.decision_batch_id,risk.decision_batch_version,risk.decision_batch_sha256,
                  risk.unit_id,risk.unit_version,risk.unit_sha256)
              AND (u.unit_state,u.eligibility_result)=('ELIGIBLE','ELIGIBLE')
        ) OR checkpoint.checkpoint_id IS NOT NULL OR portfolio.head_economic_commit_ordinal<>1 OR EXISTS (
            SELECT 1 FROM dayu_platform.execution_effect_bundles e
            WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
        ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        SELECT pg_catalog.json_agg(dayu_shadow_execution._admission_pre_e_native_v5(c::dayu_platform.shadow_cash_accounts)
                                   ORDER BY c.cash_account_id)
        INTO cash_rows FROM (SELECT a.* FROM dayu_platform.shadow_cash_accounts a
            WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
            ORDER BY a.cash_account_id FOR UPDATE) c;
        SELECT pg_catalog.json_agg(dayu_shadow_execution._admission_pre_e_native_v5(l::dayu_platform.shadow_position_lots)
                                   ORDER BY l.lot_id)
        INTO lot_rows FROM (SELECT a.* FROM dayu_platform.shadow_position_lots a
            WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
            ORDER BY a.lot_id FOR UPDATE) l;
        IF cash_rows IS NULL OR (lot_rows IS NULL AND p_ordinal IS NULL) OR (SELECT
            CASE WHEN p_ordinal IS NULL THEN pg_catalog.sum(l.settled_quantity) ELSE coalesce(pg_catalog.sum(l.settled_quantity),0) END
            FROM dayu_platform.shadow_position_lots l WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.security_id)=
                (p_tenant,portfolio.portfolio_id,portfolio.portfolio_version,risk.security_id)) IS DISTINCT FROM risk.current_quantity
           OR EXISTS(SELECT 1 FROM dayu_platform.shadow_reservations r WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version)=
                     (p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT * INTO STRICT reread FROM dayu_shadow_execution._read_peer_no_effect_source_v1(
            p_tenant,p_proposal,p_proposal_version,p_proposal_sha256,p_ordinal,p_line_sha256,p_risk,p_risk_sha256);
        IF reread.source_bytes IS DISTINCT FROM source.source_bytes THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid; END IF;
        effect.cash_projection_before_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_PEER_NO_EFFECT_CASH_V1',
            dayu_platform.encode_pg_retained_json_value_v1(cash_rows,1));
        effect.lot_projection_before_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_PEER_NO_EFFECT_LOT_V1',
            dayu_platform.encode_pg_retained_json_value_v1(coalesce(lot_rows,'[]'::json),1));
        stamp:=pg_catalog.clock_timestamp();
        expected.created_at:=stamp;
        expected.row_version:=0;
        expected.state:='PENDING_ASSESSMENT';
        expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
        INSERT INTO dayu_platform.unit_arm_continuation_checkpoints (tenant_id,experiment_id,experiment_version,
            experiment_config_sha256,decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,checkpoint_id,checkpoint_version,
            assessment_execution_evidence_id,evidence_version,evidence_sha256,execution_window_id,state,supersession_version,
            checkpoint_sha256,row_version,created_at)
        VALUES (expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
            expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,expected.unit_id,
            expected.unit_version,expected.unit_sha256,expected.candidate_id,expected.security_id,expected.arm_id,expected.arm_code,
            expected.portfolio_id,expected.portfolio_version,expected.portfolio_sha256,expected.checkpoint_id,expected.checkpoint_version,
            expected.assessment_execution_evidence_id,expected.evidence_version,expected.evidence_sha256,expected.execution_window_id,
            expected.state,expected.supersession_version,expected.checkpoint_sha256,expected.row_version,expected.created_at)
        RETURNING * INTO STRICT checkpoint;
        IF checkpoint IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        planned:=dayu_platform._economic_plan_authority_v1_internal(portfolio,operation_key,'ADMISSION',document,stamp);
    END IF;

    authority:=dayu_platform._append_shadow_projection_receipt_v1_internal(p_tenant,portfolio.portfolio_id,
        portfolio.portfolio_version,'ECONOMIC_COMMIT',NULL,operation_key,'ADMISSION',document,stamp);
    IF authority IS DISTINCT FROM planned OR authority.economic_commit_ordinal<>2 OR authority.prior_commit_ordinal<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    effect:=pg_catalog.jsonb_populate_record(effect,pg_catalog.jsonb_build_object(
        'economic_commit_ordinal',authority.economic_commit_ordinal,'economic_manifest_root_sha256',authority.economic_manifest_root_sha256,
        'economic_commit_sha256',authority.economic_commit_sha256,'created_at',stamp,'expected_order_event_count',0,
        'expected_fill_count',0,'expected_fee_accrual_count',0,'expected_admission_reservation_membership_count',0,
        'expected_reservation_delta_count',0,'expected_ledger_transaction_count',0,'expected_ledger_posting_count',0,
        'expected_settlement_obligation_count',0,'expected_checkpoint_count',1,'expected_reversal_manifest_count',0,
        'expected_cash_created_count',0,'expected_cash_updated_count',0,'expected_lot_created_count',0,'expected_lot_updated_count',0,
        'expected_child_count',1,'cash_projection_after_root_sha256',effect.cash_projection_before_root_sha256,
        'lot_projection_after_root_sha256',effect.lot_projection_before_root_sha256));
    effect.child_manifest_bytes:=dayu_shadow_execution._peer_no_effect_child_manifest_v1(effect,expected,2);
    effect.child_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes);
    effect.effect_bundle_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
        pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'));
    admission:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_admission_receipts,
        pg_catalog.to_jsonb(effect)||pg_catalog.jsonb_build_object('admission_id',dayu_platform._economic_uuid_v1_internal(
                pg_catalog.convert_to('PEER_NO_EFFECT_ADMISSION:'||operation_key::text,'UTF8')),
            'current_quantity',risk.current_quantity,'accepted_target_quantity',risk.current_quantity,'accepted_delta_quantity',0,
            'ordered_quantity',0,'lot_size',risk.lot_size,'expected_reservation_member_count',0,'reservation_manifest_root_sha256',
            dayu_platform._economic_hash_v1_internal('DAYU_PEER_NO_EFFECT_RESERVATION_SET_V1',pg_catalog.convert_to('[]','UTF8'))));
    admission.admission_fingerprint:=dayu_shadow_execution._buy_admission_receipt_hash_v1(admission);
    IF replay THEN
        SELECT a.* INTO STRICT stored_admission FROM dayu_platform.shadow_admission_receipts a
        WHERE (a.tenant_id,a.admission_id)=(p_tenant,admission.admission_id);
        IF stored_effect IS DISTINCT FROM effect OR stored_admission IS DISTINCT FROM admission THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        INSERT INTO dayu_platform.execution_effect_bundles SELECT (effect).*;
        INSERT INTO dayu_platform.shadow_admission_receipts SELECT (admission).*;
        FOR step IN 1..3 LOOP
            expected.state:=CASE step WHEN 1 THEN 'TREATMENT_TERMINAL' WHEN 2 THEN 'PROPOSAL_INCLUDED' ELSE 'NO_EFFECT_CLOSED' END;
            expected.row_version:=step;
            expected.consumption_disposition:='USABLE';
            expected.closed_at:=CASE WHEN step=3 THEN stamp END;
            expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
            UPDATE dayu_platform.unit_arm_continuation_checkpoints q SET state=expected.state,row_version=expected.row_version,
                consumption_disposition=expected.consumption_disposition,closed_at=expected.closed_at,checkpoint_sha256=expected.checkpoint_sha256
            WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(p_tenant,expected.checkpoint_id,1)
              AND q IS NOT DISTINCT FROM checkpoint RETURNING q.* INTO STRICT checkpoint;
            IF checkpoint IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        END LOOP;
    END IF;
    IF dayu_platform._ledger_effect_plan_v2(p_tenant,effect.execution_effect_bundle_id,1)::jsonb IS DISTINCT FROM '[]'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF NOT replay THEN
        UPDATE dayu_platform.shadow_portfolios p SET head_economic_commit_ordinal=authority.economic_commit_ordinal,
            head_economic_manifest_root_sha256=authority.economic_manifest_root_sha256,
            head_economic_commit_sha256=authority.economic_commit_sha256,row_version=portfolio.row_version+1
        WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
          AND p IS NOT DISTINCT FROM portfolio;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid; END IF;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._commit_peer_no_effect_v1(
    p_tenant uuid,p_proposal uuid,p_proposal_version bigint,p_proposal_sha256 char(64)
) RETURNS TABLE(checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    effect dayu_platform.execution_effect_bundles,admission dayu_platform.shadow_admission_receipts,
    authority dayu_platform.shadow_projection_receipts)
LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT * FROM dayu_shadow_execution._commit_peer_no_effect_v1($1,$2,$3,$4,NULL,NULL,NULL,NULL)
$body$;

ALTER FUNCTION dayu_shadow_execution._peer_no_effect_child_manifest_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.unit_arm_continuation_checkpoints,bigint) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_peer_no_effect_source_v1(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._commit_peer_no_effect_v1(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_peer_no_effect_source_v1(uuid,uuid,bigint,character,integer,character,uuid,character)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._commit_peer_no_effect_v1(uuid,uuid,bigint,character,integer,character,uuid,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._peer_no_effect_child_manifest_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.unit_arm_continuation_checkpoints,bigint),
    dayu_shadow_execution._read_peer_no_effect_source_v1(uuid,uuid,bigint,character),
    dayu_shadow_execution._commit_peer_no_effect_v1(uuid,uuid,bigint,character),
    dayu_shadow_execution._read_peer_no_effect_source_v1(uuid,uuid,bigint,character,integer,character,uuid,character),
    dayu_shadow_execution._commit_peer_no_effect_v1(uuid,uuid,bigint,character,integer,character,uuid,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

CREATE FUNCTION dayu_platform.commit_staged_peer_cap_no_effect_v1(
    p_tenant uuid,p_proposal uuid,p_version bigint,p_proposal_sha256 char(64),
    p_ordinal integer,p_line_sha256 char(64),p_risk uuid,p_risk_sha256 char(64)
) RETURNS TABLE(checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    effect dayu_platform.execution_effect_bundles,admission dayu_platform.shadow_admission_receipts,
    authority dayu_platform.shadow_projection_receipts)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    invalid constant text:='SHADOW_PEER_NO_EFFECT_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF p_ordinal IS NULL OR current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT selected FROM dayu_shadow_execution._read_peer_no_effect_source_v1(
        p_tenant,p_proposal,p_version,p_proposal_sha256,p_ordinal,p_line_sha256,p_risk,p_risk_sha256);
    -- 精确 Q42 已存在。O27 因此复算已封存的完整人口，不写行，也不要求当前组合仍是开仓截面。
    PERFORM 1 FROM dayu_platform.materialize_staged_o27_opening_risk_v1(
        p_tenant,(selected.risk).experiment_id,(selected.risk).experiment_version,(selected.risk).experiment_config_sha256,
        (selected.risk).decision_batch_id,(selected.risk).decision_batch_version,(selected.risk).decision_batch_sha256,
        p_proposal,p_version,p_proposal_sha256) v
    WHERE (v.risk_verdict_id,v.verdict_sha256)=(p_risk,p_risk_sha256);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN QUERY SELECT * FROM dayu_shadow_execution._commit_peer_no_effect_v1(
        p_tenant,p_proposal,p_version,p_proposal_sha256,p_ordinal,p_line_sha256,p_risk,p_risk_sha256);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform.commit_staged_peer_cap_no_effect_v1(uuid,uuid,bigint,character,integer,character,uuid,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.commit_staged_peer_cap_no_effect_v1(uuid,uuid,bigint,character,integer,character,uuid,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_shadow_fill_publisher;
GRANT EXECUTE ON FUNCTION dayu_platform.commit_staged_peer_cap_no_effect_v1(uuid,uuid,bigint,character,integer,character,uuid,character)
TO dayu_platform_system_executor;
