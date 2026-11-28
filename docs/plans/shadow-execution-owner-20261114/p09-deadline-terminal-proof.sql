-- P09 对隔离 O15 DEADLINE 终态的留存只读证明。SYSTEM 准入仍由外层 O42 负责。
-- 原写入人和批准的部署来自不可变 release 和 Q02 字节，与当前观察登录无关。
CREATE FUNCTION dayu_platform._assert_p09_deadline_history_profile_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invalid constant text:='P09_DEADLINE_HISTORY_PROFILE_UNAVAILABLE';
BEGIN
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text)',
                '331da4411bbd842bb6caf1aa789ae943fbee3d868dcaaf12772334e15f1cbe07',true,'v'),
            ('dayu_platform._staged_deadline_identity_v1(regprocedure)',
                '68f659ed4621719ec171b1812be185e8f469d1451c69b4759f1980648eef390c',false,'s'),
            ('dayu_platform._staged_deadline_receipt_v1(uuid,bytea,boolean)',
                'c04d560574988c055fa26b1352fd01ba5eedd577df6caa6c735e33ad768f83fd',false,'v'),
            ('dayu_platform._write_staged_deadline_artifact_v1(uuid,bytea,timestamptz,boolean)',
                '8510a9cf4bfbe6bff4713d37f6c3931188820f0323d6b291b368cbdf339eccca',false,'v'),
            ('dayu_platform._seal_o02_deadline_trace_v1(uuid,bytea,timestamptz,uuid,character)',
                'd156c60a5abf46a515f2e010ac5c7eafe48123b5ea71cb282e8295638d58e3d7',false,'v'),
            ('dayu_platform._guard_staged_deadline_artifact_v1()',
                'c0d11d06663ac9f04a4747c5561e27b7d2555de71622429080ee0fde309758d2',false,'v'),
            ('dayu_platform._guard_staged_deadline_closure_v1()',
                '3592fc1a50e614c693f28f9b123a1bbeac7230df53c100c6d1057308f2181721',true,'v'),
            ('dayu_shadow_execution._require_settlement_deadline_release_v1(uuid)',
                '9948ca9832cade7ff3b2d7672ef763f1e0c8f199a7088a2affb01e5257e56ba5',false,'v'),
            ('dayu_shadow_execution._guard_settlement_deadline_release_v1()',
                'fca0e6800ddb92d20a1019abd919cd86070ca2b0c28676ca5056583ddd124efa',true,'v'),
            ('dayu_platform.guard_q002_storage_v1()',
                '0de017806a18307112e9b1a9a4d27a19561acf3ba252ba1114afd787ffb97c1f',true,'v'),
            ('dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.unit_arm_continuation_checkpoints)',
                'f723959a15ff1d4a60ff1d0dc5ec87406e7868e127128e15a20b80878e3a930e',false,'s'),
            ('dayu_platform._assert_staged_o28_deadline_predecessor_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events)',
                '5517031062ec188c835d5e7b21ec307c74eca49f84c662f8341e62b0d2bbf12d',false,'s'),
            ('dayu_platform._plan_o15_deadline_values_v1(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,timestamptz)',
                'da4cfb3f83b2cd1c7d4c0d0bf594fcfdc9c4034227c0a5ef458a32de418c21a2',false,'i'),
            ('dayu_platform._build_staged_o28_deadline_trace_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events,dayu_platform.quant_artifacts)',
                '3a77fbeb3e5d939087fb4068d5878c3ee1c20d45e83dc30c32efc90052b784b1',false,'s')
        ) AS source(signature,body_sha,definer,volatility)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(source.signature)
        WHERE p.oid IS NULL OR p.prokind<>'f' OR p.proowner<>'dayu_platform_function_owner'::regrole
           OR p.prosecdef IS DISTINCT FROM source.definer OR p.provolatile::text IS DISTINCT FROM source.volatility
           OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM source.body_sha
           OR p.proconfig IS DISTINCT FROM CASE
                WHEN source.signature='dayu_platform.guard_q002_storage_v1()'
                    THEN ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
                WHEN source.signature='dayu_platform._staged_deadline_identity_v1(regprocedure)'
                    THEN ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                ELSE ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC'] END
           OR EXISTS (
                SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                WHERE a.grantee<>p.proowner AND NOT (
                    source.signature='dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text)'
                    AND a.grantee='dayu_platform_system_executor'::regrole AND NOT a.is_grantable
                )
           )
    ) OR EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform.quant_artifacts','tr_q002_storage_v1',
                'dayu_platform.guard_q002_storage_v1()',27,false),
            ('dayu_platform.quant_artifacts','staged_deadline_artifact_before_v1',
                'dayu_platform._guard_staged_deadline_artifact_v1()',31,false),
            ('dayu_platform.quant_artifacts','staged_deadline_artifact_closure_v1',
                'dayu_platform._guard_staged_deadline_closure_v1()',21,true),
            ('dayu_platform.shadow_settlement_obligation_events','staged_deadline_event_closure_v1',
                'dayu_platform._guard_staged_deadline_closure_v1()',5,true),
            ('dayu_platform.unit_arm_continuation_checkpoints','staged_deadline_checkpoint_closure_v1',
                'dayu_platform._guard_staged_deadline_closure_v1()',17,true),
            ('dayu_shadow_execution.settlement_deadline_releases_v1','settlement_deadline_release_row_v1',
                'dayu_shadow_execution._guard_settlement_deadline_release_v1()',31,false),
            ('dayu_shadow_execution.settlement_deadline_releases_v1','settlement_deadline_release_truncate_v1',
                'dayu_shadow_execution._guard_settlement_deadline_release_v1()',34,false)
        ) AS guard(relation_name,trigger_name,signature,trigger_type,deferred)
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_trigger t WHERE t.tgrelid=to_regclass(guard.relation_name)
              AND t.tgname=guard.trigger_name AND t.tgfoid=to_regprocedure(guard.signature)
              AND NOT t.tgisinternal AND t.tgenabled='A' AND t.tgtype=guard.trigger_type
              AND t.tgdeferrable=guard.deferred AND t.tginitdeferred=guard.deferred
              AND t.tgnargs=0 AND t.tgqual IS NULL
        )
    ) OR NOT row_security_active('dayu_shadow_execution.settlement_deadline_releases_v1'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform._p09_deadline_retained_receipt_v1(
    p_release dayu_shadow_execution.settlement_deadline_releases_v1,p_payload bytea,p_trace boolean
) RETURNS bytea
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    root_identity record;
    producer_identity record;
    config character(64);
    profile character(64);
    authority character(64);
    execution_bytes bytea;
    login_oid oid:=p_release.system_login_oid;
    owner_oid oid:='dayu_platform_function_owner'::regrole::oid;
    route constant varchar:='STAGED_O15_DEADLINE_V1';
BEGIN
    SELECT * INTO STRICT root_identity FROM dayu_platform._staged_deadline_identity_v1(
        'dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text)'::regprocedure);
    SELECT * INTO STRICT producer_identity FROM dayu_platform._staged_deadline_identity_v1(
        CASE WHEN p_trace THEN 'dayu_platform._seal_o02_deadline_trace_v1(uuid,bytea,timestamptz,uuid,character)'::regprocedure
        ELSE 'dayu_platform._write_staged_deadline_artifact_v1(uuid,bytea,timestamptz,boolean)'::regprocedure END);
    config:=encode(sha256(convert_to(jsonb_build_array(p_release.tenant_id,p_release.deployment_id,
        p_release.system_login,login_oid,p_release.catalogue_sha256,p_release.reviewer_oid,p_release.reviewed_at)::text,'UTF8')),'hex');
    profile:=encode(sha256(convert_to(jsonb_build_array(config,p_trace,producer_identity.identity_sha,
        producer_identity.body_sha)::text,'UTF8')),'hex');
    authority:=encode(sha256(convert_to(jsonb_build_array(profile,route,login_oid,owner_oid,
        root_identity.identity_sha,root_identity.body_sha,p_release.catalogue_sha256)::text,'UTF8')),'hex');
    IF p_trace THEN
        execution_bytes:=dayu_platform.c9_trace_execution_bytes_v1(p_payload,login_oid,owner_oid,
            producer_identity.identity_sha,producer_identity.body_sha,root_identity.identity_sha,
            root_identity.body_sha,p_release.catalogue_sha256);
        RETURN dayu_platform.c9_trace_common_receipt_bytes_v1(p_payload,execution_bytes,
            p_release.deployment_id,config,profile,route,authority);
    END IF;
    execution_bytes:=dayu_platform.c9_failure_execution_bytes_v1(p_payload,login_oid,owner_oid,
        producer_identity.identity_sha,producer_identity.body_sha,root_identity.identity_sha,
        root_identity.body_sha,p_release.catalogue_sha256);
    RETURN dayu_platform.c9_failure_common_receipt_bytes_v1(p_payload,execution_bytes,
        p_release.deployment_id,config,profile,route,authority);
END;
$body$;

CREATE FUNCTION dayu_platform._read_p09_deadline_terminal_witness_v1(
    p_event dayu_platform.shadow_settlement_obligation_events,p_commit dayu_platform.settlement_knowledge_commits
) RETURNS TABLE(failure dayu_platform.quant_artifacts,trace dayu_platform.quant_artifacts,
    checkpoint dayu_platform.unit_arm_continuation_checkpoints)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual_event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    committed dayu_platform.settlement_knowledge_commits%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    scope dayu_platform.settlement_knowledge_heads;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    prev_cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    src dayu_shadow_execution.settlement_deadline_releases_v1%ROWTYPE;
    locator_bytes bytea;
    id_raw bytea;
    failure_id uuid;
    expected_trace bytea;
    invalid constant text:='P09_DEADLINE_TERMINAL_WITNESS_INVALID';
BEGIN
    IF p_event.tenant_id IS NULL OR p_event.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
        OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (p_event.event_kind,p_event.event_ordinal,p_event.continuation_generation,p_event.arm_code,
        p_event.prior_economic_state,p_event.new_economic_state,p_event.prior_enqueue_state,p_event.new_enqueue_state)
         IS DISTINCT FROM ('FAILED_CLOSED',2::bigint,0::bigint,'Q0','PENDING_T1','FAILED_CLOSED','CONFIRMED','CONFIRMED') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._assert_p09_deadline_history_profile_v1();

    SELECT e.* INTO STRICT actual_event FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_sha256)
        =(p_event.tenant_id,p_event.obligation_id,p_event.event_ordinal,p_event.event_sha256);
    SELECT k.* INTO STRICT committed FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
           k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
        =(actual_event.tenant_id,actual_event.experiment_id,actual_event.experiment_version,
          actual_event.experiment_config_sha256,actual_event.knowledge_commit_ordinal,
          actual_event.knowledge_manifest_root_sha256,actual_event.knowledge_commit_sha256,
          actual_event.obligation_id,actual_event.event_ordinal,actual_event.event_sha256);
    SELECT k.* INTO STRICT prior FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(committed.tenant_id,committed.experiment_id,committed.experiment_version,committed.experiment_config_sha256,
          committed.prior_knowledge_commit_ordinal,committed.prior_knowledge_manifest_root_sha256,
          committed.prior_knowledge_commit_sha256);
    scope.tenant_id:=committed.tenant_id;
    scope.experiment_id:=committed.experiment_id;
    scope.experiment_version:=committed.experiment_version;
    scope.experiment_config_sha256:=committed.experiment_config_sha256;
    IF (actual_event IS NOT DISTINCT FROM p_event AND committed IS NOT DISTINCT FROM p_commit
        AND prior.knowledge_commit_ordinal::numeric+1=committed.knowledge_commit_ordinal
        AND isfinite(prior.created_at) AND isfinite(actual_event.created_at)
        AND actual_event.created_at>=greatest(prior.created_at,actual_event.deadline_at)
        AND actual_event.business_effective_at=actual_event.created_at AND committed.created_at=actual_event.created_at
        AND actual_event.event_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_content_preimage_v1(actual_event)),'hex')
        AND committed.knowledge_manifest_root_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_manifest_preimage_v1(scope,prior,actual_event)),'hex')
        AND committed.knowledge_commit_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_commit_preimage_v1(scope,prior,actual_event)),'hex')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT o.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id,o.economic_state,o.row_version,o.continuation_sha256,o.closed_at)
        =(actual_event.tenant_id,actual_event.obligation_id,'FAILED_CLOSED',actual_event.new_row_version,
          actual_event.new_continuation_sha256,actual_event.created_at);
    SELECT a.* INTO STRICT src FROM dayu_shadow_execution.settlement_deadline_releases_v1 a
    WHERE a.tenant_id=ob.tenant_id AND a.reviewed_at<=actual_event.created_at;
    IF (src.system_login_oid<>0::oid AND src.reviewer_oid<>0::oid AND src.system_login_oid<>src.reviewer_oid)
        IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    -- 用固定 locator 取唯一 FAILURE，避免按 payload 或当前运行状态搜索。
    locator_bytes:=convert_to('DAYU_C9_SETTLEMENT_FAILURE_WITNESS_V1_ID','UTF8')||decode('00','hex')||
        convert_to('[{"name":"tenant_id","sql_type":"uuid","value":'||to_json(ob.tenant_id)::text||
            '},{"name":"obligation_id","sql_type":"uuid","value":'||to_json(ob.obligation_id)::text||
            '},{"name":"event_ordinal","sql_type":"bigint","value":'||actual_event.event_ordinal::text||'}]','UTF8');
    id_raw:=substring(dayu_platform.c9_uuidv5_sha1_bytes_v1(
        uuid_send('90162e23-b919-5b97-8ac5-0d71149c4e5f'::uuid)||locator_bytes),1,16);
    id_raw:=set_byte(id_raw,6,(get_byte(id_raw,6)&15)|80);
    id_raw:=set_byte(id_raw,8,(get_byte(id_raw,8)&63)|128);
    failure_id:=encode(id_raw,'hex')::uuid;
    SELECT a.* INTO STRICT failure FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.schema_name,a.schema_version,a.state,a.row_version,a.created_at,a.sealed_at)
        =(ob.tenant_id,failure_id,1,'investment.c9-settlement-failure-witness',1,'SEALED',2,
          actual_event.created_at,actual_event.created_at);
    IF ((failure.media_type,failure.content_mode,failure.producer_receipt_schema_name,failure.producer_receipt_schema_version)
        =('application/json','INLINE','investment.artifact-producer-receipt',1) AND failure.resource_reference_bytes IS NULL
        AND failure.artifact_id=dayu_platform.c9_failure_artifact_id_v1(failure.inline_bytes)
        AND failure.artifact_content_sha256=dayu_platform.c9_failure_content_sha256_v1(failure.inline_bytes)
        AND failure.producer_receipt_bytes=dayu_platform._p09_deadline_retained_receipt_v1(src,failure.inline_bytes,false)
        AND failure.producer_receipt_sha256::text=encode(sha256(failure.producer_receipt_bytes),'hex')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.arm_id,c.arm_code,
           c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.unit_id,c.unit_version,c.unit_sha256,
           c.candidate_id,c.security_id,c.execution_window_id)
        =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,
          ob.decision_batch_id,ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,
          ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,
          ob.candidate_id,ob.security_id,ob.execution_window_id);
    prev_cp:=dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(actual_event,checkpoint);
    -- 原 builder 从持久化 Q21/Q75/Q77 复算 FAILURE 源和 Q48 整行后像，生成 exact TRACE。
    expected_trace:=dayu_platform._build_staged_o28_deadline_trace_v1(prev_cp,checkpoint,actual_event,failure);
    SELECT a.* INTO STRICT trace FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.schema_name,a.schema_version,a.state,a.row_version,a.created_at,a.sealed_at)
        =(ob.tenant_id,dayu_platform.c9_trace_artifact_id_v1(expected_trace),1,'investment.c9-checkpoint-transition-witness',
          1,'SEALED',2,actual_event.created_at,actual_event.created_at);
    IF ((trace.media_type,trace.content_mode,trace.producer_receipt_schema_name,trace.producer_receipt_schema_version)
        =('application/json','INLINE','investment.artifact-producer-receipt',1) AND trace.resource_reference_bytes IS NULL
        AND trace.inline_bytes=expected_trace AND trace.artifact_content_sha256=dayu_platform.c9_trace_content_sha256_v1(expected_trace)
        AND trace.producer_receipt_bytes=dayu_platform._p09_deadline_retained_receipt_v1(src,expected_trace,true)
        AND trace.producer_receipt_sha256::text=encode(sha256(trace.producer_receipt_bytes),'hex')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._read_o15_p09_deadline_terminal_clock_v1(
    p_event dayu_platform.shadow_settlement_obligation_events,p_commit dayu_platform.settlement_knowledge_commits
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    PERFORM 1 FROM dayu_platform._read_p09_deadline_terminal_witness_v1(p_event,p_commit);
    RETURN FOUND;
EXCEPTION WHEN check_violation OR insufficient_privilege OR SQLSTATE '55000' THEN
    RETURN false;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_p09_deadline_history_profile_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._p09_deadline_retained_receipt_v1(
    dayu_shadow_execution.settlement_deadline_releases_v1,bytea,boolean) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_p09_deadline_terminal_witness_v1(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_o15_p09_deadline_terminal_clock_v1(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_p09_deadline_history_profile_v1(),
    dayu_platform._p09_deadline_retained_receipt_v1(dayu_shadow_execution.settlement_deadline_releases_v1,bytea,boolean),
    dayu_platform._read_p09_deadline_terminal_witness_v1(
        dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits),
    dayu_platform._read_o15_p09_deadline_terminal_clock_v1(
        dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
