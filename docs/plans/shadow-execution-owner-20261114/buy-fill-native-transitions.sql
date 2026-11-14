-- Isolated, first full zero-fee BUY only. The owner holds the slot, Q48, Q79,
-- portfolio and order locks before invoking these private leaves.
GRANT UPDATE (filled_quantity,closed_at,last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
    last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,
    last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
ON dayu_platform.shadow_orders TO dayu_platform_function_owner;
GRANT UPDATE (last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
    last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,
    last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_effect dayu_platform.execution_effect_bundles)
RETURNS jsonb LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    WITH identity AS (SELECT dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect) AS doc)
    SELECT pg_catalog.jsonb_object_agg('last_'||CASE key WHEN 'execution_effect_bundle_id' THEN 'effect_bundle_id' ELSE key END,value)
        ||pg_catalog.jsonb_build_object('last_effect_bundle_sha256',p_effect.effect_bundle_sha256)
    FROM identity CROSS JOIN LATERAL pg_catalog.jsonb_each(doc-ARRAY(
        SELECT pg_catalog.jsonb_object_keys(dayu_shadow_execution._buy_fill_effect_scope_v1(doc))))
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(
    p_effect dayu_platform.execution_effect_bundles,p_before dayu_platform.unit_arm_continuation_checkpoints
) RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    scope jsonb;
    identity jsonb;
