-- 隔离 ISSUED 候选。依赖已安装的 B1 和原 O20/O32 守卫。
DO $preflight$
DECLARE
    owner_role oid := pg_catalog.to_regrole('dayu_platform_function_owner');
BEGIN
    IF pg_catalog.current_setting('server_version_num') <> '160014'
       OR pg_catalog.current_setting('session_replication_role') <> 'origin'
       OR pg_catalog.current_setting('transaction_isolation') <> 'read committed'
       OR pg_catalog.current_setting('transaction_read_only') <> 'off'
       OR pg_catalog.pg_my_temp_schema() <> 0
       OR current_user <> session_user
       OR NOT EXISTS (
          SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname = current_user AND r.rolsuper
       )
       OR NOT EXISTS (
          SELECT 1 FROM pg_catalog.pg_roles r WHERE r.oid = owner_role
            AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls
                     OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
       )
       OR EXISTS (
          SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.roleid = owner_role OR m.member = owner_role
       )
       OR EXISTS (
          SELECT 1 FROM (VALUES
              ('organizations', 'id'), ('job_runs', 'version'),
              ('job_attempts', 'version'), ('job_leases', 'version')
          ) AS expected(rel, col)
          LEFT JOIN pg_catalog.pg_class c
            ON c.oid = pg_catalog.to_regclass('dayu_platform.' || expected.rel)
          LEFT JOIN pg_catalog.pg_policy p
            ON p.polrelid = c.oid AND p.polname = 'f0_parent_owner_lock_only_v1'
          WHERE (c.relrowsecurity AND c.relforcerowsecurity
                 AND p.polcmd = 'w' AND NOT p.polpermissive
                 AND p.polroles = ARRAY[owner_role]
                 AND pg_catalog.pg_get_expr(p.polqual, p.polrelid) = 'true'
                 AND pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid) = 'false'
                 AND pg_catalog.has_column_privilege(owner_role, c.oid, expected.col, 'UPDATE')
                 AND NOT pg_catalog.has_table_privilege(owner_role, c.oid, 'UPDATE')) IS NOT TRUE
       )
       OR EXISTS (
          SELECT 1 FROM (VALUES
              ('agent_run_correlations', 26), ('model_budget_accounts', 21),
              ('model_budget_reservations', 19), ('model_budget_effects', 26),
              ('agent_research_invocations', 59), ('agent_research_invocation_events', 9)
          ) AS expected(rel, columns)
          LEFT JOIN pg_catalog.pg_class c
            ON c.oid = pg_catalog.to_regclass('dayu_platform.' || expected.rel)
          WHERE (c.relkind = 'r' AND c.relrowsecurity AND c.relforcerowsecurity
                 AND expected.columns = (
                    SELECT pg_catalog.count(*) FROM pg_catalog.pg_attribute a
                    WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                 )) IS NOT TRUE
       )
       OR NOT EXISTS (
          SELECT 1 FROM pg_catalog.pg_constraint fk
          WHERE fk.conrelid = 'dayu_platform.agent_research_invocations'::regclass
            AND fk.confrelid = 'dayu_platform.agent_run_correlations'::regclass
            AND fk.conname = 'fk_invocation_issued_correlation' AND fk.contype = 'f'
            AND fk.confmatchtype = 's' AND fk.confupdtype = 'a' AND fk.confdeltype = 'r'
            AND NOT fk.condeferrable AND fk.convalidated AND pg_catalog.cardinality(fk.conkey) = 15
       )
       OR NOT (
          pg_catalog.has_table_privilege(owner_role, 'dayu_platform.agent_run_correlations', 'UPDATE') IS FALSE
          AND pg_catalog.has_table_privilege(owner_role, 'dayu_platform.agent_research_invocations', 'UPDATE') IS FALSE
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_run_correlations', 'send_authority_state', 'UPDATE')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_run_correlations', 'version', 'UPDATE')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_run_correlations', 'updated_at', 'UPDATE')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_research_invocations', 'state', 'UPDATE')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_research_invocations', 'row_version', 'UPDATE')
          AND pg_catalog.has_table_privilege(owner_role, 'dayu_platform.agent_research_invocation_events', 'SELECT')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_research_invocation_events', 'event_bytes', 'INSERT')
          AND pg_catalog.has_table_privilege(owner_role, 'dayu_platform.model_budget_accounts', 'SELECT')
          AND pg_catalog.has_table_privilege(owner_role, 'dayu_platform.model_budget_reservations', 'SELECT')
          AND pg_catalog.has_table_privilege(owner_role, 'dayu_platform.model_budget_effects', 'SELECT')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.model_budget_accounts', 'row_version', 'UPDATE')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.model_budget_reservations', 'row_version', 'UPDATE')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_run_outcome_commits', 'sink_key_sha256', 'SELECT')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.agent_research_invocation_results', 'invocation_id', 'SELECT')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.model_provider_request_receipts', 'invocation_id', 'SELECT')
          AND pg_catalog.has_column_privilege(owner_role, 'dayu_platform.provider_bill_matches', 'invocation_id', 'SELECT')
       )
       OR EXISTS (
          SELECT 1 FROM (VALUES
             ('dayu_platform.agent_run_correlations'::regclass,
                 ARRAY['send_authority_id','send_authority_fence','send_authority_issued_at',
                       'send_authority_expires_at','send_authority_request_fingerprint',
                       'send_authority_fingerprint','sink_key_sha256']),
             ('dayu_platform.agent_research_invocations'::regclass,
                 ARRAY['send_authority_id','send_authority_fence','send_authority_issued_at',
                       'send_authority_expires_at','send_authority_request_fingerprint',
                       'send_authority_fingerprint','authority_sink_key_sha256','start_dispatch_version'])
          ) AS targets(rel, cols)
          CROSS JOIN LATERAL pg_catalog.unnest(targets.cols) AS col(name)
          WHERE pg_catalog.has_column_privilege(owner_role, targets.rel, col.name, 'UPDATE')
       )
       OR EXISTS (
          SELECT 1 FROM pg_catalog.pg_trigger t
          WHERE t.tgrelid = 'dayu_platform.agent_research_invocations'::regclass
            AND t.tgname = 'ct_q029_transition_evidence_exact'
       )
       OR NOT EXISTS (
          SELECT 1 FROM pg_catalog.pg_proc p
          WHERE p.oid = 'dayu_platform._assert_staged_o20_no_send_guards_v1()'::regprocedure
            AND p.proowner = owner_role AND NOT p.prosecdef
            AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex')
                = '0a61c0f388d4b16e61b1626394accd1bc884a8a7b6014c5cec59960d3782d51e'
       )
       OR NOT EXISTS (
          SELECT 1 FROM pg_catalog.pg_proc p
          WHERE p.oid = 'dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid)'::regprocedure
            AND p.proowner = owner_role AND p.prosecdef
            AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex')
                = '8f724ea803d17d2dc89faf12ba073614257e78a4b5cd8b2f71a85bd05688c5cf'
       )
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'STAGED_O20_ISSUE_PREDECESSOR_INVALID';
    END IF;
