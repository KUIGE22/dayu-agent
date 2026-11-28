-- 读取同一应用主体已经提交的会话确认。授权在当前事务中验证。
GRANT SELECT ON dayu_shadow_execution.published_brief_acknowledgements_v1 TO dayu_synthetic_brief_session_owner;
CREATE POLICY synthetic_session_published_ack_read_v1 ON dayu_shadow_execution.published_brief_acknowledgements_v1
    FOR SELECT TO dayu_synthetic_brief_session_owner USING (tenant_id::text=current_setting('app.tenant_id',true));

CREATE FUNCTION dayu_shadow_execution.read_synthetic_session_brief_ack_v1(
    p_tenant uuid,p_operation uuid,p_brief uuid,p_version bigint,p_hash character(64),p_bearer bytea
) RETURNS TABLE(
    tenant_id uuid,actor_id uuid,operation_id uuid,recorded_at timestamptz,
    brief_input_id uuid,brief_input_version bigint,brief_input_sha256 character(64),
    brief_id uuid,brief_version bigint,brief_sha256 character(64),
    session_id uuid,approval_id uuid,issuer_id uuid,review_sha256 character(64),claim_sha256 character(64),
    issued_at timestamptz,expires_at timestamptz,revoked_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE authenticated record;
BEGIN
    IF current_setting('transaction_read_only')<>'on' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SYNTHETIC_BRIEF_EVIDENCE_REQUIRES_READ_ONLY';
    END IF;
    SELECT * INTO STRICT authenticated FROM dayu_shadow_execution._authorize_human_action_v1(p_tenant,p_bearer);
    RETURN QUERY
    SELECT a.tenant_id,a.actor_id,a.operation_id,a.recorded_at,a.brief_input_id,a.brief_input_version,a.brief_input_sha256,
        a.brief_id,a.brief_version,a.brief_sha256,
        s.session_id,p.approval_id,p.issuer_id,p.review_sha256,s.claim_sha256,s.issued_at,s.expires_at,r.revoked_at
    FROM dayu_shadow_execution.published_brief_acknowledgements_v1 a
    JOIN dayu_shadow_execution.synthetic_brief_session_acks_v1 bound
      ON (bound.tenant_id,bound.actor_id,bound.operation_id)=(a.tenant_id,a.actor_id,a.operation_id)
    JOIN dayu_shadow_execution.synthetic_brief_sessions_v1 s
      ON (s.tenant_id,s.session_id,s.actor_id,s.operation_id,s.brief_id,s.brief_version,s.brief_sha256)
        =(a.tenant_id,bound.session_id,a.actor_id,a.operation_id,a.brief_id,a.brief_version,a.brief_sha256)
    JOIN dayu_shadow_execution.synthetic_brief_subjects_v1 p
      ON (p.tenant_id,p.approval_id,p.actor_id)=(s.tenant_id,s.approval_id,s.actor_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_session_revocations_v1 r
      ON (r.tenant_id,r.session_id)=(s.tenant_id,s.session_id)
    WHERE (a.tenant_id,a.actor_id,a.operation_id,a.brief_id,a.brief_version,a.brief_sha256)
        =(p_tenant,authenticated.actor_id,p_operation,p_brief,p_version,p_hash)
      AND p.valid_from<=s.issued_at AND s.issued_at<=a.recorded_at AND a.recorded_at<s.expires_at
      AND s.expires_at<=p.valid_until AND (r.revoked_at IS NULL OR a.recorded_at<=r.revoked_at);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND';
    END IF;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution.read_synthetic_session_brief_ack_v1(uuid,uuid,uuid,bigint,character,bytea)
    OWNER TO dayu_synthetic_brief_session_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution.read_synthetic_session_brief_ack_v1(uuid,uuid,uuid,bigint,character,bytea)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_synthetic_brief_session_issuer;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.read_synthetic_session_brief_ack_v1(uuid,uuid,uuid,bigint,character,bytea)
    TO dayu_platform_app;
