-- 只读回原 Genesis8 发布并保留原生 Q02。管理员采证和 SYSTEM 封存隔离。
DO $install$
BEGIN
    IF SESSION_USER IS DISTINCT FROM 'postgres' OR CURRENT_USER IS DISTINCT FROM SESSION_USER
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_catalog.pg_my_temp_schema()<>0
       OR pg_catalog.to_regclass('dayu_shadow_bootstrap.registrations_v1') IS NULL
       OR pg_catalog.to_regprocedure(
            'dayu_shadow_bootstrap_publish._verify_genesis_components_origin_v1(uuid,uuid,bigint,uuid,text,integer)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O08_GENESIS_ORIGIN_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE SCHEMA dayu_o08_stage;
REVOKE ALL ON SCHEMA dayu_o08_stage FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_o08_stage TO dayu_platform_function_owner;

CREATE TABLE dayu_o08_stage.genesis_origin_v1 (
    tenant_id uuid NOT NULL,
    deployment_id uuid NOT NULL,
    manifest_version bigint NOT NULL,
    producer_id uuid NOT NULL,
    profile_name text COLLATE "C" NOT NULL,
    profile_version integer NOT NULL,
    origin_refs dayu_shadow_bootstrap_publish.genesis_component_ref_v1[] NOT NULL,
    component_artifacts dayu_platform.quant_artifacts[] NOT NULL,
    component_raw_sha256s text[] NOT NULL,
    origin_sha256 character(64) NOT NULL,
    captured_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,deployment_id,manifest_version,producer_id,profile_name,profile_version),
    FOREIGN KEY (tenant_id,deployment_id,manifest_version,producer_id,profile_name,profile_version)
        REFERENCES dayu_shadow_bootstrap.registrations_v1
        (tenant_id,deployment_id,manifest_version,producer_id,profile_name,profile_version)
        MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT,
    CHECK (profile_name='SHADOW_SOURCE_BOOTSTRAP_V1' AND profile_version=1 AND manifest_version>0),
    CHECK (cardinality(origin_refs)=8 AND cardinality(component_artifacts)=8
        AND cardinality(component_raw_sha256s)=8 AND origin_sha256 COLLATE "C"~'^[0-9a-f]{64}$' AND isfinite(captured_at))
);
ALTER TABLE dayu_o08_stage.genesis_origin_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o08_stage.genesis_origin_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_o08_genesis_origin_owner_v1 ON dayu_o08_stage.genesis_origin_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (SESSION_USER='postgres' AND tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_o08_stage.genesis_origin_v1 FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_o08_stage.genesis_origin_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._guard_staged_o08_genesis_origin_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O08_GENESIS_ORIGIN_IMMUTABLE';
END;
$body$;
ALTER FUNCTION dayu_platform._guard_staged_o08_genesis_origin_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._guard_staged_o08_genesis_origin_v1()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER staged_o08_genesis_origin_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o08_stage.genesis_origin_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_staged_o08_genesis_origin_v1();
CREATE TRIGGER staged_o08_genesis_origin_no_truncate_v1 BEFORE TRUNCATE ON dayu_o08_stage.genesis_origin_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_platform._guard_staged_o08_genesis_origin_v1();
ALTER TABLE dayu_o08_stage.genesis_origin_v1 ENABLE ALWAYS TRIGGER staged_o08_genesis_origin_no_change_v1;
ALTER TABLE dayu_o08_stage.genesis_origin_v1 ENABLE ALWAYS TRIGGER staged_o08_genesis_origin_no_truncate_v1;

-- 检查管理员验证入口及其固定配方、原生工件构造和已发布工件的不可变守卫。
CREATE FUNCTION dayu_platform._assert_staged_o08_genesis_origin_catalog_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('_verify_genesis_components_origin_v1(uuid,uuid,bigint,uuid,text,integer)',
             'f75f705a27b8a8e1dd4afff96d37da792af09441818d8614260482ccb7b76999',true,'v','u',
             'dayu_shadow_bootstrap_publish.genesis_component_ref_v1[]',false),
            ('_read_genesis_recipe_v1(uuid,uuid,bigint,uuid,text,integer)',
             'a6255f3d4f867cdac983149d042a4330ad02aac9d46346ffd91b49431791036e',false,'v','u','record',true),
            ('_expected_genesis_artifact_v1(json,text,text,bytea,integer,timestamptz)',
             'a2a5024b8d0dfbb019763e06b08ac94edb71b6a35bfa2be2b09281decf1caada',false,'i','s',
             'dayu_platform.quant_artifacts',false)
        ) e(signature,body_sha,definer,volatility,parallel,return_type,returns_set)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_shadow_bootstrap_publish.'||e.signature)
        LEFT JOIN pg_language l ON l.oid=p.prolang
        WHERE (p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f' AND l.lanname='plpgsql'
            AND p.prosecdef=e.definer AND p.provolatile::text=e.volatility AND p.proparallel::text=e.parallel
            AND p.prorettype=to_regtype(e.return_type) AND p.proretset=e.returns_set AND p.pronargs=6
            AND NOT (p.proisstrict OR p.proleakproof) AND p.pronargdefaults=0 AND p.provariadic=0
            AND p.proconfig=ARRAY['search_path=pg_catalog','row_security=on','TimeZone=UTC']
            AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=e.body_sha
            AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                            WHERE a.grantee<>p.proowner)) IS NOT TRUE
    ) OR EXISTS (
        SELECT 1 FROM (VALUES
            ('tr_genesis_policy_component_before_v1','_guard_genesis_component_v1()',
             '96f751c16488b1564c3cf45f6627131e0b131d259551023beac1237e2d913983',31),
            ('tr_genesis_policy_components_truncate_v1','_guard_genesis_components_truncate_v1()',
             '74c7ec0b480d5a0fc2b406dad7e08b2f0083ae2f20e4c3d4c57b0d853997544c',34)
        ) e(trigger_name,signature,body_sha,trigger_type)
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
            WHERE t.tgrelid='dayu_platform.quant_artifacts'::regclass AND t.tgname=e.trigger_name
              AND t.tgenabled='A' AND NOT t.tgisinternal AND t.tgtype=e.trigger_type AND t.tgnargs=0
              AND t.tgqual IS NULL AND t.tgattr::text=''
              AND p.oid=to_regprocedure('dayu_shadow_bootstrap_publish.'||e.signature)
              AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=e.body_sha
        )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O08_GENESIS_ORIGIN_CATALOG_DRIFT';
    END IF;