END;
$preflight$;

CREATE FUNCTION dayu_platform.canonical_frame_v1(value bytea) RETURNS bytea
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE SECURITY INVOKER
SET search_path = pg_catalog
AS $body$
    SELECT pg_catalog.convert_to(pg_catalog.octet_length(value)::pg_catalog.text, 'UTF8'::pg_catalog.name)
        OPERATOR(pg_catalog.||) pg_catalog.decode('3a'::pg_catalog.text, 'hex'::pg_catalog.text)
        OPERATOR(pg_catalog.||) value
$body$;

CREATE FUNCTION dayu_platform.bound_agent_send_authority_request_encoder_v1(
    p_tenant_text text, p_job uuid, p_attempt uuid, p_fence bigint, p_token_sha text,
    p_schema_version integer, p_correlation uuid, p_run text, p_invocation uuid, p_invocation_version bigint,
    p_sink_sha text, p_binding_sha text, p_timeout_ms bigint
) RETURNS bytea
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE SECURITY INVOKER
SET search_path = pg_catalog
AS $body$
    SELECT pg_catalog.string_agg(
        dayu_platform.canonical_frame_v1(pg_catalog.convert_to(field.value, 'UTF8')),
        ''::bytea ORDER BY field.ordinal
    )
    FROM pg_catalog.unnest(ARRAY[
        'BOUND_AGENT_SEND_AUTHORITY_REQUEST_V1', p_schema_version::text, p_tenant_text,
        pg_catalog.replace(p_job::text, '-', ''), pg_catalog.replace(p_attempt::text, '-', ''),
        p_fence::text, p_token_sha, pg_catalog.replace(p_correlation::text, '-', ''), p_run,
        pg_catalog.replace(p_invocation::text, '-', ''), p_invocation_version::text,
        p_sink_sha, p_binding_sha, p_timeout_ms::text
    ]) WITH ORDINALITY AS field(value, ordinal)
$body$;

CREATE FUNCTION dayu_platform.provider_send_authority_encoder_v1(
    p_request_sha text, p_schema_version integer, p_correlation uuid, p_run text, p_authority uuid,
    p_fence bigint, p_expires_at_us bigint, p_dispatch_version bigint, p_sink_sha text, p_binding_sha text,
    p_issued_at_us bigint
) RETURNS bytea
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE SECURITY INVOKER
SET search_path = pg_catalog
AS $body$
    SELECT pg_catalog.string_agg(
        dayu_platform.canonical_frame_v1(pg_catalog.convert_to(field.value, 'UTF8')),
        ''::bytea ORDER BY field.ordinal
    )
    FROM pg_catalog.unnest(ARRAY[
        'PROVIDER_SEND_AUTHORITY_V1', p_request_sha, p_schema_version::text,
        pg_catalog.replace(p_correlation::text, '-', ''), p_run,
        pg_catalog.replace(p_authority::text, '-', ''), p_fence::text, p_expires_at_us::text,
        p_dispatch_version::text, p_sink_sha, p_binding_sha, p_issued_at_us::text
    ]) WITH ORDINALITY AS field(value, ordinal)
$body$;

