-- 隔离合成身份源。独立登录可签发绑定具体 Q60 的会话证明。
CREATE ROLE dayu_synthetic_brief_session_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
CREATE ROLE dayu_synthetic_brief_session_issuer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_shadow_execution TO dayu_synthetic_brief_session_owner,dayu_synthetic_brief_session_issuer;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_synthetic_brief_session_owner;
GRANT SELECT ON dayu_platform.human_decision_briefs,dayu_shadow_execution.human_review_actions
    TO dayu_synthetic_brief_session_owner;
CREATE POLICY synthetic_brief_session_target ON dayu_platform.human_decision_briefs
    FOR SELECT TO dayu_synthetic_brief_session_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY synthetic_brief_session_action ON dayu_shadow_execution.human_review_actions
    FOR SELECT TO dayu_synthetic_brief_session_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT EXECUTE ON FUNCTION dayu_shadow_execution._authorize_human_action_v1(uuid,bytea),
    dayu_shadow_execution.record_published_brief_acknowledgement_v1(uuid,uuid,uuid,bigint,character,bytea)
    TO dayu_synthetic_brief_session_owner;

CREATE TABLE dayu_shadow_execution.synthetic_brief_subjects_v1 (
    tenant_id uuid NOT NULL,
    approval_id uuid NOT NULL,
    issuer_id uuid NOT NULL,
    issuer_login name NOT NULL,
    issuer_login_oid oid NOT NULL,
    audience text NOT NULL CHECK (audience='dayu-shadow-brief'),
    subject_sha256 character(64) NOT NULL CHECK (subject_sha256 ~ '^[0-9a-f]{64}$'),
    actor_id uuid NOT NULL,
    review_sha256 character(64) NOT NULL CHECK (review_sha256 ~ '^[0-9a-f]{64}$'),
    valid_from timestamptz NOT NULL CHECK (isfinite(valid_from)),
    valid_until timestamptz NOT NULL CHECK (isfinite(valid_until) AND valid_until>valid_from),
    PRIMARY KEY (tenant_id,approval_id),
    UNIQUE (tenant_id,issuer_id,subject_sha256),
    UNIQUE (tenant_id,approval_id,actor_id),
    FOREIGN KEY (tenant_id,actor_id) REFERENCES dayu_platform.users (tenant_id,id) MATCH FULL
);

CREATE TABLE dayu_shadow_execution.synthetic_brief_sessions_v1 (
    tenant_id uuid NOT NULL,
    session_id uuid NOT NULL,
    approval_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    brief_id uuid NOT NULL,
    brief_version bigint NOT NULL CHECK (brief_version>0),
    brief_sha256 character(64) NOT NULL CHECK (brief_sha256 ~ '^[0-9a-f]{64}$'),
    claim_sha256 character(64) NOT NULL CHECK (claim_sha256 ~ '^[0-9a-f]{64}$'),
    issued_at timestamptz NOT NULL CHECK (isfinite(issued_at)),
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at) AND expires_at>issued_at),
    PRIMARY KEY (tenant_id,session_id),
    UNIQUE (tenant_id,actor_id,operation_id),
    UNIQUE (tenant_id,session_id,actor_id,operation_id),
    FOREIGN KEY (tenant_id,approval_id,actor_id)
        REFERENCES dayu_shadow_execution.synthetic_brief_subjects_v1 (tenant_id,approval_id,actor_id) MATCH FULL
);

CREATE TABLE dayu_shadow_execution.synthetic_brief_session_revocations_v1 (
    tenant_id uuid NOT NULL,
    session_id uuid NOT NULL,
    revoked_at timestamptz NOT NULL CHECK (isfinite(revoked_at)),
    PRIMARY KEY (tenant_id,session_id),
    FOREIGN KEY (tenant_id,session_id)
        REFERENCES dayu_shadow_execution.synthetic_brief_sessions_v1 (tenant_id,session_id) MATCH FULL
);

