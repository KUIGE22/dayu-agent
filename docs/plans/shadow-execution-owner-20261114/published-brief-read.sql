-- 隔离应用按封存 Q68 精确读取发布后的 Q60。保留原引导 ACL 及审计路径。
CREATE ROLE dayu_published_brief_read_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform,dayu_shadow_execution TO dayu_published_brief_read_owner;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution._authorize_human_action_v1(uuid,bytea)
    TO dayu_published_brief_read_owner;
GRANT SELECT (tenant_id,brief_input_id,brief_input_version,brief_input_sha256,state,row_version,sealed_at)
    ON dayu_platform.human_decision_brief_inputs TO dayu_published_brief_read_owner;
GRANT SELECT (tenant_id,brief_input_id,brief_input_version,brief_input_sha256,brief_id,brief_version,
    brief_sha256,brief_bytes,created_at,review_status,executable,live_activation_allowed,writes_broker)
    ON dayu_platform.human_decision_briefs TO dayu_published_brief_read_owner;
CREATE POLICY published_brief_read_input_v1 ON dayu_platform.human_decision_brief_inputs
    FOR SELECT TO dayu_published_brief_read_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY published_brief_read_target_v1 ON dayu_platform.human_decision_briefs
    FOR SELECT TO dayu_published_brief_read_owner USING (tenant_id::text=current_setting('app.tenant_id',true));

CREATE FUNCTION dayu_shadow_execution.read_published_brief_v1(
    p_tenant uuid,p_input uuid,p_input_version bigint,p_input_sha text,p_bearer bytea
) RETURNS TABLE (
    brief_input_id uuid,brief_input_version bigint,brief_input_sha256 character(64),
    brief_id uuid,brief_version bigint,brief_sha256 character(64),brief_bytes bytea
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    preliminary record;
    authorized record;
    published_at timestamptz;
BEGIN
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='PUBLISHED_BRIEF_READ_REQUIRES_READ_COMMITTED';
    END IF;
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT * INTO STRICT preliminary FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
    IF p_input IS NULL OR p_input_version IS NULL OR p_input_version<1
       OR p_input_sha IS NULL OR p_input_sha COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PUBLISHED_BRIEF_READ_TARGET_INVALID';
    END IF;
    BEGIN
        SELECT b.brief_input_id,b.brief_input_version,b.brief_input_sha256,
               b.brief_id,b.brief_version,b.brief_sha256,b.brief_bytes,b.created_at
        INTO STRICT brief_input_id,brief_input_version,brief_input_sha256,brief_id,brief_version,brief_sha256,brief_bytes,published_at
        FROM dayu_platform.human_decision_brief_inputs i
        JOIN dayu_platform.human_decision_briefs b
          ON (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
            =(i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
            =(p_tenant,p_input,p_input_version,p_input_sha::character(64))
          AND i.state='SEALED' AND i.row_version=1 AND isfinite(i.sealed_at) AND isfinite(b.created_at)
          AND i.sealed_at<=b.created_at AND b.review_status='REVIEW_REQUIRED'
          AND NOT (b.executable OR b.live_activation_allowed OR b.writes_broker);
    EXCEPTION WHEN no_data_found OR too_many_rows THEN
        published_at:=NULL;
    END;
    SELECT * INTO STRICT authorized FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
    IF (authorized.actor_id,authorized.token_id) IS DISTINCT FROM (preliminary.actor_id,preliminary.token_id) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (published_at<=authorized.checked_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PUBLISHED_BRIEF_READ_TARGET_INVALID';
    END IF;
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution.read_published_brief_v1(uuid,uuid,bigint,text,bytea)
    OWNER TO dayu_published_brief_read_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution.read_published_brief_v1(uuid,uuid,bigint,text,bytea)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_published_brief_ack_owner;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.read_published_brief_v1(uuid,uuid,bigint,text,bytea)
    TO dayu_platform_app;
