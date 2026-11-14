-- Candidate O40/O42 atomic pause-only publication. A separate authority
-- explicitly approves a complete registry for this bounded profile only.
CREATE ROLE dayu_bounded_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_bounded_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._bounded_brief_registry_manifest_v1() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{"schema":"investment.bounded-human-brief-registry","version":1,
        "publication_profile":"INCIDENT_PAUSE_ZERO_CONTINUATION_V1","global_registry_ready":false,
        "required_gates":[{"gate_code":"LEDGER_CUT_REPLAY_EXACT","source_schema":"dayu_platform.common_outcome_ledger_cuts",
            "source_profile":"NATIVE_LEDGER_PREFIX_V1","extractor":"dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)",
            "extractor_sha256":"aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9"}],
        "trace_derivation_sha256":"97926303761ce97ba738765ef075d4fe861d0aadad7b021dda39960b077897c4",
        "required_profile_policy":{"security_audit_receipt_required":false,"threshold_rules":[]},
        "result":"PAUSE_AND_INVESTIGATE"}'::jsonb
$body$;

CREATE TABLE dayu_platform.staged_bounded_brief_registry_reviews_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=1),
    policy_bytes_sha256 char(64) NOT NULL,
    registry_sha256 char(64) NOT NULL,
    gate_review_id uuid NOT NULL,
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid AND review_id<>gate_review_id),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version)
        REFERENCES dayu_platform.staged_brief_external_gate_approvals_v1
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version) MATCH FULL
);
ALTER TABLE dayu_platform.staged_bounded_brief_registry_reviews_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_bounded_brief_registry_reviews_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY bounded_brief_registry_review_v1 ON dayu_platform.staged_bounded_brief_registry_reviews_v1
    FOR INSERT TO dayu_bounded_brief_registry_reviewer WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY bounded_brief_registry_owner_read_v1 ON dayu_platform.staged_bounded_brief_registry_reviews_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT SELECT ON dayu_platform.staged_bounded_brief_registry_reviews_v1 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_bounded_brief_registry_reviews_v1 TO dayu_bounded_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_bounded_brief_registry_review_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
          SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
          WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
            AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
            AND m.roleid='dayu_bounded_brief_registry_reviewer'::regrole
            AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
            AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=r.oid AND other.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='BOUNDED_BRIEF_REGISTRY_REVIEW_DENIED'; END IF;
    SELECT g.* INTO STRICT gate FROM dayu_platform.staged_brief_external_gate_approvals_v1 g
    WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,1);
    IF (NEW.policy_bytes_sha256,NEW.gate_review_id) IS DISTINCT FROM (gate.policy_bytes_sha256,gate.review_id)
       OR NEW.registry_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_REGISTRY_V1',
            dayu_platform._bounded_brief_registry_manifest_v1())
       OR EXISTS (SELECT 1 FROM dayu_platform.common_outcome_snapshots s
            WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256)
                =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_REGISTRY_REVIEW_INVALID';
    END IF;
    NEW.approved_at:=clock_timestamp();
    RETURN NEW;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_REGISTRY_REVIEW_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform._guard_bounded_brief_rows_v1() RETURNS trigger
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
        =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256) FOR UPDATE;
    SELECT * INTO STRICT pair FROM dayu_platform._build_bounded_brief_pause_v1(input,NEW.created_at);
    IF (TG_TABLE_NAME='human_decision_brief_precedence_traces' AND to_jsonb(NEW)=to_jsonb(pair.trace))
       OR (TG_TABLE_NAME='human_decision_briefs' AND to_jsonb(NEW)=to_jsonb(pair.brief)) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._require_bounded_brief_pair_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM dayu_platform.human_decision_briefs b
        WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,
               b.matched_precedence_ordinal,b.matched_trace_sha256)
            =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256,
              NEW.precedence_ordinal,NEW.trace_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    RETURN NULL;
END;
$body$;

