-- 独立审阅 P09 已送达账单暂停，沿用 V5 已核对的同截点恢复证据。
CREATE FUNCTION dayu_platform._p09_billing_pause_registry_manifest_v6() RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT '{
      "schema":"investment.bounded-human-brief-registry","version":6,
      "publication_profile":"P09_RECOVERY_BILLING_PAUSE_V6","global_registry_ready":false,
      "parent_recovery_registry_sha256":"ef40e792326fc9ae8e93e1aade8b96f2b857b47d3fcce74383bed85bfd98fe10",
      "required_gate":{"gate_code":"LEDGER_CUT_REPLAY_EXACT","source_profile":"NATIVE_LEDGER_PREFIX_V1",
        "condition_group":"PAUSE","scope":"INDEPENDENT_SINGLE_EXPERIMENT_REVIEW"},
      "input_scope":"SEALED_P09_V2_DELEGATED_Q0_DEADLINE_FAILURE_WITH_NATIVE_SENT_BILL",
      "incident_scope":"EXACT_GENESIS_WITH_NO_INCIDENT_AT_CUT",
      "diagnostics_scope":"REVIEWED_BILLING_FIRST_MATCH_WITH_NATIVE_OVERDUE_AND_RECOVERY",
      "billing_primary_order":["BILLING_CONFLICT","BILLING_ACTUAL_ALWAYS"],
      "billing_primary_tie_breaker":"LOWEST_INPUT_ITEM_ORDINAL",
      "matched_condition":"PAUSE_SAFETY_OR_INTEGRITY","verdict":"PAUSE_AND_INVESTIGATE",
      "required_policy":{"security_audit_receipt_required":false,"threshold_rules":[]},
      "body_schema":"investment.bounded-human-brief","body_version":6,
      "sources":[
        {"signature":"dayu_platform._read_brief_billing_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)",
         "sha256":"42b27afe64bae5899e18a6b3a7bbcd962e6ecc0bf08bf10377232029f70729f6",
         "security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._validate_p09_billing_pause_review_v6()",
         "sha256":"14f08ddb63a81387bf8d637f6f8233fb0b72f499249ce0be557d07e45311f37d","security_definer":true,"volatility":"v","utc":false},
        {"signature":"dayu_platform._p09_first_billing_pause_v6(dayu_platform.human_decision_brief_inputs)",
         "sha256":"4dedf6c19adc794a032c6df66db8e4ef6fa03f782549add05d7eee0cb512d504","security_definer":false,"volatility":"s","utc":true},
        {"signature":"dayu_platform._build_p09_billing_pause_brief_v6(dayu_platform.human_decision_brief_inputs,timestamptz)",
         "sha256":"f31980f8140f04f8c76c9db6c2add250ab119f08e92428440ee8d1fe605ba29c","security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform.persist_p09_billing_pause_brief_v6(uuid,uuid,bigint,character)",
         "sha256":"cfea5853f1cb168fcb737fc890e48596af7b493a0bf17707faab57a8e049a1d2","security_definer":true,"volatility":"v","utc":true,
         "executor":"dayu_platform_system_executor"},
        {"signature":"dayu_platform._guard_bounded_brief_rows_v1()",
         "sha256":"f4c72d23b673500cc393b9eaf745d98d729797592f3cd6954aebd5709d1490d0","security_definer":false,"volatility":"v","utc":true},
        {"signature":"dayu_platform._assert_p09_recovery_profile_v5()",
         "sha256":"35003df8025df7bd7ae3c810cb27636301d5479caa94aadc5f2d4e28518f0259","security_definer":false,"volatility":"s","utc":false,"row_security":false}
      ]}'::jsonb
$body$;

CREATE FUNCTION dayu_platform._assert_p09_billing_pause_profile_v6() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    registry constant jsonb:=dayu_platform._p09_billing_pause_registry_manifest_v6();
    invalid constant text:='P09_BILLING_PAUSE_PROFILE_UNAVAILABLE';
