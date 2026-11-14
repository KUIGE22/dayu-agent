-- 原 O14 的 RESERVE_CASH 交易与两腿摘要。在 Q66 子清单形成前准备原生行。
CREATE FUNCTION dayu_shadow_execution._plan_buy_admission_ledger_v1(
    p_effect dayu_platform.execution_effect_bundles,
    p_line dayu_platform.trade_proposal_lines,
    p_cash dayu_platform.shadow_cash_accounts,
    p_admission uuid,p_reservation uuid,p_resource_sha256 char(64),p_transaction uuid,p_amount numeric
)
RETURNS TABLE (
    transaction_row dayu_platform.shadow_ledger_transactions,
    posting_rows dayu_platform.shadow_ledger_postings[],
    transaction_plan json
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    scope_identity jsonb;
    posting_identity jsonb;
    reserve record;
    hashed record;
    debit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
BEGIN
    IF (
        ROW(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
            p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
            p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
            p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
            p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256)
        = ROW(p_line.tenant_id,p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
              p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256,
              p_line.decision_batch_id,p_line.decision_batch_version,p_line.decision_batch_sha256,
              p_line.unit_id,p_line.unit_version,p_line.unit_sha256,p_line.candidate_id,p_line.security_id,
              p_line.proposal_id,p_line.proposal_version,p_line.proposal_sha256)
        AND p_line.proposed_target_quantity>p_line.current_quantity
        AND p_effect.effect_kind='ADMISSION' AND p_effect.effect_ordinal=0
        AND p_effect.execution_effect_bundle_id IS NOT NULL AND p_effect.effect_bundle_version=1
        AND p_effect.economic_commit_ordinal=2 AND pg_catalog.isfinite(p_effect.created_at)
        AND p_transaction IS NOT NULL AND p_amount>0
        AND p_amount<1e26::numeric
        AND p_amount=pg_catalog.trunc(p_amount)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_ADMISSION_LEDGER_INVALID';
    END IF;

    SELECT * INTO STRICT reserve FROM dayu_shadow_execution._plan_buy_reserve_source_v1(
        p_line,p_cash,p_effect.execution_window_id,p_effect.effect_key_sha256,
        p_admission,p_reservation,p_resource_sha256);
    scope_identity:=pg_catalog.jsonb_build_object(
        'tenant_id',p_effect.tenant_id,'experiment_id',p_effect.experiment_id,
        'experiment_version',p_effect.experiment_version,'experiment_config_sha256',p_effect.experiment_config_sha256,
        'arm_id',p_effect.arm_id,'arm_code',p_effect.arm_code,'portfolio_id',p_effect.portfolio_id,
        'portfolio_version',p_effect.portfolio_version,'portfolio_sha256',p_effect.portfolio_sha256);
    posting_identity:=scope_identity||pg_catalog.jsonb_build_object(
        'ledger_transaction_id',p_transaction,'transaction_version',1,'created_at',p_effect.created_at);
    transaction_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_ledger_transactions,
        posting_identity||pg_catalog.jsonb_build_object(
            'currency',p_cash.currency,'security_id',p_effect.security_id,
            'economic_commit_ordinal',p_effect.economic_commit_ordinal,
            'economic_manifest_root_sha256',p_effect.economic_manifest_root_sha256,
            'economic_commit_sha256',p_effect.economic_commit_sha256,
            'economic_transaction_ordinal',0,'transaction_kind','RESERVE','transaction_amount_minor',p_amount,
            'effect_decision_batch_id',p_effect.decision_batch_id,
            'effect_decision_batch_version',p_effect.decision_batch_version,
            'effect_decision_batch_sha256',p_effect.decision_batch_sha256,'effect_unit_id',p_effect.unit_id,
            'effect_unit_version',p_effect.unit_version,'effect_unit_sha256',p_effect.unit_sha256,
            'effect_candidate_id',p_effect.candidate_id,'effect_security_id',p_effect.security_id,
            'effect_execution_window_id',p_effect.execution_window_id,'effect_effect_kind',p_effect.effect_kind,
            'effect_effect_ordinal',p_effect.effect_ordinal,'effect_effect_bundle_id',p_effect.execution_effect_bundle_id,
            'effect_effect_bundle_version',p_effect.effect_bundle_version,
            'effect_effect_bundle_sha256',p_effect.effect_bundle_sha256));
    debit_post:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
        (reserve.reserve_resources::jsonb->'debit')||posting_identity||
        pg_catalog.jsonb_build_object('posting_ordinal',0,'debit',p_amount,'credit',0));
    credit_post:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
        (reserve.reserve_resources::jsonb->'credit')||posting_identity||
        pg_catalog.jsonb_build_object('posting_ordinal',1,'debit',0,'credit',p_amount));
    SELECT * INTO STRICT hashed
    FROM dayu_platform._ledger_build_native_hashes_v1_internal(
        transaction_row,ARRAY[debit_post,credit_post],'ADMISSION','RESERVE_CASH');
    transaction_row:=hashed.transaction_row;
    posting_rows:=hashed.posting_rows;
    transaction_plan:=pg_catalog.json_build_object(
        'economic_transaction_ordinal',0,'role','RESERVE_CASH','source_child_ordinal',0,
        'ledger_transaction_id',p_transaction,'transaction_version',1,'source_identity',reserve.reserve_source,
        'amount',pg_catalog.trunc(p_amount)::text,'currency',p_cash.currency,'security_id',p_effect.security_id,
        'resource_identity',reserve.reserve_resources);
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_buy_admission_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,
    uuid,uuid,char(64),uuid,numeric
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_buy_admission_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,
    uuid,uuid,char(64),uuid,numeric
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