CREATE FUNCTION dayu_platform.persist_bounded_brief_pause_v1(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.human_decision_briefs
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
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
    -- Q09 precedes Q68, consistent with the input owner. The Q68 row serializes
    -- all first writes, and the native uniqueness constraints fence stale RR.
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.human_decision_brief_inputs b
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(p_tenant,p_input,p_version,p_hash) FOR SHARE OF p;
    SELECT b.* INTO STRICT input FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,b.state,b.row_version)
        =(p_tenant,p_input,p_version,p_hash,'SEALED',1) FOR UPDATE;
    SELECT b.* INTO kept FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT * INTO STRICT wanted FROM dayu_platform._build_bounded_brief_pause_v1(
        input,coalesce(kept.created_at,clock_timestamp()));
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
CREATE TRIGGER bounded_brief_registry_review_v1 BEFORE INSERT ON dayu_platform.staged_bounded_brief_registry_reviews_v1
FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_bounded_brief_registry_review_v1();
CREATE TRIGGER bounded_brief_registry_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_platform.staged_bounded_brief_registry_reviews_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER bounded_brief_registry_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.staged_bounded_brief_registry_reviews_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_bounded_brief_registry_reviews_v1 ENABLE ALWAYS TRIGGER bounded_brief_registry_review_v1;
ALTER TABLE dayu_platform.staged_bounded_brief_registry_reviews_v1 ENABLE ALWAYS TRIGGER bounded_brief_registry_no_change_v1;
ALTER TABLE dayu_platform.staged_bounded_brief_registry_reviews_v1 ENABLE ALWAYS TRIGGER bounded_brief_registry_no_truncate_v1;

