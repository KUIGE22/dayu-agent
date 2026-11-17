-- 仅用于合成数据隔离库，接在冻结 O15 dispatch 与 F0 研究夹具之后。
-- 保留原执行及结算谓词，只允许精确合成研究描述符；函数和表 ACL 均保持原样。
DO $install$
DECLARE
    owner_role oid := 'dayu_platform_function_owner'::pg_catalog.regrole;
    target pg_catalog.pg_policy%ROWTYPE;
    qualified_table text;
    policy_name text;
    original_path text := pg_catalog.current_setting('search_path');
    research constant text := $predicate$
        (d.job_type='fixture_research_primary'
        AND d.payload_schema_name='fixture.research-primary' AND d.payload_schema_version=1
        AND d.max_attempts=1 AND d.retry_base_seconds=1 AND d.retry_max_seconds=1
        AND d.lease_duration_seconds=300)
        OR (d.job_type='investment.shadow.research.continue.v1'
            AND d.payload_schema_name='investment.shadow.research-continuation' AND d.payload_schema_version=1
            AND d.max_attempts=3 AND d.retry_base_seconds=1 AND d.retry_max_seconds=5
            AND d.lease_duration_seconds=30)
    $predicate$;
    invalid constant text := 'SHADOW_RESEARCH_COINSTALL_SOURCE_INVALID';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    PERFORM pg_catalog.set_config('search_path','pg_catalog, pg_temp',true);

    FOR qualified_table,policy_name IN VALUES
        ('job_attempts','staged_o15_attempt_scope_v1'),('job_leases','staged_o15_lease_scope_v1')
    LOOP
        SELECT p.* INTO STRICT target
        FROM pg_catalog.pg_policy p JOIN pg_catalog.pg_class c ON c.oid=p.polrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='dayu_platform' AND c.relname=qualified_table AND p.polname=policy_name
          AND c.relrowsecurity AND c.relforcerowsecurity AND NOT p.polpermissive AND p.polcmd='*'
          AND p.polroles=ARRAY[owner_role] AND p.polwithcheck IS NULL AND p.polqual IS NOT NULL;
        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
            pg_catalog.pg_get_expr(target.polqual,target.polrelid,false),'UTF8')),'hex') <>
            (CASE qualified_table WHEN 'job_attempts'
                THEN '44c7a8dcd1458b12a50b6f14009365d0c34899dded6a1a5fee4d75f32d5a5ded'
                ELSE '94d0292996642bb0b43dff333bad892273686b5c2d57cbcb8b6b23c6c6c40d25' END)
        THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        EXECUTE pg_catalog.format($alter$
            ALTER POLICY %I ON dayu_platform.%I USING ((%s) OR EXISTS (
                SELECT 1 FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
                  ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
                WHERE (j.tenant_id,j.id)=(%I.tenant_id,%I.job_run_id)
                  AND j.tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
                  AND (%s)
            )) WITH CHECK (false)
        $alter$,policy_name,qualified_table,pg_catalog.pg_get_expr(target.polqual,target.polrelid,false),
                qualified_table,qualified_table,research);
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_policy p WHERE p.oid=target.oid AND p.polrelid=target.polrelid
                       AND p.polname=target.polname AND p.polroles=target.polroles AND p.polcmd=target.polcmd
                       AND p.polpermissive=target.polpermissive
                       AND pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid,false)='false') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    END LOOP;

    EXECUTE pg_catalog.format($create$
        CREATE POLICY staged_o15_research_definition_read_v1 ON dayu_platform.job_definitions
        FOR SELECT TO dayu_platform_function_owner USING (
            job_definitions.tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid AND (%s)
        )
    $create$,pg_catalog.replace(research,'d.','job_definitions.'));
    PERFORM pg_catalog.set_config('search_path',original_path,true);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

-- F0 的租户策略是 permissive。单独的 restrictive CHECK 保留行锁，禁止 owner 真正写 Job。
CREATE POLICY staged_o15_owner_job_no_write_v1 ON dayu_platform.job_runs
AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
