-- Independently approved row ceilings for the staged P09 native prefixes.
-- P09's separate byte, node, recursion, and transitive source budgets stay open.
CREATE ROLE dayu_p09_capacity_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_p09_capacity_reviewer;

CREATE TABLE dayu_platform.staged_p09_history_capacity_profiles_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    policy_snapshot_id uuid NOT NULL,
    policy_snapshot_version bigint NOT NULL,
    policy_snapshot_sha256 character(64) NOT NULL,
    policy_bytes_sha256 character(64) NOT NULL CHECK (policy_bytes_sha256 ~ '^[0-9a-f]{64}$'),
    maximum_settlement_commits bigint NOT NULL CHECK (maximum_settlement_commits >= 1),
    maximum_settlement_events bigint NOT NULL CHECK (maximum_settlement_events >= 0),
    maximum_incident_commits bigint NOT NULL CHECK (maximum_incident_commits >= 1),
    maximum_incident_events bigint NOT NULL CHECK (maximum_incident_events >= 0),
    review_id uuid NOT NULL CHECK (review_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 character(64) NOT NULL CHECK (review_sha256 ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    capacity_profile_sha256 character(64) NOT NULL CHECK (capacity_profile_sha256 ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        REFERENCES dayu_platform.quant_experiments
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256) MATCH FULL,
    FOREIGN KEY (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        REFERENCES dayu_platform.quant_policy_snapshots
            (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256) MATCH FULL
);
ALTER TABLE dayu_platform.staged_p09_history_capacity_profiles_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_p09_history_capacity_profiles_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_p09_history_capacity_review_v1 ON dayu_platform.staged_p09_history_capacity_profiles_v1
    FOR INSERT TO dayu_p09_capacity_reviewer WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY staged_p09_history_capacity_owner_v1 ON dayu_platform.staged_p09_history_capacity_profiles_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_p09_history_capacity_profiles_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_p09_history_capacity_profiles_v1 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,policy_bytes_sha256,
    maximum_settlement_commits,maximum_settlement_events,maximum_incident_commits,maximum_incident_events,
    review_id,review_sha256)
    ON dayu_platform.staged_p09_history_capacity_profiles_v1 TO dayu_p09_capacity_reviewer;

CREATE FUNCTION dayu_platform._brief_p09_history_capacity_profile_hash_v1(
    a dayu_platform.staged_p09_history_capacity_profiles_v1
) RETURNS character
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_P09_HISTORY_CAPACITY_PROFILE_V1',
        (to_jsonb(a)-'capacity_profile_sha256')||
        jsonb_build_object('approved_at',dayu_platform.knowledge_timestamp_json_v1(a.approved_at)::jsonb))
$body$;

CREATE FUNCTION dayu_platform._approve_brief_p09_history_capacity_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    policy_hash character(64);
    invalid constant text:='BRIEF_P09_HISTORY_CAPACITY_APPROVAL_INVALID';
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
            SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
            WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
              AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
              AND m.roleid='dayu_p09_capacity_reviewer'::regrole
              AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
              AND NOT EXISTS (SELECT 1 FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='BRIEF_P09_HISTORY_CAPACITY_APPROVAL_DENIED'; END IF;
    SELECT encode(sha256(p.policy_bytes),'hex') INTO STRICT policy_hash
    FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(NEW.tenant_id,NEW.policy_snapshot_id,NEW.policy_snapshot_version,NEW.policy_snapshot_sha256)
      AND p.state='SEALED' AND isfinite(p.sealed_at) FOR SHARE;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.policy_snapshot_id,NEW.policy_snapshot_version,NEW.policy_snapshot_sha256)
    FOR UPDATE;
    IF NOT FOUND OR policy_hash IS DISTINCT FROM NEW.policy_bytes_sha256
       OR NEW.maximum_settlement_commits IS NULL OR NEW.maximum_settlement_commits<1
       OR NEW.maximum_settlement_events IS NULL OR NEW.maximum_settlement_events<0
       OR NEW.maximum_incident_commits IS NULL OR NEW.maximum_incident_commits<1
       OR NEW.maximum_incident_events IS NULL OR NEW.maximum_incident_events<0
       OR EXISTS (
            SELECT 1 FROM dayu_platform.human_decision_brief_inputs b
            WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.brief_input_version)
                =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,2)
       ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    NEW.approved_at:=clock_timestamp();
    NEW.capacity_profile_sha256:=dayu_platform._brief_p09_history_capacity_profile_hash_v1(NEW);
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE TRIGGER staged_p09_history_capacity_approval_v1 BEFORE INSERT
    ON dayu_platform.staged_p09_history_capacity_profiles_v1 FOR EACH ROW
    EXECUTE FUNCTION dayu_platform._approve_brief_p09_history_capacity_v1();
