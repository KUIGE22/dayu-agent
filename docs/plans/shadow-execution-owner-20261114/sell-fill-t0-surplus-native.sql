-- 隔离共装候选。原 Q18 共享不变量之后仅增加正费首笔全量 SELL 的余款关闭分支。
-- 原 O14 先写入实际账本，Q16 仍保有锁定前像，Q15 仍停在 ADMISSION 头。
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_t0_surplus_cas_v1(
    p_before dayu_platform.shadow_reservations,p_after dayu_platform.shadow_reservations
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1;
    effect dayu_platform.execution_effect_bundles;
    fee_row dayu_platform.shadow_fee_accruals;
    invalid constant text:='SHADOW_SELL_FILL_RESERVATION_CLOSE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_before.tenant_id IS NULL
       OR p_before.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT row_security_active('dayu_platform.shadow_reservations'::regclass)
       OR NOT row_security_active('dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT w.* INTO STRICT witness FROM dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 w
    WHERE (w.tenant_id,w.effect_id,w.effect_version,w.effect_sha256)
        =(p_before.tenant_id,p_after.last_effect_bundle_id,p_after.last_effect_bundle_version,p_after.last_effect_bundle_sha256)
      AND w.writer_xid=pg_current_xact_id_if_assigned();
    effect:=(witness.population).effect;
    fee_row:=(witness.population).fee_row;
    IF p_before.arm_code NOT IN ('Q0','A1','A2')
       OR p_before.arm_code IS DISTINCT FROM effect.arm_code
       OR (p_before.reservation_purpose,p_before.resource_kind,p_before.state,p_after.state)
         IS DISTINCT FROM ('SELL_FEE_CASH_CEILING','CASH','HELD','RELEASED')
       OR (effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
         IS DISTINCT FROM (witness.tenant_id,witness.effect_id,witness.effect_version,witness.effect_sha256)
       OR (effect.effect_kind,effect.effect_ordinal,effect.effect_bundle_version,
            effect.expected_reservation_delta_count,effect.expected_ledger_transaction_count,effect.expected_ledger_posting_count)
         IS DISTINCT FROM ('FILL',0,1,2,5,10)
       OR ((p_before.remaining_amount>fee_row.incremental_fee_minor AND fee_row.incremental_fee_minor>0)
            AND (p_after.filled_amount,p_after.released_amount) =
                (fee_row.incremental_fee_minor,p_before.remaining_amount-fee_row.incremental_fee_minor)
            AND to_jsonb(p_after)@>dayu_shadow_execution._buy_fill_transition_last_fx_v1(effect)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fee_fill_reservation_close_v1(effect,p_before,p_after);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 安装时分别核对前像和后像。写入时只接受已安装并启用的原生后像。
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1(p_successor boolean DEFAULT true)
RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    owner_oid constant oid:='dayu_platform_function_owner'::regrole;
    q18_table constant regclass:='dayu_platform.shadow_reservations'::regclass;
    q18_routine constant regprocedure:='dayu_platform.guard_q018_storage_v1()'::regprocedure;
    invalid constant text:='SHADOW_SELL_FILL_SURPLUS_DEPLOYMENT_INVALID';
BEGIN
    IF p_successor IS NULL OR current_setting('server_encoding') IS DISTINCT FROM 'UTF8'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_class c
                        WHERE c.oid=q18_table AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity)
       OR NOT EXISTS (
           SELECT 1 FROM pg_trigger t
           WHERE (t.tgrelid,t.tgfoid,t.tgname::text)=(q18_table,q18_routine,'tr_q018_storage_v1')
             AND NOT t.tgisinternal AND t.tgenabled='A' AND t.tgtype=27
             AND t.tgqual IS NULL AND t.tgattr::text='' AND t.tgnargs=0
             AND t.tgconstraint=0 AND t.tgconstrrelid=0 AND NOT t.tgdeferrable AND NOT t.tginitdeferred
             AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
       ) OR (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=q18_table AND t.tgfoid=q18_routine)<>1
       OR EXISTS (
           SELECT 1 FROM (VALUES
               ('dayu_platform.guard_q018_storage_v1()',
                CASE WHEN p_successor THEN '4454aa584721981c3f61b5d5de74415d8dccc1aaed49a270c608d1825af05f8e'
                     ELSE '262c22a338bafd7f5c5e5b54effd47774a1a1ff36a45a3e1cb264b8ac2458273' END,
                'v',true,'pg_catalog.trigger',ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
               ('dayu_shadow_execution._assert_sell_fill_t0_surplus_cas_v1(dayu_platform.shadow_reservations,dayu_platform.shadow_reservations)',
                'b6f9387acb18e52f7f25f2066db43f0cc86986695fbe0e0e94d68681abadd8ff','v',false,'pg_catalog.void',
                ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
               ('dayu_shadow_execution._assert_sell_fee_fill_reservation_close_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations)',
                'b2e2a121e605980e64737354a99ab37f23abaeee5bc8d81f2a58ef833fc60c0d','v',false,'pg_catalog.void',
                ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
               ('dayu_shadow_execution._project_sell_fee_fill_reservation_close_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_fee_accruals)',
                '8e5d5152c841d4ed0f09c67d70047cc24ea5b1108a3964d1ae321b5fc97c9703','i',false,'dayu_platform.shadow_reservations',
                ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC'])
           ) e(signature,source_sha,volatility,is_definer,return_type,settings)
           LEFT JOIN pg_proc p ON p.oid=to_regprocedure(e.signature)
           WHERE p.oid IS NULL OR p.proowner<>owner_oid OR p.prokind<>'f' OR p.proretset OR p.proisstrict
              OR p.prosecdef IS DISTINCT FROM e.is_definer OR p.proparallel<>'u' OR p.pronargdefaults<>0
              OR p.provolatile::text IS DISTINCT FROM e.volatility
              OR p.prorettype IS DISTINCT FROM to_regtype(e.return_type)
              OR p.proconfig IS DISTINCT FROM e.settings
              OR p.prolang IS DISTINCT FROM (SELECT oid FROM pg_language WHERE lanname='plpgsql')
              OR EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',owner_oid))) a WHERE a.grantee<>owner_oid)
              OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM e.source_sha
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_t0_surplus_cas_v1(
    dayu_platform.shadow_reservations,dayu_platform.shadow_reservations) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1(boolean) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_sell_fill_t0_surplus_cas_v1(
    dayu_platform.shadow_reservations,dayu_platform.shadow_reservations),
    dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1(boolean)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    old_marker constant text:='    -- R_CLOSE_OR_INVERSE';
    branch constant text:=$branch$    IF (OLD.state='HELD' AND NEW.state='RELEASED' AND OLD.arm_code IN ('Q0','A1','A2')
        AND OLD.reservation_purpose='SELL_FEE_CASH_CEILING' AND OLD.resource_kind='CASH'
        AND (NEW.last_effect_kind,NEW.last_effect_ordinal,NEW.last_effect_bundle_version)=('FILL',0,1)) IS TRUE THEN
        PERFORM dayu_shadow_execution._assert_sell_fill_t0_surplus_cas_v1(OLD,NEW);
        RETURN NEW;
    END IF;
$branch$;
    successor text;
    invalid constant text:='SHADOW_SELL_FILL_SURPLUS_DEPLOYMENT_INVALID';
BEGIN
    IF current_user<>session_user OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    LOCK TABLE dayu_platform.shadow_reservations IN ACCESS EXCLUSIVE MODE;
    PERFORM dayu_shadow_execution._assert_sell_fill_positive_native_v1();
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1(false);
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p
    WHERE p.oid='dayu_platform.guard_q018_storage_v1()'::pg_catalog.regprocedure;
    IF length(original.prosrc)-length(replace(original.prosrc,old_marker,''))<>length(old_marker) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=replace(original.prosrc,old_marker,branch||old_marker);
    EXECUTE replace(pg_catalog.pg_get_functiondef(original.oid),original.prosrc,successor);
    SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1();
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
