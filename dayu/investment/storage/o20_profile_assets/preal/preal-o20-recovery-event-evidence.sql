-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-recovery-event-evidence.sql
-- source-sha256: 0135f00876cdbee7c11474c27605faa038543885ea667b77a1e3a476c841116c
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- O20 recovery evidence. Install transactionally after P-REAL registration.
CREATE FUNCTION o20_f_runtime.snapshot_recovery_events_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent bytea, p_max_event_bytes bigint
)
RETURNS TABLE (
    event_ordinal bigint, event_kind text, event_bytes bytea, event_sha256 text, occurred_at timestamptz
)
LANGUAGE plpgsql STABLE SECURITY DEFINER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $reader$
DECLARE
    event_row record;
    seen_issued boolean := false;
BEGIN
    -- Keep the original authorization and physical snapshot checks on this same transaction.
    PERFORM 1 FROM o20_f_runtime.snapshot_recovery_registration_v1(p_tenant, p_job, p_invocation, p_version, p_intent);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'PREAL_SCOPE_DENIED';
    END IF;
    IF p_max_event_bytes IS NULL OR p_max_event_bytes < 1 THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'O20_RECOVERY_EVENT_BUDGET_INVALID';
    END IF;
    FOR event_row IN
        SELECT e.event_ordinal, e.event_kind, e.event_bytes, e.event_sha256, e.occurred_at
        FROM dayu_platform.agent_research_invocation_events AS e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256)
            = (p_tenant, p_invocation, p_version, encode(p_intent, 'hex'))
            AND e.event_ordinal IN (1, 2)
        ORDER BY e.event_ordinal
    LOOP
        IF octet_length(event_row.event_bytes) NOT BETWEEN 1 AND p_max_event_bytes THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'O20_RECOVERY_EVENT_BUDGET_EXCEEDED';
        END IF;
        IF event_row.event_sha256::text IS DISTINCT FROM encode(sha256(event_row.event_bytes), 'hex')
            OR NOT isfinite(event_row.occurred_at)
            OR (event_row.event_ordinal = 1 AND event_row.event_kind <> 'SEND_AUTHORITY_ISSUED')
            OR (event_row.event_ordinal = 2 AND (NOT seen_issued OR event_row.event_kind <> 'DISPATCHED'))
        THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_RECOVERY_EVENT_INTEGRITY';
        END IF;
        seen_issued := true;
        RETURN QUERY SELECT event_row.event_ordinal::bigint, event_row.event_kind::text, event_row.event_bytes,
            event_row.event_sha256::text, event_row.occurred_at;
    END LOOP;
END;
$reader$;

ALTER FUNCTION o20_f_runtime.snapshot_recovery_events_v1(uuid,uuid,uuid,bigint,bytea,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION o20_f_runtime.snapshot_recovery_events_v1(uuid,uuid,uuid,bigint,bytea,bigint)
    FROM PUBLIC, o20_host_relay, o20_job_recovery;
GRANT EXECUTE ON FUNCTION o20_f_runtime.snapshot_recovery_events_v1(uuid,uuid,uuid,bigint,bytea,bigint)
    TO o20_job_recovery;
