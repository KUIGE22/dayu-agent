-- 仅安装于隔离 P09 结算配置。原经济计划、台账、O44 和旧终态回放继续使用原入口。
DO $install_guard$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)
       OR current_user<>session_user OR current_setting('session_replication_role')<>'origin'
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='P09_O15_INSTALL_DENIED';
    END IF;
END;
$install_guard$;

CREATE ROLE dayu_p09_o15_event_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA dayu_p09_settlement;
REVOKE ALL ON SCHEMA dayu_p09_settlement FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_p09_settlement TO dayu_p09_o15_event_owner,dayu_platform_function_owner;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_p09_o15_event_owner;

CREATE TABLE dayu_p09_settlement.terminal_clock_attestations_v2 (
    tenant_id uuid NOT NULL,
    obligation_id uuid NOT NULL,
    event_ordinal bigint NOT NULL,
    event_sha256 character(64) NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    knowledge_commit_ordinal bigint NOT NULL,
    knowledge_manifest_root_sha256 character(64) NOT NULL,
    knowledge_commit_sha256 character(64) NOT NULL,
    observed_at timestamptz NOT NULL CHECK (pg_catalog.isfinite(observed_at)),
    PRIMARY KEY (tenant_id,obligation_id,event_ordinal),
    CONSTRAINT p09_terminal_event_exact FOREIGN KEY (tenant_id,obligation_id,event_ordinal,event_sha256)
        REFERENCES dayu_platform.shadow_settlement_obligation_events(tenant_id,obligation_id,event_ordinal,event_sha256),
    CONSTRAINT p09_terminal_knowledge_exact FOREIGN KEY
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,obligation_id,event_ordinal,
         event_sha256,knowledge_commit_ordinal,knowledge_manifest_root_sha256,knowledge_commit_sha256)
        REFERENCES dayu_platform.settlement_knowledge_commits
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,obligation_id,obligation_event_ordinal,
         obligation_event_sha256,knowledge_commit_ordinal,knowledge_manifest_root_sha256,knowledge_commit_sha256)
);
ALTER TABLE dayu_p09_settlement.terminal_clock_attestations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_p09_settlement.terminal_clock_attestations_v2 FORCE ROW LEVEL SECURITY;
REVOKE ALL ON dayu_p09_settlement.terminal_clock_attestations_v2
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner,
    dayu_p09_o15_event_owner;
GRANT INSERT ON dayu_p09_settlement.terminal_clock_attestations_v2 TO dayu_p09_o15_event_owner;
GRANT SELECT ON dayu_p09_settlement.terminal_clock_attestations_v2 TO dayu_platform_function_owner;
CREATE POLICY p09_terminal_clock_attestation_insert ON dayu_p09_settlement.terminal_clock_attestations_v2
    FOR INSERT TO dayu_p09_o15_event_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_terminal_clock_attestation_select ON dayu_p09_settlement.terminal_clock_attestations_v2
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));

-- 专用角色只追加结算事件与见证，并完成原 Q21/Q79 CAS；没有台账、投影或经济头写权限。
GRANT SELECT ON dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,
    dayu_platform.settlement_knowledge_heads,dayu_platform.settlement_knowledge_commits,
    dayu_platform.execution_effect_bundles TO dayu_p09_o15_event_owner;
GRANT INSERT ON dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits
    TO dayu_p09_o15_event_owner;
