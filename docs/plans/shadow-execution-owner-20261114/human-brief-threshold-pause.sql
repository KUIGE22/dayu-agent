-- Scoped O40/O42 publication for a first observed STOP threshold on a zero-continuation cut.
-- Install after the bounded V1 guard (or its exact V2 successor) and the pinned native threshold witness.
CREATE ROLE dayu_threshold_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_threshold_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._threshold_brief_pause_registry_manifest_v3() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
        "schema":"investment.bounded-human-brief-registry","version":3,
        "publication_profile":"STOP_THRESHOLD_PAUSE_ZERO_CONTINUATION_V3","global_registry_ready":false,
        "required_gates":[{"gate_code":"LEDGER_CUT_REPLAY_EXACT","source_profile":"NATIVE_LEDGER_PREFIX_V1",
            "source_schema":"dayu_platform.common_outcome_ledger_cuts"}],
        "required_profile_policy":{"security_audit_receipt_required":false,"required_rule_purpose":"STOP",
            "supported_selectors":["COST_SET_TOTAL_MINOR","PORTFOLIO_METRIC"]},
        "input_scope":"NO_SETTLEMENT_SAFETY_CONTINUATION_BILLING_OR_CLAIMS",
        "body_schema":"investment.bounded-human-brief","body_version":3,"result":"PAUSE_AND_INVESTIGATE",
        "sources":[
            {"signature":"dayu_platform._read_brief_threshold_pause_witness_v1(dayu_platform.human_decision_brief_inputs)",
             "sha256":"81689f909f3d8850656e08543dcf75382809c283e615808a09e8173e06cc290d","security_definer":false},
            {"signature":"dayu_platform._read_brief_threshold_observations_v1(dayu_platform.common_outcome_snapshots)",
             "sha256":"bf20e194532d19f9e598689c189c55d6d7688050a2c7a3358aaf492015ac0338","security_definer":false},
            {"signature":"dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)",
             "sha256":"aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9","security_definer":false},
            {"signature":"dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)",
             "sha256":"30531f50bfa66e3288becfc8abc5e8c80d84321eb6b6888385a0021db6ccd65f","security_definer":false},
            {"signature":"dayu_platform._read_brief_source_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits)",
             "sha256":"3f089099a47d0e73ecbec08d2775ca0cd56255bc69bab5fa10a351818da8e660","security_definer":false}
        ]}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_threshold_brief_pause_profile_v3() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(dayu_platform._threshold_brief_pause_registry_manifest_v3()->'sources')
            a(signature text,sha256 text,security_definer boolean)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(a.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole OR p.prokind<>'f'
            OR p.prosecdef IS DISTINCT FROM a.security_definer
            OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256
            OR NOT (coalesce(p.proconfig,ARRAY[]::text[]) @> ARRAY['search_path=pg_catalog, pg_temp','row_security=on'])
            OR has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
            OR has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
            OR has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
            OR has_function_privilege('dayu_brief_gate_reviewer',p.oid,'EXECUTE')
            OR has_function_privilege('dayu_bounded_brief_registry_reviewer',p.oid,'EXECUTE')
            OR EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname IN (
                 'dayu_eligible_brief_registry_reviewer','dayu_threshold_brief_registry_reviewer')
                AND has_function_privilege(r.oid,p.oid,'EXECUTE'))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='THRESHOLD_BRIEF_PAUSE_PROFILE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE TABLE dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=3),
    gate_profile_version integer NOT NULL DEFAULT 1 CHECK (gate_profile_version=1),
    policy_bytes_sha256 character(64) NOT NULL CHECK (policy_bytes_sha256 ~ '^[0-9a-f]{64}$'),
    registry_sha256 character(64) NOT NULL CHECK (registry_sha256 ~ '^[0-9a-f]{64}$'),
    gate_review_id uuid NOT NULL,
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid AND review_id<>gate_review_id),
    review_sha256 character(64) NOT NULL CHECK (review_sha256 ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL CHECK (isfinite(approved_at)),
    PRIMARY KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,gate_profile_version)
        REFERENCES dayu_platform.staged_brief_external_gate_approvals_v1
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version) MATCH FULL
);
ALTER TABLE dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 FORCE ROW LEVEL SECURITY;
CREATE POLICY threshold_brief_pause_review_v3 ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3
    FOR INSERT TO dayu_threshold_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY threshold_brief_pause_review_read_v3 ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT SELECT ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 TO dayu_threshold_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_threshold_brief_pause_review_v3() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    wire bytea;
    document json;
    body jsonb;
    invalid constant text:='THRESHOLD_BRIEF_PAUSE_REVIEW_INVALID';
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
          SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
          WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
            AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
            AND m.roleid='dayu_threshold_brief_registry_reviewer'::regrole
            AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
            AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=r.oid AND other.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='THRESHOLD_BRIEF_PAUSE_REVIEW_DENIED'; END IF;
    PERFORM dayu_platform._assert_threshold_brief_pause_profile_v3();
    SELECT g.* INTO STRICT gate FROM dayu_platform.staged_brief_external_gate_approvals_v1 g
    WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,1);
    SELECT p.policy_bytes INTO STRICT wire
    FROM dayu_platform.quant_experiments e JOIN dayu_platform.quant_policy_snapshots p
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          gate.policy_snapshot_id,gate.policy_snapshot_version,gate.policy_snapshot_sha256)
      AND p.state='SEALED' AND isfinite(p.sealed_at) FOR SHARE OF p;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(wire);
    PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(document);
    body:=dayu_platform.parse_pg_retained_canonical_document_v1(dayu_platform.decode_pg_retained_canonical_base64_v1(
        document->'brief_policy'->>'canonical_bytes_base64'))::jsonb;
    NEW.approved_at:=clock_timestamp();
    IF (NEW.policy_bytes_sha256,NEW.gate_review_id) IS DISTINCT FROM (gate.policy_bytes_sha256,gate.review_id)
       OR NEW.policy_bytes_sha256::text IS DISTINCT FROM encode(sha256(wire),'hex')
       OR NEW.registry_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_THRESHOLD_BRIEF_PAUSE_REGISTRY_V3',dayu_platform._threshold_brief_pause_registry_manifest_v3())
       OR (gate.approved_at<=NEW.approved_at AND isfinite(gate.approved_at)
           AND body->'required_external_gate_codes'='["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
           AND body->'security_audit_receipt_required'='false'::jsonb) IS NOT TRUE
       OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(body->'threshold_rules') rule WHERE rule->>'purpose'='STOP')
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(body->'threshold_rules') rule
           WHERE (rule->'selector'->>'kind' IN ('COST_SET_TOTAL_MINOR','PORTFOLIO_METRIC')) IS NOT TRUE)
       OR EXISTS (SELECT 1 FROM dayu_platform.common_outcome_snapshots s
            WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256)
                =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Acquire the Q09 -> Q10 -> Q53 locks used by O33/O42 before serializing on Q68.