CREATE TABLE dayu_shadow_execution.synthetic_brief_session_acks_v1 (
    tenant_id uuid NOT NULL,
    session_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    PRIMARY KEY (tenant_id,actor_id,operation_id),
    UNIQUE (tenant_id,session_id),
    FOREIGN KEY (tenant_id,session_id,actor_id,operation_id)
        REFERENCES dayu_shadow_execution.synthetic_brief_sessions_v1
            (tenant_id,session_id,actor_id,operation_id) MATCH FULL,
    FOREIGN KEY (tenant_id,actor_id,operation_id)
        REFERENCES dayu_shadow_execution.published_brief_acknowledgements_v1
            (tenant_id,actor_id,operation_id) MATCH FULL
);

-- 审核主体只能由隔离装配写入。应用和签发角色均通过各自的入口操作。
DO $protect$
DECLARE relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY['synthetic_brief_subjects_v1','synthetic_brief_sessions_v1',
        'synthetic_brief_session_revocations_v1','synthetic_brief_session_acks_v1']
    LOOP
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I ENABLE ROW LEVEL SECURITY',relation);
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I FORCE ROW LEVEL SECURITY',relation);
        EXECUTE format('CREATE POLICY synthetic_brief_session_read ON dayu_shadow_execution.%I
            FOR SELECT TO dayu_synthetic_brief_session_owner USING (tenant_id::text=current_setting(''app.tenant_id'',true))',
            relation);
        EXECUTE format('REVOKE ALL ON dayu_shadow_execution.%I FROM PUBLIC,dayu_platform_app,dayu_platform_audit,
            dayu_platform_system_executor,dayu_platform_function_owner,dayu_synthetic_brief_session_issuer',relation);
        EXECUTE format('GRANT SELECT ON dayu_shadow_execution.%I TO dayu_synthetic_brief_session_owner',relation);
        IF relation<>'synthetic_brief_subjects_v1' THEN
            EXECUTE format('CREATE POLICY synthetic_brief_session_insert ON dayu_shadow_execution.%I
                FOR INSERT TO dayu_synthetic_brief_session_owner
                WITH CHECK (tenant_id::text=current_setting(''app.tenant_id'',true))',relation);
            EXECUTE format('GRANT INSERT ON dayu_shadow_execution.%I TO dayu_synthetic_brief_session_owner',relation);
        END IF;
        EXECUTE format('CREATE TRIGGER synthetic_brief_session_no_change BEFORE UPDATE OR DELETE
            ON dayu_shadow_execution.%I FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('CREATE TRIGGER synthetic_brief_session_no_truncate BEFORE TRUNCATE
            ON dayu_shadow_execution.%I FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I ENABLE ALWAYS TRIGGER synthetic_brief_session_no_change',relation);
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I ENABLE ALWAYS TRIGGER synthetic_brief_session_no_truncate',relation);
    END LOOP;
END;
$protect$;

CREATE FUNCTION dayu_shadow_execution._require_synthetic_brief_issuer_v1(
    p_tenant uuid,p_approval uuid,p_issuer uuid,p_audience text,p_subject character(64)
) RETURNS dayu_shadow_execution.synthetic_brief_subjects_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE approved dayu_shadow_execution.synthetic_brief_subjects_v1%ROWTYPE;
BEGIN
    IF p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SYNTHETIC_BRIEF_ISSUER_DENIED';
    END IF;
    SELECT a.* INTO STRICT approved FROM dayu_shadow_execution.synthetic_brief_subjects_v1 a
    JOIN pg_roles r ON (r.oid,r.rolname)=(a.issuer_login_oid,a.issuer_login)
    JOIN pg_auth_members m ON m.member=r.oid
    WHERE (a.tenant_id,a.approval_id,a.issuer_id,a.audience,a.subject_sha256)=(p_tenant,p_approval,p_issuer,p_audience,p_subject)
      AND r.rolname=session_user AND r.rolcanlogin AND r.rolinherit
      AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
      AND m.roleid='dayu_synthetic_brief_session_issuer'::regrole
      AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
      AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=r.oid AND other.roleid<>m.roleid);
    RETURN approved;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SYNTHETIC_BRIEF_ISSUER_DENIED';
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.issue_synthetic_brief_session_v1(
    p_tenant uuid,p_approval uuid,p_issuer uuid,p_audience text,p_subject character(64),p_session uuid,p_operation uuid,
    p_brief uuid,p_version bigint,p_hash character(64),p_claim_hash character(64),p_expires timestamptz
) RETURNS dayu_shadow_execution.synthetic_brief_sessions_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved dayu_shadow_execution.synthetic_brief_subjects_v1%ROWTYPE;
    retained dayu_shadow_execution.synthetic_brief_sessions_v1%ROWTYPE;
    observed timestamptz;
BEGIN
    approved:=dayu_shadow_execution._require_synthetic_brief_issuer_v1(p_tenant,p_approval,p_issuer,p_audience,p_subject);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SYNTHETIC_BRIEF_SESSION_REQUIRES_READ_COMMITTED';
    END IF;
    IF p_session IS NULL OR p_operation IS NULL OR (p_claim_hash ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SYNTHETIC_BRIEF_SESSION_INVALID';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('dayu.synthetic-brief-session.v1/'||p_tenant||'/'||p_session,0));
    observed:=clock_timestamp();
    IF (approved.valid_from<=observed AND observed<p_expires AND p_expires<=approved.valid_until) IS NOT TRUE
       OR NOT EXISTS (SELECT 1 FROM dayu_platform.human_decision_briefs b
           WHERE (b.tenant_id,b.brief_id,b.brief_version,b.brief_sha256)=(p_tenant,p_brief,p_version,p_hash)
             AND b.review_status='REVIEW_REQUIRED' AND NOT (b.executable OR b.live_activation_allowed OR b.writes_broker)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_BRIEF_SESSION_INVALID';
    END IF;
    SELECT s.* INTO retained FROM dayu_shadow_execution.synthetic_brief_sessions_v1 s
    WHERE (s.tenant_id,s.session_id)=(p_tenant,p_session);
    IF NOT FOUND THEN
        INSERT INTO dayu_shadow_execution.synthetic_brief_sessions_v1 VALUES
            (p_tenant,p_session,p_approval,approved.actor_id,p_operation,p_brief,p_version,p_hash,p_claim_hash,observed,p_expires)
        RETURNING * INTO STRICT retained;
    END IF;
    IF (retained.approval_id,retained.actor_id,retained.operation_id,retained.brief_id,retained.brief_version,
        retained.brief_sha256,retained.claim_sha256,retained.expires_at) IS DISTINCT FROM
       (p_approval,approved.actor_id,p_operation,p_brief,p_version,p_hash,p_claim_hash,p_expires) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SYNTHETIC_BRIEF_SESSION_CONFLICT';
    END IF;
    RETURN retained;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.revoke_synthetic_brief_session_v1(
    p_tenant uuid,p_approval uuid,p_issuer uuid,p_audience text,p_subject character(64),p_session uuid
) RETURNS timestamptz
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE revoked timestamptz;
BEGIN
    PERFORM dayu_shadow_execution._require_synthetic_brief_issuer_v1(p_tenant,p_approval,p_issuer,p_audience,p_subject);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SYNTHETIC_BRIEF_SESSION_REQUIRES_READ_COMMITTED';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('dayu.synthetic-brief-session.v1/'||p_tenant||'/'||p_session,0));
    IF NOT EXISTS (SELECT 1 FROM dayu_shadow_execution.synthetic_brief_sessions_v1 s
        WHERE (s.tenant_id,s.session_id,s.approval_id)=(p_tenant,p_session,p_approval)) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SYNTHETIC_BRIEF_ISSUER_DENIED';
    END IF;
    INSERT INTO dayu_shadow_execution.synthetic_brief_session_revocations_v1 VALUES (p_tenant,p_session,clock_timestamp())
    ON CONFLICT DO NOTHING;
    SELECT r.revoked_at INTO STRICT revoked FROM dayu_shadow_execution.synthetic_brief_session_revocations_v1 r
    WHERE (r.tenant_id,r.session_id)=(p_tenant,p_session);
    RETURN revoked;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.record_synthetic_session_brief_ack_v1(
    p_tenant uuid,p_session uuid,p_operation uuid,p_brief uuid,p_version bigint,p_hash character(64),p_bearer bytea
) RETURNS dayu_shadow_execution.published_brief_acknowledgements_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    preliminary record;
    proof dayu_shadow_execution.synthetic_brief_sessions_v1%ROWTYPE;
    bound dayu_shadow_execution.synthetic_brief_session_acks_v1%ROWTYPE;
    ack dayu_shadow_execution.published_brief_acknowledgements_v1%ROWTYPE;
    invalid constant text:='SYNTHETIC_BRIEF_SESSION_DENIED';
BEGIN
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SYNTHETIC_BRIEF_SESSION_REQUIRES_READ_COMMITTED';
    END IF;
    IF p_session IS NULL OR p_operation IS NULL OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT preliminary FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
    -- 同一个操作的裸应用确认和带会话确认共用原锁，再锁会话以与撤销串行。
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'dayu.shadow-review-action.v1/'||p_tenant||'/'||preliminary.actor_id||'/'||p_operation,0));
    PERFORM pg_advisory_xact_lock(hashtextextended('dayu.synthetic-brief-session.v1/'||p_tenant||'/'||p_session,0));
    SELECT s.* INTO STRICT proof FROM dayu_shadow_execution.synthetic_brief_sessions_v1 s
    WHERE (s.tenant_id,s.session_id,s.actor_id,s.operation_id,s.brief_id,s.brief_version,s.brief_sha256)
        =(p_tenant,p_session,preliminary.actor_id,p_operation,p_brief,p_version,p_hash)
      AND s.issued_at<=clock_timestamp() AND s.expires_at>clock_timestamp()
      AND NOT EXISTS (SELECT 1 FROM dayu_shadow_execution.synthetic_brief_session_revocations_v1 r
          WHERE (r.tenant_id,r.session_id)=(s.tenant_id,s.session_id));
    SELECT b.* INTO bound FROM dayu_shadow_execution.synthetic_brief_session_acks_v1 b
    WHERE (b.tenant_id,b.actor_id,b.operation_id)=(p_tenant,preliminary.actor_id,p_operation);
    IF (bound.session_id IS NOT NULL AND bound.session_id<>p_session)
       OR (bound.session_id IS NULL AND EXISTS (SELECT 1 FROM dayu_shadow_execution.human_review_actions a
           WHERE (a.tenant_id,a.actor_id,a.operation_id)=(p_tenant,preliminary.actor_id,p_operation))) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SYNTHETIC_BRIEF_SESSION_CONFLICT';
    END IF;
    ack:=dayu_shadow_execution.record_published_brief_acknowledgement_v1(
        p_tenant,p_operation,p_brief,p_version,p_hash,p_bearer);
    IF ack.actor_id IS DISTINCT FROM proof.actor_id OR (ack.recorded_at>=proof.issued_at AND ack.recorded_at<proof.expires_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    IF bound.session_id IS NULL THEN
        INSERT INTO dayu_shadow_execution.synthetic_brief_session_acks_v1 VALUES
            (p_tenant,p_session,proof.actor_id,p_operation);
    END IF;
    RETURN ack;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._require_synthetic_brief_issuer_v1(uuid,uuid,uuid,text,character)
    OWNER TO dayu_synthetic_brief_session_owner;
ALTER FUNCTION dayu_shadow_execution.issue_synthetic_brief_session_v1(uuid,uuid,uuid,text,character,uuid,uuid,uuid,bigint,character,character,timestamptz)
    OWNER TO dayu_synthetic_brief_session_owner;
ALTER FUNCTION dayu_shadow_execution.revoke_synthetic_brief_session_v1(uuid,uuid,uuid,text,character,uuid)
    OWNER TO dayu_synthetic_brief_session_owner;
ALTER FUNCTION dayu_shadow_execution.record_synthetic_session_brief_ack_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)
    OWNER TO dayu_synthetic_brief_session_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._require_synthetic_brief_issuer_v1(uuid,uuid,uuid,text,character),
    dayu_shadow_execution.issue_synthetic_brief_session_v1(uuid,uuid,uuid,text,character,uuid,uuid,uuid,bigint,character,character,timestamptz),
    dayu_shadow_execution.revoke_synthetic_brief_session_v1(uuid,uuid,uuid,text,character,uuid),
    dayu_shadow_execution.record_synthetic_session_brief_ack_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.issue_synthetic_brief_session_v1(
        uuid,uuid,uuid,text,character,uuid,uuid,uuid,bigint,character,character,timestamptz),
    dayu_shadow_execution.revoke_synthetic_brief_session_v1(uuid,uuid,uuid,text,character,uuid)
    TO dayu_synthetic_brief_session_issuer;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.record_synthetic_session_brief_ack_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)
    TO dayu_platform_app;
