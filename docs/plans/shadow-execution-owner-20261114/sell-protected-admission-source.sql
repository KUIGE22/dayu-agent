-- 受保护 SELL 准入只读来源。须先安装原请求、BUY 人口、绑定行情和 SELL 资源读取。
-- 从固定的原读函数派生方向和人口调用，保留行情、审批与原始字节的同一套验证。
DO $install$
DECLARE
    owner_oid constant oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    invalid constant text:='SHADOW_SELL_ADMISSION_SOURCE_INSTALL_CONFLICT';
    item record;
    original pg_catalog.pg_proc%ROWTYPE;
    body text;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    FOR item IN SELECT * FROM (VALUES
        ('dayu_shadow_execution._read_single_buy_population_v1(uuid,uuid)',
         '_read_single_sell_population_v1',
         'proposal dayu_platform.trade_proposals,line dayu_platform.trade_proposal_lines,risk dayu_platform.risk_verdicts',
         'pg_catalog, dayu_shadow_execution, dayu_platform',
         '6c88c58ddae3a16392865c73de4988e990be1849d9fac1cdcb4d2c9a3e2fe0db',
         '2ba0974ddfaec0befe5e95cb1e88780f895af0d03a041d7c6417c9b8819fc1af'),
        ('dayu_shadow_execution._resolve_shadow_fill_market_source_v1(uuid,uuid)',
         '_resolve_shadow_sell_admission_market_v1',
         'quote json,quote_raw_bytes bytea,market_artifact json,market_event_snapshot_sha256 character(64)',
         'pg_catalog, dayu_shadow_execution, dayu_fill_control, dayu_platform, pg_temp',
         'b577ae48d3008c4a1c744d9d4a764a49906c0615e8c7897d029100d17c7af2e3',
         'da1f238202bed1da13dcde441f37fbc389bfe1423c922bb16d2d4913159e371a')
    ) x(signature,function_name,result_columns,original_search_path,original_sha,derived_sha)
    LOOP
        SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure(item.signature);
        IF original.proowner<>owner_oid OR original.prokind<>'f' OR NOT original.proretset
           OR NOT original.prosecdef OR original.prorettype<>'pg_catalog.record'::pg_catalog.regtype
           OR original.provolatile<>'s' OR original.proisstrict OR original.proparallel<>'u'
           OR original.prolang IS DISTINCT FROM (SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
           OR original.proconfig IS DISTINCT FROM ARRAY[
               'search_path='||item.original_search_path,'row_security=on','TimeZone=UTC']
           OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
               COALESCE(original.proacl,pg_catalog.acldefault('f',owner_oid))) a
               WHERE a.grantee<>owner_oid AND a.privilege_type='EXECUTE')
           OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
                IS DISTINCT FROM item.original_sha THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;

        IF item.function_name='_read_single_sell_population_v1' THEN
            body:=pg_catalog.replace(original.prosrc,
                'AND v.accepted_target_quantity = l.proposed_target_quantity AND v.accepted_delta_quantity > 0',
                $sell$AND v.accepted_target_quantity = l.proposed_target_quantity
      AND v.accepted_delta_quantity = v.accepted_target_quantity - v.current_quantity
      AND v.accepted_delta_quantity < 0 AND v.accepted_target_quantity >= 0
      AND v.lot_size > 0
      AND pg_catalog.mod(-v.accepted_delta_quantity, NULLIF(v.lot_size, 0)) = 0$sell$);
            body:=pg_catalog.replace(body,'SHADOW_BUY_POPULATION_INVALID','SHADOW_SELL_ADMISSION_SOURCE_INVALID');
        ELSE
            body:=pg_catalog.replace(original.prosrc,'_read_single_buy_population_v1','_read_single_sell_population_v1');
        END IF;
        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')
             IS DISTINCT FROM item.derived_sha THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;

        EXECUTE pg_catalog.format(
            'CREATE FUNCTION dayu_shadow_execution.%I(p_tenant uuid,p_request uuid) RETURNS TABLE (%s) '
            'LANGUAGE plpgsql STABLE SECURITY INVOKER '
            'SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp '
            'SET row_security=on SET TimeZone=''UTC'' AS %L',item.function_name,item.result_columns,body);
    END LOOP;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

