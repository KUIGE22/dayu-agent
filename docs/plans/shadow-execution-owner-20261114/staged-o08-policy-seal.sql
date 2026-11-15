-- 隔离 O08。候选只消费独立审核的聚合 Q02 与 Genesis8 原生来源见证。
CREATE TABLE dayu_o08_policy_source.seal_receipts_v1 (
    tenant_id uuid NOT NULL,
    policy_snapshot_id uuid NOT NULL,
    policy_snapshot_version bigint NOT NULL,
    policy_snapshot_sha256 character(64) NOT NULL,
    aggregate_artifact_id uuid NOT NULL,
    aggregate_artifact_version bigint NOT NULL,
    aggregate_content_sha256 character(64) NOT NULL,
    aggregate_receipt_sha256 character(64) NOT NULL,
    genesis_origin_sha256 character(64) NOT NULL,
    sealed_policy dayu_platform.quant_policy_snapshots NOT NULL,
    PRIMARY KEY (tenant_id,policy_snapshot_id,policy_snapshot_version),
    FOREIGN KEY (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        REFERENCES dayu_platform.quant_policy_snapshots
            (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256) MATCH FULL,
    FOREIGN KEY (tenant_id,aggregate_artifact_id,aggregate_artifact_version,aggregate_content_sha256)
        REFERENCES dayu_platform.quant_artifacts
            (tenant_id,artifact_id,artifact_version,artifact_content_sha256) MATCH FULL
);
ALTER TABLE dayu_o08_policy_source.seal_receipts_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o08_policy_source.seal_receipts_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_o08_seal_owner_v1 ON dayu_o08_policy_source.seal_receipts_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_o08_policy_source.seal_receipts_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_o08_policy_source.seal_receipts_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._staged_o08_seal_immutable_v1() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $body$
BEGIN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O08_SEAL_IMMUTABLE';
END;
$body$;
ALTER FUNCTION dayu_platform._staged_o08_seal_immutable_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o08_seal_immutable_v1()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER staged_o08_seal_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o08_policy_source.seal_receipts_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._staged_o08_seal_immutable_v1();
CREATE TRIGGER staged_o08_seal_no_truncate_v1 BEFORE TRUNCATE ON dayu_o08_policy_source.seal_receipts_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_platform._staged_o08_seal_immutable_v1();
ALTER TABLE dayu_o08_policy_source.seal_receipts_v1 ENABLE ALWAYS TRIGGER staged_o08_seal_no_change_v1;
ALTER TABLE dayu_o08_policy_source.seal_receipts_v1 ENABLE ALWAYS TRIGGER staged_o08_seal_no_truncate_v1;

CREATE FUNCTION dayu_platform.seal_staged_execution_policy_snapshot_v1(
    p_tenant uuid,p_policy uuid,p_policy_version bigint,p_artifact uuid,p_artifact_version bigint,
    p_artifact_sha character(64),p_deployment uuid,p_manifest_version bigint,p_genesis_producer uuid,
    p_genesis_profile text,p_genesis_profile_version integer
) RETURNS dayu_platform.quant_policy_snapshots
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    scope_sha character(64);
    approval record;
    origin record;
    component_refs jsonb;
    document json;
    retained dayu_o08_policy_source.seal_receipts_v1%ROWTYPE;
    existing dayu_platform.quant_policy_snapshots%ROWTYPE;
    draft dayu_platform.quant_policy_snapshots%ROWTYPE;
    expected dayu_platform.quant_policy_snapshots%ROWTYPE;
    written dayu_platform.quant_policy_snapshots%ROWTYPE;
    replay boolean;
    stamp timestamptz;
    invalid constant text:='STAGED_O08_POLICY_SEAL_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role')<>'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O08_POLICY_SEAL_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O08_POLICY_SEAL_REQUIRES_REPEATABLE_READ';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger t JOIN pg_proc f ON f.oid=t.tgfoid
        WHERE t.tgrelid='dayu_platform.quant_policy_snapshots'::regclass
          AND t.tgname='tr_q009_storage_v1' AND t.tgtype=27 AND t.tgenabled IN ('O','A')
          AND NOT t.tgisinternal AND t.tgqual IS NULL AND t.tgnargs=0
          AND f.oid=to_regprocedure('dayu_platform.guard_q009_storage_v1()')
          AND f.proowner='dayu_platform_function_owner'::regrole AND f.prosecdef
          AND f.prorettype='trigger'::regtype AND f.provolatile='v'
          AND f.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
          AND encode(sha256(convert_to(f.prosrc,'UTF8')),'hex')
              ='a154918897b7af5976108d395bfb0fa8e47bb89f228a6260001987e973dc1c0a'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O08_POLICY_GUARD_UNAVAILABLE';
    END IF;
    scope_sha:=dayu_platform._staged_o08_policy_scope_v1(p_tenant,p_policy,p_policy_version);
    IF scope_sha IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF NOT pg_try_advisory_xact_lock(hashtextextended(scope_sha::text,0)) THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O08_POLICY_SEAL_RETRY';
    END IF;

    SELECT r.* INTO retained FROM dayu_o08_policy_source.seal_receipts_v1 r
    WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version)=(p_tenant,p_policy,p_policy_version);
    replay:=FOUND;
    IF replay AND (retained.aggregate_artifact_id,retained.aggregate_artifact_version,retained.aggregate_content_sha256)
        IS DISTINCT FROM (p_artifact,p_artifact_version,p_artifact_sha) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='STAGED_O08_POLICY_SOURCE_CONFLICT';
    END IF;

    SELECT s.* INTO STRICT approval FROM dayu_platform._read_staged_o08_policy_source_v1(
        p_tenant,p_artifact,p_artifact_version,p_artifact_sha,scope_sha) s;
    SELECT g.* INTO STRICT origin FROM dayu_platform._read_staged_o08_genesis_origin_v1(
        p_tenant,p_deployment,p_manifest_version,p_genesis_producer,p_genesis_profile,p_genesis_profile_version) g;
    SELECT jsonb_agg((to_jsonb(g)-'kind')||jsonb_build_object('role','POLICY_SOURCE','ordinal',g.ordinal+4)
                       ORDER BY g.ordinal)
    INTO component_refs FROM unnest(origin.origin_refs::dayu_shadow_bootstrap_publish.genesis_component_ref_v1[]) g;
    IF cardinality(origin.component_bytes::bytea[]) IS DISTINCT FROM 8
       OR approval.policy_sources::jsonb IS DISTINCT FROM component_refs THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF replay AND (retained.aggregate_receipt_sha256,retained.genesis_origin_sha256)
        IS DISTINCT FROM (approval.producer_receipt_sha256,origin.origin_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='STAGED_O08_POLICY_SOURCE_CONFLICT';
    END IF;

    document:=dayu_platform.parse_pg_retained_canonical_document_v1(approval.policy_bytes);
    PERFORM dayu_platform._m1_new_policy_semantic_match_candidate_v1(
        p_tenant,p_policy,p_policy_version,origin.component_bytes,approval.policy_bytes);
    stamp:=CASE WHEN replay THEN (retained.sealed_policy).created_at ELSE clock_timestamp() END;
    IF NOT isfinite(stamp) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    draft:=jsonb_populate_record(NULL::dayu_platform.quant_policy_snapshots,document::jsonb||jsonb_build_object(
        'tenant_id',p_tenant,'policy_snapshot_id',p_policy,'policy_snapshot_version',p_policy_version,
        'policy_snapshot_sha256',dayu_platform._m1_new_policy_semantic_digest_candidate_v1(
            p_tenant,p_policy,p_policy_version,origin.component_bytes),
        'policy_bytes',approval.policy_bytes,'currency',document->'currency_unit'->>'currency',
        'state','DRAFT','row_version',0,'created_at',stamp,'sealed_at',NULL));
    expected:=draft;
    expected.state:='SEALED';
    expected.row_version:=1;
    expected.sealed_at:=stamp;
    PERFORM dayu_platform.fee_policy_projection_json_v1(expected);

    SELECT p.* INTO existing FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version)=(p_tenant,p_policy,p_policy_version);
    IF replay THEN
        IF NOT FOUND OR existing IS DISTINCT FROM expected OR retained.sealed_policy IS DISTINCT FROM expected
           OR retained.policy_snapshot_sha256 IS DISTINCT FROM expected.policy_snapshot_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN existing;
    END IF;
    IF FOUND THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='STAGED_O08_POLICY_SOURCE_CONFLICT'; END IF;

    INSERT INTO dayu_platform.quant_policy_snapshots SELECT (draft).*
    ON CONFLICT (tenant_id,policy_snapshot_id,policy_snapshot_version) DO NOTHING
    RETURNING * INTO written;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O08_POLICY_SEAL_RETRY'; END IF;
    IF written IS DISTINCT FROM draft THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    UPDATE dayu_platform.quant_policy_snapshots p
    SET state=expected.state,row_version=expected.row_version,sealed_at=expected.sealed_at
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version)=(p_tenant,p_policy,p_policy_version)
      AND p IS NOT DISTINCT FROM draft
    RETURNING p.* INTO STRICT written;
    IF written IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_o08_policy_source.seal_receipts_v1 VALUES (
        p_tenant,p_policy,p_policy_version,expected.policy_snapshot_sha256,p_artifact,p_artifact_version,p_artifact_sha,
        approval.producer_receipt_sha256,origin.origin_sha256,written);
    RETURN written;
EXCEPTION
    WHEN lock_not_available OR serialization_failure THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O08_POLICY_SEAL_RETRY';
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform.seal_staged_execution_policy_snapshot_v1(
    uuid,uuid,bigint,uuid,bigint,character,uuid,bigint,uuid,text,integer) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.seal_staged_execution_policy_snapshot_v1(
    uuid,uuid,bigint,uuid,bigint,character,uuid,bigint,uuid,text,integer)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.seal_staged_execution_policy_snapshot_v1(
    uuid,uuid,bigint,uuid,bigint,character,uuid,bigint,uuid,text,integer) TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,sealed_at) ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
