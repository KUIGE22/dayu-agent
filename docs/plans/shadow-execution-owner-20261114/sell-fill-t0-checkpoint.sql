-- Staged first-full Q0 SELL T0. A new reviewed native deployment must wire the
-- Q48 CAS proof and the same child proof into both G04 validation paths.
-- Installing this component leaves the original transition guards in force.
CREATE FUNCTION dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,p_admission dayu_platform.execution_effect_bundles,
    p_effect dayu_platform.execution_effect_bundles,p_order_before dayu_platform.shadow_orders,p_fill dayu_platform.shadow_fills
) RETURNS TABLE(checkpoint_after dayu_platform.unit_arm_continuation_checkpoints,checkpoint_child json)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    scope jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    admission_scope jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_admission)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    order_doc jsonb:=pg_catalog.to_jsonb(p_order_before);
    fill_doc jsonb:=pg_catalog.to_jsonb(p_fill);
    expected_before dayu_platform.unit_arm_continuation_checkpoints;
    checkpoint_identity jsonb;
    invalid constant text:='SHADOW_SELL_T0_CHECKPOINT_INVALID';
BEGIN
    IF scope IS DISTINCT FROM admission_scope OR EXISTS (
        SELECT 1 FROM pg_catalog.jsonb_each(scope) s
        WHERE s.value='null'::jsonb OR s.value IS DISTINCT FROM order_doc->s.key OR s.value IS DISTINCT FROM fill_doc->s.key
    ) OR EXISTS (
        SELECT 1 FROM pg_catalog.jsonb_each(dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_admission)) s
        WHERE s.value='null'::jsonb OR s.value IS DISTINCT FROM order_doc->s.key
           OR s.value IS DISTINCT FROM order_doc->('created_'||pg_catalog.substr(s.key,6))
    ) OR (p_effect.arm_code IN ('Q0','A1','A2') AND (p_effect.effect_kind,p_effect.effect_ordinal,p_effect.effect_bundle_version)=('FILL',0,1)
        AND (p_admission.effect_kind,p_admission.effect_ordinal,p_admission.effect_bundle_version)=('ADMISSION',0,1)
        AND p_admission.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_admission),'UTF8'))
        AND p_admission.effect_key_sha256=p_order_before.admission_effect_key_sha256
        AND p_effect.effect_key_sha256 IS DISTINCT FROM p_admission.effect_key_sha256
        AND (p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256,p_effect.risk_verdict_id,p_effect.verdict_sha256)
            =(p_admission.proposal_id,p_admission.proposal_version,p_admission.proposal_sha256,p_admission.risk_verdict_id,p_admission.verdict_sha256)
        AND p_effect.economic_commit_ordinal::numeric=p_admission.economic_commit_ordinal::numeric+1
        AND (p_effect.expected_checkpoint_count,p_effect.expected_order_event_count,p_effect.expected_fill_count,
             p_effect.expected_fee_accrual_count,p_effect.expected_settlement_obligation_count,p_effect.expected_lot_created_count)=(1,1,1,1,0,0)
        AND p_order_before.side='SELL' AND p_order_before.state='ACCEPTED' AND p_order_before.order_version=1
        AND p_order_before.row_version=2 AND p_order_before.filled_quantity=0 AND p_order_before.closed_at IS NULL
        AND p_order_before.ordered_quantity=p_fill.quantity AND p_fill.quantity>0
        AND (p_fill.order_id,p_fill.order_version,p_fill.order_sha256)
            =(p_order_before.order_id,p_order_before.order_version,p_order_before.order_sha256)
        AND (p_fill.fill_side,p_fill.fill_ordinal,p_fill.bundle_effect_kind,p_fill.bundle_effect_ordinal,
             p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version)
            =('SELL',0,p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version)
        AND p_fill.effect_bundle_sha256 IS NOT DISTINCT FROM p_effect.effect_bundle_sha256
        AND pg_catalog.isfinite(p_effect.created_at) AND p_before.created_at<=p_order_before.created_at
        AND p_effect.created_at=p_fill.occurred_at AND p_effect.created_at>=p_order_before.created_at
        AND p_order_before.created_at=p_admission.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(p_fill);
    checkpoint_identity:=scope||pg_catalog.jsonb_build_object('checkpoint_id',dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('DAYU_BUY_CONTINUATION_CHECKPOINT_V1','UTF8')||pg_catalog.decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(scope::json,1)),'checkpoint_version',1);
    expected_before:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,
        checkpoint_identity||pg_catalog.jsonb_build_object('state','PROPOSAL_INCLUDED','row_version',2,
            'supersession_version',0,'created_at',p_before.created_at));
    IF p_effect.arm_code IN ('A1','A2') THEN
        IF (p_before.consumption_disposition='USABLE'
            AND num_nonnulls(p_before.assessment_execution_evidence_id,p_before.evidence_version,p_before.evidence_sha256)=3)
            IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        expected_before.assessment_execution_evidence_id:=p_before.assessment_execution_evidence_id;
        expected_before.evidence_version:=p_before.evidence_version;
        expected_before.evidence_sha256:=p_before.evidence_sha256;
        expected_before.consumption_disposition:='USABLE';
    END IF;
    expected_before.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected_before);
    IF p_before IS DISTINCT FROM expected_before THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    checkpoint_after:=pg_catalog.jsonb_populate_record(p_before,dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_effect));
    checkpoint_after.state:='SETTLED';
    checkpoint_after.row_version:=p_before.row_version+1;
    checkpoint_after.closed_at:=p_effect.created_at;
    checkpoint_after.checkpoint_sha256:=NULL;
    IF p_effect.effect_bundle_sha256 IS NOT NULL THEN
        IF (p_effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
                'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))
            AND p_effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
                'DAYU_EFFECT_CHILD_MANIFEST_V2',p_effect.child_manifest_bytes)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        checkpoint_after.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint_after);
    END IF;
    checkpoint_child:=pg_catalog.json_build_object('child_ordinal',0,'identity',checkpoint_identity,
        'detail',pg_catalog.json_build_object('checkpoint_id',p_before.checkpoint_id,'prior_row_version',p_before.row_version,
            'new_row_version',checkpoint_after.row_version,'edge','C_SELL_FILL_T0_SETTLED'));
    RETURN NEXT;
