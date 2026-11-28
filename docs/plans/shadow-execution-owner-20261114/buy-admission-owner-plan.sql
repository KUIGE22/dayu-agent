-- 从已固定的 BUY 读取与计划函数派生 owner 专用五键入口，沿用同语句内已有的原始 token 认证。
-- 先安装原 BUY 来源、资金和计划函数，以及 shadow-execution-late-claim.sql。
DO $install$
DECLARE
    entry record;
    source_function pg_catalog.pg_proc%ROWTYPE;
    owner_function pg_catalog.pg_proc%ROWTYPE;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    config text[]:=ARRAY['search_path=pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp','row_security=on','TimeZone=UTC'];
    source_arguments constant text:='(uuid,uuid,uuid,uuid,bigint,text)';
    owner_arguments constant text:='(uuid,uuid,uuid,uuid,bigint)';
    body text;
    invalid constant text:='SHADOW_BUY_OWNER_PLAN_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_proc p
           WHERE p.oid=pg_catalog.to_regprocedure(
               'dayu_shadow_execution._recheck_locked_execution_claim_v1'||owner_arguments)
             AND p.proowner=owner_oid AND p.provolatile='v' AND NOT p.prosecdef AND NOT p.proretset
             AND p.prorettype='dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regtype
             AND NOT EXISTS (
                 SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',owner_oid))) a
                 WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
             )
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    FOR entry IN SELECT * FROM (VALUES
        (1,'_read_buy_claim_economic_inputs_v1','_read_buy_owner_economic_inputs_v1',
         'abfbd9aec3e760286867d1601a128d13bfce07a1220aa7f4f4fe4ea9a39faf66',
         'acc87023f4f0ba73bddc961c2c4e2730d4bd0b8281e97eb377e3bee701022c00',
         'proposal dayu_platform.trade_proposals,line dayu_platform.trade_proposal_lines,'
         'risk dayu_platform.risk_verdicts,policy_snapshot_id uuid,policy_snapshot_version bigint,'
         'policy_snapshot_sha256 char(64),fee_tax_slippage_sha256 char(64),currency char(3),'
         'market_artifact_sha256 char(64),quote_price_minor numeric,quote_event_at timestamptz,'
         'slippage_ppm integer,upper_price_minor numeric,upper_notional_minor numeric,'
         'cumulative_fee_minor numeric,reserve_ceiling_minor numeric'),
        (2,'_read_locked_buy_funding_v1','_read_locked_buy_owner_funding_v1',
         '133ade0cba90c0f5e5caf1be3921747ab56812f7402961b47d593dbd2cee815d',
         '184c65116e8e5bce8c3d59594af18ed92cda8b546c1a797397741ba10af26f38',
         'cash_account_id uuid,cash_balance_minor numeric,cash_reserved_minor numeric,reserve_ceiling_minor numeric,'
         'available_cash_minor numeric,portfolio_economic_ordinal bigint,portfolio_economic_sha256 char(64),'
         'cash_row_version bigint,cash_projection_sha256 char(64)'),
        (3,'_plan_locked_buy_admission_v1','_plan_locked_buy_owner_admission_v1',
         'f3f09f25a4914e5486add4723b49aeef90fd6a15e43955d875ff8b2692a6a8e5',
         '0941b75cee6d69ae626951ad13666395373d374113baaff334835915fe106adc',
         'intent_bytes bytea,intent_sha256 char(64),operation_key_sha256 char(64),effect_id uuid,admission_id uuid,'
         'reservation_id uuid,order_id uuid,ledger_transaction_id uuid,resource_identity_sha256 char(64),'
         'reserve_amount_minor numeric,reserve_source json,reserve_resources json')
    ) v(ordinal,source_name,owner_name,source_sha,owner_sha,result_columns) ORDER BY ordinal
    LOOP
        SELECT p.* INTO STRICT source_function FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure('dayu_shadow_execution.'||entry.source_name||source_arguments);
        IF source_function.proowner<>owner_oid OR NOT source_function.prosecdef OR source_function.provolatile<>'v'
           OR NOT source_function.proretset OR source_function.prorettype<>'pg_catalog.record'::pg_catalog.regtype
           OR source_function.proisstrict OR source_function.prokind<>'f' OR source_function.proparallel<>'u'
           OR source_function.pronargdefaults<>0 OR source_function.proconfig IS DISTINCT FROM config
           OR source_function.prolang<>(SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
           OR source_function.proargnames[1:6] IS DISTINCT FROM
               ARRAY['p_tenant','p_request','p_job','p_attempt','p_fence','p_raw_lease_token']
           OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(source_function.prosrc,'UTF8')),'hex')<>entry.source_sha
           OR EXISTS (
               SELECT 1 FROM pg_catalog.aclexplode(COALESCE(source_function.proacl,pg_catalog.acldefault('f',owner_oid))) a
               WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
           ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;

        body:=pg_catalog.replace(source_function.prosrc,
            'dayu_shadow_execution._admit_execution_claim_v1(','dayu_shadow_execution._recheck_locked_execution_claim_v1(');
        body:=pg_catalog.replace(body,
            'dayu_shadow_execution._read_buy_claim_economic_inputs_v1(','dayu_shadow_execution._read_buy_owner_economic_inputs_v1(');
        body:=pg_catalog.replace(body,
            'dayu_shadow_execution._read_locked_buy_funding_v1(','dayu_shadow_execution._read_locked_buy_owner_funding_v1(');
        body:=pg_catalog.replace(body,',p_raw_lease_token','');
        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')<>entry.owner_sha THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;

        EXECUTE pg_catalog.format(
            'CREATE FUNCTION dayu_shadow_execution.%I(p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint) '
            'RETURNS TABLE (%s) LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE '
            'SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L',
            entry.owner_name,entry.result_columns,body);
        EXECUTE pg_catalog.format('ALTER FUNCTION dayu_shadow_execution.%I%s OWNER TO dayu_platform_function_owner',
            entry.owner_name,owner_arguments);
        EXECUTE pg_catalog.format(
            'REVOKE ALL ON FUNCTION dayu_shadow_execution.%I%s FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor',
            entry.owner_name,owner_arguments);

        SELECT p.* INTO STRICT owner_function FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure('dayu_shadow_execution.'||entry.owner_name||owner_arguments);
        IF owner_function.prosrc IS DISTINCT FROM body
           OR pg_catalog.pg_get_function_result(owner_function.oid) IS DISTINCT FROM
              pg_catalog.pg_get_function_result(source_function.oid)
           OR owner_function.proargnames IS DISTINCT FROM source_function.proargnames[1:5]||source_function.proargnames[7:]
           OR owner_function.proargmodes IS DISTINCT FROM source_function.proargmodes[1:5]||source_function.proargmodes[7:]
           OR owner_function.proallargtypes IS DISTINCT FROM source_function.proallargtypes[1:5]||source_function.proallargtypes[7:]
           OR (pg_catalog.to_jsonb(owner_function)-ARRAY[
                   'oid','proname','pronargs','proargtypes','proallargtypes','proargmodes','proargnames','prosrc','proacl'])
              IS DISTINCT FROM (pg_catalog.to_jsonb(source_function)-ARRAY[
                   'oid','proname','pronargs','proargtypes','proallargtypes','proargmodes','proargnames','prosrc','proacl'])
           OR EXISTS (
               SELECT 1 FROM pg_catalog.aclexplode(COALESCE(owner_function.proacl,pg_catalog.acldefault('f',owner_oid))) a
               WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
           ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
