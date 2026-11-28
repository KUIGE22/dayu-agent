-- 在原确认回执上保留由同一会话授权的影子决策。签发和应用登录沿用原权限。
CREATE TABLE dayu_shadow_execution.synthetic_brief_decision_intents_v1 (
    tenant_id uuid NOT NULL,
    session_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    action_code text NOT NULL CHECK (action_code IN ('ACCEPT_SHADOW_RECOMMENDATION','REJECT','DEFER')),
    PRIMARY KEY (tenant_id,session_id),
    UNIQUE (tenant_id,actor_id,operation_id),
    UNIQUE (tenant_id,session_id,actor_id,operation_id,action_code),
    FOREIGN KEY (tenant_id,session_id,actor_id,operation_id)
        REFERENCES dayu_shadow_execution.synthetic_brief_sessions_v1
            (tenant_id,session_id,actor_id,operation_id) MATCH FULL
);

ALTER TABLE dayu_shadow_execution.synthetic_brief_session_acks_v1
    ADD CONSTRAINT uq_synthetic_session_ack_full_v1 UNIQUE (tenant_id,actor_id,operation_id,session_id);

CREATE TABLE dayu_shadow_execution.synthetic_brief_decisions_v1 (
    tenant_id uuid NOT NULL,
    session_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    action_code text NOT NULL,
    PRIMARY KEY (tenant_id,actor_id,operation_id),
    FOREIGN KEY (tenant_id,session_id,actor_id,operation_id,action_code)
        REFERENCES dayu_shadow_execution.synthetic_brief_decision_intents_v1
            (tenant_id,session_id,actor_id,operation_id,action_code) MATCH FULL,
    FOREIGN KEY (tenant_id,actor_id,operation_id,session_id)
        REFERENCES dayu_shadow_execution.synthetic_brief_session_acks_v1
            (tenant_id,actor_id,operation_id,session_id) MATCH FULL
);

