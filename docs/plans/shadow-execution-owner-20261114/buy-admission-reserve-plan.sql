-- 首笔 BUY 的原 G04 RESERVE_CASH 计划投影。输入由同事务私有 owner 准备。
CREATE FUNCTION dayu_shadow_execution._plan_buy_reserve_source_v1(
    p_line dayu_platform.trade_proposal_lines,
    p_cash dayu_platform.shadow_cash_accounts,
    p_window uuid,
    p_operation_key char(64),
    p_admission uuid,
    p_reservation uuid,
    p_resource_sha256 char(64)
)
RETURNS TABLE (reserve_source json,reserve_resources json)
LANGUAGE plpgsql IMMUTABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    debit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
BEGIN
    IF (
        ROW(p_line.tenant_id,p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
            p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256)
        = ROW(p_cash.tenant_id,p_cash.experiment_id,p_cash.experiment_version,p_cash.experiment_config_sha256,
              p_cash.arm_id,p_cash.arm_code,p_cash.portfolio_id,p_cash.portfolio_version,p_cash.portfolio_sha256)
        AND p_line.decision_batch_id IS NOT NULL AND p_line.decision_batch_version IS NOT NULL
        AND p_line.decision_batch_sha256 IS NOT NULL
        AND p_line.unit_id IS NOT NULL AND p_line.unit_version IS NOT NULL AND p_line.unit_sha256 IS NOT NULL
        AND p_line.candidate_id IS NOT NULL AND p_line.security_id IS NOT NULL
        AND p_cash.cash_account_id IS NOT NULL AND p_cash.currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND p_window IS NOT NULL AND p_admission IS NOT NULL AND p_reservation IS NOT NULL
        AND p_operation_key COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_resource_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_RESERVE_SOURCE_INVALID';
    END IF;

    -- 原 G04 ADMISSION_MEMBER 字段及编码次序。首笔单行 BUY 的成员序号固定为 0。
    reserve_source:=pg_catalog.json_build_object('kind','ADMISSION_MEMBER','fields',(
        '{' ||
        '"admission_id":' || dayu_platform.knowledge_text_json_v1(p_admission::text) || ',' ||
        '"arm_code":' || dayu_platform.knowledge_text_json_v1(p_line.arm_code) || ',' ||
        '"arm_id":' || dayu_platform.knowledge_text_json_v1(p_line.arm_id::text) || ',' ||
        '"candidate_id":' || dayu_platform.knowledge_text_json_v1(p_line.candidate_id::text) || ',' ||
        '"decision_batch_id":' || dayu_platform.knowledge_text_json_v1(p_line.decision_batch_id::text) || ',' ||
        '"decision_batch_sha256":' || dayu_platform.knowledge_bpchar_json_v1(p_line.decision_batch_sha256) || ',' ||
        '"decision_batch_version":' || dayu_platform.knowledge_int8_json_v1(p_line.decision_batch_version) || ',' ||
        '"execution_window_id":' || dayu_platform.knowledge_text_json_v1(p_window::text) || ',' ||
        '"experiment_config_sha256":' || dayu_platform.knowledge_bpchar_json_v1(p_line.experiment_config_sha256) || ',' ||
        '"experiment_id":' || dayu_platform.knowledge_text_json_v1(p_line.experiment_id::text) || ',' ||
        '"experiment_version":' || dayu_platform.knowledge_int8_json_v1(p_line.experiment_version) || ',' ||
        '"membership_ordinal":' || dayu_platform.knowledge_int4_json_v1(0) || ',' ||
        '"portfolio_id":' || dayu_platform.knowledge_text_json_v1(p_line.portfolio_id::text) || ',' ||
        '"portfolio_sha256":' || dayu_platform.knowledge_bpchar_json_v1(p_line.portfolio_sha256) || ',' ||
        '"portfolio_version":' || dayu_platform.knowledge_int8_json_v1(p_line.portfolio_version) || ',' ||
        '"reservation_purpose":' || dayu_platform.knowledge_text_json_v1('BUY_CASH_CEILING') || ',' ||
        '"reservation_resource_identity_sha256":' || dayu_platform.knowledge_bpchar_json_v1(p_resource_sha256) || ',' ||
        '"resource_kind":' || dayu_platform.knowledge_text_json_v1('CASH') || ',' ||
        '"security_id":' || dayu_platform.knowledge_text_json_v1(p_line.security_id::text) || ',' ||
        '"tenant_id":' || dayu_platform.knowledge_text_json_v1(p_line.tenant_id::text) || ',' ||
        '"unit_id":' || dayu_platform.knowledge_text_json_v1(p_line.unit_id::text) || ',' ||
        '"unit_sha256":' || dayu_platform.knowledge_bpchar_json_v1(p_line.unit_sha256) || ',' ||
        '"unit_version":' || dayu_platform.knowledge_int8_json_v1(p_line.unit_version) ||
        '}')::json);

    -- 仅填原资源投影读取的字段。两腿的证券与原 RESERVE 交易相同。
    credit_post.account_kind:='CASH_AVAILABLE';
    credit_post.cash_account_id:=p_cash.cash_account_id;
    credit_post.cash_currency:=p_cash.currency;
    credit_post.currency:=p_cash.currency;
    credit_post.security_id:=p_line.security_id;

    debit_post:=credit_post;
    debit_post.account_kind:='CASH_RESERVED';
    debit_post.reservation_decision_batch_id:=p_line.decision_batch_id;
    debit_post.reservation_decision_batch_version:=p_line.decision_batch_version;
    debit_post.reservation_decision_batch_sha256:=p_line.decision_batch_sha256;
    debit_post.reservation_unit_id:=p_line.unit_id;
    debit_post.reservation_unit_version:=p_line.unit_version;
    debit_post.reservation_unit_sha256:=p_line.unit_sha256;
    debit_post.reservation_candidate_id:=p_line.candidate_id;
    debit_post.reservation_security_id:=p_line.security_id;
    debit_post.reservation_execution_window_id:=p_window;
    debit_post.reservation_id:=p_reservation;
    debit_post.reservation_effect_key_sha256:=p_operation_key;
    debit_post.reservation_purpose:='BUY_CASH_CEILING';
    debit_post.reservation_resource_kind:='CASH';
    debit_post.reservation_cash_account_id:=p_cash.cash_account_id;
    debit_post.reservation_cash_currency:=p_cash.currency;
    debit_post.reservation_resource_identity_sha256:=p_resource_sha256;
    -- 原 CASH_RESERVED 投影排除 creation SHA。实际 Q20 必须随后绑定真实 Q18 creation SHA。
    debit_post.reservation_creation_sha256:=NULL;

    reserve_resources:=pg_catalog.json_build_object(
        'debit',dayu_platform._ledger_resource_projection_v2(debit_post,'ADMISSION','RESERVE_CASH')::json,
        'credit',dayu_platform._ledger_resource_projection_v2(credit_post,'ADMISSION','RESERVE_CASH')::json
    );
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_buy_reserve_source_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,uuid,char(64),uuid,uuid,char(64)
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_buy_reserve_source_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.shadow_cash_accounts,uuid,char(64),uuid,uuid,char(64)
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
