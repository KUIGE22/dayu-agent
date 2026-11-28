-- Scoped O02 publishing for independently reviewed synthetic O08 inputs.
-- The reviewer intake commits the issued source bytes; the publisher owns the
-- actual seal clock. Ordinary O08 reviewer approval follows the Q02 commit.
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O02_O08_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE ROLE dayu_o02_o08_intake_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE dayu_o02_o08_artifact_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_o08_policy_source TO dayu_o02_o08_intake_reviewer,dayu_o02_o08_artifact_writer;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_o02_o08_artifact_writer;

CREATE TABLE dayu_o08_policy_source.publication_intakes_v1 (
    tenant_id uuid NOT NULL REFERENCES dayu_platform.organizations(id),
    intake_id uuid NOT NULL CHECK (intake_id<>'00000000-0000-0000-0000-000000000000'),
    approval jsonb NOT NULL,
    artifacts jsonb NOT NULL,
    policy_scope_sha256 character(64) NOT NULL,
    intake_sha256 character(64) NOT NULL,
    approved_at timestamptz NOT NULL CHECK (isfinite(approved_at)),
    reviewer_oid oid NOT NULL,
    PRIMARY KEY (tenant_id,intake_id),
    UNIQUE (tenant_id,intake_id,intake_sha256),
    UNIQUE (tenant_id,policy_scope_sha256),
    CHECK (octet_length(approval::text) BETWEEN 1 AND 262144),
    CHECK (octet_length(artifacts::text) BETWEEN 1 AND 4194304)
);
ALTER TABLE dayu_o08_policy_source.publication_intakes_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o08_policy_source.publication_intakes_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY o02_o08_intake_owner_read_v1 ON dayu_o08_policy_source.publication_intakes_v1 FOR SELECT
TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY o02_o08_intake_reviewer_insert_v1 ON dayu_o08_policy_source.publication_intakes_v1 FOR INSERT
TO dayu_o02_o08_intake_reviewer WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON TABLE dayu_o08_policy_source.publication_intakes_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
    dayu_platform_function_owner,dayu_o02_o08_artifact_writer,dayu_o02_o08_intake_reviewer;
GRANT SELECT ON TABLE dayu_o08_policy_source.publication_intakes_v1 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,intake_id,approval,artifacts) ON dayu_o08_policy_source.publication_intakes_v1
TO dayu_o02_o08_intake_reviewer;

CREATE TABLE dayu_o08_policy_source.publication_receipts_v1 (
    tenant_id uuid NOT NULL,
    intake_id uuid NOT NULL,
    intake_sha256 character(64) NOT NULL,
    published_at timestamptz NOT NULL CHECK (isfinite(published_at)),
    writer_xid xid8 NOT NULL,
    artifacts dayu_platform.quant_artifacts[] NOT NULL,
    PRIMARY KEY (tenant_id,intake_id),
    FOREIGN KEY (tenant_id,intake_id,intake_sha256)
        REFERENCES dayu_o08_policy_source.publication_intakes_v1(tenant_id,intake_id,intake_sha256) MATCH FULL
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CHECK (cardinality(artifacts) BETWEEN 6 AND 21)
);
ALTER TABLE dayu_o08_policy_source.publication_receipts_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o08_policy_source.publication_receipts_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY o02_o08_receipt_owner_read_v1 ON dayu_o08_policy_source.publication_receipts_v1 FOR SELECT
TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY o02_o08_receipt_owner_insert_v1 ON dayu_o08_policy_source.publication_receipts_v1 FOR INSERT
TO dayu_platform_function_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON TABLE dayu_o08_policy_source.publication_receipts_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
    dayu_platform_function_owner,dayu_o02_o08_artifact_writer,dayu_o02_o08_intake_reviewer;