DO $protect$
DECLARE relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY['synthetic_brief_decision_intents_v1','synthetic_brief_decisions_v1'] LOOP
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I ENABLE ROW LEVEL SECURITY',relation);
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I FORCE ROW LEVEL SECURITY',relation);
        EXECUTE format('CREATE POLICY synthetic_brief_decision_scope ON dayu_shadow_execution.%I
            TO dayu_synthetic_brief_session_owner USING (tenant_id::text=current_setting(''app.tenant_id'',true))
            WITH CHECK (tenant_id::text=current_setting(''app.tenant_id'',true))',relation);
        EXECUTE format('REVOKE ALL ON dayu_shadow_execution.%I FROM PUBLIC,dayu_platform_app,dayu_platform_audit,
            dayu_platform_system_executor,dayu_platform_function_owner,dayu_synthetic_brief_session_issuer',relation);
        EXECUTE format('GRANT SELECT, INSERT ON dayu_shadow_execution.%I TO dayu_synthetic_brief_session_owner',relation);
        EXECUTE format('CREATE TRIGGER synthetic_brief_decision_no_change BEFORE UPDATE OR DELETE
            ON dayu_shadow_execution.%I FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('CREATE TRIGGER synthetic_brief_decision_no_truncate BEFORE TRUNCATE
            ON dayu_shadow_execution.%I FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I ENABLE ALWAYS TRIGGER synthetic_brief_decision_no_change',relation);
        EXECUTE format('ALTER TABLE dayu_shadow_execution.%I ENABLE ALWAYS TRIGGER synthetic_brief_decision_no_truncate',relation);
    END LOOP;
END;
$protect$;

CREATE FUNCTION dayu_shadow_execution.issue_synthetic_brief_decision_v1(
    p_tenant uuid,p_approval uuid,p_issuer uuid,p_audience text,p_subject character(64),p_session uuid,
    p_operation uuid,p_brief uuid,p_version bigint,p_hash character(64),p_claim_hash character(64),
    p_expires timestamptz,p_action text
) RETURNS dayu_shadow_execution.synthetic_brief_sessions_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approved dayu_shadow_execution.synthetic_brief_subjects_v1%ROWTYPE;
    proof dayu_shadow_execution.synthetic_brief_sessions_v1%ROWTYPE;
    intent dayu_shadow_execution.synthetic_brief_decision_intents_v1%ROWTYPE;
    conflict constant text:='SYNTHETIC_BRIEF_DECISION_CONFLICT';
BEGIN
    approved:=dayu_shadow_execution._require_synthetic_brief_issuer_v1(p_tenant,p_approval,p_issuer,p_audience,p_subject);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SYNTHETIC_BRIEF_SESSION_REQUIRES_READ_COMMITTED';
    END IF;
    IF p_session IS NULL OR p_operation IS NULL
       OR (p_action IN ('ACCEPT_SHADOW_RECOMMENDATION','REJECT','DEFER')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SYNTHETIC_BRIEF_DECISION_INVALID';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'dayu.shadow-review-action.v1/'||p_tenant||'/'||approved.actor_id||'/'||p_operation,0));
    PERFORM pg_advisory_xact_lock(hashtextextended('dayu.synthetic-brief-session.v1/'||p_tenant||'/'||p_session,0));
    SELECT i.* INTO intent FROM dayu_shadow_execution.synthetic_brief_decision_intents_v1 i
    WHERE (i.tenant_id,i.session_id)=(p_tenant,p_session);
    IF intent.session_id IS NULL AND (
        EXISTS (SELECT 1 FROM dayu_shadow_execution.human_review_actions a
            WHERE (a.tenant_id,a.actor_id,a.operation_id)=(p_tenant,approved.actor_id,p_operation))
        OR EXISTS (SELECT 1 FROM dayu_shadow_execution.synthetic_brief_sessions_v1 s
            WHERE (s.tenant_id,s.session_id)=(p_tenant,p_session))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE=conflict;
    END IF;
    proof:=dayu_shadow_execution.issue_synthetic_brief_session_v1(
        p_tenant,p_approval,p_issuer,p_audience,p_subject,p_session,p_operation,p_brief,p_version,p_hash,p_claim_hash,p_expires);
    IF intent.session_id IS NULL THEN
        INSERT INTO dayu_shadow_execution.synthetic_brief_decision_intents_v1 VALUES
            (proof.tenant_id,proof.session_id,proof.actor_id,proof.operation_id,p_action);
    ELSIF (intent.actor_id,intent.operation_id,intent.action_code) IS DISTINCT FROM (proof.actor_id,p_operation,p_action) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE=conflict;
    END IF;
    RETURN proof;
END;
$body$;

-- 原确认的动作锁保持共享。已签发的决策只能与对应的动作记录一起提交。
CREATE FUNCTION dayu_shadow_execution._require_synthetic_brief_decision_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR EXISTS (
           SELECT 1 FROM dayu_shadow_execution.synthetic_brief_decision_intents_v1 i
           WHERE (i.tenant_id,i.actor_id,i.operation_id)=(NEW.tenant_id,NEW.actor_id,NEW.operation_id)
             AND NOT EXISTS (SELECT 1 FROM dayu_shadow_execution.synthetic_brief_decisions_v1 d
                 WHERE (d.tenant_id,d.actor_id,d.operation_id,d.session_id,d.action_code)
                     =(i.tenant_id,i.actor_id,i.operation_id,i.session_id,i.action_code))
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_BRIEF_DECISION_REQUIRED';
    END IF;
    RETURN NULL;
END;
$body$;

CREATE CONSTRAINT TRIGGER require_synthetic_brief_decision_v1 AFTER INSERT ON dayu_shadow_execution.human_review_actions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._require_synthetic_brief_decision_v1();
ALTER TABLE dayu_shadow_execution.human_review_actions ENABLE ALWAYS TRIGGER require_synthetic_brief_decision_v1;

CREATE FUNCTION dayu_shadow_execution.record_synthetic_brief_decision_v1(
    p_tenant uuid,p_session uuid,p_operation uuid,p_brief uuid,p_version bigint,p_hash character(64),
    p_bearer bytea,p_action text
) RETURNS TABLE(ack dayu_shadow_execution.published_brief_acknowledgements_v1,action_code text,session_id uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    authenticated record;
    intent dayu_shadow_execution.synthetic_brief_decision_intents_v1%ROWTYPE;
    retained dayu_shadow_execution.synthetic_brief_decisions_v1%ROWTYPE;
BEGIN
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SYNTHETIC_BRIEF_SESSION_REQUIRES_READ_COMMITTED';
    END IF;
    SELECT * INTO STRICT authenticated FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'dayu.shadow-review-action.v1/'||p_tenant||'/'||authenticated.actor_id||'/'||p_operation,0));
    SELECT i.* INTO STRICT intent FROM dayu_shadow_execution.synthetic_brief_decision_intents_v1 i
    WHERE (i.tenant_id,i.session_id,i.actor_id,i.operation_id,i.action_code)
        =(p_tenant,p_session,authenticated.actor_id,p_operation,p_action);
    ack:=dayu_shadow_execution.record_synthetic_session_brief_ack_v1(
        p_tenant,p_session,p_operation,p_brief,p_version,p_hash,p_bearer);
    SELECT d.* INTO retained FROM dayu_shadow_execution.synthetic_brief_decisions_v1 d
    WHERE (d.tenant_id,d.actor_id,d.operation_id)=(p_tenant,intent.actor_id,p_operation);
    IF NOT FOUND THEN
        INSERT INTO dayu_shadow_execution.synthetic_brief_decisions_v1 VALUES
            (p_tenant,p_session,intent.actor_id,p_operation,intent.action_code)
        RETURNING * INTO STRICT retained;
    END IF;
    IF (ack.actor_id,retained.session_id,retained.action_code) IS DISTINCT FROM (intent.actor_id,p_session,p_action) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SYNTHETIC_BRIEF_DECISION_CONFLICT';
    END IF;
    action_code:=retained.action_code;
    session_id:=retained.session_id;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SYNTHETIC_BRIEF_DECISION_DENIED';
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.read_synthetic_brief_decision_v1(
    p_tenant uuid,p_operation uuid,p_brief uuid,p_version bigint,p_hash character(64),p_bearer bytea
) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE selected text;
BEGIN
    SELECT d.action_code INTO STRICT selected
    FROM dayu_shadow_execution.read_synthetic_session_brief_ack_v1(
        p_tenant,p_operation,p_brief,p_version,p_hash,p_bearer) a
    JOIN dayu_shadow_execution.synthetic_brief_decisions_v1 d
      ON (d.tenant_id,d.actor_id,d.operation_id,d.session_id)=(a.tenant_id,a.actor_id,a.operation_id,a.session_id);
    RETURN selected;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_BRIEF_DECISION_NOT_FOUND';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution.issue_synthetic_brief_decision_v1(
    uuid,uuid,uuid,text,character,uuid,uuid,uuid,bigint,character,character,timestamptz,text)
    OWNER TO dayu_synthetic_brief_session_owner;
ALTER FUNCTION dayu_shadow_execution._require_synthetic_brief_decision_v1() OWNER TO dayu_synthetic_brief_session_owner;
ALTER FUNCTION dayu_shadow_execution.record_synthetic_brief_decision_v1(uuid,uuid,uuid,uuid,bigint,character,bytea,text)
    OWNER TO dayu_synthetic_brief_session_owner;
ALTER FUNCTION dayu_shadow_execution.read_synthetic_brief_decision_v1(uuid,uuid,uuid,bigint,character,bytea)
    OWNER TO dayu_synthetic_brief_session_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution.issue_synthetic_brief_decision_v1(
        uuid,uuid,uuid,text,character,uuid,uuid,uuid,bigint,character,character,timestamptz,text),
    dayu_shadow_execution._require_synthetic_brief_decision_v1(),
    dayu_shadow_execution.record_synthetic_brief_decision_v1(uuid,uuid,uuid,uuid,bigint,character,bytea,text),
    dayu_shadow_execution.read_synthetic_brief_decision_v1(uuid,uuid,uuid,bigint,character,bytea)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_synthetic_brief_session_issuer;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.issue_synthetic_brief_decision_v1(
        uuid,uuid,uuid,text,character,uuid,uuid,uuid,bigint,character,character,timestamptz,text)
    TO dayu_synthetic_brief_session_issuer;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.record_synthetic_brief_decision_v1(uuid,uuid,uuid,uuid,bigint,character,bytea,text),
    dayu_shadow_execution.read_synthetic_brief_decision_v1(uuid,uuid,uuid,bigint,character,bytea)
    TO dayu_platform_app;