BEGIN
    scope:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    SELECT pg_catalog.jsonb_object_agg(k,pg_catalog.to_jsonb(p_before)->k) INTO identity
    FROM pg_catalog.jsonb_object_keys(scope) k;
    IF identity IS DISTINCT FROM scope
       OR (p_effect.arm_code='Q0' AND p_effect.effect_kind='FILL' AND p_effect.effect_ordinal=0
           AND p_effect.effect_bundle_version=1 AND p_effect.expected_checkpoint_count=1
           AND p_before.checkpoint_id IS NOT NULL AND p_before.checkpoint_version=1
           AND p_before.state='PROPOSAL_INCLUDED' AND p_before.row_version>=2
           AND p_before.row_version<9223372036854775807 AND p_before.supersession_version=0
           AND p_before.closed_at IS NULL AND p_before.failure_code IS NULL
           AND p_before.proposal_id IS NULL AND p_before.eligibility_result IS NULL
           AND p_before.created_effect_bundle_id IS NULL AND p_before.last_effect_bundle_id IS NULL
           AND p_before.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(p_before)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_CHECKPOINT_INVALID';
    END IF;
    RETURN pg_catalog.json_build_object('child_ordinal',0,
        'identity',identity||pg_catalog.jsonb_build_object('checkpoint_id',p_before.checkpoint_id,
                                                         'checkpoint_version',p_before.checkpoint_version),
        'detail',pg_catalog.json_build_object('checkpoint_id',p_before.checkpoint_id,
            'prior_row_version',p_before.row_version,'new_row_version',p_before.row_version+1,'edge','C_NEW_FILL_PENDING'));
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_fill_transition_order_child_v1(
    p_effect dayu_platform.execution_effect_bundles,p_before dayu_platform.shadow_orders,
    p_prefix dayu_platform.shadow_order_events[],p_fill dayu_platform.shadow_fills
) RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    scope jsonb;
    order_doc jsonb:=pg_catalog.to_jsonb(p_before);
    fill_doc jsonb:=pg_catalog.to_jsonb(p_fill);
    identity jsonb;
    order_creation dayu_platform.shadow_orders%ROWTYPE;
    preimage record;
    created_event dayu_platform.shadow_order_events%ROWTYPE;
    invalid constant text:='SHADOW_BUY_FILL_ORDER_INVALID';
BEGIN
    scope:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    SELECT pg_catalog.jsonb_object_agg(k,order_doc->k) INTO identity FROM pg_catalog.jsonb_object_keys(scope) k;
    IF identity IS DISTINCT FROM scope OR EXISTS (
        SELECT 1 FROM pg_catalog.jsonb_each(scope) s WHERE s.value IS DISTINCT FROM fill_doc->s.key
    ) OR (p_effect.arm_code='Q0' AND p_effect.effect_kind='FILL' AND p_effect.effect_ordinal=0
           AND p_effect.effect_bundle_version=1 AND p_effect.expected_order_event_count=1
           AND p_before.order_version=1 AND p_before.row_version=2 AND p_before.state='ACCEPTED'
           AND p_before.side='BUY' AND p_before.filled_quantity=0 AND p_before.closed_at IS NULL
           AND p_before.ordered_quantity=p_fill.quantity AND p_fill.quantity>0 AND p_fill.fill_side='BUY'
           AND p_fill.fill_ordinal=0 AND p_fill.fill_id IS NOT NULL
           AND (p_fill.order_id,p_fill.order_version,p_fill.order_sha256)=(p_before.order_id,p_before.order_version,p_before.order_sha256)
           AND (p_fill.bundle_effect_kind,p_fill.bundle_effect_ordinal,p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version)
             =(p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version)
           AND p_fill.occurred_at=p_effect.created_at AND p_fill.occurred_at>=p_before.created_at
           AND p_before.created_effect_kind='ADMISSION' AND p_before.last_effect_kind='ADMISSION'
           AND pg_catalog.cardinality(p_prefix)=2 AND pg_catalog.array_ndims(p_prefix)=1
           AND pg_catalog.array_lower(p_prefix,1)=1) IS NOT TRUE
       OR p_fill.effect_bundle_sha256 IS DISTINCT FROM p_effect.effect_bundle_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(p_fill);
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(p_before);
    IF p_before.order_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_ORDER_CREATION_V6',preimage.creation_preimage)
       OR p_before.projection_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    order_creation:=p_before;
    order_creation.state:='CREATED';
    order_creation.row_version:=1;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_creation);
    order_creation.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage);
    created_event:=dayu_shadow_execution._build_buy_admission_order_event_v1(order_creation,NULL,NULL);
    IF p_prefix[1] IS DISTINCT FROM created_event
       OR p_prefix[2] IS DISTINCT FROM dayu_shadow_execution._build_buy_admission_order_event_v1(p_before,order_creation,created_event) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN pg_catalog.json_build_object('child_ordinal',0,'identity',identity||pg_catalog.jsonb_build_object(
        'order_id',p_before.order_id,'order_version',p_before.order_version,'event_ordinal',2),
        'detail',pg_catalog.json_build_object('event_ordinal',2,'event_kind','FILLED'));
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_transition_children_v1(
    p_effect dayu_platform.execution_effect_bundles,p_order_before dayu_platform.shadow_orders,
    p_order_events_before dayu_platform.shadow_order_events[],p_checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,
    p_fill dayu_platform.shadow_fills
) RETURNS TABLE(order_event_child json,checkpoint_child json)
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_shadow_execution._buy_fill_transition_order_child_v1(p_effect,p_order_before,p_order_events_before,p_fill),
           dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(p_effect,p_checkpoint_before)
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_buy_fill_transition_parents_v1(
    p_effect dayu_platform.execution_effect_bundles,p_fill dayu_platform.shadow_fills
) RETURNS json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    actual_effect dayu_platform.execution_effect_bundles%ROWTYPE;
    actual_fill dayu_platform.shadow_fills%ROWTYPE;
    invalid constant text:='SHADOW_BUY_FILL_TRANSITION_PARENT_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_effect.tenant_id);
    SELECT e.* INTO STRICT actual_effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
        =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    SELECT f.* INTO STRICT actual_fill FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.fill_id)=(p_fill.tenant_id,p_fill.fill_id);
    IF ROW(actual_effect,actual_fill) IS DISTINCT FROM ROW(p_effect,p_fill)
       OR (p_effect.effect_kind='FILL' AND p_effect.effect_ordinal=0 AND p_effect.effect_bundle_version=1
           AND p_fill.fill_side='BUY' AND p_fill.fill_ordinal=0 AND p_fill.occurred_at=p_effect.created_at
           AND (p_fill.tenant_id,p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version,p_fill.effect_bundle_sha256)
             =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256)
           AND p_effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
               pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))
           AND p_effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
               'DAYU_EFFECT_CHILD_MANIFEST_V2',p_effect.child_manifest_bytes)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(actual_fill);
    RETURN dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes)->'families';
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._write_buy_fill_order_v1(
    p_effect dayu_platform.execution_effect_bundles,p_before dayu_platform.shadow_orders,
    p_prefix dayu_platform.shadow_order_events[],p_fill dayu_platform.shadow_fills
) RETURNS TABLE(order_row dayu_platform.shadow_orders,order_event dayu_platform.shadow_order_events)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    families json;
    child json;
    expected dayu_platform.shadow_orders%ROWTYPE;
    expected_event dayu_platform.shadow_order_events%ROWTYPE;
    events dayu_platform.shadow_order_events[];
    actual_fills dayu_platform.shadow_fills[];
    preimage record;
    event_key jsonb;
    invalid constant text:='SHADOW_BUY_FILL_ORDER_INVALID';
