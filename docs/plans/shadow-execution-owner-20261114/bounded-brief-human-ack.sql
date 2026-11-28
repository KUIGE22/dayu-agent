-- Bind an authenticated application acknowledgement to the exact published
-- Q60 decision, through the existing Q68 human action authority.
DO $ack_owner$
BEGIN
 IF NOT EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname='dayu_published_brief_ack_owner') THEN
  CREATE ROLE dayu_published_brief_ack_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
   NOREPLICATION NOBYPASSRLS;
 END IF;
 IF NOT EXISTS(SELECT FROM pg_catalog.pg_roles r WHERE r.rolname='dayu_published_brief_ack_owner'
   AND NOT(r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
   AND NOT EXISTS(SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN(m.member,m.roleid)))
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='PUBLISHED_BRIEF_ACK_OWNER_INVALID'; END IF;
END;
$ack_owner$;
GRANT USAGE ON SCHEMA dayu_shadow_execution,dayu_platform TO dayu_published_brief_ack_owner;
GRANT SELECT ON dayu_shadow_execution.human_review_actions,dayu_platform.human_decision_briefs
    TO dayu_published_brief_ack_owner;
CREATE POLICY published_brief_ack_action_read_v1 ON dayu_shadow_execution.human_review_actions
    FOR SELECT TO dayu_published_brief_ack_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY published_brief_ack_target_read_v1 ON dayu_platform.human_decision_briefs
    FOR SELECT TO dayu_published_brief_ack_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT EXECUTE ON FUNCTION dayu_shadow_execution._authorize_human_action_v1(uuid,bytea),
    dayu_shadow_execution.record_human_decision_action_v1(uuid,uuid,uuid,bigint,text,bytea)
    TO dayu_published_brief_ack_owner;

CREATE TABLE dayu_shadow_execution.published_brief_acknowledgements_v1 (
    tenant_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 character(64) NOT NULL,
    horizon_id varchar(48) NOT NULL,
    cost_cutoff_at timestamptz NOT NULL,
    cost_set_id uuid NOT NULL,
    cost_set_version bigint NOT NULL,
    cost_set_sha256 character(64) NOT NULL,
    evaluation_version bigint NOT NULL,
    brief_input_id uuid NOT NULL,
    brief_input_version bigint NOT NULL,
    brief_input_sha256 character(64) NOT NULL,
    brief_id uuid NOT NULL,
    brief_version bigint NOT NULL,
    brief_sha256 character(64) NOT NULL,
    recorded_at timestamptz NOT NULL CHECK (isfinite(recorded_at)),
    PRIMARY KEY (tenant_id,actor_id,operation_id),
    FOREIGN KEY (tenant_id,actor_id,operation_id)
        REFERENCES dayu_shadow_execution.human_review_actions (tenant_id,actor_id,operation_id) MATCH FULL,
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,horizon_id,cost_cutoff_at,
        cost_set_id,cost_set_version,cost_set_sha256,evaluation_version,brief_input_id,brief_input_version,
        brief_input_sha256,brief_id,brief_version,brief_sha256)
      REFERENCES dayu_platform.human_decision_briefs
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,horizon_id,cost_cutoff_at,
         cost_set_id,cost_set_version,cost_set_sha256,evaluation_version,brief_input_id,brief_input_version,
         brief_input_sha256,brief_id,brief_version,brief_sha256) MATCH FULL
);
ALTER TABLE dayu_shadow_execution.published_brief_acknowledgements_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.published_brief_acknowledgements_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY published_brief_ack_owner_v1 ON dayu_shadow_execution.published_brief_acknowledgements_v1
    TO dayu_published_brief_ack_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.published_brief_acknowledgements_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_shadow_execution.published_brief_acknowledgements_v1 TO dayu_published_brief_ack_owner;
CREATE FUNCTION dayu_shadow_execution._guard_published_brief_ack_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF current_user<>'dayu_published_brief_ack_owner' OR NOT EXISTS (
        SELECT 1 FROM dayu_shadow_execution.human_review_actions a
        JOIN dayu_platform.human_decision_briefs b USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,outcome_snapshot_id,
            outcome_snapshot_version,outcome_snapshot_sha256,horizon_id,cost_cutoff_at,cost_set_id,
            cost_set_version,cost_set_sha256,evaluation_version,brief_input_id,brief_input_version,brief_input_sha256)
        WHERE (a.tenant_id,a.actor_id,a.operation_id,a.recorded_at,b.brief_id,b.brief_version,b.brief_sha256)
            =(NEW.tenant_id,NEW.actor_id,NEW.operation_id,NEW.recorded_at,NEW.brief_id,NEW.brief_version,NEW.brief_sha256)
          AND a.action_code='ACKNOWLEDGE' AND b.review_status='REVIEW_REQUIRED'
          AND b.created_at<=a.recorded_at AND NOT (b.executable OR b.live_activation_allowed OR b.writes_broker)
          AND (to_jsonb(b)-ARRAY['matched_precedence_ordinal','matched_trace_sha256','brief_policy_version',
                'brief_policy_sha256','billing_limitation_mode','verdict','review_status','executable',
                'live_activation_allowed','writes_broker','algorithm_version','input_manifest_sha256',
                'brief_bytes','created_at','evaluation_policy_sha256'])
            IS NOT DISTINCT FROM (to_jsonb(NEW)-ARRAY['actor_id','operation_id','recorded_at'])
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PUBLISHED_BRIEF_ACK_TARGET_INVALID';
    END IF;
    RETURN NEW;