GRANT SELECT,INSERT ON TABLE dayu_o08_policy_source.publication_receipts_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_o08_policy_source._publication_intake_sha_v1(uuid,uuid,jsonb,jsonb) RETURNS character
LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT encode(sha256(convert_to('DAYU_STAGED_O02_O08_INTAKE_V1','UTF8')||decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array($1,$2,$3,
            (SELECT jsonb_agg((x.value-ARRAY['inline_bytes','producer_receipt_bytes'])||jsonb_build_object(
                'inline_bytes_sha256',encode(sha256(decode(substr(x.value->>'inline_bytes',3),'hex')),'hex'),
                'producer_receipt_bytes_sha256',
                    encode(sha256(decode(substr(x.value->>'producer_receipt_bytes',3),'hex')),'hex'))
                ORDER BY x.ordinality)
             FROM jsonb_array_elements($4) WITH ORDINALITY x)),1)),'hex')::character(64);
$body$;
ALTER FUNCTION dayu_o08_policy_source._publication_intake_sha_v1(uuid,uuid,jsonb,jsonb) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._publication_intake_sha_v1(uuid,uuid,jsonb,jsonb) FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._publication_plan_v1(
    p_tenant uuid,p_approval jsonb,p_artifacts jsonb,p_reviewed_at timestamptz,p_sealed_at timestamptz
) RETURNS dayu_platform.quant_artifacts[]
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
SET TimeZone='UTC' SET DateStyle='ISO, YMD'
AS $body$
DECLARE
    plan dayu_platform.quant_artifacts[]:=ARRAY[]::dayu_platform.quant_artifacts[];
    member dayu_platform.quant_artifacts%ROWTYPE;
    wire jsonb;
    want jsonb;
    identities jsonb;
    reference jsonb;
    i integer:=0;
    approval_keys constant text[]:=ARRAY['tenant_id','policy_snapshot_id','policy_snapshot_version','aggregate_identity',
        'aggregate_raw_sha256','producer_id','producer_profile_binding_sha256','producer_configuration_sha256',
        'direct_sources','policy_sources','unit_instrument_sources','review_id','review_sha256'];
    artifact_keys constant text[]:=ARRAY['tenant_id','artifact_id','artifact_version','artifact_content_sha256','schema_name',
        'schema_version','media_type','content_mode','inline_bytes','resource_reference_bytes','producer_receipt_schema_name',
        'producer_receipt_schema_version','producer_receipt_bytes','producer_receipt_sha256','state','row_version','created_at','sealed_at'];
    invalid constant text:='STAGED_O02_O08_INTAKE_INVALID';
