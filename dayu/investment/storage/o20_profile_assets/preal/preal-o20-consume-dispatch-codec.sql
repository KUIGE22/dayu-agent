-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-consume-dispatch-codec.sql
-- source-sha256: 1b4ad0ac1e45c6884ab1e1323c9edbdedbd687b34b9860f882559ac0f1917420
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- 私有 O20 Q30 编码，不读取业务行或改变状态。
-- 参数为固定原生关系值、事件时点与完整前像预算；返回含 NUL 域的 bytea。
-- 形状或预算不符仅报固定 22023，原生类型或引擎错误保留原分类。
CREATE FUNCTION dayu_platform._encode_staged_q30_dispatch_v1(
    p_inv dayu_platform.agent_research_invocations,
    p_occurred_at pg_catalog.timestamptz,
    p_issued dayu_platform.agent_research_invocation_events,
    p_job dayu_platform.job_runs,
    p_attempt dayu_platform.job_attempts,
    p_historical_lease dayu_platform.job_leases,
    p_arc dayu_platform.agent_run_correlations,
    p_max_bytes pg_catalog.int8
) RETURNS pg_catalog.bytea
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path = pg_catalog, pg_temp
SET row_security = on
SET TimeZone = 'UTC'
AS $dispatch$
DECLARE
    v_domain CONSTANT bytea := pg_catalog.convert_to('DAYU_C9_INVOCATION_TRANSITION_EVENT_V1', 'UTF8')
        || pg_catalog.decode('00', 'hex');
    v_open CONSTANT text := '{"fields":[';
    v_close CONSTANT text := '],"record":"CORRELATION_CAPTURE"}],"tag":"DISPATCH_CONSUMED_V1"}}],'
        || '"schema_name":"investment.invocation-transition-event","schema_version":1}';
    v_invalid CONSTANT text := 'STAGED_Q30_DISPATCH_INPUT_INVALID';
    v_fixed_bytes CONSTANT bigint := pg_catalog.octet_length(v_domain)
        + pg_catalog.octet_length(v_open) + pg_catalog.octet_length(v_close);
    v_remaining bigint;
    v_field record;
    v_prefix text;
    v_bound bigint;
    v_scalar text;
    v_prefixes text[];
    v_nulls boolean[];
    v_fragments text[];
    v_index integer;
    v_raw bytea;
