-- 原 Job payload 的 request_id 承诺完整成员。原签发、bearer 和领取守卫保留。
CREATE TABLE dayu_shadow_execution.request_members_v1 (
    tenant_id uuid NOT NULL,
    request_id uuid NOT NULL,
    request_record_sha256 character(64) NOT NULL,
    nonce uuid NOT NULL,
    proposal_line_ordinal integer NOT NULL CHECK (proposal_line_ordinal>=0),
    proposal_line_sha256 character(64) NOT NULL,
    risk_verdict_id uuid NOT NULL,
    verdict_sha256 character(64) NOT NULL,
    side text NOT NULL CHECK (side IN ('BUY','SELL')),
    PRIMARY KEY (tenant_id,request_id),
    UNIQUE (tenant_id,nonce),
    FOREIGN KEY (tenant_id,request_id) REFERENCES dayu_shadow_execution.shadow_execution_requests (tenant_id,request_id),
    FOREIGN KEY (tenant_id,risk_verdict_id) REFERENCES dayu_platform.risk_verdicts (tenant_id,risk_verdict_id)
);
ALTER TABLE dayu_shadow_execution.request_members_v1 OWNER TO dayu_platform_function_owner;
ALTER TABLE dayu_shadow_execution.request_members_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.request_members_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY request_member_tenant_v1 ON dayu_shadow_execution.request_members_v1
    TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON TABLE dayu_shadow_execution.request_members_v1 FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER request_member_immutable_v1 BEFORE UPDATE OR DELETE ON dayu_shadow_execution.request_members_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER request_member_no_truncate_v1 BEFORE TRUNCATE ON dayu_shadow_execution.request_members_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.request_members_v1 ENABLE ALWAYS TRIGGER request_member_immutable_v1;
ALTER TABLE dayu_shadow_execution.request_members_v1 ENABLE ALWAYS TRIGGER request_member_no_truncate_v1;

CREATE FUNCTION dayu_shadow_execution._member_request_id_v1(
    p_tenant uuid,p_nonce uuid,p_proposal uuid,p_version bigint,p_sha character,
    p_ordinal integer,p_line_sha character,p_risk uuid,p_risk_sha character,p_side text
) RETURNS uuid
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp AS $body$
BEGIN
    IF (p_tenant IS NOT NULL AND p_nonce<>'00000000-0000-0000-0000-000000000000'::uuid
        AND p_proposal IS NOT NULL AND p_version>0 AND p_ordinal>=0
        AND p_sha::text COLLATE "C"~'^[0-9a-f]{64}$' AND p_line_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_risk IS NOT NULL AND p_risk_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_side IN ('BUY','SELL')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SHADOW_EXECUTION_INPUT_INVALID';
    END IF;
    RETURN left(encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(
        json_build_array('DAYU_SHADOW_MEMBER_REQUEST_V1',p_tenant,p_nonce,p_proposal,p_version,p_sha::text,
            p_ordinal,p_line_sha::text,p_risk,p_risk_sha::text,p_side),1)), 'hex'),32)::uuid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._read_request_member_v1(q dayu_shadow_execution.shadow_execution_requests)
RETURNS dayu_shadow_execution.request_members_v1
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    bound dayu_shadow_execution.request_members_v1%ROWTYPE;
BEGIN
    SELECT x.* INTO STRICT bound FROM dayu_shadow_execution.request_members_v1 x
    WHERE (x.tenant_id,x.request_id)=(q.tenant_id,q.request_id);
    IF bound.request_record_sha256 IS DISTINCT FROM q.request_record_sha256
       OR q.request_id IS DISTINCT FROM dayu_shadow_execution._member_request_id_v1(
           q.tenant_id,bound.nonce,q.proposal_id,q.proposal_version,q.proposal_sha256,bound.proposal_line_ordinal,
           bound.proposal_line_sha256,bound.risk_verdict_id,bound.verdict_sha256,bound.side) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_MEMBER_REQUEST_INVALID';
    END IF;
    RETURN bound;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_MEMBER_REQUEST_INVALID';
END;
$body$;

-- 同一事务末尾确认混合请求已有不可变成员，封住直接使用旧签发入口的缺口。
CREATE FUNCTION dayu_shadow_execution._guard_mixed_request_member_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
BEGIN
    IF EXISTS (
        SELECT 1 FROM dayu_platform.trade_proposals p
        WHERE (p.tenant_id,p.proposal_id,p.proposal_version)=(NEW.tenant_id,NEW.proposal_id,NEW.proposal_version)
          AND p.expected_line_count>1
    ) THEN
        PERFORM dayu_shadow_execution._read_request_member_v1(NEW);
    END IF;
    RETURN NULL;
END;
$body$;
ALTER FUNCTION dayu_shadow_execution._guard_mixed_request_member_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._guard_mixed_request_member_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE CONSTRAINT TRIGGER mixed_request_member_required_v1
AFTER INSERT ON dayu_shadow_execution.shadow_execution_requests
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._guard_mixed_request_member_v1();
ALTER TABLE dayu_shadow_execution.shadow_execution_requests ENABLE ALWAYS TRIGGER mixed_request_member_required_v1;

