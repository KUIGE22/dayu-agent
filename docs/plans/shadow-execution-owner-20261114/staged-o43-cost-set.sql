-- O43 封存费用知识截点和分摊结果。调用者只定位实验、评估和幂等请求。
CREATE FUNCTION dayu_platform._staged_o43_cut_identity_v1(cut dayu_platform.model_cost_knowledge_cuts)
RETURNS dayu_platform.model_cost_knowledge_cuts
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    name_bytes bytea;
BEGIN
    name_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'COST_KNOWLEDGE_CUT_V1',cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
        cut.horizon_id,cut.evaluation_version,cut.idempotency_request_id,cut.request_identity_sha256,
        dayu_platform.knowledge_timestamp_json_v1(cut.cost_cutoff_at)::json,
        cut.cost_set_id,cut.cost_set_version,cut.cost_knowledge_commit_ordinal,
        cut.cost_knowledge_manifest_root_sha256,cut.cost_knowledge_commit_sha256),1);
    cut.cost_knowledge_cut_id:=dayu_ineligible_identity.uuid_generate_v5(
        '7c625fde-5a1c-52ca-a5e5-91e33fa64e31',convert_from(name_bytes,'UTF8'));
    cut.cost_knowledge_cut_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O43_KNOWLEDGE_CUT_V1',
        dayu_platform.encode_pg_retained_json_value_v1((to_jsonb(cut)-'cost_knowledge_cut_sha256')::json,1));
    RETURN cut;
END;
$body$;

