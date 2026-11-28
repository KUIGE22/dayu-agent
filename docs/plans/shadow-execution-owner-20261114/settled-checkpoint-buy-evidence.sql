-- Q76 V2 的原 O15 BUY 终态证据。截面与经济前驱由调用者核验。
CREATE FUNCTION dayu_shadow_execution._verify_outcome_buy_settlement_v2(
    p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    p_effect dayu_platform.execution_effect_bundles
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    obligation dayu_platform.shadow_settlement_obligations;
    terminal_event dayu_platform.shadow_settlement_obligation_events;
    terminal_commit dayu_platform.settlement_knowledge_commits;
    event_clock record;
    expected_children json;
    invalid constant text:='OUTCOME_BUY_SETTLEMENT_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_effect.tenant_id IS NULL
       OR p_effect.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform._read_o15_settled_producer_clock_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)')
          AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f'
          AND p.prorettype='record'::regtype AND p.proretset AND p.provolatile='v' AND p.proparallel='u'
          AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof)
          AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                ='188645ec69fdebbf8997b0ac2b8c15364ca4148a20acb34e504e81d8f7904b7f'
          AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
              WHERE a.grantee<>p.proowner)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_BUY_SETTLEMENT_VERIFIER_UNAVAILABLE';
    END IF;

    IF (p_effect.effect_kind,p_effect.expected_checkpoint_count,p_effect.expected_ledger_transaction_count,
        p_effect.expected_ledger_posting_count,p_checkpoint.state)
           IS DISTINCT FROM ('SETTLEMENT',1,1,2,'SETTLED')
       OR (p_checkpoint.row_version>0 AND p_checkpoint.closed_at=p_effect.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Q21 只提供唯一的原生义务身份和首次 BUY 成交，终态由留存 Q75 证明。
    SELECT o.* INTO STRICT obligation FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
           o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,o.arm_id,o.arm_code,
           o.portfolio_id,o.portfolio_version,o.portfolio_sha256,o.unit_id,o.unit_version,o.unit_sha256,
           o.candidate_id,o.security_id,o.execution_window_id)
        =(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
          p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,p_effect.arm_id,
          p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,p_effect.unit_id,
          p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,p_effect.execution_window_id);
    IF obligation.created_effect_kind IS DISTINCT FROM 'FILL'
       OR NOT EXISTS (
           SELECT 1 FROM dayu_platform.shadow_fills f
           WHERE (f.tenant_id,f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256)
                =(obligation.tenant_id,obligation.order_id,obligation.order_version,obligation.order_sha256,
                  obligation.fill_id,obligation.fill_ordinal,obligation.fill_sha256)
             AND (f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256,f.fill_side,f.quantity)
                =(obligation.created_effect_bundle_id,obligation.created_effect_bundle_version,
                  obligation.created_effect_bundle_sha256,'BUY',obligation.quantity)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT e.* INTO STRICT terminal_event FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_kind)=(obligation.tenant_id,obligation.obligation_id,'SETTLED');
    SELECT k.* INTO STRICT terminal_commit FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(terminal_event.tenant_id,terminal_event.experiment_id,terminal_event.experiment_version,
          terminal_event.experiment_config_sha256,terminal_event.knowledge_commit_ordinal,
          terminal_event.knowledge_manifest_root_sha256,terminal_event.knowledge_commit_sha256);
    -- 原读取器从 Q75 前驱、Q78、原 SETTLEMENT 操作键和 T1_RELEASE 分录重算完整来源。
    SELECT p.* INTO STRICT event_clock
    FROM dayu_platform._read_o15_settled_producer_clock_v1(terminal_event,terminal_commit) p;
    IF (event_clock.recorded_at,event_clock.business_effective_at,terminal_event.new_economic_state,
        terminal_event.new_enqueue_state,terminal_event.continuation_generation) IS DISTINCT FROM
       (p_effect.created_at,obligation.original_available_at,'SETTLED','CONFIRMED',0::bigint)
       OR (p_effect.effect_key_sha256 IN (
           dayu_platform._normal_settlement_operation_key_v1_internal(obligation,terminal_event.event_ordinal,
               terminal_event.prior_event_sha256,1,terminal_commit.knowledge_commit_ordinal),
           dayu_platform._normal_settlement_operation_key_v1_internal(obligation,terminal_event.event_ordinal,
               terminal_event.prior_event_sha256,2,terminal_commit.knowledge_commit_ordinal))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- G04 原生 SETTLEMENT 仅记录 checkpoint 身份和版本推进，不写后像摘要。
    expected_children:=json_build_array(json_build_object('child_ordinal',0,'identity',json_build_object(
        'tenant_id',p_checkpoint.tenant_id,'experiment_id',p_checkpoint.experiment_id,
        'experiment_version',p_checkpoint.experiment_version,'experiment_config_sha256',p_checkpoint.experiment_config_sha256,
        'decision_batch_id',p_checkpoint.decision_batch_id,'decision_batch_version',p_checkpoint.decision_batch_version,
        'decision_batch_sha256',p_checkpoint.decision_batch_sha256,'arm_id',p_checkpoint.arm_id,'arm_code',p_checkpoint.arm_code,
        'portfolio_id',p_checkpoint.portfolio_id,'portfolio_version',p_checkpoint.portfolio_version,
        'portfolio_sha256',p_checkpoint.portfolio_sha256,'unit_id',p_checkpoint.unit_id,'unit_version',p_checkpoint.unit_version,
        'unit_sha256',p_checkpoint.unit_sha256,'candidate_id',p_checkpoint.candidate_id,'security_id',p_checkpoint.security_id,
        'execution_window_id',p_checkpoint.execution_window_id,'checkpoint_id',p_checkpoint.checkpoint_id,
        'checkpoint_version',p_checkpoint.checkpoint_version),'detail',json_build_object(
        'checkpoint_id',p_checkpoint.checkpoint_id::text,'prior_row_version',p_checkpoint.row_version-1,
        'new_row_version',p_checkpoint.row_version,'edge','C_ALL_SETTLED')));
    IF dayu_platform.encode_pg_retained_json_value_v1(
            dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes)->'families'->'checkpoints',1)
       IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(expected_children,1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._verify_outcome_buy_settlement_v2(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_outcome_buy_settlement_v2(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
