-- P09 V2 的独立审阅事故暂停路径。沿用 Q69/Q60 原表、唯一性和原子提交。
CREATE ROLE dayu_p09_brief_registry_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_p09_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._p09_brief_pause_registry_manifest_v4() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
      "schema":"investment.bounded-human-brief-registry","version":4,
      "publication_profile":"P09_INCIDENT_PAUSE_SETTLED_ELIGIBLE_V4","global_registry_ready":false,
      "required_gate":{"gate_code":"LEDGER_CUT_REPLAY_EXACT","source_profile":"NATIVE_LEDGER_PREFIX_V1",
        "condition_group":"PAUSE","scope":"INDEPENDENT_SINGLE_EXPERIMENT_REVIEW"},
      "input_scope":"SEALED_P09_V2_SETTLED_ELIGIBLE_NATIVE_POSTING_IMBALANCE",
      "incident_scope":"PERMANENT_HISTORICAL_INCIDENT_IN_PRESENTLY_REPLAYABLE_LEDGER_PREFIX",
      "diagnostics_scope":"VERIFIED_ORDINAL_ZERO_WITNESS_WITH_NATIVE_RECOVERY_DISCLOSURE",
      "required_policy":{"security_audit_receipt_required":false,"threshold_rules":[]},
      "body_schema":"investment.bounded-human-brief","body_version":4,
      "sources":[
        {"signature":"dayu_platform._read_brief_p09_recovery_metrics_v1(uuid,uuid,bigint,character)",
         "sha256":"9caf2abfb87018171eee3263e1ad9ecd200ebefc272de84d40ba8ea77e7a4c96",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._prepare_brief_input_v2(uuid,uuid,bigint,character,uuid,bigint,character)",
         "sha256":"6045456848cfd3527528b580122c00f98fa7599672031442cef6bf504e9073f9",
         "security_definer":true,"volatility":"v","utc":true,"executor":"dayu_p09_brief_input_owner"},
        {"signature":"dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)",
         "sha256":"30531f50bfa66e3288becfc8abc5e8c80d84321eb6b6888385a0021db6ccd65f",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)",
         "sha256":"aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._eligible_brief_native_incidents_v2(dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots)",
         "sha256":"16e62f6b617ccd142f4cd331d04ebc8f084fd19f64153de0ae44c83e76884bfc",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._read_staged_ledger_incident_authority_v1(uuid,uuid,bigint,character)",
         "sha256":"a98888247ed824ac8a85af99a34336d1d76f0acb01db1806c660b1d842e75ca8",
         "security_definer":true,"volatility":"s","utc":false,"executor":"dayu_staged_ledger_incident_owner"},
        {"signature":"dayu_platform._read_published_t1_ledger_integrity_v1(uuid,uuid,bigint,character)",
         "sha256":"d983927a3793043c27db8e54f3a32c0ec6af202496124e2e66b8239e15848d9e",
         "security_definer":false,"volatility":"s","utc":true,"executor":"dayu_staged_q84_publisher"},
        {"signature":"dayu_platform._lock_eligible_brief_pause_input_v2(uuid,uuid,bigint,character)",
         "sha256":"82a2ce06881d2f2e65fde341130fbb2233427f137bcc3da7cf6c7b757ff2af0e",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._eligible_brief_claim_document_v1(dayu_platform.agent_assessments,text)",
         "sha256":"9bbf8f72bb41165a09fce9316223bb8cc0f318c382807db5fb8176a47680b44d",
         "security_definer":false,"volatility":"s","utc":true}
      ]}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_p09_brief_pause_profile_v4() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(dayu_platform._p09_brief_pause_registry_manifest_v4()->'sources')
            a(signature text,sha256 text,security_definer boolean,volatility text,utc boolean,executor text)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(a.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole OR p.prokind<>'f'
            OR p.prosecdef IS DISTINCT FROM a.security_definer
            OR p.provolatile::text IS DISTINCT FROM a.volatility
            OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256
            OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                || CASE WHEN a.utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
            OR ARRAY(SELECT x.grantee FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner
                ORDER BY x.grantee) IS DISTINCT FROM
                CASE WHEN a.executor IS NULL THEN ARRAY[]::oid[] ELSE ARRAY[to_regrole(a.executor)::oid] END
            OR EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner AND x.is_grantable)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_BRIEF_PAUSE_PROFILE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE TABLE dayu_platform.staged_p09_brief_pause_registry_reviews_v4 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=4),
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
ALTER TABLE dayu_platform.staged_p09_brief_pause_registry_reviews_v4 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_p09_brief_pause_registry_reviews_v4 FORCE ROW LEVEL SECURITY;
CREATE POLICY p09_brief_pause_review_v4 ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4
    FOR INSERT TO dayu_p09_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_brief_pause_review_read_v4 ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT SELECT ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4 TO dayu_p09_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_p09_brief_pause_review_v4() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    wire bytea;
    document json;
    body jsonb;
    invalid constant text:='P09_BRIEF_PAUSE_REVIEW_INVALID';
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
          SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
          WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
            AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
            AND m.roleid='dayu_p09_brief_registry_reviewer'::regrole
            AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
            AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=r.oid AND other.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='P09_BRIEF_PAUSE_REVIEW_DENIED'; END IF;
    PERFORM dayu_platform._assert_p09_brief_pause_profile_v4();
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
            'DAYU_P09_BRIEF_PAUSE_REGISTRY_V4',dayu_platform._p09_brief_pause_registry_manifest_v4())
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

