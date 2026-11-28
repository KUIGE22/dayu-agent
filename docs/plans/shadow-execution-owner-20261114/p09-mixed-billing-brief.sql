-- Q60/Q69 暂停分支采用已独立审核的原账本门槛和同批 Q68/Q72。
CREATE FUNCTION dayu_platform._validate_mixed_o08_brief_policy_v1(p_policy dayu_platform.quant_policy_snapshots)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    retained dayu_platform.quant_policy_snapshots;
BEGIN
    retained:=(SELECT r.sealed_policy FROM dayu_o08_policy_source.seal_receipts_v1 r
        WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
            =(p_policy.tenant_id,p_policy.policy_snapshot_id,p_policy.policy_snapshot_version,p_policy.policy_snapshot_sha256));
    IF retained IS DISTINCT FROM p_policy OR (p_policy.state,p_policy.row_version)
        IS DISTINCT FROM ('SEALED',1::bigint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='P09_SETTLED_BILLING_O08_POLICY_INVALID';
    END IF;
    PERFORM dayu_platform._check_staged_o08_full34_v1(
        dayu_platform.parse_pg_retained_canonical_document_v1(p_policy.policy_bytes));
END;
$body$;
ALTER FUNCTION dayu_platform._validate_mixed_o08_brief_policy_v1(dayu_platform.quant_policy_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._validate_mixed_o08_brief_policy_v1(dayu_platform.quant_policy_snapshots)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;

-- 账本审批按原生封存回执选择对应的策略校验器。旧策略沿用原闭文档分派。
DO $o08_gate$
DECLARE
    predecessor pg_proc%ROWTYPE;
    definition text;
    successor text;
    invalid constant text:='P09_SETTLED_BILLING_LEDGER_GATE_PREDECESSOR_REQUIRED';
    prior_check constant text:=$old$    PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(policy_document);$old$;
    next_check constant text:=$new$    IF EXISTS (
        SELECT 1 FROM dayu_o08_policy_source.seal_receipts_v1 r
        WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
            =(policy.tenant_id,policy.policy_snapshot_id,policy.policy_snapshot_version,policy.policy_snapshot_sha256)
    ) THEN
        PERFORM dayu_platform._validate_mixed_o08_brief_policy_v1(policy);
    ELSE
        PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(policy_document);
    END IF;$new$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT predecessor FROM pg_proc
    WHERE oid='dayu_platform._validate_brief_ledger_gate_approval_v1()'::regprocedure;
    IF predecessor.proowner<>'dayu_platform_function_owner'::regrole OR NOT predecessor.prosecdef
       OR predecessor.prorettype<>'trigger'::regtype
       OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex')<>'3f49bc82283513580bbc7faf477054ef6b383ec34efa817bbdac37fa11b3d614'
       OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgfoid=predecessor.oid AND t.tgenabled='A'
           AND t.tgname='staged_brief_external_gate_approval_v1' AND t.tgtype=7
           AND t.tgrelid='dayu_platform.staged_brief_external_gate_approvals_v1'::regclass
           AND t.tgnargs=0 AND t.tgqual IS NULL AND NOT t.tgisinternal) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=replace(predecessor.prosrc,prior_check,next_check);
    definition:=pg_get_functiondef(predecessor.oid);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'bad0b20c28daa4f241bf9a67c1c5b89b87c7cf56851a57bab3010f6fc3d3be45'
       OR length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(definition,predecessor.prosrc,successor);
END;
$o08_gate$;

CREATE FUNCTION dayu_platform._p09_settled_billing_registry_manifest_v7() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
    "schema": "investment.bounded-human-brief-registry",
    "version": 7,
    "publication_profile": "P09_SETTLED_BILLING_PAUSE_V7",
    "global_registry_ready": false,
    "required_gate": {
        "gate_code": "LEDGER_CUT_REPLAY_EXACT",
        "source_profile": "NATIVE_LEDGER_PREFIX_V1",
        "condition_group": "PAUSE",
        "scope": "INDEPENDENT_SINGLE_EXPERIMENT_REVIEW"
    },
    "input_scope": "SEALED_MIXED_P09_V2_SETTLED_AND_STRICT_BILLING",
    "incident_scope": "EXACT_GENESIS_WITH_NO_INCIDENT_AT_CUT",
    "matched_condition": "PAUSE_SAFETY_OR_INTEGRITY",
    "verdict": "PAUSE_AND_INVESTIGATE",
    "required_policy": {
        "security_audit_receipt_required": false,
        "threshold_rules": [],
        "billing_limitation_mode": "REQUIRE_ACTUAL_ALWAYS"
    },
    "body_schema": "investment.bounded-human-brief",
    "body_version": 7,
    "sources": [
        {
            "signature": "dayu_platform._validate_mixed_o08_brief_policy_v1(dayu_platform.quant_policy_snapshots)",
            "sha256": "d623b5e699c8777d9835d7cfe4f002ab879b91c45cac6d0ca2f731925d2a01f4",
            "security_definer": false,
            "volatility": "s",
            "utc": true
        },
        {
            "signature": "dayu_platform._validate_brief_ledger_gate_approval_v1()",
            "sha256": "bad0b20c28daa4f241bf9a67c1c5b89b87c7cf56851a57bab3010f6fc3d3be45",
            "security_definer": true,
            "volatility": "v",
            "utc": false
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
            "signature": "dayu_platform._read_brief_mixed_settled_kind_v1(dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)",
            "sha256": "dfbf88428f26e45f2ee69d4e07a2dc2ce7e2d46cffd5b22014d6e342c96e98ca",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._read_brief_continuation_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamp with time zone)",
            "sha256": "4e1e6ba56b50b2aea9e289d2809f0ea888569240272ffa5a7b3ccf04301f8b64",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._verify_brief_terminal_observation_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_checkpoint_observation_receipts)",
            "sha256": "cc1a156a4b202b20ffd661afd86f61d8fd3c6c5aec68a8939dcaace7e6538105",
            "security_definer": false,
            "volatility": "s",
            "utc": true
        },
        {
            "signature": "dayu_platform._assert_mixed_cancelled_cut_checkpoint_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_continuation_checkpoints)",
            "sha256": "a6827d8bcb92d11b8a5c9429f04b7cd695746c94a78dcce6e6e7c645e90efc58",
            "security_definer": false,
            "volatility": "s",
            "utc": true
        },
        {
            "signature": "dayu_platform._build_p09_settled_billing_pause_v7(dayu_platform.human_decision_brief_inputs,timestamp with time zone)",
            "sha256": "5e1bdd5cf15714b9651db9acf540b1423f939d610241431c52d38e1d50d25ee6",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform._guard_bounded_brief_rows_v1()",
            "sha256": "ac43ce561fdd0079ee9bc3c99ee2797ed65fdedd938dc43bbc0ce925dd09b483",
            "security_definer": false,
            "volatility": "v",
            "utc": true
        },
        {
            "signature": "dayu_platform.persist_p09_settled_billing_pause_v7(uuid,uuid,bigint,character)",
            "sha256": "9a9f534588dc1ac70b91d4e0b8fc4dcdf9e1e5c214e7cd94137991be43b656ad",
            "security_definer": true,
            "volatility": "v",
            "utc": true,
            "executor": "dayu_platform_system_executor"
        }
    ]
}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_p09_settled_billing_profile_v7() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(dayu_platform._p09_settled_billing_registry_manifest_v7()->'sources')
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
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_SETTLED_BILLING_PAUSE_PROFILE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE TABLE dayu_platform.staged_p09_settled_billing_registry_reviews_v7 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=7),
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
ALTER TABLE dayu_platform.staged_p09_settled_billing_registry_reviews_v7 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_p09_settled_billing_registry_reviews_v7 FORCE ROW LEVEL SECURITY;
CREATE POLICY p09_settled_billing_review_v7 ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7
    FOR INSERT TO dayu_p09_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_settled_billing_review_read_v7 ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT SELECT ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7 TO dayu_p09_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_p09_settled_billing_review_v7() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    parent dayu_platform.quant_policy_snapshots%ROWTYPE;
    document json;
    body jsonb;
    invalid constant text:='P09_SETTLED_BILLING_REVIEW_INVALID';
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
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='P09_SETTLED_BILLING_REVIEW_DENIED'; END IF;
    PERFORM dayu_platform._assert_p09_settled_billing_profile_v7();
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
    PERFORM dayu_platform._validate_mixed_o08_brief_policy_v1(parent);
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(parent.policy_bytes);
    body:=dayu_platform.parse_pg_retained_canonical_document_v1(dayu_platform.decode_pg_retained_canonical_base64_v1(
        document->'brief_policy'->>'canonical_bytes_base64'))::jsonb;
    NEW.approved_at:=clock_timestamp();
    IF (NEW.policy_bytes_sha256,NEW.gate_review_id) IS DISTINCT FROM (gate.policy_bytes_sha256,gate.review_id)
       OR NEW.policy_bytes_sha256::text IS DISTINCT FROM encode(sha256(parent.policy_bytes),'hex')
       OR NEW.registry_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_P09_SETTLED_BILLING_REGISTRY_V7',dayu_platform._p09_settled_billing_registry_manifest_v7())
       OR (gate.approved_at<=NEW.approved_at AND isfinite(gate.approved_at)
           AND body->'required_external_gate_codes'='["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
           AND body->'security_audit_receipt_required'='false'::jsonb AND body->'threshold_rules'='[]'::jsonb
           AND document->>'billing_limitation_mode'='REQUIRE_ACTUAL_ALWAYS') IS NOT TRUE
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