CREATE FUNCTION dayu_platform.issue_bound_agent_send_authority_v1(
    p_tenant_id uuid, p_job_run_id uuid, p_attempt_id uuid, p_lease_fence bigint, p_lease_token_sha256 text,
    p_schema_version integer, p_correlation_id uuid, p_reserved_host_run_id text, p_invocation_id uuid,
    p_invocation_version bigint, p_sink_key_sha256 text, p_binding_fingerprint text, p_host_timeout_ms bigint,
    p_request_fingerprint text
) RETURNS TABLE(
    schema_version integer, correlation_id uuid, reserved_host_run_id text, send_authority_id uuid,
    send_authority_fence bigint, send_authority_issued_at timestamptz, send_authority_expires_at timestamptz,
    send_authority_request_fingerprint char(64), start_dispatch_version bigint, sink_key_sha256 char(64),
    binding_fingerprint char(64), send_authority_fingerprint char(64)
)
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $issuer$
DECLARE
    zero_uuid constant uuid := '00000000-0000-0000-0000-000000000000';
    epoch_min constant timestamptz := TIMESTAMP WITH TIME ZONE '1970-01-01 00:00:00+00';
    epoch_max constant timestamptz := TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00';
    bad_lineage constant text := 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
    bad_fingerprint constant text := 'JOB_CORRELATION_REQUEST_FINGERPRINT_MISMATCH';
    v_context uuid;
    v_request_sha text;
    v_job record;
    v_attempt record;
    v_lease record;
    v_arc dayu_platform.agent_run_correlations%ROWTYPE;
    v_arc_expected dayu_platform.agent_run_correlations%ROWTYPE;
    v_route dayu_platform.agent_research_invocations%ROWTYPE;
    v_inv dayu_platform.agent_research_invocations%ROWTYPE;
    v_inv_expected dayu_platform.agent_research_invocations%ROWTYPE;
    v_account dayu_platform.model_budget_accounts%ROWTYPE;
    v_reservation dayu_platform.model_budget_reservations%ROWTYPE;
    v_hold dayu_platform.model_budget_effects%ROWTYPE;
    v_bound dayu_platform.agent_research_invocation_events%ROWTYPE;
    v_event dayu_platform.agent_research_invocation_events%ROWTYPE;
    v_event_expected dayu_platform.agent_research_invocation_events%ROWTYPE;
    v_issued_at timestamptz;
    v_expires_at timestamptz;
    v_authority_id uuid;
    v_authority_bytes bytea;
    v_authority_sha text;
    v_error_state text;
    v_error_message text;