BEGIN
    IF p_max_bytes IS NULL OR p_max_bytes <= 0
       OR p_inv IS NOT DISTINCT FROM NULL::dayu_platform.agent_research_invocations
       OR p_issued IS NOT DISTINCT FROM NULL::dayu_platform.agent_research_invocation_events
       OR p_job IS NOT DISTINCT FROM NULL::dayu_platform.job_runs
       OR p_attempt IS NOT DISTINCT FROM NULL::dayu_platform.job_attempts
       OR p_historical_lease IS NOT DISTINCT FROM NULL::dayu_platform.job_leases
       OR p_arc IS NOT DISTINCT FROM NULL::dayu_platform.agent_run_correlations
       OR p_occurred_at IS NULL
       OR p_inv.start_dispatch_version IS DISTINCT FROM 0
       OR p_issued.event_ordinal IS DISTINCT FROM 1
       OR pg_catalog.getdatabaseencoding() <> 'UTF8'
    THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = v_invalid;
    END IF;
    v_remaining := p_max_bytes - v_fixed_bytes;
    IF v_remaining < 0 THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = v_invalid;
    END IF;

    -- 第一遍只收集固定字段的形状和源长度。只在物理长度有界时才核字符宽度。
    -- 任一单值长度来自 int4；升到 int8 后再做 Base64、引号和剩余预算算术。
    FOR v_field IN
        SELECT position, field_name, sql_type, nullable, lower_bytes, char_width
        FROM (VALUES
            -- 外层共同字段
            (1, 'tenant_id', 'uuid', false,
             CASE WHEN p_inv.tenant_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (2, 'invocation_id', 'uuid', false,
             CASE WHEN p_inv.invocation_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (3, 'invocation_version', 'bigint', false,
             CASE WHEN p_inv.invocation_version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (4, 'intent_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_inv.intent_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_inv.intent_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_inv.intent_sha256), 'UTF8')) ELSE 0 END),
            (5, 'event_ordinal', 'bigint', false,
             CASE WHEN 2::pg_catalog.int8 IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (6, 'event_kind', 'varchar(32)', false,
             pg_catalog.octet_length('DISPATCHED'::pg_catalog.text)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length('DISPATCHED'::pg_catalog.text) <= 128
                 THEN pg_catalog.char_length('DISPATCHED'::pg_catalog.text) ELSE 33 END),
            (7, 'occurred_at', 'timestamptz', false,
             CASE WHEN p_occurred_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (8, 'job_run_id', 'uuid', false,
             CASE WHEN p_inv.job_run_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (9, 'correlation_id', 'uuid', false,
             CASE WHEN p_inv.correlation_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (10, 'reserved_host_run_id', 'text', false,
             pg_catalog.octet_length(p_inv.reserved_host_run_id)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (11, 'original_invocation_attempt_id', 'uuid', false,
             CASE WHEN p_inv.original_invocation_attempt_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (12, 'original_invocation_attempt_fence', 'bigint', false,
             CASE WHEN p_inv.original_invocation_attempt_fence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (13, 'original_invocation_attempt_token_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_inv.original_invocation_attempt_token_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_inv.original_invocation_attempt_token_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_inv.original_invocation_attempt_token_sha256), 'UTF8')) ELSE 0 END),
            (14, 'send_authority_id', 'uuid', false,
             CASE WHEN p_inv.send_authority_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (15, 'send_authority_fence', 'bigint', false,
             CASE WHEN p_inv.send_authority_fence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (16, 'send_authority_issued_at', 'timestamptz', false,
             CASE WHEN p_inv.send_authority_issued_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (17, 'send_authority_expires_at', 'timestamptz', false,
             CASE WHEN p_inv.send_authority_expires_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (18, 'send_authority_request_fingerprint', 'char(64)', false,
             pg_catalog.octet_length(p_inv.send_authority_request_fingerprint)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_inv.send_authority_request_fingerprint) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_inv.send_authority_request_fingerprint), 'UTF8')) ELSE 0 END),
            (19, 'send_authority_fingerprint', 'char(64)', false,
             pg_catalog.octet_length(p_inv.send_authority_fingerprint)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_inv.send_authority_fingerprint) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_inv.send_authority_fingerprint), 'UTF8')) ELSE 0 END),
            (20, 'authority_sink_key_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_inv.authority_sink_key_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_inv.authority_sink_key_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_inv.authority_sink_key_sha256), 'UTF8')) ELSE 0 END),
            (21, 'start_dispatch_version', 'bigint', false,
             CASE WHEN p_inv.start_dispatch_version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            -- Q030_FULL
            (22, 'tenant_id', 'uuid', false,
             CASE WHEN p_issued.tenant_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (23, 'invocation_id', 'uuid', false,
             CASE WHEN p_issued.invocation_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (24, 'invocation_version', 'bigint', false,
             CASE WHEN p_issued.invocation_version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (25, 'intent_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_issued.intent_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_issued.intent_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_issued.intent_sha256), 'UTF8')) ELSE 0 END),
            (26, 'event_ordinal', 'bigint', false,
             CASE WHEN p_issued.event_ordinal IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (27, 'event_kind', 'varchar(32)', false,
             pg_catalog.octet_length(p_issued.event_kind)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_issued.event_kind) <= 128
                 THEN pg_catalog.char_length(p_issued.event_kind) ELSE 33 END),
            (28, 'event_bytes', 'bytea', false,
             ((pg_catalog.octet_length(p_issued.event_bytes)::pg_catalog.int8 + 2) / 3) * 4 + 2, NULL::pg_catalog.int4),
            (29, 'event_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_issued.event_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_issued.event_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_issued.event_sha256), 'UTF8')) ELSE 0 END),
            (30, 'occurred_at', 'timestamptz', false,
             CASE WHEN p_issued.occurred_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            -- JOB_RUN_FULL_CAPTURE
            (31, 'id', 'uuid', false,
             CASE WHEN p_job.id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (32, 'tenant_id', 'uuid', false,
             CASE WHEN p_job.tenant_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (33, 'definition_id', 'uuid', false,
             CASE WHEN p_job.definition_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (34, 'idempotency_key', 'text', false,
             pg_catalog.octet_length(p_job.idempotency_key)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (35, 'request_fingerprint', 'char(64)', false,
             pg_catalog.octet_length(p_job.request_fingerprint)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_job.request_fingerprint) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_job.request_fingerprint), 'UTF8')) ELSE 0 END),
            (36, 'payload_bytes', 'bytea', false,
             ((pg_catalog.octet_length(p_job.payload_bytes)::pg_catalog.int8 + 2) / 3) * 4 + 2, NULL::pg_catalog.int4),
            (37, 'payload_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_job.payload_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_job.payload_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_job.payload_sha256), 'UTF8')) ELSE 0 END),
            (38, 'state', 'text', false,
             pg_catalog.octet_length(p_job.state)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (39, 'available_at', 'timestamptz', false,
             CASE WHEN p_job.available_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (40, 'deadline_at', 'timestamptz', false,
             CASE WHEN p_job.deadline_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (41, 'current_attempt_number', 'integer', false,
             CASE WHEN p_job.current_attempt_number IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (42, 'next_event_sequence', 'bigint', false,
             CASE WHEN p_job.next_event_sequence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (43, 'cancel_requested_at', 'timestamptz', true,
             CASE WHEN p_job.cancel_requested_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (44, 'cancel_reason', 'text', true,
             pg_catalog.octet_length(p_job.cancel_reason)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (45, 'completed_at', 'timestamptz', true,
             CASE WHEN p_job.completed_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (46, 'safe_failure_code', 'text', true,
             pg_catalog.octet_length(p_job.safe_failure_code)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (47, 'created_at', 'timestamptz', false,
             CASE WHEN p_job.created_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (48, 'updated_at', 'timestamptz', false,
             CASE WHEN p_job.updated_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (49, 'version', 'integer', false,
             CASE WHEN p_job.version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            -- JOB_ATTEMPT_FULL_CAPTURE
            (50, 'id', 'uuid', false,
             CASE WHEN p_attempt.id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (51, 'tenant_id', 'uuid', false,
             CASE WHEN p_attempt.tenant_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (52, 'job_run_id', 'uuid', false,
             CASE WHEN p_attempt.job_run_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (53, 'attempt_number', 'integer', false,
             CASE WHEN p_attempt.attempt_number IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (54, 'worker_id', 'text', false,
             pg_catalog.octet_length(p_attempt.worker_id)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (55, 'state', 'text', false,
             pg_catalog.octet_length(p_attempt.state)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (56, 'fence', 'bigint', false,
             CASE WHEN p_attempt.fence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (57, 'lease_token_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_attempt.lease_token_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_attempt.lease_token_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_attempt.lease_token_sha256), 'UTF8')) ELSE 0 END),
            (58, 'claimed_at', 'timestamptz', false,
             CASE WHEN p_attempt.claimed_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (59, 'lease_expires_at', 'timestamptz', false,
             CASE WHEN p_attempt.lease_expires_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (60, 'last_heartbeat_at', 'timestamptz', true,
             CASE WHEN p_attempt.last_heartbeat_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (61, 'finished_at', 'timestamptz', true,
             CASE WHEN p_attempt.finished_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (62, 'safe_failure_code', 'text', true,
             pg_catalog.octet_length(p_attempt.safe_failure_code)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (63, 'created_at', 'timestamptz', false,
             CASE WHEN p_attempt.created_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (64, 'updated_at', 'timestamptz', false,
             CASE WHEN p_attempt.updated_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (65, 'version', 'integer', false,
             CASE WHEN p_attempt.version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            -- JOB_LEASE_FULL_CAPTURE
            (66, 'id', 'uuid', false,
             CASE WHEN p_historical_lease.id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (67, 'tenant_id', 'uuid', false,
             CASE WHEN p_historical_lease.tenant_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (68, 'job_run_id', 'uuid', false,
             CASE WHEN p_historical_lease.job_run_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (69, 'attempt_id', 'uuid', false,
             CASE WHEN p_historical_lease.attempt_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (70, 'fence', 'bigint', false,
             CASE WHEN p_historical_lease.fence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (71, 'token_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_historical_lease.token_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_historical_lease.token_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_historical_lease.token_sha256), 'UTF8')) ELSE 0 END),
            (72, 'acquired_at', 'timestamptz', false,
             CASE WHEN p_historical_lease.acquired_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (73, 'expires_at', 'timestamptz', false,
             CASE WHEN p_historical_lease.expires_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (74, 'released_at', 'timestamptz', true,
             CASE WHEN p_historical_lease.released_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (75, 'release_reason', 'text', true,
             pg_catalog.octet_length(p_historical_lease.release_reason)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (76, 'created_at', 'timestamptz', false,
             CASE WHEN p_historical_lease.created_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (77, 'updated_at', 'timestamptz', false,
             CASE WHEN p_historical_lease.updated_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (78, 'version', 'integer', false,
             CASE WHEN p_historical_lease.version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            -- CORRELATION_CAPTURE
            (79, 'id', 'uuid', false,
             CASE WHEN p_arc.id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (80, 'tenant_id', 'uuid', false,
             CASE WHEN p_arc.tenant_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (81, 'job_run_id', 'uuid', false,
             CASE WHEN p_arc.job_run_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (82, 'attempt_id', 'uuid', false,
             CASE WHEN p_arc.attempt_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (83, 'idempotency_key', 'text', false,
             pg_catalog.octet_length(p_arc.idempotency_key)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (84, 'reserved_host_run_id', 'text', false,
             pg_catalog.octet_length(p_arc.reserved_host_run_id)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (85, 'state', 'text', false,
             pg_catalog.octet_length(p_arc.state)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (86, 'observed_at', 'timestamptz', true,
             CASE WHEN p_arc.observed_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (87, 'created_at', 'timestamptz', false,
             CASE WHEN p_arc.created_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (88, 'updated_at', 'timestamptz', false,
             CASE WHEN p_arc.updated_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (89, 'version', 'integer', false,
             CASE WHEN p_arc.version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (90, 'original_invocation_attempt_id', 'uuid', false,
             CASE WHEN p_arc.original_invocation_attempt_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (91, 'original_invocation_attempt_fence', 'bigint', false,
             CASE WHEN p_arc.original_invocation_attempt_fence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (92, 'original_invocation_attempt_token_sha256', 'char(64)', false,
             pg_catalog.octet_length(p_arc.original_invocation_attempt_token_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_arc.original_invocation_attempt_token_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_arc.original_invocation_attempt_token_sha256), 'UTF8')) ELSE 0 END),
            (93, 'send_authority_id', 'uuid', true,
             CASE WHEN p_arc.send_authority_id IS NOT NULL THEN 38 END, NULL::pg_catalog.int4),
            (94, 'send_authority_fence', 'bigint', true,
             CASE WHEN p_arc.send_authority_fence IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (95, 'send_authority_issued_at', 'timestamptz', true,
             CASE WHEN p_arc.send_authority_issued_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (96, 'send_authority_expires_at', 'timestamptz', true,
             CASE WHEN p_arc.send_authority_expires_at IS NOT NULL THEN 3 END, NULL::pg_catalog.int4),
            (97, 'send_authority_request_fingerprint', 'char(64)', true,
             pg_catalog.octet_length(p_arc.send_authority_request_fingerprint)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_arc.send_authority_request_fingerprint) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_arc.send_authority_request_fingerprint), 'UTF8')) ELSE 0 END),
            (98, 'send_authority_state', 'text', false,
             pg_catalog.octet_length(p_arc.send_authority_state)::pg_catalog.int8 + 2, NULL::pg_catalog.int4),
            (99, 'send_authority_fingerprint', 'char(64)', true,
             pg_catalog.octet_length(p_arc.send_authority_fingerprint)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_arc.send_authority_fingerprint) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_arc.send_authority_fingerprint), 'UTF8')) ELSE 0 END),
            (100, 'sink_key_sha256', 'char(64)', true,
             pg_catalog.octet_length(p_arc.sink_key_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_arc.sink_key_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_arc.sink_key_sha256), 'UTF8')) ELSE 0 END),
            (101, 'start_dispatch_version', 'bigint', false,
             CASE WHEN p_arc.start_dispatch_version IS NOT NULL THEN 1 END, NULL::pg_catalog.int4),
            (102, 'invocation_authority_slot_active', 'boolean', false,
             CASE WHEN p_arc.invocation_authority_slot_active IS NOT NULL THEN CASE WHEN p_arc.invocation_authority_slot_active THEN 4 ELSE 5 END END, NULL::pg_catalog.int4),
            (103, 'invocation_authority_slot_fingerprint', 'char(64)', true,
             pg_catalog.octet_length(p_arc.invocation_authority_slot_fingerprint)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_arc.invocation_authority_slot_fingerprint) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_arc.invocation_authority_slot_fingerprint), 'UTF8')) ELSE 0 END),
            (104, 'last_observation_sha256', 'char(64)', true,
             pg_catalog.octet_length(p_arc.last_observation_sha256)::pg_catalog.int8 + 2, CASE WHEN pg_catalog.octet_length(p_arc.last_observation_sha256) BETWEEN 64 AND 256
                 THEN pg_catalog.char_length(pg_catalog.convert_from(pg_catalog.bpcharsend(p_arc.last_observation_sha256), 'UTF8')) ELSE 0 END)
        ) AS field(position, field_name, sql_type, nullable, lower_bytes, char_width)
        ORDER BY position
    LOOP
        IF (v_field.lower_bytes IS NULL AND NOT v_field.nullable)
           OR (v_field.lower_bytes IS NOT NULL AND (
               (v_field.sql_type = 'char(64)' AND v_field.char_width <> 64)
               OR (v_field.sql_type = 'varchar(32)' AND v_field.char_width > 32)
           ))
        THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = v_invalid;
        END IF;

        v_prefix := CASE v_field.position
            WHEN 1 THEN ''
            WHEN 22 THEN ',{"name":"source","sql_type":"record:investment.invocation-transition-source:v1",'
                || '"value":{"records":[{"fields":['
            WHEN 31 THEN '],"record":"Q030_FULL"},{"fields":['
            WHEN 50 THEN '],"record":"JOB_RUN_FULL_CAPTURE"},{"fields":['
            WHEN 66 THEN '],"record":"JOB_ATTEMPT_FULL_CAPTURE"},{"fields":['
            WHEN 79 THEN '],"record":"JOB_LEASE_FULL_CAPTURE"},{"fields":['
            ELSE ','
        END || '{"name":"' || v_field.field_name || '","sql_type":"' || v_field.sql_type || '","value":';
        v_bound := pg_catalog.octet_length(v_prefix) + COALESCE(v_field.lower_bytes, 4) + 1;
        IF v_bound > v_remaining THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = v_invalid;
        END IF;
        v_remaining := v_remaining - v_bound;
        v_prefixes[v_field.position] := v_prefix;
        v_nulls[v_field.position] := v_field.lower_bytes IS NULL;
    END LOOP;

    -- 第二遍才将原生值转成 scalar。超过剩余预算即停，再一次拼接有序片段。
    v_remaining := p_max_bytes - v_fixed_bytes;
    FOR v_index IN 1..pg_catalog.cardinality(v_prefixes) LOOP
        IF v_nulls[v_index] THEN
            v_scalar := 'null';
        ELSE
            v_scalar := CASE v_index
                -- 外层共同字段
                WHEN 1 THEN dayu_platform.knowledge_text_json_v1(p_inv.tenant_id::pg_catalog.text)
                WHEN 2 THEN dayu_platform.knowledge_text_json_v1(p_inv.invocation_id::pg_catalog.text)
                WHEN 3 THEN dayu_platform.knowledge_int8_json_v1(p_inv.invocation_version::pg_catalog.int8)
                WHEN 4 THEN dayu_platform.knowledge_bpchar_json_v1(p_inv.intent_sha256)
                WHEN 5 THEN dayu_platform.knowledge_int8_json_v1(2::pg_catalog.int8::pg_catalog.int8)
                WHEN 6 THEN dayu_platform.knowledge_text_json_v1('DISPATCHED'::pg_catalog.text::pg_catalog.text)
                WHEN 7 THEN dayu_platform.knowledge_timestamp_json_v1(p_occurred_at)
                WHEN 8 THEN dayu_platform.knowledge_text_json_v1(p_inv.job_run_id::pg_catalog.text)
                WHEN 9 THEN dayu_platform.knowledge_text_json_v1(p_inv.correlation_id::pg_catalog.text)
                WHEN 10 THEN dayu_platform.knowledge_text_json_v1(p_inv.reserved_host_run_id)
                WHEN 11 THEN dayu_platform.knowledge_text_json_v1(p_inv.original_invocation_attempt_id::pg_catalog.text)
                WHEN 12 THEN dayu_platform.knowledge_int8_json_v1(p_inv.original_invocation_attempt_fence::pg_catalog.int8)
                WHEN 13 THEN dayu_platform.knowledge_bpchar_json_v1(p_inv.original_invocation_attempt_token_sha256)
                WHEN 14 THEN dayu_platform.knowledge_text_json_v1(p_inv.send_authority_id::pg_catalog.text)
                WHEN 15 THEN dayu_platform.knowledge_int8_json_v1(p_inv.send_authority_fence::pg_catalog.int8)
                WHEN 16 THEN dayu_platform.knowledge_timestamp_json_v1(p_inv.send_authority_issued_at)
                WHEN 17 THEN dayu_platform.knowledge_timestamp_json_v1(p_inv.send_authority_expires_at)
                WHEN 18 THEN dayu_platform.knowledge_bpchar_json_v1(p_inv.send_authority_request_fingerprint)
                WHEN 19 THEN dayu_platform.knowledge_bpchar_json_v1(p_inv.send_authority_fingerprint)
                WHEN 20 THEN dayu_platform.knowledge_bpchar_json_v1(p_inv.authority_sink_key_sha256)
                WHEN 21 THEN dayu_platform.knowledge_int8_json_v1(p_inv.start_dispatch_version::pg_catalog.int8)
                -- Q030_FULL
                WHEN 22 THEN dayu_platform.knowledge_text_json_v1(p_issued.tenant_id::pg_catalog.text)
                WHEN 23 THEN dayu_platform.knowledge_text_json_v1(p_issued.invocation_id::pg_catalog.text)
                WHEN 24 THEN dayu_platform.knowledge_int8_json_v1(p_issued.invocation_version::pg_catalog.int8)
                WHEN 25 THEN dayu_platform.knowledge_bpchar_json_v1(p_issued.intent_sha256)
                WHEN 26 THEN dayu_platform.knowledge_int8_json_v1(p_issued.event_ordinal::pg_catalog.int8)
                WHEN 27 THEN dayu_platform.knowledge_text_json_v1(p_issued.event_kind::pg_catalog.text)
                WHEN 28 THEN dayu_platform.knowledge_bytea_json_v1(p_issued.event_bytes)
                WHEN 29 THEN dayu_platform.knowledge_bpchar_json_v1(p_issued.event_sha256)
                WHEN 30 THEN dayu_platform.knowledge_timestamp_json_v1(p_issued.occurred_at)
                -- JOB_RUN_FULL_CAPTURE
                WHEN 31 THEN dayu_platform.knowledge_text_json_v1(p_job.id::pg_catalog.text)
                WHEN 32 THEN dayu_platform.knowledge_text_json_v1(p_job.tenant_id::pg_catalog.text)
                WHEN 33 THEN dayu_platform.knowledge_text_json_v1(p_job.definition_id::pg_catalog.text)
                WHEN 34 THEN dayu_platform.knowledge_text_json_v1(p_job.idempotency_key)
                WHEN 35 THEN dayu_platform.knowledge_bpchar_json_v1(p_job.request_fingerprint)
                WHEN 36 THEN dayu_platform.knowledge_bytea_json_v1(p_job.payload_bytes)
                WHEN 37 THEN dayu_platform.knowledge_bpchar_json_v1(p_job.payload_sha256)
                WHEN 38 THEN dayu_platform.knowledge_text_json_v1(p_job.state)
                WHEN 39 THEN dayu_platform.knowledge_timestamp_json_v1(p_job.available_at)
                WHEN 40 THEN dayu_platform.knowledge_timestamp_json_v1(p_job.deadline_at)
                WHEN 41 THEN dayu_platform.knowledge_int4_json_v1(p_job.current_attempt_number)
                WHEN 42 THEN dayu_platform.knowledge_int8_json_v1(p_job.next_event_sequence::pg_catalog.int8)
                WHEN 43 THEN dayu_platform.knowledge_timestamp_json_v1(p_job.cancel_requested_at)
                WHEN 44 THEN dayu_platform.knowledge_text_json_v1(p_job.cancel_reason)
                WHEN 45 THEN dayu_platform.knowledge_timestamp_json_v1(p_job.completed_at)
                WHEN 46 THEN dayu_platform.knowledge_text_json_v1(p_job.safe_failure_code)
                WHEN 47 THEN dayu_platform.knowledge_timestamp_json_v1(p_job.created_at)
                WHEN 48 THEN dayu_platform.knowledge_timestamp_json_v1(p_job.updated_at)
                WHEN 49 THEN dayu_platform.knowledge_int4_json_v1(p_job.version)
                -- JOB_ATTEMPT_FULL_CAPTURE
                WHEN 50 THEN dayu_platform.knowledge_text_json_v1(p_attempt.id::pg_catalog.text)
                WHEN 51 THEN dayu_platform.knowledge_text_json_v1(p_attempt.tenant_id::pg_catalog.text)
                WHEN 52 THEN dayu_platform.knowledge_text_json_v1(p_attempt.job_run_id::pg_catalog.text)
                WHEN 53 THEN dayu_platform.knowledge_int4_json_v1(p_attempt.attempt_number)
                WHEN 54 THEN dayu_platform.knowledge_text_json_v1(p_attempt.worker_id)
                WHEN 55 THEN dayu_platform.knowledge_text_json_v1(p_attempt.state)
                WHEN 56 THEN dayu_platform.knowledge_int8_json_v1(p_attempt.fence::pg_catalog.int8)
                WHEN 57 THEN dayu_platform.knowledge_bpchar_json_v1(p_attempt.lease_token_sha256)
                WHEN 58 THEN dayu_platform.knowledge_timestamp_json_v1(p_attempt.claimed_at)
                WHEN 59 THEN dayu_platform.knowledge_timestamp_json_v1(p_attempt.lease_expires_at)
                WHEN 60 THEN dayu_platform.knowledge_timestamp_json_v1(p_attempt.last_heartbeat_at)
                WHEN 61 THEN dayu_platform.knowledge_timestamp_json_v1(p_attempt.finished_at)
                WHEN 62 THEN dayu_platform.knowledge_text_json_v1(p_attempt.safe_failure_code)
                WHEN 63 THEN dayu_platform.knowledge_timestamp_json_v1(p_attempt.created_at)
                WHEN 64 THEN dayu_platform.knowledge_timestamp_json_v1(p_attempt.updated_at)
                WHEN 65 THEN dayu_platform.knowledge_int4_json_v1(p_attempt.version)
                -- JOB_LEASE_FULL_CAPTURE
                WHEN 66 THEN dayu_platform.knowledge_text_json_v1(p_historical_lease.id::pg_catalog.text)
                WHEN 67 THEN dayu_platform.knowledge_text_json_v1(p_historical_lease.tenant_id::pg_catalog.text)
                WHEN 68 THEN dayu_platform.knowledge_text_json_v1(p_historical_lease.job_run_id::pg_catalog.text)
                WHEN 69 THEN dayu_platform.knowledge_text_json_v1(p_historical_lease.attempt_id::pg_catalog.text)
                WHEN 70 THEN dayu_platform.knowledge_int8_json_v1(p_historical_lease.fence::pg_catalog.int8)
                WHEN 71 THEN dayu_platform.knowledge_bpchar_json_v1(p_historical_lease.token_sha256)
                WHEN 72 THEN dayu_platform.knowledge_timestamp_json_v1(p_historical_lease.acquired_at)
                WHEN 73 THEN dayu_platform.knowledge_timestamp_json_v1(p_historical_lease.expires_at)
                WHEN 74 THEN dayu_platform.knowledge_timestamp_json_v1(p_historical_lease.released_at)
                WHEN 75 THEN dayu_platform.knowledge_text_json_v1(p_historical_lease.release_reason)
                WHEN 76 THEN dayu_platform.knowledge_timestamp_json_v1(p_historical_lease.created_at)
                WHEN 77 THEN dayu_platform.knowledge_timestamp_json_v1(p_historical_lease.updated_at)
                WHEN 78 THEN dayu_platform.knowledge_int4_json_v1(p_historical_lease.version)
                -- CORRELATION_CAPTURE
                WHEN 79 THEN dayu_platform.knowledge_text_json_v1(p_arc.id::pg_catalog.text)
                WHEN 80 THEN dayu_platform.knowledge_text_json_v1(p_arc.tenant_id::pg_catalog.text)
                WHEN 81 THEN dayu_platform.knowledge_text_json_v1(p_arc.job_run_id::pg_catalog.text)
                WHEN 82 THEN dayu_platform.knowledge_text_json_v1(p_arc.attempt_id::pg_catalog.text)
                WHEN 83 THEN dayu_platform.knowledge_text_json_v1(p_arc.idempotency_key)
                WHEN 84 THEN dayu_platform.knowledge_text_json_v1(p_arc.reserved_host_run_id)
                WHEN 85 THEN dayu_platform.knowledge_text_json_v1(p_arc.state)
                WHEN 86 THEN dayu_platform.knowledge_timestamp_json_v1(p_arc.observed_at)
                WHEN 87 THEN dayu_platform.knowledge_timestamp_json_v1(p_arc.created_at)
                WHEN 88 THEN dayu_platform.knowledge_timestamp_json_v1(p_arc.updated_at)
                WHEN 89 THEN dayu_platform.knowledge_int4_json_v1(p_arc.version)
                WHEN 90 THEN dayu_platform.knowledge_text_json_v1(p_arc.original_invocation_attempt_id::pg_catalog.text)
                WHEN 91 THEN dayu_platform.knowledge_int8_json_v1(p_arc.original_invocation_attempt_fence::pg_catalog.int8)
                WHEN 92 THEN dayu_platform.knowledge_bpchar_json_v1(p_arc.original_invocation_attempt_token_sha256)
                WHEN 93 THEN dayu_platform.knowledge_text_json_v1(p_arc.send_authority_id::pg_catalog.text)
                WHEN 94 THEN dayu_platform.knowledge_int8_json_v1(p_arc.send_authority_fence::pg_catalog.int8)
                WHEN 95 THEN dayu_platform.knowledge_timestamp_json_v1(p_arc.send_authority_issued_at)
                WHEN 96 THEN dayu_platform.knowledge_timestamp_json_v1(p_arc.send_authority_expires_at)
                WHEN 97 THEN dayu_platform.knowledge_bpchar_json_v1(p_arc.send_authority_request_fingerprint)
                WHEN 98 THEN dayu_platform.knowledge_text_json_v1(p_arc.send_authority_state)
                WHEN 99 THEN dayu_platform.knowledge_bpchar_json_v1(p_arc.send_authority_fingerprint)
                WHEN 100 THEN dayu_platform.knowledge_bpchar_json_v1(p_arc.sink_key_sha256)
                WHEN 101 THEN dayu_platform.knowledge_int8_json_v1(p_arc.start_dispatch_version::pg_catalog.int8)
                WHEN 102 THEN p_arc.invocation_authority_slot_active::pg_catalog.text
                WHEN 103 THEN dayu_platform.knowledge_bpchar_json_v1(p_arc.invocation_authority_slot_fingerprint)
                WHEN 104 THEN dayu_platform.knowledge_bpchar_json_v1(p_arc.last_observation_sha256)
            END;
        END IF;
        v_prefix := v_prefixes[v_index];
        v_bound := pg_catalog.octet_length(v_prefix)::pg_catalog.int8 + pg_catalog.octet_length(v_scalar) + 1;
        IF v_bound > v_remaining THEN
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = v_invalid;
        END IF;
        v_remaining := v_remaining - v_bound;
        v_fragments[v_index] := v_prefix || v_scalar || '}';
    END LOOP;

    v_raw := v_domain || pg_catalog.convert_to(v_open || pg_catalog.array_to_string(v_fragments, '') || v_close, 'UTF8');
    IF pg_catalog.octet_length(v_raw)::pg_catalog.int8 <> p_max_bytes - v_remaining THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = v_invalid;
    END IF;
    RETURN v_raw;
END;
$dispatch$;

ALTER FUNCTION dayu_platform._encode_staged_q30_dispatch_v1(
    dayu_platform.agent_research_invocations, pg_catalog.timestamptz,
    dayu_platform.agent_research_invocation_events, dayu_platform.job_runs, dayu_platform.job_attempts,
    dayu_platform.job_leases, dayu_platform.agent_run_correlations, pg_catalog.int8
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._encode_staged_q30_dispatch_v1(
    dayu_platform.agent_research_invocations, pg_catalog.timestamptz,
    dayu_platform.agent_research_invocation_events, dayu_platform.job_runs, dayu_platform.job_attempts,
    dayu_platform.job_leases, dayu_platform.agent_run_correlations, pg_catalog.int8
) FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
