-- Staged O08 interval policy. Keep the original Q09 wire unchanged. An independent
-- review supplies bounds; the deployment administrator records the exact approval.
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_INTERVAL_INSTALL_DENIED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_proc p
        WHERE p.oid=to_regprocedure('dayu_platform._stage_confidence_partition_parent_v1(uuid,uuid,bigint,character,bigint,character)')
          AND p.proowner='dayu_platform_function_owner'::regrole AND p.provolatile='v' AND NOT p.prosecdef
          AND p.proconfig @> ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
              'ab757d0b1eb3e30295d25661c45db1213f991852851603bc9fa9bfbcaa50247c'
          AND NOT has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
          AND NOT has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
          AND NOT has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_INTERVAL_Q09_VALIDATOR_UNAVAILABLE';
    END IF;
END;
$install$;

CREATE TABLE dayu_platform.staged_calibration_interval_approvals_v1 (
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
    interval_policy_bytes bytea NOT NULL CHECK (octet_length(interval_policy_bytes) BETWEEN 1 AND 4096),
    interval_policy_sha256 char(64) NOT NULL CHECK (interval_policy_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,policy_snapshot_id,policy_snapshot_version),
    FOREIGN KEY (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        REFERENCES dayu_platform.quant_policy_snapshots (
            tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_calibration_interval_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_calibration_interval_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_calibration_interval_tenant_read_v1
ON dayu_platform.staged_calibration_interval_approvals_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_calibration_interval_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_calibration_interval_approvals_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._decode_calibration_intervals_v1(p_bytes bytea)
RETURNS TABLE(interval_kind text,decision text,lower_ppm integer,upper_ppm integer)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    doc json;
    member json;
    expected_decisions constant text[]:=ARRAY['REJECT','CAUTION','SUPPORT','ABSTAIN'];
    selected json;
    preceding_upper bigint:=-2147483649;
    position integer;
    invalid constant text:='CALIBRATION_INTERVAL_POLICY_INVALID';
BEGIN
    IF p_bytes IS NULL OR octet_length(p_bytes) NOT BETWEEN 1 AND 4096 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(p_bytes);
    IF json_typeof(doc) IS DISTINCT FROM 'object'
       OR (doc::jsonb-'correctness'-'empirical_success') IS DISTINCT FROM
          '{"schema_name":"investment.staged-calibration-interval-policy","schema_version":1}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH interval_kind IN ARRAY ARRAY['CORRECTNESS','EMPIRICAL_SUCCESS'] LOOP
        selected:=doc->(CASE interval_kind WHEN 'CORRECTNESS' THEN 'correctness' ELSE 'empirical_success' END);
        IF json_typeof(selected) IS DISTINCT FROM 'array'
           OR json_array_length(selected)<>(CASE interval_kind WHEN 'CORRECTNESS' THEN 3 ELSE 4 END) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        position:=1;
        FOR member IN SELECT value FROM json_array_elements(selected) LOOP
            IF json_typeof(member) IS DISTINCT FROM 'object'
               OR (member::jsonb-'lower_ppm'-'upper_ppm') IS DISTINCT FROM
                  jsonb_build_object('decision',expected_decisions[position])
               OR (member->>'decision') COLLATE "C" IS DISTINCT FROM expected_decisions[position] COLLATE "C" THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            PERFORM dayu_platform._rr_t_i32_be2d2cd0(member->'lower_ppm');
            PERFORM dayu_platform._rr_t_i32_be2d2cd0(member->'upper_ppm');
            decision:=expected_decisions[position];
            lower_ppm:=(member->>'lower_ppm')::integer;
            upper_ppm:=(member->>'upper_ppm')::integer;
            IF lower_ppm>upper_ppm THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            -- Staged correctness choice: a total classification of signed native
            -- integers. Endpoints are inclusive and every value belongs to one band.
            IF interval_kind='CORRECTNESS' THEN
                IF lower_ppm::bigint<>preceding_upper+1 THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                preceding_upper:=upper_ppm;
            END IF;
            RETURN NEXT;
            position:=position+1;
        END LOOP;
        IF interval_kind='CORRECTNESS' AND preceding_upper<>2147483647 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
EXCEPTION WHEN check_violation OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._validate_calibration_interval_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_INTERVAL_APPROVAL_DENIED';
    END IF;
    IF NEW.policy_bytes_sha256 IS DISTINCT FROM dayu_platform._stage_confidence_partition_parent_v1(
        NEW.tenant_id,NEW.policy_snapshot_id,NEW.policy_snapshot_version,NEW.policy_snapshot_sha256,
        NEW.threshold_policy_version,NEW.threshold_policy_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_Q09_INVALID';
    END IF;
    PERFORM 1 FROM dayu_platform._decode_calibration_intervals_v1(NEW.interval_policy_bytes);
    NEW.approved_at:=clock_timestamp();
    NEW.interval_policy_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_STAGED_CALIBRATION_INTERVAL_POLICY_V1',NEW.interval_policy_bytes);
    RETURN NEW;
EXCEPTION WHEN check_violation THEN
    IF SQLERRM='CALIBRATION_CONFIDENCE_Q09_INVALID' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_Q09_INVALID';
    END IF;
    RAISE;
END;
$body$;

CREATE FUNCTION dayu_platform._read_approved_calibration_intervals_v1(
    p_tenant uuid,p_policy uuid,p_version bigint,p_policy_sha char(64),
    p_threshold_version bigint,p_threshold_sha char(64)
) RETURNS TABLE(interval_kind text,decision text,lower_ppm integer,upper_ppm integer,
    interval_policy_sha256 char(64),approved_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    approved dayu_platform.staged_calibration_interval_approvals_v1%ROWTYPE;
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_INTERVAL_SCOPE_DENIED';
    END IF;
    SELECT a.* INTO approved FROM dayu_platform.staged_calibration_interval_approvals_v1 a
    WHERE (a.tenant_id,a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256,
           a.threshold_policy_version,a.threshold_policy_sha256)
        =(p_tenant,p_policy,p_version,p_policy_sha,p_threshold_version,p_threshold_sha);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CALIBRATION_INTERVAL_APPROVAL_UNAVAILABLE';
    END IF;
    IF approved.policy_bytes_sha256 IS DISTINCT FROM dayu_platform._stage_confidence_partition_parent_v1(
        p_tenant,p_policy,p_version,p_policy_sha,p_threshold_version,p_threshold_sha
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_Q09_INVALID';
    END IF;
    IF approved.interval_policy_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
        'DAYU_STAGED_CALIBRATION_INTERVAL_POLICY_V1',approved.interval_policy_bytes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_POLICY_INVALID';
    END IF;
    RETURN QUERY SELECT i.*,approved.interval_policy_sha256,approved.approved_at
    FROM dayu_platform._decode_calibration_intervals_v1(approved.interval_policy_bytes) i;
EXCEPTION WHEN check_violation THEN
    IF SQLERRM='CALIBRATION_CONFIDENCE_Q09_INVALID' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_Q09_INVALID';
    END IF;
    RAISE;
END;
$body$;

CREATE FUNCTION dayu_platform._read_cut_calibration_intervals_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64)
) RETURNS TABLE(interval_kind text,decision text,lower_ppm integer,upper_ppm integer,
    interval_policy_sha256 char(64),approved_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    boundary record;
    selected record;
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='CALIBRATION_INTERVAL_SCOPE_DENIED';
    END IF;
    SELECT s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256,
           s.threshold_policy_version,s.threshold_policy_sha256,
           least(s.created_at,s.return_observation_end_at) AS declaration_deadline
      INTO STRICT boundary
    FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') AND s.cut_sealed_at IS NOT NULL
      AND s.created_at<=s.cut_sealed_at AND s.return_observation_end_at<=s.cut_sealed_at
    FOR SHARE NOWAIT;
    FOR selected IN SELECT * FROM dayu_platform._read_approved_calibration_intervals_v1(
        p_tenant,boundary.policy_snapshot_id,boundary.policy_snapshot_version,boundary.policy_snapshot_sha256,
        boundary.threshold_policy_version,boundary.threshold_policy_sha256
    ) LOOP
        IF selected.approved_at>=boundary.declaration_deadline THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_APPROVAL_TOO_LATE';
        END IF;
        interval_kind:=selected.interval_kind;
        decision:=selected.decision;
        lower_ppm:=selected.lower_ppm;
        upper_ppm:=selected.upper_ppm;
        interval_policy_sha256:=selected.interval_policy_sha256;
        approved_at:=selected.approved_at;
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_INTERVAL_BOUNDARY_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._decode_calibration_intervals_v1(bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_approved_calibration_intervals_v1(uuid,uuid,bigint,character,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_cut_calibration_intervals_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._decode_calibration_intervals_v1(bytea),
    dayu_platform._validate_calibration_interval_approval_v1(),
    dayu_platform._read_approved_calibration_intervals_v1(uuid,uuid,bigint,character,bigint,character),
    dayu_platform._read_cut_calibration_intervals_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,policy_snapshot_id,policy_snapshot_version,
    policy_snapshot_sha256,threshold_policy_version,threshold_policy_sha256,created_at,
    return_observation_end_at,snapshot_state,cut_sealed_at),UPDATE(row_version)
    ON dayu_platform.common_outcome_snapshots TO dayu_platform_function_owner;

CREATE TRIGGER staged_calibration_interval_validate_v1 BEFORE INSERT
ON dayu_platform.staged_calibration_interval_approvals_v1 FOR EACH ROW
EXECUTE FUNCTION dayu_platform._validate_calibration_interval_approval_v1();
CREATE TRIGGER staged_calibration_interval_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_calibration_interval_approvals_v1 FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_calibration_interval_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_calibration_interval_approvals_v1 FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_calibration_interval_approvals_v1 ENABLE ALWAYS TRIGGER staged_calibration_interval_validate_v1;
ALTER TABLE dayu_platform.staged_calibration_interval_approvals_v1 ENABLE ALWAYS TRIGGER staged_calibration_interval_no_change_v1;
ALTER TABLE dayu_platform.staged_calibration_interval_approvals_v1 ENABLE ALWAYS TRIGGER staged_calibration_interval_no_truncate_v1;