CREATE FUNCTION dayu_platform._lock_threshold_brief_pause_input_v3(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.human_decision_brief_inputs
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE input dayu_platform.human_decision_brief_inputs%ROWTYPE;
BEGIN
    SELECT i.* INTO STRICT input FROM dayu_platform.human_decision_brief_inputs i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.state,i.row_version)
        =(p_tenant,p_input,p_version,p_hash,'SEALED',1);
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.state)
        =(p_tenant,input.policy_snapshot_id,input.policy_snapshot_version,input.policy_snapshot_sha256,'SEALED')
    FOR SHARE OF p;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID'; END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
        =(p_tenant,input.experiment_id,input.experiment_version,input.experiment_config_sha256,
          input.policy_snapshot_id,input.policy_snapshot_version,input.policy_snapshot_sha256)
      AND e.state IN ('FROZEN','EVALUATED') FOR UPDATE OF e;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID'; END IF;
    PERFORM 1 FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_tenant,input.experiment_id,input.experiment_version,input.experiment_config_sha256,
          input.outcome_snapshot_id,input.outcome_snapshot_version,input.outcome_snapshot_sha256,'SEALED',2)
    FOR UPDATE OF s;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID'; END IF;
    PERFORM 1 FROM dayu_platform.human_decision_brief_inputs i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)=(p_tenant,p_input,p_version,p_hash)
      AND i IS NOT DISTINCT FROM input FOR UPDATE OF i;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID'; END IF;
    RETURN input;
