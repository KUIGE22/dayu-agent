-- P2a/O15 隔离候选。委托时间留在 Q48，经济终态时间仍由原 Q21/Q75 记录。
CREATE FUNCTION dayu_shadow_execution._p2a_delegation_witness_valid_v1(
    p_ob dayu_platform.shadow_settlement_obligations,
    p_witness dayu_shadow_execution.settlement_delegation_receipts_v1,
    p_time pg_catalog.timestamptz
) RETURNS pg_catalog.bool
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    pending dayu_platform.unit_arm_continuation_checkpoints:=p_witness.checkpoint_before;
    delegated dayu_platform.unit_arm_continuation_checkpoints:=p_witness.checkpoint_after;
    expected dayu_platform.unit_arm_continuation_checkpoints;
    q77 dayu_platform.settlement_job_request_receipts%ROWTYPE;
    q75 dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    unsealed dayu_platform.settlement_job_request_receipts;
BEGIN
    IF (p_ob.tenant_id,p_ob.obligation_id,p_ob.continuation_job_run_id,p_ob.continuation_request_identity_sha256,
        p_ob.job_request_receipt_id,p_ob.job_request_receipt_version,p_ob.job_request_receipt_sha256)
       IS DISTINCT FROM
       (p_witness.tenant_id,p_witness.obligation_id,p_witness.job_run_id,p_witness.request_identity_sha256,
        p_witness.request_receipt_id,p_witness.request_receipt_version,p_witness.request_receipt_sha256)
       OR (p_ob.continuation_generation,p_ob.enqueue_state) IS DISTINCT FROM (0,'CONFIRMED')
       OR p_ob.continuation_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q021_hash_v1_internal(p_ob)
       OR (pending.tenant_id,pending.experiment_id,pending.experiment_version,pending.experiment_config_sha256,
           pending.decision_batch_id,pending.decision_batch_version,pending.decision_batch_sha256,
           pending.unit_id,pending.unit_version,pending.unit_sha256,pending.candidate_id,pending.security_id,
           pending.arm_id,pending.arm_code,pending.portfolio_id,pending.portfolio_version,pending.portfolio_sha256,
           pending.execution_window_id)
          IS DISTINCT FROM
          (p_ob.tenant_id,p_ob.experiment_id,p_ob.experiment_version,p_ob.experiment_config_sha256,
           p_ob.decision_batch_id,p_ob.decision_batch_version,p_ob.decision_batch_sha256,
           p_ob.unit_id,p_ob.unit_version,p_ob.unit_sha256,p_ob.candidate_id,p_ob.security_id,
           p_ob.arm_id,p_ob.arm_code,p_ob.portfolio_id,p_ob.portfolio_version,p_ob.portfolio_sha256,
           p_ob.execution_window_id)
       OR (pending.last_decision_batch_id,pending.last_decision_batch_version,pending.last_decision_batch_sha256,
           pending.last_unit_id,pending.last_unit_version,pending.last_unit_sha256,
           pending.last_candidate_id,pending.last_security_id,pending.last_execution_window_id,
           pending.last_effect_kind,pending.last_effect_ordinal,pending.last_effect_bundle_id,
           pending.last_effect_bundle_version,pending.last_effect_bundle_sha256)
          IS DISTINCT FROM
          (p_ob.created_decision_batch_id,p_ob.created_decision_batch_version,p_ob.created_decision_batch_sha256,
           p_ob.created_unit_id,p_ob.created_unit_version,p_ob.created_unit_sha256,
           p_ob.created_candidate_id,p_ob.created_security_id,p_ob.created_execution_window_id,
           p_ob.created_effect_kind,p_ob.created_effect_ordinal,p_ob.created_effect_bundle_id,
           p_ob.created_effect_bundle_version,p_ob.created_effect_bundle_sha256)
       OR pending.last_effect_kind IS DISTINCT FROM 'FILL'
       OR pending.state IS DISTINCT FROM 'FILLED_SETTLEMENT_PENDING'
       OR pending.closed_at IS NOT NULL OR pending.failure_code IS NOT NULL
       OR pending.row_version>=9223372036854775806
       OR pending.checkpoint_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q048_hash_v1_internal(pending)
       OR (pg_catalog.isfinite(delegated.closed_at) AND pg_catalog.isfinite(p_time)
           AND pending.created_at<=delegated.closed_at AND delegated.closed_at<=p_time
           AND p_time<p_ob.deadline_at) IS NOT TRUE THEN
        RETURN false;
    END IF;

    expected:=pending;
    expected.state:='SETTLEMENT_DELEGATED';
    expected.row_version:=pending.row_version+1;
    expected.closed_at:=delegated.closed_at;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF delegated IS DISTINCT FROM expected THEN RETURN false; END IF;

    SELECT r.* INTO STRICT q77 FROM dayu_platform.settlement_job_request_receipts r
    WHERE (r.tenant_id,r.job_run_id,r.request_identity_sha256)
        =(p_witness.tenant_id,p_witness.job_run_id,p_witness.request_identity_sha256);
    unsealed:=q77;
    unsealed.request_receipt_id:=NULL;
    unsealed.request_receipt_sha256:=NULL;

    SELECT e.* INTO STRICT q75 FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal)=(p_ob.tenant_id,p_ob.obligation_id,1);
    RETURN (
        (q77.request_receipt_id,q77.request_receipt_version,q77.request_receipt_sha256)
          =(p_witness.request_receipt_id,p_witness.request_receipt_version,p_witness.request_receipt_sha256)
        AND q77 IS NOT DISTINCT FROM dayu_platform._stage_o15_q77_seal_v1(unsealed)
        AND q75.event_kind='ENQUEUE_CONFIRMED'
        AND (q75.continuation_generation,q75.job_run_id,q75.continuation_request_identity_sha256,
             q75.job_request_receipt_id,q75.job_request_receipt_version,q75.job_request_receipt_sha256)
           =(0,q77.job_run_id,q77.request_identity_sha256,
             q77.request_receipt_id,q77.request_receipt_version,q77.request_receipt_sha256)
        AND q75.event_sha256=p_witness.confirmation_event_sha256
        AND q75.event_sha256=pg_catalog.encode(pg_catalog.sha256(
            dayu_platform.knowledge_settlement_content_preimage_v1(q75)),'hex')
        AND q75.created_at=q77.created_at
        AND q75.created_at<=delegated.closed_at
    ) IS TRUE;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RETURN false;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._p2a_locked_delegation_close_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,
    p_ob dayu_platform.shadow_settlement_obligations,
    p_time pg_catalog.timestamptz
) RETURNS pg_catalog.timestamptz
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.settlement_delegation_receipts_v1%ROWTYPE;
    invalid constant text:='SHADOW_SETTLEMENT_FIRST_CLOSE_INVALID';