BEGIN
    IF dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_REGISTRY_V5',
           dayu_platform._p09_recovery_registry_manifest_v5())::text
           IS DISTINCT FROM registry->>'parent_recovery_registry_sha256'
       OR EXISTS (
        SELECT 1 FROM jsonb_to_recordset(registry->'sources')
            a(signature text,sha256 text,security_definer boolean,volatility text,utc boolean,executor text,row_security boolean)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure(a.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::regrole OR p.prokind<>'f'
           OR p.prosecdef IS DISTINCT FROM a.security_definer OR p.provolatile::text IS DISTINCT FROM a.volatility
           OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256
           OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp']
               || CASE WHEN coalesce(a.row_security,true) THEN ARRAY['row_security=on'] ELSE ARRAY[]::text[] END
               || CASE WHEN a.utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END
           OR ARRAY(SELECT x.grantee FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
                   WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner ORDER BY x.grantee) IS DISTINCT FROM
                CASE WHEN a.executor IS NULL THEN ARRAY[]::oid[] ELSE ARRAY[to_regrole(a.executor)::oid] END
           OR EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
               WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner AND x.is_grantable)
    ) OR EXISTS (
        SELECT 1 FROM (VALUES
            ('p09_billing_pause_review_v6','dayu_platform._validate_p09_billing_pause_review_v6()',7),
            ('p09_billing_pause_review_no_change_v6','dayu_shadow_execution._immutable_request_v1()',27),
            ('p09_billing_pause_review_no_truncate_v6','dayu_shadow_execution._immutable_request_v1()',34)
        ) expected(trigger_name,signature,trigger_type)
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_trigger t
            WHERE t.tgrelid='dayu_platform.staged_p09_billing_pause_registry_reviews_v6'::regclass
              AND t.tgname=expected.trigger_name AND t.tgfoid=to_regprocedure(expected.signature)
              AND NOT t.tgisinternal AND t.tgenabled='A' AND t.tgtype=expected.trigger_type
              AND NOT (t.tgdeferrable OR t.tginitdeferred) AND t.tgconstraint=0
              AND t.tgnargs=0 AND t.tgqual IS NULL
        )
    ) OR NOT row_security_active('dayu_platform.staged_p09_billing_pause_registry_reviews_v6'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._assert_p09_recovery_profile_v5();
END;
$body$;

CREATE TABLE dayu_platform.staged_p09_billing_pause_registry_reviews_v6 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    profile_version integer NOT NULL CHECK (profile_version=6),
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
ALTER TABLE dayu_platform.staged_p09_billing_pause_registry_reviews_v6 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_p09_billing_pause_registry_reviews_v6 FORCE ROW LEVEL SECURITY;
CREATE POLICY p09_billing_pause_review_v6 ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6
    FOR INSERT TO dayu_p09_brief_registry_reviewer
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY p09_billing_pause_review_read_v6 ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
    dayu_platform_function_owner,dayu_p09_brief_registry_reviewer;
GRANT SELECT ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
    registry_sha256,gate_review_id,review_id,review_sha256)
    ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6 TO dayu_p09_brief_registry_reviewer;

-- 从已核对的 V5 审批入口导出同一隔离角色、Q09 和账本门禁验证。
-- V5 的原始清单及写入函数保持原字节。仅给目录检查增加已核对的 V6 触发器变体。
DO $install$
DECLARE
    validate pg_proc%ROWTYPE;
    profile pg_proc%ROWTYPE;
    derived text;
    invalid constant text:='P09_BILLING_PAUSE_REVIEW_PREDECESSOR_REQUIRED';
    old_guard_check constant text:='OR encode(sha256(convert_to(p.prosrc,''UTF8'')),''hex'') IS DISTINCT FROM a.sha256';
    new_guard_check constant text:=
$guard$
OR (encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM a.sha256 AND NOT (
                a.signature='dayu_platform._guard_bounded_brief_rows_v1()'
                AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='f4c72d23b673500cc393b9eaf745d98d729797592f3cd6954aebd5709d1490d0'
                AND EXISTS (
                    SELECT 1 FROM pg_proc f WHERE f.oid=to_regprocedure(
                        'dayu_platform._p09_first_billing_pause_v6(dayu_platform.human_decision_brief_inputs)')
                      AND f.proowner='dayu_platform_function_owner'::regrole AND f.prokind='f' AND f.provolatile='s'
                      AND NOT f.prosecdef AND f.proretset AND f.prorettype='record'::regtype
                      AND f.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
                      AND encode(sha256(convert_to(f.prosrc,'UTF8')),'hex')='4dedf6c19adc794a032c6df66db8e4ef6fa03f782549add05d7eee0cb512d504'
                      AND NOT EXISTS (
                          SELECT 1 FROM aclexplode(coalesce(f.proacl,acldefault('f',f.proowner))) x
                          WHERE x.grantee<>f.proowner
                      )
                )
            ))
$guard$;
    parent_review_check constant text:=
$parent$
    IF dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_REGISTRY_V5',
           dayu_platform._p09_recovery_registry_manifest_v5())::text
           IS DISTINCT FROM registry->>'parent_recovery_registry_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