END;
$body$;

-- 等值读取每个原生 Q02 完整元组。回放逐字节比较物理元组和留存元组。
CREATE FUNCTION dayu_platform._derive_staged_o08_genesis_origin_v1(p_origin dayu_o08_stage.genesis_origin_v1)
RETURNS dayu_o08_stage.genesis_origin_v1
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_o08_stage.genesis_origin_v1:=p_origin;
    ref dayu_shadow_bootstrap_publish.genesis_component_ref_v1;
    artifact dayu_platform.quant_artifacts%ROWTYPE;
    payload jsonb:='[]'::jsonb;
    raw_sha text;
    ids uuid[]:=ARRAY[]::uuid[];
    kinds constant text[]:=ARRAY['EXECUTION','FEE','RISK','THRESHOLD','RETURN','BRIEF','BILLING','LIMITS'];
    i integer;
    invalid constant text:='O08_GENESIS_ORIGIN_INVALID';
BEGIN
    IF array_ndims(p_origin.origin_refs) IS DISTINCT FROM 1
       OR array_lower(p_origin.origin_refs,1) IS DISTINCT FROM 1
       OR cardinality(p_origin.origin_refs) IS DISTINCT FROM 8
       OR isfinite(p_origin.captured_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.component_artifacts:=ARRAY[]::dayu_platform.quant_artifacts[];
    expected.component_raw_sha256s:=ARRAY[]::text[];
    FOR i IN 1..8 LOOP
        ref:=p_origin.origin_refs[i];
        IF (ref.ordinal,ref.kind,ref.tenant_id,ref.artifact_version,ref.schema_name,ref.schema_version,ref.state)
           IS DISTINCT FROM (i-1,kinds[i],p_origin.tenant_id,1::bigint,'investment.shadow-policy-component',1,'SEALED')
           OR ref.artifact_id IS NULL OR ref.artifact_id=ANY(ids) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        ids:=array_append(ids,ref.artifact_id);
        SELECT a.* INTO STRICT artifact FROM dayu_platform.quant_artifacts a
        WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256::text,a.schema_name::text,
               a.schema_version,a.state::text,a.producer_receipt_schema_name::text,a.producer_receipt_schema_version,
               a.producer_receipt_sha256::text)
            =(ref.tenant_id,ref.artifact_id,ref.artifact_version,ref.artifact_content_sha256,ref.schema_name,
              ref.schema_version,ref.state,ref.producer_receipt_schema_name,ref.producer_receipt_schema_version,
              ref.producer_receipt_sha256)
          AND a.media_type='application/json' AND a.content_mode='INLINE' AND a.inline_bytes IS NOT NULL
          AND a.resource_reference_bytes IS NULL AND a.row_version=2 AND isfinite(a.sealed_at)
          AND a.created_at=a.sealed_at AND a.sealed_at<=p_origin.captured_at;
        raw_sha:=encode(sha256(artifact.inline_bytes),'hex');
        expected.component_artifacts:=array_append(expected.component_artifacts,artifact);
        expected.component_raw_sha256s:=array_append(expected.component_raw_sha256s,raw_sha);
        payload:=payload||jsonb_build_array(jsonb_build_array(
            to_jsonb(ref),raw_sha,encode(record_send(artifact),'hex')));
    END LOOP;
    expected.origin_sha256:=encode(sha256(convert_to('DAYU_STAGED_O08_GENESIS_ORIGIN_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            p_origin.tenant_id,p_origin.deployment_id,p_origin.manifest_version,p_origin.producer_id,
            p_origin.profile_name,p_origin.profile_version,payload),1)),'hex');
    RETURN expected;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.capture_staged_o08_genesis_origin_v1(
    p_tenant uuid,p_deployment uuid,p_manifest_version bigint,p_producer uuid,p_profile_name text,p_profile_version integer
) RETURNS character(64)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_o08_stage.genesis_origin_v1;
    stored dayu_o08_stage.genesis_origin_v1;
    replay boolean;
