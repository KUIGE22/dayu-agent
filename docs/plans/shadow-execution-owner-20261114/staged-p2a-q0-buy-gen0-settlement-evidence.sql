-- 隔离补充约束，只证明当前原生 Q0 首笔全量 BUY 的两条 generation-0 边。
-- P2a 物理守卫仍独立启用。这里不覆盖直接结算、修复、逆转或其他 C48 边。
CREATE FUNCTION dayu_shadow_execution._assert_p2a_q0_buy_admission_history_v1(
    p_filled dayu_platform.unit_arm_continuation_checkpoints,
    p_fill dayu_platform.execution_effect_bundles,
    p_retained dayu_shadow_execution.buy_fill_replay_v1
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    a dayu_platform.shadow_admission_receipts%ROWTYPE;
    m dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    r dayu_platform.shadow_projection_receipts%ROWTYPE;
    e dayu_platform.execution_effect_bundles%ROWTYPE;
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    saved dayu_shadow_execution.buy_admission_replay_v1%ROWTYPE;
    prior dayu_platform.unit_arm_continuation_checkpoints;
    pre_e jsonb;
    fill_manifest jsonb;
    member_spec jsonb;
    tx dayu_shadow_execution.ledger_transaction_ref_v1;
    root char(64);
    invalid constant text:='SHADOW_P2A_Q0_BUY_ADMISSION_EVIDENCE_INVALID';
BEGIN
    SELECT x.* INTO STRICT a FROM dayu_platform.shadow_admission_receipts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
           x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
           x.portfolio_sha256,x.execution_window_id)
        =(p_filled.tenant_id,p_filled.experiment_id,p_filled.experiment_version,p_filled.experiment_config_sha256,
          p_filled.decision_batch_id,p_filled.decision_batch_version,p_filled.decision_batch_sha256,p_filled.unit_id,
          p_filled.unit_version,p_filled.unit_sha256,p_filled.candidate_id,p_filled.security_id,p_filled.arm_id,
          p_filled.arm_code,p_filled.portfolio_id,p_filled.portfolio_version,p_filled.portfolio_sha256,p_filled.execution_window_id);
    SELECT x.* INTO STRICT e FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        =(a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256);
    SELECT x.* INTO STRICT m FROM dayu_platform.shadow_admission_reservation_memberships x
    WHERE (x.tenant_id,x.admission_id)=(a.tenant_id,a.admission_id);
    SELECT x.* INTO STRICT r FROM dayu_platform.shadow_projection_receipts x
    WHERE (x.tenant_id,x.projection_receipt_id,x.projection_receipt_version,x.projection_receipt_sha256)
        =(m.tenant_id,m.reservation_projection_receipt_id,m.reservation_projection_receipt_version,
          m.reservation_projection_receipt_sha256);
    SELECT x.* INTO STRICT saved FROM dayu_shadow_execution.buy_admission_replay_v1 x
    WHERE (x.tenant_id,x.request_id)=(p_retained.tenant_id,p_retained.request_id);
    SELECT x.* INTO STRICT q FROM dayu_shadow_execution.shadow_execution_requests x
    WHERE (x.tenant_id,x.request_id)=(saved.tenant_id,saved.request_id);
    PERFORM dayu_shadow_execution._assert_buy_admission_replay_v1(q,saved);
    PERFORM dayu_shadow_execution._assert_actual_buy_admission_effect_v1(e);
    tx:=((saved.result).transactions)[1];
    pre_e:=dayu_platform.parse_pg_retained_canonical_document_v1(saved.pre_e_bytes)::jsonb;
    root:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_PRE_E_INTENT_V5',saved.pre_e_bytes);
    fill_manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(p_fill.child_manifest_bytes)::jsonb;
    SELECT pg_catalog.jsonb_object_agg(x->>'name',x->'value') INTO member_spec
    FROM pg_catalog.jsonb_array_elements(pre_e->14->0) x;

    -- PRE_E 固定了真实准入前的完整 Q48。由 captured FILL 行反推这唯一前驱并重算原摘要。
    prior:=pg_catalog.jsonb_populate_record(p_filled,(SELECT pg_catalog.jsonb_object_agg(k,NULL)
        FROM pg_catalog.jsonb_object_keys(dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_fill)) k));
    prior.state:='PROPOSAL_INCLUDED';
    prior.row_version:=p_filled.row_version-1;
    prior.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(prior);

    IF pre_e->17 IS DISTINCT FROM dayu_platform._economic_q048_full_json_v1_internal(prior)::jsonb
       OR fill_manifest->'families'->'checkpoints' IS DISTINCT FROM pg_catalog.jsonb_build_array(
            dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(p_fill,prior))
       OR ROW(e.proposal_id,e.proposal_version,e.proposal_sha256,e.risk_verdict_id,e.verdict_sha256)
          IS DISTINCT FROM ROW(p_fill.proposal_id,p_fill.proposal_version,p_fill.proposal_sha256,
                               p_fill.risk_verdict_id,p_fill.verdict_sha256)
       OR (a.side,a.expected_reservation_member_count,a.reservation_manifest_root_sha256,a.effect_key_sha256)
          IS DISTINCT FROM ('BUY',1,root,saved.operation_key)
       OR (a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
          IS DISTINCT FROM ((((saved.result).effects)[1]).effect_id,(((saved.result).effects)[1]).effect_version,
                            (((saved.result).effects)[1]).effect_sha256)
       OR a.admission_fingerprint IS DISTINCT FROM dayu_shadow_execution._buy_admission_receipt_hash_v1(a)
       OR m.member_sha256 IS DISTINCT FROM dayu_shadow_execution._buy_admission_member_hash_v1(m)
       OR (m.admission_effect_key_sha256,m.reservation_manifest_root_sha256,m.membership_ordinal,
           m.resource_kind,m.reservation_purpose)
            IS DISTINCT FROM (a.effect_key_sha256,root,0,'CASH','BUY_CASH_CEILING')
       OR pg_catalog.jsonb_array_length(pre_e->14) IS DISTINCT FROM 1
       OR member_spec IS DISTINCT FROM pg_catalog.jsonb_build_object(
            'membership_ordinal',0,'reservation_purpose',m.reservation_purpose,'resource_kind',m.resource_kind,
            'required_amount',dayu_platform.knowledge_numeric_json_v1(m.required_amount)::json,
            'cash_account_id',m.reservation_cash_account_id,'cash_currency',m.reservation_cash_currency,
            'position_lot_id',NULL,'position_security_id',NULL,'position_lot_creation_sha256',NULL,
            'resource_identity_sha256',m.reservation_resource_identity_sha256)
       OR m.reservation_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_RESERVATION_V5:'||root::text||':0','UTF8'))
       OR (r.subject_kind,r.reservation_id,r.reservation_creation_sha256,r.observed_row_version,r.observed_projection_sha256,
           r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256,r.economic_operation_key_sha256)
          IS DISTINCT FROM ( 'RESERVATION',m.reservation_id,m.reservation_creation_sha256,m.reservation_observed_row_version,
            m.reservation_observed_projection_sha256,e.economic_commit_ordinal,e.economic_manifest_root_sha256,
            e.economic_commit_sha256,e.effect_key_sha256)
       OR r.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(r),'UTF8'))
    THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(
        a.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,tx.ledger_transaction_id,tx.transaction_version);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._guard_p2a_q0_buy_gen0_settlement_evidence_v1()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    saved dayu_shadow_execution.buy_fill_replay_v1%ROWTYPE;
    witness dayu_shadow_execution.settlement_delegation_receipts_v1%ROWTYPE;
    filled dayu_platform.unit_arm_continuation_checkpoints;
    fill_effect dayu_platform.execution_effect_bundles%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    effect_ref dayu_shadow_execution.economic_effect_ref_v1;
    q77 dayu_platform.settlement_job_request_receipts%ROWTYPE;
    pending dayu_platform.shadow_settlement_obligations;
    confirmed dayu_platform.shadow_settlement_obligations;
    due dayu_platform.shadow_settlement_obligations;
    expected_confirm dayu_platform.shadow_settlement_obligation_events;
    created dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    events dayu_platform.shadow_settlement_obligation_events[];
    txs dayu_platform.shadow_ledger_transactions[];
    posts dayu_platform.shadow_ledger_postings[];
    authority dayu_platform.shadow_projection_receipts%ROWTYPE;
    manifest jsonb;
    expected_child jsonb;
    scope jsonb;
    invalid constant text:='SHADOW_P2A_Q0_BUY_GEN0_SETTLEMENT_EVIDENCE_INVALID';