BEGIN
    IF jsonb_typeof(p_approval) IS DISTINCT FROM 'object' OR jsonb_typeof(p_artifacts) IS DISTINCT FROM 'array'
       OR octet_length(p_approval::text)>262144 OR octet_length(p_artifacts::text)>4194304
       OR NOT (p_approval ?& approval_keys) OR (SELECT count(*) FROM jsonb_object_keys(p_approval))<>13
       OR p_approval->>'tenant_id' IS DISTINCT FROM p_tenant::text
       OR (p_approval->>'policy_snapshot_id')::uuid IS NULL
       OR (p_approval->>'policy_snapshot_id')::uuid='00000000-0000-0000-0000-000000000000'
       OR ((p_approval->>'policy_snapshot_version')::bigint>0) IS NOT TRUE
       OR (p_approval->>'producer_id')::uuid IS NULL
       OR (p_approval->>'producer_id')::uuid='00000000-0000-0000-0000-000000000000'
       OR (p_approval->>'review_id')::uuid IS NULL
       OR (p_approval->>'review_id')::uuid='00000000-0000-0000-0000-000000000000'
       OR (p_approval->>'producer_profile_binding_sha256' COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
       OR (p_approval->>'producer_configuration_sha256' COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
       OR (p_approval->>'aggregate_raw_sha256' COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
       OR (p_approval->>'review_sha256' COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
       OR jsonb_typeof(p_approval->'direct_sources') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_approval->'policy_sources') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_approval->'unit_instrument_sources') IS DISTINCT FROM 'array'
       OR jsonb_array_length(p_approval->'direct_sources') IS DISTINCT FROM 4
       OR jsonb_array_length(p_approval->'policy_sources') IS DISTINCT FROM 8
       OR (jsonb_array_length(p_approval->'unit_instrument_sources') BETWEEN 1 AND 16) IS NOT TRUE
       OR jsonb_array_length(p_artifacts) IS DISTINCT FROM 5+jsonb_array_length(p_approval->'unit_instrument_sources')
       OR (isfinite(p_reviewed_at) AND isfinite(p_sealed_at) AND p_reviewed_at<=p_sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    identities:=jsonb_build_array(p_approval->'direct_sources'->2,p_approval->'direct_sources'->3)
        ||(p_approval->'unit_instrument_sources')
        ||jsonb_build_array(p_approval->'direct_sources'->0,p_approval->'direct_sources'->1,
                jsonb_build_object('source',p_approval->'aggregate_identity','inline_bytes_sha256',p_approval->'aggregate_raw_sha256'));
    FOR reference IN SELECT value FROM jsonb_array_elements(identities||(p_approval->'policy_sources')) LOOP
        IF jsonb_typeof(reference) IS DISTINCT FROM 'object' OR (SELECT count(*) FROM jsonb_object_keys(reference))<>2
           OR (reference->>'inline_bytes_sha256' COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
           OR reference->'source'->>'tenant_id' IS DISTINCT FROM p_tenant::text THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428((reference->'source')::json);
    END LOOP;
    IF (SELECT count(DISTINCT ROW(x.value->'source'->>'artifact_id',x.value->'source'->>'artifact_version'))
        FROM jsonb_array_elements(identities||(p_approval->'policy_sources')) x)
        IS DISTINCT FROM (jsonb_array_length(identities)+8)::bigint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR wire IN SELECT value FROM jsonb_array_elements(p_artifacts) LOOP
        want:=identities->i;
        IF jsonb_typeof(wire) IS DISTINCT FROM 'object' OR NOT (wire ?& artifact_keys)
           OR (SELECT count(*) FROM jsonb_object_keys(wire))<>18
           OR left(wire->>'inline_bytes',2) IS DISTINCT FROM chr(92)||'x'
           OR left(wire->>'producer_receipt_bytes',2) IS DISTINCT FROM chr(92)||'x'
           OR (substr(wire->>'inline_bytes',3) COLLATE "C" ~ '^([0-9a-f]{2})+$') IS NOT TRUE
           OR (substr(wire->>'producer_receipt_bytes',3) COLLATE "C" ~ '^([0-9a-f]{2})+$') IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        member:=jsonb_populate_record(NULL::dayu_platform.quant_artifacts,wire);
        IF jsonb_build_object('tenant_id',member.tenant_id,'artifact_id',member.artifact_id,
            'artifact_version',member.artifact_version,'artifact_content_sha256',member.artifact_content_sha256,
            'schema_name',member.schema_name,'schema_version',member.schema_version,'state',member.state,
            'producer_receipt_schema_name',member.producer_receipt_schema_name,
            'producer_receipt_schema_version',member.producer_receipt_schema_version,
            'producer_receipt_sha256',member.producer_receipt_sha256) IS DISTINCT FROM want->'source'
           OR (member.media_type,member.content_mode,member.state,member.row_version,member.schema_version)
                IS DISTINCT FROM ('application/json','INLINE','SEALED',2::bigint,1)
           OR member.resource_reference_bytes IS NOT NULL
           OR (octet_length(member.inline_bytes) BETWEEN 1 AND 131072 AND
               octet_length(member.producer_receipt_bytes) BETWEEN 1 AND 131072) IS NOT TRUE
           OR encode(sha256(member.inline_bytes),'hex') IS DISTINCT FROM want->>'inline_bytes_sha256'
           OR encode(sha256(member.producer_receipt_bytes),'hex') IS DISTINCT FROM member.producer_receipt_sha256::text
           OR (isfinite(member.created_at) AND member.created_at=member.sealed_at AND member.created_at<=p_reviewed_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        member.sealed_at:=p_sealed_at;
        plan:=array_append(plan,member);
        i:=i+1;
    END LOOP;
    RETURN plan;
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._publication_plan_v1(uuid,jsonb,jsonb,timestamptz,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._publication_plan_v1(uuid,jsonb,jsonb,timestamptz,timestamptz) FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._guard_publication_intake_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O02_O08_INTAKE_IMMUTABLE';
    END IF;
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
           WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
             AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
             AND m.roleid='dayu_o02_o08_intake_reviewer'::regrole
             AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
             AND NOT EXISTS (SELECT 1 FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O02_O08_INTAKE_REVIEW_DENIED';
    END IF;
    NEW.approved_at:=clock_timestamp();
    PERFORM dayu_o08_policy_source._publication_plan_v1(
        NEW.tenant_id,NEW.approval,NEW.artifacts,NEW.approved_at,NEW.approved_at);
    NEW.policy_scope_sha256:=dayu_platform._staged_o08_policy_scope_v1(NEW.tenant_id,
        (NEW.approval->>'policy_snapshot_id')::uuid,(NEW.approval->>'policy_snapshot_version')::bigint);
    NEW.intake_sha256:=dayu_o08_policy_source._publication_intake_sha_v1(
        NEW.tenant_id,NEW.intake_id,NEW.approval,NEW.artifacts);
    NEW.reviewer_oid:=SESSION_USER::regrole::oid;
    RETURN NEW;
END;
$body$;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._guard_publication_intake_v1() FROM PUBLIC;
CREATE TRIGGER o02_o08_intake_insert_v1 BEFORE INSERT ON dayu_o08_policy_source.publication_intakes_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_o08_policy_source._guard_publication_intake_v1();
CREATE TRIGGER o02_o08_intake_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o08_policy_source.publication_intakes_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_o08_policy_source._guard_publication_intake_v1();
CREATE TRIGGER o02_o08_intake_no_truncate_v1 BEFORE TRUNCATE ON dayu_o08_policy_source.publication_intakes_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_o08_policy_source._guard_publication_intake_v1();
CREATE TRIGGER o02_o08_receipt_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o08_policy_source.publication_receipts_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_o08_policy_source._guard_publication_intake_v1();
CREATE TRIGGER o02_o08_receipt_no_truncate_v1 BEFORE TRUNCATE ON dayu_o08_policy_source.publication_receipts_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_o08_policy_source._guard_publication_intake_v1();
ALTER TABLE dayu_o08_policy_source.publication_intakes_v1 ENABLE ALWAYS TRIGGER o02_o08_intake_insert_v1;
ALTER TABLE dayu_o08_policy_source.publication_intakes_v1 ENABLE ALWAYS TRIGGER o02_o08_intake_no_change_v1;
ALTER TABLE dayu_o08_policy_source.publication_intakes_v1 ENABLE ALWAYS TRIGGER o02_o08_intake_no_truncate_v1;
ALTER TABLE dayu_o08_policy_source.publication_receipts_v1 ENABLE ALWAYS TRIGGER o02_o08_receipt_no_change_v1;
ALTER TABLE dayu_o08_policy_source.publication_receipts_v1 ENABLE ALWAYS TRIGGER o02_o08_receipt_no_truncate_v1;

-- Reuse the exact O08 physical verifier with the separately reviewed O02
-- intake in place of the later, persisted O08 approval. The normal reader
-- and the global retained walkers stay byte-identical.
DO $derive$
DECLARE
    original text;
    read_approval constant text:=$lookup$    SELECT a.* INTO approval FROM dayu_o08_policy_source.approvals_v1 a
    WHERE (a.tenant_id,a.policy_scope_sha256)=(p_tenant,p_policy_scope_sha);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O08_POLICY_SOURCE_APPROVAL_UNAVAILABLE';
    END IF;$lookup$;
    bind_approval constant text:=$bind$    approval:=p_intake_approval;
    IF (approval.tenant_id,approval.policy_scope_sha256) IS DISTINCT FROM (p_tenant,p_policy_scope_sha) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;$bind$;
BEGIN
    SELECT p.prosrc INTO STRICT original FROM pg_proc p
    WHERE p.oid=to_regprocedure('dayu_platform._read_staged_o08_policy_source_v1(uuid,uuid,bigint,character,character)')
      AND p.proowner='dayu_platform_function_owner'::regrole AND NOT p.prosecdef AND p.provolatile='s'
      AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
            '407eef82d6660a5c705e08de6f37d1cf52b6ccc27af0a1579664ebfd6b5eff9a';
    IF cardinality(string_to_array(original,read_approval)) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O02_O08_SOURCE_CATALOG_INVALID';
    END IF;
    EXECUTE format('CREATE FUNCTION dayu_o08_policy_source._verify_published_sources_v1(
        p_tenant uuid,p_artifact uuid,p_artifact_version bigint,p_content_sha character,p_policy_scope_sha character,
        p_intake_approval dayu_o08_policy_source.approvals_v1
    ) RETURNS TABLE(policy_bytes bytea,aggregate_identity json,producer_receipt_sha256 character,direct_sources json,policy_sources json)
    LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L',
        replace(original,read_approval,bind_approval));
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O02_O08_SOURCE_CATALOG_INVALID';
END;
$derive$;
ALTER FUNCTION dayu_o08_policy_source._verify_published_sources_v1(
    uuid,uuid,bigint,character,character,dayu_o08_policy_source.approvals_v1) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._verify_published_sources_v1(
    uuid,uuid,bigint,character,character,dayu_o08_policy_source.approvals_v1) FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._assert_native_q02_guard_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF NOT row_security_active('dayu_platform.quant_artifacts'::regclass) OR NOT EXISTS (
        SELECT 1 FROM pg_trigger t JOIN pg_proc f ON f.oid=t.tgfoid
        WHERE t.tgrelid='dayu_platform.quant_artifacts'::regclass AND t.tgname='tr_q002_storage_v1'
          AND t.tgenabled='A' AND t.tgtype=27 AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
          AND t.tgqual IS NULL AND t.tgnargs=0
          AND f.oid=to_regprocedure('dayu_platform.guard_q002_storage_v1()')
          AND f.proowner='dayu_platform_function_owner'::regrole AND f.prosecdef AND f.provolatile='v'
          AND f.prorettype='trigger'::regtype
          AND f.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
          AND encode(sha256(convert_to(f.prosrc,'UTF8')),'hex')
              ='0de017806a18307112e9b1a9a4d27a19561acf3ba252ba1114afd787ffb97c1f'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O02_O08_NATIVE_Q02_GUARD_UNAVAILABLE';
    END IF;
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._assert_native_q02_guard_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._assert_native_q02_guard_v1() FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._publication_has_artifact_v1(
    p_tenant uuid,p_artifact uuid,p_version bigint,p_schema text,p_content_sha character
) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT p_tenant::text=current_setting('app.tenant_id',true) AND EXISTS (
        SELECT 1 FROM dayu_o08_policy_source.publication_receipts_v1 r
        CROSS JOIN LATERAL unnest(r.artifacts) a
        WHERE (r.tenant_id,r.writer_xid)=(p_tenant,pg_current_xact_id_if_assigned())
          AND (a.tenant_id,a.artifact_id,a.artifact_version,a.schema_name,a.artifact_content_sha256)
              =(p_tenant,p_artifact,p_version,p_schema,p_content_sha));
$body$;
ALTER FUNCTION dayu_o08_policy_source._publication_has_artifact_v1(uuid,uuid,bigint,text,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._publication_has_artifact_v1(uuid,uuid,bigint,text,character) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_o08_policy_source._publication_has_artifact_v1(uuid,uuid,bigint,text,character)
TO dayu_o02_o08_artifact_writer;

CREATE POLICY o02_o08_q02_writer_select_v1 ON dayu_platform.quant_artifacts FOR SELECT TO dayu_o02_o08_artifact_writer
USING (dayu_o08_policy_source._publication_has_artifact_v1(
    tenant_id,artifact_id,artifact_version,schema_name,artifact_content_sha256));
CREATE POLICY o02_o08_q02_writer_insert_v1 ON dayu_platform.quant_artifacts FOR INSERT TO dayu_o02_o08_artifact_writer
WITH CHECK (state='CREATED' AND row_version=0 AND sealed_at IS NULL
    AND dayu_o08_policy_source._publication_has_artifact_v1(
        tenant_id,artifact_id,artifact_version,schema_name,artifact_content_sha256));
CREATE POLICY o02_o08_q02_writer_update_v1 ON dayu_platform.quant_artifacts FOR UPDATE TO dayu_o02_o08_artifact_writer
USING (state IN ('CREATED','VERIFIED') AND dayu_o08_policy_source._publication_has_artifact_v1(
    tenant_id,artifact_id,artifact_version,schema_name,artifact_content_sha256))
WITH CHECK (state IN ('VERIFIED','SEALED') AND dayu_o08_policy_source._publication_has_artifact_v1(
    tenant_id,artifact_id,artifact_version,schema_name,artifact_content_sha256));
GRANT SELECT ON dayu_platform.quant_artifacts TO dayu_o02_o08_artifact_writer;
GRANT INSERT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
    media_type,content_mode,inline_bytes,resource_reference_bytes,producer_receipt_schema_name,producer_receipt_schema_version,
    producer_receipt_bytes,producer_receipt_sha256,state,row_version,created_at,sealed_at),
    UPDATE (state,row_version,sealed_at) ON dayu_platform.quant_artifacts TO dayu_o02_o08_artifact_writer;

CREATE FUNCTION dayu_o08_policy_source._write_publication_member_v1(p_final dayu_platform.quant_artifacts)
RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    planned dayu_platform.quant_artifacts%ROWTYPE:=p_final;
    stored dayu_platform.quant_artifacts%ROWTYPE;
    invalid constant text:='STAGED_O02_O08_Q02_PHYSICAL_INVALID';
BEGIN
    planned.state:='CREATED';
    planned.row_version:=0;
    planned.sealed_at:=NULL;
    INSERT INTO dayu_platform.quant_artifacts SELECT (planned).* RETURNING * INTO STRICT stored;
    IF stored IS DISTINCT FROM planned THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    planned.state:='VERIFIED';
    planned.row_version:=1;
    UPDATE dayu_platform.quant_artifacts a SET state=planned.state,row_version=planned.row_version
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.state,a.row_version)
        =(planned.tenant_id,planned.artifact_id,planned.artifact_version,'CREATED',0)
    RETURNING a.* INTO STRICT stored;
    IF stored IS DISTINCT FROM planned THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    UPDATE dayu_platform.quant_artifacts a SET state=p_final.state,row_version=p_final.row_version,sealed_at=p_final.sealed_at
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.state,a.row_version)
        =(p_final.tenant_id,p_final.artifact_id,p_final.artifact_version,'VERIFIED',1)
    RETURNING a.* INTO STRICT stored;
    IF stored IS DISTINCT FROM p_final THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O02_O08_PUBLICATION_RETRY';
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._write_publication_member_v1(dayu_platform.quant_artifacts)
    OWNER TO dayu_o02_o08_artifact_writer;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._write_publication_member_v1(dayu_platform.quant_artifacts) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_o08_policy_source._write_publication_member_v1(dayu_platform.quant_artifacts)
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_o08_policy_source._assert_publication_rows_v1(
    p_receipt dayu_o08_policy_source.publication_receipts_v1
) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.quant_artifacts%ROWTYPE;
    observed dayu_platform.quant_artifacts%ROWTYPE;
    invalid constant text:='STAGED_O02_O08_PUBLICATION_INCOMPLETE';
BEGIN
    FOREACH expected IN ARRAY p_receipt.artifacts LOOP
        SELECT a.* INTO STRICT observed FROM dayu_platform.quant_artifacts a
        WHERE (a.tenant_id,a.artifact_id,a.artifact_version)=(expected.tenant_id,expected.artifact_id,expected.artifact_version);
        IF observed IS DISTINCT FROM expected OR expected.tenant_id IS DISTINCT FROM p_receipt.tenant_id
           OR (observed.state,observed.row_version,observed.sealed_at)
                IS DISTINCT FROM ('SEALED',2::bigint,p_receipt.published_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._assert_publication_rows_v1(dayu_o08_policy_source.publication_receipts_v1)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._assert_publication_rows_v1(dayu_o08_policy_source.publication_receipts_v1)
    FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._check_publication_receipt_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    intake dayu_o08_policy_source.publication_intakes_v1%ROWTYPE;
BEGIN
    SELECT r.* INTO STRICT intake FROM dayu_o08_policy_source.publication_intakes_v1 r
    WHERE (r.tenant_id,r.intake_id,r.intake_sha256)=(NEW.tenant_id,NEW.intake_id,NEW.intake_sha256);
    IF NEW.writer_xid IS DISTINCT FROM pg_current_xact_id_if_assigned() OR
       NEW.artifacts IS DISTINCT FROM dayu_o08_policy_source._publication_plan_v1(
           intake.tenant_id,intake.approval,intake.artifacts,intake.approved_at,NEW.published_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O02_O08_PUBLICATION_INCOMPLETE';
    END IF;
    PERFORM dayu_o08_policy_source._assert_publication_rows_v1(NEW);
    RETURN NULL;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O02_O08_PUBLICATION_INCOMPLETE';
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._check_publication_receipt_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._check_publication_receipt_v1() FROM PUBLIC;
CREATE CONSTRAINT TRIGGER ct_o02_o08_complete_publication_v1 AFTER INSERT
    ON dayu_o08_policy_source.publication_receipts_v1 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION dayu_o08_policy_source._check_publication_receipt_v1();
ALTER TABLE dayu_o08_policy_source.publication_receipts_v1 ENABLE ALWAYS TRIGGER ct_o02_o08_complete_publication_v1;

CREATE FUNCTION dayu_platform.publish_staged_o08_policy_artifacts_v1(
    p_tenant uuid,p_intake uuid,p_intake_sha character
) RETURNS SETOF dayu_platform.quant_artifacts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    intake dayu_o08_policy_source.publication_intakes_v1%ROWTYPE;
    receipt dayu_o08_policy_source.publication_receipts_v1%ROWTYPE;
    approval dayu_o08_policy_source.approvals_v1%ROWTYPE;
    planned dayu_platform.quant_artifacts[];
    member dayu_platform.quant_artifacts%ROWTYPE;
    aggregate dayu_platform.quant_artifacts%ROWTYPE;
    fresh boolean;
    stamp timestamptz;
    invalid constant text:='STAGED_O02_O08_INTAKE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED'; END IF;
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O02_O08_REQUIRES_READ_COMMITTED';
    END IF;
    PERFORM dayu_o08_policy_source._assert_native_q02_guard_v1();
    SELECT r.* INTO intake FROM dayu_o08_policy_source.publication_intakes_v1 r
    WHERE (r.tenant_id,r.intake_id)=(p_tenant,p_intake);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O02_O08_INTAKE_UNAVAILABLE'; END IF;
    IF intake.intake_sha256 IS DISTINCT FROM p_intake_sha
       OR intake.intake_sha256 IS DISTINCT FROM dayu_o08_policy_source._publication_intake_sha_v1(
           p_tenant,p_intake,intake.approval,intake.artifacts)
       OR intake.policy_scope_sha256 IS DISTINCT FROM dayu_platform._staged_o08_policy_scope_v1(
           p_tenant,(intake.approval->>'policy_snapshot_id')::uuid,(intake.approval->>'policy_snapshot_version')::bigint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF NOT pg_try_advisory_xact_lock(hashtextextended(intake.policy_scope_sha256::text,0)) THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O02_O08_PUBLICATION_RETRY';
    END IF;
    SELECT r.* INTO receipt FROM dayu_o08_policy_source.publication_receipts_v1 r
    WHERE (r.tenant_id,r.intake_id)=(p_tenant,p_intake);
    fresh:=NOT FOUND;
    stamp:=CASE WHEN fresh THEN clock_timestamp() ELSE receipt.published_at END;
    planned:=dayu_o08_policy_source._publication_plan_v1(p_tenant,intake.approval,intake.artifacts,intake.approved_at,stamp);
    IF fresh THEN
        IF EXISTS (
            SELECT 1 FROM unnest(planned) item JOIN dayu_platform.quant_artifacts a USING (tenant_id,artifact_id,artifact_version)
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='STAGED_O02_O08_ARTIFACT_CONFLICT';
        END IF;
        SET CONSTRAINTS dayu_o08_policy_source.ct_o02_o08_complete_publication_v1 DEFERRED;
        SET CONSTRAINTS dayu_platform.ct_genesis_policy_components_final_v1 DEFERRED;
        INSERT INTO dayu_o08_policy_source.publication_receipts_v1
            (tenant_id,intake_id,intake_sha256,published_at,writer_xid,artifacts)
        VALUES (p_tenant,p_intake,p_intake_sha,stamp,pg_current_xact_id(),planned)
        RETURNING * INTO STRICT receipt;
        FOREACH member IN ARRAY planned LOOP
            PERFORM dayu_o08_policy_source._write_publication_member_v1(member);
        END LOOP;
        -- Run the original deferred guard under the existing owner, which can resolve its private type.
        SET CONSTRAINTS dayu_platform.ct_genesis_policy_components_final_v1 IMMEDIATE;
        SET CONSTRAINTS dayu_platform.ct_genesis_policy_components_final_v1 DEFERRED;
    ELSIF (receipt.intake_sha256,receipt.artifacts) IS DISTINCT FROM (p_intake_sha,planned) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O02_O08_PUBLICATION_INCOMPLETE';
    END IF;
    PERFORM dayu_o08_policy_source._assert_publication_rows_v1(receipt);
    approval:=jsonb_populate_record(NULL::dayu_o08_policy_source.approvals_v1,intake.approval);
    approval.policy_scope_sha256:=intake.policy_scope_sha256;
    approval.approved_at:=stamp;
    aggregate:=planned[cardinality(planned)];
    PERFORM 1 FROM dayu_o08_policy_source._verify_published_sources_v1(
        p_tenant,aggregate.artifact_id,aggregate.artifact_version,aggregate.artifact_content_sha256,
        intake.policy_scope_sha256,approval);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    FOREACH member IN ARRAY receipt.artifacts LOOP
        RETURN NEXT member;
    END LOOP;
    RETURN;
END;
$body$;
ALTER FUNCTION dayu_platform.publish_staged_o08_policy_artifacts_v1(uuid,uuid,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.publish_staged_o08_policy_artifacts_v1(uuid,uuid,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_o02_o08_artifact_writer,dayu_o02_o08_intake_reviewer,
        dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.publish_staged_o08_policy_artifacts_v1(uuid,uuid,character)
TO dayu_platform_system_executor;
