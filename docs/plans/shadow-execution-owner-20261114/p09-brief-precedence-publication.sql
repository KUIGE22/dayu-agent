-- 持久发布审批绑定已封存 Q09、原账本门槛和本版本的来源目录。
CREATE FUNCTION dayu_platform._p09_precedence_registry_manifest_v9() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
    "schema": "investment.bounded-human-brief-registry",
    "version": 9,
    "publication_profile": "P09_NATIVE_PRECEDENCE_V9",
    "global_registry_ready": false,
    "required_gate": {
        "gate_code": "LEDGER_CUT_REPLAY_EXACT",
        "source_profile": "NATIVE_LEDGER_PREFIX_V1",
        "condition_group": "PAUSE",
        "scope": "INDEPENDENT_SINGLE_EXPERIMENT_REVIEW"
    },
    "input_scope": "SEALED_NATIVE_P09_V2_WITH_SUPPORTED_SELECTORS",
    "authority": "ORIGINAL_E02_NATIVE_Q68_PRECEDENCE_PREFIX",
    "required_policy": {
        "security_audit_receipt_required": false,
        "threshold_selector_kinds": [
            "COST_SET_TOTAL_MINOR",
            "PORTFOLIO_METRIC",
            "COHORT_RATE",
            "PAIR_MEAN_DELTA_PPM",
            "CALIBRATION_METRIC"
        ]
    },
    "body_schema": "investment.bounded-human-brief",
    "body_version": 9,
    "sources": [
        {
            "signature": "dayu_platform._guard_bounded_brief_rows_v1()",
            "sha256": "7d518661f02b943d6de1c20eeb33e40b909b3fa19e2113ec9dc442b900d964a5",
            "alternate_sha256": "fbfb89b2f4ee322e0f1bc5f997243da007013fb3d3477a5a8f93964008ebce18",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._require_bounded_brief_pair_v1()",
            "sha256": "eeb1d8eb1069cf25bcd4e63e3f692b2e32e620733247197c8a5b85867d9d8c65",
            "security_definer": true,
            "volatility": "v",
            "utc": false
        },
        {
            "signature": "dayu_platform.persist_p09_brief_precedence_v9(uuid,uuid,bigint,character)",
            "sha256": "d3ccb9d8f42bb49f9453151932e9dd5ccc36e079e1eeb48a25f9e29051afbc95",
            "security_definer": true,
            "volatility": "v",
            "utc": true,
            "executor": "dayu_platform_system_executor"
        },
        {
            "signature": "dayu_platform._read_brief_p09_recovery_metrics_v1(uuid,uuid,bigint,character)",
            "sha256": "9caf2abfb87018171eee3263e1ad9ecd200ebefc272de84d40ba8ea77e7a4c96",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._prepare_brief_input_v2(uuid,uuid,bigint,character,uuid,bigint,character)",
            "sha256": "6045456848cfd3527528b580122c00f98fa7599672031442cef6bf504e9073f9",
            "security_definer": true,
            "volatility": "v",
            "utc": true,
            "executor": "dayu_p09_brief_input_owner"
        },
        {
            "signature": "dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)",
            "sha256": "30531f50bfa66e3288becfc8abc5e8c80d84321eb6b6888385a0021db6ccd65f",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)",
            "sha256": "aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._lock_eligible_brief_pause_input_v2(uuid,uuid,bigint,character)",
            "sha256": "82a2ce06881d2f2e65fde341130fbb2233427f137bcc3da7cf6c7b757ff2af0e",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._eligible_brief_claim_document_v1(dayu_platform.agent_assessments,text)",
            "sha256": "9bbf8f72bb41165a09fce9316223bb8cc0f318c382807db5fb8176a47680b44d",
            "security_definer": false,
            "volatility": "s",
            "utc": true
        },
        {
            "signature": "dayu_platform._render_p09_settled_eligible_v4(dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots)",
            "sha256": "2949407ea249af1a643f1f412f8e708fac52e68d78f8f08e811ddf8cacabb724",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._select_p09_brief_precedence_v1(boolean,boolean,boolean,boolean,boolean,boolean)",
            "sha256": "73c0ef8591441f2528b8c588745c8a17b6d693d7979a921d8351f977dd147df4",
            "security_definer": false,
            "volatility": "i",
            "utc": false
        },
        {
            "signature": "dayu_platform._read_p09_brief_precedence_evidence_v2(uuid,uuid,bigint,character)",
            "sha256": "df614037eb8aa08331c490622d3c61c9d4b7f36be9ab4bde3bd36f7b138670da",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)",
            "sha256": "db2cddba6158f0ef5f3e528bbaa9313a5c751fdf08220a5f9e0477afdd6174e8",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._read_p09_aggregate_threshold_rules_v1(uuid,uuid,bigint,character)",
            "sha256": "bf5ee10b2eec102c986fbd2683034dd55a8cd30b574aec75f31ff61ca05bdb4c",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._read_p09_aggregate_threshold_witness_v1(dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots,jsonb)",
            "sha256": "3273bc125394a202e33b888e29f49f5ec98aaa1c07d0b87667ae62c8eb54b63e",
            "security_definer": false,
            "volatility": "s",
            "utc": true
        },
        {
            "signature": "dayu_platform._build_p09_brief_precedence_v9(dayu_platform.human_decision_brief_inputs,timestamp with time zone)",
            "sha256": "84eea26f4baae10304148e132078cb993bc0fceea645beb55a953db7eed0a5a8",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        }
    ]
}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_p09_precedence_profile_v9() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(dayu_platform._p09_precedence_registry_manifest_v9()->'sources')
            a(signature text,sha256 text,alternate_sha256 text,security_definer boolean,volatility text,utc boolean,executor text)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(a.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole OR p.prokind<>'f'
            OR p.prosecdef IS DISTINCT FROM a.security_definer
            OR p.provolatile::text IS DISTINCT FROM a.volatility
            OR (encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256
                AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.alternate_sha256)
            OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                || CASE WHEN a.utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
            OR ARRAY(SELECT x.grantee FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner
                ORDER BY x.grantee) IS DISTINCT FROM
                CASE WHEN a.executor IS NULL THEN ARRAY[]::oid[] ELSE ARRAY[to_regrole(a.executor)::oid] END
            OR EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner AND x.is_grantable)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_PRECEDENCE_PROFILE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE TABLE dayu_platform.staged_p09_precedence_registry_reviews_v9 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=9),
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
ALTER TABLE dayu_platform.staged_p09_precedence_registry_reviews_v9 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_p09_precedence_registry_reviews_v9 FORCE ROW LEVEL SECURITY;
CREATE POLICY p09_precedence_review_v9 ON dayu_platform.staged_p09_precedence_registry_reviews_v9
    FOR INSERT TO dayu_p09_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_precedence_review_read_v9 ON dayu_platform.staged_p09_precedence_registry_reviews_v9
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT SELECT ON dayu_platform.staged_p09_precedence_registry_reviews_v9 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_p09_precedence_registry_reviews_v9 TO dayu_p09_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_p09_precedence_review_v9() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    parent dayu_platform.quant_policy_snapshots%ROWTYPE;
    document json;
    body jsonb;
    invalid constant text:='P09_PRECEDENCE_REVIEW_INVALID';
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
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='P09_PRECEDENCE_REVIEW_DENIED'; END IF;
    PERFORM dayu_platform._assert_p09_precedence_profile_v9();
    SELECT g.* INTO STRICT gate FROM dayu_platform.staged_brief_external_gate_approvals_v1 g
    WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,1);
    SELECT p.* INTO STRICT parent
    FROM dayu_platform.quant_experiments e JOIN dayu_platform.quant_policy_snapshots p
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          gate.policy_snapshot_id,gate.policy_snapshot_version,gate.policy_snapshot_sha256)
      AND p.state='SEALED' AND isfinite(p.sealed_at) FOR SHARE OF p;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(parent.policy_bytes);
    IF to_regprocedure('dayu_platform._validate_mixed_o08_brief_policy_v1(dayu_platform.quant_policy_snapshots)') IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM dayu_o08_policy_source.seal_receipts_v1 r
            WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
            =(parent.tenant_id,parent.policy_snapshot_id,parent.policy_snapshot_version,parent.policy_snapshot_sha256)) THEN
            PERFORM dayu_platform._validate_mixed_o08_brief_policy_v1(parent);
        ELSE
            PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(document);
        END IF;
    ELSE
        PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(document);
    END IF;
    body:=dayu_platform.parse_pg_retained_canonical_document_v1(dayu_platform.decode_pg_retained_canonical_base64_v1(
        document->'brief_policy'->>'canonical_bytes_base64'))::jsonb;
    NEW.approved_at:=clock_timestamp();
    IF (NEW.policy_bytes_sha256,NEW.gate_review_id) IS DISTINCT FROM (gate.policy_bytes_sha256,gate.review_id)
       OR NEW.policy_bytes_sha256::text IS DISTINCT FROM encode(sha256(parent.policy_bytes),'hex')
       OR NEW.registry_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_P09_PRECEDENCE_REGISTRY_V9',dayu_platform._p09_precedence_registry_manifest_v9())
       OR (gate.approved_at<=NEW.approved_at AND isfinite(gate.approved_at)
           AND body->'required_external_gate_codes'='["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
           AND body->'security_audit_receipt_required'='false'::jsonb AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(body->'threshold_rules') rule
               WHERE (rule->'selector'->>'kind' IN ('COST_SET_TOTAL_MINOR','PORTFOLIO_METRIC',
                   'COHORT_RATE','PAIR_MEAN_DELTA_PPM','CALIBRATION_METRIC')) IS NOT TRUE)
           AND (jsonb_array_length(body->'threshold_rules')>0 OR document->>'billing_limitation_mode'<>'REQUIRE_ACTUAL_ALWAYS'))
           IS NOT TRUE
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