END;
$body$;

-- The zero-fee write candidate rederives the immutable leaves without requiring Q19
-- during G04 preflight. Its original historical G04 validation runs after posting.
CREATE FUNCTION dayu_shadow_execution._read_sell_fill_t0_native_evidence_v1(
    p_effect dayu_platform.execution_effect_bundles,p_order_before dayu_platform.shadow_orders
) RETURNS TABLE(admission dayu_platform.execution_effect_bundles,fill_row dayu_platform.shadow_fills,order_after dayu_platform.shadow_orders)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual_effect dayu_platform.execution_effect_bundles;
    actual_fee dayu_platform.shadow_fee_accruals;
    actual_event dayu_platform.shadow_order_events;
    policy dayu_platform.quant_policy_snapshots;
    prefix dayu_platform.shadow_order_events[];
    positive_population dayu_shadow_execution.sell_fill_fee_population_v1;
    fee_accrual_tx dayu_platform.shadow_ledger_transactions;
    fee_settlement_tx dayu_platform.shadow_ledger_transactions;
    members dayu_platform.shadow_admission_reservation_memberships[];
    member dayu_platform.shadow_admission_reservation_memberships;
    reserved_posting dayu_platform.shadow_ledger_postings;
    member_index integer;
    fee_surplus numeric;
    release_tx dayu_platform.shadow_ledger_transactions;
    release_debit dayu_platform.shadow_ledger_postings;
    release_credit dayu_platform.shadow_ledger_postings;
    release_posting_key jsonb;
    release_entry record;
    planned record;
    bound record;
    invalid constant text:='SHADOW_SELL_T0_EVIDENCE_INVALID';
