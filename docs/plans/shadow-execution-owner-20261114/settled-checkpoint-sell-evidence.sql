-- O42 复核已提交 SELL T0 的 Q48 后像、原生 G04 及完整父链。
-- 参数为原 Q48 后像和同一截止点的真实 Q66。无返回值，证据失配时拒绝写入 Q76。
CREATE FUNCTION dayu_shadow_execution._verify_outcome_sell_t0_v2(
    p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    p_effect dayu_platform.execution_effect_bundles
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1;
    anchor dayu_platform.shadow_projection_receipts;
    admission record;
    order_before dayu_platform.shadow_orders;
    child json;
    invalid constant text:='SHADOW_SETTLED_OBSERVATION_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_effect.tenant_id IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_effect.tenant_id::text
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT row_security_active('dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT w.* INTO STRICT witness FROM dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 w
    WHERE (w.tenant_id,w.effect_bundle_id,w.effect_bundle_version,w.effect_bundle_sha256)
        =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256);
    IF witness.checkpoint_after IS DISTINCT FROM p_checkpoint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    child:=dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes)->'families'->'checkpoints'->0;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(p_effect,child);

    -- 成交 Q74 的前驱须为见证订单绑定的实际 SELL 准入，包含原清单根和提交摘要。
    anchor:=dayu_shadow_execution._read_sell_fill_t0_anchor_v1(p_effect);
    order_before:=witness.order_before;
    SELECT a.economic_commit_ordinal,a.economic_manifest_root_sha256,a.economic_commit_sha256
    INTO STRICT admission FROM dayu_platform.execution_effect_bundles a
    WHERE (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256,a.effect_kind)
        =(order_before.tenant_id,order_before.created_effect_bundle_id,order_before.created_effect_bundle_version,
          order_before.created_effect_bundle_sha256,'ADMISSION');
    IF (anchor.prior_commit_ordinal,anchor.prior_manifest_root_sha256,anchor.prior_commit_sha256) IS DISTINCT FROM
       (admission.economic_commit_ordinal,admission.economic_manifest_root_sha256,admission.economic_commit_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    PERFORM dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(p_effect);
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(p_effect);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._verify_outcome_sell_t0_v2(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_outcome_sell_t0_v2(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
