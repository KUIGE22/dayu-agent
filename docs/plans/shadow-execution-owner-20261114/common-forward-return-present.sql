-- Private O41 positive source candidate. Reuse the exact independently approved
-- arm-neutral price grid. The existing SYSTEM entry retains the MISSING branch.
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='COMMON_FORWARD_PRESENT_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE TABLE dayu_platform.staged_common_forward_return_approvals_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 char(64) NOT NULL,
    benchmark_security_id uuid NOT NULL REFERENCES dayu_platform.securities(id) ON DELETE RESTRICT,
    return_method_version bigint NOT NULL CHECK (return_method_version=1),
    mark_grid_sha256 char(64) NOT NULL CHECK (mark_grid_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                 outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        REFERENCES dayu_platform.common_outcome_snapshots (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
        REFERENCES dayu_platform.staged_outcome_mark_grid_approvals_v1 (
            tenant_id,outcome_snapshot_id,outcome_snapshot_version
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_common_forward_return_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_common_forward_return_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_common_forward_return_tenant_read_v1
ON dayu_platform.staged_common_forward_return_approvals_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_common_forward_return_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_common_forward_return_approvals_v1 TO dayu_platform_function_owner;

CREATE TRIGGER staged_common_forward_return_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_common_forward_return_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_common_forward_return_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_common_forward_return_approvals_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_common_forward_return_approvals_v1 ENABLE ALWAYS TRIGGER staged_common_forward_return_no_change_v1;
ALTER TABLE dayu_platform.staged_common_forward_return_approvals_v1 ENABLE ALWAYS TRIGGER staged_common_forward_return_no_truncate_v1;

CREATE FUNCTION dayu_platform._staged_forward_return_ppm_v1(p_open numeric,p_close numeric)
RETURNS integer LANGUAGE plpgsql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE result numeric;
BEGIN
    IF (p_open BETWEEN 1 AND 9223372036854775807::numeric AND p_open=trunc(p_open)
        AND p_close BETWEEN 1 AND 9223372036854775807::numeric AND p_close=trunc(p_close)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_FORWARD_RETURN_PRICE_INVALID';
    END IF;
    result:=div((p_close-p_open)*1000000,p_open);
    IF result NOT BETWEEN -2147483648 AND 2147483647 THEN
        RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='COMMON_FORWARD_RETURN_PPM_OVERFLOW';
    END IF;
    RETURN result::integer;
END;
$body$;

CREATE FUNCTION dayu_platform._validate_common_forward_return_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    grid dayu_platform.staged_outcome_mark_grid_approvals_v1%ROWTYPE;
    sample_count bigint;
    grid_root character(64);
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper)
       OR NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='COMMON_FORWARD_RETURN_APPROVAL_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
    FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256)
      AND s.snapshot_state='DRAFT' AND s.row_version=0 FOR UPDATE;
    SELECT g.* INTO STRICT grid FROM dayu_platform.staged_outcome_mark_grid_approvals_v1 g
    WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,
           g.outcome_snapshot_id,g.outcome_snapshot_version,g.outcome_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256);
    SELECT count(*),min(g.mark_grid_sha256) INTO sample_count,grid_root
    FROM dayu_platform._derive_approved_outcome_mark_grid_v1(common,grid) g
    WHERE g.security_id=NEW.benchmark_security_id
      AND g.mark_at IN (common.return_observation_start_at,common.return_observation_end_at);
    NEW.approved_at:=clock_timestamp();
    IF sample_count<>2 OR grid_root IS DISTINCT FROM NEW.mark_grid_sha256
       OR NEW.return_method_version IS DISTINCT FROM common.return_method_version
       OR NEW.approved_at<grid.approved_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_FORWARD_RETURN_APPROVAL_INVALID';
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_FORWARD_RETURN_APPROVAL_REQUIRES_DRAFT_GRID';
END;
$body$;
CREATE TRIGGER staged_common_forward_return_validate_v1 BEFORE INSERT
ON dayu_platform.staged_common_forward_return_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_common_forward_return_approval_v1();
ALTER TABLE dayu_platform.staged_common_forward_return_approvals_v1 ENABLE ALWAYS TRIGGER staged_common_forward_return_validate_v1;

CREATE FUNCTION dayu_platform._derive_common_forward_present_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_unit_version bigint,p_unit_hash char(64),
    p_created_at timestamptz
) RETURNS TABLE(expected dayu_platform.common_forward_return_snapshots,
    security_return_ppm integer,benchmark_return_ppm integer,excess_return_ppm integer)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    approved dayu_platform.staged_common_forward_return_approvals_v1%ROWTYPE;
    member jsonb;
    members jsonb;
    common_identity jsonb;
    prices numeric[]:=ARRAY[]::numeric[];
    difference bigint;
    invalid constant text:='COMMON_FORWARD_PRESENT_SOURCE_INVALID';