BEGIN
    SELECT e.* INTO STRICT actual_effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
          =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    IF actual_effect IS DISTINCT FROM p_effect OR p_effect.effect_bundle_sha256 IS NULL
       OR p_effect.expected_settlement_obligation_count IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT admission FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
          =(p_order_before.tenant_id,p_order_before.created_effect_bundle_id,p_order_before.created_effect_bundle_version,
            p_order_before.created_effect_bundle_sha256);
    SELECT f.* INTO STRICT fill_row FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.order_id,f.order_version,f.fill_ordinal)
          =(p_order_before.tenant_id,p_order_before.order_id,p_order_before.order_version,0);
    SELECT f.* INTO STRICT actual_fee FROM dayu_platform.shadow_fee_accruals f
    WHERE (f.tenant_id,f.order_id,f.order_version,f.fee_ordinal)
          =(p_order_before.tenant_id,p_order_before.order_id,p_order_before.order_version,0);
    SELECT pg_catalog.array_agg(e ORDER BY e.event_ordinal) INTO prefix FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version)=(p_order_before.tenant_id,p_order_before.order_id,p_order_before.order_version)
      AND e.event_ordinal<2;
    SELECT e.* INTO STRICT actual_event FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version,e.event_ordinal)
          =(p_order_before.tenant_id,p_order_before.order_id,p_order_before.order_version,2);
    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_experiment_units u JOIN dayu_platform.quant_policy_snapshots p
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
           u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id)
          =(fill_row.tenant_id,fill_row.experiment_id,fill_row.experiment_version,fill_row.experiment_config_sha256,
            fill_row.decision_batch_id,fill_row.decision_batch_version,fill_row.decision_batch_sha256,
            fill_row.unit_id,fill_row.unit_version,fill_row.unit_sha256,fill_row.candidate_id,fill_row.security_id);
    SELECT p.* INTO STRICT planned FROM dayu_shadow_execution._plan_sell_fill_native_leaves_v1(
        p_order_before,prefix,policy,p_effect.effect_key_sha256,fill_row.price_minor,fill_row.market_snapshot_sha256,
        fill_row.simulation_policy_sha256,fill_row.occurred_at) p;
    IF (planned.fee_row).incremental_fee_minor=0 THEN
        IF (p_effect.expected_ledger_transaction_count,p_effect.expected_ledger_posting_count,
            p_effect.expected_reservation_delta_count) IS DISTINCT FROM (2,4,1) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        IF ((planned.fee_row).incremental_fee_minor>0
            AND (p_effect.expected_ledger_transaction_count,p_effect.expected_ledger_posting_count,
                 p_effect.expected_reservation_delta_count) IN ((4,8,2),(5,10,2))) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- G04 needs the physical Q48 before O14 inserts Q19 and Q20. Only the
        -- exact current-XID population can supply that pair before O14. The
        -- population reader requires the complete native ledger on replay.
        positive_population:=dayu_shadow_execution._read_sell_fill_positive_fee_population_v1(
            actual_fee,fill_row,p_order_before,policy);
        IF ROW(positive_population.effect,positive_population.fill_row,
               positive_population.fee_row,positive_population.order_event) IS DISTINCT FROM
            ROW(p_effect,fill_row,actual_fee,actual_event)
           OR (pg_catalog.cardinality(positive_population.transaction_rows),
               pg_catalog.cardinality(positive_population.posting_rows)) IS DISTINCT FROM
              (p_effect.expected_ledger_transaction_count,p_effect.expected_ledger_posting_count) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        fee_accrual_tx:=positive_population.transaction_rows[3];
        fee_settlement_tx:=positive_population.transaction_rows[4];

        -- The original admission membership is immutable across a later
        -- reversal of Q18. Its reserved resources must be the exact credits
        -- of the FILL_POSITION_SELL and FEE_SETTLEMENT ledger pairs.
        SELECT pg_catalog.array_agg(m ORDER BY m.membership_ordinal) INTO members
        FROM dayu_platform.shadow_admission_reservation_memberships m
        WHERE (m.tenant_id,m.admission_id)=(p_order_before.tenant_id,p_order_before.admission_id);
        IF pg_catalog.cardinality(members) IS DISTINCT FROM 2 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        FOR member_index IN 1..2 LOOP
            member:=members[member_index];
            reserved_posting:=positive_population.posting_rows[member_index*4];
            IF (member.membership_ordinal=member_index-1
                AND (member.admission_effect_key_sha256,member.reservation_manifest_root_sha256)
                    =(admission.effect_key_sha256,p_order_before.admission_reservation_manifest_root_sha256)
                AND member.member_sha256=dayu_shadow_execution._buy_admission_member_hash_v1(member)
                AND reserved_posting.posting_ordinal=1 AND reserved_posting.debit=0
                AND reserved_posting.credit=CASE member_index WHEN 1 THEN fill_row.quantity
                    ELSE (planned.fee_row).incremental_fee_minor END
                AND (reserved_posting.reservation_id,reserved_posting.reservation_effect_key_sha256,
                     reserved_posting.reservation_purpose,reserved_posting.reservation_resource_kind,
                     reserved_posting.reservation_resource_identity_sha256,reserved_posting.reservation_creation_sha256)
                    =(member.reservation_id,member.reservation_effect_key_sha256,member.reservation_purpose,
                      member.reservation_resource_kind,member.reservation_resource_identity_sha256,
                      member.reservation_creation_sha256)
                AND CASE member_index WHEN 1 THEN
                    (member.reservation_purpose,member.resource_kind,member.required_amount,
                     reserved_posting.account_kind,reserved_posting.position_lot_id,
                     reserved_posting.position_security_id,reserved_posting.position_lot_creation_sha256)
                        =('SELL_QUANTITY','QUANTITY',fill_row.quantity,'POSITION_RESERVED',member.reservation_position_lot_id,
                          member.reservation_position_security_id,member.reservation_position_lot_creation_sha256)
                ELSE
                    (member.reservation_purpose,member.resource_kind,
                     reserved_posting.account_kind,reserved_posting.cash_account_id,reserved_posting.cash_currency)
                        =('SELL_FEE_CASH_CEILING','CASH','CASH_RESERVED',
                          member.reservation_cash_account_id,member.reservation_cash_currency)
                END) IS NOT TRUE THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END LOOP;

        fee_surplus:=(members[2]).required_amount-(planned.fee_row).incremental_fee_minor;
        IF (fee_surplus>=0 AND p_effect.expected_ledger_transaction_count=
                CASE WHEN fee_surplus=0 THEN 4 ELSE 5 END) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF fee_surplus>0 THEN
            -- Reuse the exact cash account of FILL_CASH_SELL and the exact
            -- Q73 reserved account of FEE_SETTLEMENT. Rebuild native Q19/Q20
            -- identities and hashes for the additional release without reparsing.
            release_tx:=fee_settlement_tx;
            release_tx.ledger_transaction_id:=dayu_platform._economic_uuid_v1_internal(
                pg_catalog.convert_to(p_effect.effect_key_sha256::text||':LEDGER:4:RELEASE_CASH','UTF8'));
            release_tx.economic_transaction_ordinal:=4;
            release_tx.transaction_kind:='RELEASE';
            release_tx.transaction_amount_minor:=fee_surplus;
            release_posting_key:=pg_catalog.jsonb_build_object('ledger_transaction_id',release_tx.ledger_transaction_id,
                'transaction_version',release_tx.transaction_version);
            release_debit:=pg_catalog.jsonb_populate_record(positive_population.posting_rows[1],
                release_posting_key||pg_catalog.jsonb_build_object('debit',fee_surplus));
            release_credit:=pg_catalog.jsonb_populate_record(positive_population.posting_rows[8],
                release_posting_key||pg_catalog.jsonb_build_object('credit',fee_surplus));
            IF (release_debit.posting_ordinal,release_debit.account_kind,release_debit.cash_account_id,
                 release_debit.cash_currency,release_debit.credit) IS DISTINCT FROM
               (0,'CASH_AVAILABLE',(members[2]).reservation_cash_account_id,(members[2]).reservation_cash_currency,0)
            THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            SELECT h.* INTO STRICT release_entry FROM dayu_platform._ledger_build_native_hashes_v1_internal(
                release_tx,ARRAY[release_debit,release_credit],'FILL','RELEASE_CASH') h;
            IF (release_entry.transaction_row,release_entry.posting_rows) IS DISTINCT FROM
               (positive_population.transaction_rows[5],positive_population.posting_rows[9:10]) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
    END IF;
    SELECT b.* INTO STRICT bound FROM dayu_shadow_execution._bind_sell_fill_native_leaves_v1(
        p_effect,p_order_before,planned.fill_row,planned.fee_row,planned.order_event,
        fee_accrual_tx,fee_settlement_tx) b;
    IF ROW(bound.fill_row,bound.fee_row,bound.order_event) IS DISTINCT FROM ROW(fill_row,actual_fee,actual_event)
       OR ((planned.fee_row).incremental_fee_minor>0 AND bound.order_row IS DISTINCT FROM positive_population.order_row)
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_settlement_obligations o
           WHERE (o.tenant_id,o.created_effect_bundle_id,o.created_effect_bundle_version)
                 =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    order_after:=bound.order_row;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE TABLE dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 (
    tenant_id uuid NOT NULL,
    effect_bundle_id uuid NOT NULL,
    effect_bundle_version bigint NOT NULL CHECK (effect_bundle_version=1),
    effect_bundle_sha256 char(64) NOT NULL,
    checkpoint_before dayu_platform.unit_arm_continuation_checkpoints NOT NULL,
    checkpoint_after dayu_platform.unit_arm_continuation_checkpoints NOT NULL,
    order_before dayu_platform.shadow_orders NOT NULL,
    anchor_receipt_sha256 char(64) NOT NULL,
    portfolio_prehead_row_version bigint NOT NULL CHECK (portfolio_prehead_row_version>=0),
    writer_xid xid8 NOT NULL,
    witness_sha256 char(64) NOT NULL,
    PRIMARY KEY (tenant_id,effect_bundle_id,effect_bundle_version),
    FOREIGN KEY (tenant_id,effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
        REFERENCES dayu_platform.execution_effect_bundles (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
        ON DELETE RESTRICT
);
ALTER TABLE dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY sell_fill_t0_witness_owner_read ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1
FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=pg_catalog.current_setting('app.tenant_id',true));
CREATE POLICY sell_fill_t0_witness_owner_insert ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1
FOR INSERT TO dayu_platform_function_owner WITH CHECK (tenant_id::text=pg_catalog.current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher,dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 TO dayu_platform_function_owner;
CREATE TRIGGER tr_sell_t0_witness_immutable BEFORE UPDATE OR DELETE ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER tr_sell_t0_witness_no_truncate BEFORE TRUNCATE ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 ENABLE ALWAYS TRIGGER tr_sell_t0_witness_immutable;
ALTER TABLE dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 ENABLE ALWAYS TRIGGER tr_sell_t0_witness_no_truncate;

CREATE FUNCTION dayu_shadow_execution._sell_fill_t0_witness_hash_v1(
    p_witness dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1,p_child json
) RETURNS character LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_T0_Q048_TRANSITION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
            p_witness.tenant_id,p_witness.effect_bundle_id,p_witness.effect_bundle_version,p_witness.effect_bundle_sha256,
            (p_witness.checkpoint_before).checkpoint_sha256,(p_witness.checkpoint_after).checkpoint_sha256,
            (p_witness.order_before).projection_sha256,p_witness.anchor_receipt_sha256,
            p_witness.portfolio_prehead_row_version,p_witness.writer_xid::text,p_child),1))
