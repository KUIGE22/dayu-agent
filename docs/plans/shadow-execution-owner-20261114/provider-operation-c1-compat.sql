-- 隔离空库候选。单根事务安装于冻结的 Q51 守卫之后。
-- 原计费二进制编解码器和历史行保留；此候选没有已有 Q32/Q51 数据升级路径。
DO $preflight$
DECLARE guard pg_catalog.pg_proc%ROWTYPE;
BEGIN
    IF current_user <> session_user OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = current_user AND rolsuper
    ) OR pg_catalog.current_setting('server_encoding') <> 'UTF8'
      OR pg_catalog.current_setting('transaction_isolation') <> 'read committed'
      OR pg_catalog.current_setting('session_replication_role') <> 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='BILLING_OPERATION_CODEC_INSTALL_CONFLICT';
    END IF;

    LOCK TABLE dayu_platform.model_provider_request_receipts, dayu_platform.provider_bill_matches
        IN ACCESS EXCLUSIVE MODE;
    IF EXISTS (SELECT 1 FROM dayu_platform.model_provider_request_receipts)
       OR EXISTS (SELECT 1 FROM dayu_platform.provider_bill_matches) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='BILLING_OPERATION_CODEC_INSTALL_CONFLICT';
    END IF;

    SELECT p.* INTO guard FROM pg_catalog.pg_proc p
    WHERE p.oid = pg_catalog.to_regprocedure('dayu_platform.guard_provider_bill_chain_relations_v1()');
    IF NOT FOUND OR guard.proowner <> 'dayu_platform_function_owner'::pg_catalog.regrole
       OR guard.prolang <> (SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
       OR guard.prokind <> 'f' OR guard.provolatile <> 'v' OR guard.proparallel <> 'u'
       OR guard.proisstrict OR NOT guard.prosecdef OR guard.prorettype <> 'pg_catalog.trigger'::pg_catalog.regtype
       OR guard.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(guard.prosrc,'UTF8')),'hex')
           <> 'fc91dee6376de15901e81bf532984d771889df225459bf8a43d12f01c2512797'
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_trigger t WHERE t.tgrelid='dayu_platform.provider_bill_matches'::pg_catalog.regclass
             AND t.tgname='tr_provider_bill_digest_chain_v1' AND t.tgfoid=guard.oid
             AND NOT t.tgisinternal AND t.tgtype=7 AND t.tgenabled='O' AND t.tgnargs=0
             AND t.tgqual IS NULL AND t.tgconstraint=0
       ) OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_class c WHERE c.oid='dayu_platform.model_provider_request_receipts'::pg_catalog.regclass
             AND c.relrowsecurity AND c.relforcerowsecurity
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='BILLING_OPERATION_CODEC_INSTALL_CONFLICT';
    END IF;
END;
$preflight$;

CREATE FUNCTION dayu_platform._c1_provider_operation_identity_preimage_v1(p_state varchar, p_operation_id varchar)
RETURNS bytea
LANGUAGE plpgsql IMMUTABLE PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path=pg_catalog, dayu_platform
AS $body$
DECLARE v_id bytea; v_state bytea;
BEGIN
    IF p_state IS NULL OR p_state COLLATE pg_catalog."C" NOT IN ('OBSERVED','NOT_OBSERVED','UNAVAILABLE')
       OR (p_state = 'OBSERVED') IS DISTINCT FROM (p_operation_id IS NOT NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='BILL_PENDING_SOURCE_LINEAGE_INVALID';
    END IF;
    IF p_operation_id IS NOT NULL AND NOT (p_operation_id IS NFC NORMALIZED) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='BILL_PENDING_SOURCE_LINEAGE_INVALID';
    END IF;
    v_id := pg_catalog.convert_to(COALESCE(p_operation_id,''),'UTF8');
    v_state := pg_catalog.convert_to(p_state,'UTF8');
    IF p_state = 'OBSERVED' AND pg_catalog.octet_length(v_id) NOT BETWEEN 1 AND 160 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='BILL_PENDING_SOURCE_LINEAGE_INVALID';
    END IF;
    RETURN pg_catalog.convert_to('30:PROVIDER_OPERATION_IDENTITY_V1','UTF8')
        || pg_catalog.convert_to(pg_catalog.octet_length(v_state)::text || ':','UTF8') || v_state
        || pg_catalog.convert_to(pg_catalog.octet_length(v_id)::text || ':','UTF8') || v_id;
END;
$body$;

ALTER FUNCTION dayu_platform._c1_provider_operation_identity_preimage_v1(varchar,varchar)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._c1_provider_operation_identity_preimage_v1(varchar,varchar)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._guard_c1_provider_operation_identity_v1()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog, dayu_platform SET row_security=on
AS $body$
BEGIN
    IF TG_OP <> 'INSERT' OR TG_NARGS <> 0
       OR TG_RELID <> 'dayu_platform.model_provider_request_receipts'::pg_catalog.regclass
       OR pg_catalog.bpcharsend(NEW.provider_operation_identity_sha256) IS DISTINCT FROM
           pg_catalog.convert_to(pg_catalog.encode(pg_catalog.sha256(
               dayu_platform._c1_provider_operation_identity_preimage_v1(
                   NEW.provider_operation_identity_state, NEW.provider_operation_id
               )
           ),'hex'),'UTF8') THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='BILL_PENDING_SOURCE_LINEAGE_INVALID';
    END IF;
    RETURN NEW;
END;
$body$;

ALTER FUNCTION dayu_platform._guard_c1_provider_operation_identity_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._guard_c1_provider_operation_identity_v1()
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;

CREATE TRIGGER tr_q032_c1_operation_identity_v1 BEFORE INSERT ON dayu_platform.model_provider_request_receipts
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_c1_provider_operation_identity_v1();

DO $replace$
DECLARE source text;
BEGIN
    SELECT p.prosrc INTO STRICT source FROM pg_catalog.pg_proc p
    WHERE p.oid=pg_catalog.to_regprocedure('dayu_platform.guard_provider_bill_chain_relations_v1()');
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(source,'UTF8')),'hex')
        <> 'fc91dee6376de15901e81bf532984d771889df225459bf8a43d12f01c2512797' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='BILLING_OPERATION_CODEC_INSTALL_CONFLICT';
    END IF;
    EXECUTE pg_catalog.format(
        'CREATE OR REPLACE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1() RETURNS trigger '
        'LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER '
        'SET search_path=pg_catalog, dayu_platform SET row_security=on AS %L',
        pg_catalog.replace(source, 'dayu_platform.provider_operation_identity_preimage_v1(',
                                   'dayu_platform._c1_provider_operation_identity_preimage_v1(')
    );
END;
$replace$;