ALTER FUNCTION dayu_platform._p09_precedence_registry_manifest_v9() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_p09_precedence_profile_v9() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_p09_precedence_review_v9() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._p09_precedence_registry_manifest_v9(),
    dayu_platform._assert_p09_precedence_profile_v9(),dayu_platform._validate_p09_precedence_review_v9()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;

CREATE TRIGGER p09_precedence_review_v9 BEFORE INSERT ON dayu_platform.staged_p09_precedence_registry_reviews_v9
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_p09_precedence_review_v9();
CREATE TRIGGER p09_precedence_review_no_change_v9 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_p09_precedence_registry_reviews_v9
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER p09_precedence_review_no_truncate_v9 BEFORE TRUNCATE
    ON dayu_platform.staged_p09_precedence_registry_reviews_v9
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_p09_precedence_registry_reviews_v9 ENABLE ALWAYS TRIGGER p09_precedence_review_v9;
ALTER TABLE dayu_platform.staged_p09_precedence_registry_reviews_v9 ENABLE ALWAYS TRIGGER p09_precedence_review_no_change_v9;
ALTER TABLE dayu_platform.staged_p09_precedence_registry_reviews_v9 ENABLE ALWAYS TRIGGER p09_precedence_review_no_truncate_v9;

-- 只接续已经核对的 V3 守卫，保持原触发器绑定、原子约束及旧三个分支。