$body$;

CREATE FUNCTION dayu_shadow_execution._read_sell_fill_t0_anchor_v1(p_effect dayu_platform.execution_effect_bundles)
RETURNS dayu_platform.shadow_projection_receipts LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    anchor dayu_platform.shadow_projection_receipts;
    invalid constant text:='SHADOW_SELL_T0_ANCHOR_INVALID';
BEGIN
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code,
           a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.subject_kind,a.economic_operation_kind,
           a.economic_operation_key_sha256,a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
          =(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
            p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
            'ECONOMIC_COMMIT','FILL',p_effect.effect_key_sha256,p_effect.economic_commit_ordinal,
            p_effect.economic_manifest_root_sha256,p_effect.economic_commit_sha256);
    IF (p_effect.effect_kind='FILL' AND anchor.projection_receipt_version=1
        AND (anchor.economic_commit_ordinal,anchor.economic_manifest_root_sha256,anchor.economic_commit_sha256)
             =(p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,p_effect.economic_commit_sha256)
        AND anchor.prior_commit_ordinal>=0 AND anchor.prior_commit_ordinal=anchor.economic_commit_ordinal-1
        AND anchor.prior_manifest_root_sha256 IS NOT NULL AND anchor.prior_commit_sha256 IS NOT NULL
        AND anchor.observed_row_version=anchor.economic_commit_ordinal
        AND anchor.observed_projection_sha256=anchor.economic_manifest_root_sha256
        AND anchor.observed_at=p_effect.created_at AND anchor.created_at=p_effect.created_at
        AND anchor.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(anchor),'UTF8')))
       IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN anchor;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- This bounded writer closes a window whose exact native checkpoint scope has no