BEGIN
    IF SESSION_USER IS DISTINCT FROM 'postgres' OR CURRENT_USER IS DISTINCT FROM 'dayu_platform_function_owner'
       OR p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='O08_GENESIS_ORIGIN_ADMIN_REQUIRED';
    END IF;
    PERFORM dayu_platform._assert_staged_o08_genesis_origin_catalog_v1();
    expected.tenant_id:=p_tenant;
    expected.deployment_id:=p_deployment;
    expected.manifest_version:=p_manifest_version;
    expected.producer_id:=p_producer;
    expected.profile_name:=p_profile_name;
    expected.profile_version:=p_profile_version;
    -- 原读取器自行取得注册范围事务锁，并持有原生 Q02 FOR SHARE。
    expected.origin_refs:=dayu_shadow_bootstrap_publish._verify_genesis_components_origin_v1(
        p_tenant,p_deployment,p_manifest_version,p_producer,p_profile_name,p_profile_version);
    SELECT r.* INTO stored FROM dayu_o08_stage.genesis_origin_v1 r
    WHERE (r.tenant_id,r.deployment_id,r.manifest_version,r.producer_id,r.profile_name,r.profile_version)
        =(p_tenant,p_deployment,p_manifest_version,p_producer,p_profile_name,p_profile_version);
    replay:=FOUND;
    expected.captured_at:=CASE WHEN replay THEN stored.captured_at ELSE clock_timestamp() END;
    expected:=dayu_platform._derive_staged_o08_genesis_origin_v1(expected);
    IF NOT replay THEN
        INSERT INTO dayu_o08_stage.genesis_origin_v1 SELECT (expected).* RETURNING * INTO STRICT stored;
    END IF;
    IF record_send(stored) IS DISTINCT FROM record_send(expected) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O08_GENESIS_ORIGIN_INVALID';
    END IF;
    RETURN stored.origin_sha256;
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o08_genesis_origin_v1(
    p_tenant uuid,p_deployment uuid,p_manifest_version bigint,p_producer uuid,p_profile_name text,p_profile_version integer
) RETURNS TABLE(component_bytes bytea[],origin_refs dayu_shadow_bootstrap_publish.genesis_component_ref_v1[],
    origin_sha256 character(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stored dayu_o08_stage.genesis_origin_v1;
    checked dayu_o08_stage.genesis_origin_v1;
BEGIN
    IF CURRENT_USER IS DISTINCT FROM 'dayu_platform_function_owner'
       OR p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT r.* INTO STRICT stored FROM dayu_o08_stage.genesis_origin_v1 r
    WHERE (r.tenant_id,r.deployment_id,r.manifest_version,r.producer_id,r.profile_name,r.profile_version)
        =(p_tenant,p_deployment,p_manifest_version,p_producer,p_profile_name,p_profile_version);
    PERFORM dayu_platform._assert_staged_o08_genesis_origin_catalog_v1();
    checked:=dayu_platform._derive_staged_o08_genesis_origin_v1(stored);
    IF record_send(stored) IS DISTINCT FROM record_send(checked) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O08_GENESIS_ORIGIN_INVALID';
    END IF;
    component_bytes:=ARRAY(
        SELECT a.inline_bytes FROM unnest(checked.component_artifacts) WITH ORDINALITY a ORDER BY a.ordinality
    );
    origin_refs:=checked.origin_refs;
    origin_sha256:=checked.origin_sha256;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O08_GENESIS_ORIGIN_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o08_genesis_origin_catalog_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._derive_staged_o08_genesis_origin_v1(dayu_o08_stage.genesis_origin_v1)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.capture_staged_o08_genesis_origin_v1(uuid,uuid,bigint,uuid,text,integer)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o08_genesis_origin_v1(uuid,uuid,bigint,uuid,text,integer)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o08_genesis_origin_catalog_v1(),
    dayu_platform._derive_staged_o08_genesis_origin_v1(dayu_o08_stage.genesis_origin_v1),
    dayu_platform.capture_staged_o08_genesis_origin_v1(uuid,uuid,bigint,uuid,text,integer),
    dayu_platform._read_staged_o08_genesis_origin_v1(uuid,uuid,bigint,uuid,text,integer)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $verify$
BEGIN
    PERFORM dayu_platform._assert_staged_o08_genesis_origin_catalog_v1();
END;
$verify$;
