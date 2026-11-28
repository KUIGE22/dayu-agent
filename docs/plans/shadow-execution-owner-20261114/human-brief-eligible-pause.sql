-- Independently reviewed O40/O42 successor for a native settled eligible cohort.
-- Co-install after the bounded V1 publisher, eligible evidence, gate and O45.
CREATE ROLE dayu_eligible_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_eligible_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._eligible_brief_pause_registry_manifest_v2() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
        "schema":"investment.bounded-human-brief-registry","version":2,
        "publication_profile":"INCIDENT_PAUSE_SETTLED_ELIGIBLE_V2","global_registry_ready":false,
        "required_gates":[{"gate_code":"LEDGER_CUT_REPLAY_EXACT","source_profile":"NATIVE_LEDGER_PREFIX_V1",
            "source_schema":"dayu_platform.common_outcome_ledger_cuts"}],
        "required_profile_policy":{"security_audit_receipt_required":false,"threshold_rules":[]},
        "settlement_scope":"ELIGIBLE_WITH_SETTLEMENT_AND_NO_OPEN_OR_FAILED_CONTINUATION",
        "incident_scope":"NATIVE_T1_POSTING_IMBALANCE_WITHIN_LEDGER_PREFIX",
        "body_schema":"investment.bounded-human-brief","body_version":2,
        "evidence_schema":"investment.eligible-brief-evidence","evidence_version":1,
        "result":"PAUSE_AND_INVESTIGATE",
        "sources":[
            {"signature":"dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)",
             "sha256":"aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9","security_definer":false},
            {"signature":"dayu_platform._derive_proven_brief_pause_trace_v1(dayu_platform.human_decision_brief_inputs)",
             "sha256":"97926303761ce97ba738765ef075d4fe861d0aadad7b021dda39960b077897c4","security_definer":false},
            {"signature":"dayu_platform._build_eligible_brief_evidence_v1(uuid,uuid,bigint,character)",
             "sha256":"070726d936e69c941e5fcab6233d12bf3ba0bd94e4a81ad396460e17e9687d0a","security_definer":false},
            {"signature":"dayu_platform._eligible_brief_claim_document_v1(dayu_platform.agent_assessments,text)",
             "sha256":"9bbf8f72bb41165a09fce9316223bb8cc0f318c382807db5fb8176a47680b44d","security_definer":false},
            {"signature":"dayu_platform._read_brief_source_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits)",
             "sha256":"3f089099a47d0e73ecbec08d2775ca0cd56255bc69bab5fa10a351818da8e660","security_definer":false},
            {"signature":"dayu_platform._read_staged_ledger_incident_authority_v1(uuid,uuid,bigint,character)",
             "sha256":"a98888247ed824ac8a85af99a34336d1d76f0acb01db1806c660b1d842e75ca8","security_definer":true},
            {"signature":"dayu_platform._read_published_t1_ledger_integrity_v1(uuid,uuid,bigint,character)",
             "sha256":"d983927a3793043c27db8e54f3a32c0ec6af202496124e2e66b8239e15848d9e","security_definer":false}
        ]}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_eligible_brief_pause_profile_v2() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(dayu_platform._eligible_brief_pause_registry_manifest_v2()->'sources')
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
            OR has_function_privilege('dayu_eligible_brief_registry_reviewer',p.oid,'EXECUTE')
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='ELIGIBLE_BRIEF_PAUSE_PROFILE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=2),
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
ALTER TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 FORCE ROW LEVEL SECURITY;
CREATE POLICY eligible_brief_pause_review_v2 ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
    FOR INSERT TO dayu_eligible_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY eligible_brief_pause_review_read_v2 ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT SELECT ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 TO dayu_eligible_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_eligible_brief_pause_review_v2() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    wire bytea;
    document json;
    body jsonb;
    invalid constant text:='ELIGIBLE_BRIEF_PAUSE_REVIEW_INVALID';
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
          SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
          WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
            AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
            AND m.roleid='dayu_eligible_brief_registry_reviewer'::regrole
            AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
            AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=r.oid AND other.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='ELIGIBLE_BRIEF_PAUSE_REVIEW_DENIED'; END IF;
    PERFORM dayu_platform._assert_eligible_brief_pause_profile_v2();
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
            'DAYU_ELIGIBLE_BRIEF_PAUSE_REGISTRY_V2',dayu_platform._eligible_brief_pause_registry_manifest_v2())
       OR (gate.approved_at<=NEW.approved_at AND isfinite(gate.approved_at)
           AND body->'required_external_gate_codes'='["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
           AND body->'security_audit_receipt_required'='false'::jsonb AND body->'threshold_rules'='[]'::jsonb) IS NOT TRUE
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
CREATE FUNCTION dayu_platform._lock_eligible_brief_pause_input_v2(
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

CREATE FUNCTION dayu_platform._eligible_brief_native_incidents_v2(
    p_input dayu_platform.human_decision_brief_inputs,p_common dayu_platform.common_outcome_snapshots
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    i dayu_platform.human_decision_brief_input_items%ROWTYPE;
    event dayu_platform.human_decision_safety_incident_receipts%ROWTYPE;
    proof dayu_platform.ledger_integrity_incident_verifier_receipts%ROWTYPE;
    members jsonb:='[]';
    invalid constant text:='ELIGIBLE_BRIEF_PAUSE_INCIDENT_INVALID';
BEGIN
    FOR i IN SELECT x.* FROM dayu_platform.human_decision_brief_input_items x
        WHERE (x.tenant_id,x.brief_input_id,x.brief_input_version,x.brief_input_sha256,x.source_kind)
            =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'SAFETY_INCIDENT')
        ORDER BY x.input_item_ordinal
    LOOP
        SELECT e.* INTO STRICT event FROM dayu_platform.human_decision_safety_incident_receipts e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
               e.incident_id,e.incident_version,e.incident_sha256,e.incident_commit_ordinal,
               e.incident_manifest_root_sha256,e.incident_commit_sha256,e.incident_kind,e.incident_state,e.ledger_verification_kind)
            =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
              i.si_incident_id,i.si_incident_version,i.si_incident_sha256,i.si_incident_commit_ordinal,
              i.si_incident_manifest_root_sha256,i.si_incident_commit_sha256,'LEDGER_INTEGRITY','OPEN','POSTING_IMBALANCE');
        proof:=dayu_platform._read_staged_ledger_incident_authority_v1(
            event.tenant_id,event.ledger_receipt_id,event.ledger_receipt_version,event.ledger_receipt_sha256);
        IF (proof.tenant_id,proof.experiment_id,proof.experiment_version,proof.experiment_config_sha256,
            proof.ledger_receipt_id,proof.ledger_receipt_version,proof.ledger_receipt_sha256,
            proof.verification_kind,proof.observed_at)
           IS DISTINCT FROM (event.tenant_id,event.experiment_id,event.experiment_version,event.experiment_config_sha256,
            event.ledger_receipt_id,event.ledger_receipt_version,event.ledger_receipt_sha256,
            event.ledger_verification_kind,event.observed_at)
           OR (proof.created_at<=event.created_at AND event.created_at<=p_input.created_at) IS NOT TRUE
           OR NOT EXISTS (
               SELECT 1 FROM dayu_platform.shadow_ledger_transactions t
               JOIN dayu_platform.common_outcome_ledger_cuts c USING
                   (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256)
               WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
                      t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
                      t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,t.transaction_kind,t.effect_effect_kind,
                      c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256)
                   =(proof.tenant_id,proof.experiment_id,proof.experiment_version,proof.experiment_config_sha256,
                     proof.arm_id,proof.arm_code,proof.portfolio_id,proof.portfolio_version,proof.portfolio_sha256,
                     proof.ledger_transaction_id,proof.transaction_version,proof.transaction_fingerprint,'T1_RELEASE','SETTLEMENT',
                     p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
                 AND t.economic_commit_ordinal<=c.economic_commit_ordinal AND t.created_at<=c.cut_observed_at
           ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        members:=members||jsonb_build_array(jsonb_build_object('input_item_ordinal',i.input_item_ordinal,
            'input_item_sha256',i.input_item_sha256,'incident_id',event.incident_id,'incident_version',event.incident_version,
            'incident_sha256',event.incident_sha256,'ledger_receipt_id',proof.ledger_receipt_id,
            'ledger_receipt_version',proof.ledger_receipt_version,'ledger_receipt_sha256',proof.ledger_receipt_sha256,
            'ledger_transaction_id',proof.ledger_transaction_id,'transaction_version',proof.transaction_version,
            'transaction_fingerprint',proof.transaction_fingerprint,'verification_kind',proof.verification_kind));
    END LOOP;
    IF jsonb_array_length(members) IS DISTINCT FROM p_input.safety_incident_item_count
       OR jsonb_array_length(members)=0 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN members;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._build_eligible_brief_pause_v2(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
) RETURNS TABLE(trace dayu_platform.human_decision_brief_precedence_traces,brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    review dayu_platform.staged_eligible_brief_pause_registry_reviews_v2%ROWTYPE;
    gate record;
    policy record;
    evidence record;
    body jsonb;
    frame jsonb;
    incidents jsonb;
    invalid constant text:='ELIGIBLE_BRIEF_PAUSE_PROFILE_UNAVAILABLE';
BEGIN
    PERFORM dayu_platform._assert_eligible_brief_pause_profile_v2();
    IF (p_input.knowledge_commit_ordinal>0 AND p_input.safety_incident_item_count>0
        AND p_input.open_continuation_item_count=0 AND p_input.continuation_incident_item_count=0
        AND isfinite(p_created_at) AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,'SEALED',2);
    SELECT a.* INTO STRICT review FROM dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 a
    JOIN dayu_platform.staged_brief_external_gate_approvals_v1 g
      ON (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version,
          g.policy_bytes_sha256,g.review_id)=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.gate_profile_version,a.policy_bytes_sha256,a.gate_review_id)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,2)
      AND a.approved_at>=g.approved_at;
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT * INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common);
    IF (review.policy_bytes_sha256=policy.policy_bytes_sha256 AND review.registry_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_ELIGIBLE_BRIEF_PAUSE_REGISTRY_V2',dayu_platform._eligible_brief_pause_registry_manifest_v2())
        AND review.approved_at<least(common.created_at,common.return_observation_end_at)
        AND gate.gate_code='LEDGER_CUT_REPLAY_EXACT' AND gate.profile_code='NATIVE_LEDGER_PREFIX_V1'
        AND gate.profile_version=1 AND gate.full_registry_ready=false
        AND policy.brief_policy_body->'threshold_rules'='[]'::jsonb
        AND policy.brief_policy_body->'security_audit_receipt_required'='false'::jsonb) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT evidence FROM dayu_platform._build_eligible_brief_evidence_v1(
        p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256);
    body:=dayu_platform.parse_pg_retained_canonical_document_v1(evidence.evidence_bytes)::jsonb;
    incidents:=dayu_platform._eligible_brief_native_incidents_v2(p_input,common);
    trace:=dayu_platform._derive_proven_brief_pause_trace_v1(p_input);
    IF (trace.incident_id IS NOT NULL AND trace.precedence_ordinal=0 AND trace.matched
        AND trace.incident_kind='LEDGER_INTEGRITY'
        AND body->'matched_precedence_witness'->>'trace_sha256'=trace.trace_sha256::text
        AND EXISTS (SELECT 1 FROM jsonb_array_elements(incidents) i
            WHERE i->>'incident_id'=trace.incident_id::text AND i->>'incident_sha256'=trace.incident_sha256::text)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);
    trace.created_at:=p_created_at;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_TRACE_V2',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(trace)-'trace_sha256')));
    brief:=jsonb_populate_record(brief,to_jsonb(p_input));
    brief.matched_precedence_ordinal:=trace.precedence_ordinal;
    brief.matched_trace_sha256:=trace.trace_sha256;
    brief.brief_version:=1;
    brief.verdict:='PAUSE_AND_INVESTIGATE';
    brief.review_status:='REVIEW_REQUIRED';
    brief.executable:=false;
    brief.live_activation_allowed:=false;
    brief.writes_broker:=false;
    brief.algorithm_version:=2;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_INPUT_V2',
        frame||jsonb_build_array(p_input.brief_input_sha256,p_input.item_manifest_root_sha256,trace.trace_sha256,
            policy.policy_bytes_sha256,review.registry_sha256,review.review_id,review.review_sha256,review.gate_review_id,
            gate.evidence_sha256,evidence.evidence_sha256,incidents));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_ID_V2',
            frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',2,'scope','INCIDENT_PAUSE_SETTLED_ELIGIBLE_V2',
        'global_registry_ready',false,'registry_sha256',review.registry_sha256,'registry_review_id',review.review_id,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,'eligible_evidence_sha256',evidence.evidence_sha256,
        'eligible_evidence',body,'native_incident_authority',incidents,'matched_trace_sha256',trace.trace_sha256,
        'verdict',brief.verdict,'review_status',brief.review_status,'executable',false,'live_activation_allowed',false,
        'writes_broker',false),1);
    IF octet_length(brief.brief_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_BOUNDED_BRIEF_ROW_V2',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.persist_eligible_brief_pause_v2(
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
    input:=dayu_platform._lock_eligible_brief_pause_input_v2(p_tenant,p_input,p_version,p_hash);
    SELECT b.* INTO kept FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT * INTO STRICT wanted FROM dayu_platform._build_eligible_brief_pause_v2(input,coalesce(kept.created_at,clock_timestamp()));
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

ALTER FUNCTION dayu_platform._eligible_brief_pause_registry_manifest_v2() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_eligible_brief_pause_profile_v2() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_eligible_brief_pause_review_v2() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._lock_eligible_brief_pause_input_v2(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._eligible_brief_native_incidents_v2(
    dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_eligible_brief_pause_v2(
    dayu_platform.human_decision_brief_inputs,timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.persist_eligible_brief_pause_v2(uuid,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._eligible_brief_pause_registry_manifest_v2(),
    dayu_platform._assert_eligible_brief_pause_profile_v2(),dayu_platform._validate_eligible_brief_pause_review_v2(),
    dayu_platform._lock_eligible_brief_pause_input_v2(uuid,uuid,bigint,character),
    dayu_platform._eligible_brief_native_incidents_v2(dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots),
    dayu_platform._build_eligible_brief_pause_v2(dayu_platform.human_decision_brief_inputs,timestamptz),
    dayu_platform.persist_eligible_brief_pause_v2(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
         dayu_brief_gate_reviewer,dayu_bounded_brief_registry_reviewer,dayu_eligible_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_eligible_brief_pause_v2(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

CREATE TRIGGER eligible_brief_pause_review_v2 BEFORE INSERT ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_eligible_brief_pause_review_v2();
CREATE TRIGGER eligible_brief_pause_review_no_change_v2 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER eligible_brief_pause_review_no_truncate_v2 BEFORE TRUNCATE
    ON dayu_platform.staged_eligible_brief_pause_registry_reviews_v2
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 ENABLE ALWAYS TRIGGER eligible_brief_pause_review_v2;
ALTER TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 ENABLE ALWAYS TRIGGER eligible_brief_pause_review_no_change_v2;
ALTER TABLE dayu_platform.staged_eligible_brief_pause_registry_reviews_v2 ENABLE ALWAYS TRIGGER eligible_brief_pause_review_no_truncate_v2;

-- Replace only the exact V1 row guard in place, keeping its bound triggers,
-- invocation and pairing guard OIDs. Replays retain the V1 builder and bytes.
DO $verify$
DECLARE guard_oid oid:=to_regprocedure('dayu_platform._guard_bounded_brief_rows_v1()');
BEGIN
    PERFORM dayu_platform._assert_eligible_brief_pause_profile_v2();
    IF NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid=guard_oid
        AND p.proowner='dayu_platform_function_owner'::regrole AND NOT p.prosecdef
        AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='ab95d7105eb005e4c201776b9546372ef27655f4b6672c35d992c297277ecef8')
       OR (SELECT count(*) FROM pg_trigger t WHERE t.tgfoid=guard_oid AND t.tgtype=31 AND NOT t.tgisinternal
           AND t.tgname='guard_bounded_brief_row_v1' AND t.tgenabled='A'
           AND t.tgrelid IN ('dayu_platform.human_decision_briefs'::regclass,
                             'dayu_platform.human_decision_brief_precedence_traces'::regclass))<>2
       OR NOT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
           WHERE t.tgname='require_bounded_brief_pair_v1'
             AND t.tgrelid='dayu_platform.human_decision_brief_precedence_traces'::regclass
             AND t.tgenabled='A' AND t.tgtype=5 AND t.tgconstraint<>0 AND t.tgdeferrable AND t.tginitdeferred
             AND p.oid=to_regprocedure('dayu_platform._require_bounded_brief_pair_v1()')
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='f97f4709bf53aca29d8357e4b4aabd7c91d8f52dc791ee124aec1918563f6dd6') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='ELIGIBLE_BRIEF_PAUSE_PREDECESSOR_REQUIRED';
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
    IF input.knowledge_commit_ordinal>0 THEN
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