ALTER FUNCTION dayu_platform._p09_settled_billing_registry_manifest_v7() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_p09_settled_billing_profile_v7() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_p09_settled_billing_review_v7() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._p09_settled_billing_registry_manifest_v7(),
    dayu_platform._assert_p09_settled_billing_profile_v7(),dayu_platform._validate_p09_settled_billing_review_v7()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;

CREATE TRIGGER p09_settled_billing_review_v7 BEFORE INSERT ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_p09_settled_billing_review_v7();
CREATE TRIGGER p09_settled_billing_review_no_change_v7 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER p09_settled_billing_review_no_truncate_v7 BEFORE TRUNCATE
    ON dayu_platform.staged_p09_settled_billing_registry_reviews_v7
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_p09_settled_billing_registry_reviews_v7 ENABLE ALWAYS TRIGGER p09_settled_billing_review_v7;
ALTER TABLE dayu_platform.staged_p09_settled_billing_registry_reviews_v7 ENABLE ALWAYS TRIGGER p09_settled_billing_review_no_change_v7;
ALTER TABLE dayu_platform.staged_p09_settled_billing_registry_reviews_v7 ENABLE ALWAYS TRIGGER p09_settled_billing_review_no_truncate_v7;

-- 只接续已经核对的 V3 守卫，保持原触发器绑定、原子约束及旧三个分支。
-- Q68 已封存全部结算且原策略要求 ACTUAL 时，直接以账单证据执行第一优先级。
CREATE FUNCTION dayu_platform._build_p09_settled_billing_pause_v7(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
) RETURNS TABLE(trace dayu_platform.human_decision_brief_precedence_traces,brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    review dayu_platform.staged_p09_settled_billing_registry_reviews_v7%ROWTYPE;
    billing dayu_platform.human_decision_brief_input_items%ROWTYPE;
    gate record;
    policy record;
    recovery record;
    recovery_body jsonb;
    evidence jsonb;
    selected_bill jsonb;
    billing_evidence jsonb;
    source_input jsonb;
    source_ref jsonb;
    frame jsonb;
    predicate text;
    profile constant text:='P09_SETTLED_BILLING_PAUSE_V7';
    invalid constant text:='P09_SETTLED_BILLING_PAUSE_PROFILE_UNAVAILABLE';
BEGIN
    PERFORM dayu_platform._assert_p09_settled_billing_profile_v7();
    IF (p_input.brief_input_version=2 AND p_input.knowledge_commit_ordinal>0
        AND p_input.incident_commit_ordinal=0 AND p_input.safety_incident_item_count=0
        AND p_input.open_continuation_item_count=0 AND p_input.continuation_incident_item_count=0
        AND p_input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS' AND p_input.billing_status_item_count>0
        AND isfinite(p_created_at) AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,'SEALED',2)
      AND s.cost_set_state='SEALED' AND s.expected_forward_snapshot_count>0
      AND EXISTS (
          SELECT 1 FROM dayu_platform.staged_unit_realized_metric_approvals_v1 a
          WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
                 a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
              =(s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
                s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
            AND a.method_bytes=dayu_platform._unit_mixed_metric_method_v1()
      );
    SELECT a.* INTO STRICT review FROM dayu_platform.staged_p09_settled_billing_registry_reviews_v7 a
    JOIN dayu_platform.staged_brief_external_gate_approvals_v1 g
      ON (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version,
          g.policy_bytes_sha256,g.review_id)=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.gate_profile_version,a.policy_bytes_sha256,a.gate_review_id)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,7)
      AND a.approved_at>=g.approved_at;
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT * INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common);
    IF (review.policy_bytes_sha256=policy.policy_bytes_sha256 AND review.registry_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_P09_SETTLED_BILLING_REGISTRY_V7',dayu_platform._p09_settled_billing_registry_manifest_v7())
        AND review.approved_at<least(common.created_at,common.return_observation_end_at)
        AND gate.gate_code='LEDGER_CUT_REPLAY_EXACT' AND gate.profile_code='NATIVE_LEDGER_PREFIX_V1'
        AND gate.profile_version=1 AND gate.full_registry_ready=false
        AND policy.brief_policy_body->'threshold_rules'='[]'::jsonb
        AND policy.brief_policy_body->'security_audit_receipt_required'='false'::jsonb) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    -- 原读者复验证明 Q68/Q72 和完整知识链，此处只选择已认证的第一条暂停证据。
    SELECT * INTO STRICT recovery FROM dayu_platform._read_brief_p09_recovery_metrics_v1(
        p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256);
    recovery_body:=dayu_platform.parse_pg_retained_canonical_document_v1(recovery.evidence_bytes)::jsonb;
    IF (recovery.open_continuation_overdue=false
        AND (recovery_body->>'complete_obligation_count')::bigint>0
        AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(recovery_body->'members') m
            WHERE m->>'latest_state' IS DISTINCT FROM 'SETTLED')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT i.* INTO STRICT billing FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'BILLING_STATUS')
      AND (i.bs_effective_cost_basis,i.bs_billing_status) IS DISTINCT FROM ('ACTUAL','MATCHED')
    ORDER BY (i.bs_billing_status='CONFLICT') DESC,i.input_item_ordinal LIMIT 1;
    predicate:=CASE WHEN billing.bs_billing_status='CONFLICT' THEN 'BILLING_CONFLICT' ELSE 'BILLING_ACTUAL_ALWAYS' END;
    evidence:=dayu_platform._render_p09_settled_eligible_v4(p_input,common);
    SELECT b.value INTO STRICT selected_bill FROM jsonb_array_elements(evidence->'billing') b(value)
    WHERE (b.value->>'input_item_ordinal')::integer=billing.input_item_ordinal
      AND (b.value->>'input_item_sha256',b.value->>'effective_basis',b.value->>'billing_status')
        =(billing.input_item_sha256::text,billing.bs_effective_cost_basis::text,billing.bs_billing_status::text);
    source_ref:=jsonb_build_object('input_item_ordinal',billing.input_item_ordinal,'source_kind',billing.source_kind,
        'input_item_sha256',billing.input_item_sha256,'source_sha256',billing.source_sha256);
    billing_evidence:=jsonb_build_object('predicate',predicate,'source',source_ref,
        'billing_limitation_mode',p_input.billing_limitation_mode,'retained_bill',selected_bill);
    source_input:=jsonb_build_object('brief_input_id',p_input.brief_input_id,
        'brief_input_version',p_input.brief_input_version,'brief_input_sha256',p_input.brief_input_sha256);
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);

    trace:=jsonb_populate_record(trace,to_jsonb(p_input)-ARRAY[
        'incident_commit_ordinal','incident_manifest_root_sha256','incident_commit_sha256']);
    trace.precedence_ordinal:=0;
    trace.condition_code:='PAUSE_SAFETY_OR_INTEGRITY';
    trace.matched:=true;
    trace.created_at:=p_created_at;
    trace.input_item_ordinal:=billing.input_item_ordinal;
    trace.input_item_sha256:=billing.input_item_sha256;
    trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-settled-billing-pause-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',0,'condition_code',trace.condition_code,'condition_value',true,
        'primary_source',source_ref,'primary_predicate',predicate,'effective_basis',billing.bs_effective_cost_basis,
        'billing_status',billing.bs_billing_status),1);
    trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-settled-billing-pause-threshold','schema_version',1,
        'required_condition_value',true,'required_effective_basis','ACTUAL','required_billing_status','MATCHED',
        'policy_bytes_sha256',policy.policy_bytes_sha256,'brief_policy_sha256',p_input.brief_policy_sha256),1);
    IF octet_length(trace.observed_value_bytes) NOT BETWEEN 1 AND 4096
       OR octet_length(trace.threshold_value_bytes) NOT BETWEEN 1 AND 4096 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_SETTLED_BILLING_TRACE_V7',frame||jsonb_build_array(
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
    brief.algorithm_version:=7;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_SETTLED_BILLING_INPUT_V7',
        frame||jsonb_build_array(source_input,p_input.item_manifest_root_sha256,trace.trace_sha256,
            policy.policy_bytes_sha256,review.registry_sha256,review.review_id,review.review_sha256,review.gate_review_id,
            gate.evidence_sha256,recovery.evidence_sha256,billing_evidence,evidence));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_P09_SETTLED_BILLING_ID_V7',
            frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',7,'scope',profile,'global_registry_ready',false,
        'registry_sha256',review.registry_sha256,'registry_review_id',review.review_id,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,
        'p09_recovery_evidence_sha256',recovery.evidence_sha256,'p09_recovery_evidence',recovery_body,
        'eligible_evidence',evidence,'primary_billing_pause',billing_evidence,
        'matched_trace_sha256',trace.trace_sha256,'verdict',brief.verdict,'review_status',brief.review_status,
        'executable',false,'live_activation_allowed',false,'writes_broker',false),1);
    IF octet_length(brief.brief_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_SETTLED_BILLING_ROW_V7',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._build_p09_settled_billing_pause_v7(dayu_platform.human_decision_brief_inputs,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._build_p09_settled_billing_pause_v7(dayu_platform.human_decision_brief_inputs,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;

CREATE FUNCTION dayu_platform.persist_p09_settled_billing_pause_v7(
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
    SELECT * INTO STRICT wanted FROM dayu_platform._build_p09_settled_billing_pause_v7(input,coalesce(kept.created_at,clock_timestamp()));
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

ALTER FUNCTION dayu_platform.persist_p09_settled_billing_pause_v7(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.persist_p09_settled_billing_pause_v7(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_p09_settled_billing_pause_v7(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

DO $install$
DECLARE
    guard pg_proc%ROWTYPE;
    deferred_guard pg_proc%ROWTYPE;
    successor text;
    definition text;
    invalid constant text:='P09_SETTLED_BILLING_PUBLICATION_PREDECESSOR_REQUIRED';
    predecessor_branch constant text:=$old$    IF input.brief_input_version=2 THEN$old$;
    successor_branch constant text:=$new$    IF (input.brief_input_version,input.incident_commit_ordinal,input.safety_incident_item_count,
        input.open_continuation_item_count,input.continuation_incident_item_count)=(2,0,0,0,0)
       AND input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS'
       AND EXISTS (
           SELECT 1 FROM dayu_platform.staged_p09_settled_billing_registry_reviews_v7 r
           WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
               =(input.tenant_id,input.experiment_id,input.experiment_version,input.experiment_config_sha256)
       ) THEN
        input:=dayu_platform._lock_eligible_brief_pause_input_v2(
            NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        SELECT * INTO STRICT pair FROM dayu_platform._build_p09_settled_billing_pause_v7(input,NEW.created_at);
    ELSIF input.brief_input_version=2 THEN$new$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT guard FROM pg_proc WHERE oid='dayu_platform._guard_bounded_brief_rows_v1()'::regprocedure;
    SELECT * INTO STRICT deferred_guard FROM pg_proc WHERE oid='dayu_platform._require_bounded_brief_pair_v1()'::regprocedure;
    IF guard.proowner<>'dayu_platform_function_owner'::regrole OR guard.prosecdef
       OR guard.prorettype<>'trigger'::regtype
       OR encode(sha256(convert_to(guard.prosrc,'UTF8')),'hex')<>'f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e'
       OR deferred_guard.proowner<>'dayu_platform_function_owner'::regrole OR NOT deferred_guard.prosecdef
       OR deferred_guard.prorettype<>'trigger'::regtype
       OR encode(sha256(convert_to(deferred_guard.prosrc,'UTF8')),'hex')
            <>'f97f4709bf53aca29d8357e4b4aabd7c91d8f52dc791ee124aec1918563f6dd6'
       OR (SELECT count(*) FROM pg_trigger t
            WHERE t.tgfoid=guard.oid AND t.tgname='guard_bounded_brief_row_v1' AND t.tgenabled='A'
              AND t.tgtype=31 AND t.tgqual IS NULL AND t.tgnargs=0 AND NOT t.tgisinternal
              AND t.tgrelid IN ('dayu_platform.human_decision_briefs'::regclass,
                               'dayu_platform.human_decision_brief_precedence_traces'::regclass))<>2
       OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgfoid=deferred_guard.oid
            AND t.tgname='require_bounded_brief_pair_v1' AND t.tgenabled='A' AND t.tgtype=5
            AND t.tgconstraint<>0 AND t.tgdeferrable AND t.tginitdeferred
            AND t.tgqual IS NULL AND t.tgnargs=0 AND NOT t.tgisinternal
            AND t.tgrelid='dayu_platform.human_decision_brief_precedence_traces'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=replace(guard.prosrc,predecessor_branch,successor_branch);
    definition:=pg_get_functiondef(guard.oid);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'ac43ce561fdd0079ee9bc3c99ee2797ed65fdedd938dc43bbc0ce925dd09b483'
       OR length(definition)-length(replace(definition,guard.prosrc,''))<>length(guard.prosrc) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(definition,guard.prosrc,successor);
    PERFORM dayu_platform._assert_p09_settled_billing_profile_v7();
END;
$install$;
