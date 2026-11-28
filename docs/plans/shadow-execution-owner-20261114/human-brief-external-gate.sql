-- Candidate external gate profile. Admission is independent of Q09 syntax;
-- this single-purpose mapping does not attest a complete external registry.
CREATE ROLE dayu_brief_gate_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_brief_gate_reviewer;

CREATE FUNCTION dayu_platform._assert_brief_ledger_gate_profile_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform._outcome_cut_ledger_v1(dayu_platform.common_outcome_ledger_cuts)',
             'dayu_platform.common_outcome_ledger_cuts','s',
             '56e04c6e5e5063585f89bf08e074e35eadf9f0a6bf555c2ea3f4dda5674a22b9'),
            ('dayu_platform._outcome_cut_hash_v1(text,jsonb)','character','i',
             'ad90c2a1a75eaefc3da116772b1f6ae2a71a98397095d2c160780da1831f3f8f'),
            ('dayu_platform._outcome_cut_q74_valid_v1(dayu_platform.shadow_projection_receipts)','boolean','i',
             'eb2d6c18450dfe539fa7fed01b3a81b96955666f64a25918232f40514e09a4bc'),
            ('dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)','record','v',
             '30531f50bfa66e3288becfc8abc5e8c80d84321eb6b6888385a0021db6ccd65f')
        ) expected(signature,result_type,volatility,body_sha)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(expected.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole
          OR p.provolatile::text<>expected.volatility OR p.prosecdef OR p.prokind<>'f'
          OR p.prorettype<>to_regtype(expected.result_type)
          OR NOT (p.proconfig @> ARRAY['search_path=pg_catalog, pg_temp','TimeZone=UTC'])
          OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM expected.body_sha
          OR has_function_privilege('dayu_platform_app',p.oid,'EXECUTE')
          OR has_function_privilege('dayu_platform_audit',p.oid,'EXECUTE')
          OR has_function_privilege('dayu_platform_system_executor',p.oid,'EXECUTE')
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_EXTERNAL_GATE_PROFILE_UNAVAILABLE'; END IF;
END;
$body$;
SELECT dayu_platform._assert_brief_ledger_gate_profile_v1();

CREATE TABLE dayu_platform.staged_brief_external_gate_approvals_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    policy_snapshot_id uuid NOT NULL,
    policy_snapshot_version bigint NOT NULL,
    policy_snapshot_sha256 char(64) NOT NULL,
    policy_bytes_sha256 char(64) NOT NULL CHECK (policy_bytes_sha256 ~ '^[0-9a-f]{64}$'),
    profile_code text NOT NULL CHECK (profile_code='NATIVE_LEDGER_PREFIX_V1'),
    profile_version integer NOT NULL CHECK (profile_version=1),
    gate_code text NOT NULL CHECK (gate_code='LEDGER_CUT_REPLAY_EXACT'),
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        REFERENCES dayu_platform.quant_experiments
            (tenant_id,experiment_id,experiment_version,experiment_config_sha256) MATCH FULL,
    FOREIGN KEY (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        REFERENCES dayu_platform.quant_policy_snapshots
            (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256) MATCH FULL
);
ALTER TABLE dayu_platform.staged_brief_external_gate_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_brief_external_gate_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_brief_external_gate_review_insert_v1 ON dayu_platform.staged_brief_external_gate_approvals_v1
    FOR INSERT TO dayu_brief_gate_reviewer WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY staged_brief_external_gate_owner_read_v1 ON dayu_platform.staged_brief_external_gate_approvals_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_brief_external_gate_approvals_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_brief_external_gate_approvals_v1 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,policy_snapshot_id,
    policy_snapshot_version,policy_snapshot_sha256,policy_bytes_sha256,profile_code,profile_version,gate_code,review_id,review_sha256)
    ON dayu_platform.staged_brief_external_gate_approvals_v1 TO dayu_brief_gate_reviewer;

CREATE FUNCTION dayu_platform._validate_brief_ledger_gate_approval_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    policy_document json;
    body_document json;
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
          SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
          WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
            AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
            AND m.roleid='dayu_brief_gate_reviewer'::regrole
            AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
            AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=r.oid AND other.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='BRIEF_EXTERNAL_GATE_APPROVAL_DENIED'; END IF;
    PERFORM dayu_platform._assert_brief_ledger_gate_profile_v1();
    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiments e USING(tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.policy_snapshot_id,NEW.policy_snapshot_version,NEW.policy_snapshot_sha256)
      AND p.state='SEALED' AND isfinite(p.sealed_at) FOR SHARE OF p;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(policy_document);
    body_document:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_platform.decode_pg_retained_canonical_base64_v1(policy_document->'brief_policy'->>'canonical_bytes_base64'));
    IF NEW.policy_bytes_sha256::text IS DISTINCT FROM encode(sha256(policy.policy_bytes),'hex')
       OR (body_document->'required_external_gate_codes')::jsonb IS DISTINCT FROM '["LEDGER_CUT_REPLAY_EXACT"]'::jsonb
       OR EXISTS (
            SELECT 1 FROM dayu_platform.common_outcome_snapshots s
            WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256)
                =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
       ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_EXTERNAL_GATE_APPROVAL_INVALID'; END IF;
    NEW.approved_at:=clock_timestamp();
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_EXTERNAL_GATE_APPROVAL_INVALID';
END;
$body$;
CREATE TRIGGER staged_brief_external_gate_approval_v1 BEFORE INSERT ON dayu_platform.staged_brief_external_gate_approvals_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_brief_ledger_gate_approval_v1();
CREATE TRIGGER staged_brief_external_gate_no_change_v1 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_brief_external_gate_approvals_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_brief_external_gate_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.staged_brief_external_gate_approvals_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_brief_external_gate_approvals_v1 ENABLE ALWAYS TRIGGER staged_brief_external_gate_approval_v1;
ALTER TABLE dayu_platform.staged_brief_external_gate_approvals_v1 ENABLE ALWAYS TRIGGER staged_brief_external_gate_no_change_v1;
ALTER TABLE dayu_platform.staged_brief_external_gate_approvals_v1 ENABLE ALWAYS TRIGGER staged_brief_external_gate_no_truncate_v1;

