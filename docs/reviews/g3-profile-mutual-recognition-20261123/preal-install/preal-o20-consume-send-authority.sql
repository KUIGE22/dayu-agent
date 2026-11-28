-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-consume-send-authority.sql
-- source-sha256: eee3ce0fd17a9e64233212c8a5ed9150373bf9d78b4687d8c6bb026f7ae6466d
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- Owner-only four-write primitive. Install after the lock, binding and C9 assets.
CREATE FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    p_job uuid, p_attempt uuid, p_fence bigint, p_token_sha256 text,
    p_binding dayu_platform.staged_o20_consumed_send_intent_bindings_v1,
    p_max_event_bytes bigint
)
RETURNS dayu_platform.agent_research_invocation_events
LANGUAGE plpgsql VOLATILE SECURITY INVOKER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $consume$
DECLARE
    source record;
    inv dayu_platform.agent_research_invocations%ROWTYPE;
    arc dayu_platform.agent_run_correlations%ROWTYPE;
    issued dayu_platform.agent_research_invocation_events%ROWTYPE;
    dispatch dayu_platform.agent_research_invocation_events%ROWTYPE;
    job dayu_platform.job_runs%ROWTYPE;
    attempt dayu_platform.job_attempts%ROWTYPE;
    lease dayu_platform.job_leases%ROWTYPE;
    retained dayu_platform.staged_o20_consumed_send_intent_bindings_v1%ROWTYPE;
    v_observed_at timestamptz;
    expected_inv dayu_platform.agent_research_invocations%ROWTYPE;
    expected_arc dayu_platform.agent_run_correlations%ROWTYPE;
    expected_dispatch dayu_platform.agent_research_invocation_events%ROWTYPE;
    raw_event bytea;
    event_hash text;