-- 调用方先通过恢复读取器重放完整 V2 封存证据。这里只解决面向人工的披露。
CREATE FUNCTION dayu_platform._render_p09_settled_eligible_v4(
    brief dayu_platform.human_decision_brief_inputs,common dayu_platform.common_outcome_snapshots
) RETURNS jsonb
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cost dayu_platform.model_cost_sets%ROWTYPE;
    a dayu_platform.agent_assessments%ROWTYPE;
    leaf dayu_platform.human_decision_brief_input_items%ROWTYPE;
    bill record;
    item jsonb;
    parsed jsonb;
    manifest jsonb;
    items dayu_platform.human_decision_brief_input_items[];
    roots character(64)[];
    outcome_view jsonb;
    claims jsonb:='[]';
    bills jsonb:='[]';
    pair_census jsonb;
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    p_tenant uuid:=brief.tenant_id;
    invalid constant text:='P09_BRIEF_PAUSE_EVIDENCE_INVALID';
BEGIN
    SELECT c.* INTO STRICT cost FROM dayu_platform.model_cost_sets c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.horizon_id,c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
          common.horizon_id,common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,
          common.cost_set_sha256,common.evaluation_version) AND (c.state,c.row_version)=('SEALED',1);
    SELECT array_agg(i ORDER BY i.input_item_ordinal),
           jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.source_sha256,i.input_item_sha256)
               ORDER BY i.input_item_ordinal)
      INTO STRICT items,manifest
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
        =(p_tenant,brief.brief_input_id,brief.brief_input_version,brief.brief_input_sha256);
    IF cardinality(items) IS DISTINCT FROM brief.expected_item_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR a IN SELECT s.* FROM dayu_platform.agent_assessments s
        JOIN (SELECT DISTINCT i.ac_assessment_id,i.ac_assessment_version,i.ac_assessment_sha256
              FROM unnest(items) i WHERE i.source_kind='ASSESSMENT_CLAIM') l
          ON (s.assessment_id,s.assessment_version,s.assessment_sha256)
            =(l.ac_assessment_id,l.ac_assessment_version,l.ac_assessment_sha256)
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,s.state,s.row_version)
            =(p_tenant,common.experiment_id,common.experiment_version,common.experiment_config_sha256,'SEALED',1)
        ORDER BY s.decision_batch_id,s.unit_id,s.unit_version,s.assessment_id,s.assessment_version
    LOOP
        parsed:=dayu_platform._eligible_brief_claim_document_v1(a,common.horizon_id);
        IF NOT EXISTS (
            SELECT 1 FROM dayu_platform.agent_assessment_execution_evidence e
            WHERE (e.tenant_id,e.assessment_execution_evidence_id,e.evidence_version,e.evidence_sha256)
                =(a.tenant_id,a.assessment_execution_evidence_id,a.evidence_version,a.evidence_sha256)
              AND e.evidence_state IN ('VALIDATED','ABSTAINED') AND e.consumption_disposition='USABLE'
        ) OR a.content_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE',parsed) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        FOR leaf IN SELECT i.* FROM unnest(items) i
            JOIN dayu_platform.agent_assessment_claims c
              ON (c.tenant_id,c.assessment_id,c.assessment_version,c.claim_id,c.claim_sha256)
               =(i.tenant_id,i.ac_assessment_id,i.ac_assessment_version,i.ac_claim_id,i.ac_claim_sha256)
            WHERE i.source_kind='ASSESSMENT_CLAIM' AND (i.ac_assessment_id,i.ac_assessment_version)
                =(a.assessment_id,a.assessment_version) ORDER BY c.claim_ordinal
        LOOP
            SELECT jsonb_build_object('input_item_ordinal',leaf.input_item_ordinal,'input_item_sha256',leaf.input_item_sha256,
                'unit_id',leaf.ac_unit_id,'unit_version',leaf.ac_unit_version,'unit_sha256',leaf.ac_unit_sha256,
                'evidence_id',leaf.ac_assessment_execution_evidence_id,'evidence_version',leaf.ac_evidence_version,
                'evidence_sha256',leaf.ac_evidence_sha256,'assessment_id',a.assessment_id,'assessment_version',a.assessment_version,
                'assessment_sha256',a.assessment_sha256,'assessment_content_root_sha256',a.content_root_sha256,
                'claim_ordinal',c.claim_ordinal,'claim_id',c.claim_id,'claim_sha256',c.claim_sha256,
                'kind',c.claim_kind,'display_text',c.display_text,'citations',citations.documents)
            INTO STRICT item
            FROM dayu_platform.agent_assessment_claims c
            CROSS JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object('citation_ordinal',t.citation_ordinal,'citation_sha256',t.citation_sha256,
                    'bundle_id',i.evidence_bundle_id,'bundle_version',i.evidence_bundle_version,
                    'bundle_sha256',i.evidence_bundle_sha256,'bundle_item_ordinal',i.item_ordinal,'item_sha256',i.item_sha256,
                    'artifact_id',i.artifact_id,'artifact_version',i.artifact_version,
                    'artifact_content_sha256',i.artifact_content_sha256) ORDER BY t.citation_ordinal) AS documents
                FROM dayu_platform.agent_assessment_citations t
                JOIN dayu_platform.quant_evidence_bundle_items i
                  ON (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256,
                      i.item_ordinal,i.artifact_id,i.artifact_version,i.artifact_content_sha256,i.item_sha256)
                   =(t.tenant_id,t.evidence_bundle_id,t.evidence_bundle_version,t.evidence_bundle_sha256,
                     t.bundle_item_ordinal,t.artifact_id,t.artifact_version,t.artifact_content_sha256,t.item_sha256)
                WHERE (t.tenant_id,t.assessment_id,t.assessment_version,t.target_kind,t.target_claim_id)
                    =(c.tenant_id,c.assessment_id,c.assessment_version,'CLAIM',c.claim_id)
                HAVING count(*)>0
            ) citations
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version,c.claim_id,c.claim_sha256)
                =(p_tenant,a.assessment_id,a.assessment_version,leaf.ac_claim_id,leaf.ac_claim_sha256);
            claims:=claims||jsonb_build_array(item);
        END LOOP;
    END LOOP;
    IF jsonb_array_length(claims)<>brief.assessment_claim_item_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR leaf IN SELECT i.* FROM unnest(items) i WHERE i.source_kind='BILLING_STATUS' ORDER BY i.input_item_ordinal LOOP
        SELECT b.source_kind,b.request_receipt_sha256,r.cost_knowledge_commit_ordinal,r.cost_knowledge_commit_sha256,
               r.effective_charge_minor,r.currency,r.adjustment_minor,r.terminal_reservation_charged_minor,
               r.estimate_id,r.estimate_version,r.estimate_sha256 INTO STRICT bill
        FROM dayu_platform.provider_bill_matches b
        JOIN dayu_platform.model_invocation_cost_resolutions r
          ON (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
              r.invocation_id,r.invocation_version,r.intent_sha256,r.billing_source_generation,
              r.billing_source_id,r.billing_source_version,r.billing_source_sha256,r.billing_status)
           =(b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
             b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
             b.match_id,b.match_version,b.match_sha256,b.billing_status)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
               b.match_id,b.match_version,b.match_sha256,b.billing_status,
               r.cost_resolution_id,r.cost_resolution_version,r.cost_resolution_sha256,r.effective_cost_basis)
            =(p_tenant,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
              leaf.bs_invocation_id,leaf.bs_invocation_version,leaf.bs_invocation_intent_sha256,leaf.bs_bill_match_generation,
              leaf.bs_match_id,leaf.bs_match_version,leaf.bs_match_sha256,leaf.bs_billing_status,
              leaf.bs_cost_resolution_id,leaf.bs_cost_resolution_version,leaf.bs_cost_resolution_sha256,leaf.bs_effective_cost_basis);
        SELECT jsonb_agg(jsonb_build_object('ordinal',e.entry_ordinal,'entry_sha256',e.entry_sha256,
            'recipient_kind',e.recipient_kind,'arm_code',e.arm_recipient_arm_code,
            'weight_ppm',coalesce(e.arm_weight_ppm,e.shared_weight_ppm),
            'allocated_minor',coalesce(e.arm_allocated_minor,e.shared_allocated_minor)) ORDER BY e.entry_ordinal)
        INTO item FROM dayu_platform.model_cost_set_entries e
        WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version,e.cost_set_sha256,e.invocation_id,e.invocation_version,e.intent_sha256,
               e.cost_resolution_id,e.cost_resolution_version,e.cost_resolution_sha256)
            =(p_tenant,cost.cost_set_id,cost.cost_set_version,cost.cost_set_sha256,leaf.bs_invocation_id,leaf.bs_invocation_version,
              leaf.bs_invocation_intent_sha256,leaf.bs_cost_resolution_id,leaf.bs_cost_resolution_version,leaf.bs_cost_resolution_sha256);
        IF item IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        bills:=bills||jsonb_build_array(jsonb_build_object(
            'input_item_ordinal',leaf.input_item_ordinal,'input_item_sha256',leaf.input_item_sha256,
            'invocation_id',leaf.bs_invocation_id,'invocation_version',leaf.bs_invocation_version,
            'invocation_intent_sha256',leaf.bs_invocation_intent_sha256,
            'cost_resolution_id',leaf.bs_cost_resolution_id,'cost_resolution_version',leaf.bs_cost_resolution_version,
            'cost_resolution_sha256',leaf.bs_cost_resolution_sha256,'cost_knowledge_commit_ordinal',bill.cost_knowledge_commit_ordinal,
            'cost_knowledge_commit_sha256',bill.cost_knowledge_commit_sha256,
            'bill_match_generation',leaf.bs_bill_match_generation,'bill_match_id',leaf.bs_match_id,
            'bill_match_version',leaf.bs_match_version,'bill_match_sha256',leaf.bs_match_sha256,
            'billing_source_kind',bill.source_kind,'request_receipt_sha256',bill.request_receipt_sha256,
            'effective_basis',leaf.bs_effective_cost_basis,'billing_status',leaf.bs_billing_status,
            'currency',bill.currency,'effective_minor',bill.effective_charge_minor,'resolution_delta_minor',bill.adjustment_minor,
            'terminal_reservation_charged_minor',bill.terminal_reservation_charged_minor,
            'configured_estimate_id',bill.estimate_id,'configured_estimate_version',bill.estimate_version,
            'configured_estimate_sha256',bill.estimate_sha256,
            'billing_limitation',CASE
                WHEN leaf.bs_effective_cost_basis='ACTUAL' AND leaf.bs_billing_status='MATCHED' THEN NULL
                ELSE 'ACTUAL_MATCHED_BILL_NOT_AVAILABLE_AT_CUT' END,'allocations',item));
    END LOOP;

    WITH family(ordinal,domain,source_rows,disclosure) AS (
        SELECT 1,'PORTFOLIO_OUTCOMES',
            jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o)) ORDER BY array_position(arms,o.arm_code::text)),
            jsonb_agg(jsonb_build_object('arm_id',o.arm_id,'arm_code',o.arm_code,'portfolio_id',o.portfolio_id,
                'portfolio_version',o.portfolio_version,'portfolio_sha256',o.portfolio_sha256,
                'portfolio_snapshot_sha256',o.portfolio_snapshot_sha256,'outcome_sha256',o.outcome_sha256,
                'return_ppm',o.return_ppm,'drawdown_ppm',o.drawdown_ppm,'turnover_ppm',o.turnover_ppm,
                'exposure_ppm',o.exposure_ppm,'fee_minor',o.fee_minor,'model_cost_minor',o.model_cost_minor)
                ORDER BY array_position(arms,o.arm_code::text))
        FROM dayu_platform.portfolio_outcomes o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        UNION ALL
        SELECT 2,'UNIT_OUTCOMES',jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
                ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text)),
            jsonb_agg(jsonb_build_object('unit_id',o.unit_id,'unit_version',o.unit_version,'unit_sha256',o.unit_sha256,
                'arm_code',o.arm_code,'itt_state',o.itt_state,'eligibility',o.eligibility_result,
                'ineligible_reason',o.ineligible_reason,'missing_reason',o.missing_reason,
                'realized_metric_ppm',o.realized_metric_ppm,'outcome_sha256',o.outcome_sha256)
                ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text))
        FROM dayu_platform.unit_outcomes o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        UNION ALL
        SELECT 3,'PAIR_COMPARISONS',jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
                ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,
                  array_position(arms,o.left_arm_code::text),array_position(arms,o.right_arm_code::text)),
            jsonb_agg(jsonb_build_object('unit_id',o.unit_id,'unit_version',o.unit_version,'unit_sha256',o.unit_sha256,
                'left_arm_code',o.left_arm_code,'right_arm_code',o.right_arm_code,'comparison_state',o.comparison_state,
                'missing_reason',o.missing_reason,'metric_code',o.metric_code,'delta_value',o.delta_value::text,
                'comparison_sha256',o.comparison_sha256) ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,
                  array_position(arms,o.left_arm_code::text),array_position(arms,o.right_arm_code::text))
        FROM dayu_platform.pair_deltas o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        UNION ALL
        SELECT 4,'CALIBRATION_METRICS',jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
                ORDER BY o.metric_code COLLATE "C",o.decision_bucket COLLATE "C",o.confidence_lower_ppm,
                    o.confidence_upper_ppm,o.bucket_key_sha256 COLLATE "C"),
            jsonb_agg(jsonb_build_object('metric_code',o.metric_code,'decision_bucket',o.decision_bucket,
                'confidence_lower_ppm',o.confidence_lower_ppm,'confidence_upper_ppm',o.confidence_upper_ppm,
                'bucket_key_sha256',o.bucket_key_sha256,'denominator_count',o.denominator_count,
                'numerator_count',o.numerator_count,'weighted_error_sum_ppm',o.weighted_error_sum_ppm,
                'metric_value_ppm',o.metric_value_ppm,'metric_sha256',o.metric_sha256)
                ORDER BY o.metric_code COLLATE "C",o.decision_bucket COLLATE "C",o.confidence_lower_ppm,
                    o.confidence_upper_ppm,o.bucket_key_sha256 COLLATE "C")
        FROM dayu_platform.assessment_calibration_metrics o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
    )
    SELECT array_agg(dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_'||f.domain||'_V1',coalesce(f.source_rows,'[]'))
                     ORDER BY f.ordinal),
           jsonb_object_agg(lower(f.domain),coalesce(f.disclosure,'[]'))
    INTO roots,outcome_view FROM family f;
    IF roots IS DISTINCT FROM ARRAY[common.portfolio_outcome_manifest_root_sha256,common.unit_outcome_manifest_root_sha256,
                      common.pair_comparison_manifest_root_sha256,common.calibration_metric_manifest_root_sha256] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT coalesce(jsonb_agg(jsonb_build_object('left_arm_code',g.left_arm,'right_arm_code',g.right_arm,
            'unit_count',g.total,'comparable_count',g.comparable,'missing_count',g.total-g.comparable)
            ORDER BY array_position(arms,g.left_arm),array_position(arms,g.right_arm)),'[]')
    INTO pair_census FROM (
        SELECT o.left_arm_code::text AS left_arm,o.right_arm_code::text AS right_arm,count(*) AS total,
            count(*) FILTER (WHERE o.comparison_state='COMPARABLE') AS comparable
        FROM dayu_platform.pair_deltas o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        GROUP BY o.left_arm_code,o.right_arm_code
    ) g;
    RETURN jsonb_build_object(
        'schema','investment.p09-settled-eligible-evidence','version',1,
        'input_item_manifest',manifest,'assessment_claims',claims,
        'billing_limitation_mode',brief.billing_limitation_mode,'billing',bills,
        'cost_set',jsonb_build_object('currency',cost.cost_base_currency,
            'total_effective_minor',cost.total_effective_cost_minor,'entry_count',cost.expected_entry_count,
            'entry_manifest_root_sha256',cost.entry_manifest_root_sha256,
            'invocation_population_root_sha256',cost.invocation_population_manifest_root_sha256),
        'materialized_unit_count',common.materialized_unit_count,
        'paired_cohort_counts',pair_census,'outcomes',outcome_view);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._build_p09_brief_pause_v4(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
) RETURNS TABLE(trace dayu_platform.human_decision_brief_precedence_traces,brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    review dayu_platform.staged_p09_brief_pause_registry_reviews_v4%ROWTYPE;
    incident dayu_platform.human_decision_brief_input_items%ROWTYPE;
    gate record;
    policy record;
    recovery record;
    recovery_body jsonb;
    profile_evidence jsonb;
    incident_evidence jsonb;
    source_ref jsonb;
    source_input jsonb;
    diagnostics jsonb;
    diagnostic_root character(64);
    frame jsonb;
    invalid constant text:='P09_BRIEF_PAUSE_PROFILE_UNAVAILABLE';
BEGIN
    PERFORM dayu_platform._assert_p09_brief_pause_profile_v4();
    IF (p_input.brief_input_version=2 AND p_input.knowledge_commit_ordinal>0
        AND p_input.safety_incident_item_count>0 AND p_input.open_continuation_item_count=0
        AND p_input.continuation_incident_item_count=0 AND isfinite(p_created_at)
        AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,'SEALED',2)
      AND s.cost_set_state='SEALED' AND s.expected_forward_snapshot_count>0;
    SELECT a.* INTO STRICT review FROM dayu_platform.staged_p09_brief_pause_registry_reviews_v4 a
    JOIN dayu_platform.staged_brief_external_gate_approvals_v1 g
      ON (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version,
          g.policy_bytes_sha256,g.review_id)=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.gate_profile_version,a.policy_bytes_sha256,a.gate_review_id)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,4)
      AND a.approved_at>=g.approved_at;
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT * INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common);
    IF (review.policy_bytes_sha256=policy.policy_bytes_sha256 AND review.registry_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_P09_BRIEF_PAUSE_REGISTRY_V4',dayu_platform._p09_brief_pause_registry_manifest_v4())
        AND review.approved_at<least(common.created_at,common.return_observation_end_at)
        AND gate.gate_code='LEDGER_CUT_REPLAY_EXACT' AND gate.profile_code='NATIVE_LEDGER_PREFIX_V1'
        AND gate.profile_version=1 AND gate.full_registry_ready=false
        AND policy.brief_policy_body->'threshold_rules'='[]'::jsonb
        AND policy.brief_policy_body->'security_audit_receipt_required'='false'::jsonb) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    -- 恢复读取器先以冻结 V2 计划校验容量、Q68/Q72 及全部 Q78/Q75、Q81/Q80 源。
    SELECT * INTO STRICT recovery FROM dayu_platform._read_brief_p09_recovery_metrics_v1(
        p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256);
    recovery_body:=dayu_platform.parse_pg_retained_canonical_document_v1(recovery.evidence_bytes)::jsonb;
    IF (recovery.open_continuation_overdue=false
        AND (recovery_body->>'complete_obligation_count')::bigint>0
        AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(recovery_body->'members') m
            WHERE m->>'latest_state' IS DISTINCT FROM 'SETTLED')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    incident_evidence:=dayu_platform._eligible_brief_native_incidents_v2(p_input,common);
    profile_evidence:=dayu_platform._render_p09_settled_eligible_v4(p_input,common);
    SELECT i.* INTO STRICT incident FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'SAFETY_INCIDENT')
    ORDER BY i.input_item_ordinal LIMIT 1;
    source_ref:=jsonb_build_object('input_item_ordinal',incident.input_item_ordinal,
        'source_kind',incident.source_kind,'input_item_sha256',incident.input_item_sha256);
    source_input:=jsonb_build_object('brief_input_id',p_input.brief_input_id,
        'brief_input_version',p_input.brief_input_version,'brief_input_sha256',p_input.brief_input_sha256);
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);

    -- 这里封存已审阅范围内的原生见证。完整 P09 查验注册表仍未准入。
    diagnostics:=jsonb_build_object(
        'scope','REVIEWED_INCIDENT_PAUSE_WITH_NATIVE_RECOVERY','incident_sources',incident_evidence,
        'policy_bytes_sha256',policy.policy_bytes_sha256,'ledger_gate_evidence_sha256',gate.evidence_sha256,
        'recovery_evidence_sha256',recovery.evidence_sha256,
        'materialized_unit_count',common.materialized_unit_count,
        'minimum_materialized_unit_count',policy.brief_policy_body->'minimum_materialized_unit_count',
        'verified_first_match',jsonb_build_object('precedence_ordinal',0,'condition_code','PAUSE_SAFETY_OR_INTEGRITY',
            'condition_value',true,'primary_source',source_ref));
    diagnostic_root:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_P09_INCIDENT_PAUSE_DIAGNOSTICS_V4',
        frame||jsonb_build_array(source_input,diagnostics));

    trace:=jsonb_populate_record(trace,to_jsonb(p_input));
    trace.precedence_ordinal:=0;
    trace.condition_code:='PAUSE_SAFETY_OR_INTEGRITY';
    trace.matched:=true;
    trace.created_at:=p_created_at;
    trace.input_item_ordinal:=incident.input_item_ordinal;
    trace.input_item_sha256:=incident.input_item_sha256;
    trace.incident_id:=incident.si_incident_id;
    trace.incident_version:=incident.si_incident_version;
    trace.incident_kind:=incident.si_incident_kind;
    trace.incident_state:=incident.si_incident_state;
    trace.incident_commit_ordinal:=incident.si_incident_commit_ordinal;
    trace.incident_manifest_root_sha256:=incident.si_incident_manifest_root_sha256;
    trace.incident_commit_sha256:=incident.si_incident_commit_sha256;
    trace.incident_sha256:=incident.si_incident_sha256;
    trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-incident-pause-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',0,'condition_code',trace.condition_code,'condition_value',true,
        'primary_source',source_ref,'bounded_diagnostic_root_sha256',diagnostic_root,
        'primary_predicate',json_build_object('kind','SYSTEM_RULE','code','SAFETY_INCIDENT_OPEN'),
        'primary_observed',json_build_object('kind','BOOLEAN','value',true)),1);
    trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-incident-pause-threshold','schema_version',1,'required_condition_value',true,
        'precedence_ordinal',0,'primary_comparison','EQUAL',
        'primary_threshold',json_build_object('kind','BOOLEAN','value',false)),1);
    IF octet_length(trace.observed_value_bytes) NOT BETWEEN 1 AND 4096
       OR octet_length(trace.threshold_value_bytes) NOT BETWEEN 1 AND 4096 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_BRIEF_PAUSE_TRACE_V4',frame||jsonb_build_array(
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
    brief.algorithm_version:=4;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_BRIEF_PAUSE_INPUT_V4',
        frame||jsonb_build_array(source_input,p_input.item_manifest_root_sha256,trace.trace_sha256,
            policy.policy_bytes_sha256,review.registry_sha256,review.review_id,review.review_sha256,review.gate_review_id,
            gate.evidence_sha256,recovery.evidence_sha256,diagnostic_root,profile_evidence));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_P09_BRIEF_PAUSE_ID_V4',
            frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',4,'scope','P09_INCIDENT_PAUSE_SETTLED_ELIGIBLE_V4',
        'global_registry_ready',false,'registry_sha256',review.registry_sha256,'registry_review_id',review.review_id,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,'native_incident_authority',incident_evidence,
        'p09_recovery_evidence_sha256',recovery.evidence_sha256,'p09_recovery_evidence',recovery_body,
        'eligible_evidence',profile_evidence,'bounded_diagnostic_root_sha256',diagnostic_root,'diagnostics',diagnostics,
        'matched_trace_sha256',trace.trace_sha256,'verdict',brief.verdict,'review_status',brief.review_status,
        'executable',false,'live_activation_allowed',false,'writes_broker',false),1);
    IF octet_length(brief.brief_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_BRIEF_PAUSE_ROW_V4',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.persist_p09_brief_incident_pause_v4(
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
    SELECT * INTO STRICT wanted FROM dayu_platform._build_p09_brief_pause_v4(input,coalesce(kept.created_at,clock_timestamp()));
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

ALTER FUNCTION dayu_platform._p09_brief_pause_registry_manifest_v4() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_p09_brief_pause_profile_v4() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_p09_brief_pause_review_v4() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._render_p09_settled_eligible_v4(
    dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_p09_brief_pause_v4(dayu_platform.human_decision_brief_inputs,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.persist_p09_brief_incident_pause_v4(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._p09_brief_pause_registry_manifest_v4(),
    dayu_platform._assert_p09_brief_pause_profile_v4(),dayu_platform._validate_p09_brief_pause_review_v4(),
    dayu_platform._render_p09_settled_eligible_v4(
        dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots),
    dayu_platform._build_p09_brief_pause_v4(dayu_platform.human_decision_brief_inputs,timestamptz),
    dayu_platform.persist_p09_brief_incident_pause_v4(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_p09_brief_incident_pause_v4(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

CREATE TRIGGER p09_brief_pause_review_v4 BEFORE INSERT ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_p09_brief_pause_review_v4();
CREATE TRIGGER p09_brief_pause_review_no_change_v4 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER p09_brief_pause_review_no_truncate_v4 BEFORE TRUNCATE
    ON dayu_platform.staged_p09_brief_pause_registry_reviews_v4
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_p09_brief_pause_registry_reviews_v4 ENABLE ALWAYS TRIGGER p09_brief_pause_review_v4;
ALTER TABLE dayu_platform.staged_p09_brief_pause_registry_reviews_v4 ENABLE ALWAYS TRIGGER p09_brief_pause_review_no_change_v4;
ALTER TABLE dayu_platform.staged_p09_brief_pause_registry_reviews_v4 ENABLE ALWAYS TRIGGER p09_brief_pause_review_no_truncate_v4;

-- 只接续已经核对的 V3 守卫，保持原触发器绑定、原子约束及旧三个分支。
DO $verify$
DECLARE guard_oid oid:=to_regprocedure('dayu_platform._guard_bounded_brief_rows_v1()');
BEGIN
    PERFORM dayu_platform._assert_p09_brief_pause_profile_v4();
    IF NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid=guard_oid
        AND p.proowner='dayu_platform_function_owner'::regrole AND NOT p.prosecdef
        AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') ='28834de07fbba4fbbb051c180c689ffda208d04d9c7464f43ed9c17555f87838')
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
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_BRIEF_PAUSE_PREDECESSOR_REQUIRED';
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
    IF input.brief_input_version=2 THEN
        input:=dayu_platform._lock_eligible_brief_pause_input_v2(
            NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        SELECT * INTO STRICT pair FROM dayu_platform._build_p09_brief_pause_v4(input,NEW.created_at);
    ELSIF (input.knowledge_commit_ordinal,input.safety_incident_item_count)=(0,0) THEN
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