CREATE FUNCTION dayu_shadow_execution._read_single_sell_admission_source_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (
    risk dayu_platform.risk_verdicts,
    proposal_line dayu_platform.trade_proposal_lines,
    decision_slot_id uuid,
    execution_window_id uuid,
    cash_account_id uuid,
    reference_price_minor numeric
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $source$
DECLARE
    source record;
    invalid constant text:='SHADOW_SELL_ADMISSION_SOURCE_INVALID';
BEGIN
    IF CURRENT_USER<>'dayu_platform_function_owner' OR p_tenant IS NULL OR p_request IS NULL
       OR pg_catalog.current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    SELECT pop.risk AS verdict,pop.line AS proposal_line,s.decision_slot_id,s.execution_window_id,
           cash.cash_account_id,b.reference_price_minor
    INTO STRICT source
    FROM dayu_shadow_execution._read_single_sell_population_v1(p_tenant,p_request) pop
    CROSS JOIN LATERAL (SELECT (pop.line).*) l
    CROSS JOIN LATERAL (SELECT (pop.risk).*) v
    JOIN dayu_platform.quant_decision_slots s ON (
        s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
        s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
        s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code
    )=(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
        l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
        l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,l.arm_id,l.arm_code)
    JOIN dayu_platform.baseline_allocation_batches a ON (
        a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
        a.decision_batch_id,a.decision_batch_version,a.decision_batch_sha256,a.arm_id,a.arm_code,
        a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
        a.baseline_allocation_batch_id,a.baseline_version,a.baseline_sha256
    )=(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
        l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,l.arm_id,l.arm_code,
        l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
        l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
    JOIN dayu_platform.baseline_allocation_lines b ON (
        b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
        b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.arm_id,b.arm_code,
        b.portfolio_id,b.portfolio_version,b.portfolio_sha256,
        b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256,
        b.unit_id,b.unit_version,b.unit_sha256,b.candidate_id,b.security_id,b.line_ordinal,b.line_sha256
    )=(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
        l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,l.arm_id,l.arm_code,
        l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
        l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,
        l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,l.baseline_line_ordinal,l.baseline_line_sha256)
    JOIN dayu_platform.quant_experiments e ON (
        e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
        e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256
    )=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
        a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256)
    JOIN dayu_platform.quant_policy_snapshots p ON (
        p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256
    )=(a.tenant_id,a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256)
    JOIN dayu_platform.shadow_cash_accounts cash ON (
        cash.tenant_id,cash.experiment_id,cash.experiment_version,cash.experiment_config_sha256,cash.arm_id,cash.arm_code,
        cash.portfolio_id,cash.portfolio_version,cash.portfolio_sha256,cash.currency
    )=(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.arm_id,l.arm_code,
        l.portfolio_id,l.portfolio_version,l.portfolio_sha256,p.currency)
    CROSS JOIN dayu_shadow_execution._resolve_shadow_sell_admission_market_v1(p_tenant,p_request) market
    WHERE a.state='SEALED' AND a.row_version=1 AND a.sealed_at IS NOT NULL
      AND p.state='SEALED' AND p.sealed_at IS NOT NULL
      AND (b.current_quantity,b.baseline_target_quantity,b.lot_size)=(v.current_quantity,l.baseline_target_quantity,v.lot_size)
      AND market.quote_raw_bytes IS NOT NULL
      AND b.reference_price_minor=(market.quote->>'price_minor')::numeric;

    risk:=source.verdict;
    proposal_line:=source.proposal_line;
    decision_slot_id:=source.decision_slot_id;
    execution_window_id:=source.execution_window_id;
    cash_account_id:=source.cash_account_id;
    reference_price_minor:=source.reference_price_minor;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$source$;

ALTER FUNCTION dayu_shadow_execution._read_single_sell_population_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._resolve_shadow_sell_admission_market_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_single_sell_admission_source_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_single_sell_population_v1(uuid,uuid),
    dayu_shadow_execution._resolve_shadow_sell_admission_market_v1(uuid,uuid),
    dayu_shadow_execution._read_single_sell_admission_source_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
