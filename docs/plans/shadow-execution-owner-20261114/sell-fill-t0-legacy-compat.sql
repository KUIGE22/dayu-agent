-- 隔离共装的旧配置验证。必须在旧目录通过审核后、原生 SELL T0 叠加前安装。
CREATE FUNCTION dayu_shadow_execution._sell_t0_legacy_routines_v1()
RETURNS TABLE(signature text,predecessor_sha256 text,successor_sha256 text)
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    VALUES
        ('dayu_platform._ledger_effect_operation_v2(uuid,uuid,bigint)',
         '34ed77142e6c84480366e2ede4e9be6b4aa986e59d8ff1f93fb6b9baf5a11f87','58a4e5bbf7352765a970f1a191c8a7b2c7b28ede17163385061dc988c66ce775'),
        ('dayu_platform._ledger_native_effect_operation_v1_internal(uuid,uuid,bigint,dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])',
         '7cc6c8c37878878cbe1baea25a5aa8134c0bec2ad8c4b5121ca0c7f27b9bd5a8','eb382a048f749e27bbf642eb039835ebd46a2f29c7fc7f27afee1b6fb6a932aa'),
        ('dayu_platform.guard_q048_storage_v1()',
         '0fe1b749cd09a801cdbe7153b3f054c9e8bada65cc8c35f26ba37a5cdebf56db','cfd7cf4020d36df0c710d7c662333082fee4dbcff9f98cb1797dd4960710f568'),
        ('dayu_platform.fee_positive_population_exact_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots)',
         '4ed23411f23000f0e68d9fe536d15ecebb9be24e84b7e924cbc6008fe11b8606','e3a6bea8c4ac065829c6f8aedb8dc8a8fac320382d0e87418eae559af897152b'),
        ('dayu_shadow_execution._verify_buy_producer_deployment_v1()',
         'f064dbe8bf844a4549d371a4203ec23d33a088bc85375c4df082eede48ff1a12','d430b874c8557f29c2f2481fdda9c285bb1e2dd1e32062be7890905510856fcd'),
        ('dayu_shadow_execution._verify_buy_combined_deployment_v1()',
         '56eed6d0018df3d93811c211964edaa790f5c5b5adf91c9b61cd048a2384ba78','7b04a4307cbdf8abd916e6e1d30b2b047d739e6d752a0cba52d2772a120fdf75'),
        ('dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(uuid,uuid)',
         '889776ae9febdd0d22b689dd847a6b8517a19c58fddc1a72cc3571aa54b6d967','2269889d828f0a73b62a1160c6835455a85a406bd0612b1b2b2756bac0a3f3ef'),
        ('dayu_platform.parse_pg_retained_canonical_document_v1(bytea)',
         '2ce01dd78cc79dc75f71bf8e9c43c2e33a16524ebaf3d78ea762c8cf1aaf42e9','589348935f25ee94b734a17f6d471cdc1acd3b3f15c1141b507c5e5ad1c4b077')
$body$;

CREATE TABLE dayu_shadow_execution.sell_t0_legacy_source_v1 (
    signature text PRIMARY KEY,
    source text NOT NULL
);
ALTER TABLE dayu_shadow_execution.sell_t0_legacy_source_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.sell_t0_legacy_source_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY sell_t0_legacy_read ON dayu_shadow_execution.sell_t0_legacy_source_v1
    FOR SELECT TO dayu_platform_function_owner USING (true);
REVOKE ALL ON dayu_shadow_execution.sell_t0_legacy_source_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher,dayu_platform_function_owner;
GRANT SELECT ON dayu_shadow_execution.sell_t0_legacy_source_v1 TO dayu_platform_function_owner;
CREATE TRIGGER tr_sell_t0_legacy_immutable BEFORE UPDATE OR DELETE ON dayu_shadow_execution.sell_t0_legacy_source_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER tr_sell_t0_legacy_no_truncate BEFORE TRUNCATE ON dayu_shadow_execution.sell_t0_legacy_source_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.sell_t0_legacy_source_v1 ENABLE ALWAYS TRIGGER tr_sell_t0_legacy_immutable;
ALTER TABLE dayu_shadow_execution.sell_t0_legacy_source_v1 ENABLE ALWAYS TRIGGER tr_sell_t0_legacy_no_truncate;

-- 已批准的旧配置继续验证旧描述符。仅已审查的精确后继可还原函数体，
-- 其当前 OID、签名、属性、属主和 ACL 仍通过各旧校验器原来的目录条件。
CREATE FUNCTION dayu_shadow_execution._sell_t0_legacy_routine_v1(p_oid oid)
RETURNS TABLE(source text,definition text)
LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual pg_proc%ROWTYPE;
    entry record;
    candidate text;
    invalid constant text:='SHADOW_SELL_T0_LEGACY_CATALOG_INVALID';