BEGIN
    IF TG_RELID<>'dayu_platform.unit_arm_continuation_checkpoints'::regclass OR TG_OP<>'UPDATE'
       OR TG_WHEN<>'AFTER' OR TG_LEVEL<>'ROW' OR pg_catalog.pg_my_temp_schema()<>0
       OR NEW.tenant_id::text IS DISTINCT FROM pg_catalog.current_setting('app.tenant_id',true) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
           x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
           x.portfolio_sha256,x.execution_window_id)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.decision_batch_id,NEW.decision_batch_version,NEW.decision_batch_sha256,NEW.unit_id,
          NEW.unit_version,NEW.unit_sha256,NEW.candidate_id,NEW.security_id,NEW.arm_id,
          NEW.arm_code,NEW.portfolio_id,NEW.portfolio_version,NEW.portfolio_sha256,NEW.execution_window_id);
    SELECT x.* INTO STRICT witness FROM dayu_shadow_execution.settlement_delegation_receipts_v1 x
    WHERE (x.tenant_id,x.obligation_id)=(ob.tenant_id,ob.obligation_id);
    filled:=witness.checkpoint_before;
    SELECT x.* INTO STRICT fill_effect FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        =(ob.tenant_id,ob.created_effect_bundle_id,ob.created_effect_bundle_version,ob.created_effect_bundle_sha256);
    SELECT x.* INTO STRICT saved FROM dayu_shadow_execution.buy_fill_replay_v1 x
    WHERE x.tenant_id=ob.tenant_id AND (x.obligation_created).obligation_id=ob.obligation_id;
    effect_ref:=((saved.result).effects)[1];
    pending:=dayu_platform._stage_o15_created_projection_v1(ob);
    created:=dayu_platform._stage_o15_gen0_created_event_v1(pending);
    SELECT r.* INTO STRICT q77 FROM dayu_platform.settlement_job_request_receipts r
    WHERE (r.tenant_id,r.job_run_id,r.request_identity_sha256)
        =(ob.tenant_id,ob.continuation_job_run_id,ob.continuation_request_identity_sha256);
    confirmed:=dayu_platform._stage_o15_confirmed_projection_v1(pending,q77);
    SELECT pg_catalog.array_agg(x ORDER BY x.event_ordinal) INTO events
    FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id)=(ob.tenant_id,ob.obligation_id);
    expected_confirm:=dayu_platform._stage_o15_confirm_event_v1(created,confirmed,q77.created_at);
    expected_confirm.knowledge_commit_ordinal:=(events[2]).knowledge_commit_ordinal;
    expected_confirm.knowledge_manifest_root_sha256:=(events[2]).knowledge_manifest_root_sha256;
    expected_confirm.knowledge_commit_sha256:=(events[2]).knowledge_commit_sha256;
    IF (ob.continuation_generation,ob.enqueue_state,fill_effect.arm_code,fill_effect.effect_kind,fill_effect.created_at)
         IS DISTINCT FROM (0,'CONFIRMED','Q0','FILL',ob.created_at)
       OR pg_catalog.cardinality((saved.result).effects) IS DISTINCT FROM 1
       OR (effect_ref.effect_id,effect_ref.effect_version,effect_ref.effect_sha256,effect_ref.economic_operation_key_sha256)
          IS DISTINCT FROM (fill_effect.execution_effect_bundle_id,fill_effect.effect_bundle_version,
                            fill_effect.effect_bundle_sha256,fill_effect.effect_key_sha256)
       OR fill_effect.effect_key_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_INITIAL_BUY_FILL_OPERATION_KEY_V1',saved.operation_bytes)
       OR fill_effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(fill_effect),'UTF8'))
       OR fill_effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',fill_effect.child_manifest_bytes)
       OR created IS DISTINCT FROM saved.obligation_created
       OR events[2] IS DISTINCT FROM expected_confirm
       OR NOT dayu_shadow_execution._p2a_delegation_witness_valid_v1(
            ob,witness,CASE ob.economic_state WHEN 'SETTLED' THEN ob.closed_at ELSE (witness.checkpoint_after).closed_at END)
    THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(
        ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    PERFORM dayu_shadow_execution._assert_p2a_q0_buy_admission_history_v1(filled,fill_effect,saved);
    IF OLD.state='FILLED_SETTLEMENT_PENDING' THEN
        IF OLD IS DISTINCT FROM filled OR NEW IS DISTINCT FROM witness.checkpoint_after
           OR (ob.economic_state='PENDING_T1' AND (
               pg_catalog.cardinality(events) IS DISTINCT FROM 2
               OR ob IS DISTINCT FROM confirmed))
           OR ob.economic_state NOT IN ('PENDING_T1','SETTLED') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_shadow_execution._verify_buy_fill_ledger_v1(fill_effect);
        RETURN NULL;
    END IF;

    IF OLD IS DISTINCT FROM witness.checkpoint_after
       OR (ob.economic_state,pg_catalog.cardinality(events),(events[3]).event_kind,(events[4]).event_kind)
          IS DISTINCT FROM ('SETTLED',4,'DUE','SETTLED')
       OR ((events[3]).prior_event_ordinal,(events[3]).prior_event_sha256,
           (events[3]).prior_row_version,(events[3]).prior_continuation_sha256)
          IS DISTINCT FROM ((events[2]).event_ordinal,(events[2]).event_sha256,
                            (events[2]).new_row_version,(events[2]).new_continuation_sha256)
       OR NOT dayu_shadow_execution._p2a_settled_checkpoint_clock_v1(NEW,(events[4]).created_at)
    THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        =(ob.tenant_id,ob.last_effect_bundle_id,ob.last_effect_bundle_version,ob.last_effect_bundle_sha256);
    due:=confirmed;
    due.economic_state:='DUE';
    due.row_version:=confirmed.row_version+1;
    due.continuation_sha256:=dayu_platform._normal_settlement_q021_hash_v1_internal(due);
    IF ob IS DISTINCT FROM dayu_platform._normal_settlement_plan_q021_v1_internal(due,effect,(events[4]).created_at)
       OR ((events[3]).new_row_version,(events[3]).new_continuation_sha256)
          IS DISTINCT FROM (due.row_version,due.continuation_sha256)
       OR ((events[4]).prior_event_ordinal,(events[4]).prior_event_sha256,
           (events[4]).prior_row_version,(events[4]).prior_continuation_sha256)
          IS DISTINCT FROM ((events[3]).event_ordinal,(events[3]).event_sha256,due.row_version,due.continuation_sha256)
    THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    scope:=dayu_shadow_execution._buy_fill_effect_identity_v1(effect)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    expected_child:=pg_catalog.jsonb_build_array(pg_catalog.jsonb_build_object('child_ordinal',0,
        'identity',scope||pg_catalog.jsonb_build_object('checkpoint_id',NEW.checkpoint_id,'checkpoint_version',NEW.checkpoint_version),
        'detail',pg_catalog.jsonb_build_object('checkpoint_id',NEW.checkpoint_id,'prior_row_version',OLD.row_version,
                                              'new_row_version',NEW.row_version,'edge','C_ALL_SETTLED')));
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(effect.child_manifest_bytes)::jsonb;
    SELECT x.* INTO STRICT authority FROM dayu_platform.shadow_projection_receipts x
    WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version,x.authority_commit_ordinal,
           x.authority_manifest_root_sha256,x.authority_commit_sha256)
        =(effect.tenant_id,effect.portfolio_id,effect.portfolio_version,effect.economic_commit_ordinal,
          effect.economic_manifest_root_sha256,effect.economic_commit_sha256)
      AND x.subject_kind='ECONOMIC_COMMIT';
    IF effect.effect_kind IS DISTINCT FROM 'SETTLEMENT' OR effect.created_at IS DISTINCT FROM ob.closed_at
       OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
       OR effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)
       OR manifest->'families'->'checkpoints' IS DISTINCT FROM expected_child
       OR (authority.economic_operation_kind,authority.economic_operation_key_sha256,authority.created_at)
          IS DISTINCT FROM ('SETTLEMENT',effect.effect_key_sha256,ob.closed_at)
       OR authority.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
            pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(authority),'UTF8'))
    THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT pg_catalog.array_agg(x ORDER BY x.economic_transaction_ordinal) INTO txs FROM dayu_platform.shadow_ledger_transactions x
    WHERE (x.tenant_id,x.effect_effect_bundle_id,x.effect_effect_bundle_version,x.effect_effect_bundle_sha256)
        =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256);
    SELECT pg_catalog.array_agg(p ORDER BY p.posting_ordinal) INTO posts
    FROM pg_catalog.unnest(txs) t JOIN dayu_platform.shadow_ledger_postings p
      USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint);
    IF pg_catalog.cardinality(txs) IS DISTINCT FROM 1 OR pg_catalog.cardinality(posts) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._normal_settlement_population_v1_internal(ob.tenant_id,ob.portfolio_id,ob.portfolio_version);
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(txs[1],'SETTLEMENT','T1_RELEASE',posts);
    PERFORM dayu_platform._ledger_original_relations_v2(ob.tenant_id,(txs[1]).ledger_transaction_id,(txs[1]).transaction_version);
    PERFORM dayu_platform._ledger_native_effect_operation_v1_internal(
        effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,txs,posts);
    PERFORM dayu_platform._ledger_effect_plan_v2(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version);
    RETURN NULL;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._assert_p2a_q0_buy_admission_history_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles,dayu_shadow_execution.buy_fill_replay_v1)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._guard_p2a_q0_buy_gen0_settlement_evidence_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_p2a_q0_buy_admission_history_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles,dayu_shadow_execution.buy_fill_replay_v1),
    dayu_shadow_execution._guard_p2a_q0_buy_gen0_settlement_evidence_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE CONSTRAINT TRIGGER ct_p2a_q0_buy_gen0_settlement_evidence_exact
AFTER UPDATE ON dayu_platform.unit_arm_continuation_checkpoints DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
WHEN (NEW.arm_code='Q0' AND ((OLD.state='FILLED_SETTLEMENT_PENDING' AND NEW.state='SETTLEMENT_DELEGATED')
                      OR (OLD.state='SETTLEMENT_DELEGATED' AND NEW.state='SETTLED')))
EXECUTE FUNCTION dayu_shadow_execution._guard_p2a_q0_buy_gen0_settlement_evidence_v1();