CREATE TRIGGER staged_p09_history_capacity_no_change_v1 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_p09_history_capacity_profiles_v1 FOR EACH ROW
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_p09_history_capacity_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.staged_p09_history_capacity_profiles_v1 FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_p09_history_capacity_profiles_v1
    ENABLE ALWAYS TRIGGER staged_p09_history_capacity_approval_v1;
ALTER TABLE dayu_platform.staged_p09_history_capacity_profiles_v1
    ENABLE ALWAYS TRIGGER staged_p09_history_capacity_no_change_v1;
ALTER TABLE dayu_platform.staged_p09_history_capacity_profiles_v1
    ENABLE ALWAYS TRIGGER staged_p09_history_capacity_no_truncate_v1;

CREATE FUNCTION dayu_platform._assert_brief_p09_history_capacity_v1(
    p_common dayu_platform.common_outcome_snapshots,
    p_settlement dayu_platform.settlement_knowledge_commits,
    p_incident dayu_platform.human_decision_safety_incident_commits
) RETURNS character
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    a dayu_platform.staged_p09_history_capacity_profiles_v1%ROWTYPE;
    policy_hash character(64);
    settlement_ordinal bigint:=p_settlement.knowledge_commit_ordinal;
    incident_ordinal bigint:=p_incident.incident_commit_ordinal;
    settlement_commits numeric;
    incident_commits numeric;
    settlement_events bigint;
    incident_events bigint;
    invalid constant text:='BRIEF_P09_HISTORY_CAPACITY_INVALID';
    exceeded constant text:='BRIEF_P09_HISTORY_CAPACITY_EXCEEDED';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_P09_HISTORY_CAPACITY_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED');
    IF common IS DISTINCT FROM p_common OR (settlement_ordinal>=0 AND incident_ordinal>=0) IS NOT TRUE
       OR (p_settlement.tenant_id,p_settlement.experiment_id,p_settlement.experiment_version,p_settlement.experiment_config_sha256)
          IS DISTINCT FROM (common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
       OR (p_incident.tenant_id,p_incident.experiment_id,p_incident.experiment_version,p_incident.experiment_config_sha256)
          IS DISTINCT FROM (common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO a FROM dayu_platform.staged_p09_history_capacity_profiles_v1 p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_P09_HISTORY_CAPACITY_UNAVAILABLE'; END IF;
    SELECT encode(sha256(p.policy_bytes),'hex') INTO STRICT policy_hash
    FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(common.tenant_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256)
      AND p.state='SEALED' AND isfinite(p.sealed_at) AND p.sealed_at<=common.cut_sealed_at;
    IF (a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256,a.policy_bytes_sha256)
       IS DISTINCT FROM (common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,policy_hash)
       OR NOT isfinite(a.approved_at)
       OR a.capacity_profile_sha256 IS DISTINCT FROM dayu_platform._brief_p09_history_capacity_profile_hash_v1(a)
       OR NOT EXISTS (
            SELECT 1 FROM dayu_platform.settlement_knowledge_commits s
            WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.knowledge_commit_ordinal)
                =(common.tenant_id,common.experiment_id,common.experiment_version,settlement_ordinal)
              AND s IS NOT DISTINCT FROM p_settlement
       ) OR NOT EXISTS (
            SELECT 1 FROM dayu_platform.human_decision_safety_incident_commits k
            WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.incident_commit_ordinal)
                =(common.tenant_id,common.experiment_id,common.experiment_version,incident_ordinal)
              AND k IS NOT DISTINCT FROM p_incident
       ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    -- K can be the largest signed bigint. Cast before K+1 and before LIMIT.
    settlement_commits:=settlement_ordinal::numeric+1;
    incident_commits:=incident_ordinal::numeric+1;
    IF settlement_commits>a.maximum_settlement_commits OR settlement_ordinal>a.maximum_settlement_events
       OR incident_commits>a.maximum_incident_commits OR incident_ordinal>a.maximum_incident_events THEN
        RAISE EXCEPTION USING ERRCODE='54000',MESSAGE=exceeded;
    END IF;
    -- A corrupt prefix could contain multiple physical events at a single
    -- committed ordinal. A K+1 probe rejects that overflow before decoding.
    SELECT count(*) INTO settlement_events FROM (
        SELECT 1 FROM dayu_platform.shadow_settlement_obligation_events e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
          AND e.knowledge_commit_ordinal<=settlement_ordinal
        LIMIT settlement_commits::bigint
    ) bounded;
    SELECT count(*) INTO incident_events FROM (
        SELECT 1 FROM dayu_platform.human_decision_safety_incident_receipts r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
            =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256)
          AND r.incident_commit_ordinal<=incident_ordinal
        LIMIT incident_commits::bigint
    ) bounded;
    IF settlement_events>a.maximum_settlement_events OR incident_events>a.maximum_incident_events THEN
        RAISE EXCEPTION USING ERRCODE='54000',MESSAGE=exceeded;
    END IF;
    IF settlement_events<>settlement_ordinal OR incident_events<>incident_ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN a.capacity_profile_sha256;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- The caller already holds the Q09, Q10, Q53 and Q70 locks. In contrast to the