GRANT UPDATE (economic_state,row_version,closed_at,continuation_sha256,last_decision_batch_id,
    last_decision_batch_version,last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,
    last_candidate_id,last_security_id,last_execution_window_id,last_effect_kind,last_effect_ordinal,
    last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
    ON dayu_platform.shadow_settlement_obligations TO dayu_p09_o15_event_owner;
GRANT UPDATE (head_knowledge_commit_ordinal,head_knowledge_manifest_root_sha256,head_knowledge_commit_sha256,
    row_version,updated_at) ON dayu_platform.settlement_knowledge_heads TO dayu_p09_o15_event_owner;
-- PostgreSQL 的 SELECT FOR UPDATE 需要一列 UPDATE 权限。存量 Q75 的 UPDATE CHECK 始终失败。
GRANT UPDATE (event_ordinal) ON dayu_platform.shadow_settlement_obligation_events TO dayu_p09_o15_event_owner;
CREATE POLICY p09_terminal_q75_update_lock ON dayu_platform.shadow_settlement_obligation_events
    FOR UPDATE TO dayu_p09_o15_event_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
    WITH CHECK (false);
CREATE POLICY p09_terminal_q75_insert ON dayu_platform.shadow_settlement_obligation_events
    FOR INSERT TO dayu_p09_o15_event_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_terminal_q78_insert ON dayu_platform.settlement_knowledge_commits
    FOR INSERT TO dayu_p09_o15_event_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
DO $event_acl$
DECLARE relation_name text;
BEGIN
    FOREACH relation_name IN ARRAY ARRAY['shadow_settlement_obligations','shadow_settlement_obligation_events',
        'settlement_knowledge_heads','settlement_knowledge_commits','execution_effect_bundles'] LOOP
        EXECUTE pg_catalog.format(
            'CREATE POLICY p09_terminal_event_owner_select ON dayu_platform.%I FOR SELECT TO dayu_p09_o15_event_owner
             USING (tenant_id::text=pg_catalog.current_setting(''app.tenant_id'',true))',relation_name);
    END LOOP;
    FOREACH relation_name IN ARRAY ARRAY['shadow_settlement_obligations','settlement_knowledge_heads'] LOOP
        EXECUTE pg_catalog.format(
            'CREATE POLICY p09_terminal_event_owner_update ON dayu_platform.%I FOR UPDATE TO dayu_p09_o15_event_owner
             USING (tenant_id::text=pg_catalog.current_setting(''app.tenant_id'',true))
             WITH CHECK (tenant_id::text=pg_catalog.current_setting(''app.tenant_id'',true))',relation_name);
    END LOOP;
END;
$event_acl$;

-- 专用角色经私有转发器调用原编解码器；已有函数的定义和 ACL 继续符合 BUY 生产者清单。
DO $codec_acl$
DECLARE
    codec record;
    origin pg_catalog.pg_proc%ROWTYPE;
    arguments text;
    inputs text;
BEGIN
    FOR codec IN SELECT * FROM (VALUES
        ('_economic_q021_full_json_v1_internal','dayu_platform.shadow_settlement_obligations'),
        ('_economic_q075_full_json_v1_internal','dayu_platform.shadow_settlement_obligation_events'),
        ('_economic_q078_full_json_v1_internal','dayu_platform.settlement_knowledge_commits'),
        ('_normal_settlement_plan_q021_v1_internal','dayu_platform.shadow_settlement_obligations,dayu_platform.execution_effect_bundles,pg_catalog.timestamptz'),
        ('_normal_settlement_q021_hash_v1_internal','dayu_platform.shadow_settlement_obligations'),
        ('knowledge_bpchar_json_v1','pg_catalog.bpchar'),
        ('knowledge_bytea_json_v1','pg_catalog.bytea'),
        ('knowledge_int8_json_v1','pg_catalog.int8'),
        ('knowledge_text_json_v1','pg_catalog.text'),
        ('knowledge_q075_content_json_v1','dayu_platform.shadow_settlement_obligation_events'),
        ('knowledge_settlement_content_preimage_v1','dayu_platform.shadow_settlement_obligation_events')
    ) AS x(original_name,signature)
    LOOP
        SELECT p.* INTO STRICT origin FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure('dayu_platform.'||codec.original_name||'('||codec.signature||')');
        IF origin.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
           OR origin.provolatile<>'i' OR NOT origin.prosecdef OR origin.proretset THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_O15_NATIVE_SOURCE_UNAVAILABLE',DETAIL=codec.original_name;
        END IF;

        SELECT pg_catalog.string_agg('$'||n,',' ORDER BY n) INTO inputs
        FROM pg_catalog.generate_series(1,origin.pronargs) n;
        arguments:=pg_catalog.format('dayu_p09_settlement.%I(%s)',codec.original_name,codec.signature);
        EXECUTE pg_catalog.format(
            'CREATE FUNCTION %s RETURNS %s LANGUAGE sql IMMUTABLE SECURITY DEFINER
             SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone=''UTC''
             AS %L',arguments,pg_catalog.pg_get_function_result(origin.oid),
             pg_catalog.format('SELECT dayu_platform.%I(%s)',codec.original_name,inputs));
        EXECUTE pg_catalog.format('ALTER FUNCTION %s OWNER TO dayu_platform_function_owner',arguments);
        EXECUTE pg_catalog.format(
            'REVOKE ALL ON FUNCTION %s FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor',arguments);
        EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION %s TO dayu_p09_o15_event_owner',arguments);
    END LOOP;
END;
$codec_acl$;

CREATE FUNCTION dayu_platform._read_o15_p09_terminal_clock_v2(
    p_event dayu_platform.shadow_settlement_obligation_events,
    p_commit dayu_platform.settlement_knowledge_commits
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $proof$
DECLARE
    a dayu_p09_settlement.terminal_clock_attestations_v2%ROWTYPE;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    previous dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    k dayu_platform.settlement_knowledge_commits%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    scope dayu_platform.settlement_knowledge_heads;
BEGIN
    IF p_event.event_kind IS DISTINCT FROM 'SETTLED' OR p_event.tenant_id IS NULL
       OR p_event.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true) THEN
        RETURN false;
    END IF;
    SELECT x.* INTO STRICT a FROM dayu_p09_settlement.terminal_clock_attestations_v2 x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(p_event.tenant_id,p_event.obligation_id,p_event.event_ordinal);
    SELECT x.* INTO STRICT e FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(a.tenant_id,a.obligation_id,a.event_ordinal);
    SELECT x.* INTO STRICT k FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal)
        =(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.knowledge_commit_ordinal);
    SELECT x.* INTO STRICT prior FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal,
           x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256)
        =(k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.prior_knowledge_commit_ordinal,
          k.prior_knowledge_manifest_root_sha256,k.prior_knowledge_commit_sha256);
    SELECT x.* INTO STRICT previous FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal,x.event_sha256)
        =(e.tenant_id,e.obligation_id,e.prior_event_ordinal,e.prior_event_sha256);
    scope.tenant_id:=k.tenant_id;
    scope.experiment_id:=k.experiment_id;
    scope.experiment_version:=k.experiment_version;
    scope.experiment_config_sha256:=k.experiment_config_sha256;

    RETURN (e IS NOT DISTINCT FROM p_event AND k IS NOT DISTINCT FROM p_commit
        AND (e.event_kind,e.prior_economic_state,e.new_economic_state,e.prior_enqueue_state,e.new_enqueue_state)
            =('SETTLED','DUE','SETTLED','CONFIRMED','CONFIRMED')
        AND (e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.event_sha256,e.knowledge_commit_ordinal,
             e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,e.created_at,e.business_effective_at)
            =(a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.event_sha256,a.knowledge_commit_ordinal,
              a.knowledge_manifest_root_sha256,a.knowledge_commit_sha256,a.observed_at,a.observed_at)
        AND (k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256,k.knowledge_manifest_root_sha256,
             k.knowledge_commit_sha256,k.created_at)
            =(a.obligation_id,a.event_ordinal,a.event_sha256,a.knowledge_manifest_root_sha256,a.knowledge_commit_sha256,a.observed_at)
        AND prior.knowledge_commit_ordinal=k.knowledge_commit_ordinal-1
        AND (previous.event_kind,previous.event_ordinal,previous.new_row_version,previous.new_continuation_sha256,
             previous.new_enqueue_state,previous.new_economic_state)
            =('DUE',e.event_ordinal-1,e.prior_row_version,e.prior_continuation_sha256,e.prior_enqueue_state,e.prior_economic_state)
        AND e.new_row_version::numeric=previous.new_row_version::numeric+1
        AND isfinite(previous.created_at) AND isfinite(prior.created_at) AND isfinite(a.observed_at)
        AND a.observed_at>=greatest(previous.created_at,prior.created_at,e.original_available_at)
        AND a.observed_at<e.deadline_at
        AND previous.event_sha256::text=encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(previous)),'hex')
        AND e.event_sha256::text=encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)),'hex')
        AND k.knowledge_manifest_root_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_manifest_preimage_v1(scope,prior,e)),'hex')
        AND k.knowledge_commit_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_commit_preimage_v1(scope,prior,e)),'hex')) IS TRUE;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RETURN false;
