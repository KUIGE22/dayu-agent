"""M3 新对象的声明式 schema，原 Q60、RBAC、ACL 与 synthetic 路径保持不变。"""

M3_SCHEMA_DDL = r"""
CREATE TABLE dayu_human_session_v1.subject_mappings (
 tenant_id uuid NOT NULL, mapping_id uuid NOT NULL, authority_id uuid NOT NULL,
 subject_binding bytea NOT NULL CHECK(octet_length(subject_binding)=32), actor_id uuid NOT NULL,
 audit_sha256 bytea NOT NULL CHECK(octet_length(audit_sha256)=32),
 recorded_at timestamptz NOT NULL CHECK(isfinite(recorded_at)),
 PRIMARY KEY(tenant_id,mapping_id), UNIQUE(authority_id,subject_binding),
 UNIQUE(tenant_id,mapping_id,actor_id,authority_id)
);
CREATE TABLE dayu_human_session_v1.mapping_revocations (
 tenant_id uuid NOT NULL, mapping_id uuid NOT NULL, revoked_at timestamptz NOT NULL CHECK(isfinite(revoked_at)),
 audit_sha256 bytea NOT NULL CHECK(octet_length(audit_sha256)=32), PRIMARY KEY(tenant_id,mapping_id),
 FOREIGN KEY(tenant_id,mapping_id) REFERENCES dayu_human_session_v1.subject_mappings MATCH FULL
);
CREATE TABLE dayu_human_session_v1.sessions (
 tenant_id uuid NOT NULL, session_id uuid NOT NULL, mapping_id uuid NOT NULL, actor_id uuid NOT NULL,
 authority_id uuid NOT NULL, policy_version bigint NOT NULL CHECK(policy_version>0),
 authenticated_at timestamptz NOT NULL, verified_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
 evidence_reference bytea NOT NULL CHECK(octet_length(evidence_reference)=32), operation_id uuid NOT NULL,
 brief_input_id uuid NOT NULL, brief_input_version bigint NOT NULL CHECK(brief_input_version>0),
 brief_input_sha256 text NOT NULL CHECK(brief_input_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
 brief_id uuid NOT NULL, brief_version bigint NOT NULL CHECK(brief_version>0),
 brief_sha256 text NOT NULL CHECK(brief_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
 action_code text NOT NULL CHECK(action_code IN ('ACCEPT_SHADOW_RECOMMENDATION','REJECT','DEFER')),
 challenge_id uuid NOT NULL, challenge_issued_at timestamptz NOT NULL, challenge_expires_at timestamptz NOT NULL,
 challenge_sha256 bytea NOT NULL CHECK(octet_length(challenge_sha256)=32),
 supersedes_session_id uuid,
 PRIMARY KEY(tenant_id,session_id), UNIQUE(tenant_id,challenge_id), UNIQUE(tenant_id,supersedes_session_id),
 UNIQUE(tenant_id,session_id,actor_id,operation_id),
 FOREIGN KEY(tenant_id,supersedes_session_id,actor_id,operation_id)
   REFERENCES dayu_human_session_v1.sessions(tenant_id,session_id,actor_id,operation_id),
 CHECK(supersedes_session_id IS NULL OR supersedes_session_id<>session_id),
 FOREIGN KEY(tenant_id,mapping_id,actor_id,authority_id)
   REFERENCES dayu_human_session_v1.subject_mappings(tenant_id,mapping_id,actor_id,authority_id) MATCH FULL,
 CHECK(isfinite(authenticated_at) AND isfinite(verified_at) AND isfinite(expires_at)
       AND authenticated_at<=verified_at AND verified_at<expires_at
       AND expires_at<=verified_at+interval '5 minutes'),
 CHECK(isfinite(challenge_issued_at) AND isfinite(challenge_expires_at)
       AND challenge_issued_at<=verified_at AND verified_at<challenge_expires_at AND expires_at<=challenge_expires_at)
);
CREATE TABLE dayu_human_session_v1.session_revocations (
 tenant_id uuid NOT NULL, session_id uuid NOT NULL, revoked_at timestamptz NOT NULL CHECK(isfinite(revoked_at)),
 audit_sha256 bytea NOT NULL CHECK(octet_length(audit_sha256)=32), PRIMARY KEY(tenant_id,session_id),
 FOREIGN KEY(tenant_id,session_id) REFERENCES dayu_human_session_v1.sessions MATCH FULL
);
CREATE TABLE dayu_human_session_v1.decisions (
 tenant_id uuid NOT NULL, actor_id uuid NOT NULL, operation_id uuid NOT NULL, session_id uuid NOT NULL,
 recorded_at timestamptz NOT NULL CHECK(isfinite(recorded_at)), PRIMARY KEY(tenant_id,actor_id,operation_id),
 FOREIGN KEY(tenant_id,session_id,actor_id,operation_id)
   REFERENCES dayu_human_session_v1.sessions(tenant_id,session_id,actor_id,operation_id) MATCH FULL
);

CREATE FUNCTION dayu_human_session_v1.reject_change() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $fn$
BEGIN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='M3_IMMUTABLE'; END;
$fn$;
ALTER FUNCTION dayu_human_session_v1.reject_change() OWNER TO dayu_published_brief_ack_owner;
REVOKE ALL ON FUNCTION dayu_human_session_v1.reject_change() FROM PUBLIC;
DO $protect$
DECLARE relation text;
BEGIN
 FOREACH relation IN ARRAY ARRAY['subject_mappings','mapping_revocations','sessions','session_revocations','decisions'] LOOP
  EXECUTE format('ALTER TABLE dayu_human_session_v1.%I ENABLE ROW LEVEL SECURITY',relation);
  EXECUTE format('ALTER TABLE dayu_human_session_v1.%I FORCE ROW LEVEL SECURITY',relation);
  EXECUTE format('CREATE POLICY tenant_owner ON dayu_human_session_v1.%I TO dayu_published_brief_ack_owner
    USING(tenant_id=nullif(current_setting(''app.tenant_id'',true),'''')::uuid)
    WITH CHECK(tenant_id=nullif(current_setting(''app.tenant_id'',true),'''')::uuid)',relation);
  EXECUTE format('REVOKE ALL ON dayu_human_session_v1.%I FROM PUBLIC,dayu_platform_app,
    dayu_platform_audit,dayu_human_session_verifier,dayu_published_brief_ack_owner',relation);
  IF to_regrole('dayu_platform_system_executor') IS NOT NULL THEN
   EXECUTE format('REVOKE ALL ON dayu_human_session_v1.%I FROM dayu_platform_system_executor',relation);
  END IF;
  EXECUTE format('GRANT SELECT,INSERT ON dayu_human_session_v1.%I TO dayu_published_brief_ack_owner',relation);
  EXECUTE format('CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON dayu_human_session_v1.%I
    FOR EACH ROW EXECUTE FUNCTION dayu_human_session_v1.reject_change()',relation);
  EXECUTE format('CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON dayu_human_session_v1.%I
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_human_session_v1.reject_change()',relation);
  EXECUTE format('ALTER TABLE dayu_human_session_v1.%I ENABLE ALWAYS TRIGGER deny_change',relation);
  EXECUTE format('ALTER TABLE dayu_human_session_v1.%I ENABLE ALWAYS TRIGGER deny_truncate',relation);
 END LOOP;
END;
$protect$;

CREATE FUNCTION dayu_human_session_v1.require_context(p_tenant uuid,p_verifier boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
BEGIN
 IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
    OR nullif(current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant
    OR current_setting('transaction_isolation')<>'read committed'
    OR current_setting('transaction_read_only')<>'off'
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_CONTEXT_DENIED'; END IF;
 IF p_verifier AND (session_user<>'dayu_human_session_verifier' OR current_setting('role')<>'none'
    OR NOT EXISTS(SELECT FROM pg_roles r WHERE r.rolname=session_user AND r.rolcanlogin
       AND NOT(r.rolsuper OR r.rolinherit OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
       AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE r.oid IN(m.member,m.roleid))))
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_VERIFIER_REQUIRED'; END IF;
EXCEPTION WHEN invalid_text_representation THEN
 RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_CONTEXT_DENIED';
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.provision_subject(
 p_tenant uuid,p_mapping uuid,p_authority uuid,p_subject bytea,p_actor uuid,p_audit bytea
) RETURNS uuid LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog SET row_security=on AS $fn$
DECLARE kept dayu_human_session_v1.subject_mappings;
BEGIN
 PERFORM dayu_human_session_v1.require_context(p_tenant,false);
 IF current_setting('role')<>'none' OR NOT EXISTS(SELECT FROM pg_roles WHERE rolname=session_user AND rolsuper)
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_OWNER_REQUIRED'; END IF;
 IF p_mapping IS NULL OR p_authority IS NULL OR p_actor IS NULL
    OR '00000000-0000-0000-0000-000000000000'::uuid IN(p_mapping,p_authority,p_actor)
 THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='M3_MAPPING_INVALID'; END IF;
 PERFORM 1 FROM dayu_platform.users WHERE(tenant_id,id)=(p_tenant,p_actor) FOR KEY SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_MAPPING_ACTOR_NOT_FOUND'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.m3-mapping.v1/'||p_tenant||'/'||p_mapping,0));
 INSERT INTO dayu_human_session_v1.subject_mappings VALUES
   (p_tenant,p_mapping,p_authority,p_subject,p_actor,p_audit,clock_timestamp()) ON CONFLICT DO NOTHING;
 SELECT * INTO STRICT kept FROM dayu_human_session_v1.subject_mappings WHERE(tenant_id,mapping_id)=(p_tenant,p_mapping);
 IF (kept.authority_id,kept.subject_binding,kept.actor_id,kept.audit_sha256)
    IS DISTINCT FROM(p_authority,p_subject,p_actor,p_audit)
 THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_MAPPING_CONFLICT'; END IF;
 RETURN p_mapping;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
 RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_MAPPING_CONFLICT';
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.revoke_mapping(p_tenant uuid,p_mapping uuid,p_audit bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
BEGIN
 PERFORM dayu_human_session_v1.require_context(p_tenant,false);
 IF current_setting('role')<>'none' OR NOT EXISTS(SELECT FROM pg_roles WHERE rolname=session_user AND rolsuper)
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_OWNER_REQUIRED'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.m3-mapping.v1/'||p_tenant||'/'||p_mapping,0));
 INSERT INTO dayu_human_session_v1.mapping_revocations VALUES(p_tenant,p_mapping,clock_timestamp(),p_audit)
 ON CONFLICT DO NOTHING;
 IF NOT EXISTS(SELECT FROM dayu_human_session_v1.mapping_revocations
   WHERE(tenant_id,mapping_id,audit_sha256)=(p_tenant,p_mapping,p_audit))
 THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_REVOCATION_CONFLICT'; END IF;
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.require_q60() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
DECLARE acknowledgement oid; authorization_function oid;
BEGIN
 IF NOT coalesce(has_schema_privilege(current_user,to_regnamespace('dayu_platform'),'USAGE'),false)
    OR NOT coalesce(has_schema_privilege(current_user,to_regnamespace('dayu_shadow_execution'),'USAGE'),false)
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_Q60_NOT_INSTALLED'; END IF;
 IF to_regclass('dayu_platform.human_decision_briefs') IS NULL
    OR to_regclass('dayu_platform.human_decision_brief_inputs') IS NULL
    OR to_regclass('dayu_shadow_execution.human_review_actions') IS NULL
    OR to_regclass('dayu_shadow_execution.published_brief_acknowledgements_v1') IS NULL
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_Q60_NOT_INSTALLED'; END IF;
 acknowledgement:=to_regprocedure('dayu_shadow_execution.record_published_brief_acknowledgement_v1(uuid,uuid,uuid,bigint,character,bytea)');
 authorization_function:=to_regprocedure('dayu_shadow_execution._authorize_human_action_v1(uuid,bytea)');
 IF acknowledgement IS NULL OR authorization_function IS NULL
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_Q60_NOT_INSTALLED'; END IF;
 IF NOT EXISTS(SELECT FROM pg_proc WHERE oid=acknowledgement AND prosecdef
   AND proowner=to_regrole('dayu_published_brief_ack_owner')
   AND provolatile='v' AND proparallel='u' AND NOT(proisstrict OR proleakproof)
   AND proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']::text[]
   AND prorettype=(SELECT reltype FROM pg_class WHERE oid=to_regclass('dayu_shadow_execution.published_brief_acknowledgements_v1'))
   AND ARRAY(SELECT coalesce(r.rolname::text,'PUBLIC') FROM aclexplode(proacl) a
     LEFT JOIN pg_roles r ON r.oid=a.grantee WHERE a.privilege_type='EXECUTE' ORDER BY 1)
       =ARRAY['dayu_platform_app','dayu_published_brief_ack_owner']::text[]
   AND NOT EXISTS(SELECT FROM aclexplode(proacl) a WHERE a.is_grantable)
   AND encode(sha256(convert_to(prosrc,'UTF8')),'hex')='55d19b75a854d860e421bb70ea2c93a9a4194e3b620b79e24215236b2b568c10')
 OR NOT EXISTS(SELECT FROM pg_proc WHERE oid=authorization_function AND prosecdef
   AND proowner=to_regrole('dayu_platform_function_owner')
   AND provolatile='v' AND proparallel='u' AND NOT(proisstrict OR proleakproof)
   AND proconfig=ARRAY['search_path=pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp','row_security=on','TimeZone=UTC']::text[]
   AND ARRAY(SELECT coalesce(r.rolname::text,'PUBLIC') FROM aclexplode(proacl) a
     LEFT JOIN pg_roles r ON r.oid=a.grantee WHERE a.privilege_type='EXECUTE' ORDER BY 1)
       IN(ARRAY['dayu_platform_function_owner','dayu_published_brief_ack_owner']::text[],
          ARRAY['dayu_platform_function_owner','dayu_published_brief_ack_owner','dayu_published_brief_read_owner']::text[])
   AND NOT EXISTS(SELECT FROM aclexplode(proacl) a WHERE a.is_grantable)
   AND encode(sha256(convert_to(prosrc,'UTF8')),'hex')='62d19ee5c0d8bf306e85d013376062d4ca47dbdcf419e36aa0b9ffc866f86c82')
 OR NOT has_function_privilege(current_user,acknowledgement,'EXECUTE')
 OR NOT has_function_privilege(current_user,authorization_function,'EXECUTE')
 OR NOT has_table_privilege(current_user,to_regclass('dayu_platform.human_decision_briefs'),'SELECT')
 OR NOT has_table_privilege(current_user,to_regclass('dayu_shadow_execution.human_review_actions'),'SELECT')
 OR NOT has_table_privilege(current_user,to_regclass('dayu_shadow_execution.published_brief_acknowledgements_v1'),'SELECT')
 OR NOT has_table_privilege(current_user,to_regclass('dayu_shadow_execution.published_brief_acknowledgements_v1'),'INSERT')
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_Q60_AUTHORITY_MISMATCH'; END IF;
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.require_target(
 p_tenant uuid,p_input uuid,p_input_version bigint,p_input_hash text,p_brief uuid,p_brief_version bigint,p_brief_hash text
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
BEGIN
 PERFORM dayu_human_session_v1.require_q60();
 BEGIN
 PERFORM 1 FROM dayu_platform.human_decision_briefs b
 WHERE(b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256::text,b.brief_id,b.brief_version,b.brief_sha256::text)
   =(p_tenant,p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash)
   AND b.review_status='REVIEW_REQUIRED' AND NOT(b.executable OR b.live_activation_allowed OR b.writes_broker);
 EXCEPTION WHEN undefined_table OR undefined_column OR undefined_function OR insufficient_privilege THEN
  RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_Q60_AUTHORITY_MISMATCH';
 END;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_BRIEF_TARGET_MISMATCH'; END IF;
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.register_session(
 p_tenant uuid,p_authority uuid,p_subject bytea,p_policy bigint,p_session uuid,
 p_authenticated timestamptz,p_verified timestamptz,p_expires timestamptz,p_evidence bytea,
 p_operation uuid,p_input uuid,p_input_version bigint,p_input_hash text,p_brief uuid,p_brief_version bigint,
 p_brief_hash text,p_action text,p_challenge uuid,p_challenge_issued timestamptz,p_challenge_expires timestamptz,
 p_challenge_hash bytea
) RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
DECLARE mapped dayu_human_session_v1.subject_mappings; expected dayu_human_session_v1.sessions;
 kept dayu_human_session_v1.sessions; previous dayu_human_session_v1.sessions; observed timestamptz;
BEGIN
 PERFORM dayu_human_session_v1.require_context(p_tenant,true);
 PERFORM dayu_human_session_v1.require_target(p_tenant,p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash);
 SELECT * INTO STRICT mapped FROM dayu_human_session_v1.subject_mappings
 WHERE(tenant_id,authority_id,subject_binding)=(p_tenant,p_authority,p_subject);
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.shadow-review-action.v1/'||p_tenant||'/'||mapped.actor_id||'/'||p_operation,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.m3-session.v1/'||p_tenant||'/'||p_session,0));
 PERFORM pg_advisory_xact_lock_shared(hashtextextended('dayu.m3-mapping.v1/'||p_tenant||'/'||mapped.mapping_id,0));
 expected:=ROW(p_tenant,p_session,mapped.mapping_id,mapped.actor_id,p_authority,p_policy,
   p_authenticated,p_verified,p_expires,p_evidence,p_operation,p_input,p_input_version,p_input_hash,
   p_brief,p_brief_version,p_brief_hash,p_action,p_challenge,p_challenge_issued,p_challenge_expires,p_challenge_hash,NULL);
 SELECT * INTO kept FROM dayu_human_session_v1.sessions WHERE(tenant_id,session_id)=(p_tenant,p_session);
 IF FOUND THEN
   expected.supersedes_session_id:=kept.supersedes_session_id;
   IF (p_authenticated<=p_verified AND p_challenge_issued<=p_verified AND p_verified<p_expires
          AND p_verified<=clock_timestamp() AND p_expires<=p_verified+interval '5 minutes') IS NOT TRUE THEN
     RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_SESSION_CONFLICT';
   END IF;
   expected.verified_at:=kept.verified_at;
   IF kept IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_SESSION_CONFLICT'; END IF;
   RETURN kept.verified_at;
 END IF;
 observed:=clock_timestamp();
 IF p_session IS NULL OR p_operation IS NULL OR p_challenge IS NULL
    OR '00000000-0000-0000-0000-000000000000'::uuid IN(p_session,p_operation,p_challenge)
    OR NOT(p_verified<=observed AND observed<p_expires AND observed<p_challenge_expires)
    OR EXISTS(SELECT FROM dayu_human_session_v1.mapping_revocations WHERE(tenant_id,mapping_id)=(p_tenant,mapped.mapping_id))
    OR EXISTS(SELECT FROM dayu_shadow_execution.human_review_actions
      WHERE(tenant_id,actor_id,operation_id)=(p_tenant,mapped.actor_id,p_operation))
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_SESSION_DENIED'; END IF;
 SELECT s.* INTO previous FROM dayu_human_session_v1.sessions s
 WHERE(s.tenant_id,s.actor_id,s.operation_id)=(p_tenant,mapped.actor_id,p_operation)
   AND NOT EXISTS(SELECT FROM dayu_human_session_v1.sessions successor
     WHERE(successor.tenant_id,successor.supersedes_session_id)=(s.tenant_id,s.session_id));
 IF FOUND THEN
   IF p_challenge_issued<=previous.challenge_issued_at
     OR(previous.brief_input_id,previous.brief_input_version,previous.brief_input_sha256,
      previous.brief_id,previous.brief_version,previous.brief_sha256)
     IS DISTINCT FROM(p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash)
   THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_SESSION_CONFLICT'; END IF;
   expected.supersedes_session_id:=previous.session_id;
 END IF;
 INSERT INTO dayu_human_session_v1.sessions SELECT(expected).*;
 RETURN p_verified;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
 RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_SESSION_DENIED';
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.revoke_session(p_tenant uuid,p_session uuid,p_audit bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
BEGIN
 PERFORM dayu_human_session_v1.require_context(p_tenant,true);
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.m3-session.v1/'||p_tenant||'/'||p_session,0));
 INSERT INTO dayu_human_session_v1.session_revocations VALUES(p_tenant,p_session,clock_timestamp(),p_audit)
 ON CONFLICT DO NOTHING;
 IF NOT EXISTS(SELECT FROM dayu_human_session_v1.session_revocations
   WHERE(tenant_id,session_id,audit_sha256)=(p_tenant,p_session,p_audit))
 THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_REVOCATION_CONFLICT'; END IF;
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.record_decision(
 p_tenant uuid,p_session uuid,p_operation uuid,p_input uuid,p_input_version bigint,p_input_hash text,
 p_brief uuid,p_brief_version bigint,p_brief_hash text,p_action text,p_challenge_hash bytea,p_bearer bytea,
 p_authority uuid,p_subject bytea,p_policy bigint,p_authenticated timestamptz,p_verified timestamptz,
 p_expires timestamptz,p_evidence bytea
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
DECLARE preliminary record; authorized record; proof dayu_human_session_v1.sessions;
 kept dayu_human_session_v1.decisions; ack record;
 observed timestamptz;
BEGIN
 PERFORM dayu_human_session_v1.require_context(p_tenant,false);
 PERFORM dayu_human_session_v1.require_target(p_tenant,p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash);
 SELECT * INTO STRICT preliminary FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.shadow-review-action.v1/'||p_tenant||'/'||preliminary.actor_id||'/'||p_operation,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('dayu.m3-session.v1/'||p_tenant||'/'||p_session,0));
 SELECT * INTO STRICT proof FROM dayu_human_session_v1.sessions
 WHERE(tenant_id,session_id,actor_id,operation_id)=(p_tenant,p_session,preliminary.actor_id,p_operation);
 PERFORM pg_advisory_xact_lock_shared(hashtextextended('dayu.m3-mapping.v1/'||p_tenant||'/'||proof.mapping_id,0));
 SELECT * INTO STRICT authorized FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
 IF (authorized.actor_id,authorized.token_id) IS DISTINCT FROM(preliminary.actor_id,preliminary.token_id)
 OR (proof.brief_input_id,proof.brief_input_version,proof.brief_input_sha256,proof.brief_id,
     proof.brief_version,proof.brief_sha256,proof.action_code,proof.challenge_sha256,
     proof.authority_id,proof.policy_version,proof.authenticated_at,proof.verified_at,proof.expires_at,proof.evidence_reference)
    IS DISTINCT FROM(p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash,p_action,p_challenge_hash,
       p_authority,p_policy,p_authenticated,p_verified,p_expires,p_evidence)
 OR NOT EXISTS(SELECT FROM dayu_human_session_v1.subject_mappings m
   WHERE(m.tenant_id,m.mapping_id,m.subject_binding)=(p_tenant,proof.mapping_id,p_subject))
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_DECISION_DENIED'; END IF;
 SELECT * INTO kept FROM dayu_human_session_v1.decisions
 WHERE(tenant_id,actor_id,operation_id)=(p_tenant,authorized.actor_id,p_operation);
 IF FOUND THEN
  IF kept.session_id<>p_session OR NOT EXISTS(
   SELECT FROM dayu_shadow_execution.published_brief_acknowledgements_v1 a
   WHERE(a.tenant_id,a.actor_id,a.operation_id,a.recorded_at,a.brief_input_id,a.brief_input_version,a.brief_input_sha256::text,
         a.brief_id,a.brief_version,a.brief_sha256::text)
     =(p_tenant,proof.actor_id,p_operation,kept.recorded_at,p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash))
  THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_DECISION_CONFLICT'; END IF;
  RETURN kept.session_id;
 END IF;
 observed:=clock_timestamp();
 IF NOT(proof.verified_at<=observed AND observed<proof.expires_at AND observed<proof.challenge_expires_at)
 OR EXISTS(SELECT FROM dayu_human_session_v1.sessions WHERE(tenant_id,supersedes_session_id)=(p_tenant,p_session))
 OR EXISTS(SELECT FROM dayu_human_session_v1.session_revocations WHERE(tenant_id,session_id)=(p_tenant,p_session))
 OR EXISTS(SELECT FROM dayu_human_session_v1.mapping_revocations WHERE(tenant_id,mapping_id)=(p_tenant,proof.mapping_id))
 OR EXISTS(SELECT FROM dayu_shadow_execution.human_review_actions
    WHERE(tenant_id,actor_id,operation_id)=(p_tenant,authorized.actor_id,p_operation))
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_DECISION_DENIED'; END IF;
 SELECT a.* INTO STRICT ack FROM dayu_shadow_execution.record_published_brief_acknowledgement_v1(
   p_tenant,p_operation,p_brief,p_brief_version,p_brief_hash::char(64),p_bearer) a;
 IF(ack.actor_id,ack.brief_input_id,ack.brief_input_version,ack.brief_input_sha256::text,
     ack.brief_id,ack.brief_version,ack.brief_sha256::text)
   IS DISTINCT FROM(proof.actor_id,p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash)
    OR NOT(proof.verified_at<=ack.recorded_at AND ack.recorded_at<proof.expires_at
           AND ack.recorded_at<proof.challenge_expires_at)
 THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='M3_DECISION_CONFLICT'; END IF;
 INSERT INTO dayu_human_session_v1.decisions VALUES(p_tenant,proof.actor_id,p_operation,p_session,ack.recorded_at);
 RETURN p_session;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
 RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_DECISION_DENIED';
END;
$fn$;

CREATE FUNCTION dayu_human_session_v1.read_decision(
 p_tenant uuid,p_operation uuid,p_input uuid,p_input_version bigint,p_input_hash text,
 p_brief uuid,p_brief_version bigint,p_brief_hash text,p_action text,p_challenge_hash bytea,p_bearer bytea
) RETURNS TABLE(actor_id uuid,session_id uuid,action_code text,recorded_at timestamptz,authority_id uuid,
 policy_version bigint,authenticated_at timestamptz,verified_at timestamptz,expires_at timestamptz,
 evidence_reference bytea,challenge_sha256 bytea,session_revoked_at timestamptz,mapping_revoked_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog SET row_security=on AS $fn$
DECLARE authorized record;
BEGIN
 IF nullif(current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_CONTEXT_DENIED'; END IF;
 PERFORM dayu_human_session_v1.require_q60();
 SELECT * INTO STRICT authorized FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
 RETURN QUERY SELECT d.actor_id,d.session_id,s.action_code,d.recorded_at,s.authority_id,s.policy_version,
   s.authenticated_at,s.verified_at,s.expires_at,s.evidence_reference,s.challenge_sha256,sr.revoked_at,mr.revoked_at
 FROM dayu_human_session_v1.decisions d JOIN dayu_human_session_v1.sessions s USING(tenant_id,session_id)
 LEFT JOIN dayu_human_session_v1.session_revocations sr USING(tenant_id,session_id)
 LEFT JOIN dayu_human_session_v1.mapping_revocations mr ON(mr.tenant_id,mr.mapping_id)=(s.tenant_id,s.mapping_id)
 WHERE(d.tenant_id,d.actor_id,d.operation_id)=(p_tenant,authorized.actor_id,p_operation)
   AND(s.brief_input_id,s.brief_input_version,s.brief_input_sha256,s.brief_id,s.brief_version,
       s.brief_sha256,s.action_code,s.challenge_sha256)
      =(p_input,p_input_version,p_input_hash,p_brief,p_brief_version,p_brief_hash,p_action,p_challenge_hash);
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_DECISION_NOT_FOUND'; END IF;
END;
$fn$;

DO $acl$
DECLARE routine regprocedure; name text;
BEGIN
 FOR routine,name IN SELECT p.oid::regprocedure,p.proname FROM pg_proc p
   WHERE p.pronamespace='dayu_human_session_v1'::regnamespace LOOP
  EXECUTE format('ALTER FUNCTION %s OWNER TO dayu_published_brief_ack_owner',routine);
  EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC,dayu_platform_app,dayu_platform_audit,
    dayu_human_session_verifier',routine);
  IF to_regrole('dayu_platform_system_executor') IS NOT NULL THEN
   EXECUTE format('REVOKE ALL ON FUNCTION %s FROM dayu_platform_system_executor',routine);
  END IF;
  IF name IN('register_session','revoke_session') THEN
   EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO dayu_human_session_verifier',routine);
  ELSIF name IN('record_decision','read_decision') THEN
   EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO dayu_platform_app',routine);
  END IF;
 END LOOP;
END;
$acl$;
"""