END;
$body$;

CREATE FUNCTION dayu_platform._build_threshold_brief_pause_v3(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
) RETURNS TABLE(trace dayu_platform.human_decision_brief_precedence_traces,brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    review dayu_platform.staged_threshold_brief_pause_registry_reviews_v3%ROWTYPE;
    policy record;
    witness record;
    observed jsonb;
    threshold jsonb;
    observations jsonb;
    frame jsonb;
    manifest jsonb;
    native_trace_sha256 character(64);
    invalid constant text:='THRESHOLD_BRIEF_PAUSE_PROFILE_UNAVAILABLE';
BEGIN
    PERFORM dayu_platform._assert_threshold_brief_pause_profile_v3();
    IF (p_input.knowledge_commit_ordinal,p_input.incident_commit_ordinal,p_input.safety_incident_item_count,
        p_input.open_continuation_item_count,p_input.continuation_incident_item_count,p_input.billing_status_item_count,
        p_input.assessment_claim_item_count) IS DISTINCT FROM (0::bigint,0::bigint,0,0,0,0,0)
       OR (isfinite(p_created_at) AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,'SEALED',2);
    SELECT a.* INTO STRICT review FROM dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 a
    JOIN dayu_platform.staged_brief_external_gate_approvals_v1 g
      ON (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version,
          g.policy_bytes_sha256,g.review_id)=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.gate_profile_version,a.policy_bytes_sha256,a.gate_review_id)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,3)
      AND a.approved_at>=g.approved_at;
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    IF (review.policy_bytes_sha256=policy.policy_bytes_sha256
        AND review.registry_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_THRESHOLD_BRIEF_PAUSE_REGISTRY_V3',dayu_platform._threshold_brief_pause_registry_manifest_v3())
        AND review.approved_at<least(common.created_at,common.return_observation_end_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT w.* INTO STRICT witness FROM dayu_platform._read_brief_threshold_pause_witness_v1(p_input) w;
    trace:=witness.trace;
    native_trace_sha256:=trace.trace_sha256;
    -- Q68's incident genesis cut is evidence for absence. Q69 only persists
    -- those columns as part of a positive incident parent, never for STOP.
    trace.incident_commit_ordinal:=NULL;
    trace.incident_manifest_root_sha256:=NULL;
    trace.incident_commit_sha256:=NULL;
    observed:=dayu_platform.parse_pg_retained_canonical_document_v1(trace.observed_value_bytes)::jsonb;
    threshold:=dayu_platform.parse_pg_retained_canonical_document_v1(trace.threshold_value_bytes)::jsonb;
    observations:=dayu_platform.parse_pg_retained_canonical_document_v1(witness.observations_bytes)::jsonb;
    IF (num_nonnulls(trace.incident_id,trace.incident_version,trace.incident_kind,trace.incident_state,
            trace.incident_commit_ordinal,trace.incident_manifest_root_sha256,trace.incident_commit_sha256,
            trace.incident_sha256)=0 AND trace.precedence_ordinal=0 AND trace.matched
        AND trace.condition_code='PAUSE_SAFETY_OR_INTEGRITY'
        AND observed->>'cause'='STOP_THRESHOLD'
        AND observed->>'all_observations_sha256'=witness.observations_sha256::text
        AND observed->>'ledger_gate_evidence_sha256'=witness.ledger_gate_evidence_sha256::text
        AND threshold->>'brief_policy_sha256'=p_input.brief_policy_sha256::text
        AND observations->((observed->>'rule_ordinal')::integer)->>'purpose'='STOP'
        AND observations->((observed->>'rule_ordinal')::integer)->'pause_required'='true'::jsonb) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);
    trace.created_at:=p_created_at;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_TRACE_V3',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(trace)-'trace_sha256')));
    SELECT jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256)
            ORDER BY i.input_item_ordinal) INTO manifest
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256);
    brief:=jsonb_populate_record(brief,to_jsonb(p_input));
    brief.matched_precedence_ordinal:=trace.precedence_ordinal;
    brief.matched_trace_sha256:=trace.trace_sha256;
    brief.brief_version:=1;
    brief.verdict:='PAUSE_AND_INVESTIGATE';
    brief.review_status:='REVIEW_REQUIRED';
    brief.executable:=false;
    brief.live_activation_allowed:=false;
    brief.writes_broker:=false;
    brief.algorithm_version:=3;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_INPUT_V3',
        frame||jsonb_build_array(p_input.brief_input_sha256,p_input.item_manifest_root_sha256,trace.trace_sha256,
            policy.policy_bytes_sha256,review.registry_sha256,review.review_id,review.review_sha256,review.gate_review_id,
            witness.ledger_gate_evidence_sha256,witness.observations_sha256,native_trace_sha256));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_ID_V3',
            frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',3,'scope','STOP_THRESHOLD_PAUSE_ZERO_CONTINUATION_V3',
        'global_registry_ready',false,'registry_sha256',review.registry_sha256,'registry_review_id',review.review_id,
        'common_boundary',frame,'brief_input_sha256',p_input.brief_input_sha256,'input_item_manifest',manifest,
        'billing_limitation_mode',p_input.billing_limitation_mode,
        'ledger_gate_evidence_sha256',witness.ledger_gate_evidence_sha256,
        'threshold_observations_sha256',witness.observations_sha256,'threshold_observations',observations,
        'native_stop_witness_sha256',native_trace_sha256,'matched_trace_sha256',trace.trace_sha256,
        'matched_observation',observed,'matched_threshold',threshold,
        'verdict',brief.verdict,'review_status',brief.review_status,'executable',false,'live_activation_allowed',false,
        'writes_broker',false),1);
    IF octet_length(brief.brief_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_ROW_V3',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.persist_threshold_brief_pause_v3(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.human_decision_briefs
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    input dayu_platform.human_decision_brief_inputs%ROWTYPE;
    wanted record;
    kept dayu_platform.human_decision_briefs%ROWTYPE;
    traces dayu_platform.human_decision_brief_precedence_traces[];
    invalid constant text:='BOUNDED_BRIEF_PAIR_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BOUNDED_BRIEF_REQUIRES_REPEATABLE_READ';
    END IF;
    input:=dayu_platform._lock_threshold_brief_pause_input_v3(p_tenant,p_input,p_version,p_hash);
    SELECT b.* INTO kept FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT * INTO STRICT wanted FROM dayu_platform._build_threshold_brief_pause_v3(input,coalesce(kept.created_at,clock_timestamp()));
    IF kept.brief_id IS NULL AND traces IS NULL THEN
        INSERT INTO dayu_platform.human_decision_brief_precedence_traces SELECT ((wanted.trace)).*;
        INSERT INTO dayu_platform.human_decision_briefs SELECT ((wanted.brief)).* RETURNING * INTO STRICT kept;
        SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
        WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    END IF;
    IF kept IS DISTINCT FROM wanted.brief OR traces IS DISTINCT FROM ARRAY[wanted.trace] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN kept;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BOUNDED_BRIEF_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._threshold_brief_pause_registry_manifest_v3() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_threshold_brief_pause_profile_v3() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_threshold_brief_pause_review_v3() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._lock_threshold_brief_pause_input_v3(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_threshold_brief_pause_v3(
    dayu_platform.human_decision_brief_inputs,timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.persist_threshold_brief_pause_v3(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._threshold_brief_pause_registry_manifest_v3(),
    dayu_platform._assert_threshold_brief_pause_profile_v3(),dayu_platform._validate_threshold_brief_pause_review_v3(),
    dayu_platform._lock_threshold_brief_pause_input_v3(uuid,uuid,bigint,character),
    dayu_platform._build_threshold_brief_pause_v3(dayu_platform.human_decision_brief_inputs,timestamptz),
    dayu_platform.persist_threshold_brief_pause_v3(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
         dayu_brief_gate_reviewer,dayu_bounded_brief_registry_reviewer,dayu_threshold_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_threshold_brief_pause_v3(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

CREATE TRIGGER threshold_brief_pause_review_v3 BEFORE INSERT ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_threshold_brief_pause_review_v3();
CREATE TRIGGER threshold_brief_pause_review_no_change_v3 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER threshold_brief_pause_review_no_truncate_v3 BEFORE TRUNCATE
    ON dayu_platform.staged_threshold_brief_pause_registry_reviews_v3
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 ENABLE ALWAYS TRIGGER threshold_brief_pause_review_v3;
ALTER TABLE dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 ENABLE ALWAYS TRIGGER threshold_brief_pause_review_no_change_v3;
ALTER TABLE dayu_platform.staged_threshold_brief_pause_registry_reviews_v3 ENABLE ALWAYS TRIGGER threshold_brief_pause_review_no_truncate_v3;


-- Capture the exact predecessor and keep it as the only fallback. Its
-- original trigger OID, immutable row semantics and V1/V2 writer bytes remain.
DO $verify$
DECLARE guard_oid oid:=to_regprocedure('dayu_platform._guard_bounded_brief_rows_v1()');
BEGIN
    PERFORM dayu_platform._assert_threshold_brief_pause_profile_v3();
    IF NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid=guard_oid
        AND p.proowner='dayu_platform_function_owner'::regrole AND NOT p.prosecdef
        AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IN (
            'ab95d7105eb005e4c201776b9546372ef27655f4b6672c35d992c297277ecef8',
            '3572734cce01e62b89061e04b9d3ae138d5622e02f945bc6b6cbea3a8d14f88a'))
       OR (SELECT count(*) FROM pg_trigger t WHERE t.tgfoid=guard_oid AND t.tgtype=31 AND NOT t.tgisinternal
           AND t.tgname='guard_bounded_brief_row_v1' AND t.tgenabled='A'
           AND t.tgrelid IN ('dayu_platform.human_decision_briefs'::regclass,
                             'dayu_platform.human_decision_brief_precedence_traces'::regclass))<>2
       OR NOT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
           WHERE t.tgname='require_bounded_brief_pair_v1'
             AND t.tgrelid='dayu_platform.human_decision_brief_precedence_traces'::regclass
             AND t.tgenabled='A' AND t.tgtype=5 AND t.tgconstraint<>0 AND t.tgdeferrable AND t.tginitdeferred
             AND p.oid=to_regprocedure('dayu_platform._require_bounded_brief_pair_v1()')
             AND p.proowner='dayu_platform_function_owner'::regrole AND p.prosecdef
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='f97f4709bf53aca29d8357e4b4aabd7c91d8f52dc791ee124aec1918563f6dd6') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='THRESHOLD_BRIEF_PAUSE_PREDECESSOR_REQUIRED';
    END IF;
END;
$verify$;

CREATE OR REPLACE FUNCTION dayu_platform._guard_bounded_brief_rows_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    input dayu_platform.human_decision_brief_inputs%ROWTYPE;
    pair record;
    invalid constant text:='BOUNDED_BRIEF_PAIR_INVALID';
BEGIN
    IF TG_OP<>'INSERT' OR CURRENT_USER<>'dayu_platform_function_owner' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.* INTO STRICT input FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
    IF (input.knowledge_commit_ordinal,input.safety_incident_item_count)=(0,0) THEN
        input:=dayu_platform._lock_threshold_brief_pause_input_v3(
            NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        SELECT * INTO STRICT pair FROM dayu_platform._build_threshold_brief_pause_v3(input,NEW.created_at);
    ELSIF input.knowledge_commit_ordinal>0 AND to_regprocedure(
        'dayu_platform._build_eligible_brief_pause_v2(dayu_platform.human_decision_brief_inputs,timestamptz)') IS NOT NULL THEN
        input:=dayu_platform._lock_eligible_brief_pause_input_v2(
            NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        SELECT * INTO STRICT pair FROM dayu_platform._build_eligible_brief_pause_v2(input,NEW.created_at);
    ELSE
        SELECT b.* INTO STRICT input FROM dayu_platform.human_decision_brief_inputs b
        WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
            =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256) FOR UPDATE;
        SELECT * INTO STRICT pair FROM dayu_platform._build_bounded_brief_pause_v1(input,NEW.created_at);
    END IF;
    IF (TG_TABLE_NAME='human_decision_brief_precedence_traces' AND to_jsonb(NEW)=to_jsonb(pair.trace))
       OR (TG_TABLE_NAME='human_decision_briefs' AND to_jsonb(NEW)=to_jsonb(pair.brief)) THEN RETURN NEW; END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