-- BUY obligation at all. Apply only during issuance and commit, while Q48/Q15 are locked.
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(p_effect dayu_platform.execution_effect_bundles)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM dayu_platform.shadow_settlement_obligations o
        WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
               o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,
               o.unit_id,o.unit_version,o.unit_sha256,o.candidate_id,o.security_id,o.arm_id,o.arm_code,
               o.portfolio_id,o.portfolio_version,o.portfolio_sha256,o.execution_window_id)
              =(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
                p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
                p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
                p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
                p_effect.execution_window_id)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_T0_OBLIGATION_EXISTS';
    END IF;
END;
$body$;

-- Shared G04 child proof. Retained history uses the original terminal ordinal and
-- frozen checkpoint images, so a subsequent checkpoint change cannot replace either image.
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(
    p_effect dayu_platform.execution_effect_bundles,p_child json
) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1;
    anchor dayu_platform.shadow_projection_receipts;
    evidence record;
    planned record;
    invalid constant text:='SHADOW_SELL_T0_WITNESS_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_effect.tenant_id IS NULL
       OR pg_catalog.current_setting('app.tenant_id',true) IS DISTINCT FROM p_effect.tenant_id::text
       OR NOT pg_catalog.row_security_active('dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT w.* INTO STRICT witness FROM dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 w
    WHERE (w.tenant_id,w.effect_bundle_id,w.effect_bundle_version,w.effect_bundle_sha256)
          =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256);
    IF p_effect.arm_code IN ('A1','A2') AND NOT EXISTS (
        SELECT 1 FROM dayu_platform.risk_verdicts r
        JOIN dayu_platform.treatment_lines t USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,decision_batch_version,
            decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,unit_id,unit_version,
            unit_sha256,candidate_id,security_id,treatment_line_id,treatment_line_version,treatment_line_sha256)
        WHERE (r.tenant_id,r.proposal_id,r.proposal_version,r.proposal_sha256,r.risk_verdict_id,r.verdict_sha256,r.arm_id,r.arm_code)
             =(p_effect.tenant_id,p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256,
               p_effect.risk_verdict_id,p_effect.verdict_sha256,p_effect.arm_id,p_effect.arm_code)
          AND t.consumption_disposition='USABLE'
          AND ((t.treatment_reason,t.evidence_state,t.assessment_present,t.assessment_state)
                  IN (('RISK_REDUCING','VALIDATED',true,'SEALED'),('FALLBACK','ABSTAINED',true,'SEALED'))
               OR (t.treatment_reason='FALLBACK' AND t.evidence_state IN ('OUTPUT_REJECTED','NO_USABLE_RESULT')
                   AND NOT t.assessment_present AND t.assessment_state IS NULL))
          AND CASE WHEN t.treatment_reason='FALLBACK' THEN t.fallback_marker=t.evidence_state
                       AND t.treated_target_quantity=t.baseline_target_quantity
                   ELSE t.fallback_marker IS NULL END
          AND (t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256)
             =((witness.checkpoint_before).assessment_execution_evidence_id,(witness.checkpoint_before).evidence_version,
               (witness.checkpoint_before).evidence_sha256)
    ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    anchor:=dayu_shadow_execution._read_sell_fill_t0_anchor_v1(p_effect);
    SELECT e.* INTO STRICT evidence FROM dayu_shadow_execution._read_sell_fill_t0_native_evidence_v1(
        p_effect,witness.order_before) e;
    SELECT p.* INTO STRICT planned FROM dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(
        witness.checkpoint_before,evidence.admission,p_effect,witness.order_before,evidence.fill_row) p;
    IF (planned.checkpoint_after).checkpoint_sha256 IS NULL
       OR witness.checkpoint_after IS DISTINCT FROM planned.checkpoint_after
       OR witness.anchor_receipt_sha256 IS DISTINCT FROM anchor.projection_receipt_sha256
       OR dayu_platform.encode_pg_retained_json_value_v1(p_child,1) IS DISTINCT FROM
          dayu_platform.encode_pg_retained_json_value_v1(planned.checkpoint_child,1)
       OR witness.witness_sha256 IS DISTINCT FROM dayu_shadow_execution._sell_fill_t0_witness_hash_v1(witness,planned.checkpoint_child)
       OR dayu_platform.encode_pg_retained_json_value_v1(
           dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes)->'families'->'checkpoints',1)
          IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(planned.checkpoint_child),1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Issued within the eventual native FILL writer after real Q44/Q45/Q46/Q47