BEGIN
    IF (p_common.snapshot_state IN ('CUT_SEALED','SEALED') AND p_common.cut_sealed_at IS NOT NULL
        AND p_common.cost_set_state='SEALED' AND p_common.expected_forward_snapshot_count>0
        AND p_common.return_method_version=1 AND p_common.return_anchor_kind='OUTCOME_AS_OF'
        AND isfinite(p_created_at) AND p_created_at>=p_common.cut_sealed_at
        AND (p_common.sealed_at IS NULL OR p_created_at<=p_common.sealed_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.unit_id,u.unit_version,u.unit_sha256,u.horizon_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_unit,p_unit_version,p_unit_hash,p_common.horizon_id,p_common.policy_snapshot_id,
          p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND u.eligibility_result='ELIGIBLE' AND u.unit_state IN ('ELIGIBLE','OUTCOME_PENDING');
    SELECT a.* INTO approved FROM dayu_platform.staged_common_forward_return_approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_FORWARD_RETURN_APPROVAL_UNAVAILABLE';
    END IF;
    IF (isfinite(approved.approved_at) AND approved.approved_at<=p_common.cut_sealed_at
        AND approved.return_method_version=p_common.return_method_version
        AND approved.benchmark_security_id<>unit.security_id) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT jsonb_agg(jsonb_build_object(
        'role',e.role,'security_id',g.security_id,'observed_at',dayu_platform.knowledge_timestamp_json_v1(g.mark_at)::jsonb,
        'currency',g.currency,'price_minor',g.price_minor::text,
        'mark_ordinal',g.mark_ordinal,'quote_ordinal',g.quote_ordinal,'raw_sha256',g.raw_sha256,
        'mark_grid_sha256',g.mark_grid_sha256) ORDER BY e.ordinal)
    INTO members
    FROM dayu_platform._read_approved_outcome_mark_grid_v1(
        p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
        p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256) g
    JOIN (VALUES
        (0,'TARGET_START',unit.security_id,p_common.return_observation_start_at),
        (1,'TARGET_END',unit.security_id,p_common.return_observation_end_at),
        (2,'BENCHMARK_START',approved.benchmark_security_id,p_common.return_observation_start_at),
        (3,'BENCHMARK_END',approved.benchmark_security_id,p_common.return_observation_end_at)
    ) e(ordinal,role,security_id,mark_at) USING (security_id,mark_at)
    WHERE g.mark_grid_sha256=approved.mark_grid_sha256;
    IF jsonb_array_length(members) IS DISTINCT FROM 4
       OR 4<>(SELECT count(DISTINCT m->>'quote_ordinal') FROM jsonb_array_elements(members) m)
       OR 1<>(SELECT count(DISTINCT m->>'currency') FROM jsonb_array_elements(members) m) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR member IN SELECT j.value FROM jsonb_array_elements(members) j LOOP
        prices:=array_append(prices,(member->>'price_minor')::numeric);
    END LOOP;
    security_return_ppm:=dayu_platform._staged_forward_return_ppm_v1(prices[1],prices[2]);
    benchmark_return_ppm:=dayu_platform._staged_forward_return_ppm_v1(prices[3],prices[4]);
    difference:=security_return_ppm::bigint-benchmark_return_ppm::bigint;
    IF difference NOT BETWEEN -2147483648 AND 2147483647 THEN
        RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='COMMON_FORWARD_RETURN_PPM_OVERFLOW';
    END IF;
    excess_return_ppm:=difference::integer;

    members:=members||jsonb_build_array(jsonb_build_object(
        'role','REPLAYABLE_RETURN','return_method','APPROVED_OFFICIAL_CLOSE_PPM_V1',
        'return_method_version',approved.return_method_version,'security_return_ppm',security_return_ppm,
        'benchmark_return_ppm',benchmark_return_ppm,'excess_return_ppm',excess_return_ppm,
        'review_id',approved.review_id,'review_sha256',approved.review_sha256,
        'approved_at',dayu_platform.knowledge_timestamp_json_v1(approved.approved_at)::jsonb,
        'mark_grid_sha256',approved.mark_grid_sha256));
    common_identity:=jsonb_build_array('DAYU_STAGED_COMMON_FORWARD_ID_V1',p_common.tenant_id,p_common.experiment_id,
        p_common.experiment_version,p_common.experiment_config_sha256,p_common.outcome_snapshot_id,
        p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,p_unit,p_unit_version,p_unit_hash,
        p_common.evaluation_policy_sha256);
    expected:=jsonb_populate_record(NULL::dayu_platform.common_forward_return_snapshots,
        to_jsonb(unit)||to_jsonb(p_common)||jsonb_build_object(
            'benchmark_security_id',approved.benchmark_security_id,
            'forward_snapshot_id',dayu_platform._economic_uuid_v1_internal(
                dayu_platform.encode_pg_retained_json_value_v1(common_identity::json,1)),
            'forward_snapshot_version',1,'observation_start_at',p_common.return_observation_start_at,
            'observation_end_at',p_common.return_observation_end_at,'timezone_name',p_common.return_anchor_timezone,
            'source_item_count',jsonb_array_length(members),
            'source_manifest_bytes',dayu_platform.encode_pg_retained_json_value_v1(members::json,1),
            'source_manifest_root_sha256',dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_COMMON_FORWARD_SOURCES_V1',members),
            'missing_reason',NULL,'state','SEALED','row_version',1,'created_at',p_created_at,'sealed_at',p_created_at));
    expected.forward_snapshot_sha256:=dayu_platform._common_forward_snapshot_hash_v1(expected);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._verify_common_forward_present_v1(
    p_common dayu_platform.common_outcome_snapshots,p_forward dayu_platform.common_forward_return_snapshots
) RETURNS TABLE(security_return_ppm integer,benchmark_return_ppm integer,excess_return_ppm integer,
    source_manifest_root_sha256 char(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    kept dayu_platform.common_outcome_snapshots%ROWTYPE;
    durable dayu_platform.common_forward_return_snapshots%ROWTYPE;
    rebuilt record;
    invalid constant text:='COMMON_FORWARD_PRESENT_SOURCE_INVALID';
BEGIN
    SELECT s.* INTO STRICT kept FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256);
    SELECT f.* INTO STRICT durable FROM dayu_platform.common_forward_return_snapshots f
    WHERE (f.tenant_id,f.forward_snapshot_id,f.forward_snapshot_version)
        =(p_forward.tenant_id,p_forward.forward_snapshot_id,p_forward.forward_snapshot_version);
    IF kept IS DISTINCT FROM p_common OR durable IS DISTINCT FROM p_forward OR durable.missing_reason IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT d.* INTO STRICT rebuilt FROM dayu_platform._derive_common_forward_present_v1(
        kept,durable.unit_id,durable.unit_version,durable.unit_sha256,durable.created_at) d;
    IF durable IS DISTINCT FROM rebuilt.expected::dayu_platform.common_forward_return_snapshots THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN QUERY SELECT rebuilt.security_return_ppm,rebuilt.benchmark_return_ppm,
        rebuilt.excess_return_ppm,durable.source_manifest_root_sha256;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._seal_common_forward_present_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64),
    p_unit uuid,p_unit_version bigint,p_unit_hash char(64)
) RETURNS dayu_platform.common_forward_return_snapshots
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    stored dayu_platform.common_forward_return_snapshots%ROWTYPE;
    expected dayu_platform.common_forward_return_snapshots%ROWTYPE;
    invalid constant text:='COMMON_FORWARD_PRESENT_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='COMMON_FORWARD_PRESENT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') FOR UPDATE;
    PERFORM 1 FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_unit,p_unit_version,p_unit_hash)
      AND u.eligibility_result='ELIGIBLE' FOR SHARE NOWAIT;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT f.* INTO stored FROM dayu_platform.common_forward_return_snapshots f
    WHERE (f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256,
           f.outcome_snapshot_id,f.outcome_snapshot_version,f.outcome_snapshot_sha256,f.evaluation_policy_sha256,
           f.unit_id,f.unit_version,f.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,
          common.evaluation_policy_sha256,p_unit,p_unit_version,p_unit_hash);
    IF FOUND THEN
        PERFORM 1 FROM dayu_platform._verify_common_forward_present_v1(common,stored);
        RETURN stored;
    END IF;
    IF common.snapshot_state IS DISTINCT FROM 'CUT_SEALED' OR common.row_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Mark the locked parent as written so a stale RR worker retries rather
    -- than entering a sibling generation against a prior parent snapshot.
    UPDATE dayu_platform.common_outcome_snapshots s SET row_version=s.row_version
    WHERE s IS NOT DISTINCT FROM common;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT (d.expected).* INTO STRICT expected FROM dayu_platform._derive_common_forward_present_v1(
        common,p_unit,p_unit_version,p_unit_hash,clock_timestamp()) d;
    INSERT INTO dayu_platform.common_forward_return_snapshots AS f SELECT (expected).* RETURNING f.* INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._staged_forward_return_ppm_v1(numeric,numeric) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_common_forward_return_approval_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._derive_common_forward_present_v1(
    dayu_platform.common_outcome_snapshots,uuid,bigint,character,timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._verify_common_forward_present_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.common_forward_return_snapshots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._seal_common_forward_present_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_forward_return_ppm_v1(numeric,numeric),
    dayu_platform._validate_common_forward_return_approval_v1(),
    dayu_platform._derive_common_forward_present_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,timestamptz),
    dayu_platform._verify_common_forward_present_v1(dayu_platform.common_outcome_snapshots,dayu_platform.common_forward_return_snapshots),
    dayu_platform._seal_common_forward_present_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- Both forward states share the existing SYSTEM entry and serialize on the exact
-- Q53 row. A registered positive method must verify its inputs before any write.
CREATE OR REPLACE FUNCTION dayu_platform.seal_common_forward_return_snapshot_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64),
    p_unit uuid,p_unit_version bigint,p_unit_hash char(64)
) RETURNS dayu_platform.common_forward_return_snapshots
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_FORWARD_BOUNDARY_INVALID';
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.staged_common_forward_return_approvals_v1 a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
               a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    ) THEN
        RETURN dayu_platform._seal_common_forward_present_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
            p_snapshot,p_snapshot_version,p_snapshot_hash,p_unit,p_unit_version,p_unit_hash);
    END IF;
    RETURN dayu_platform._seal_common_forward_return_snapshot_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
        p_snapshot,p_snapshot_version,p_snapshot_hash,p_unit,p_unit_version,p_unit_hash);
END;
$body$;