END;
$proof$;
ALTER FUNCTION dayu_platform._read_o15_p09_terminal_clock_v2(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o15_p09_terminal_clock_v2(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._o15_terminal_clock_compatible_v2(
    p_event dayu_platform.shadow_settlement_obligation_events,p_original_available_at timestamptz
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE k dayu_platform.settlement_knowledge_commits%ROWTYPE;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM dayu_p09_settlement.terminal_clock_attestations_v2 a
        WHERE (a.tenant_id,a.obligation_id,a.event_ordinal)=(p_event.tenant_id,p_event.obligation_id,p_event.event_ordinal)
    ) THEN
        RETURN p_event.business_effective_at IS NOT DISTINCT FROM p_original_available_at;
    END IF;
    SELECT x.* INTO STRICT k FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal)
        =(p_event.tenant_id,p_event.experiment_id,p_event.experiment_version,p_event.experiment_config_sha256,p_event.knowledge_commit_ordinal);
    RETURN dayu_platform._read_o15_p09_terminal_clock_v2(p_event,k);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RETURN false;
END;
$body$;
ALTER FUNCTION dayu_platform._o15_terminal_clock_compatible_v2(dayu_platform.shadow_settlement_obligation_events,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o15_terminal_clock_compatible_v2(dayu_platform.shadow_settlement_obligation_events,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $derive$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    actual pg_catalog.pg_proc%ROWTYPE;
    patch record;
    step record;
    body text;
    definition text;
    derived regprocedure;
    codec_name text;
    invalid constant text:='P09_O15_NATIVE_SOURCE_UNAVAILABLE';
BEGIN
    -- 调用顺序、锁和经济 CAS 来自固定原体；每个有意变更的片段也固定输出摘要。
    FOR patch IN SELECT * FROM (VALUES
        (
          'dayu_platform._normal_settlement_append_event_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_heads,dayu_platform.execution_effect_bundles,text,timestamptz)',
          '_append_o15_p09_event_v2', 'dayu_p09_o15_event_owner',
          'af7a62c5b9ce00963055ad426e48be3ab696acd762c412fee5ce400f22bda0ac',
          '23c859b7288bb959e2baaf7a7ba97a03319765725ea408b862e3c529dfe556c7'
        ),(
          'dayu_platform._normal_settlement_economic_v1_internal(uuid,uuid)',
          '_normal_settlement_economic_p09_v2_internal', 'dayu_platform_function_owner',
          '75588cb499ba59e468e39df690d1fb583e0b27e219a7aa36bbdb8531cf550d71',
          '62a0cf527129ce4bed6bc1349bd75b5afbabf841ca8ababf16a0232f0f87d237'
        ),(
          'dayu_platform._normal_settlement_population_v1_internal(uuid,uuid,bigint)',
          NULL, NULL,
          'b2263268f7b31eb60daf820e5a3b31e80c7edd90d02970563b312dc074e5d103',
          'ea873c8ff6455899e3506106d925b3c272fa80e6e9e6958458666b4df207ca4d'
        ),(
          'dayu_platform.commit_settlement_continuation_v1(uuid,uuid,uuid,bigint,text,uuid,character)',
          NULL, NULL,
          '8576e2f8ce8b3072b86e33006ea3c164abd0efd2491f67af245dbb3461417141',
          '5c37f364fcf6f1cf4c5d0170146fc9ff7e2c60545f45fb94ec6f7a5a830d60af'
        ),(
          'dayu_platform._normal_settlement_effect_v1_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamptz,integer,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],dayu_platform.shadow_projection_receipts,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,bytea)',
          NULL, NULL,
          'db81d87578cc1ec089c072cb11525badd6f134c8a942ec9f31eff94a233db1a3',
          NULL
        ),(
          'dayu_platform._post_ledger_transaction_v1_internal(dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])',
          NULL, NULL,
          'd5a02b72279c4a8fc13bf2cb89b2d9f8143d14246f118253b55d285920e635ee',
          NULL
        )
    ) AS p(signature,new_name,new_owner,before_sha,after_sha)
    LOOP
        SELECT p.* INTO original FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(patch.signature);
        IF NOT FOUND OR original.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
           OR NOT original.prosecdef OR original.provolatile<>'v' OR original.proparallel<>'u'
           OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')<>patch.before_sha
           OR EXISTS (
                SELECT FROM pg_catalog.aclexplode(COALESCE(original.proacl,pg_catalog.acldefault('f',original.proowner))) a
                WHERE a.grantee<>original.proowner
                  AND NOT (original.proname='commit_settlement_continuation_v1'
                      AND a.grantee='dayu_platform_app'::pg_catalog.regrole AND NOT a.is_grantable)
           ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature;
        END IF;
        IF patch.after_sha IS NULL THEN CONTINUE; END IF;

        body:=original.prosrc;
        FOR step IN SELECT s.old_source,s.new_source FROM (VALUES
            (
              '_normal_settlement_append_event_v2_internal',1,
              $old$ev.business_effective_at:=ob.original_available_at;$old$,
              $new$ev.business_effective_at:=CASE WHEN p_event_kind='SETTLED' THEN t ELSE ob.original_available_at END;$new$
            ),(
              '_normal_settlement_append_event_v2_internal',2,
              $old$ev.tenant_id:=NULL;$old$,
              $new$IF (pg_catalog.isfinite(t) AND pg_catalog.isfinite(prior_k.created_at) AND pg_catalog.isfinite(prev.created_at)
      AND t>=prior_k.created_at AND t>=prev.created_at) IS NOT TRUE THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='P09_O15_EVENT_CLOCK_REGRESSION';
 END IF;
ev.tenant_id:=NULL;$new$
            ),(
              '_normal_settlement_append_event_v2_internal',3,
              $old$ obligation_after:=ret_ob;event_after:=ret_event;commit_after:=ret_k;head_after:=ret_head;RETURN NEXT;$old$,
              $new$ IF p_event_kind='SETTLED' THEN
  INSERT INTO dayu_p09_settlement.terminal_clock_attestations_v2
   (tenant_id,obligation_id,event_ordinal,event_sha256,experiment_id,experiment_version,experiment_config_sha256,
    knowledge_commit_ordinal,knowledge_manifest_root_sha256,knowledge_commit_sha256,observed_at)
  VALUES (ret_event.tenant_id,ret_event.obligation_id,ret_event.event_ordinal,ret_event.event_sha256,ret_k.experiment_id,
          ret_k.experiment_version,ret_k.experiment_config_sha256,ret_k.knowledge_commit_ordinal,
          ret_k.knowledge_manifest_root_sha256,ret_k.knowledge_commit_sha256,t);
 END IF;
 obligation_after:=ret_ob;event_after:=ret_event;commit_after:=ret_k;head_after:=ret_head;RETURN NEXT;$new$
            ),(
              '_normal_settlement_economic_v1_internal',1,
              $old$dayu_platform._normal_settlement_append_event_v2_internal($old$,
              $new$dayu_platform._append_o15_p09_event_v2($new$
            ),(
              '_normal_settlement_population_v1_internal',1,
              $old$ev.business_effective_at IS DISTINCT FROM ob.original_available_at$old$,
              $new$NOT dayu_platform._o15_terminal_clock_compatible_v2(ev,ob.original_available_at)$new$
            ),(
              'commit_settlement_continuation_v1',1,
              $old$    SELECT * INTO STRICT result FROM dayu_platform._normal_settlement_economic_v1_internal(p_tenant,p_obligation);$old$,
              $new$    IF ob.economic_state='SETTLED' THEN
        SELECT * INTO STRICT result FROM dayu_platform._normal_settlement_economic_v1_internal(p_tenant,p_obligation);
    ELSE
        SELECT * INTO STRICT result FROM dayu_platform._normal_settlement_economic_p09_v2_internal(p_tenant,p_obligation);
    END IF;$new$
            )
        ) AS s(function_name,ordinal,old_source,new_source)
        WHERE s.function_name=original.proname ORDER BY s.ordinal
        LOOP
            body:=pg_catalog.replace(body,step.old_source,step.new_source);
        END LOOP;

        IF original.proname='_normal_settlement_append_event_v2_internal' THEN
            FOREACH codec_name IN ARRAY ARRAY['_economic_q021_full_json_v1_internal',
                '_economic_q075_full_json_v1_internal','_economic_q078_full_json_v1_internal',
                '_normal_settlement_plan_q021_v1_internal','_normal_settlement_q021_hash_v1_internal',
                'knowledge_bpchar_json_v1','knowledge_bytea_json_v1','knowledge_int8_json_v1','knowledge_text_json_v1',
                'knowledge_q075_content_json_v1','knowledge_settlement_content_preimage_v1']
            LOOP
                body:=pg_catalog.replace(body,'dayu_platform.'||codec_name||'(','dayu_p09_settlement.'||codec_name||'(');
            END LOOP;
        END IF;

        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')<>patch.after_sha THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature||' derived body';
        END IF;
        definition:=pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),original.prosrc,body);
        IF patch.new_name IS NULL THEN
            EXECUTE definition;
            SELECT p.* INTO STRICT actual FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
            IF (pg_catalog.to_jsonb(actual)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc')
               OR actual.prosrc IS DISTINCT FROM body THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature||' installed catalog';
            END IF;
        ELSE
            derived:=pg_catalog.to_regprocedure(pg_catalog.replace(patch.signature,original.proname,patch.new_name));
            IF derived IS NOT NULL THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature||' preexisting derivative';
            END IF;
            definition:=pg_catalog.replace(definition,'FUNCTION dayu_platform.'||original.proname||'(',
                'FUNCTION dayu_platform.'||patch.new_name||'(');
            EXECUTE definition;
            derived:=pg_catalog.to_regprocedure(pg_catalog.replace(patch.signature,original.proname,patch.new_name));
            EXECUTE pg_catalog.format('ALTER FUNCTION %s OWNER TO %I',derived,patch.new_owner);
            EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION %s FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor',derived);
            IF patch.new_owner='dayu_p09_o15_event_owner' THEN
                EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION %s TO dayu_platform_function_owner',derived);
            END IF;
            SELECT p.* INTO STRICT actual FROM pg_catalog.pg_proc p WHERE p.oid=derived;
            IF (pg_catalog.to_jsonb(actual)-ARRAY['oid','proname','proowner','proacl','prosrc','proconfig']) IS DISTINCT FROM
               (pg_catalog.to_jsonb(original)-ARRAY['oid','proname','proowner','proacl','prosrc','proconfig'])
               OR actual.proconfig IS DISTINCT FROM original.proconfig
               OR actual.prosrc IS DISTINCT FROM body
               OR actual.proowner<>pg_catalog.to_regrole(patch.new_owner)
               OR EXISTS (
                    SELECT FROM pg_catalog.aclexplode(COALESCE(actual.proacl,pg_catalog.acldefault('f',actual.proowner))) a
                    WHERE a.grantee<>actual.proowner
                      AND NOT (patch.new_owner='dayu_p09_o15_event_owner'
                          AND a.grantee='dayu_platform_function_owner'::pg_catalog.regrole AND NOT a.is_grantable)
               ) THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature||' derived catalog';
            END IF;
        END IF;
    END LOOP;
END;
$derive$;
