-- Exact genesis preimage functions from the frozen knowledge-functions.sql archive.
CREATE FUNCTION dayu_platform.knowledge_incident_genesis_root_preimage_v1(p_head dayu_platform.human_decision_safety_incident_heads)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_genesis_root_preimage_v1$BEGIN
    -- 参数：固定head的完整S，不读其mutable值；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN pg_catalog.convert_to('DAYU_SAFETY_INCIDENT_GENESIS_ROOT_V1', 'UTF8') || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to('[' ||
        '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.tenant_id::text) || '}' || ',' ||
        '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.experiment_id::text) || '}' || ',' ||
        '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_head.experiment_version) || '}' || ',' ||
        '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_head.experiment_config_sha256) || '}' || ',' ||
        '{"name":"genesis_kind","sql_type":"text","value":' || dayu_platform.knowledge_text_json_v1('INCIDENT_GENESIS') || '}' || ']', 'UTF8');
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_genesis_root_preimage_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_genesis_root_preimage_v1(dayu_platform.human_decision_safety_incident_heads) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_genesis_root_preimage_v1(dayu_platform.human_decision_safety_incident_heads) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_genesis_root_preimage_v1(dayu_platform.human_decision_safety_incident_heads) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_genesis_root_preimage_v1(dayu_platform.human_decision_safety_incident_heads) FROM dayu_platform_audit;

CREATE FUNCTION dayu_platform.knowledge_incident_genesis_commit_preimage_v1(p_head dayu_platform.human_decision_safety_incident_heads)
RETURNS bytea
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $kh_knowledge_incident_genesis_commit_preimage_v1$BEGIN
    -- 参数：固定S和genesis NULL suffix；固定原生类型，不接收selector。
    -- 返回：已采用合同的精确完整字节/记录。
    -- 异常：数据编码错误固定22003；函数外native约束优先保持；无空stub或外部callback。
    RETURN pg_catalog.convert_to('DAYU_SAFETY_INCIDENT_GENESIS_COMMIT_V1', 'UTF8') || pg_catalog.decode('00', 'hex') || pg_catalog.convert_to('[' ||
        '{"name":"tenant_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.tenant_id::text) || '}' || ',' ||
        '{"name":"experiment_id","sql_type":"uuid","value":' || dayu_platform.knowledge_text_json_v1(p_head.experiment_id::text) || '}' || ',' ||
        '{"name":"experiment_version","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(p_head.experiment_version) || '}' || ',' ||
        '{"name":"experiment_config_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(p_head.experiment_config_sha256) || '}' || ',' ||
        '{"name":"incident_commit_ordinal","sql_type":"bigint","value":' || dayu_platform.knowledge_int8_json_v1(0::bigint) || '}' || ',' ||
        '{"name":"prior_incident_commit_ordinal","sql_type":"bigint","value":' || 'null' || '}' || ',' ||
        '{"name":"prior_incident_manifest_root_sha256","sql_type":"char(64)","value":' || 'null' || '}' || ',' ||
        '{"name":"prior_incident_commit_sha256","sql_type":"char(64)","value":' || 'null' || '}' || ',' ||
        '{"name":"incident_manifest_root_sha256","sql_type":"char(64)","value":' || dayu_platform.knowledge_bpchar_json_v1(pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(p_head)), 'hex')::bpchar) || '}' || ',' ||
        '{"name":"incident_id","sql_type":"uuid","value":' || 'null' || '}' || ',' ||
        '{"name":"incident_version","sql_type":"bigint","value":' || 'null' || '}' || ',' ||
        '{"name":"incident_sha256","sql_type":"char(64)","value":' || 'null' || '}' || ']', 'UTF8');
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE = '22003', MESSAGE = 'KNOWLEDGE_HASH_PRIMITIVE_INVALID';
END;$kh_knowledge_incident_genesis_commit_preimage_v1$;

ALTER FUNCTION dayu_platform.knowledge_incident_genesis_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads) OWNER TO dayu_platform_function_owner;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_genesis_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads) FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_genesis_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads) FROM dayu_platform_app;

REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.knowledge_incident_genesis_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads) FROM dayu_platform_audit;

REVOKE ALL ON FUNCTION
    dayu_platform.knowledge_incident_genesis_root_preimage_v1(dayu_platform.human_decision_safety_incident_heads),
    dayu_platform.knowledge_incident_genesis_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads)
    FROM dayu_platform_system_executor;

-- The O42 writer must lock Q82 after Q79, even when this read reports zero events.
-- This verifier is also safe for independent snapshot readback and has no bootstrap path.
CREATE FUNCTION dayu_platform._read_brief_incident_genesis_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha char(64)
) RETURNS dayu_platform.human_decision_safety_incident_commits
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    head dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    genesis dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    root character(64);
    commitment character(64);
    invalid constant text:='OUTCOME_BRIEF_INCIDENT_GENESIS_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_INCIDENT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT h.* INTO STRICT head FROM dayu_platform.human_decision_safety_incident_heads h
    JOIN dayu_platform.quant_experiments e USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha);
    IF head.head_incident_commit_ordinal IS DISTINCT FROM 0 OR head.row_version IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_BRIEF_INCIDENT_HISTORY_UNSUPPORTED';
    END IF;
    -- Strict cardinality covers the entire experiment, not just rows at ordinal zero.
    SELECT c.* INTO STRICT genesis FROM dayu_platform.human_decision_safety_incident_commits c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha);
    root:=encode(sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(head)),'hex');
    commitment:=encode(sha256(dayu_platform.knowledge_incident_genesis_commit_preimage_v1(head)),'hex');
    IF (genesis.incident_commit_ordinal=0
        AND (genesis.incident_manifest_root_sha256,genesis.incident_commit_sha256)=(root,commitment)
        AND (head.head_incident_manifest_root_sha256,head.head_incident_commit_sha256)=(root,commitment)
        AND num_nonnulls(genesis.prior_incident_commit_ordinal,genesis.prior_incident_manifest_root_sha256,
            genesis.prior_incident_commit_sha256,genesis.incident_id,genesis.incident_version,genesis.incident_sha256)=0
        AND isfinite(head.updated_at) AND isfinite(genesis.created_at) AND head.updated_at>=genesis.created_at
        AND NOT EXISTS (
            SELECT 1 FROM dayu_platform.human_decision_safety_incident_receipts r
            WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
                =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN genesis;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_incident_genesis_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_incident_genesis_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.human_decision_safety_incident_heads,dayu_platform.human_decision_safety_incident_commits
    TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    ON dayu_platform.human_decision_safety_incident_receipts,dayu_platform.quant_experiments
    TO dayu_platform_function_owner;