CREATE FUNCTION dayu_platform._read_brief_ledger_external_gate_v1(p_common dayu_platform.common_outcome_snapshots)
RETURNS TABLE(gate_code text,profile_code text,profile_version integer,evidence_sha256 character(64),
    full_registry_ready boolean)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    policy record;
    approval dayu_platform.staged_brief_external_gate_approvals_v1%ROWTYPE;
    item dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    roster jsonb:='[]'::jsonb;
    first_xid bigint;
    edge integer:=0;
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    invalid constant text:='BRIEF_EXTERNAL_GATE_EVIDENCE_INVALID';
BEGIN
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(p_common);
    PERFORM dayu_platform._assert_brief_ledger_gate_profile_v1();
    IF policy.brief_policy_body->'required_external_gate_codes' IS DISTINCT FROM '["LEDGER_CUT_REPLAY_EXACT"]'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_EXTERNAL_GATE_PROFILE_UNAVAILABLE';
    END IF;
    SELECT a.* INTO approval FROM dayu_platform.staged_brief_external_gate_approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,1);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_EXTERNAL_GATE_APPROVAL_UNAVAILABLE'; END IF;
    IF (approval.policy_snapshot_id,approval.policy_snapshot_version,approval.policy_snapshot_sha256,approval.policy_bytes_sha256)
        IS DISTINCT FROM (p_common.policy_snapshot_id,p_common.policy_snapshot_version,
                          p_common.policy_snapshot_sha256,policy.policy_bytes_sha256)
       OR NOT isfinite(approval.approved_at)
       OR approval.approved_at>=least(p_common.created_at,p_common.return_observation_end_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR item IN SELECT c.* FROM dayu_platform.common_outcome_ledger_cuts c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version)
        ORDER BY array_position(arms,c.arm_code::text)
    LOOP
        edge:=edge+1;
        IF edge=1 THEN first_xid:=item.cut_transaction_snapshot_xid; END IF;
        IF item.arm_code IS DISTINCT FROM arms[edge]
           OR item.cut_observed_at IS DISTINCT FROM p_common.cut_sealed_at
           OR item.created_at IS DISTINCT FROM p_common.cut_sealed_at
           OR item.cut_transaction_snapshot_xid IS DISTINCT FROM first_xid
           OR item.ledger_cut_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(item)-'ledger_cut_sha256')
           OR item IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(item) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        roster:=roster||jsonb_build_array(jsonb_build_array(item.arm_code,item.ledger_cut_sha256));
    END LOOP;
    IF edge<>3 OR p_common.ledger_cut_manifest_root_sha256 IS DISTINCT FROM
            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1',roster) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    gate_code:=approval.gate_code;
    profile_code:=approval.profile_code;
    profile_version:=approval.profile_version;
    evidence_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_EXTERNAL_LEDGER_GATE_V1',
        jsonb_build_array(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
            p_common.experiment_config_sha256,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,
            p_common.outcome_snapshot_sha256,p_common.horizon_id,
            dayu_platform.knowledge_timestamp_json_v1(p_common.cost_cutoff_at)::jsonb,
            p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version,
            policy.policy_bytes_sha256,policy.brief_policy_sha256,profile_code,profile_version,gate_code,
            'dayu_platform.common_outcome_ledger_cuts','56e04c6e5e5063585f89bf08e074e35eadf9f0a6bf555c2ea3f4dda5674a22b9',
            approval.review_id,approval.review_sha256,dayu_platform.knowledge_timestamp_json_v1(approval.approved_at)::jsonb,
            p_common.ledger_cut_manifest_root_sha256,roster));
    full_registry_ready:=false;
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_brief_ledger_gate_profile_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_brief_ledger_gate_approval_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_brief_ledger_gate_profile_v1(),
    dayu_platform._validate_brief_ledger_gate_approval_v1(),
    dayu_platform._read_brief_ledger_external_gate_v1(dayu_platform.common_outcome_snapshots)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_brief_gate_reviewer;