BEGIN
    -- 原 O15 已锁定 Q48 和 Q21，只读既有委托回执。
    SELECT r.* INTO STRICT witness FROM dayu_shadow_execution.settlement_delegation_receipts_v1 r
    WHERE (r.tenant_id,r.obligation_id)=(p_ob.tenant_id,p_ob.obligation_id);
    IF witness.checkpoint_after IS DISTINCT FROM p_before
       OR NOT dayu_shadow_execution._p2a_delegation_witness_valid_v1(p_ob,witness,p_time) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN p_before.closed_at;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._p2a_settled_checkpoint_clock_v1(
    p_cp dayu_platform.unit_arm_continuation_checkpoints,
    p_time pg_catalog.timestamptz
) RETURNS pg_catalog.bool
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.settlement_delegation_receipts_v1%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    settled dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    expected dayu_platform.unit_arm_continuation_checkpoints;
BEGIN
    SELECT r.* INTO STRICT witness FROM dayu_shadow_execution.settlement_delegation_receipts_v1 r
    WHERE (r.tenant_id,(r.checkpoint_after).checkpoint_id,(r.checkpoint_after).checkpoint_version)
        =(p_cp.tenant_id,p_cp.checkpoint_id,p_cp.checkpoint_version);
    SELECT o.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id)=(witness.tenant_id,witness.obligation_id);
    SELECT e.* INTO STRICT settled FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_kind)=(ob.tenant_id,ob.obligation_id,'SETTLED');

    IF NOT dayu_shadow_execution._p2a_delegation_witness_valid_v1(ob,witness,p_time)
       OR (ob.economic_state,ob.closed_at,settled.created_at) IS DISTINCT FROM ('SETTLED',p_time,p_time)
       OR (settled.new_row_version,settled.new_continuation_sha256,settled.new_economic_state)
            IS DISTINCT FROM (ob.row_version,ob.continuation_sha256,ob.economic_state)
       OR settled.event_sha256 IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
           dayu_platform.knowledge_settlement_content_preimage_v1(settled)),'hex') THEN
        RETURN false;
    END IF;

    expected:=witness.checkpoint_after;
    expected.state:='SETTLED';
    expected.row_version:=expected.row_version+1;
    expected.last_decision_batch_id:=ob.last_decision_batch_id;
    expected.last_decision_batch_version:=ob.last_decision_batch_version;
    expected.last_decision_batch_sha256:=ob.last_decision_batch_sha256;
    expected.last_unit_id:=ob.last_unit_id;
    expected.last_unit_version:=ob.last_unit_version;
    expected.last_unit_sha256:=ob.last_unit_sha256;
    expected.last_candidate_id:=ob.last_candidate_id;
    expected.last_security_id:=ob.last_security_id;
    expected.last_execution_window_id:=ob.last_execution_window_id;
    expected.last_effect_kind:=ob.last_effect_kind;
    expected.last_effect_ordinal:=ob.last_effect_ordinal;
    expected.last_effect_bundle_id:=ob.last_effect_bundle_id;
    expected.last_effect_bundle_version:=ob.last_effect_bundle_version;
    expected.last_effect_bundle_sha256:=ob.last_effect_bundle_sha256;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    RETURN p_cp IS NOT DISTINCT FROM expected;
