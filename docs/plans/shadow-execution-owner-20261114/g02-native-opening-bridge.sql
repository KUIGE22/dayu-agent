-- 为原开仓计划提供经独立批准的两份 INLINE G02 字节。
CREATE FUNCTION dayu_platform._read_authorized_g02_opening_v1(p_portfolio dayu_platform.shadow_portfolios)
RETURNS TABLE (funding_bytes bytea,opening_bytes bytea)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    funding record;
    opening record;
    opening_scope json;
    scope_sha character(64);
    refs json[];
    invalid constant text:='G02_AUTHORIZED_OPENING_INVALID';
BEGIN
    SELECT * INTO STRICT funding FROM dayu_platform._read_authorized_g02_funding_v1(
        p_portfolio.tenant_id,p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256);
    opening_scope:=json_build_object('tenant_id',p_portfolio.tenant_id,'experiment_id',p_portfolio.experiment_id,
        'experiment_version',p_portfolio.experiment_version,'experiment_config_sha256',p_portfolio.experiment_config_sha256,
        'arm_id',p_portfolio.arm_id,'arm_code',p_portfolio.arm_code,'portfolio_id',p_portfolio.portfolio_id,
        'portfolio_version',p_portfolio.portfolio_version);
    scope_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_OPENING_SCOPE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(opening_scope,1));
    SELECT * INTO STRICT opening FROM dayu_platform._read_o16_opening_artifact_v1(
        p_portfolio.tenant_id,p_portfolio.opening_artifact_id,p_portfolio.opening_artifact_version,
        p_portfolio.opening_artifact_content_sha256,'investment.shadow-opening-manifest',scope_sha,p_portfolio.created_at);
    refs:=dayu_platform.sources_pg_retained_shadow_opening_manifest_v1(opening.document,opening.identity,opening.receipt);
    IF (opening.document->'scope')::jsonb IS DISTINCT FROM opening_scope::jsonb
       OR (opening.document->'funding')::jsonb IS DISTINCT FROM funding.identity::jsonb
       OR to_jsonb(refs) IS DISTINCT FROM to_jsonb(ARRAY[dayu_platform.binding_pg_retained_source_v1(funding.identity,'FUNDING',0)])
       OR (opening.receipt->'source_refs')::jsonb IS DISTINCT FROM to_jsonb(refs)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(opening.identity,opening.document,'INLINE',NULL,refs)
            IS DISTINCT FROM p_portfolio.opening_artifact_content_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    funding_bytes:=funding.raw_bytes;
    opening_bytes:=opening.raw_bytes;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_authorized_g02_opening_v1(dayu_platform.shadow_portfolios)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_authorized_g02_opening_v1(dayu_platform.shadow_portfolios)
FROM PUBLIC,dayu_platform_app,dayu_platform_system_executor,dayu_platform_audit;

