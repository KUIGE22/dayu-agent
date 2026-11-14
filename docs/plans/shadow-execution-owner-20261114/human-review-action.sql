-- 隔离候选。令牌验证仅确认当前应用主体及授权，真人会话来源仍待接入。
CREATE FUNCTION dayu_shadow_execution._authorize_human_action_v1(p_tenant pg_catalog.uuid,p_raw_bearer pg_catalog.bytea)
 RETURNS TABLE(tenant_id pg_catalog.uuid,actor_id pg_catalog.uuid,token_id pg_catalog.uuid,checked_at pg_catalog.timestamptz,
               user_role_id pg_catalog.uuid,role_id pg_catalog.uuid,role_permission_id pg_catalog.uuid,
               permission_id pg_catalog.uuid,token_expires_at pg_catalog.timestamptz)
 LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE h pg_catalog.bpchar(64);
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 h:=dayu_shadow_execution._bearer_hash_v1(p_raw_bearer);
 WITH stamp AS MATERIALIZED (SELECT pg_catalog.clock_timestamp() now_at)
 SELECT t.tenant_id,t.user_id,t.id,stamp.now_at,ur.id,r.id,rp.id,perm.id,t.expires_at
 INTO tenant_id,actor_id,token_id,checked_at,user_role_id,role_id,role_permission_id,permission_id,token_expires_at
 FROM dayu_platform.api_tokens t

 CROSS JOIN stamp
 JOIN dayu_platform.users u ON u.tenant_id=t.tenant_id AND u.id=t.user_id
 JOIN dayu_platform.organizations o ON o.id=t.tenant_id
 JOIN dayu_platform.user_roles ur ON ur.tenant_id=t.tenant_id AND ur.user_id=u.id
 JOIN dayu_platform.roles r ON r.tenant_id=t.tenant_id AND r.id=ur.role_id
 JOIN dayu_platform.role_permissions rp ON rp.tenant_id=t.tenant_id AND rp.role_id=r.id
 JOIN dayu_platform.permissions perm ON perm.tenant_id=t.tenant_id AND perm.id=rp.permission_id
 WHERE t.tenant_id=p_tenant AND t.token_hash=h

 AND t.status='active' AND u.status='active' AND o.status='active'
 AND t.expires_at IS NOT NULL AND t.expires_at>stamp.now_at
 AND perm.permission_key='human_decision:record'
 ORDER BY ur.id,rp.id,perm.id LIMIT 1;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';END IF;
 RETURN NEXT;
END;
$fn$;

CREATE TABLE dayu_shadow_execution.human_review_actions (
    tenant_id pg_catalog.uuid NOT NULL,
    operation_id pg_catalog.uuid NOT NULL,
    actor_id pg_catalog.uuid NOT NULL,
    token_id pg_catalog.uuid NOT NULL,
    user_role_id pg_catalog.uuid NOT NULL,
    role_id pg_catalog.uuid NOT NULL,
    role_permission_id pg_catalog.uuid NOT NULL,
    permission_id pg_catalog.uuid NOT NULL,
    permission_key pg_catalog.text NOT NULL CHECK (permission_key = 'human_decision:record'),
    recorded_at pg_catalog.timestamptz NOT NULL CHECK (pg_catalog.isfinite(recorded_at)),
    action_code pg_catalog.text NOT NULL CHECK (action_code = 'ACKNOWLEDGE'),
    experiment_id pg_catalog.uuid NOT NULL,
    experiment_version pg_catalog.int8 NOT NULL,
    experiment_config_sha256 pg_catalog.bpchar(64) NOT NULL,
    outcome_snapshot_id pg_catalog.uuid NOT NULL,
    outcome_snapshot_version pg_catalog.int8 NOT NULL,
    outcome_snapshot_sha256 pg_catalog.bpchar(64) NOT NULL,
    horizon_id pg_catalog.varchar(48) NOT NULL,
    cost_cutoff_at pg_catalog.timestamptz NOT NULL,
    cost_set_id pg_catalog.uuid NOT NULL,
    cost_set_version pg_catalog.int8 NOT NULL,
    cost_set_sha256 pg_catalog.bpchar(64) NOT NULL,
    evaluation_version pg_catalog.int8 NOT NULL,
    brief_input_id pg_catalog.uuid NOT NULL,
    brief_input_version pg_catalog.int8 NOT NULL,
    brief_input_sha256 pg_catalog.bpchar(64) NOT NULL,
    PRIMARY KEY (tenant_id, actor_id, operation_id),
    FOREIGN KEY (tenant_id, actor_id) REFERENCES dayu_platform.users (tenant_id, id) MATCH FULL ON DELETE RESTRICT,
    FOREIGN KEY (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256,
        outcome_snapshot_id, outcome_snapshot_version, outcome_snapshot_sha256,
        horizon_id, cost_cutoff_at, cost_set_id, cost_set_version, cost_set_sha256, evaluation_version,
        brief_input_id, brief_input_version, brief_input_sha256
    ) REFERENCES dayu_platform.human_decision_brief_inputs (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256,
        outcome_snapshot_id, outcome_snapshot_version, outcome_snapshot_sha256,
        horizon_id, cost_cutoff_at, cost_set_id, cost_set_version, cost_set_sha256, evaluation_version,
        brief_input_id, brief_input_version, brief_input_sha256
    ) MATCH FULL ON DELETE RESTRICT
);

