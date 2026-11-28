-- 隔离 O23 按原生 Q52 全额分摊；候选编码只适用于本次版本的 Q35/Q36。
CREATE FUNCTION dayu_platform._assert_staged_o23_storage_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    owner_oid constant oid:='dayu_platform_function_owner'::regrole;
    immutable_sha constant text:='647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152';
BEGIN
    IF current_user::regrole::oid<>owner_oid OR current_setting('session_replication_role')<>'origin'
       OR pg_my_temp_schema()<>0 OR EXISTS (
        SELECT 1 FROM (VALUES
            ('quant_experiment_arms','011_storage',immutable_sha,27),
            ('experiment_cost_allocation_sets','035_storage','406d41d73f63692cbaa215549fc94f871886211862cb02248813463e614557e7',27),
            ('experiment_cost_allocation_entries','036_storage',immutable_sha,27),
            ('experiment_cost_allocation_entries','036_parent_phase','5e08e829dad992933fc2bbeec1f946c67e9a4abb67e5eddc7a328da32006f426',7),
            ('model_invocation_cost_resolutions','052_storage',immutable_sha,27),
            ('cost_resolution_knowledge_commits','086_storage',immutable_sha,27)
        ) AS expected(relation_name,suffix,body_sha,trigger_type)
        LEFT JOIN pg_class r ON r.oid=to_regclass('dayu_platform.'||expected.relation_name)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.guard_q'||expected.suffix||'_v1()')
        LEFT JOIN pg_trigger t ON t.tgrelid=r.oid AND t.tgname='tr_q'||expected.suffix||'_v1'
        WHERE (r.relkind='r' AND r.relrowsecurity AND r.relforcerowsecurity AND row_security_active(r.oid::regclass)
               AND p.proowner=owner_oid AND p.prokind='f' AND p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
               AND NOT (p.proisstrict OR p.proleakproof OR p.proretset)
               AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql') AND p.prorettype='trigger'::regtype
               AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
               AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                               WHERE a.grantee<>owner_oid)
               AND t.tgfoid=p.oid AND t.tgtype=expected.trigger_type AND t.tgenabled IN ('O','A')
               AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
               AND t.tgparentid=0 AND t.tgconstraint=0 AND t.tgnargs=0 AND t.tgattr::text=''
               AND t.tgqual IS NULL AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL) IS NOT TRUE
       ) OR NOT EXISTS (
        SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform.knowledge_cost_content_preimage_v1(dayu_platform.model_invocation_cost_resolutions)')
          AND p.proowner=owner_oid AND p.prokind='f' AND p.prosecdef AND p.provolatile='i'
          AND p.prorettype='bytea'::regtype AND NOT p.proretset
          AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='ba375250fd8a8e58f0540df9843304d88bdbeb1eaa4aff0407699236b716f812'
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O23_STORAGE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform._plan_staged_o23_accounting_v1(
    p_experiment dayu_platform.quant_experiments,p_resolution dayu_platform.model_invocation_cost_resolutions,
    p_stamp timestamptz
) RETURNS TABLE(allocation dayu_platform.experiment_cost_allocation_sets,entries dayu_platform.experiment_cost_allocation_entries[])
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    wanted dayu_platform.experiment_cost_allocation_sets%ROWTYPE;
    item dayu_platform.experiment_cost_allocation_entries%ROWTYPE;
    members dayu_platform.experiment_cost_allocation_entries[]:='{}';
    member_hashes text[]:='{}';
    recipient record;
    arm_count integer;
    arm_kinds integer;
    total_weight bigint;
    positive_count integer;
    share_minor numeric;
    amount numeric:=p_resolution.effective_charge_minor;
    invalid constant text:='STAGED_O23_ALLOCATION_SOURCE_INVALID';
BEGIN
    IF ((p_experiment.tenant_id,p_experiment.experiment_id,p_experiment.experiment_version,
         p_experiment.experiment_config_sha256,p_experiment.cost_base_currency)
            =(p_resolution.tenant_id,p_resolution.experiment_id,p_resolution.experiment_version,
              p_resolution.experiment_config_sha256,p_resolution.currency)
        AND p_experiment.state IN ('ADMITTED','RUNNING','FROZEN','EVALUATED')
        AND p_experiment.assignment_mode='PAIRED_WITHIN_UNIT'
        AND EXISTS (SELECT 1 FROM dayu_platform.quant_policy_snapshots p
            WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.currency,p.state)
               =(p_experiment.tenant_id,p_experiment.policy_snapshot_id,p_experiment.policy_snapshot_version,
                 p_experiment.policy_snapshot_sha256,p_resolution.currency,'SEALED') AND p.sealed_at IS NOT NULL)
        AND isfinite(p_stamp) AND isfinite(p_resolution.created_at) AND p_stamp>=p_resolution.created_at
        AND amount>=0 AND amount NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)
        AND p_resolution.adjustment_minor NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)
        AND p_resolution.cost_resolution_sha256::text=
            encode(sha256(dayu_platform.knowledge_cost_content_preimage_v1(p_resolution)),'hex')
        AND EXISTS (SELECT 1 FROM dayu_platform.cost_resolution_knowledge_commits k
            WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.invocation_id,
                   k.invocation_version,k.invocation_intent_sha256,k.cost_resolution_id,k.cost_resolution_version,
                   k.cost_resolution_sha256,k.cost_knowledge_commit_ordinal,k.cost_knowledge_manifest_root_sha256,
                   k.cost_knowledge_commit_sha256)
                =(p_resolution.tenant_id,p_resolution.experiment_id,p_resolution.experiment_version,
                  p_resolution.experiment_config_sha256,p_resolution.invocation_id,p_resolution.invocation_version,
                  p_resolution.intent_sha256,p_resolution.cost_resolution_id,p_resolution.cost_resolution_version,
                  p_resolution.cost_resolution_sha256,p_resolution.cost_knowledge_commit_ordinal,
                  p_resolution.cost_knowledge_manifest_root_sha256,p_resolution.cost_knowledge_commit_sha256))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT count(*),count(DISTINCT a.arm_code) FILTER (WHERE a.arm_code IN ('Q0','A1','A2')),
           coalesce(sum(a.cost_allocation_weight_ppm),0),
           count(*) FILTER (WHERE a.cost_allocation_weight_ppm>0)
    INTO arm_count,arm_kinds,total_weight,positive_count
    FROM dayu_platform.quant_experiment_arms a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
        =(p_experiment.tenant_id,p_experiment.experiment_id,p_experiment.experiment_version,p_experiment.experiment_config_sha256);
    positive_count:=positive_count+(p_experiment.shared_pool_weight_ppm>0)::integer;
    IF (arm_count=3 AND arm_kinds=3 AND total_weight+p_experiment.shared_pool_weight_ppm=1000000
        AND positive_count=p_experiment.positive_cost_weight_recipient_count AND positive_count BETWEEN 1 AND 4) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    wanted:=jsonb_populate_record(wanted,to_jsonb(p_resolution)||to_jsonb(p_experiment));
    wanted.allocation_set_id:=dayu_platform._economic_uuid_v1_internal(
        convert_to('DAYU_STAGED_O23_ALLOCATION_ID_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            p_resolution.tenant_id,p_resolution.experiment_id,p_resolution.experiment_version,p_resolution.experiment_config_sha256,
            p_resolution.invocation_id,p_resolution.invocation_version,p_resolution.intent_sha256,p_resolution.cost_resolution_id,
            p_resolution.cost_resolution_version,p_resolution.cost_resolution_sha256,'ACCOUNTING'),1));
    wanted.allocation_set_version:=1;
    wanted.allocation_purpose:='ACCOUNTING';
    wanted.source_effective_charge_minor:=amount;
    wanted.source_effective_cost_basis:=p_resolution.effective_cost_basis;
    wanted.source_billing_status:=p_resolution.billing_status;
    wanted.source_adjustment_minor:=p_resolution.adjustment_minor;
    wanted.expected_entry_count:=positive_count;
    wanted.state:='SEALED';
    wanted.row_version:=1;
    wanted.created_at:=p_stamp;
    wanted.sealed_at:=p_stamp;

    FOR recipient IN
        WITH manifest AS (
            SELECT 'ARM'::text AS kind,a.arm_id,a.arm_code,a.arm_id AS recipient_id,
                   a.cost_recipient_sha256 AS recipient_sha256,a.cost_allocation_weight_ppm AS weight_ppm
            FROM dayu_platform.quant_experiment_arms a
            WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
                =(p_experiment.tenant_id,p_experiment.experiment_id,p_experiment.experiment_version,
                  p_experiment.experiment_config_sha256) AND a.cost_allocation_weight_ppm>0
            UNION ALL
            SELECT 'SHARED_POOL',NULL::uuid,NULL::varchar,p_experiment.shared_pool_recipient_id,
                   p_experiment.shared_pool_recipient_sha256,p_experiment.shared_pool_weight_ppm
            WHERE p_experiment.shared_pool_weight_ppm>0
        ), parts AS (
            SELECT m.*,div(amount*m.weight_ppm::numeric,1000000::numeric) AS quotient,
                   dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                       m.kind,m.arm_id,m.arm_code,m.recipient_id,m.recipient_sha256,m.weight_ppm),1) AS identity_bytes
            FROM manifest m
        )
        SELECT p.*,row_number() OVER (ORDER BY p.identity_bytes)-1 AS ordinal,amount-sum(p.quotient) OVER () AS remainder
        FROM parts p ORDER BY p.identity_bytes
    LOOP
        IF (recipient.remainder BETWEEN 0 AND positive_count-1) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        share_minor:=recipient.quotient+(recipient.ordinal<recipient.remainder)::integer;
        item:=jsonb_populate_record(NULL::dayu_platform.experiment_cost_allocation_entries,to_jsonb(wanted));
        item.recipient_kind:=recipient.kind;
        item.entry_ordinal:=recipient.ordinal;
        IF recipient.kind='ARM' THEN
            item.arm_recipient_arm_id:=recipient.arm_id;
            item.arm_recipient_arm_code:=recipient.arm_code;
            item.arm_recipient_id:=recipient.recipient_id;
            item.arm_recipient_sha256:=recipient.recipient_sha256;
            item.arm_weight_ppm:=recipient.weight_ppm;
            item.arm_allocated_minor:=share_minor;
        ELSE
            item.shared_recipient_id:=recipient.recipient_id;
            item.shared_recipient_sha256:=recipient.recipient_sha256;
            item.shared_weight_ppm:=recipient.weight_ppm;
            item.shared_allocated_minor:=share_minor;
        END IF;
        item.entry_sha256:=encode(sha256(convert_to('DAYU_STAGED_O23_ALLOCATION_ENTRY_V1','UTF8')||decode('00','hex')
            ||dayu_platform.encode_pg_retained_json_value_v1(
                (to_jsonb(item)-ARRAY['entry_sha256','allocation_sha256'])::json,1)),'hex');
        members:=array_append(members,item);
        member_hashes:=array_append(member_hashes,item.entry_sha256::text);
    END LOOP;
    wanted.allocation_sha256:=encode(sha256(convert_to('DAYU_STAGED_O23_ALLOCATION_SET_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(to_jsonb(wanted)-'allocation_sha256',member_hashes),1)),'hex');
    allocation:=wanted;
    SELECT array_agg(jsonb_populate_record(x,jsonb_build_object('allocation_sha256',wanted.allocation_sha256)) ORDER BY x.entry_ordinal)
      INTO entries FROM unnest(members) x;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o23_accounting_v1(
    p_resolution dayu_platform.model_invocation_cost_resolutions
) RETURNS SETOF dayu_platform.experiment_cost_allocation_entries
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    source dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    stored dayu_platform.experiment_cost_allocation_sets%ROWTYPE;
    children dayu_platform.experiment_cost_allocation_entries[];
    plan record;
    invalid constant text:='STAGED_O23_ALLOCATION_SOURCE_INVALID';
BEGIN
    PERFORM a.arm_id FROM dayu_platform.quant_experiment_arms a WHERE false;
    PERFORM s.allocation_set_id FROM dayu_platform.experiment_cost_allocation_sets s WHERE false;
    PERFORM x.allocation_set_id FROM dayu_platform.experiment_cost_allocation_entries x WHERE false;
    PERFORM r.cost_resolution_id FROM dayu_platform.model_invocation_cost_resolutions r WHERE false;
    PERFORM k.cost_knowledge_commit_ordinal FROM dayu_platform.cost_resolution_knowledge_commits k WHERE false;
    PERFORM dayu_platform._assert_staged_o23_storage_v1();
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_resolution.tenant_id,p_resolution.experiment_id,p_resolution.experiment_version,p_resolution.experiment_config_sha256);
    SELECT r.* INTO STRICT source FROM dayu_platform.model_invocation_cost_resolutions r
    WHERE (r.tenant_id,r.cost_resolution_id,r.cost_resolution_version,r.cost_resolution_sha256)
        =(p_resolution.tenant_id,p_resolution.cost_resolution_id,p_resolution.cost_resolution_version,p_resolution.cost_resolution_sha256);
    IF source IS DISTINCT FROM p_resolution THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT stored FROM dayu_platform.experiment_cost_allocation_sets s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,s.invocation_id,
           s.invocation_version,s.intent_sha256,s.cost_resolution_id,s.cost_resolution_version,s.cost_resolution_sha256,
           s.allocation_purpose,s.state)
        =(source.tenant_id,source.experiment_id,source.experiment_version,source.experiment_config_sha256,source.invocation_id,
          source.invocation_version,source.intent_sha256,source.cost_resolution_id,source.cost_resolution_version,
          source.cost_resolution_sha256,'ACCOUNTING','SEALED');
    SELECT p.* INTO STRICT plan FROM dayu_platform._plan_staged_o23_accounting_v1(experiment,source,stored.created_at) p;
    SELECT array_agg(x ORDER BY x.entry_ordinal) INTO children
    FROM dayu_platform.experiment_cost_allocation_entries x
    WHERE (x.tenant_id,x.allocation_set_id,x.allocation_set_version)
        =(stored.tenant_id,stored.allocation_set_id,stored.allocation_set_version);
    IF (stored IS DISTINCT FROM plan.allocation OR children IS DISTINCT FROM plan.entries) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN QUERY SELECT x.* FROM unnest(children) x ORDER BY x.entry_ordinal;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.seal_staged_cost_allocation_set_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,
    p_cost_resolution_version bigint,p_cost_resolution_sha character
) RETURNS dayu_platform.experiment_cost_allocation_sets
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    observed dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    source dayu_platform.model_invocation_cost_resolutions%ROWTYPE;
    wanted dayu_platform.experiment_cost_allocation_sets%ROWTYPE;
    prior dayu_platform.experiment_cost_allocation_sets%ROWTYPE;
    draft dayu_platform.experiment_cost_allocation_sets%ROWTYPE;
    plan record;
    children dayu_platform.experiment_cost_allocation_entries[];
    invalid constant text:='STAGED_O23_ALLOCATION_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O23_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version>0 AND p_cost_resolution_version>0
        AND p_intent_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_cost_resolution_sha::text COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO STRICT observed FROM dayu_platform.model_invocation_cost_resolutions r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.cost_resolution_version,r.cost_resolution_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha,p_cost_resolution_version,p_cost_resolution_sha);
    -- 同一实验内串行封存，随后锁定所选不可变分摊源。没有 Q87 当前头或预算行锁。
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(observed.tenant_id,observed.experiment_id,observed.experiment_version,observed.experiment_config_sha256)
    FOR UPDATE OF e;
    SELECT r.* INTO STRICT source FROM dayu_platform.model_invocation_cost_resolutions r
    WHERE (r.tenant_id,r.cost_resolution_id,r.cost_resolution_version,r.cost_resolution_sha256)
        =(observed.tenant_id,observed.cost_resolution_id,observed.cost_resolution_version,observed.cost_resolution_sha256)
    FOR KEY SHARE OF r;
    IF source IS DISTINCT FROM observed THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O23_ALLOCATION_RETRY';
    END IF;
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    PERFORM a.arm_id FROM dayu_platform.quant_experiment_arms a WHERE false;
    PERFORM s.allocation_set_id FROM dayu_platform.experiment_cost_allocation_sets s WHERE false;
    PERFORM x.allocation_set_id FROM dayu_platform.experiment_cost_allocation_entries x WHERE false;
    PERFORM k.cost_knowledge_commit_ordinal FROM dayu_platform.cost_resolution_knowledge_commits k WHERE false;
    PERFORM dayu_platform._assert_staged_o23_storage_v1();

    SELECT s.* INTO prior FROM dayu_platform.experiment_cost_allocation_sets s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,s.invocation_id,
           s.invocation_version,s.intent_sha256,s.cost_resolution_id,s.cost_resolution_version,s.cost_resolution_sha256,
           s.allocation_purpose,s.state)
        =(source.tenant_id,source.experiment_id,source.experiment_version,source.experiment_config_sha256,source.invocation_id,
          source.invocation_version,source.intent_sha256,source.cost_resolution_id,source.cost_resolution_version,
          source.cost_resolution_sha256,'ACCOUNTING','SEALED');
    IF FOUND THEN
        PERFORM dayu_platform._read_staged_o23_accounting_v1(source);
        RETURN prior;
    END IF;

    SELECT p.* INTO STRICT plan FROM dayu_platform._plan_staged_o23_accounting_v1(experiment,source,clock_timestamp()) p;
    wanted:=plan.allocation;
    children:=plan.entries;
    draft:=wanted;
    draft.state:='DRAFT';
    draft.row_version:=0;
    draft.sealed_at:=NULL;
    INSERT INTO dayu_platform.experiment_cost_allocation_sets SELECT (draft).*;
    INSERT INTO dayu_platform.experiment_cost_allocation_entries SELECT x.* FROM unnest(children) x ORDER BY x.entry_ordinal;
    UPDATE dayu_platform.experiment_cost_allocation_sets s
    SET state=wanted.state,row_version=wanted.row_version,sealed_at=wanted.sealed_at
    WHERE (s.tenant_id,s.allocation_set_id,s.allocation_set_version,s.state,s.row_version)
        =(draft.tenant_id,draft.allocation_set_id,draft.allocation_set_version,'DRAFT',0)
    RETURNING s.* INTO STRICT prior;
    IF prior IS DISTINCT FROM wanted THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    PERFORM dayu_platform._read_staged_o23_accounting_v1(source);
    RETURN prior;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN unique_violation OR serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O23_ALLOCATION_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o23_storage_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._plan_staged_o23_accounting_v1(
    dayu_platform.quant_experiments,dayu_platform.model_invocation_cost_resolutions,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o23_accounting_v1(dayu_platform.model_invocation_cost_resolutions)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.seal_staged_cost_allocation_set_v1(uuid,uuid,bigint,character,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o23_storage_v1(),
    dayu_platform._plan_staged_o23_accounting_v1(dayu_platform.quant_experiments,dayu_platform.model_invocation_cost_resolutions,timestamptz),
    dayu_platform._read_staged_o23_accounting_v1(dayu_platform.model_invocation_cost_resolutions),
    dayu_platform.seal_staged_cost_allocation_set_v1(uuid,uuid,bigint,character,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.seal_staged_cost_allocation_set_v1(uuid,uuid,bigint,character,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.quant_experiments,dayu_platform.model_invocation_cost_resolutions,
    dayu_platform.experiment_cost_allocation_sets,dayu_platform.experiment_cost_allocation_entries
    TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,currency,state,sealed_at)
    ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code,
    cost_allocation_weight_ppm,cost_recipient_sha256) ON dayu_platform.quant_experiment_arms TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,invocation_id,
    invocation_version,invocation_intent_sha256,cost_resolution_id,cost_resolution_version,cost_resolution_sha256,
    cost_knowledge_commit_ordinal,cost_knowledge_manifest_root_sha256,cost_knowledge_commit_sha256)
    ON dayu_platform.cost_resolution_knowledge_commits TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.quant_experiments TO dayu_platform_function_owner;
GRANT UPDATE (created_at) ON dayu_platform.model_invocation_cost_resolutions TO dayu_platform_function_owner;
GRANT INSERT ON dayu_platform.experiment_cost_allocation_sets,dayu_platform.experiment_cost_allocation_entries
    TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,sealed_at) ON dayu_platform.experiment_cost_allocation_sets
    TO dayu_platform_function_owner;