$parent$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true)<>'none'
       OR current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT validate FROM pg_proc p
    WHERE p.oid=to_regprocedure('dayu_platform._validate_p09_recovery_review_v5()');
    SELECT p.* INTO STRICT profile FROM pg_proc p
    WHERE p.oid=to_regprocedure('dayu_platform._assert_p09_recovery_profile_v5()');
    IF EXISTS (
        SELECT 1 FROM (VALUES
            (validate,true,'v','trigger',ARRAY['search_path=pg_catalog, pg_temp','row_security=on'],
                'e5f21c1e5fcd25e593713975f85ebfe8420fae62c69c499d2482fcfb144e89bf'),
            (profile,false,'s','void',ARRAY['search_path=pg_catalog, pg_temp'],
                'b2e89119ab5a828dc59ebc43b3bcadaa725f04a03ab69eee7cbf1abca5df42dd')
        ) source(routine,definer,volatility,result_type,config,body_sha)
        WHERE (source.routine).prokind<>'f' OR (source.routine).proowner<>'dayu_platform_function_owner'::regrole
           OR (source.routine).prosecdef IS DISTINCT FROM source.definer
           OR (source.routine).provolatile::text IS DISTINCT FROM source.volatility
           OR (source.routine).prorettype IS DISTINCT FROM to_regtype(source.result_type)::oid
           OR (source.routine).proconfig IS DISTINCT FROM source.config
           OR encode(sha256(convert_to((source.routine).prosrc,'UTF8')),'hex') IS DISTINCT FROM source.body_sha
           OR EXISTS (SELECT 1 FROM aclexplode(coalesce((source.routine).proacl,acldefault('f',(source.routine).proowner))) a
                      WHERE a.grantee<>(source.routine).proowner)
    ) OR dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_REGISTRY_V5',
              dayu_platform._p09_recovery_registry_manifest_v5())::text
              IS DISTINCT FROM 'ef40e792326fc9ae8e93e1aade8b96f2b857b47d3fcce74383bed85bfd98fe10' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    derived:=replace(validate.prosrc,'P09_RECOVERY_REVIEW_','P09_BILLING_PAUSE_REVIEW_');
    derived:=replace(derived,'DAYU_P09_RECOVERY_REGISTRY_V5','DAYU_P09_BILLING_PAUSE_REGISTRY_V6');
    derived:=replace(derived,'_p09_recovery_registry_manifest_v5()','_p09_billing_pause_registry_manifest_v6()');
    derived:=replace(derived,'    NEW.approved_at:=clock_timestamp();',
        ltrim(parent_review_check,chr(10))||'    NEW.approved_at:=clock_timestamp();');
    IF encode(sha256(convert_to(derived,'UTF8')),'hex')<>'14f08ddb63a81387bf8d637f6f8233fb0b72f499249ce0be557d07e45311f37d' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE format('CREATE FUNCTION dayu_platform._validate_p09_billing_pause_review_v6() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on AS %L',derived);

    derived:=replace(profile.prosrc,old_guard_check,btrim(new_guard_check,chr(10)));
    IF encode(sha256(convert_to(derived,'UTF8')),'hex')<>'35003df8025df7bd7ae3c810cb27636301d5479caa94aadc5f2d4e28518f0259' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE format('CREATE OR REPLACE FUNCTION dayu_platform._assert_p09_recovery_profile_v5() RETURNS void
        LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS %L',derived);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

ALTER FUNCTION dayu_platform._p09_billing_pause_registry_manifest_v6() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_p09_billing_pause_profile_v6() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_p09_billing_pause_review_v6() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._p09_billing_pause_registry_manifest_v6(),
    dayu_platform._assert_p09_billing_pause_profile_v6(),dayu_platform._validate_p09_billing_pause_review_v6()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
CREATE TRIGGER p09_billing_pause_review_v6 BEFORE INSERT ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_p09_billing_pause_review_v6();
CREATE TRIGGER p09_billing_pause_review_no_change_v6 BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER p09_billing_pause_review_no_truncate_v6 BEFORE TRUNCATE
    ON dayu_platform.staged_p09_billing_pause_registry_reviews_v6
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_p09_billing_pause_registry_reviews_v6 ENABLE ALWAYS TRIGGER p09_billing_pause_review_v6;
ALTER TABLE dayu_platform.staged_p09_billing_pause_registry_reviews_v6 ENABLE ALWAYS TRIGGER p09_billing_pause_review_no_change_v6;
ALTER TABLE dayu_platform.staged_p09_billing_pause_registry_reviews_v6 ENABLE ALWAYS TRIGGER p09_billing_pause_review_no_truncate_v6;