BEGIN
    IF current_user <> 'dayu_platform_function_owner' THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_CONSUMPTION_OWNER_REQUIRED';
    END IF;
    IF p_max_event_bytes IS NULL OR p_max_event_bytes < 1
        OR p_token_sha256 IS NULL OR p_token_sha256 COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$'
        OR p_binding.event_ordinal IS DISTINCT FROM 2::bigint OR p_binding.event_sha256 IS NOT NULL
    THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'O20_CONSUMPTION_INPUT_INVALID';
    END IF;

    SELECT s.* INTO STRICT source FROM o20_f_runtime.lock_issued_consumption_source_v1(
        p_binding.tenant_id, p_job, p_binding.invocation_id, p_binding.invocation_version,
        decode(p_binding.intent_sha256::text, 'hex')
    ) AS s;
    inv := source.route;
    arc := source.correlation;
    issued := source.issued;
    IF (p_attempt, p_fence, p_token_sha256) IS DISTINCT FROM
        (inv.original_invocation_attempt_id, inv.original_invocation_attempt_fence,
         inv.original_invocation_attempt_token_sha256::text)
        OR arc.state <> 'reserved'
        OR arc.invocation_authority_slot_active IS NOT TRUE
        OR arc.invocation_authority_slot_fingerprint IS NULL
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_ORIGINAL_LEASE_MISMATCH';
    END IF;

    SELECT j.* INTO STRICT job FROM dayu_platform.job_runs AS j
    WHERE (j.tenant_id, j.id) = (inv.tenant_id, inv.job_run_id);
    SELECT a.* INTO STRICT attempt FROM dayu_platform.job_attempts AS a
    WHERE (a.tenant_id, a.job_run_id, a.id, a.fence, a.lease_token_sha256::text)
        = (inv.tenant_id, inv.job_run_id, p_attempt, p_fence, p_token_sha256);
    SELECT l.* INTO STRICT lease FROM dayu_platform.job_leases AS l
    WHERE (l.tenant_id, l.job_run_id, l.attempt_id, l.fence, l.token_sha256::text)
        = (inv.tenant_id, inv.job_run_id, p_attempt, p_fence, p_token_sha256);

    IF (job.state = 'leased' AND job.cancel_requested_at IS NULL
         AND attempt.attempt_number = job.current_attempt_number AND attempt.state = 'leased'
         AND lease.released_at IS NULL AND lease.release_reason IS NULL) IS NOT TRUE
      OR NOT EXISTS (
        SELECT FROM dayu_platform.model_budget_accounts AS a
        JOIN dayu_platform.model_budget_reservations AS r
          USING (tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency, budget_policy_sha256)
        JOIN dayu_platform.model_budget_effects AS h
          USING (tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
                 budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
                 budget_subject_version, budget_subject_sha256)
        WHERE (a.tenant_id, a.budget_account_id, a.budget_account_version, a.period_start, a.period_end,
               a.currency, a.budget_policy_sha256, r.reservation_id, r.reservation_fingerprint, r.budget_subject_id,
               r.budget_subject_version, r.budget_subject_sha256)
          = (inv.tenant_id, inv.budget_account_id, inv.budget_account_version, inv.period_start, inv.period_end,
             inv.currency, inv.budget_policy_sha256, inv.reservation_id, inv.reservation_fingerprint,
             inv.budget_subject_id, inv.budget_subject_version, inv.budget_subject_sha256)
          AND a.state = 'ACTIVE' AND a.open_hold_minor >= r.max_hold_minor
          AND r.state = 'HOLD_COMMITTED' AND r.row_version = 0 AND r.max_hold_minor > 0
          AND r.charged_minor = 0 AND r.released_minor = 0 AND r.settled_at IS NULL
          AND h.effect_ordinal = 0 AND h.effect_kind = 'HOLD_COMMITTED' AND h.amount_minor = r.max_hold_minor
          AND ROW(h.resolution_experiment_id, h.resolution_experiment_version,
                  h.resolution_experiment_config_sha256, h.resolution_invocation_id,
                  h.resolution_invocation_version, h.resolution_intent_sha256,
                  h.cost_resolution_id, h.cost_resolution_version, h.cost_resolution_sha256) IS NULL
      )
      OR NOT EXISTS (
        SELECT FROM dayu_platform.agent_research_invocation_events AS e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256, e.event_ordinal)
            = (inv.tenant_id, inv.invocation_id, inv.invocation_version, inv.intent_sha256, 0)
          AND e.event_kind = 'BOUND' AND isfinite(e.occurred_at)
          AND octet_length(e.event_bytes) > 0
          AND e.event_sha256::text = encode(sha256(e.event_bytes), 'hex')
      )
      OR EXISTS (
        SELECT FROM dayu_platform.agent_research_invocation_events AS e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version)
            = (inv.tenant_id, inv.invocation_id, inv.invocation_version)
          AND (e.intent_sha256 <> inv.intent_sha256 OR e.event_ordinal NOT IN (0, 1))
      )
      OR EXISTS (
        SELECT FROM dayu_platform.agent_run_outcome_commits AS o
        WHERE o.tenant_id = inv.tenant_id
          AND (o.sink_key_sha256 = inv.sink_key_sha256 OR (o.job_run_id, o.correlation_id) = (inv.job_run_id, inv.correlation_id))
      )
      OR EXISTS (
        SELECT FROM dayu_platform.agent_research_invocation_results AS r
        WHERE (r.tenant_id, r.invocation_id, r.invocation_version)
            = (inv.tenant_id, inv.invocation_id, inv.invocation_version)
      )
      OR EXISTS (
        SELECT FROM dayu_platform.model_provider_request_receipts AS r
        WHERE (r.tenant_id, r.invocation_id, r.invocation_version)
            = (inv.tenant_id, inv.invocation_id, inv.invocation_version)
      )
      OR EXISTS (
        SELECT FROM dayu_platform.provider_bill_matches AS b
        WHERE (b.tenant_id, b.invocation_id, b.invocation_version)
            = (inv.tenant_id, inv.invocation_id, inv.invocation_version)
      )
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_PREREQUISITE_MISMATCH';
    END IF;

    v_observed_at := clock_timestamp();
    IF (isfinite(v_observed_at) AND isfinite(attempt.lease_expires_at) AND isfinite(job.deadline_at)
        AND isfinite(inv.send_authority_expires_at) AND v_observed_at >= inv.send_authority_issued_at
        AND v_observed_at >= arc.updated_at AND v_observed_at < attempt.lease_expires_at
        AND v_observed_at < job.deadline_at AND v_observed_at < inv.send_authority_expires_at) IS NOT TRUE
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_LEASE_CLOSED';
    END IF;

    expected_arc := arc;
    expected_arc.send_authority_state := 'CONSUMED';
    expected_arc.version := arc.version + 1;
    expected_arc.updated_at := v_observed_at;
    expected_inv := inv;
    expected_inv.state := 'SEND_AUTHORITY_CONSUMED';
    expected_inv.row_version := 2;

    UPDATE dayu_platform.agent_run_correlations AS c
    SET send_authority_state = 'CONSUMED', version = c.version + 1, updated_at = v_observed_at
    WHERE (c.tenant_id, c.job_run_id, c.id) = (arc.tenant_id, arc.job_run_id, arc.id)
      AND c IS NOT DISTINCT FROM arc
    RETURNING c.* INTO STRICT arc;

    UPDATE dayu_platform.agent_research_invocations AS i
    SET state = 'SEND_AUTHORITY_CONSUMED', row_version = 2
    WHERE (i.tenant_id, i.invocation_id, i.invocation_version, i.intent_sha256)
        = (inv.tenant_id, inv.invocation_id, inv.invocation_version, inv.intent_sha256)
      AND i IS NOT DISTINCT FROM inv
    RETURNING i.* INTO STRICT inv;

    IF arc IS DISTINCT FROM expected_arc OR inv IS DISTINCT FROM expected_inv THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_WRITEBACK_MISMATCH';
    END IF;

    raw_event := dayu_platform._encode_staged_q30_dispatch_v1(
        inv, v_observed_at, issued, job, attempt, lease, arc, p_max_event_bytes
    );
    event_hash := encode(sha256(raw_event), 'hex');
    INSERT INTO dayu_platform.agent_research_invocation_events AS e
        (tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_kind,
         event_bytes, event_sha256, occurred_at)
    VALUES (inv.tenant_id, inv.invocation_id, inv.invocation_version, inv.intent_sha256, 2, 'DISPATCHED',
            raw_event, event_hash, v_observed_at)
    RETURNING e.* INTO STRICT dispatch;

    p_binding.event_sha256 := event_hash;
    INSERT INTO dayu_platform.staged_o20_consumed_send_intent_bindings_v1 AS b SELECT (p_binding).*
    RETURNING b.* INTO STRICT retained;
    expected_dispatch := ROW(inv.tenant_id, inv.invocation_id, inv.invocation_version, inv.intent_sha256,
                             2, 'DISPATCHED', raw_event, event_hash, v_observed_at);
    IF retained IS DISTINCT FROM p_binding OR dispatch IS DISTINCT FROM expected_dispatch THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_WRITEBACK_MISMATCH';
    END IF;

    SELECT c.* INTO STRICT arc FROM dayu_platform.agent_run_correlations AS c
    WHERE (c.tenant_id, c.job_run_id, c.id) = (expected_arc.tenant_id, expected_arc.job_run_id, expected_arc.id);
    SELECT i.* INTO STRICT inv FROM dayu_platform.agent_research_invocations AS i
    WHERE (i.tenant_id, i.invocation_id, i.invocation_version, i.intent_sha256)
        = (expected_inv.tenant_id, expected_inv.invocation_id, expected_inv.invocation_version, expected_inv.intent_sha256);
    SELECT e.* INTO STRICT dispatch FROM dayu_platform.agent_research_invocation_events AS e
    WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256, e.event_ordinal)
        = (expected_dispatch.tenant_id, expected_dispatch.invocation_id, expected_dispatch.invocation_version,
           expected_dispatch.intent_sha256, expected_dispatch.event_ordinal);
    SELECT b.* INTO STRICT retained FROM dayu_platform.staged_o20_consumed_send_intent_bindings_v1 AS b
    WHERE (b.tenant_id, b.invocation_id, b.invocation_version)
        = (p_binding.tenant_id, p_binding.invocation_id, p_binding.invocation_version);
    IF arc IS DISTINCT FROM expected_arc OR inv IS DISTINCT FROM expected_inv
        OR dispatch IS DISTINCT FROM expected_dispatch OR retained IS DISTINCT FROM p_binding
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_WRITEBACK_MISMATCH';
    END IF;
    RETURN dispatch;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_CONSUMPTION_SOURCE_MISMATCH';
END;
$consume$;

ALTER FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint
) FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
       o20_host_relay, o20_job_recovery;