BEGIN
    families:=dayu_shadow_execution._assert_buy_fill_transition_parents_v1(p_effect,p_fill);
    child:=dayu_shadow_execution._buy_fill_transition_order_child_v1(p_effect,p_before,p_prefix,p_fill);
    IF (families->'order_events')::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_array(child) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT pg_catalog.array_agg(e ORDER BY e.event_ordinal) INTO events FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version)=(p_before.tenant_id,p_before.order_id,p_before.order_version);
    SELECT pg_catalog.array_agg(f ORDER BY f.fill_ordinal) INTO actual_fills FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.order_id,f.order_version)=(p_before.tenant_id,p_before.order_id,p_before.order_version);
    IF events IS DISTINCT FROM p_prefix OR actual_fills IS DISTINCT FROM ARRAY[p_fill] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    expected:=pg_catalog.jsonb_populate_record(p_before,dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_effect));
    expected.state:='FILLED';
    expected.filled_quantity:=p_fill.quantity;
    expected.closed_at:=p_fill.occurred_at;
    expected.row_version:=p_before.row_version+1;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(expected);
    expected.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage);

    -- M2 fixes the event document before the effect hash; the native event still has its exact actual FX FK.
    SELECT pg_catalog.jsonb_agg(f ORDER BY ordinal) INTO event_key
    FROM pg_catalog.json_array_elements(dayu_shadow_execution._buy_fill_key_native_v1(p_before)) WITH ORDINALITY a(f,ordinal)
    WHERE f->>'name' IN ('tenant_id','experiment_id','experiment_version','experiment_config_sha256','decision_batch_id',
        'decision_batch_version','decision_batch_sha256','arm_id','arm_code','portfolio_id','portfolio_version',
        'portfolio_sha256','unit_id','unit_version','unit_sha256','candidate_id','security_id','execution_window_id',
        'order_id','order_version','order_sha256');
    expected_event:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_order_events,
        child::jsonb->'identity'||pg_catalog.jsonb_build_object(
        'order_sha256',p_before.order_sha256,'event_kind','FILLED','bundle_effect_kind',p_effect.effect_kind,
        'bundle_effect_ordinal',p_effect.effect_ordinal,'execution_effect_bundle_id',p_effect.execution_effect_bundle_id,
        'effect_bundle_version',p_effect.effect_bundle_version,'effect_bundle_sha256',p_effect.effect_bundle_sha256,
        'occurred_at',p_fill.occurred_at));
    expected_event.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1((event_key||pg_catalog.jsonb_build_array(
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_id','uuid',dayu_platform.knowledge_text_json_v1(p_fill.fill_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_fill.fill_ordinal)),
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_fill.fill_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('event_ordinal','integer','2'),
        dayu_shadow_execution._admission_pre_e_entry_v5('event_kind','varchar(24)','"FILLED"'),
        dayu_shadow_execution._admission_pre_e_entry_v5('cumulative_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_fill.quantity)),
        dayu_shadow_execution._admission_pre_e_entry_v5('occurred_at','timestamptz',dayu_platform.knowledge_timestamp_json_v1(p_fill.occurred_at))
    ))::json,1);
    expected_event.event_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_FILL_ORDER_EVENT_V1',expected_event.event_bytes);

    UPDATE dayu_platform.shadow_orders o SET
        state=expected.state,filled_quantity=expected.filled_quantity,closed_at=expected.closed_at,row_version=expected.row_version,
        projection_sha256=expected.projection_sha256,
        last_decision_batch_id=expected.last_decision_batch_id,last_decision_batch_version=expected.last_decision_batch_version,
        last_decision_batch_sha256=expected.last_decision_batch_sha256,last_unit_id=expected.last_unit_id,
        last_unit_version=expected.last_unit_version,last_unit_sha256=expected.last_unit_sha256,
        last_candidate_id=expected.last_candidate_id,last_security_id=expected.last_security_id,
        last_execution_window_id=expected.last_execution_window_id,last_effect_kind=expected.last_effect_kind,
        last_effect_ordinal=expected.last_effect_ordinal,last_effect_bundle_id=expected.last_effect_bundle_id,
        last_effect_bundle_version=expected.last_effect_bundle_version,last_effect_bundle_sha256=expected.last_effect_bundle_sha256
    WHERE (o.tenant_id,o.order_id,o.order_version)=(p_before.tenant_id,p_before.order_id,p_before.order_version)
      AND o IS NOT DISTINCT FROM p_before RETURNING o.* INTO order_row;
    IF NOT FOUND OR order_row IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_platform.shadow_order_events SELECT (expected_event).* RETURNING * INTO STRICT order_event;
    SELECT o.* INTO STRICT order_row FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.order_id,o.order_version)=(p_before.tenant_id,p_before.order_id,p_before.order_version);
    SELECT pg_catalog.array_agg(e ORDER BY e.event_ordinal) INTO events FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version)=(p_before.tenant_id,p_before.order_id,p_before.order_version);
    IF order_row IS DISTINCT FROM expected OR order_event IS DISTINCT FROM expected_event
       OR events IS DISTINCT FROM pg_catalog.array_append(p_prefix,expected_event) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._advance_buy_fill_checkpoint_v1(
    p_effect dayu_platform.execution_effect_bundles,p_before dayu_platform.unit_arm_continuation_checkpoints,
    p_fill dayu_platform.shadow_fills,p_obligation dayu_platform.shadow_settlement_obligations
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    expected dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    actual dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    lot_receipt dayu_platform.shadow_projection_receipts%ROWTYPE;
    obligation dayu_platform.shadow_settlement_obligations%ROWTYPE;
    knowledge_head dayu_platform.settlement_knowledge_heads%ROWTYPE;
    creation_event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    families json;
    child json;
    scope jsonb;
    actual_rows bigint;
    invalid constant text:='SHADOW_BUY_FILL_CHECKPOINT_INVALID';
BEGIN
    families:=dayu_shadow_execution._assert_buy_fill_transition_parents_v1(p_effect,p_fill);
    child:=dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(p_effect,p_before);
    IF (families->'checkpoints')::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_array(child) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT o.* INTO STRICT obligation FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id)=(p_effect.tenant_id,p_obligation.obligation_id);
    scope:=(child->'identity')::jsonb-ARRAY['checkpoint_id','checkpoint_version'];
    IF obligation IS DISTINCT FROM p_obligation OR EXISTS (
        SELECT 1 FROM pg_catalog.jsonb_each(scope) s WHERE s.value IS DISTINCT FROM pg_catalog.to_jsonb(obligation)->s.key
    ) OR (obligation.row_version=0 AND obligation.continuation_generation=0
        AND obligation.enqueue_state='PENDING' AND obligation.economic_state='PENDING_T1'
        AND obligation.closed_at IS NULL AND obligation.created_at=p_effect.created_at
        AND obligation.continuation_sha256=dayu_platform._normal_settlement_q021_hash_v1_internal(obligation)
        AND (obligation.order_id,obligation.order_version,obligation.order_sha256,obligation.fill_id,obligation.fill_ordinal,
             obligation.fill_sha256,obligation.quantity,obligation.created_effect_kind,obligation.created_effect_ordinal,
             obligation.created_effect_bundle_id,obligation.created_effect_bundle_version,obligation.created_effect_bundle_sha256)
          = (p_fill.order_id,p_fill.order_version,p_fill.order_sha256,p_fill.fill_id,p_fill.fill_ordinal,
             p_fill.fill_sha256,p_fill.quantity,p_effect.effect_kind,p_effect.effect_ordinal,
             p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- This initial candidate supports a singleton population; derive it from the actual Q48 scope.
    SELECT pg_catalog.count(*) INTO actual_rows FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,o.decision_batch_id,
           o.decision_batch_version,o.decision_batch_sha256,o.unit_id,o.unit_version,o.unit_sha256,o.candidate_id,
           o.security_id,o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,o.portfolio_sha256,o.execution_window_id)
        = (p_before.tenant_id,p_before.experiment_id,p_before.experiment_version,p_before.experiment_config_sha256,
           p_before.decision_batch_id,p_before.decision_batch_version,p_before.decision_batch_sha256,
           p_before.unit_id,p_before.unit_version,p_before.unit_sha256,p_before.candidate_id,p_before.security_id,
           p_before.arm_id,p_before.arm_code,p_before.portfolio_id,p_before.portfolio_version,p_before.portfolio_sha256,
           p_before.execution_window_id);
    IF actual_rows<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO STRICT lot_receipt FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.projection_receipt_id,r.projection_receipt_version,r.projection_receipt_sha256)
        = (obligation.tenant_id,obligation.lot_projection_receipt_id,obligation.lot_projection_receipt_version,
           obligation.lot_projection_receipt_sha256);
    IF (lot_receipt.subject_kind='LOT'
        AND (lot_receipt.lot_id,lot_receipt.lot_security_id,lot_receipt.lot_creation_sha256,lot_receipt.observed_row_version,
             lot_receipt.observed_projection_sha256,lot_receipt.economic_commit_ordinal,
             lot_receipt.economic_manifest_root_sha256,lot_receipt.economic_commit_sha256,lot_receipt.economic_operation_key_sha256)
         = (obligation.lot_id,obligation.security_id,obligation.lot_creation_sha256,obligation.lot_observed_row_version,
            obligation.lot_observed_projection_sha256,p_effect.economic_commit_ordinal,
            p_effect.economic_manifest_root_sha256,p_effect.economic_commit_sha256,p_effect.effect_key_sha256)
        AND lot_receipt.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(
                dayu_platform._economic_q074_hash_json_v1_internal(lot_receipt),'UTF8'))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT creation_event FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id)=(obligation.tenant_id,obligation.obligation_id);
    SELECT k.* INTO STRICT knowledge_head FROM dayu_platform.settlement_knowledge_heads k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
        = (obligation.tenant_id,obligation.experiment_id,obligation.experiment_version,obligation.experiment_config_sha256);
    IF (creation_event.event_kind='CREATED' AND creation_event.event_ordinal=0 AND creation_event.new_row_version=0
        AND creation_event.new_enqueue_state='PENDING' AND creation_event.new_economic_state='PENDING_T1'
        AND creation_event.new_continuation_sha256=obligation.continuation_sha256
        AND (creation_event.fill_id,creation_event.fill_ordinal,creation_event.fill_sha256,
             creation_event.lot_id,creation_event.lot_creation_sha256,creation_event.lot_projection_receipt_id,
             creation_event.lot_projection_receipt_version,creation_event.lot_observed_row_version,
             creation_event.lot_observed_projection_sha256,creation_event.lot_projection_receipt_sha256,
             creation_event.calendar_snapshot_sha256,creation_event.continuation_generation,
             creation_event.continuation_request_identity_sha256,creation_event.generation_chain_root_sha256,
             creation_event.original_available_at,creation_event.deadline_at,
             creation_event.business_effective_at,creation_event.created_at)
          = (obligation.fill_id,obligation.fill_ordinal,obligation.fill_sha256,obligation.lot_id,
             obligation.lot_creation_sha256,obligation.lot_projection_receipt_id,obligation.lot_projection_receipt_version,
             obligation.lot_observed_row_version,obligation.lot_observed_projection_sha256,
             obligation.lot_projection_receipt_sha256,obligation.calendar_snapshot_sha256,obligation.continuation_generation,
             obligation.continuation_request_identity_sha256,obligation.generation_chain_root_sha256,
             obligation.original_available_at,obligation.deadline_at,obligation.created_at,obligation.created_at)
        AND (creation_event.knowledge_commit_ordinal,creation_event.knowledge_manifest_root_sha256,
             creation_event.knowledge_commit_sha256)=(knowledge_head.head_knowledge_commit_ordinal,
             knowledge_head.head_knowledge_manifest_root_sha256,knowledge_head.head_knowledge_commit_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(
        obligation.tenant_id,obligation.experiment_id,obligation.experiment_version,obligation.experiment_config_sha256);

    expected:=pg_catalog.jsonb_populate_record(p_before,dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_effect));
    expected.state:='FILLED_SETTLEMENT_PENDING';
    expected.row_version:=p_before.row_version+1;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    UPDATE dayu_platform.unit_arm_continuation_checkpoints c SET
        state=expected.state,row_version=expected.row_version,checkpoint_sha256=expected.checkpoint_sha256,
        last_decision_batch_id=expected.last_decision_batch_id,last_decision_batch_version=expected.last_decision_batch_version,
        last_decision_batch_sha256=expected.last_decision_batch_sha256,last_unit_id=expected.last_unit_id,
        last_unit_version=expected.last_unit_version,last_unit_sha256=expected.last_unit_sha256,
        last_candidate_id=expected.last_candidate_id,last_security_id=expected.last_security_id,
        last_execution_window_id=expected.last_execution_window_id,last_effect_kind=expected.last_effect_kind,
        last_effect_ordinal=expected.last_effect_ordinal,last_effect_bundle_id=expected.last_effect_bundle_id,
        last_effect_bundle_version=expected.last_effect_bundle_version,last_effect_bundle_sha256=expected.last_effect_bundle_sha256
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(p_before.tenant_id,p_before.checkpoint_id,p_before.checkpoint_version)
      AND c IS NOT DISTINCT FROM p_before RETURNING c.* INTO actual;
    IF NOT FOUND OR actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT actual FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(p_before.tenant_id,p_before.checkpoint_id,p_before.checkpoint_version);
    IF actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid;
    END IF;
    RETURN actual;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._buy_fill_transition_last_fx_v1(dayu_platform.execution_effect_bundles)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_transition_order_child_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_transition_children_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_buy_fill_transition_parents_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._write_buy_fill_order_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._advance_buy_fill_checkpoint_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills,
    dayu_platform.shadow_settlement_obligations) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_shadow_execution._buy_fill_transition_last_fx_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._buy_fill_transition_checkpoint_child_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints),
    dayu_shadow_execution._buy_fill_transition_order_child_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills),
    dayu_shadow_execution._plan_buy_fill_transition_children_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],
        dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills),
    dayu_shadow_execution._assert_buy_fill_transition_parents_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills),
    dayu_shadow_execution._write_buy_fill_order_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_fills),
    dayu_shadow_execution._advance_buy_fill_checkpoint_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_fills,
        dayu_platform.shadow_settlement_obligations)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