EXCEPTION WHEN no_data_found THEN
    -- 直接结算或已按直接分支落库的检查点仍用原经济时间。
    RETURN witness.obligation_id IS NULL AND p_cp.closed_at IS NOT DISTINCT FROM p_time;
WHEN too_many_rows THEN
    RETURN false;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._p2a_delegation_witness_valid_v1(
    dayu_platform.shadow_settlement_obligations,dayu_shadow_execution.settlement_delegation_receipts_v1,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._p2a_locked_delegation_close_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligations,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._p2a_settled_checkpoint_clock_v1(
    dayu_platform.unit_arm_continuation_checkpoints,timestamptz)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._p2a_delegation_witness_valid_v1(
    dayu_platform.shadow_settlement_obligations,dayu_shadow_execution.settlement_delegation_receipts_v1,timestamptz),
dayu_shadow_execution._p2a_locked_delegation_close_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligations,timestamptz),
dayu_shadow_execution._p2a_settled_checkpoint_clock_v1(dayu_platform.unit_arm_continuation_checkpoints,timestamptz)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $install$
DECLARE
    invalid constant text:='SHADOW_SETTLEMENT_FIRST_CLOSE_INSTALL_CONFLICT';
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    change record;
    body text;
    definition text;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR pg_catalog.current_setting('session_replication_role',true) IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
        WHERE t.tgrelid='dayu_platform.unit_arm_continuation_checkpoints'::pg_catalog.regclass
          AND NOT t.tgisinternal AND t.tgtype=19 AND t.tgenabled IN ('O','A')
          AND t.tgqual IS NULL AND t.tgnargs=0 AND t.tgattr::text=''
          AND p.oid=pg_catalog.to_regprocedure('dayu_platform.guard_q048_storage_v1()')
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
              ='0fe1b749cd09a801cdbe7153b3f054c9e8bada65cc8c35f26ba37a5cdebf56db'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='Q48 storage guard';
    END IF;

    FOR change IN SELECT * FROM (VALUES
        ('dayu_platform._normal_settlement_effect_plan_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamptz,integer)',
         '6556b7b91b10a4a1c4404df48e92acf139a893d4c36c844661a9f84fa37dd6a5',
         '9b7a1194de74816cfeb92ca4759c514c98d69dabe4d148d192f71270cfddd8bb',
         $old$cp.closed_at:=p_time;v_checkpoint_edge:='C_ALL_SETTLED';$old$,
         $new$cp.closed_at:=CASE WHEN p_cp.state='SETTLEMENT_DELEGATED' THEN dayu_shadow_execution._p2a_locked_delegation_close_v1(p_cp,p_ob,p_time) ELSE p_time END;v_checkpoint_edge:='C_ALL_SETTLED';$new$),
        ('dayu_platform.read_committed_settlement_continuation_v1(uuid,uuid,uuid,character)',
         '59723d6c7c2b9193225752f1f5898e499f6e755887c8815f4f4f5dc7f1658d08',
         '3091ffadd49f9c85d4f7d43610ced9ba26439af8a99acf607c4d858cdd97069c',
         $old$cp.closed_at IS DISTINCT FROM (result.operation_event).created_at$old$,
         $new$NOT dayu_shadow_execution._p2a_settled_checkpoint_clock_v1(cp,(result.operation_event).created_at)$new$),
        ('dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)',
         '6e3f066715f404fbb7906e6bf79c8148b7816864961ddbe10ce95b2bb9784362',
         'c7f89f6a978760b3d158286fa934c46a33006144d8400f406b5e300a399d9a2e',
         $old$cp.closed_at IS DISTINCT FROM effect.created_at$old$,
         $new$NOT dayu_shadow_execution._p2a_settled_checkpoint_clock_v1(cp,effect.created_at)$new$)
    ) AS patches(signature,before_sha,after_sha,old_source,new_source)
    LOOP
        SELECT p.* INTO original FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(change.signature);
        IF NOT FOUND OR original.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
           OR NOT original.prosecdef OR original.provolatile<>'v' OR original.proparallel<>'u'
           OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')<>change.before_sha THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=change.signature;
        END IF;
        body:=pg_catalog.replace(original.prosrc,change.old_source,change.new_source);
        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')<>change.after_sha THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=change.signature;
        END IF;
        definition:=pg_catalog.pg_get_functiondef(original.oid);
        EXECUTE pg_catalog.replace(definition,original.prosrc,body);
        SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
        IF (pg_catalog.to_jsonb(installed)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc')
           OR installed.prosrc IS DISTINCT FROM body THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=change.signature;
        END IF;
    END LOOP;
END;
$install$;
