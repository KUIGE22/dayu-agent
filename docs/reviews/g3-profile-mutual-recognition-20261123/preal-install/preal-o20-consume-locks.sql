-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-consume-locks.sql
-- source-sha256: 141d499f981fa8c5f81742519a985c0da2b3b22f354075e1eb9a929cd46ca0d2
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- Owner-only lock and read boundary for O20 consumption.
CREATE FUNCTION o20_f_runtime.lock_issued_consumption_source_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent bytea
)
RETURNS TABLE (
    route dayu_platform.agent_research_invocations,
    correlation dayu_platform.agent_run_correlations,
    issued dayu_platform.agent_research_invocation_events
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $locks$
DECLARE
    locator dayu_platform.agent_research_invocations%ROWTYPE;
    locked_route dayu_platform.agent_research_invocations%ROWTYPE;
    locked_arc dayu_platform.agent_run_correlations%ROWTYPE;
    locked_account dayu_platform.model_budget_accounts%ROWTYPE;
    locked_reservation dayu_platform.model_budget_reservations%ROWTYPE;
    original_event dayu_platform.agent_research_invocation_events%ROWTYPE;
BEGIN
    IF current_user <> 'dayu_platform_function_owner' OR pg_my_temp_schema() <> 0 THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_CONSUMPTION_OWNER_REQUIRED';
    END IF;
    IF current_setting('transaction_isolation') <> 'read committed'
        OR current_setting('transaction_read_only') <> 'off'
        OR current_setting('session_replication_role') <> 'origin'
    THEN
        RAISE EXCEPTION USING ERRCODE = '25001', MESSAGE = 'O20_CONSUMPTION_TX_MODE';
    END IF;
    IF nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant OR p_tenant IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_CONSUMPTION_TENANT_REQUIRED';
    END IF;

    PERFORM dayu_platform._assert_staged_o20_no_send_guards_v1();

    -- Read the locator without taking an invocation lock ahead of the original B1 lock bundle.
    SELECT i.* INTO STRICT locator FROM dayu_platform.agent_research_invocations AS i
    WHERE (i.tenant_id, i.job_run_id, i.invocation_id, i.invocation_version, i.intent_sha256)
        = (p_tenant, p_job, p_invocation, p_version, encode(p_intent, 'hex'));
    SELECT c.* INTO STRICT locked_arc
    FROM dayu_platform.reconcile_agent_run_correlation_v2(p_tenant, p_job) AS c
    WHERE (c.tenant_id, c.job_run_id, c.id, c.original_invocation_attempt_id,
           c.original_invocation_attempt_fence, c.original_invocation_attempt_token_sha256)
        = (locator.tenant_id, locator.job_run_id, locator.correlation_id, locator.original_invocation_attempt_id,
           locator.original_invocation_attempt_fence, locator.original_invocation_attempt_token_sha256);
    SELECT a.* INTO STRICT locked_account
    FROM dayu_platform.model_budget_accounts AS a
    WHERE (a.tenant_id, a.budget_account_id, a.budget_account_version, a.period_start, a.period_end,
           a.currency, a.budget_policy_sha256)
        = (locator.tenant_id, locator.budget_account_id, locator.budget_account_version, locator.period_start,
           locator.period_end, locator.currency, locator.budget_policy_sha256)
    FOR SHARE OF a;
    SELECT r.* INTO STRICT locked_reservation
    FROM dayu_platform.model_budget_reservations AS r
    WHERE (r.tenant_id, r.budget_account_id, r.budget_account_version, r.period_start, r.period_end,
           r.currency, r.budget_policy_sha256, r.reservation_id, r.reservation_fingerprint,
           r.budget_subject_id, r.budget_subject_version, r.budget_subject_sha256)
        = (locked_account.tenant_id, locked_account.budget_account_id, locked_account.budget_account_version,
           locked_account.period_start, locked_account.period_end, locked_account.currency,
           locked_account.budget_policy_sha256, locator.reservation_id, locator.reservation_fingerprint,
           locator.budget_subject_id, locator.budget_subject_version, locator.budget_subject_sha256)
    FOR SHARE OF r;
    SELECT i.* INTO STRICT locked_route FROM dayu_platform.agent_research_invocations AS i
    WHERE (i.tenant_id, i.job_run_id, i.correlation_id, i.invocation_id, i.invocation_version, i.intent_sha256)
        = (locator.tenant_id, locator.job_run_id, locator.correlation_id, locator.invocation_id,
           locator.invocation_version, locator.intent_sha256)
    FOR UPDATE OF i;

    IF locked_route IS DISTINCT FROM locator
        OR (locked_route.role = 'PRIMARY' AND locked_route.state = 'SEND_AUTHORITY_ISSUED'
            AND locked_route.row_version = 1 AND locked_arc.send_authority_state = 'ISSUED'
            AND locked_arc.start_dispatch_version = 0 AND locked_route.start_dispatch_version = 0
            AND locked_arc.reserved_host_run_id = locked_route.reserved_host_run_id
            AND ROW(locked_route.send_authority_id, locked_route.send_authority_fence,
                    locked_route.send_authority_issued_at, locked_route.send_authority_expires_at,
                    locked_route.send_authority_request_fingerprint, locked_route.send_authority_fingerprint,
                    locked_route.authority_sink_key_sha256)
                = ROW(locked_arc.send_authority_id, locked_arc.send_authority_fence,
                      locked_arc.send_authority_issued_at, locked_arc.send_authority_expires_at,
                      locked_arc.send_authority_request_fingerprint, locked_arc.send_authority_fingerprint,
                      locked_arc.sink_key_sha256)) IS NOT TRUE
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_ISSUED_SOURCE_MISMATCH';
    END IF;

    SELECT e.* INTO STRICT original_event FROM dayu_platform.agent_research_invocation_events AS e
    WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256, e.event_ordinal)
        = (p_tenant, p_invocation, p_version, locked_route.intent_sha256, 1)
      AND e.event_kind = 'SEND_AUTHORITY_ISSUED'
      AND e.event_sha256 = locked_route.send_authority_fingerprint
      AND e.occurred_at = locked_route.send_authority_issued_at;
    IF original_event.event_sha256::text IS DISTINCT FROM encode(sha256(original_event.event_bytes), 'hex') THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_ISSUED_SOURCE_MISMATCH';
    END IF;
    RETURN QUERY SELECT locked_route, locked_arc, original_event;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_ISSUED_SOURCE_MISMATCH';
END;
$locks$;

ALTER FUNCTION o20_f_runtime.lock_issued_consumption_source_v1(uuid,uuid,uuid,bigint,bytea)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION o20_f_runtime.lock_issued_consumption_source_v1(uuid,uuid,uuid,bigint,bytea)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
         o20_host_relay, o20_job_recovery;