ALTER TABLE dayu_shadow_execution.human_review_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.human_review_actions FORCE ROW LEVEL SECURITY;
CREATE POLICY human_review_actions_read ON dayu_shadow_execution.human_review_actions
    FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid);
CREATE POLICY human_review_actions_append ON dayu_shadow_execution.human_review_actions
    FOR INSERT TO dayu_platform_function_owner
    WITH CHECK (tenant_id = NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid);
REVOKE ALL ON TABLE dayu_shadow_execution.human_review_actions
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
GRANT SELECT, INSERT ON TABLE dayu_shadow_execution.human_review_actions TO dayu_platform_function_owner;
GRANT SELECT (tenant_id, experiment_id, experiment_version, experiment_config_sha256,
    outcome_snapshot_id, outcome_snapshot_version, outcome_snapshot_sha256, horizon_id, cost_cutoff_at,
    cost_set_id, cost_set_version, cost_set_sha256, evaluation_version, brief_input_id, brief_input_version,
    brief_input_sha256, state, sealed_at)
    ON dayu_platform.human_decision_brief_inputs TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution.record_human_decision_action_v1(
    p_tenant pg_catalog.uuid, p_operation pg_catalog.uuid, p_brief_input pg_catalog.uuid,
    p_version pg_catalog.int8, p_sha pg_catalog.text, p_raw_bearer pg_catalog.bytea
) RETURNS dayu_shadow_execution.human_review_actions
LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp SET row_security = on SET TimeZone = 'UTC'
AS $action$
DECLARE
    preliminary pg_catalog.record;
    authorized pg_catalog.record;
    retained dayu_shadow_execution.human_review_actions;
BEGIN
    PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
    IF p_operation IS NULL OR p_brief_input IS NULL OR p_version IS NULL OR p_version < 1
        OR p_sha IS NULL OR p_sha COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'SHADOW_REVIEW_ACTION_INVALID';
    END IF;
    SELECT * INTO STRICT preliminary FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant, p_raw_bearer);
    -- 只锁已认证主体的动作键，锁后重核当前授权及同一主体。
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'dayu.shadow-review-action.v1/' || p_tenant::pg_catalog.text || '/' || preliminary.actor_id::pg_catalog.text ||
        '/' || p_operation::pg_catalog.text, 0));
    SELECT * INTO STRICT authorized FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant, p_raw_bearer);
    IF authorized.actor_id IS DISTINCT FROM preliminary.actor_id OR authorized.token_id IS DISTINCT FROM preliminary.token_id THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'SHADOW_AUTHORIZATION_DENIED';
    END IF;

    SELECT r.* INTO retained FROM dayu_shadow_execution.human_review_actions AS r
    WHERE r.tenant_id = p_tenant AND r.actor_id = authorized.actor_id AND r.operation_id = p_operation;
    IF FOUND THEN
        IF ROW(retained.brief_input_id, retained.brief_input_version, retained.brief_input_sha256::pg_catalog.text)
            IS DISTINCT FROM ROW(p_brief_input, p_version, p_sha) THEN
            RAISE EXCEPTION USING ERRCODE = '23505', MESSAGE = 'SHADOW_REVIEW_ACTION_CONFLICT';
        END IF;
        RETURN retained;
    END IF;

    INSERT INTO dayu_shadow_execution.human_review_actions (
        tenant_id, operation_id, actor_id, token_id, user_role_id, role_id, role_permission_id, permission_id,
        permission_key, recorded_at, action_code, experiment_id, experiment_version, experiment_config_sha256,
        outcome_snapshot_id, outcome_snapshot_version, outcome_snapshot_sha256, horizon_id, cost_cutoff_at,
        cost_set_id, cost_set_version, cost_set_sha256, evaluation_version, brief_input_id, brief_input_version,
        brief_input_sha256
    )
    SELECT q.tenant_id, p_operation, authorized.actor_id, authorized.token_id, authorized.user_role_id,
           authorized.role_id, authorized.role_permission_id, authorized.permission_id, 'human_decision:record',
           authorized.checked_at, 'ACKNOWLEDGE', q.experiment_id, q.experiment_version, q.experiment_config_sha256,
           q.outcome_snapshot_id, q.outcome_snapshot_version, q.outcome_snapshot_sha256, q.horizon_id,
           q.cost_cutoff_at, q.cost_set_id, q.cost_set_version, q.cost_set_sha256, q.evaluation_version,
           q.brief_input_id, q.brief_input_version, q.brief_input_sha256
    FROM dayu_platform.human_decision_brief_inputs AS q
    WHERE q.tenant_id = p_tenant AND q.brief_input_id = p_brief_input AND q.brief_input_version = p_version
        AND q.brief_input_sha256 = CAST(p_sha AS pg_catalog.bpchar(64)) AND q.state = 'SEALED'
        AND q.sealed_at <= authorized.checked_at
    RETURNING * INTO retained;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'SHADOW_REVIEW_TARGET_INVALID';
    END IF;
    RETURN retained;
END;
$action$;

ALTER FUNCTION dayu_shadow_execution._authorize_human_action_v1(pg_catalog.uuid,pg_catalog.bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution.record_human_decision_action_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._authorize_human_action_v1(pg_catalog.uuid,pg_catalog.bytea),
    dayu_shadow_execution.record_human_decision_action_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.record_human_decision_action_v1(pg_catalog.uuid,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.bytea)
    TO dayu_platform_app;