CREATE FUNCTION dayu_platform._build_bounded_brief_pause_v1(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
)
RETURNS TABLE(trace dayu_platform.human_decision_brief_precedence_traces,brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    approval dayu_platform.staged_bounded_brief_registry_reviews_v1%ROWTYPE;
    gate record;
    policy record;
    frame jsonb;
    members jsonb;
    invalid constant text:='BOUNDED_BRIEF_PUBLICATION_UNAVAILABLE';
BEGIN
    -- Verify circuit identity at use time, without adopting the global registry.
    IF EXISTS (SELECT 1 FROM (VALUES
        ('dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)',
         'aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9'),
        ('dayu_platform._derive_proven_brief_pause_trace_v1(dayu_platform.human_decision_brief_inputs)',
         '97926303761ce97ba738765ef075d4fe861d0aadad7b021dda39960b077897c4')
    ) a(signature,digest) LEFT JOIN pg_proc p ON p.oid=to_regprocedure(a.signature)
      WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole OR p.prosecdef
         OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')<>a.digest
         OR has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
         OR has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
         OR has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    IF (p_input.safety_incident_item_count>0 AND p_input.continuation_incident_item_count=0
        AND p_input.open_continuation_item_count=0 AND p_input.billing_status_item_count=0
        AND p_input.knowledge_commit_ordinal=0 AND p_input.assessment_claim_item_count=0
        AND isfinite(p_created_at) AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256);
    SELECT a.* INTO STRICT approval FROM dayu_platform.staged_bounded_brief_registry_reviews_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,1);
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT * INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common);
    IF approval.policy_bytes_sha256 IS DISTINCT FROM policy.policy_bytes_sha256
       OR approval.registry_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_BOUNDED_BRIEF_REGISTRY_V1',dayu_platform._bounded_brief_registry_manifest_v1())
       OR (isfinite(approval.approved_at) AND approval.approved_at<least(common.created_at,common.return_observation_end_at))
          IS NOT TRUE OR gate.full_registry_ready IS DISTINCT FROM false
       OR policy.brief_policy_body->'threshold_rules' IS DISTINCT FROM '[]'::jsonb
       OR policy.brief_policy_body->'security_audit_receipt_required' IS DISTINCT FROM 'false'::jsonb
       OR gate.gate_code IS DISTINCT FROM 'LEDGER_CUT_REPLAY_EXACT' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    trace:=dayu_platform._derive_proven_brief_pause_trace_v1(p_input);
    IF trace.incident_id IS NULL OR trace.precedence_ordinal<>0 OR trace.matched IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256)
            ORDER BY i.input_item_ordinal) INTO members
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version);
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);
    trace.created_at:=p_created_at;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_TRACE_V1',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(trace)-'trace_sha256')));
    brief:=jsonb_populate_record(brief,to_jsonb(p_input));
    brief.matched_precedence_ordinal:=0;
    brief.matched_trace_sha256:=trace.trace_sha256;
    brief.brief_version:=1;
    brief.verdict:='PAUSE_AND_INVESTIGATE';
    brief.review_status:='REVIEW_REQUIRED';
    brief.executable:=false;
    brief.live_activation_allowed:=false;
    brief.writes_broker:=false;
    brief.algorithm_version:=1;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_INPUT_V1',
        frame||jsonb_build_array(p_input.brief_input_sha256,p_input.item_manifest_root_sha256,trace.trace_sha256,
            policy.policy_bytes_sha256,approval.registry_sha256,approval.review_id,approval.review_sha256,gate.evidence_sha256));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_ID_V1',frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',1,'scope','INCIDENT_PAUSE_ZERO_CONTINUATION_V1',
        'global_registry_ready',false,'registry_sha256',approval.registry_sha256,'registry_review_id',approval.review_id,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,'input_item_manifest',members,
        'matched_trace_sha256',trace.trace_sha256,'safety_incident_id',trace.incident_id,'safety_incident_sha256',trace.incident_sha256,
        'verdict',brief.verdict,'review_status',brief.review_status,'executable',false,'live_activation_allowed',false,'writes_broker',false),1);
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_ROW_V1',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._bounded_brief_registry_manifest_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_bounded_brief_registry_review_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_bounded_brief_pause_v1(dayu_platform.human_decision_brief_inputs,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_bounded_brief_rows_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._require_bounded_brief_pair_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.persist_bounded_brief_pause_v1(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._bounded_brief_registry_manifest_v1(),
    dayu_platform._validate_bounded_brief_registry_review_v1(),
    dayu_platform._build_bounded_brief_pause_v1(dayu_platform.human_decision_brief_inputs,timestamptz),
    dayu_platform._guard_bounded_brief_rows_v1(),dayu_platform._require_bounded_brief_pair_v1(),
    dayu_platform.persist_bounded_brief_pause_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
         dayu_brief_gate_reviewer,dayu_bounded_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_bounded_brief_pause_v1(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.human_decision_briefs,dayu_platform.human_decision_brief_precedence_traces
    TO dayu_platform_function_owner;

CREATE TRIGGER guard_bounded_brief_row_v1 BEFORE INSERT OR UPDATE OR DELETE ON dayu_platform.human_decision_briefs
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_bounded_brief_rows_v1();
CREATE TRIGGER guard_bounded_brief_row_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.human_decision_brief_precedence_traces FOR EACH ROW
    EXECUTE FUNCTION dayu_platform._guard_bounded_brief_rows_v1();
CREATE TRIGGER bounded_brief_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.human_decision_briefs
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER bounded_brief_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.human_decision_brief_precedence_traces
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE CONSTRAINT TRIGGER require_bounded_brief_pair_v1 AFTER INSERT ON dayu_platform.human_decision_brief_precedence_traces
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION dayu_platform._require_bounded_brief_pair_v1();
ALTER TABLE dayu_platform.human_decision_briefs ENABLE ALWAYS TRIGGER guard_bounded_brief_row_v1;
ALTER TABLE dayu_platform.human_decision_briefs ENABLE ALWAYS TRIGGER bounded_brief_no_truncate_v1;
ALTER TABLE dayu_platform.human_decision_brief_precedence_traces ENABLE ALWAYS TRIGGER guard_bounded_brief_row_v1;
ALTER TABLE dayu_platform.human_decision_brief_precedence_traces ENABLE ALWAYS TRIGGER bounded_brief_no_truncate_v1;
ALTER TABLE dayu_platform.human_decision_brief_precedence_traces ENABLE ALWAYS TRIGGER require_bounded_brief_pair_v1;