BEGIN
    SELECT p.* INTO STRICT actual FROM pg_proc p WHERE p.oid=p_oid;
    source:=actual.prosrc;
    definition:=pg_get_functiondef(p_oid);
    SELECT e.* INTO entry FROM dayu_shadow_execution._sell_t0_legacy_routines_v1() e
    WHERE to_regprocedure(e.signature)=p_oid;
    IF FOUND AND encode(sha256(convert_to(source,'UTF8')),'hex') IS DISTINCT FROM entry.predecessor_sha256 THEN
        IF encode(sha256(convert_to(source,'UTF8')),'hex') IS DISTINCT FROM entry.successor_sha256
           OR length(definition)-length(replace(definition,source,''))<>length(source) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=entry.signature;
        END IF;
        SELECT r.source INTO STRICT candidate FROM dayu_shadow_execution.sell_t0_legacy_source_v1 r WHERE r.signature=entry.signature;
        IF encode(sha256(convert_to(candidate,'UTF8')),'hex') IS DISTINCT FROM entry.predecessor_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=entry.signature;
        END IF;
        definition:=replace(definition,source,candidate);
        source:=candidate;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._sell_t0_legacy_routines_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._sell_t0_legacy_routine_v1(oid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._sell_t0_legacy_routines_v1(),
    dayu_shadow_execution._sell_t0_legacy_routine_v1(oid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

DO $install$
DECLARE
    legacy_profile text;
    patch record;
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    successor text;
    invalid constant text:='SHADOW_SELL_T0_LEGACY_CATALOG_INVALID';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    legacy_profile:=dayu_shadow_execution._verify_sell_admission_deployment_v1();
    INSERT INTO dayu_shadow_execution.sell_t0_legacy_source_v1 (signature,source)
    SELECT e.signature,p.prosrc FROM dayu_shadow_execution._sell_t0_legacy_routines_v1() e
    JOIN pg_proc p ON p.oid=to_regprocedure(e.signature)
    WHERE encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=e.predecessor_sha256;
    IF (SELECT count(*) FROM dayu_shadow_execution.sell_t0_legacy_source_v1)<>8 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    FOR patch IN SELECT * FROM (VALUES
        ('dayu_shadow_execution._verify_buy_producer_deployment_v1()',
         'f064dbe8bf844a4549d371a4203ec23d33a088bc85375c4df082eede48ff1a12','d430b874c8557f29c2f2481fdda9c285bb1e2dd1e32062be7890905510856fcd',
         $before$pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')||E'\n'||
                    pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.pg_get_functiondef(p.oid)$before$,$after$pg_catalog.convert_to((SELECT d.source FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d),'UTF8')),'hex')||E'\n'||
                    pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to((SELECT d.definition FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d)$after$),
        ('dayu_shadow_execution._verify_buy_combined_deployment_v1()',
         '56eed6d0018df3d93811c211964edaa790f5c5b5adf91c9b61cd048a2384ba78','7b04a4307cbdf8abd916e6e1d30b2b047d739e6d752a0cba52d2772a120fdf75',
         $before$pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')||E'\n'||
               pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.pg_get_functiondef(p.oid)$before$,$after$pg_catalog.convert_to((SELECT d.source FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d),'UTF8')),'hex')||E'\n'||
               pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to((SELECT d.definition FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d)$after$),
        ('dayu_shadow_execution._verify_sell_admission_deployment_v1()',
         '93e2902178961a93e3b363d8b9c43de8027b28c2492718624c04342eab4309bd','e5724866b410d8bb5782eaac10da41cc0057d57a623c3220701ce933dc09b535',
         $before$pg_get_function_identity_arguments(p.oid),pg_get_functiondef(p.oid),$before$,$after$pg_get_function_identity_arguments(p.oid),(SELECT d.definition FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d),$after$)
        ,('dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(uuid,uuid)',
         '889776ae9febdd0d22b689dd847a6b8517a19c58fddc1a72cc3571aa54b6d967','2269889d828f0a73b62a1160c6835455a85a406bd0612b1b2b2756bac0a3f3ef',
         $before$pg_catalog.convert_to(p.prosrc,'UTF8')$before$,$after$pg_catalog.convert_to((SELECT d.source FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d),'UTF8')$after$)
        ,('dayu_platform.parse_pg_retained_canonical_document_v1(bytea)',
         '2ce01dd78cc79dc75f71bf8e9c43c2e33a16524ebaf3d78ea762c8cf1aaf42e9','589348935f25ee94b734a17f6d471cdc1acd3b3f15c1141b507c5e5ad1c4b077',
         $before$  WHILE v_index<v_length LOOP$before$,$after$  -- 单次展开受原字节上限约束的 TOAST 数据。逐字节扫描规则及返回原字节比对不变。
  p_bytes:=pg_catalog.substring(p_bytes,1,v_length::integer);
  WHILE v_index<v_length LOOP$after$)
    ) s(signature,predecessor,successor,before_fragment,after_fragment) LOOP
        SELECT p.* INTO STRICT original FROM pg_proc p WHERE p.oid=to_regprocedure(patch.signature);
        successor:=replace(original.prosrc,patch.before_fragment,patch.after_fragment);
        IF encode(sha256(convert_to(original.prosrc,'UTF8')),'hex') IS DISTINCT FROM patch.predecessor
           OR encode(sha256(convert_to(successor,'UTF8')),'hex') IS DISTINCT FROM patch.successor
           OR length(original.prosrc)-length(replace(original.prosrc,patch.before_fragment,''))<>length(patch.before_fragment) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature;
        END IF;
        EXECUTE replace(pg_get_functiondef(original.oid),original.prosrc,successor);
        SELECT p.* INTO STRICT installed FROM pg_proc p WHERE p.oid=original.oid;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature;
        END IF;
    END LOOP;
    IF dayu_shadow_execution._verify_sell_admission_deployment_v1() IS DISTINCT FROM legacy_profile THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$install$;