END;
$body$;
ALTER FUNCTION dayu_shadow_execution._guard_published_brief_ack_v1() OWNER TO dayu_published_brief_ack_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._guard_published_brief_ack_v1()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER published_brief_ack_insert_guard_v1 BEFORE INSERT
    ON dayu_shadow_execution.published_brief_acknowledgements_v1 FOR EACH ROW
    EXECUTE FUNCTION dayu_shadow_execution._guard_published_brief_ack_v1();
ALTER TABLE dayu_shadow_execution.published_brief_acknowledgements_v1 ENABLE ALWAYS TRIGGER published_brief_ack_insert_guard_v1;
CREATE TRIGGER published_brief_ack_no_change_v1 BEFORE UPDATE OR DELETE
    ON dayu_shadow_execution.published_brief_acknowledgements_v1 FOR EACH ROW
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER published_brief_ack_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_shadow_execution.published_brief_acknowledgements_v1 FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.published_brief_acknowledgements_v1 ENABLE ALWAYS TRIGGER published_brief_ack_no_change_v1;
ALTER TABLE dayu_shadow_execution.published_brief_acknowledgements_v1 ENABLE ALWAYS TRIGGER published_brief_ack_no_truncate_v1;

CREATE FUNCTION dayu_shadow_execution.record_published_brief_acknowledgement_v1(
    p_tenant uuid,p_operation uuid,p_brief uuid,p_version bigint,p_sha character(64),p_bearer bytea
) RETURNS dayu_shadow_execution.published_brief_acknowledgements_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_briefs%ROWTYPE;
    preliminary record;
    ack dayu_shadow_execution.human_review_actions%ROWTYPE;
    expected dayu_shadow_execution.published_brief_acknowledgements_v1%ROWTYPE;
    retained dayu_shadow_execution.published_brief_acknowledgements_v1%ROWTYPE;
    invalid constant text:='PUBLISHED_BRIEF_ACK_TARGET_INVALID';
BEGIN
    -- The original action reauthorizes after its advisory lock. In READ
    -- COMMITTED that check observes a concurrent revocation.
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='PUBLISHED_BRIEF_ACK_REQUIRES_READ_COMMITTED';
    END IF;
    SELECT * INTO STRICT preliminary FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_id,b.brief_version,b.brief_sha256)=(p_tenant,p_brief,p_version,p_sha)
      AND b.review_status='REVIEW_REQUIRED' AND NOT (b.executable OR b.live_activation_allowed OR b.writes_broker);
    -- Share the original actor/operation lock namespace before inspecting
    -- existing actions. A Q68-only ACK is not a Q60 confirmation.
    IF p_operation IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SHADOW_REVIEW_ACTION_INVALID'; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'dayu.shadow-review-action.v1/'||p_tenant::text||'/'||preliminary.actor_id::text||'/'||p_operation::text,0));
    SELECT a.* INTO retained FROM dayu_shadow_execution.published_brief_acknowledgements_v1 a
    WHERE (a.tenant_id,a.actor_id,a.operation_id)=(p_tenant,preliminary.actor_id,p_operation);
    IF NOT FOUND AND EXISTS (
        SELECT 1 FROM dayu_shadow_execution.human_review_actions a
        WHERE (a.tenant_id,a.actor_id,a.operation_id)=(p_tenant,preliminary.actor_id,p_operation)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='PUBLISHED_BRIEF_ACK_CONFLICT';
    END IF;
    ack:=dayu_shadow_execution.record_human_decision_action_v1(
        p_tenant,p_operation,brief.brief_input_id,brief.brief_input_version,brief.brief_input_sha256::text,p_bearer);
    IF (ack.actor_id,ack.token_id) IS DISTINCT FROM (preliminary.actor_id,preliminary.token_id) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF brief.created_at>ack.recorded_at THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected:=jsonb_populate_record(expected,to_jsonb(brief)||jsonb_build_object(
        'actor_id',ack.actor_id,'operation_id',ack.operation_id,'recorded_at',ack.recorded_at));
    IF retained.operation_id IS NULL THEN
        INSERT INTO dayu_shadow_execution.published_brief_acknowledgements_v1 SELECT (expected).*
        RETURNING * INTO STRICT retained;
    END IF;
    IF retained IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='PUBLISHED_BRIEF_ACK_CONFLICT';
    END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution.record_published_brief_acknowledgement_v1(uuid,uuid,uuid,bigint,character,bytea)
    OWNER TO dayu_published_brief_ack_owner;
REVOKE ALL ON FUNCTION
    dayu_shadow_execution.record_published_brief_acknowledgement_v1(uuid,uuid,uuid,bigint,character,bytea)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_shadow_execution.record_published_brief_acknowledgement_v1(uuid,uuid,uuid,bigint,character,bytea)
    TO dayu_platform_app;