-- 固定的原目录后继。原经济写者、开仓项校验和原公开入口 ACL 保留。
DO $install$
DECLARE
    item record;
    change jsonb;
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    successor text;
    definition text;
    anchor text;
    invalid constant text:='G02_OPENING_BRIDGE_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role')<>'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    FOR item IN SELECT * FROM (VALUES
        ('dayu_platform._ledger_opening_plan_v2(uuid,uuid,bigint)','58b2a131d88e29d7a767463edf2b2f9464894b222ca75c992af4f856c93d1e63','97b54e42f14187be1b76852f2e1df8f0cdcdc10c8da74a260253e5f910b4a9b9',
         jsonb_build_array(jsonb_build_array($before$  v_arms:=pg_catalog.array_append(v_arms,p15.arm_code);v_plans:=ARRAY[]::json[];
DECLARE$before$,$after$  v_arms:=pg_catalog.array_append(v_arms,p15.arm_code);v_plans:=ARRAY[]::json[];
  IF EXISTS (SELECT 1 FROM dayu_g02_funding.approvals_v1 a
      WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
          =(p15.tenant_id,p15.experiment_id,p15.experiment_version,p15.experiment_config_sha256)) THEN
   SELECT s.funding_bytes,s.opening_bytes INTO STRICT v_funding_raw,v_opening_raw
   FROM dayu_platform._read_authorized_g02_opening_v1(p15) s;
  ELSE
DECLARE$after$),jsonb_build_array($before$  v_opening_raw:=v_result.raw_bytes;
END;

  -- reader$before$,$after$  v_opening_raw:=v_result.raw_bytes;
END;
  END IF;

  -- reader$after$))),
        ('dayu_platform.quote_pg_retained_canonical_string_v1(text)','6bc7fa610565948c489f0c37139fef2151396cfb7e91e80cac39323ccfc0d86b','6cd84d32f63f15f9f1961e415b74990a35c27b31fd3a6a1f44cd4d36be06b4f3',
         jsonb_build_array(jsonb_build_array($before$  v_length := pg_catalog.char_length(p_value);$before$,$after$  -- 可打印且无需转义的 ASCII 字节与逐字符编码相同。
  IF p_value COLLATE "C" !~ '[^ -~]'
     AND pg_catalog.strpos(p_value,'"')=0 AND pg_catalog.strpos(p_value,v_escape)=0 THEN
    IF pg_catalog.octet_length(p_value)>402653182 THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'PG_RETAINED_RESOURCE_LIMIT_EXCEEDED';
    END IF;
    RETURN '"' || p_value || '"';
  END IF;
  v_length := pg_catalog.char_length(p_value);$after$))),
        ('dayu_shadow_execution._sell_t0_legacy_routines_v1()','dc904b128bb649e3040fd533cb91249bb6d3bc3f66bcd02cd5b95d899e734dc0','36de239cd32930b335406d80c32951e2025b5b24661952ac2544289a3116fe39',
         jsonb_build_array(jsonb_build_array($before$    VALUES
$before$,$after$    VALUES
        ('dayu_platform._ledger_opening_plan_v2(uuid,uuid,bigint)','58b2a131d88e29d7a767463edf2b2f9464894b222ca75c992af4f856c93d1e63','97b54e42f14187be1b76852f2e1df8f0cdcdc10c8da74a260253e5f910b4a9b9'),
        ('dayu_platform.quote_pg_retained_canonical_string_v1(text)','6bc7fa610565948c489f0c37139fef2151396cfb7e91e80cac39323ccfc0d86b','6cd84d32f63f15f9f1961e415b74990a35c27b31fd3a6a1f44cd4d36be06b4f3'),
$after$))),
        ('dayu_shadow_execution._verify_sell_admission_deployment_v1()','985a0ccc2521dc86e2849c756972f63386875bf7b5320f1fe31661911eabe28e','6fb72f4de7c4c5c4cf6de175a0a50907d46f7cbaee792e83d985c4748f4d2204',
         jsonb_build_array(jsonb_build_array($before$'_read_staged_o27_execution_member_v1','_read_staged_o27_retained_v1','_assert_staged_o26_prefix_v1'))$before$,$after$'_read_staged_o27_execution_member_v1','_read_staged_o27_retained_v1','_assert_staged_o26_prefix_v1',
            '_read_authorized_g02_opening_v1','_read_authorized_g02_funding_v1'))
        OR (n.nspname='dayu_g02_funding' AND p.proname IN ('_approval_sha256_v1','_read_candidate_v1','approve_funding_v1'))$after$),jsonb_build_array($before$IS DISTINCT FROM 32 THEN$before$,$after$IS DISTINCT FROM 37 THEN$after$),jsonb_build_array($before$    WHERE n.nspname='dayu_shadow_execution' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
      AND c.relname IN ('sell_admission_replay_v1','sell_admission_job_receipts_v1','request_members_v1');$before$,$after$    WHERE c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
      AND ((n.nspname='dayu_shadow_execution' AND c.relname IN ('sell_admission_replay_v1','sell_admission_job_receipts_v1','request_members_v1'))
           OR (n.nspname='dayu_g02_funding' AND c.relname='approvals_v1'));$after$),jsonb_build_array($before$IF jsonb_array_length(relation_catalog) IS DISTINCT FROM 3$before$,$after$IF jsonb_array_length(relation_catalog) IS DISTINCT FROM 4$after$))),
        ('dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)',
         '3d5db4419c2df6f8841e6242849312a2744afd72ec5af99950332d515f190e9f',
         'e3d33e467295e847467d8e2e31ab5a50e4388383a9b9a96dce4da8be52c29c77',
         jsonb_build_array(
             jsonb_build_array('dc904b128bb649e3040fd533cb91249bb6d3bc3f66bcd02cd5b95d899e734dc0',
                 '36de239cd32930b335406d80c32951e2025b5b24661952ac2544289a3116fe39'),
             jsonb_build_array('985a0ccc2521dc86e2849c756972f63386875bf7b5320f1fe31661911eabe28e',
                 '6fb72f4de7c4c5c4cf6de175a0a50907d46f7cbaee792e83d985c4748f4d2204')))
    ) entries(signature,predecessor_sha256,successor_sha256,changes)
    LOOP
        SELECT p.* INTO STRICT original FROM pg_proc p WHERE p.oid=to_regprocedure(item.signature);
        IF original.proowner<>'dayu_platform_function_owner'::regrole
           OR encode(sha256(convert_to(original.prosrc,'UTF8')),'hex')<>item.predecessor_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
        IF item.signature IN ('dayu_platform._ledger_opening_plan_v2(uuid,uuid,bigint)',
                              'dayu_platform.quote_pg_retained_canonical_string_v1(text)') THEN
            INSERT INTO dayu_shadow_execution.sell_t0_legacy_source_v1(signature,source)
            VALUES (item.signature,original.prosrc);
        END IF;
        successor:=original.prosrc;
        FOR change IN SELECT value FROM jsonb_array_elements(item.changes) LOOP
            anchor:=change->>0;
            IF length(successor)-length(replace(successor,anchor,''))<>length(anchor) THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
            END IF;
            successor:=replace(successor,anchor,change->>1);
        END LOOP;
        definition:=pg_get_functiondef(original.oid);
        IF length(definition)-length(replace(definition,original.prosrc,''))<>length(original.prosrc)
           OR encode(sha256(convert_to(successor,'UTF8')),'hex')<>item.successor_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
        EXECUTE replace(definition,original.prosrc,successor);
        SELECT p.* INTO STRICT installed FROM pg_proc p WHERE p.oid=original.oid;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=item.signature;
        END IF;
    END LOOP;
END;
$install$;

-- Q48 的现有 RLS 和事务见证触发器继续约束私有 SELL CAS。
-- 准入已授予 state、row_version 与 checkpoint_sha256，成交补齐关闭时间和末次效果列。
GRANT UPDATE (closed_at,last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
    last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,last_execution_window_id,
    last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
-- 原准入已授权 LOT 的预留数量和投影列，成交另外扣减已结算数量。
GRANT UPDATE (settled_quantity) ON dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
