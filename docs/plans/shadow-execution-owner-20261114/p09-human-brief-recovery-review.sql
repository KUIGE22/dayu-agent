-- 独立审阅 P09 的到期恢复简报。此审批仅准入固定范围内的 Q69/Q60。
CREATE FUNCTION dayu_platform._p09_recovery_registry_manifest_v5() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
      "schema":"investment.bounded-human-brief-registry","version":5,
      "publication_profile":"P09_RECOVERY_CONTINUE_OPEN_OR_SAMPLE_V5","global_registry_ready":false,
      "required_gate":{"gate_code":"LEDGER_CUT_REPLAY_EXACT","source_profile":"NATIVE_LEDGER_PREFIX_V1",
        "condition_group":"PAUSE","scope":"INDEPENDENT_SINGLE_EXPERIMENT_REVIEW"},
      "input_scope":"SEALED_P09_V2_Q0_DEADLINE_FAILURE_WITH_EXACT_CUT_OBSERVATION",
      "incident_scope":"EXACT_GENESIS_WITH_NO_INCIDENT_AT_CUT",
      "diagnostics_scope":"REVIEWED_FIRST_MATCH_FROM_NATIVE_OVERDUE_AND_RECOVERY",
      "matched_condition":"CONTINUE_OPEN_OR_SAMPLE","verdict":"CONTINUE_SHADOW",
      "required_policy":{"security_audit_receipt_required":false,"threshold_rules":[]},
      "body_schema":"investment.bounded-human-brief","body_version":5,
      "sources":[
        {"signature":"dayu_platform._prepare_brief_input_v2(uuid,uuid,bigint,character,uuid,bigint,character)",
         "sha256":"6045456848cfd3527528b580122c00f98fa7599672031442cef6bf504e9073f9",
         "security_definer":true,"volatility":"v","utc":true,"executor":"dayu_p09_brief_input_owner"},
        {"signature":"dayu_platform._read_brief_p09_recovery_metrics_v1(uuid,uuid,bigint,character)",
         "sha256":"9caf2abfb87018171eee3263e1ad9ecd200ebefc272de84d40ba8ea77e7a4c96",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._assert_p09_terminal_history_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)",
         "sha256":"b1a33358b2cbc9213d1254e1b4e8c42ee1f457a2cb509c71fa4584abd716d720",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._read_brief_source_items_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits,timestamptz)",
         "sha256":"b42b5ed3443eac621b7878b895cf3ce2eeff2aacd30734db2eb92c4820b7d49e",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_p09_brief_deadline_source_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits,timestamptz)",
         "sha256":"7ba9317359ea736cc8c5ae2b36f9849ee52cabddcf97507fdef59f20ca3f8abe",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_brief_deadline_source_derivative_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits,timestamptz)",
         "sha256":"5414041aad6cad7f260db5bddf3b119458e7bf573951efab682c8277c9feee73",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_brief_deadline_continuation_items_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz,timestamptz)",
         "sha256":"401a414d4b66339db513e3667e57a4df6d0c83dd9383c49b08b7fb906acfb378",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_brief_nonfailed_pending_items_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)",
         "sha256":"10bd7e8c09ad079c31173123e1210a07b99d46aee997de206f6b66cb5410c81e",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_o15_p09_deadline_terminal_clock_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)",
         "sha256":"c91d7f80f6b6253ee7a5836dfeafc233a83b330be201677d1417bb76d64d3606",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._read_p09_deadline_terminal_witness_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)",
         "sha256":"14d1ac9a7c520592a8066ac34d6756d37230c3a8ca332a3bba98067086039a99",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._p09_deadline_retained_receipt_v1(dayu_shadow_execution.settlement_deadline_releases_v1,bytea,boolean)",
         "sha256":"cb1aeefa494f49fd9c02d39b0960598371c6ecefb14e8c7f7442eaba94439cc2",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._assert_p09_deadline_history_profile_v1()",
         "sha256":"da521ae9529e8536ab3fbd8fa786f311416bc9a2fdfd8cb9ebc62b3238ef59e7",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._read_brief_failed_deadline_items_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)",
         "sha256":"27421591f78ddbf33d63d9a0d5d93205536eaea175a9d0186100fc1be23a79c6",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._render_p09_settled_eligible_v4(dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots)",
         "sha256":"2949407ea249af1a643f1f412f8e708fac52e68d78f8f08e811ddf8cacabb724",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._lock_eligible_brief_pause_input_v2(uuid,uuid,bigint,character)",
         "sha256":"82a2ce06881d2f2e65fde341130fbb2233427f137bcc3da7cf6c7b757ff2af0e",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)",
         "sha256":"30531f50bfa66e3288becfc8abc5e8c80d84321eb6b6888385a0021db6ccd65f",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)",
         "sha256":"aa62d22e8b8b56339717a73507bbfd245def575a78fb099cc71c5a034d602ce9",
         "security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._validate_p09_recovery_review_v5()",
         "sha256":"e5f21c1e5fcd25e593713975f85ebfe8420fae62c69c499d2482fcfb144e89bf",
         "security_definer":true,"volatility":"v","utc":false},
        {"signature":"dayu_platform._build_p09_recovery_brief_v5(dayu_platform.human_decision_brief_inputs,timestamptz)",
         "sha256":"bbfcd7a18fadcf000cf08812e0aaafc12a9df92601cdd4de45c00a3f1005d056","security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform.persist_p09_recovery_brief_v5(uuid,uuid,bigint,character)",
         "sha256":"6c0e21290d6644f7b49a592d978edf9b142a47d12bf31c3e9ed9587e40c614be","security_definer":true,"volatility":"v","utc":true,
         "executor":"dayu_platform_system_executor"},
        {"signature":"dayu_platform._guard_bounded_brief_rows_v1()",
         "sha256":"a99511183206c466f618c10f8cde8452d075986afcd643c1b896b45d413966d9","security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._require_bounded_brief_pair_v1()",
         "sha256":"104da41ae3fd88dc56f0ad806023d829cb97626222a7c223fd8af19b172c8aa3","security_definer":true,"volatility":"v","utc":false}
      ]}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_p09_recovery_profile_v5() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM jsonb_to_recordset(dayu_platform._p09_recovery_registry_manifest_v5()->'sources')
            a(signature text,sha256 text,security_definer boolean,volatility text,utc boolean,executor text)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(a.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole OR p.prokind<>'f'
            OR p.prosecdef IS DISTINCT FROM a.security_definer OR p.provolatile::text IS DISTINCT FROM a.volatility
            OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256
            OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
                || CASE WHEN a.utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
            OR ARRAY(SELECT x.grantee FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner ORDER BY x.grantee) IS DISTINCT FROM
                CASE WHEN a.executor IS NULL THEN ARRAY[]::oid[] ELSE ARRAY[to_regrole(a.executor)::oid] END
            OR EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner AND x.is_grantable)
    ) OR EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform.human_decision_briefs','guard_bounded_brief_row_v1',
             'dayu_platform._guard_bounded_brief_rows_v1()',31,false),
            ('dayu_platform.human_decision_brief_precedence_traces','guard_bounded_brief_row_v1',
             'dayu_platform._guard_bounded_brief_rows_v1()',31,false),
            ('dayu_platform.human_decision_brief_precedence_traces','require_bounded_brief_pair_v1',
             'dayu_platform._require_bounded_brief_pair_v1()',5,true),
            ('dayu_platform.staged_p09_recovery_registry_reviews_v5','p09_recovery_review_v5',
             'dayu_platform._validate_p09_recovery_review_v5()',7,false),
            ('dayu_platform.staged_p09_recovery_registry_reviews_v5','p09_recovery_review_no_change_v5',
             'dayu_shadow_execution._immutable_request_v1()',27,false),
            ('dayu_platform.staged_p09_recovery_registry_reviews_v5','p09_recovery_review_no_truncate_v5',
             'dayu_shadow_execution._immutable_request_v1()',34,false)
        ) AS expected(relation_name,trigger_name,signature,trigger_type,deferred)
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_trigger t
            WHERE t.tgrelid=to_regclass(expected.relation_name) AND t.tgname=expected.trigger_name
              AND t.tgfoid=to_regprocedure(expected.signature) AND NOT t.tgisinternal AND t.tgenabled='A'
              AND t.tgtype=expected.trigger_type AND t.tgdeferrable=expected.deferred
              AND t.tginitdeferred=expected.deferred AND (t.tgconstraint<>0)=expected.deferred
              AND t.tgnargs=0 AND t.tgqual IS NULL
        )
    ) OR NOT row_security_active('dayu_platform.staged_p09_recovery_registry_reviews_v5'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='P09_RECOVERY_PROFILE_UNAVAILABLE';
    END IF;
END;
$body$;

CREATE TABLE dayu_platform.staged_p09_recovery_registry_reviews_v5 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=5),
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
ALTER TABLE dayu_platform.staged_p09_recovery_registry_reviews_v5 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_p09_recovery_registry_reviews_v5 FORCE ROW LEVEL SECURITY;
CREATE POLICY p09_recovery_review_v5 ON dayu_platform.staged_p09_recovery_registry_reviews_v5
    FOR INSERT TO dayu_p09_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_recovery_review_read_v5 ON dayu_platform.staged_p09_recovery_registry_reviews_v5
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_p09_recovery_registry_reviews_v5
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
    dayu_platform_function_owner,dayu_p09_brief_registry_reviewer;
