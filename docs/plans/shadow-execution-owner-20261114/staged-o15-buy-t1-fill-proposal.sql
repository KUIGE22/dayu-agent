-- 隔离候选：仅修正首笔 Q0 BUY 普通 Q48 缺少 proposal 来源的原结算计划。
-- 保留旧非空 Q48 路径、原 O15/账本写入器、函数身份和约束。
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    planner constant pg_catalog.regprocedure :=
        'dayu_platform._normal_settlement_effect_plan_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamptz,integer)'::pg_catalog.regprocedure;
    invalid constant text:='SHADOW_SETTLEMENT_FILL_PROPOSAL_INSTALL_CONFLICT';
    old_source constant text:=$old$ e.proposal_id:=p_cp.proposal_id;e.proposal_version:=p_cp.proposal_version;e.proposal_sha256:=p_cp.proposal_sha256;
 SELECT b.risk_verdict_id,b.verdict_sha256 INTO STRICT e.risk_verdict_id,e.verdict_sha256 FROM dayu_platform.execution_effect_bundles b WHERE b.tenant_id=p_ob.tenant_id AND b.execution_effect_bundle_id=p_ob.created_effect_bundle_id AND b.effect_bundle_version=p_ob.created_effect_bundle_version AND b.effect_bundle_sha256=p_ob.created_effect_bundle_sha256;$old$;
    new_source constant text:=$new$ -- 普通 Q48 的 proposal 五列保持 NULL。首笔 Q0 BUY 只从实际 Q21 创建效果和同一 Q46 取得父键。
 IF pg_catalog.num_nonnulls(p_cp.proposal_id,p_cp.proposal_version,p_cp.proposal_sha256,
                           p_cp.proposal_line_ordinal,p_cp.proposal_line_sha256)=0 THEN
   SELECT b.proposal_id,b.proposal_version,b.proposal_sha256,b.risk_verdict_id,b.verdict_sha256
   INTO e.proposal_id,e.proposal_version,e.proposal_sha256,e.risk_verdict_id,e.verdict_sha256
   FROM dayu_platform.execution_effect_bundles b
   JOIN dayu_platform.shadow_fills f
     ON (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
        = (b.tenant_id,b.execution_effect_bundle_id,b.effect_bundle_version,b.effect_bundle_sha256)
   WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
          b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.arm_id,b.arm_code,
          b.portfolio_id,b.portfolio_version,b.portfolio_sha256,b.unit_id,b.unit_version,b.unit_sha256,
          b.candidate_id,b.security_id,b.execution_window_id,b.effect_kind,b.effect_ordinal,
          b.execution_effect_bundle_id,b.effect_bundle_version,b.effect_bundle_sha256)
       = (p_ob.tenant_id,p_ob.experiment_id,p_ob.experiment_version,p_ob.experiment_config_sha256,
          p_ob.created_decision_batch_id,p_ob.created_decision_batch_version,p_ob.created_decision_batch_sha256,
          p_ob.arm_id,p_ob.arm_code,p_ob.portfolio_id,p_ob.portfolio_version,p_ob.portfolio_sha256,
          p_ob.created_unit_id,p_ob.created_unit_version,p_ob.created_unit_sha256,p_ob.created_candidate_id,
          p_ob.created_security_id,p_ob.created_execution_window_id,p_ob.created_effect_kind,
          p_ob.created_effect_ordinal,p_ob.created_effect_bundle_id,p_ob.created_effect_bundle_version,
          p_ob.created_effect_bundle_sha256)
     AND (b.arm_code,b.effect_kind,b.effect_ordinal,b.effect_bundle_version)=('Q0','FILL',0,1)
     AND (f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256,f.fill_side)
       = (p_ob.order_id,p_ob.order_version,p_ob.order_sha256,p_ob.fill_id,p_ob.fill_ordinal,p_ob.fill_sha256,'BUY')
     AND (p_cp.last_effect_kind,p_cp.last_effect_ordinal,p_cp.last_effect_bundle_id,
          p_cp.last_effect_bundle_version,p_cp.last_effect_bundle_sha256)
       = (b.effect_kind,b.effect_ordinal,b.execution_effect_bundle_id,b.effect_bundle_version,b.effect_bundle_sha256)
     AND b.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
         'DAYU_EFFECT_BUNDLE_SOURCE_V1',
         pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(b),'UTF8'));
   IF NOT FOUND THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SETTLEMENT_FILL_PROPOSAL_INVALID';
   END IF;
 ELSE
 e.proposal_id:=p_cp.proposal_id;e.proposal_version:=p_cp.proposal_version;e.proposal_sha256:=p_cp.proposal_sha256;
 SELECT b.risk_verdict_id,b.verdict_sha256 INTO STRICT e.risk_verdict_id,e.verdict_sha256 FROM dayu_platform.execution_effect_bundles b WHERE b.tenant_id=p_ob.tenant_id AND b.execution_effect_bundle_id=p_ob.created_effect_bundle_id AND b.effect_bundle_version=p_ob.created_effect_bundle_version AND b.effect_bundle_sha256=p_ob.created_effect_bundle_sha256;
 END IF;$new$;
    body text;
    definition text;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR pg_catalog.current_setting('session_replication_role',true) IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p WHERE p.oid=planner;
    IF original.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
       OR NOT original.prosecdef OR NOT original.proretset OR original.provolatile<>'v'
       OR original.proparallel<>'u' OR original.proisstrict
       OR original.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, dayu_platform','row_security=on','TimeZone=UTC']
       OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
               COALESCE(original.proacl,pg_catalog.acldefault('f',original.proowner))) a
           WHERE a.grantee<>original.proowner)
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
          <>'eddf6bb57cd8d187343da1c4b424979174257a0cb1ec2c022dfadcf4369b9425' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    body:=pg_catalog.replace(original.prosrc,old_source,new_source);
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')
       <>'6556b7b91b10a4a1c4404df48e92acf139a893d4c36c844661a9f84fa37dd6a5' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    definition:=pg_catalog.pg_get_functiondef(original.oid);
    EXECUTE pg_catalog.replace(definition,original.prosrc,body);
    SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
    IF installed.oid<>original.oid OR (pg_catalog.to_jsonb(installed)-'prosrc')
        IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') OR installed.prosrc<>body THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=(
            SELECT pg_catalog.string_agg(a.key,',' ORDER BY a.key)
            FROM pg_catalog.jsonb_each(pg_catalog.to_jsonb(original)) a
            JOIN pg_catalog.jsonb_each(pg_catalog.to_jsonb(installed)) b USING (key)
            WHERE a.value IS DISTINCT FROM b.value);
    END IF;
END;
$install$;
