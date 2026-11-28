-- Staged evaluation authority. The original Q09 threshold envelope describes
-- brief-rule selectors; it does not itself authorize confidence bucket bounds.
-- Provision this separate immutable approval only from an independent review.
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_CONFIDENCE_INSTALL_DENIED';
    END IF;
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform._rr_t_executionpolicypayloadv1_416b918a(json)',
             '2b57f74adc1063a8bfa4b6caae6da6f2bfbe77daf624bed8c01bc3780944be96',true),
            ('dayu_platform.check_pg_retained_nested_closed_document_v1(json,json)',
             'afb3a395db924a38530dab87d33e4768f3f0d259e73d9f9e4c1db08598241646',true),
            ('dayu_platform._rr_t_shadow_threshold_policy_body_v1(json)',
             '6773647412ef0a058efe4aad3a8334ea7d4a33a089c46146cf571968f2b439c9',true),
            ('dayu_platform._m1_new_threshold_semantic_digest_candidate_v1(bytea)',
             'b47ed09b67e9f14aaaea6f1edb7bd469c0496b69435284dae547e58409dbde36',false)
        ) expected(signature,body_sha,is_definer)
        LEFT JOIN pg_catalog.pg_proc p ON p.oid=to_regprocedure(expected.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole
          OR p.provolatile<>'i' OR p.prosecdef<>expected.is_definer OR p.prokind<>'f'
          OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM expected.body_sha
          OR NOT (p.proconfig @> ARRAY['search_path=pg_catalog, dayu_platform','row_security=on'])
          OR has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
          OR has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
          OR has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_CONFIDENCE_Q09_VALIDATOR_UNAVAILABLE';
    END IF;
END;
$install$;

CREATE TABLE dayu_platform.staged_confidence_partition_approvals_v1 (
    tenant_id uuid NOT NULL,
    policy_snapshot_id uuid NOT NULL,
    policy_snapshot_version bigint NOT NULL,
    policy_snapshot_sha256 char(64) NOT NULL,
    threshold_policy_version bigint NOT NULL CHECK (threshold_policy_version>0),
    threshold_policy_sha256 char(64) NOT NULL CHECK (threshold_policy_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    policy_bytes_sha256 char(64) NOT NULL CHECK (policy_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    partition_bytes bytea NOT NULL CHECK (octet_length(partition_bytes) BETWEEN 1 AND 131072),
    partition_sha256 char(64) NOT NULL CHECK (partition_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,policy_snapshot_id,policy_snapshot_version),
    FOREIGN KEY (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        REFERENCES dayu_platform.quant_policy_snapshots (
            tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_confidence_partition_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_confidence_partition_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_confidence_partition_tenant_read_v1
ON dayu_platform.staged_confidence_partition_approvals_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_confidence_partition_approvals_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_confidence_partition_approvals_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._stage_confidence_partition_parent_v1(
    p_tenant uuid,p_policy uuid,p_version bigint,p_policy_sha char(64),
    p_threshold_version bigint,p_threshold_sha char(64)
) RETURNS char(64)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    parent record;
    doc json;
    threshold_envelope json;
    threshold_bytes bytea;
    threshold_doc json;
    invalid constant text:='CALIBRATION_CONFIDENCE_Q09_INVALID';
BEGIN
    SELECT p.policy_bytes,p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,
           p.return_window_seconds,p.return_anchor_kind,p.return_anchor_timezone,p.brief_policy_version,
           p.brief_policy_sha256,p.billing_limitation_mode
    INTO STRICT parent
    FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_tenant,p_policy,p_version,p_policy_sha)
      AND p.state='SEALED' AND p.sealed_at IS NOT NULL
      AND (p.threshold_policy_version,p.threshold_policy_sha256)=(p_threshold_version,p_threshold_sha)
    FOR SHARE NOWAIT;
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(parent.policy_bytes);
    PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(doc);
    IF (doc->'header'->>'tenant_id') COLLATE "C" IS DISTINCT FROM p_tenant::text COLLATE "C"
       OR (doc->'header'->'schema')::jsonb IS DISTINCT FROM
          '{"schema_name":"investment.execution-policy-input","schema_version":1}'::jsonb
       OR (to_jsonb(parent)-'policy_bytes') IS DISTINCT FROM (
            SELECT jsonb_object_agg(field.key,field.value) FROM jsonb_each(doc::jsonb) field
            WHERE (to_jsonb(parent)-'policy_bytes') ? field.key
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    threshold_envelope:=doc->'threshold_policy';
    IF (threshold_envelope->'schema')::jsonb IS DISTINCT FROM
        '{"schema_name":"investment.shadow-threshold-policy","schema_version":1}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- The original full34 validation already checks canonical base64, nested
    -- raw SHA/length, declared schema and exact frozen threshold grammar.
    threshold_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(threshold_envelope->>'canonical_bytes_base64');
    threshold_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(threshold_bytes);
    IF (threshold_doc->>'threshold_policy_version')::bigint IS DISTINCT FROM p_threshold_version
       OR dayu_platform._m1_new_threshold_semantic_digest_candidate_v1(threshold_bytes) COLLATE "C"
            IS DISTINCT FROM p_threshold_sha::text COLLATE "C" THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN encode(sha256(parent.policy_bytes),'hex');
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._decode_confidence_partition_v1(p_bytes bytea)
RETURNS TABLE(bucket_ordinal integer,confidence_lower_ppm integer,confidence_upper_ppm integer,bucket_midpoint_ppm integer)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    doc json;
    member json;
    preceding_upper integer:=0;
    next_ordinal integer:=0;
    invalid constant text:='CALIBRATION_CONFIDENCE_PARTITION_INVALID';
BEGIN
    IF p_bytes IS NULL OR octet_length(p_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(p_bytes);
    IF json_typeof(doc) IS DISTINCT FROM 'object'
       OR (doc::jsonb-'buckets') IS DISTINCT FROM
          '{"schema_name":"investment.staged-calibration-confidence-partition","schema_version":1}'::jsonb
       OR json_typeof(doc->'buckets') IS DISTINCT FROM 'array'
       OR json_array_length(doc->'buckets')=0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR member IN SELECT value FROM json_array_elements(doc->'buckets') LOOP
        IF json_typeof(member) IS DISTINCT FROM 'object'
           OR (member::jsonb-'lower_ppm'-'upper_ppm') IS DISTINCT FROM '{}'::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._rr_t_ppm_f4856324(member->'lower_ppm');
        PERFORM dayu_platform._rr_t_ppm_f4856324(member->'upper_ppm');
        confidence_lower_ppm:=(member->>'lower_ppm')::integer;
        confidence_upper_ppm:=(member->>'upper_ppm')::integer;
        IF confidence_lower_ppm<>preceding_upper OR confidence_upper_ppm<=confidence_lower_ppm THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        bucket_ordinal:=next_ordinal;
        bucket_midpoint_ppm:=(confidence_lower_ppm+confidence_upper_ppm)/2;
        RETURN NEXT;
        preceding_upper:=confidence_upper_ppm;
        next_ordinal:=next_ordinal+1;
    END LOOP;
    IF preceding_upper<>1000000 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN check_violation OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._validate_confidence_partition_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_CONFIDENCE_APPROVAL_DENIED';
    END IF;
    IF NEW.policy_bytes_sha256 IS DISTINCT FROM dayu_platform._stage_confidence_partition_parent_v1(
        NEW.tenant_id,NEW.policy_snapshot_id,NEW.policy_snapshot_version,NEW.policy_snapshot_sha256,
        NEW.threshold_policy_version,NEW.threshold_policy_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_Q09_INVALID';
    END IF;
    PERFORM 1 FROM dayu_platform._decode_confidence_partition_v1(NEW.partition_bytes);
    NEW.approved_at:=clock_timestamp();
    NEW.partition_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_STAGED_CALIBRATION_CONFIDENCE_PARTITION_V1',NEW.partition_bytes);
    RETURN NEW;
END;
$body$;

-- The caller must compare approved_at to the frozen boundary before computing metrics.
CREATE FUNCTION dayu_platform._read_approved_confidence_partition_v1(
    p_tenant uuid,p_policy uuid,p_version bigint,p_policy_sha char(64),
    p_threshold_version bigint,p_threshold_sha char(64)
) RETURNS TABLE(bucket_ordinal integer,confidence_lower_ppm integer,confidence_upper_ppm integer,
    bucket_midpoint_ppm integer,partition_sha256 char(64),approved_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    approved dayu_platform.staged_confidence_partition_approvals_v1%ROWTYPE;
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_CONFIDENCE_SCOPE_DENIED';
    END IF;
    SELECT a.* INTO approved FROM dayu_platform.staged_confidence_partition_approvals_v1 a
    WHERE (a.tenant_id,a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256,
           a.threshold_policy_version,a.threshold_policy_sha256)
        =(p_tenant,p_policy,p_version,p_policy_sha,p_threshold_version,p_threshold_sha);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_CONFIDENCE_APPROVAL_UNAVAILABLE';
    END IF;
    IF approved.policy_bytes_sha256 IS DISTINCT FROM dayu_platform._stage_confidence_partition_parent_v1(
        p_tenant,p_policy,p_version,p_policy_sha,p_threshold_version,p_threshold_sha
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_Q09_INVALID';
    END IF;
    IF approved.partition_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
        'DAYU_STAGED_CALIBRATION_CONFIDENCE_PARTITION_V1',approved.partition_bytes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_PARTITION_INVALID';
    END IF;
    RETURN QUERY SELECT b.*,approved.partition_sha256,approved.approved_at
    FROM dayu_platform._decode_confidence_partition_v1(approved.partition_bytes) b ORDER BY b.bucket_ordinal;
END;
$body$;

ALTER FUNCTION dayu_platform._stage_confidence_partition_parent_v1(uuid,uuid,bigint,character,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._decode_confidence_partition_v1(bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_approved_confidence_partition_v1(uuid,uuid,bigint,character,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._stage_confidence_partition_parent_v1(uuid,uuid,bigint,character,bigint,character),
    dayu_platform._decode_confidence_partition_v1(bytea),dayu_platform._validate_confidence_partition_approval_v1(),
    dayu_platform._read_approved_confidence_partition_v1(uuid,uuid,bigint,character,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,
    policy_bytes,threshold_policy_version,threshold_policy_sha256,return_method_version,return_window_seconds,
    return_anchor_kind,return_anchor_timezone,brief_policy_version,brief_policy_sha256,billing_limitation_mode,state,sealed_at),
    UPDATE (row_version) ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;

CREATE TRIGGER staged_confidence_partition_validate_v1 BEFORE INSERT
ON dayu_platform.staged_confidence_partition_approvals_v1 FOR EACH ROW
EXECUTE FUNCTION dayu_platform._validate_confidence_partition_approval_v1();
CREATE TRIGGER staged_confidence_partition_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_confidence_partition_approvals_v1 FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_confidence_partition_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_confidence_partition_approvals_v1 FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_confidence_partition_approvals_v1 ENABLE ALWAYS TRIGGER staged_confidence_partition_validate_v1;
ALTER TABLE dayu_platform.staged_confidence_partition_approvals_v1 ENABLE ALWAYS TRIGGER staged_confidence_partition_no_change_v1;
ALTER TABLE dayu_platform.staged_confidence_partition_approvals_v1 ENABLE ALWAYS TRIGGER staged_confidence_partition_no_truncate_v1;