BEGIN
    IF pg_catalog.pg_my_temp_schema() <> 0 OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles r
        WHERE r.rolname = session_user AND NOT (r.rolsuper OR r.rolbypassrls)
          AND pg_catalog.pg_has_role(r.oid, 'dayu_platform_app', 'MEMBER')
          AND NOT pg_catalog.pg_has_role(r.oid, 'dayu_platform_audit', 'MEMBER')
          AND NOT pg_catalog.pg_has_role(r.oid, 'dayu_platform_system_executor', 'MEMBER')
          AND NOT pg_catalog.pg_has_role(r.oid, 'dayu_platform_function_owner', 'MEMBER')
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'AGENT_CORRELATION_CALLER_INVALID';
    END IF;
    IF pg_catalog.current_setting('transaction_isolation') <> 'read committed'
       OR pg_catalog.current_setting('transaction_read_only') <> 'off'
       OR pg_catalog.current_setting('session_replication_role') <> 'origin' THEN
        RAISE EXCEPTION USING ERRCODE = '25001', MESSAGE = 'STAGED_O20_ISSUE_REQUIRES_READ_COMMITTED';
    END IF;
    BEGIN
        v_context := NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
    END;
    IF p_tenant_id IS NULL OR v_context IS DISTINCT FROM p_tenant_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
    END IF;
    IF (
        p_schema_version = 1 AND p_tenant_id <> zero_uuid AND p_job_run_id <> zero_uuid
        AND p_attempt_id <> zero_uuid AND p_correlation_id <> zero_uuid AND p_invocation_id <> zero_uuid
        AND p_lease_fence > 0 AND p_invocation_version > 0 AND p_host_timeout_ms BETWEEN 1 AND 600000
        AND pg_catalog.octet_length(p_reserved_host_run_id) BETWEEN 1 AND 256
        AND p_reserved_host_run_id IS NFC NORMALIZED
        AND p_reserved_host_run_id COLLATE pg_catalog."C" = pg_catalog.btrim(
            p_reserved_host_run_id,
            U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'
        ) COLLATE pg_catalog."C"
        AND pg_catalog.octet_length(p_lease_token_sha256) = 64
        AND p_lease_token_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND pg_catalog.octet_length(p_sink_key_sha256) = 64
        AND p_sink_key_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND pg_catalog.octet_length(p_binding_fingerprint) = 64
        AND p_binding_fingerprint COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND pg_catalog.octet_length(p_request_fingerprint) = 64
        AND p_request_fingerprint COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'AGENT_CORRELATION_INPUT_INVALID';
    END IF;
    PERFORM dayu_platform._assert_staged_o20_no_send_guards_v1();

    v_request_sha := pg_catalog.encode(pg_catalog.sha256(dayu_platform.bound_agent_send_authority_request_encoder_v1(
        p_tenant_id::text, p_job_run_id, p_attempt_id, p_lease_fence, p_lease_token_sha256,
        p_schema_version, p_correlation_id, p_reserved_host_run_id, p_invocation_id, p_invocation_version,
        p_sink_key_sha256, p_binding_fingerprint, p_host_timeout_ms
    )), 'hex');

    -- 沿原 B1 持有根组织、Job、当前/历史 attempt 与 lease 和全部 ARC 锁。
    SELECT c.* INTO STRICT v_arc
    FROM dayu_platform.reconcile_agent_run_correlation_v2(p_tenant_id, p_job_run_id) c
    WHERE (c.tenant_id, c.job_run_id, c.id, c.original_invocation_attempt_id, c.original_invocation_attempt_fence,
           c.original_invocation_attempt_token_sha256::text COLLATE pg_catalog."C")
        = (p_tenant_id, p_job_run_id, p_correlation_id, p_attempt_id, p_lease_fence,
           p_lease_token_sha256 COLLATE pg_catalog."C");
    SELECT j.state, j.current_attempt_number, j.cancel_requested_at, j.deadline_at INTO STRICT v_job
    FROM dayu_platform.job_runs j WHERE (j.tenant_id, j.id) = (p_tenant_id, p_job_run_id);
    SELECT a.attempt_number, a.state, a.lease_expires_at INTO STRICT v_attempt
    FROM dayu_platform.job_attempts a
    WHERE (a.tenant_id, a.job_run_id, a.id, a.fence, a.lease_token_sha256::text COLLATE pg_catalog."C")
        = (p_tenant_id, p_job_run_id, p_attempt_id, p_lease_fence, p_lease_token_sha256 COLLATE pg_catalog."C");
    SELECT l.released_at, l.release_reason INTO STRICT v_lease
    FROM dayu_platform.job_leases l
    WHERE (l.tenant_id, l.job_run_id, l.attempt_id, l.fence, l.token_sha256::text COLLATE pg_catalog."C")
        = (p_tenant_id, p_job_run_id, p_attempt_id, p_lease_fence, p_lease_token_sha256 COLLATE pg_catalog."C");

    -- 候选 run/sink/binding 等不参与历史定位或原身份认证。
    SELECT i.* INTO STRICT v_route FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id, i.job_run_id, i.correlation_id, i.invocation_id, i.invocation_version)
        = (p_tenant_id, p_job_run_id, p_correlation_id, p_invocation_id, p_invocation_version);
    SELECT a.* INTO STRICT v_account FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id, a.budget_account_id, a.budget_account_version, a.period_start, a.period_end, a.currency,
           a.budget_policy_sha256)
        = (v_route.tenant_id, v_route.budget_account_id, v_route.budget_account_version, v_route.period_start,
           v_route.period_end, v_route.currency, v_route.budget_policy_sha256)
    FOR SHARE OF a;
    SELECT r.* INTO STRICT v_reservation FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id, r.budget_account_id, r.budget_account_version, r.period_start, r.period_end, r.currency,
           r.budget_policy_sha256, r.reservation_id, r.reservation_fingerprint, r.budget_subject_id,
           r.budget_subject_version, r.budget_subject_sha256)
        = (v_account.tenant_id, v_account.budget_account_id, v_account.budget_account_version,
           v_account.period_start, v_account.period_end, v_account.currency, v_account.budget_policy_sha256,
           v_route.reservation_id, v_route.reservation_fingerprint, v_route.budget_subject_id,
           v_route.budget_subject_version, v_route.budget_subject_sha256)
    FOR SHARE OF r;
    SELECT i.* INTO STRICT v_inv FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id, i.job_run_id, i.correlation_id, i.invocation_id, i.invocation_version, i.intent_sha256)
        = (p_tenant_id, p_job_run_id, p_correlation_id, p_invocation_id, p_invocation_version, v_route.intent_sha256)
    FOR UPDATE OF i;
    IF v_inv IS DISTINCT FROM v_route OR (
        v_inv.role = 'PRIMARY'
        AND ROW(v_inv.tenant_id, v_inv.job_run_id, v_inv.correlation_id, v_inv.reserved_host_run_id COLLATE pg_catalog."C",
                v_inv.original_invocation_attempt_id, v_inv.original_invocation_attempt_fence,
                v_inv.original_invocation_attempt_token_sha256)
            = ROW(v_arc.tenant_id, v_arc.job_run_id, v_arc.id, v_arc.reserved_host_run_id COLLATE pg_catalog."C",
                  v_arc.original_invocation_attempt_id, v_arc.original_invocation_attempt_fence,
                  v_arc.original_invocation_attempt_token_sha256)
        AND ROW(v_inv.provider_billing_account_id, v_inv.provider_account_version, v_inv.provider_account_digest,
                v_inv.route_digest)
            = ROW(v_account.provider_billing_account_id, v_account.provider_account_version,
                  v_account.provider_account_digest, v_account.route_digest)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
    END IF;
    SELECT e.* INTO STRICT v_bound FROM dayu_platform.agent_research_invocation_events e
    WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256, e.event_ordinal)
        = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version, v_inv.intent_sha256, 0);
    IF (v_bound.event_kind = 'BOUND' AND pg_catalog.octet_length(v_bound.event_bytes) > 0
        AND pg_catalog.encode(pg_catalog.sha256(v_bound.event_bytes), 'hex') = v_bound.event_sha256::text
        AND pg_catalog.isfinite(v_bound.occurred_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
    END IF;

    IF v_arc.send_authority_id IS NOT NULL OR v_inv.send_authority_id IS NOT NULL THEN
        -- 先证明原发行，再判定候选请求冲突。历史读取没有 fresh lease、时钟或写入。
        IF (
            v_arc.send_authority_id <> zero_uuid AND v_arc.send_authority_fence = 1
            AND v_arc.start_dispatch_version = 0
            AND v_arc.send_authority_issued_at BETWEEN epoch_min AND epoch_max
            AND v_arc.send_authority_expires_at BETWEEN epoch_min AND epoch_max
            AND v_arc.send_authority_expires_at > v_arc.send_authority_issued_at
            AND v_arc.send_authority_request_fingerprint::text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
            AND v_arc.send_authority_fingerprint::text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
            AND v_arc.sink_key_sha256 = v_inv.sink_key_sha256
            AND ROW(v_arc.send_authority_id, v_arc.send_authority_fence, v_arc.send_authority_issued_at,
                    v_arc.send_authority_expires_at, v_arc.send_authority_request_fingerprint,
                    v_arc.send_authority_fingerprint, v_arc.sink_key_sha256, v_arc.start_dispatch_version)
                = ROW(v_inv.send_authority_id, v_inv.send_authority_fence, v_inv.send_authority_issued_at,
                      v_inv.send_authority_expires_at, v_inv.send_authority_request_fingerprint,
                      v_inv.send_authority_fingerprint, v_inv.authority_sink_key_sha256, v_inv.start_dispatch_version)
            AND (
                (v_arc.send_authority_state IN ('ISSUED', 'REVOKED')
                 AND v_inv.state = 'SEND_AUTHORITY_ISSUED' AND v_inv.row_version = 1)
                OR (v_arc.send_authority_state = 'CONSUMED' AND (
                    (v_inv.state = 'SEND_AUTHORITY_CONSUMED' AND v_inv.row_version >= 2)
                    OR (v_inv.state IN ('READBACK_ONLY', 'OUTCOME_COMMITTED', 'UNSETTLED') AND v_inv.row_version >= 3)
                ))
                OR (v_arc.send_authority_state = 'NO_SEND_CLOSED'
                    AND v_inv.state = 'NO_SEND_CLOSED' AND v_inv.row_version = 2)
            )
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;
        v_authority_bytes := dayu_platform.provider_send_authority_encoder_v1(
            v_arc.send_authority_request_fingerprint::text, 1, v_arc.id, v_arc.reserved_host_run_id,
            v_arc.send_authority_id, v_arc.send_authority_fence,
            (EXTRACT(EPOCH FROM v_arc.send_authority_expires_at) * 1000000)::bigint,
            v_arc.start_dispatch_version, v_inv.sink_key_sha256::text, v_inv.binding_fingerprint::text,
            (EXTRACT(EPOCH FROM v_arc.send_authority_issued_at) * 1000000)::bigint
        );
        SELECT e.* INTO STRICT v_event FROM dayu_platform.agent_research_invocation_events e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256, e.event_ordinal)
            = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version, v_inv.intent_sha256, 1);
        IF ROW(v_event.event_kind, v_event.event_bytes, v_event.event_sha256, v_event.occurred_at)
                IS DISTINCT FROM ROW('SEND_AUTHORITY_ISSUED', v_authority_bytes,
                                     v_arc.send_authority_fingerprint, v_arc.send_authority_issued_at)
           OR pg_catalog.encode(pg_catalog.sha256(v_authority_bytes), 'hex')
                IS DISTINCT FROM v_arc.send_authority_fingerprint::text THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;
        IF ROW(p_reserved_host_run_id COLLATE pg_catalog."C", p_sink_key_sha256, p_binding_fingerprint)
                IS DISTINCT FROM ROW(v_arc.reserved_host_run_id COLLATE pg_catalog."C",
                                     v_inv.sink_key_sha256::text, v_inv.binding_fingerprint::text)
           OR v_request_sha IS DISTINCT FROM v_arc.send_authority_request_fingerprint::text
           OR p_request_fingerprint IS DISTINCT FROM v_request_sha THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_fingerprint;
        END IF;
    ELSE
        IF (
            v_arc.state = 'reserved' AND v_arc.send_authority_state = 'UNISSUED'
            AND v_arc.invocation_authority_slot_active AND v_arc.invocation_authority_slot_fingerprint IS NOT NULL
            AND v_arc.start_dispatch_version = 0 AND v_arc.version >= 1 AND v_arc.version < 2147483647
            AND ROW(v_arc.send_authority_id, v_arc.send_authority_fence, v_arc.send_authority_issued_at,
                    v_arc.send_authority_expires_at, v_arc.send_authority_request_fingerprint,
                    v_arc.send_authority_fingerprint, v_arc.sink_key_sha256) IS NULL
            AND v_inv.state = 'BOUND_HOLD_COMMITTED' AND v_inv.row_version = 0
            AND ROW(v_inv.send_authority_id, v_inv.send_authority_fence, v_inv.send_authority_issued_at,
                    v_inv.send_authority_expires_at, v_inv.send_authority_request_fingerprint,
                    v_inv.send_authority_fingerprint, v_inv.authority_sink_key_sha256,
                    v_inv.start_dispatch_version) IS NULL
            AND v_job.state = 'leased' AND v_job.cancel_requested_at IS NULL
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'JOB_STATE_CONFLICT';
        END IF;
        IF (
            v_attempt.attempt_number = v_job.current_attempt_number AND v_attempt.state = 'leased'
            AND v_lease.released_at IS NULL AND v_lease.release_reason IS NULL
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'JOB_LEASE_LOST';
        END IF;
        IF ROW(p_reserved_host_run_id COLLATE pg_catalog."C", p_sink_key_sha256, p_binding_fingerprint)
                IS DISTINCT FROM ROW(v_arc.reserved_host_run_id COLLATE pg_catalog."C",
                                     v_inv.sink_key_sha256::text, v_inv.binding_fingerprint::text) THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;
        IF p_request_fingerprint IS DISTINCT FROM v_request_sha THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_fingerprint;
        END IF;
        SELECT h.* INTO STRICT v_hold FROM dayu_platform.model_budget_effects h
        WHERE (h.tenant_id, h.budget_account_id, h.budget_account_version, h.period_start, h.period_end,
               h.currency, h.budget_policy_sha256, h.reservation_id, h.reservation_fingerprint, h.budget_subject_id,
               h.budget_subject_version, h.budget_subject_sha256)
            = (v_reservation.tenant_id, v_reservation.budget_account_id, v_reservation.budget_account_version,
               v_reservation.period_start, v_reservation.period_end, v_reservation.currency, v_reservation.budget_policy_sha256,
               v_reservation.reservation_id, v_reservation.reservation_fingerprint, v_reservation.budget_subject_id,
               v_reservation.budget_subject_version, v_reservation.budget_subject_sha256);
        IF (
            v_account.state = 'ACTIVE' AND v_account.open_hold_minor >= v_reservation.max_hold_minor
            AND v_reservation.state = 'HOLD_COMMITTED' AND v_reservation.row_version = 0
            AND v_reservation.max_hold_minor > 0 AND v_reservation.charged_minor = 0 AND v_reservation.released_minor = 0
            AND v_reservation.settled_at IS NULL AND v_hold.effect_ordinal = 0 AND v_hold.effect_kind = 'HOLD_COMMITTED'
            AND v_hold.amount_minor = v_reservation.max_hold_minor
            AND ROW(v_hold.resolution_experiment_id, v_hold.resolution_experiment_version,
                    v_hold.resolution_experiment_config_sha256, v_hold.resolution_invocation_id,
                    v_hold.resolution_invocation_version, v_hold.resolution_intent_sha256,
                    v_hold.cost_resolution_id, v_hold.cost_resolution_version, v_hold.cost_resolution_sha256) IS NULL
            AND v_attempt.lease_expires_at BETWEEN epoch_min AND epoch_max
            AND v_job.deadline_at BETWEEN epoch_min AND epoch_max
        ) IS NOT TRUE OR EXISTS (
            SELECT 1 FROM dayu_platform.agent_research_invocation_events e
            WHERE (e.tenant_id, e.invocation_id, e.invocation_version)
                = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version)
              AND ROW(e.intent_sha256, e.event_ordinal) IS DISTINCT FROM ROW(v_inv.intent_sha256, 0::bigint)
        ) THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;
        IF EXISTS (
            SELECT 1 FROM dayu_platform.agent_run_outcome_commits o
            WHERE o.tenant_id = v_inv.tenant_id
                AND (o.sink_key_sha256 = v_inv.sink_key_sha256
                     OR (o.job_run_id, o.correlation_id) = (v_inv.job_run_id, v_inv.correlation_id))
        ) OR EXISTS (
            SELECT 1 FROM dayu_platform.agent_research_invocation_results r
            WHERE (r.tenant_id, r.invocation_id, r.invocation_version)
                = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version)
        ) OR EXISTS (
            SELECT 1 FROM dayu_platform.model_provider_request_receipts r
            WHERE (r.tenant_id, r.invocation_id, r.invocation_version)
                = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version)
        ) OR EXISTS (
            SELECT 1 FROM dayu_platform.provider_bill_matches b
            WHERE (b.tenant_id, b.invocation_id, b.invocation_version)
                = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version)
        ) THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'JOB_STATE_CONFLICT';
        END IF;

        v_issued_at := pg_catalog.clock_timestamp();
        IF v_attempt.lease_expires_at <= v_issued_at THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'JOB_LEASE_LOST';
        END IF;
        IF v_job.deadline_at <= v_issued_at THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'JOB_DEADLINE_EXCEEDED';
        END IF;
        IF (v_issued_at BETWEEN epoch_min AND epoch_max AND v_arc.updated_at <= v_issued_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;
        v_authority_id := pg_catalog.gen_random_uuid();
        v_expires_at := LEAST(v_attempt.lease_expires_at, v_job.deadline_at,
                             v_issued_at + (p_host_timeout_ms::text || ' milliseconds')::interval);
        v_authority_bytes := dayu_platform.provider_send_authority_encoder_v1(
            v_request_sha, 1, v_arc.id, v_arc.reserved_host_run_id, v_authority_id, 1,
            (EXTRACT(EPOCH FROM v_expires_at) * 1000000)::bigint, 0,
            v_inv.sink_key_sha256::text, v_inv.binding_fingerprint::text,
            (EXTRACT(EPOCH FROM v_issued_at) * 1000000)::bigint
        );
        v_authority_sha := pg_catalog.encode(pg_catalog.sha256(v_authority_bytes), 'hex');

        v_arc_expected := v_arc;
        v_arc_expected.send_authority_state := 'ISSUED';
        v_arc_expected.send_authority_id := v_authority_id;
        v_arc_expected.send_authority_fence := 1;
        v_arc_expected.send_authority_issued_at := v_issued_at;
        v_arc_expected.send_authority_expires_at := v_expires_at;
        v_arc_expected.send_authority_request_fingerprint := v_request_sha;
        v_arc_expected.send_authority_fingerprint := v_authority_sha;
        v_arc_expected.sink_key_sha256 := v_inv.sink_key_sha256;
        v_arc_expected.version := v_arc.version + 1;
        v_arc_expected.updated_at := v_issued_at;
        UPDATE dayu_platform.agent_run_correlations c SET
            send_authority_state = v_arc_expected.send_authority_state,
            send_authority_id = v_arc_expected.send_authority_id,
            send_authority_fence = v_arc_expected.send_authority_fence,
            send_authority_issued_at = v_arc_expected.send_authority_issued_at,
            send_authority_expires_at = v_arc_expected.send_authority_expires_at,
            send_authority_request_fingerprint = v_arc_expected.send_authority_request_fingerprint,
            send_authority_fingerprint = v_arc_expected.send_authority_fingerprint,
            sink_key_sha256 = v_arc_expected.sink_key_sha256,
            version = v_arc_expected.version, updated_at = v_arc_expected.updated_at
        WHERE (c.tenant_id, c.job_run_id, c.id, c.version, c.send_authority_state)
            = (v_arc.tenant_id, v_arc.job_run_id, v_arc.id, v_arc.version, v_arc.send_authority_state)
            AND c IS NOT DISTINCT FROM v_arc
        RETURNING c.* INTO STRICT v_arc;

        v_inv_expected := v_inv;
        v_inv_expected.state := 'SEND_AUTHORITY_ISSUED';
        v_inv_expected.row_version := 1;
        v_inv_expected.send_authority_id := v_authority_id;
        v_inv_expected.send_authority_fence := 1;
        v_inv_expected.send_authority_issued_at := v_issued_at;
        v_inv_expected.send_authority_expires_at := v_expires_at;
        v_inv_expected.send_authority_request_fingerprint := v_request_sha;
        v_inv_expected.send_authority_fingerprint := v_authority_sha;
        v_inv_expected.authority_sink_key_sha256 := v_inv.sink_key_sha256;
        v_inv_expected.start_dispatch_version := 0;
        UPDATE dayu_platform.agent_research_invocations i SET
            state = v_inv_expected.state, row_version = v_inv_expected.row_version,
            send_authority_id = v_inv_expected.send_authority_id,
            send_authority_fence = v_inv_expected.send_authority_fence,
            send_authority_issued_at = v_inv_expected.send_authority_issued_at,
            send_authority_expires_at = v_inv_expected.send_authority_expires_at,
            send_authority_request_fingerprint = v_inv_expected.send_authority_request_fingerprint,
            send_authority_fingerprint = v_inv_expected.send_authority_fingerprint,
            authority_sink_key_sha256 = v_inv_expected.authority_sink_key_sha256,
            start_dispatch_version = v_inv_expected.start_dispatch_version
        WHERE (i.tenant_id, i.invocation_id, i.invocation_version, i.intent_sha256, i.row_version, i.state)
            = (v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version, v_inv.intent_sha256,
               v_inv.row_version, v_inv.state)
            AND i IS NOT DISTINCT FROM v_inv
        RETURNING i.* INTO STRICT v_inv;

        v_event_expected := ROW(v_inv.tenant_id, v_inv.invocation_id, v_inv.invocation_version, v_inv.intent_sha256,
                                1, 'SEND_AUTHORITY_ISSUED', v_authority_bytes, v_authority_sha, v_issued_at);
        INSERT INTO dayu_platform.agent_research_invocation_events AS e
            (tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_kind, event_bytes,
             event_sha256, occurred_at)
        VALUES (v_event_expected.tenant_id, v_event_expected.invocation_id, v_event_expected.invocation_version,
                v_event_expected.intent_sha256, v_event_expected.event_ordinal, v_event_expected.event_kind,
                v_event_expected.event_bytes, v_event_expected.event_sha256, v_event_expected.occurred_at)
        RETURNING e.* INTO STRICT v_event;
        IF v_arc IS DISTINCT FROM v_arc_expected OR v_inv IS DISTINCT FROM v_inv_expected
           OR v_event IS DISTINCT FROM v_event_expected THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;

        SELECT c.* INTO STRICT v_arc FROM dayu_platform.agent_run_correlations c
        WHERE (c.tenant_id, c.job_run_id, c.id) = (v_arc_expected.tenant_id, v_arc_expected.job_run_id, v_arc_expected.id);
        SELECT i.* INTO STRICT v_inv FROM dayu_platform.agent_research_invocations i
        WHERE (i.tenant_id, i.invocation_id, i.invocation_version, i.intent_sha256)
            = (v_inv_expected.tenant_id, v_inv_expected.invocation_id, v_inv_expected.invocation_version,
               v_inv_expected.intent_sha256);
        SELECT e.* INTO STRICT v_event FROM dayu_platform.agent_research_invocation_events e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256, e.event_ordinal)
            = (v_event_expected.tenant_id, v_event_expected.invocation_id, v_event_expected.invocation_version,
               v_event_expected.intent_sha256, v_event_expected.event_ordinal);
        IF v_arc IS DISTINCT FROM v_arc_expected OR v_inv IS DISTINCT FROM v_inv_expected
           OR v_event IS DISTINCT FROM v_event_expected THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage;
        END IF;
    END IF;

    RETURN QUERY SELECT 1, v_arc.id, v_arc.reserved_host_run_id, v_arc.send_authority_id, v_arc.send_authority_fence,
        v_arc.send_authority_issued_at, v_arc.send_authority_expires_at, v_arc.send_authority_request_fingerprint,
        v_arc.start_dispatch_version, v_inv.sink_key_sha256, v_inv.binding_fingerprint, v_arc.send_authority_fingerprint;