GRANT SELECT ON dayu_platform.staged_p09_recovery_registry_reviews_v5 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_p09_recovery_registry_reviews_v5 TO dayu_p09_brief_registry_reviewer;

CREATE FUNCTION dayu_platform._validate_p09_recovery_review_v5() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    gate dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    wire bytea;
    registry jsonb;
    document json;
    brief_policy jsonb;
    invalid constant text:='P09_RECOVERY_REVIEW_INVALID';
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
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='P09_RECOVERY_REVIEW_DENIED'; END IF;
    -- 审批先固定即将安装的完整指纹。写入和重放时再检查实际目录。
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
    brief_policy:=dayu_platform.parse_pg_retained_canonical_document_v1(dayu_platform.decode_pg_retained_canonical_base64_v1(
        document->'brief_policy'->>'canonical_bytes_base64'))::jsonb;
    registry:=dayu_platform._p09_recovery_registry_manifest_v5();
    NEW.approved_at:=clock_timestamp();
    IF ((NEW.policy_bytes_sha256,NEW.gate_review_id)=(gate.policy_bytes_sha256,gate.review_id)
        AND NEW.policy_bytes_sha256::text=encode(sha256(wire),'hex')
        AND NEW.registry_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_P09_RECOVERY_REGISTRY_V5',registry)
        AND isfinite(gate.approved_at) AND gate.approved_at<=NEW.approved_at
        AND brief_policy->'required_external_gate_codes'='["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
        AND brief_policy->'security_audit_receipt_required'='false'::jsonb
        AND brief_policy->'threshold_rules'='[]'::jsonb) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(registry->'sources') a
                  WHERE (a->>'sha256' ~ '^[0-9a-f]{64}$') IS NOT TRUE)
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

ALTER FUNCTION dayu_platform._p09_recovery_registry_manifest_v5() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_p09_recovery_profile_v5() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_p09_recovery_review_v5() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._p09_recovery_registry_manifest_v5(),
    dayu_platform._assert_p09_recovery_profile_v5(),dayu_platform._validate_p09_recovery_review_v5()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
CREATE TRIGGER p09_recovery_review_v5 BEFORE INSERT ON dayu_platform.staged_p09_recovery_registry_reviews_v5
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_p09_recovery_review_v5();
CREATE TRIGGER p09_recovery_review_no_change_v5 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_p09_recovery_registry_reviews_v5
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER p09_recovery_review_no_truncate_v5 BEFORE TRUNCATE
    ON dayu_platform.staged_p09_recovery_registry_reviews_v5
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_p09_recovery_registry_reviews_v5 ENABLE ALWAYS TRIGGER p09_recovery_review_v5;
ALTER TABLE dayu_platform.staged_p09_recovery_registry_reviews_v5 ENABLE ALWAYS TRIGGER p09_recovery_review_no_change_v5;
ALTER TABLE dayu_platform.staged_p09_recovery_registry_reviews_v5 ENABLE ALWAYS TRIGGER p09_recovery_review_no_truncate_v5;