CREATE FUNCTION dayu_shadow_execution.lookup_member_request_v1(
    p_tenant uuid,p_request uuid,p_proposal uuid,p_version bigint,p_sha character,p_raw_bearer bytea,
    p_nonce uuid,p_ordinal integer,p_line_sha character,p_risk uuid,p_risk_sha character,p_side text
) RETURNS SETOF dayu_shadow_execution.shadow_execution_requests
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    member dayu_shadow_execution.request_members_v1%ROWTYPE;
BEGIN
    SELECT r.* INTO q FROM dayu_shadow_execution.lookup_request_v1(
        p_tenant,p_request,p_proposal,p_version,p_sha,p_raw_bearer) r;
    IF p_request IS DISTINCT FROM dayu_shadow_execution._member_request_id_v1(
        p_tenant,p_nonce,p_proposal,p_version,p_sha,p_ordinal,p_line_sha,p_risk,p_risk_sha,p_side) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';
    END IF;
    IF EXISTS (SELECT 1 FROM dayu_shadow_execution.request_members_v1 x
               WHERE (x.tenant_id,x.nonce)=(p_tenant,p_nonce) AND x.request_id<>p_request) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';
    END IF;
    IF q.request_id IS NULL THEN
        RETURN;
    END IF;
    member:=dayu_shadow_execution._read_request_member_v1(q);
    IF (member.nonce,member.proposal_line_ordinal,member.proposal_line_sha256,member.risk_verdict_id,member.verdict_sha256,member.side)
        IS DISTINCT FROM (p_nonce,p_ordinal,p_line_sha,p_risk,p_risk_sha,p_side) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';
    END IF;
    RETURN NEXT q;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution.issue_member_request_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_proposal uuid,p_version bigint,p_sha character,p_raw_bearer bytea,
    p_nonce uuid,p_ordinal integer,p_line_sha character,p_risk uuid,p_risk_sha character,p_side text
) RETURNS dayu_shadow_execution.shadow_execution_requests
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    prior dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    bound dayu_shadow_execution.request_members_v1%ROWTYPE;
BEGIN
    SELECT r.* INTO prior FROM dayu_shadow_execution.lookup_member_request_v1(
        p_tenant,p_request,p_proposal,p_version,p_sha,p_raw_bearer,p_nonce,p_ordinal,p_line_sha,p_risk,p_risk_sha,p_side) r;
    IF NOT FOUND THEN
        PERFORM m.risk FROM dayu_platform._read_staged_o27_execution_member_v1(
            p_tenant,p_proposal,p_version,p_sha,p_ordinal,p_line_sha,p_risk,p_risk_sha,p_side) m;
    END IF;
    q:=dayu_shadow_execution.issue_request_v1(p_tenant,p_request,p_job,p_proposal,p_version,p_sha,p_raw_bearer);
    IF prior.request_id IS NULL THEN
        INSERT INTO dayu_shadow_execution.request_members_v1 VALUES
            (p_tenant,p_request,q.request_record_sha256,p_nonce,p_ordinal,p_line_sha,p_risk,p_risk_sha,p_side)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';
        END IF;
    END IF;
    bound:=dayu_shadow_execution._read_request_member_v1(q);
    IF (bound.nonce,bound.proposal_line_ordinal,bound.proposal_line_sha256,bound.risk_verdict_id,bound.verdict_sha256,bound.side)
        IS DISTINCT FROM (p_nonce,p_ordinal,p_line_sha,p_risk,p_risk_sha,p_side) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';
    END IF;
    RETURN q;
END;
$body$;

-- 新的成员 producer 在原六键校验后调用这一入口，随后沿相同槽和方向继续。
CREATE FUNCTION dayu_shadow_execution._admit_member_execution_claim_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS TABLE (proposal dayu_platform.trade_proposals,line dayu_platform.trade_proposal_lines,
    risk dayu_platform.risk_verdicts,slot dayu_platform.quant_decision_slots,side text)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    member dayu_shadow_execution.request_members_v1%ROWTYPE;
BEGIN
    q:=dayu_shadow_execution._admit_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    member:=dayu_shadow_execution._read_request_member_v1(q);
    RETURN QUERY SELECT m.*,member.side FROM dayu_platform._read_staged_o27_execution_member_v1(
        p_tenant,q.proposal_id,q.proposal_version,q.proposal_sha256,member.proposal_line_ordinal,
        member.proposal_line_sha256,member.risk_verdict_id,member.verdict_sha256,member.side) m;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._member_request_id_v1(uuid,uuid,uuid,bigint,character,integer,character,uuid,character,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_request_member_v1(dayu_shadow_execution.shadow_execution_requests)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution.lookup_member_request_v1(uuid,uuid,uuid,bigint,character,bytea,uuid,integer,character,uuid,character,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution.issue_member_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea,uuid,integer,character,uuid,character,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._admit_member_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._member_request_id_v1(uuid,uuid,uuid,bigint,character,integer,character,uuid,character,text),
    dayu_shadow_execution._read_request_member_v1(dayu_shadow_execution.shadow_execution_requests),
    dayu_shadow_execution.lookup_member_request_v1(uuid,uuid,uuid,bigint,character,bytea,uuid,integer,character,uuid,character,text),
    dayu_shadow_execution.issue_member_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea,uuid,integer,character,uuid,character,text),
    dayu_shadow_execution._admit_member_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution.lookup_member_request_v1(uuid,uuid,uuid,bigint,character,bytea,uuid,integer,character,uuid,character,text),
    dayu_shadow_execution.issue_member_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea,uuid,integer,character,uuid,character,text)
TO dayu_platform_app;