EXCEPTION
    WHEN no_data_found OR too_many_rows OR integrity_constraint_violation THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = bad_lineage, DETAIL = '', HINT = '';
    WHEN OTHERS THEN
        GET STACKED DIAGNOSTICS v_error_state = RETURNED_SQLSTATE, v_error_message = MESSAGE_TEXT;
        IF v_error_state = 'P0001' AND v_error_message COLLATE pg_catalog."C" IN (
            'AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH', 'AGENT_CORRELATION_INPUT_INVALID',
            'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID', 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS',
            'JOB_NOT_FOUND', 'JOB_STATE_CONFLICT', 'JOB_LEASE_LOST', 'JOB_DEADLINE_EXCEEDED',
            'JOB_CORRELATION_REQUEST_FINGERPRINT_MISMATCH', 'JOB_REPOSITORY_FAILURE'
        ) THEN
            RAISE EXCEPTION USING ERRCODE = v_error_state, MESSAGE = v_error_message, DETAIL = '', HINT = '';
        ELSIF v_error_state = '42501' THEN
            RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'AGENT_CORRELATION_CALLER_INVALID', DETAIL = '', HINT = '';
        ELSIF v_error_state = '25001' THEN
            RAISE EXCEPTION USING ERRCODE = '25001', MESSAGE = 'STAGED_O20_ISSUE_REQUIRES_READ_COMMITTED', DETAIL = '', HINT = '';
        ELSIF v_error_state IN ('40001', '40P01') THEN
            RAISE EXCEPTION USING ERRCODE = v_error_state, MESSAGE = 'JOB_REPOSITORY_FAILURE', DETAIL = '', HINT = '';
        END IF;
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'JOB_REPOSITORY_FAILURE', DETAIL = '', HINT = '';
END;
$issuer$;