CREATE FUNCTION dayu_platform._assert_staged_o43_storage_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('model_cost_knowledge_cuts','tr_q088_storage_v1','guard_q088_storage_v1()',27,false,
             '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'),
            ('model_cost_sets','tr_q070_storage_v1','guard_q070_storage_v1()',27,false,
             '07803973b0a2e2312ae75e0724406d4ff6d91669a68da7774d934da692eef463'),
            ('model_cost_set_entries','tr_q071_storage_v1','guard_q071_storage_v1()',27,false,
             '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'),
            ('model_cost_set_entries','tr_q071_parent_phase_v1','guard_q071_parent_phase_v1()',7,false,
             '69a6143ab0690e77757b2ae76366b2589b8fe4cfbab64ee417a98ab7b81fdc03'),
            ('model_cost_sets','ct_model_cost_set_manifest_exact_q070_v1','guard_model_cost_set_relations_v1()',29,true,
             '499feb59448a0736572e85e00aaed4c27dee67be5b91fda0ad441b8c2510adbd'),
            ('model_cost_set_entries','ct_model_cost_set_manifest_exact_q071_v1','guard_model_cost_set_relations_v1()',29,true,
             '499feb59448a0736572e85e00aaed4c27dee67be5b91fda0ad441b8c2510adbd')
        ) AS pin(relation,trigger_name,signature,trigger_type,deferred,body_sha)
        LEFT JOIN pg_trigger t ON t.tgrelid=to_regclass('dayu_platform.'||pin.relation) AND t.tgname=pin.trigger_name
        LEFT JOIN pg_proc f ON f.oid=t.tgfoid AND f.oid=to_regprocedure('dayu_platform.'||pin.signature)
        WHERE (t.tgtype=pin.trigger_type AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
               AND t.tgdeferrable=pin.deferred AND t.tginitdeferred=pin.deferred AND (t.tgconstraint<>0)=pin.deferred
               AND t.tgnargs=0 AND t.tgqual IS NULL AND t.tgattr=''::int2vector
               AND f.proowner='dayu_platform_function_owner'::regrole AND f.prosecdef
               AND f.prorettype='trigger'::regtype AND f.provolatile='v' AND f.proparallel='u'
               AND f.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
               AND encode(sha256(convert_to(f.prosrc,'UTF8')),'hex')=pin.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(f.proacl,acldefault('f',f.proowner))) a
                   WHERE a.grantee<>f.proowner)) IS NOT TRUE
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint k
        WHERE k.conrelid='dayu_platform.model_cost_set_entries'::regclass
          AND k.confrelid='dayu_platform.model_cost_sets'::regclass
          AND k.conname='fk_cost_set_entry_policy_cut' AND k.contype='f'
          AND k.convalidated AND k.condeferrable AND k.condeferred
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform._plan_staged_cost_set_v1(dayu_platform.model_cost_knowledge_cuts)')
          AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f'
          AND p.prorettype='record'::regtype AND p.proretset AND p.provolatile='s' AND p.proparallel='u'
          AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof)
          AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
              ='a88412b8e4393f21676145c5c9cc548c5b64125f636b896cd7038889905c3d0b'
          AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
              WHERE a.grantee<>p.proowner)
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_extension e
        JOIN pg_depend d ON (d.refclassid,d.refobjid,d.classid,d.deptype)
            =('pg_extension'::regclass,e.oid,'pg_proc'::regclass,'e')
        JOIN pg_proc p ON p.oid=d.objid AND p.pronamespace=e.extnamespace
        WHERE e.extname='uuid-ossp' AND p.oid=to_regprocedure('dayu_ineligible_identity.uuid_generate_v5(uuid,text)')
          AND p.prorettype='uuid'::regtype AND p.prokind='f'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O43_STORAGE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform.seal_model_cost_set_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_horizon varchar,
    p_evaluation bigint,p_request uuid
) RETURNS dayu_platform.model_cost_sets
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment record;
    head record;
    boundary dayu_platform.model_cost_knowledge_cuts%ROWTYPE;
    retained_cut dayu_platform.model_cost_knowledge_cuts%ROWTYPE;
    expected dayu_platform.model_cost_sets%ROWTYPE;
    draft dayu_platform.model_cost_sets%ROWTYPE;
    retained dayu_platform.model_cost_sets%ROWTYPE;
    planned record;
    children dayu_platform.model_cost_set_entries[];
    stored_children dayu_platform.model_cost_set_entries[];
    request_sha character(64);
    stamp timestamptz;
    replay boolean;
    invalid constant text:='STAGED_O43_COST_CUT_INVALID';
    request_conflict constant text:='COST_SET_REQUEST_IDENTITY_CONFLICT';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed'
       OR current_setting('session_replication_role')<>'origin' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O43_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_experiment IS NOT NULL AND p_experiment_version>0 AND p_horizon<>''
        AND length(p_horizon)<=48 AND p_evaluation>0 AND p_request IS NOT NULL) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=request_conflict;
    END IF;
    PERFORM dayu_platform._assert_staged_o43_storage_v1();
    request_sha:=encode(sha256(dayu_platform.model_cost_request_preimage_v1(
        p_tenant,p_experiment,p_experiment_version,p_horizon,p_evaluation,p_request)),'hex');
    SELECT c.* INTO boundary FROM dayu_platform.model_cost_knowledge_cuts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.horizon_id,c.evaluation_version,c.idempotency_request_id)
        =(p_tenant,p_experiment,p_experiment_version,p_horizon,p_evaluation,p_request);
    IF NOT FOUND THEN
        SELECT e.experiment_id,e.experiment_config_sha256,e.horizon_id,e.state INTO STRICT experiment
        FROM dayu_platform.quant_experiments e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
        FOR UPDATE OF e;
        PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
        SELECT c.* INTO boundary FROM dayu_platform.model_cost_knowledge_cuts c
        WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.horizon_id,c.evaluation_version)
            =(p_tenant,p_experiment,p_experiment_version,experiment.experiment_config_sha256,p_horizon,p_evaluation);
    END IF;
    replay:=boundary.cost_knowledge_cut_id IS NOT NULL;
    IF replay THEN
        IF (boundary.idempotency_request_id,boundary.request_identity_sha256)
            IS DISTINCT FROM (p_request,request_sha) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=request_conflict;
        END IF;
    ELSE
        IF (experiment.state IN ('FROZEN','EVALUATED') AND experiment.horizon_id=p_horizon) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        boundary:=jsonb_populate_record(NULL::dayu_platform.model_cost_knowledge_cuts,jsonb_build_object(
            'tenant_id',p_tenant,'experiment_id',p_experiment,'experiment_version',p_experiment_version,
            'experiment_config_sha256',experiment.experiment_config_sha256,'horizon_id',p_horizon,
            'evaluation_version',p_evaluation,'idempotency_request_id',p_request,'request_identity_sha256',request_sha,
            'cost_set_id',dayu_platform._economic_uuid_v1_internal(
                convert_to('DAYU_STAGED_O43_COST_SET_V1:'||request_sha::text,'UTF8')),
            'cost_set_version',1,'cost_knowledge_cut_version',1));
        SELECT h.head_cost_knowledge_commit_ordinal,h.head_cost_knowledge_manifest_root_sha256,h.head_cost_knowledge_commit_sha256
        INTO STRICT head FROM dayu_platform.cost_resolution_knowledge_heads h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(boundary.tenant_id,boundary.experiment_id,boundary.experiment_version,boundary.experiment_config_sha256)
        -- O32 持有 Q87 后会通过外键读取 Q10；遇到占用时先释放本次 Q10 再重试。
        FOR UPDATE OF h NOWAIT;
        PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
        boundary.cost_knowledge_commit_ordinal:=head.head_cost_knowledge_commit_ordinal;
        boundary.cost_knowledge_manifest_root_sha256:=head.head_cost_knowledge_manifest_root_sha256;
        boundary.cost_knowledge_commit_sha256:=head.head_cost_knowledge_commit_sha256;
        stamp:=clock_timestamp();
        boundary.cost_cutoff_at:=stamp;
        boundary.cut_observed_at:=stamp;
        boundary.created_at:=stamp;
        boundary.cut_transaction_snapshot_xid:=pg_current_xact_id()::text::bigint;
        boundary:=dayu_platform._staged_o43_cut_identity_v1(boundary);
        INSERT INTO dayu_platform.model_cost_knowledge_cuts SELECT (boundary).* RETURNING * INTO STRICT retained_cut;
        IF retained_cut IS DISTINCT FROM boundary THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    IF (isfinite(boundary.cost_cutoff_at) AND boundary.created_at=boundary.cost_cutoff_at
        AND boundary.cut_observed_at=boundary.cost_cutoff_at AND boundary.cut_transaction_snapshot_xid>0
        AND boundary IS NOT DISTINCT FROM dayu_platform._staged_o43_cut_identity_v1(boundary)) IS NOT TRUE
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits k
            WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
                   k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,k.cost_knowledge_commit_sha256)
                =(boundary.tenant_id,boundary.experiment_id,boundary.experiment_version,boundary.experiment_config_sha256,
                  boundary.cost_knowledge_commit_ordinal,boundary.cost_knowledge_manifest_root_sha256,boundary.cost_knowledge_commit_sha256)
              AND k.created_at<=boundary.cost_cutoff_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT p.* INTO STRICT planned FROM dayu_platform._plan_staged_cost_set_v1(boundary) p;
    expected:=planned.cost_set;
    children:=planned.entries;
    IF (expected.state,expected.row_version,expected.created_at,expected.sealed_at,expected.expected_entry_count)
        IS DISTINCT FROM ('SEALED',1::bigint,boundary.cost_cutoff_at,boundary.cost_cutoff_at,cardinality(children)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF replay THEN
        SELECT m.* INTO STRICT retained FROM dayu_platform.model_cost_sets m
        WHERE (m.tenant_id,m.cost_set_id,m.cost_set_version)=(expected.tenant_id,expected.cost_set_id,expected.cost_set_version);
    ELSE
        draft:=expected;
        draft.state:='DRAFT';
        draft.row_version:=0;
        draft.sealed_at:=NULL;
        INSERT INTO dayu_platform.model_cost_sets SELECT (draft).* RETURNING * INTO STRICT retained;
        IF retained IS DISTINCT FROM draft THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SET CONSTRAINTS dayu_platform.fk_cost_set_entry_policy_cut DEFERRED;
        INSERT INTO dayu_platform.model_cost_set_entries SELECT * FROM unnest(children);
        UPDATE dayu_platform.model_cost_sets m
        SET state='SEALED',row_version=1,sealed_at=boundary.cost_cutoff_at
        WHERE (m.tenant_id,m.cost_set_id,m.cost_set_version)=(draft.tenant_id,draft.cost_set_id,draft.cost_set_version)
          AND m IS NOT DISTINCT FROM draft
        RETURNING m.* INTO STRICT retained;
    END IF;
    SELECT ARRAY(
        SELECT m FROM dayu_platform.model_cost_set_entries m
        WHERE (m.tenant_id,m.cost_set_id,m.cost_set_version)=(expected.tenant_id,expected.cost_set_id,expected.cost_set_version)
        ORDER BY m.entry_ordinal
    ) INTO stored_children;
    IF retained IS DISTINCT FROM expected OR stored_children IS DISTINCT FROM children THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN lock_not_available OR deadlock_detected OR serialization_failure OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O43_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._staged_o43_cut_identity_v1(dayu_platform.model_cost_knowledge_cuts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_staged_o43_storage_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.seal_model_cost_set_v1(uuid,uuid,bigint,varchar,bigint,uuid)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o43_cut_identity_v1(dayu_platform.model_cost_knowledge_cuts),
    dayu_platform._assert_staged_o43_storage_v1(),dayu_platform.seal_model_cost_set_v1(uuid,uuid,bigint,varchar,bigint,uuid)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.seal_model_cost_set_v1(uuid,uuid,bigint,varchar,bigint,uuid)
    TO dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_ineligible_identity TO dayu_platform_function_owner;
GRANT EXECUTE ON FUNCTION dayu_ineligible_identity.uuid_generate_v5(uuid,text) TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.model_cost_knowledge_cuts,dayu_platform.model_cost_sets,dayu_platform.model_cost_set_entries
    TO dayu_platform_function_owner;
GRANT SELECT (created_at) ON dayu_platform.cost_resolution_knowledge_commits TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,sealed_at) ON dayu_platform.model_cost_sets TO dayu_platform_function_owner;