-- original Q79 capture, these indexed point lookups never enumerate history.
CREATE FUNCTION dayu_platform._lock_brief_p09_capacity_heads_v1(p_common dayu_platform.common_outcome_snapshots)
RETURNS TABLE(settlement_cut dayu_platform.settlement_knowledge_commits,
    incident_cut dayu_platform.human_decision_safety_incident_commits,capacity_profile_sha256 character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    settlement_head dayu_platform.settlement_knowledge_heads%ROWTYPE;
    incident_head dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    invalid constant text:='BRIEF_P09_HISTORY_CAPACITY_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_P09_HISTORY_CAPACITY_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT h.* INTO STRICT settlement_head FROM dayu_platform.settlement_knowledge_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
    FOR UPDATE;
    SELECT h.* INTO STRICT incident_head FROM dayu_platform.human_decision_safety_incident_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
    FOR SHARE;

    SELECT k.* INTO STRICT settlement_cut FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(settlement_head.tenant_id,settlement_head.experiment_id,settlement_head.experiment_version,
          settlement_head.experiment_config_sha256,settlement_head.head_knowledge_commit_ordinal,
          settlement_head.head_knowledge_manifest_root_sha256,settlement_head.head_knowledge_commit_sha256);
    SELECT k.* INTO STRICT incident_cut FROM dayu_platform.human_decision_safety_incident_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.incident_commit_ordinal,
           k.incident_manifest_root_sha256,k.incident_commit_sha256)
        =(incident_head.tenant_id,incident_head.experiment_id,incident_head.experiment_version,
          incident_head.experiment_config_sha256,incident_head.head_incident_commit_ordinal,
          incident_head.head_incident_manifest_root_sha256,incident_head.head_incident_commit_sha256);
    -- The original Q79 prefix helper enumerates all commits and then checks the
    -- head. Reject a retained sibling beyond either locked head before calling it.
    IF EXISTS (
        SELECT 1 FROM dayu_platform.settlement_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version)
            =(settlement_head.tenant_id,settlement_head.experiment_id,settlement_head.experiment_version)
          AND k.knowledge_commit_ordinal>settlement_head.head_knowledge_commit_ordinal
    ) OR EXISTS (
        SELECT 1 FROM dayu_platform.human_decision_safety_incident_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version)
            =(incident_head.tenant_id,incident_head.experiment_id,incident_head.experiment_version)
          AND k.incident_commit_ordinal>incident_head.head_incident_commit_ordinal
    ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    capacity_profile_sha256:=dayu_platform._assert_brief_p09_history_capacity_v1(p_common,settlement_cut,incident_cut);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._brief_p09_history_capacity_profile_hash_v1(dayu_platform.staged_p09_history_capacity_profiles_v1)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._approve_brief_p09_history_capacity_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_brief_p09_history_capacity_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._lock_brief_p09_capacity_heads_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._brief_p09_history_capacity_profile_hash_v1(dayu_platform.staged_p09_history_capacity_profiles_v1),
    dayu_platform._approve_brief_p09_history_capacity_v1(),
    dayu_platform._assert_brief_p09_history_capacity_v1(dayu_platform.common_outcome_snapshots,
        dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits),
    dayu_platform._lock_brief_p09_capacity_heads_v1(dayu_platform.common_outcome_snapshots)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_capacity_reviewer;