-- and the sealed Q66 exist. The caller applies the exact returned Q48 postimage.
CREATE FUNCTION dayu_shadow_execution._record_sell_fill_t0_checkpoint_witness_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,p_admission dayu_platform.execution_effect_bundles,
    p_effect dayu_platform.execution_effect_bundles,p_order_before dayu_platform.shadow_orders,p_fill dayu_platform.shadow_fills,
    p_operation_bytes bytea
) RETURNS dayu_platform.unit_arm_continuation_checkpoints LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    evidence record;
    planned record;
    checkpoint_actual dayu_platform.unit_arm_continuation_checkpoints;
    order_actual dayu_platform.shadow_orders;
    portfolio dayu_platform.shadow_portfolios;
    anchor dayu_platform.shadow_projection_receipts;
    witness dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1;
    invalid constant text:='SHADOW_SELL_T0_WITNESS_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_effect.tenant_id IS NULL
       OR pg_catalog.current_setting('app.tenant_id',true) IS DISTINCT FROM p_effect.tenant_id::text
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT c.* INTO STRICT checkpoint_actual FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(p_before.tenant_id,p_before.checkpoint_id,p_before.checkpoint_version)
    FOR UPDATE;
    SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
          =(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
            p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256)
    FOR UPDATE OF p;
    anchor:=dayu_shadow_execution._read_sell_fill_t0_anchor_v1(p_effect);
    IF (portfolio.state='OPEN' AND p_operation_bytes IS NOT NULL
        AND (portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256)
            =(anchor.prior_commit_ordinal,anchor.prior_manifest_root_sha256,anchor.prior_commit_sha256)
        AND (anchor.prior_commit_ordinal,anchor.prior_manifest_root_sha256,anchor.prior_commit_sha256)
            =(p_admission.economic_commit_ordinal,p_admission.economic_manifest_root_sha256,p_admission.economic_commit_sha256)) IS NOT TRUE
       OR anchor IS DISTINCT FROM dayu_platform._economic_plan_authority_v1_internal(
            portfolio,p_effect.effect_key_sha256,'FILL',p_operation_bytes,p_effect.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(p_effect);
    SELECT e.* INTO STRICT evidence FROM dayu_shadow_execution._read_sell_fill_t0_native_evidence_v1(p_effect,p_order_before) e;
    SELECT o.* INTO STRICT order_actual FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.order_id,o.order_version)=(p_order_before.tenant_id,p_order_before.order_id,p_order_before.order_version);
    IF ROW(checkpoint_actual,order_actual,evidence.admission,evidence.fill_row)
       IS DISTINCT FROM ROW(p_before,evidence.order_after,p_admission,p_fill)
       OR (SELECT pg_catalog.count(*) FROM dayu_platform.shadow_order_events e
           WHERE (e.tenant_id,e.order_id,e.order_version)=(p_order_before.tenant_id,p_order_before.order_id,p_order_before.order_version))<>3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT planned FROM dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(
        p_before,p_admission,p_effect,p_order_before,p_fill) p;
    witness:=ROW(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,
                 p_before,planned.checkpoint_after,p_order_before,anchor.projection_receipt_sha256,portfolio.row_version,
                 pg_catalog.pg_current_xact_id(),NULL);
    witness.witness_sha256:=dayu_shadow_execution._sell_fill_t0_witness_hash_v1(witness,planned.checkpoint_child);
    INSERT INTO dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 SELECT (witness).*;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(p_effect,planned.checkpoint_child);
    RETURN planned.checkpoint_after;