ALTER FUNCTION dayu_platform.canonical_frame_v1(bytea) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.bound_agent_send_authority_request_encoder_v1(
    text,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint
) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.provider_send_authority_encoder_v1(
    text,integer,uuid,text,uuid,bigint,bigint,bigint,text,text,bigint
) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.issue_bound_agent_send_authority_v1(
    uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text
) OWNER TO dayu_platform_function_owner;

REVOKE ALL ON FUNCTION dayu_platform.canonical_frame_v1(bytea),
    dayu_platform.bound_agent_send_authority_request_encoder_v1(text,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint),
    dayu_platform.provider_send_authority_encoder_v1(text,integer,uuid,text,uuid,bigint,bigint,bigint,text,text,bigint),
    dayu_platform.issue_bound_agent_send_authority_v1(uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text)
FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.issue_bound_agent_send_authority_v1(
    uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text
) TO dayu_platform_app;

GRANT UPDATE (send_authority_id, send_authority_fence, send_authority_issued_at, send_authority_expires_at,
              send_authority_request_fingerprint, send_authority_fingerprint, sink_key_sha256)
ON dayu_platform.agent_run_correlations TO dayu_platform_function_owner;
GRANT UPDATE (send_authority_id, send_authority_fence, send_authority_issued_at, send_authority_expires_at,
              send_authority_request_fingerprint, send_authority_fingerprint, authority_sink_key_sha256, start_dispatch_version)
ON dayu_platform.agent_research_invocations TO dayu_platform_function_owner;