-- Q68 来源核对后，以相同首匹配前缀构建原 Q69/Q60。发布器负责单事务和锁序。
CREATE FUNCTION dayu_platform._build_p09_brief_precedence_v9(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
) RETURNS TABLE(traces dayu_platform.human_decision_brief_precedence_traces[],brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    review dayu_platform.staged_p09_precedence_registry_reviews_v9%ROWTYPE;
    rule_source dayu_platform.human_decision_brief_input_items%ROWTYPE;
    policy_source dayu_platform.human_decision_brief_input_items%ROWTYPE;
    trace dayu_platform.human_decision_brief_precedence_traces%ROWTYPE;
    verified record;
    policy record;
    evidence jsonb;
    choice jsonb;
    source jsonb;
    frame jsonb;
    trace_manifest jsonb;
    witnesses_hash char(64);
    invalid constant text:='P09_BRIEF_PRECEDENCE_PUBLICATION_UNAVAILABLE';
BEGIN
    PERFORM dayu_platform._assert_p09_precedence_profile_v9();
    IF (p_input.state='SEALED' AND p_input.row_version=1 AND p_input.brief_input_version=2
        AND isfinite(p_created_at) AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,'SEALED',2);
    SELECT a.* INTO STRICT review FROM dayu_platform.staged_p09_precedence_registry_reviews_v9 a
    JOIN dayu_platform.staged_brief_external_gate_approvals_v1 g
      ON (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version,
          g.policy_bytes_sha256,g.review_id)=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.gate_profile_version,a.policy_bytes_sha256,a.gate_review_id)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,9)
      AND a.approved_at>=g.approved_at AND a.approved_at<least(common.created_at,common.return_observation_end_at);
    SELECT r.* INTO STRICT verified FROM dayu_platform._read_p09_brief_precedence_evidence_v2(
        p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256) r;
    IF review.policy_bytes_sha256::text IS DISTINCT FROM verified.witnesses->>'policy_bytes_sha256'
       OR review.registry_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
           'DAYU_P09_PRECEDENCE_REGISTRY_V9',dayu_platform._p09_precedence_registry_manifest_v9()) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    witnesses_hash:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_PRECEDENCE_WITNESSES_V9',verified.witnesses);
    SELECT p.* INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common) p;
    evidence:=dayu_platform._render_p09_settled_eligible_v4(p_input,common);
    SELECT i.* INTO STRICT policy_source FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'POLICY_SNAPSHOT');
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);

    traces:=ARRAY[]::dayu_platform.human_decision_brief_precedence_traces[];
    FOR choice IN SELECT a.value FROM jsonb_array_elements(verified.precedence_prefix) a(value) LOOP
        source:=NULL;
        IF (choice->>'matched')::boolean THEN
            CASE choice->>'condition_code'
            WHEN 'PAUSE_SAFETY_OR_INTEGRITY' THEN
                SELECT j.value INTO source FROM jsonb_array_elements(verified.witnesses->'items') j(value)
                WHERE j.value->>'source_kind'='SAFETY_INCIDENT'
                    OR (j.value->>'source_kind'='BILLING_STATUS' AND
                        (j.value->>'billing_status'='CONFLICT' OR (p_input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS'
                        AND (j.value->>'effective_basis',j.value->>'billing_status') IS DISTINCT FROM ('ACTUAL','MATCHED'))))
                ORDER BY (j.value->>'source_kind'<>'SAFETY_INCIDENT'),
                    (j.value->>'billing_status' IS DISTINCT FROM 'CONFLICT'),(j.value->>'input_item_ordinal')::integer LIMIT 1;
            WHEN 'CONTINUE_OPEN_OR_SAMPLE' THEN
                SELECT j.value INTO source FROM jsonb_array_elements(verified.witnesses->'items') j(value)
                WHERE j.value->>'source_kind'='OPEN_CONTINUATION' AND j.value->'overdue'='true'::jsonb
                ORDER BY (j.value->>'input_item_ordinal')::integer LIMIT 1;
            WHEN 'CONTINUE_PROMOTION_NOT_MET' THEN
                SELECT j.value INTO source FROM jsonb_array_elements(verified.witnesses->'items') j(value)
                WHERE j.value->>'source_kind'='BILLING_STATUS' AND p_input.billing_limitation_mode='REQUIRE_ACTUAL_FOR_PROMOTION'
                    AND (j.value->>'effective_basis',j.value->>'billing_status') IS DISTINCT FROM ('ACTUAL','MATCHED')
                ORDER BY (j.value->>'input_item_ordinal')::integer LIMIT 1;
            ELSE NULL;
            END CASE;
            IF source IS NULL AND choice->>'condition_code' IN ('PAUSE_SAFETY_OR_INTEGRITY','CONTINUE_PROMOTION_NOT_MET') THEN
                SELECT j.value INTO STRICT source FROM jsonb_array_elements(verified.witnesses->'threshold_rules') j(value)
                WHERE (choice->>'condition_code'='PAUSE_SAFETY_OR_INTEGRITY' AND j.value->'pause_required'='true'::jsonb)
                    OR (choice->>'condition_code'='CONTINUE_PROMOTION_NOT_MET'
                        AND j.value->'requirement_met'='false'::jsonb AND j.value->>'purpose'='PROMOTION')
                ORDER BY (j.value->>'rule_ordinal')::integer LIMIT 1;
            END IF;
        END IF;
        IF source IS NULL THEN
            rule_source:=policy_source;
        ELSE
            SELECT i.* INTO STRICT rule_source FROM dayu_platform.human_decision_brief_input_items i
            WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,
                   i.input_item_ordinal,i.input_item_sha256,i.source_sha256)
                =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,
                  (source->>'input_item_ordinal')::integer,(source->>'input_item_sha256')::char(64),
                  (source->>'source_sha256')::char(64));
        END IF;
        trace:=jsonb_populate_record(NULL::dayu_platform.human_decision_brief_precedence_traces,to_jsonb(p_input)-ARRAY[
            'incident_commit_ordinal','incident_manifest_root_sha256','incident_commit_sha256']);
        trace.precedence_ordinal:=(choice->>'precedence_ordinal')::integer;
        trace.condition_code:=choice->>'condition_code';
        trace.matched:=(choice->>'matched')::boolean;
        trace.created_at:=p_created_at;
        trace.input_item_ordinal:=rule_source.input_item_ordinal;
        trace.input_item_sha256:=rule_source.input_item_sha256;
        IF rule_source.source_kind='SAFETY_INCIDENT' THEN
            trace.incident_id:=rule_source.si_incident_id;
            trace.incident_version:=rule_source.si_incident_version;
            trace.incident_kind:=rule_source.si_incident_kind;
            trace.incident_state:=rule_source.si_incident_state;
            trace.incident_commit_ordinal:=rule_source.si_incident_commit_ordinal;
            trace.incident_manifest_root_sha256:=rule_source.si_incident_manifest_root_sha256;
            trace.incident_commit_sha256:=rule_source.si_incident_commit_sha256;
            trace.incident_sha256:=rule_source.si_incident_sha256;
        END IF;
        trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'schema_name','investment.staged-p09-precedence-observation','schema_version',1,
            'condition',choice,'facts',verified.facts,'witnesses_sha256',witnesses_hash,
            'source_kind',rule_source.source_kind,'source_sha256',rule_source.source_sha256,
            'source',source),1);
        trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'schema_name','investment.staged-p09-precedence-threshold','schema_version',1,'required_condition_value',true,
            'brief_policy_sha256',p_input.brief_policy_sha256,'policy_bytes_sha256',review.policy_bytes_sha256,
            'condition_code',trace.condition_code),1);
        IF octet_length(trace.observed_value_bytes) NOT BETWEEN 1 AND 4096
           OR octet_length(trace.threshold_value_bytes) NOT BETWEEN 1 AND 4096 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
        END IF;
        trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_PRECEDENCE_TRACE_V9',frame||jsonb_build_array(
            dayu_platform._outcome_projection_json_v1(to_jsonb(trace)-'trace_sha256')));
        traces:=array_append(traces,trace);
    END LOOP;
    IF trace.matched IS NOT TRUE OR cardinality(traces) IS DISTINCT FROM trace.precedence_ordinal+1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    SELECT jsonb_agg(jsonb_build_array(t.precedence_ordinal,t.trace_sha256) ORDER BY t.precedence_ordinal)
      INTO trace_manifest FROM unnest(traces) t;
    brief:=jsonb_populate_record(NULL::dayu_platform.human_decision_briefs,to_jsonb(p_input));
    brief.matched_precedence_ordinal:=trace.precedence_ordinal;
    brief.matched_trace_sha256:=trace.trace_sha256;
    brief.brief_version:=1;
    brief.verdict:=choice->>'verdict';
    brief.review_status:='REVIEW_REQUIRED';
    brief.executable:=false;
    brief.live_activation_allowed:=false;
    brief.writes_broker:=false;
    brief.algorithm_version:=9;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_PRECEDENCE_INPUT_V9',
        frame||jsonb_build_array(p_input.brief_input_sha256,p_input.item_manifest_root_sha256,trace_manifest,
            review.registry_sha256,review.review_id,review.review_sha256,review.gate_review_id,witnesses_hash,evidence));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_P09_PRECEDENCE_BRIEF_ID_V9',
            frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',9,'scope','P09_NATIVE_PRECEDENCE_V9',
        'global_registry_ready',false,'registry_sha256',review.registry_sha256,'registry_review_id',review.review_id,
        'precedence_witnesses',verified.witnesses,'precedence_prefix',verified.precedence_prefix,
        'precedence_trace_manifest',trace_manifest,'eligible_evidence',evidence,
        'open_continuation_item_count',p_input.open_continuation_item_count,
        'next_shadow_envelope',CASE WHEN brief.verdict='PROMOTE_MORE_SHADOW'
            THEN policy.brief_policy_body->'next_shadow_envelope' END,
        'matched_trace_sha256',trace.trace_sha256,'verdict',brief.verdict,'review_status',brief.review_status,
        'executable',false,'live_activation_allowed',false,'writes_broker',false),1);
    IF octet_length(brief.brief_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_PRECEDENCE_ROW_V9',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.persist_p09_brief_precedence_v9(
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
    input:=dayu_platform._lock_eligible_brief_pause_input_v2(p_tenant,p_input,p_version,p_hash);
    SELECT b.* INTO kept FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT * INTO STRICT wanted FROM dayu_platform._build_p09_brief_precedence_v9(
        input,coalesce(kept.created_at,clock_timestamp()));
    IF kept.brief_id IS NULL AND traces IS NULL THEN
        INSERT INTO dayu_platform.human_decision_brief_precedence_traces
            SELECT t.* FROM unnest(wanted.traces) t ORDER BY t.precedence_ordinal;
        INSERT INTO dayu_platform.human_decision_briefs SELECT ((wanted.brief)).* RETURNING * INTO STRICT kept;
        SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
        WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    END IF;
    IF kept IS DISTINCT FROM wanted.brief OR traces IS DISTINCT FROM wanted.traces THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN kept;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BOUNDED_BRIEF_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._build_p09_brief_precedence_v9(dayu_platform.human_decision_brief_inputs,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.persist_p09_brief_precedence_v9(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._build_p09_brief_precedence_v9(dayu_platform.human_decision_brief_inputs,timestamptz),
    dayu_platform.persist_p09_brief_precedence_v9(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_p09_brief_precedence_v9(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

DO $install$
DECLARE
    prior_guard pg_proc%ROWTYPE;
    deferred_guard pg_proc%ROWTYPE;
    prior_assertion pg_proc%ROWTYPE;
    before_text text;
    after_text text;
    successor text;
    expected_succ char(64);
    invalid constant text:='P09_PRECEDENCE_PUBLICATION_PREDECESSOR_REQUIRED';
    branch constant text:=$branch$    IF input.brief_input_version=2 AND EXISTS (
        SELECT 1 FROM dayu_platform.staged_p09_precedence_registry_reviews_v9 r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
            =(input.tenant_id,input.experiment_id,input.experiment_version,input.experiment_config_sha256)
    ) THEN
        input:=dayu_platform._lock_eligible_brief_pause_input_v2(
            NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        SELECT * INTO STRICT pair FROM dayu_platform._build_p09_brief_precedence_v9(input,NEW.created_at);
        IF (TG_TABLE_NAME='human_decision_brief_precedence_traces' AND EXISTS (
            SELECT 1 FROM unnest(pair.traces) t WHERE to_jsonb(NEW)=to_jsonb(t)
        )) OR (TG_TABLE_NAME='human_decision_briefs' AND to_jsonb(NEW)=to_jsonb(pair.brief)) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
$branch$;
    deferred_begin constant text:=$old$BEGIN
    IF NOT EXISTS$old$;
    deferred_next constant text:=$new$DECLARE
    brief dayu_platform.human_decision_briefs%ROWTYPE;
    prefix dayu_platform.human_decision_brief_precedence_traces[];
    selection_valid boolean;
BEGIN
    SELECT b.* INTO brief FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256,b.algorithm_version)
        =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256,9);
    IF FOUND THEN
        SELECT array_agg(t ORDER BY t.precedence_ordinal),bool_and(t.matched=(t.precedence_ordinal=brief.matched_precedence_ordinal))
          INTO prefix,selection_valid FROM dayu_platform.human_decision_brief_precedence_traces t
        WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256)
            =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        IF (selection_valid AND cardinality(prefix)=brief.matched_precedence_ordinal+1
            AND ((prefix[cardinality(prefix)]).precedence_ordinal,(prefix[cardinality(prefix)]).trace_sha256)
                =(brief.matched_precedence_ordinal,brief.matched_trace_sha256)
            AND NOT EXISTS (SELECT 1 FROM unnest(prefix) WITH ORDINALITY t
                WHERE t.precedence_ordinal<>t.ordinality-1)
            AND NEW IS NOT DISTINCT FROM prefix[NEW.precedence_ordinal+1]) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
        END IF;
        RETURN NULL;
    END IF;
    IF NOT EXISTS$new$;
    assertion_before constant text:=$old$            OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256$old$;
    assertion_after constant text:=$new$            OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256 AND NOT (
                a.signature='dayu_platform._guard_bounded_brief_rows_v1()'
                AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='fbfb89b2f4ee322e0f1bc5f997243da007013fb3d3477a5a8f93964008ebce18'
                AND to_regprocedure('dayu_platform._build_p09_brief_precedence_v9(dayu_platform.human_decision_brief_inputs,timestamp with time zone)') IS NOT NULL
            )$new$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT prior_guard FROM pg_proc WHERE oid='dayu_platform._guard_bounded_brief_rows_v1()'::regprocedure;
    SELECT * INTO STRICT deferred_guard FROM pg_proc WHERE oid='dayu_platform._require_bounded_brief_pair_v1()'::regprocedure;
    IF prior_guard.proowner<>'dayu_platform_function_owner'::regrole OR prior_guard.prosecdef
       OR deferred_guard.proowner<>'dayu_platform_function_owner'::regrole OR NOT deferred_guard.prosecdef
       OR prior_guard.prorettype<>'trigger'::regtype OR deferred_guard.prorettype<>'trigger'::regtype
       OR encode(sha256(convert_to(deferred_guard.prosrc,'UTF8')),'hex')<>'f97f4709bf53aca29d8357e4b4aabd7c91d8f52dc791ee124aec1918563f6dd6'
       OR (SELECT count(*) FROM pg_trigger t WHERE t.tgfoid=prior_guard.oid
            AND t.tgname='guard_bounded_brief_row_v1' AND t.tgenabled='A' AND t.tgtype=31
            AND t.tgqual IS NULL AND t.tgnargs=0 AND NOT t.tgisinternal
            AND t.tgrelid IN ('dayu_platform.human_decision_briefs'::regclass,
                              'dayu_platform.human_decision_brief_precedence_traces'::regclass))<>2
       OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgfoid=deferred_guard.oid
            AND t.tgname='require_bounded_brief_pair_v1' AND t.tgenabled='A' AND t.tgtype=5
            AND t.tgdeferrable AND t.tginitdeferred AND NOT t.tgisinternal
            AND t.tgqual IS NULL AND t.tgnargs=0 AND t.tgconstraint<>0
            AND t.tgrelid='dayu_platform.human_decision_brief_precedence_traces'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    CASE encode(sha256(convert_to(prior_guard.prosrc,'UTF8')),'hex')
    WHEN 'f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e' THEN
        before_text:=$start$    IF input.brief_input_version=2 THEN$start$;
        expected_succ:='7d518661f02b943d6de1c20eeb33e40b909b3fa19e2113ec9dc442b900d964a5';
    WHEN 'ac43ce561fdd0079ee9bc3c99ee2797ed65fdedd938dc43bbc0ce925dd09b483' THEN
        before_text:=$start$    IF (input.brief_input_version,input.incident_commit_ordinal,input.safety_incident_item_count,$start$;
        expected_succ:='fbfb89b2f4ee322e0f1bc5f997243da007013fb3d3477a5a8f93964008ebce18';
        SELECT * INTO STRICT prior_assertion FROM pg_proc
        WHERE oid='dayu_platform._assert_p09_settled_billing_profile_v7()'::regprocedure;
        IF encode(sha256(convert_to(prior_assertion.prosrc,'UTF8')),'hex')<>'86aa2fd0a4fd3e3ad8f8beeae6d2290ed405dc16ba39d9a124a468ce8d52f6bd' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    ELSE
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END CASE;
    successor:=replace(prior_guard.prosrc,before_text,branch||before_text);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex') IS DISTINCT FROM expected_succ::text THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(prior_guard.oid),prior_guard.prosrc,successor);
    successor:=replace(deferred_guard.prosrc,deferred_begin,deferred_next);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'eeb1d8eb1069cf25bcd4e63e3f692b2e32e620733247197c8a5b85867d9d8c65' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(deferred_guard.oid),deferred_guard.prosrc,successor);
    IF prior_assertion.oid IS NOT NULL THEN
        successor:=replace(prior_assertion.prosrc,assertion_before,assertion_after);
        IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'924db55b844b76fc19ca11d85c4b0ce4527fb4767a655b632c0c4620ebdc06b5' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        EXECUTE replace(pg_get_functiondef(prior_assertion.oid),prior_assertion.prosrc,successor);
        PERFORM dayu_platform._assert_p09_settled_billing_profile_v7();
    END IF;
    PERFORM dayu_platform._assert_p09_precedence_profile_v9();
END;
$install$;