EXCEPTION WHEN no_data_found OR too_many_rows OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Called inside the exact new Q48 physical-guard branch before allowing its CAS.
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_t0_checkpoint_cas_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,p_after dayu_platform.unit_arm_continuation_checkpoints
) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1;
    effect dayu_platform.execution_effect_bundles;
    child json;
    invalid constant text:='SHADOW_SELL_T0_WITNESS_INVALID';
BEGIN
    SELECT w.* INTO STRICT witness FROM dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 w
    WHERE (w.tenant_id,w.effect_bundle_id,w.effect_bundle_version,w.effect_bundle_sha256)
        =(p_after.tenant_id,p_after.last_effect_bundle_id,p_after.last_effect_bundle_version,p_after.last_effect_bundle_sha256);
    IF ROW(p_before,p_after) IS DISTINCT FROM ROW(witness.checkpoint_before,witness.checkpoint_after)
       OR witness.writer_xid IS DISTINCT FROM pg_catalog.pg_current_xact_id_if_assigned() THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
          =(witness.tenant_id,witness.effect_bundle_id,witness.effect_bundle_version,witness.effect_bundle_sha256);
    child:=dayu_platform.parse_pg_retained_canonical_document_v1(effect.child_manifest_bytes)->'families'->'checkpoints'->0;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(effect,child);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- A partial writer cannot commit the witness. At commit, the historical G04
-- checker must see the exact native postings and its staged child proof.
CREATE FUNCTION dayu_shadow_execution._require_sell_fill_t0_witness_commit_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual dayu_platform.unit_arm_continuation_checkpoints;
    after_image dayu_platform.unit_arm_continuation_checkpoints:=NEW.checkpoint_after;
    effect dayu_platform.execution_effect_bundles;
    portfolio dayu_platform.shadow_portfolios;
    invalid constant text:='SHADOW_SELL_T0_WITNESS_INVALID';
BEGIN
    SELECT c.* INTO STRICT actual FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(after_image.tenant_id,after_image.checkpoint_id,after_image.checkpoint_version);
    IF actual IS DISTINCT FROM after_image THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
          =(NEW.tenant_id,NEW.effect_bundle_id,NEW.effect_bundle_version,NEW.effect_bundle_sha256);
    SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
          =(effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
            effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256);
    -- One economic operation per Q15 in the first-full T0 writer. The issuer's
    -- native row lock remains held until this exact head publication is checked.
    IF (portfolio.state='OPEN' AND portfolio.row_version::numeric=NEW.portfolio_prehead_row_version::numeric+1
        AND (portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256)
            =(effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_T0_HEAD_NOT_PUBLISHED';
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(effect);
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_checkpoint_cas_v1(NEW.checkpoint_before,actual);
    PERFORM dayu_platform._ledger_effect_operation_v2(NEW.tenant_id,NEW.effect_bundle_id,NEW.effect_bundle_version);
    RETURN NULL;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE CONSTRAINT TRIGGER ct_sell_t0_witness_commit AFTER INSERT ON dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._require_sell_fill_t0_witness_commit_v1();
ALTER TABLE dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 ENABLE ALWAYS TRIGGER ct_sell_t0_witness_commit;

ALTER FUNCTION dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.execution_effect_bundles,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_fills)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_sell_fill_t0_native_evidence_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_orders) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._sell_fill_t0_witness_hash_v1(dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1,json)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_sell_fill_t0_anchor_v1(dayu_platform.execution_effect_bundles)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(dayu_platform.execution_effect_bundles)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(dayu_platform.execution_effect_bundles,json)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._record_sell_fill_t0_checkpoint_witness_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles,dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_orders,dayu_platform.shadow_fills,bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_t0_checkpoint_cas_v1(dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.unit_arm_continuation_checkpoints) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._require_sell_fill_t0_witness_commit_v1() OWNER TO dayu_platform_function_owner;

REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.execution_effect_bundles,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_fills),
    dayu_shadow_execution._read_sell_fill_t0_native_evidence_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders),
    dayu_shadow_execution._sell_fill_t0_witness_hash_v1(dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1,json),
    dayu_shadow_execution._read_sell_fill_t0_anchor_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(dayu_platform.execution_effect_bundles,json),
    dayu_shadow_execution._record_sell_fill_t0_checkpoint_witness_v1(dayu_platform.unit_arm_continuation_checkpoints,
        dayu_platform.execution_effect_bundles,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,
        dayu_platform.shadow_fills,bytea),
    dayu_shadow_execution._assert_sell_fill_t0_checkpoint_cas_v1(dayu_platform.unit_arm_continuation_checkpoints,
        dayu_platform.unit_arm_continuation_checkpoints),dayu_shadow_execution._require_sell_fill_t0_witness_commit_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
