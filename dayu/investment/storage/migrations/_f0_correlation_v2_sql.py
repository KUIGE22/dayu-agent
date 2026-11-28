"""封存 B1 的四个函数定义与对应权限切换。"""

# literal-functions.sql SHA-256 fd2fbe370abe722bf3923508c1d13b0667255bafd0c26e9a4dbb266b5f914e4d
# planned-owner-acl.sql SHA-256 55ec3c072159f1c4a544f71e4aeaae19f798c312ee943b7e7f7eb45f68d60e49
_CREATE = (
    """CREATE FUNCTION dayu_platform.reserve_agent_run_correlation_v2(
  p_tenant_id uuid,p_job_run_id uuid,p_attempt_id uuid,
  p_fence bigint,p_token_sha256 text
) RETURNS TABLE(correlation dayu_platform.agent_run_correlations,result_kind text,transaction_now timestamptz,database_now timestamptz)
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform
SET row_security=on
AS $function$
DECLARE

  v_context_tenant pg_catalog.uuid;
  v_error pg_catalog.text;
  v_rows dayu_platform.agent_run_correlations[];
  v_corr dayu_platform.agent_run_correlations;
  v_sqlstate pg_catalog.text;
  v_message pg_catalog.text;

  v_root record;
  v_job record;
  v_attempt record;
  v_lease record;
  v_count pg_catalog.int8;
  v_current_count pg_catalog.int8;
  v_current_id pg_catalog.uuid;
  v_current_fence pg_catalog.int8;
  v_current_token pg_catalog.text;
  v_current_state pg_catalog.text;
  v_current_expiry pg_catalog.timestamptz;

  v_active_count pg_catalog.int8; v_exact_count pg_catalog.int8;
  v_exact dayu_platform.agent_run_correlations;
  v_expected dayu_platform.agent_run_correlations; v_written dayu_platform.agent_run_correlations;
  v_lease_count pg_catalog.int8; v_live_lease_count pg_catalog.int8;
  v_t pg_catalog.timestamptz; v_now pg_catalog.timestamptz;

BEGIN
  IF (p_tenant_id IS NOT NULL AND p_job_run_id IS NOT NULL AND p_attempt_id IS NOT NULL AND p_fence BETWEEN 1 AND 9223372036854775807 AND (p_token_sha256 IS NOT NULL AND pg_catalog.octet_length(p_token_sha256::pg_catalog.text)=64 AND p_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_INPUT_INVALID';
  END IF;

  BEGIN
    v_context_tenant := CAST(NULLIF(pg_catalog.current_setting('app.tenant_id',true),'') AS pg_catalog.uuid);
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END;
  IF v_context_tenant IS NULL OR v_context_tenant IS DISTINCT FROM p_tenant_id THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;

  -- root -> job -> current attempt -> historical attempts -> leases -> all correlations。
  -- Caller 必须已按同序取得 root；迟补 root 不修复已有逆序锁。
  v_count:=0;
  FOR v_root IN SELECT o.id FROM dayu_platform.organizations AS o
      WHERE o.id=p_tenant_id FOR KEY SHARE OF o LOOP
    v_count:=v_count+1;
  END LOOP;
  IF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;
  v_count:=0;
  FOR v_job IN
    SELECT j.id,j.tenant_id,j.idempotency_key,j.state,j.deadline_at,
           j.current_attempt_number,j.cancel_requested_at
    FROM dayu_platform.job_runs AS j
    WHERE j.tenant_id=p_tenant_id AND j.id=p_job_run_id FOR UPDATE OF j
  LOOP
    v_count:=v_count+1;
  END LOOP;
  IF v_count=0 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_NOT_FOUND';
  ELSIF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  v_current_count:=0; v_current_id:=NULL;
  FOR v_attempt IN
    SELECT a.id,a.tenant_id,a.job_run_id,a.attempt_number,a.state,a.fence,
           a.lease_token_sha256,a.lease_expires_at
    FROM dayu_platform.job_attempts AS a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.attempt_number=v_job.current_attempt_number
    ORDER BY a.id FOR UPDATE OF a
  LOOP
    v_current_count:=v_current_count+1;
    v_current_id:=v_attempt.id; v_current_fence:=v_attempt.fence;
    v_current_token:=v_attempt.lease_token_sha256::pg_catalog.text;
    v_current_state:=v_attempt.state; v_current_expiry:=v_attempt.lease_expires_at;
  END LOOP;
  IF v_current_count>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  FOR v_attempt IN
    SELECT a.id,a.tenant_id,a.job_run_id,a.attempt_number,a.state,a.fence,
           a.lease_token_sha256,a.lease_expires_at
    FROM dayu_platform.job_attempts AS a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.id IS DISTINCT FROM v_current_id
    ORDER BY a.id FOR UPDATE OF a
  LOOP NULL; END LOOP;
  FOR v_lease IN
    SELECT l.id,l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256,
           l.acquired_at,l.expires_at,l.released_at,l.release_reason
    FROM dayu_platform.job_leases AS l
    WHERE l.tenant_id=p_tenant_id AND l.job_run_id=p_job_run_id
    ORDER BY l.attempt_id,l.fence,l.id FOR UPDATE OF l
  LOOP NULL; END LOOP;
  FOR v_corr IN
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
    ORDER BY c.created_at,c.id FOR UPDATE OF c
  LOOP NULL; END LOOP;

  -- 全部 relation data/parents/flags/return rows 共享这一条 SQL 的 snapshot。
  WITH selected_jobs AS MATERIALIZED (
    SELECT DISTINCT c.job_run_id
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
  ), history AS MATERIALIZED (
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint,
      pg_catalog.count(*) FILTER (WHERE c.invocation_authority_slot_active IS TRUE)
        OVER (PARTITION BY c.tenant_id,c.job_run_id) AS active_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.attempt_id) AS attempt_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.id) AS id_count
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
      AND EXISTS (SELECT 1 FROM selected_jobs AS sj
                  WHERE sj.job_run_id IS NOT DISTINCT FROM c.job_run_id)
  ), checked AS MATERIALIZED (
    SELECT h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint, h.active_count,
      (h.id IS NOT NULL AND h.tenant_id IS NOT NULL AND h.job_run_id IS NOT NULL AND h.attempt_id IS NOT NULL AND h.idempotency_key IS NOT NULL AND h.reserved_host_run_id IS NOT NULL AND h.state IS NOT NULL AND h.created_at IS NOT NULL AND h.updated_at IS NOT NULL AND h.version IS NOT NULL AND h.original_invocation_attempt_id IS NOT NULL AND h.original_invocation_attempt_fence IS NOT NULL AND h.original_invocation_attempt_token_sha256 IS NOT NULL AND h.send_authority_state IS NOT NULL AND h.start_dispatch_version IS NOT NULL AND h.invocation_authority_slot_active IS NOT NULL
      AND h.tenant_id=p_tenant_id
      AND h.attempt_id=h.original_invocation_attempt_id
      AND h.idempotency_key COLLATE pg_catalog."C"<>'' AND h.idempotency_key COLLATE pg_catalog."C"=pg_catalog.btrim(h.idempotency_key,
        U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D\\001E\\001F\\0020\\0085\\00A0\\1680\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000')
      AND h.reserved_host_run_id COLLATE pg_catalog."C"='run_'||pg_catalog.replace(h.attempt_id::pg_catalog.text,'-','')
      AND h.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running','host_succeeded','host_failed','host_cancelled','host_unsettled')
      AND ((h.observed_at IS NULL)=(h.last_observation_sha256 IS NULL))
      AND (h.created_at IS NOT NULL AND pg_catalog.isfinite(h.created_at) AND h.created_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.created_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (h.updated_at IS NOT NULL AND pg_catalog.isfinite(h.updated_at) AND h.updated_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.updated_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
      AND (h.observed_at IS NULL OR (h.observed_at IS NOT NULL AND pg_catalog.isfinite(h.observed_at) AND h.observed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.observed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND h.version BETWEEN 1 AND 2147483647
      AND h.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
      AND (h.original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(h.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND h.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
      AND (h.last_observation_sha256 IS NULL OR (h.last_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(h.last_observation_sha256::pg_catalog.text)=64 AND h.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_request_fingerprint IS NULL OR (h.send_authority_request_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_request_fingerprint::pg_catalog.text)=64 AND h.send_authority_request_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_fingerprint IS NULL OR (h.send_authority_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_fingerprint::pg_catalog.text)=64 AND h.send_authority_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.sink_key_sha256 IS NULL OR (h.sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(h.sink_key_sha256::pg_catalog.text)=64 AND h.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.invocation_authority_slot_fingerprint IS NULL OR (h.invocation_authority_slot_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.invocation_authority_slot_fingerprint::pg_catalog.text)=64 AND h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY')
      AND ((h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND h.send_authority_id IS NULL AND h.send_authority_fence IS NULL AND h.send_authority_issued_at IS NULL AND h.send_authority_expires_at IS NULL AND h.send_authority_request_fingerprint IS NULL AND h.send_authority_fingerprint IS NULL AND h.sink_key_sha256 IS NULL)
        OR (h.send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND h.send_authority_id IS NOT NULL AND h.send_authority_fence IS NOT NULL AND h.send_authority_issued_at IS NOT NULL AND h.send_authority_expires_at IS NOT NULL AND h.send_authority_request_fingerprint IS NOT NULL AND h.send_authority_fingerprint IS NOT NULL AND h.sink_key_sha256 IS NOT NULL))
      AND (h.send_authority_fence IS NULL OR h.send_authority_fence BETWEEN 1 AND 9223372036854775807)
      AND (h.send_authority_issued_at IS NULL OR (h.send_authority_issued_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_issued_at) AND h.send_authority_issued_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_issued_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR (h.send_authority_expires_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_expires_at) AND h.send_authority_expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR h.send_authority_expires_at>h.send_authority_issued_at)
      AND h.start_dispatch_version=0
      AND (h.invocation_authority_slot_active=(h.invocation_authority_slot_fingerprint IS NOT NULL))
      AND (NOT h.invocation_authority_slot_active OR h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C"=
        pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(h.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(h.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || h.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(h.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || h.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(h.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(h.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex'))
      AND (h.send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR h.invocation_authority_slot_active IS FALSE)
      AND h.attempt_count=1 AND h.id_count=1
      AND jp.parent_count=1 AND jp.exact_count=1
      AND ap.parent_count=1 AND ap.exact_count=1
      AND lp.parent_count=1 AND lp.exact_count=1
      ) IS TRUE AS row_ok,
      (TRUE) IS TRUE AS selected_for_return
    FROM history AS h
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE j.idempotency_key COLLATE pg_catalog."C"=h.idempotency_key) AS exact_count
      FROM dayu_platform.job_runs AS j
      WHERE j.tenant_id=h.tenant_id AND j.id=h.job_run_id
    ) AS jp
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE a.job_run_id=h.job_run_id
          AND a.id=h.original_invocation_attempt_id
          AND a.fence=h.original_invocation_attempt_fence
          AND a.lease_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text)
          AS exact_count
      FROM dayu_platform.job_attempts AS a
      WHERE a.tenant_id=h.tenant_id AND a.id=h.attempt_id
    ) AS ap
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE l.job_run_id=h.job_run_id
          AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text
          AND (l.token_sha256 IS NOT NULL AND pg_catalog.octet_length(l.token_sha256::pg_catalog.text)=64 AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
          AND (l.acquired_at IS NOT NULL AND pg_catalog.isfinite(l.acquired_at) AND l.acquired_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.acquired_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (l.expires_at IS NOT NULL AND pg_catalog.isfinite(l.expires_at) AND l.expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
          AND l.expires_at>l.acquired_at
          AND ((l.released_at IS NULL)=(l.release_reason IS NULL))
          AND (l.released_at IS NULL OR ((l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.released_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
            AND l.released_at>=l.acquired_at
            AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS exact_count
      FROM dayu_platform.job_leases AS l
      WHERE l.tenant_id=h.tenant_id AND l.attempt_id=h.original_invocation_attempt_id
        AND l.fence=h.original_invocation_attempt_fence
    ) AS lp
  )
  SELECT CASE
      WHEN pg_catalog.bool_or(h.active_count>=2) THEN 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS'
      WHEN pg_catalog.bool_or(h.row_ok IS NOT TRUE) THEN 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID'
      ELSE NULL END,
    COALESCE(pg_catalog.array_agg(ROW(h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint)::dayu_platform.agent_run_correlations ORDER BY h.created_at,h.id)
      FILTER (WHERE h.selected_for_return),ARRAY[]::dayu_platform.agent_run_correlations[])
  INTO v_error,v_rows
  FROM checked AS h;
  IF v_error IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;

  v_active_count:=0; v_exact_count:=0;
  FOREACH v_corr IN ARRAY v_rows LOOP
    IF v_corr.invocation_authority_slot_active IS TRUE THEN v_active_count:=v_active_count+1; END IF;
    IF v_corr.original_invocation_attempt_id=p_attempt_id
       AND v_corr.original_invocation_attempt_fence=p_fence
       AND v_corr.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=p_token_sha256 THEN
      v_exact_count:=v_exact_count+1; v_exact:=v_corr;
    END IF;
  END LOOP;
  IF v_exact_count>=2 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  ELSIF v_exact_count=1 THEN
    correlation:=v_exact; result_kind:='EXACT_REPLAY';
    transaction_now:=NULL; database_now:=NULL; RETURN NEXT; RETURN;
  END IF;
  IF v_active_count=1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY';
  ELSIF pg_catalog.cardinality(v_rows)>0 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND';
  END IF;
  IF (v_current_count=1 AND v_current_id=p_attempt_id AND v_current_fence=p_fence AND v_current_token COLLATE pg_catalog."C"=p_token_sha256 AND v_current_state COLLATE pg_catalog."C"='leased') IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST';
  END IF;

  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (WHERE
      l.job_run_id=p_job_run_id AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=p_token_sha256
      AND l.released_at IS NULL AND l.release_reason IS NULL
      AND l.expires_at>l.acquired_at
      AND pg_catalog.isfinite(l.acquired_at) AND pg_catalog.isfinite(l.expires_at))
  INTO v_lease_count,v_live_lease_count
  FROM dayu_platform.job_leases AS l
  WHERE l.tenant_id=p_tenant_id AND l.attempt_id=p_attempt_id AND l.fence=p_fence;
  IF (v_lease_count=1 AND v_live_lease_count=1 AND v_job.state COLLATE pg_catalog."C" IN ('leased','cancel_requested')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST';
  END IF;
  IF (v_job.cancel_requested_at IS NULL) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_STATE_CONFLICT';
  END IF;
  IF ((v_current_expiry IS NOT NULL AND pg_catalog.isfinite(v_current_expiry) AND v_current_expiry >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND v_current_expiry <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (v_job.deadline_at IS NOT NULL AND pg_catalog.isfinite(v_job.deadline_at) AND v_job.deadline_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND v_job.deadline_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  v_t:=pg_catalog.transaction_timestamp(); v_now:=pg_catalog.clock_timestamp();
  IF (v_current_expiry>v_now) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST';
  END IF;
  IF (v_job.deadline_at>v_now) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_DEADLINE_EXCEEDED';
  END IF;

  -- 首 slot 准入/Agent activation 仍是外门 G2；此函数不推断 Host/provider absence。
  v_expected.id:=pg_catalog.gen_random_uuid();
  v_expected.tenant_id:=p_tenant_id; v_expected.job_run_id:=p_job_run_id;
  v_expected.attempt_id:=p_attempt_id; v_expected.idempotency_key:=v_job.idempotency_key;
  v_expected.reserved_host_run_id:='run_'||pg_catalog.replace(p_attempt_id::pg_catalog.text,'-','');
  v_expected.state:='reserved'; v_expected.observed_at:=NULL;
  v_expected.last_observation_sha256:=NULL; v_expected.created_at:=v_t;
  v_expected.updated_at:=v_t; v_expected.version:=1;
  v_expected.original_invocation_attempt_id:=p_attempt_id;
  v_expected.original_invocation_attempt_fence:=p_fence;
  v_expected.original_invocation_attempt_token_sha256:=v_current_token;
  v_expected.send_authority_id:=NULL; v_expected.send_authority_fence:=NULL;
  v_expected.send_authority_issued_at:=NULL; v_expected.send_authority_expires_at:=NULL;
  v_expected.send_authority_request_fingerprint:=NULL; v_expected.send_authority_state:='UNISSUED';
  v_expected.send_authority_fingerprint:=NULL; v_expected.sink_key_sha256:=NULL;
  v_expected.start_dispatch_version:=0; v_expected.invocation_authority_slot_active:=TRUE;
  v_expected.invocation_authority_slot_fingerprint:=pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(v_expected.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(v_expected.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || v_expected.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(v_expected.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || v_expected.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(v_expected.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(v_expected.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex');

  INSERT INTO dayu_platform.agent_run_correlations (id, tenant_id, job_run_id, attempt_id, idempotency_key, reserved_host_run_id, state, observed_at, last_observation_sha256, created_at, updated_at, version, original_invocation_attempt_id, original_invocation_attempt_fence, original_invocation_attempt_token_sha256, send_authority_id, send_authority_fence, send_authority_issued_at, send_authority_expires_at, send_authority_request_fingerprint, send_authority_state, send_authority_fingerprint, sink_key_sha256, start_dispatch_version, invocation_authority_slot_active, invocation_authority_slot_fingerprint)
  VALUES (v_expected.id, v_expected.tenant_id, v_expected.job_run_id, v_expected.attempt_id, v_expected.idempotency_key, v_expected.reserved_host_run_id, v_expected.state, v_expected.observed_at, v_expected.last_observation_sha256, v_expected.created_at, v_expected.updated_at, v_expected.version, v_expected.original_invocation_attempt_id, v_expected.original_invocation_attempt_fence, v_expected.original_invocation_attempt_token_sha256, v_expected.send_authority_id, v_expected.send_authority_fence, v_expected.send_authority_issued_at, v_expected.send_authority_expires_at, v_expected.send_authority_request_fingerprint, v_expected.send_authority_state, v_expected.send_authority_fingerprint, v_expected.sink_key_sha256, v_expected.start_dispatch_version, v_expected.invocation_authority_slot_active, v_expected.invocation_authority_slot_fingerprint)
  RETURNING agent_run_correlations.id,
        agent_run_correlations.tenant_id,
        agent_run_correlations.job_run_id,
        agent_run_correlations.attempt_id,
        agent_run_correlations.idempotency_key,
        agent_run_correlations.reserved_host_run_id,
        agent_run_correlations.state,
        agent_run_correlations.observed_at,
        agent_run_correlations.last_observation_sha256,
        agent_run_correlations.created_at,
        agent_run_correlations.updated_at,
        agent_run_correlations.version,
        agent_run_correlations.original_invocation_attempt_id,
        agent_run_correlations.original_invocation_attempt_fence,
        agent_run_correlations.original_invocation_attempt_token_sha256,
        agent_run_correlations.send_authority_id,
        agent_run_correlations.send_authority_fence,
        agent_run_correlations.send_authority_issued_at,
        agent_run_correlations.send_authority_expires_at,
        agent_run_correlations.send_authority_request_fingerprint,
        agent_run_correlations.send_authority_state,
        agent_run_correlations.send_authority_fingerprint,
        agent_run_correlations.sink_key_sha256,
        agent_run_correlations.start_dispatch_version,
        agent_run_correlations.invocation_authority_slot_active,
        agent_run_correlations.invocation_authority_slot_fingerprint INTO v_written;
  GET DIAGNOSTICS v_count=ROW_COUNT;
  IF (v_count=1 AND (v_written.id IS NOT DISTINCT FROM v_expected.id)
    AND (v_written.tenant_id IS NOT DISTINCT FROM v_expected.tenant_id)
    AND (v_written.job_run_id IS NOT DISTINCT FROM v_expected.job_run_id)
    AND (v_written.attempt_id IS NOT DISTINCT FROM v_expected.attempt_id)
    AND (pg_catalog.convert_to(v_written.idempotency_key::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.idempotency_key::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.reserved_host_run_id::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.reserved_host_run_id::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.state::pg_catalog.text,'UTF8'))
    AND (v_written.observed_at IS NOT DISTINCT FROM v_expected.observed_at)
    AND (pg_catalog.convert_to(v_written.last_observation_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.last_observation_sha256::pg_catalog.text,'UTF8'))
    AND (v_written.created_at IS NOT DISTINCT FROM v_expected.created_at)
    AND (v_written.updated_at IS NOT DISTINCT FROM v_expected.updated_at)
    AND (v_written.version IS NOT DISTINCT FROM v_expected.version)
    AND (v_written.original_invocation_attempt_id IS NOT DISTINCT FROM v_expected.original_invocation_attempt_id)
    AND (v_written.original_invocation_attempt_fence IS NOT DISTINCT FROM v_expected.original_invocation_attempt_fence)
    AND (pg_catalog.convert_to(v_written.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8'))
    AND (v_written.send_authority_id IS NOT DISTINCT FROM v_expected.send_authority_id)
    AND (v_written.send_authority_fence IS NOT DISTINCT FROM v_expected.send_authority_fence)
    AND (v_written.send_authority_issued_at IS NOT DISTINCT FROM v_expected.send_authority_issued_at)
    AND (v_written.send_authority_expires_at IS NOT DISTINCT FROM v_expected.send_authority_expires_at)
    AND (pg_catalog.convert_to(v_written.send_authority_request_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_request_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.send_authority_state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_state::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.send_authority_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.sink_key_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.sink_key_sha256::pg_catalog.text,'UTF8'))
    AND (v_written.start_dispatch_version IS NOT DISTINCT FROM v_expected.start_dispatch_version)
    AND (v_written.invocation_authority_slot_active IS NOT DISTINCT FROM v_expected.invocation_authority_slot_active)
    AND (pg_catalog.convert_to(v_written.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8'))) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;

  -- 全部 relation data/parents/flags/return rows 共享这一条 SQL 的 snapshot。
  WITH selected_jobs AS MATERIALIZED (
    SELECT DISTINCT c.job_run_id
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
  ), history AS MATERIALIZED (
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint,
      pg_catalog.count(*) FILTER (WHERE c.invocation_authority_slot_active IS TRUE)
        OVER (PARTITION BY c.tenant_id,c.job_run_id) AS active_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.attempt_id) AS attempt_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.id) AS id_count
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
      AND EXISTS (SELECT 1 FROM selected_jobs AS sj
                  WHERE sj.job_run_id IS NOT DISTINCT FROM c.job_run_id)
  ), checked AS MATERIALIZED (
    SELECT h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint, h.active_count,
      (h.id IS NOT NULL AND h.tenant_id IS NOT NULL AND h.job_run_id IS NOT NULL AND h.attempt_id IS NOT NULL AND h.idempotency_key IS NOT NULL AND h.reserved_host_run_id IS NOT NULL AND h.state IS NOT NULL AND h.created_at IS NOT NULL AND h.updated_at IS NOT NULL AND h.version IS NOT NULL AND h.original_invocation_attempt_id IS NOT NULL AND h.original_invocation_attempt_fence IS NOT NULL AND h.original_invocation_attempt_token_sha256 IS NOT NULL AND h.send_authority_state IS NOT NULL AND h.start_dispatch_version IS NOT NULL AND h.invocation_authority_slot_active IS NOT NULL
      AND h.tenant_id=p_tenant_id
      AND h.attempt_id=h.original_invocation_attempt_id
      AND h.idempotency_key COLLATE pg_catalog."C"<>'' AND h.idempotency_key COLLATE pg_catalog."C"=pg_catalog.btrim(h.idempotency_key,
        U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D\\001E\\001F\\0020\\0085\\00A0\\1680\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000')
      AND h.reserved_host_run_id COLLATE pg_catalog."C"='run_'||pg_catalog.replace(h.attempt_id::pg_catalog.text,'-','')
      AND h.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running','host_succeeded','host_failed','host_cancelled','host_unsettled')
      AND ((h.observed_at IS NULL)=(h.last_observation_sha256 IS NULL))
      AND (h.created_at IS NOT NULL AND pg_catalog.isfinite(h.created_at) AND h.created_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.created_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (h.updated_at IS NOT NULL AND pg_catalog.isfinite(h.updated_at) AND h.updated_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.updated_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
      AND (h.observed_at IS NULL OR (h.observed_at IS NOT NULL AND pg_catalog.isfinite(h.observed_at) AND h.observed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.observed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND h.version BETWEEN 1 AND 2147483647
      AND h.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
      AND (h.original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(h.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND h.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
      AND (h.last_observation_sha256 IS NULL OR (h.last_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(h.last_observation_sha256::pg_catalog.text)=64 AND h.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_request_fingerprint IS NULL OR (h.send_authority_request_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_request_fingerprint::pg_catalog.text)=64 AND h.send_authority_request_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_fingerprint IS NULL OR (h.send_authority_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_fingerprint::pg_catalog.text)=64 AND h.send_authority_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.sink_key_sha256 IS NULL OR (h.sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(h.sink_key_sha256::pg_catalog.text)=64 AND h.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.invocation_authority_slot_fingerprint IS NULL OR (h.invocation_authority_slot_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.invocation_authority_slot_fingerprint::pg_catalog.text)=64 AND h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY')
      AND ((h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND h.send_authority_id IS NULL AND h.send_authority_fence IS NULL AND h.send_authority_issued_at IS NULL AND h.send_authority_expires_at IS NULL AND h.send_authority_request_fingerprint IS NULL AND h.send_authority_fingerprint IS NULL AND h.sink_key_sha256 IS NULL)
        OR (h.send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND h.send_authority_id IS NOT NULL AND h.send_authority_fence IS NOT NULL AND h.send_authority_issued_at IS NOT NULL AND h.send_authority_expires_at IS NOT NULL AND h.send_authority_request_fingerprint IS NOT NULL AND h.send_authority_fingerprint IS NOT NULL AND h.sink_key_sha256 IS NOT NULL))
      AND (h.send_authority_fence IS NULL OR h.send_authority_fence BETWEEN 1 AND 9223372036854775807)
      AND (h.send_authority_issued_at IS NULL OR (h.send_authority_issued_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_issued_at) AND h.send_authority_issued_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_issued_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR (h.send_authority_expires_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_expires_at) AND h.send_authority_expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR h.send_authority_expires_at>h.send_authority_issued_at)
      AND h.start_dispatch_version=0
      AND (h.invocation_authority_slot_active=(h.invocation_authority_slot_fingerprint IS NOT NULL))
      AND (NOT h.invocation_authority_slot_active OR h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C"=
        pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(h.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(h.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || h.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(h.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || h.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(h.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(h.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex'))
      AND (h.send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR h.invocation_authority_slot_active IS FALSE)
      AND h.attempt_count=1 AND h.id_count=1
      AND jp.parent_count=1 AND jp.exact_count=1
      AND ap.parent_count=1 AND ap.exact_count=1
      AND lp.parent_count=1 AND lp.exact_count=1
      ) IS TRUE AS row_ok,
      (TRUE) IS TRUE AS selected_for_return
    FROM history AS h
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE j.idempotency_key COLLATE pg_catalog."C"=h.idempotency_key) AS exact_count
      FROM dayu_platform.job_runs AS j
      WHERE j.tenant_id=h.tenant_id AND j.id=h.job_run_id
    ) AS jp
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE a.job_run_id=h.job_run_id
          AND a.id=h.original_invocation_attempt_id
          AND a.fence=h.original_invocation_attempt_fence
          AND a.lease_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text)
          AS exact_count
      FROM dayu_platform.job_attempts AS a
      WHERE a.tenant_id=h.tenant_id AND a.id=h.attempt_id
    ) AS ap
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE l.job_run_id=h.job_run_id
          AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text
          AND (l.token_sha256 IS NOT NULL AND pg_catalog.octet_length(l.token_sha256::pg_catalog.text)=64 AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
          AND (l.acquired_at IS NOT NULL AND pg_catalog.isfinite(l.acquired_at) AND l.acquired_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.acquired_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (l.expires_at IS NOT NULL AND pg_catalog.isfinite(l.expires_at) AND l.expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
          AND l.expires_at>l.acquired_at
          AND ((l.released_at IS NULL)=(l.release_reason IS NULL))
          AND (l.released_at IS NULL OR ((l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.released_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
            AND l.released_at>=l.acquired_at
            AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS exact_count
      FROM dayu_platform.job_leases AS l
      WHERE l.tenant_id=h.tenant_id AND l.attempt_id=h.original_invocation_attempt_id
        AND l.fence=h.original_invocation_attempt_fence
    ) AS lp
  )
  SELECT CASE
      WHEN pg_catalog.bool_or(h.active_count>=2) THEN 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS'
      WHEN pg_catalog.bool_or(h.row_ok IS NOT TRUE) THEN 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID'
      ELSE NULL END,
    COALESCE(pg_catalog.array_agg(ROW(h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint)::dayu_platform.agent_run_correlations ORDER BY h.created_at,h.id)
      FILTER (WHERE h.selected_for_return),ARRAY[]::dayu_platform.agent_run_correlations[])
  INTO v_error,v_rows
  FROM checked AS h;
  IF v_error IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  IF (pg_catalog.cardinality(v_rows)=1) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  v_corr:=v_rows[1];
  IF ((v_corr.id IS NOT DISTINCT FROM v_expected.id)
    AND (v_corr.tenant_id IS NOT DISTINCT FROM v_expected.tenant_id)
    AND (v_corr.job_run_id IS NOT DISTINCT FROM v_expected.job_run_id)
    AND (v_corr.attempt_id IS NOT DISTINCT FROM v_expected.attempt_id)
    AND (pg_catalog.convert_to(v_corr.idempotency_key::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.idempotency_key::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_corr.reserved_host_run_id::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.reserved_host_run_id::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_corr.state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.state::pg_catalog.text,'UTF8'))
    AND (v_corr.observed_at IS NOT DISTINCT FROM v_expected.observed_at)
    AND (pg_catalog.convert_to(v_corr.last_observation_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.last_observation_sha256::pg_catalog.text,'UTF8'))
    AND (v_corr.created_at IS NOT DISTINCT FROM v_expected.created_at)
    AND (v_corr.updated_at IS NOT DISTINCT FROM v_expected.updated_at)
    AND (v_corr.version IS NOT DISTINCT FROM v_expected.version)
    AND (v_corr.original_invocation_attempt_id IS NOT DISTINCT FROM v_expected.original_invocation_attempt_id)
    AND (v_corr.original_invocation_attempt_fence IS NOT DISTINCT FROM v_expected.original_invocation_attempt_fence)
    AND (pg_catalog.convert_to(v_corr.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8'))
    AND (v_corr.send_authority_id IS NOT DISTINCT FROM v_expected.send_authority_id)
    AND (v_corr.send_authority_fence IS NOT DISTINCT FROM v_expected.send_authority_fence)
    AND (v_corr.send_authority_issued_at IS NOT DISTINCT FROM v_expected.send_authority_issued_at)
    AND (v_corr.send_authority_expires_at IS NOT DISTINCT FROM v_expected.send_authority_expires_at)
    AND (pg_catalog.convert_to(v_corr.send_authority_request_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_request_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_corr.send_authority_state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_state::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_corr.send_authority_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_corr.sink_key_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.sink_key_sha256::pg_catalog.text,'UTF8'))
    AND (v_corr.start_dispatch_version IS NOT DISTINCT FROM v_expected.start_dispatch_version)
    AND (v_corr.invocation_authority_slot_active IS NOT DISTINCT FROM v_expected.invocation_authority_slot_active)
    AND (pg_catalog.convert_to(v_corr.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8'))) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  correlation:=v_corr; result_kind:='CREATED'; transaction_now:=v_t; database_now:=v_now; RETURN NEXT; RETURN;


EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS v_sqlstate=RETURNED_SQLSTATE,v_message=MESSAGE_TEXT;
  -- 即使触发器抛 P0001，也只传播有限安全码；不传播 DETAIL/HINT/原异常。
  IF v_sqlstate='P0001' AND v_message COLLATE pg_catalog."C" IN ('JOB_NOT_FOUND','AGENT_CORRELATION_INPUT_INVALID','JOB_LEASE_LOST','JOB_STATE_CONFLICT','JOB_DEADLINE_EXCEEDED','AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH','AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID','AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS','AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY','AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND','AGENT_CORRELATION_CAS_MISMATCH','AGENT_CORRELATION_OBSERVATION_CONFLICT','AGENT_CORRELATION_VERSION_EXHAUSTED') THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_message,DETAIL='',HINT='';
  ELSIF pg_catalog.left(v_sqlstate,2)='23' THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID',DETAIL='',HINT='';
  ELSE
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_REPOSITORY_FAILURE',DETAIL='',HINT='';
  END IF;
END;

$function$;""",
    """CREATE FUNCTION dayu_platform.read_agent_run_correlation_v2(
  p_tenant_id uuid,p_job_run_id uuid,p_attempt_id uuid,p_correlation_id uuid
) RETURNS SETOF dayu_platform.agent_run_correlations
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform
SET row_security=on
AS $function$
DECLARE

  v_context_tenant pg_catalog.uuid;
  v_error pg_catalog.text;
  v_rows dayu_platform.agent_run_correlations[];
  v_corr dayu_platform.agent_run_correlations;
  v_sqlstate pg_catalog.text;
  v_message pg_catalog.text;

BEGIN
  IF (p_tenant_id IS NOT NULL) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_INPUT_INVALID';
  END IF;

  BEGIN
    v_context_tenant := CAST(NULLIF(pg_catalog.current_setting('app.tenant_id',true),'') AS pg_catalog.uuid);
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END;
  IF v_context_tenant IS NULL OR v_context_tenant IS DISTINCT FROM p_tenant_id THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;

  -- 全部 relation data/parents/flags/return rows 共享这一条 SQL 的 snapshot。
  WITH selected_jobs AS MATERIALIZED (
    SELECT DISTINCT c.job_run_id
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
       AND (p_job_run_id IS NULL OR c.job_run_id=p_job_run_id)
       AND (p_attempt_id IS NULL OR c.attempt_id=p_attempt_id)
       AND (p_correlation_id IS NULL OR c.id=p_correlation_id)
  ), history AS MATERIALIZED (
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint,
      pg_catalog.count(*) FILTER (WHERE c.invocation_authority_slot_active IS TRUE)
        OVER (PARTITION BY c.tenant_id,c.job_run_id) AS active_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.attempt_id) AS attempt_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.id) AS id_count
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
      AND EXISTS (SELECT 1 FROM selected_jobs AS sj
                  WHERE sj.job_run_id IS NOT DISTINCT FROM c.job_run_id)
  ), checked AS MATERIALIZED (
    SELECT h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint, h.active_count,
      (h.id IS NOT NULL AND h.tenant_id IS NOT NULL AND h.job_run_id IS NOT NULL AND h.attempt_id IS NOT NULL AND h.idempotency_key IS NOT NULL AND h.reserved_host_run_id IS NOT NULL AND h.state IS NOT NULL AND h.created_at IS NOT NULL AND h.updated_at IS NOT NULL AND h.version IS NOT NULL AND h.original_invocation_attempt_id IS NOT NULL AND h.original_invocation_attempt_fence IS NOT NULL AND h.original_invocation_attempt_token_sha256 IS NOT NULL AND h.send_authority_state IS NOT NULL AND h.start_dispatch_version IS NOT NULL AND h.invocation_authority_slot_active IS NOT NULL
      AND h.tenant_id=p_tenant_id
      AND h.attempt_id=h.original_invocation_attempt_id
      AND h.idempotency_key COLLATE pg_catalog."C"<>'' AND h.idempotency_key COLLATE pg_catalog."C"=pg_catalog.btrim(h.idempotency_key,
        U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D\\001E\\001F\\0020\\0085\\00A0\\1680\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000')
      AND h.reserved_host_run_id COLLATE pg_catalog."C"='run_'||pg_catalog.replace(h.attempt_id::pg_catalog.text,'-','')
      AND h.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running','host_succeeded','host_failed','host_cancelled','host_unsettled')
      AND ((h.observed_at IS NULL)=(h.last_observation_sha256 IS NULL))
      AND (h.created_at IS NOT NULL AND pg_catalog.isfinite(h.created_at) AND h.created_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.created_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (h.updated_at IS NOT NULL AND pg_catalog.isfinite(h.updated_at) AND h.updated_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.updated_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
      AND (h.observed_at IS NULL OR (h.observed_at IS NOT NULL AND pg_catalog.isfinite(h.observed_at) AND h.observed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.observed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND h.version BETWEEN 1 AND 2147483647
      AND h.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
      AND (h.original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(h.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND h.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
      AND (h.last_observation_sha256 IS NULL OR (h.last_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(h.last_observation_sha256::pg_catalog.text)=64 AND h.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_request_fingerprint IS NULL OR (h.send_authority_request_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_request_fingerprint::pg_catalog.text)=64 AND h.send_authority_request_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_fingerprint IS NULL OR (h.send_authority_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_fingerprint::pg_catalog.text)=64 AND h.send_authority_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.sink_key_sha256 IS NULL OR (h.sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(h.sink_key_sha256::pg_catalog.text)=64 AND h.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.invocation_authority_slot_fingerprint IS NULL OR (h.invocation_authority_slot_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.invocation_authority_slot_fingerprint::pg_catalog.text)=64 AND h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY')
      AND ((h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND h.send_authority_id IS NULL AND h.send_authority_fence IS NULL AND h.send_authority_issued_at IS NULL AND h.send_authority_expires_at IS NULL AND h.send_authority_request_fingerprint IS NULL AND h.send_authority_fingerprint IS NULL AND h.sink_key_sha256 IS NULL)
        OR (h.send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND h.send_authority_id IS NOT NULL AND h.send_authority_fence IS NOT NULL AND h.send_authority_issued_at IS NOT NULL AND h.send_authority_expires_at IS NOT NULL AND h.send_authority_request_fingerprint IS NOT NULL AND h.send_authority_fingerprint IS NOT NULL AND h.sink_key_sha256 IS NOT NULL))
      AND (h.send_authority_fence IS NULL OR h.send_authority_fence BETWEEN 1 AND 9223372036854775807)
      AND (h.send_authority_issued_at IS NULL OR (h.send_authority_issued_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_issued_at) AND h.send_authority_issued_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_issued_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR (h.send_authority_expires_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_expires_at) AND h.send_authority_expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR h.send_authority_expires_at>h.send_authority_issued_at)
      AND h.start_dispatch_version=0
      AND (h.invocation_authority_slot_active=(h.invocation_authority_slot_fingerprint IS NOT NULL))
      AND (NOT h.invocation_authority_slot_active OR h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C"=
        pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(h.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(h.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || h.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(h.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || h.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(h.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(h.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex'))
      AND (h.send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR h.invocation_authority_slot_active IS FALSE)
      AND h.attempt_count=1 AND h.id_count=1
      AND jp.parent_count=1 AND jp.exact_count=1
      AND ap.parent_count=1 AND ap.exact_count=1
      AND lp.parent_count=1 AND lp.exact_count=1
      ) IS TRUE AS row_ok,
      ((p_job_run_id IS NULL OR h.job_run_id=p_job_run_id)
      AND (p_attempt_id IS NULL OR h.attempt_id=p_attempt_id)
      AND (p_correlation_id IS NULL OR h.id=p_correlation_id)) IS TRUE AS selected_for_return
    FROM history AS h
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE j.idempotency_key COLLATE pg_catalog."C"=h.idempotency_key) AS exact_count
      FROM dayu_platform.job_runs AS j
      WHERE j.tenant_id=h.tenant_id AND j.id=h.job_run_id
    ) AS jp
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE a.job_run_id=h.job_run_id
          AND a.id=h.original_invocation_attempt_id
          AND a.fence=h.original_invocation_attempt_fence
          AND a.lease_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text)
          AS exact_count
      FROM dayu_platform.job_attempts AS a
      WHERE a.tenant_id=h.tenant_id AND a.id=h.attempt_id
    ) AS ap
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE l.job_run_id=h.job_run_id
          AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text
          AND (l.token_sha256 IS NOT NULL AND pg_catalog.octet_length(l.token_sha256::pg_catalog.text)=64 AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
          AND (l.acquired_at IS NOT NULL AND pg_catalog.isfinite(l.acquired_at) AND l.acquired_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.acquired_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (l.expires_at IS NOT NULL AND pg_catalog.isfinite(l.expires_at) AND l.expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
          AND l.expires_at>l.acquired_at
          AND ((l.released_at IS NULL)=(l.release_reason IS NULL))
          AND (l.released_at IS NULL OR ((l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.released_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
            AND l.released_at>=l.acquired_at
            AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS exact_count
      FROM dayu_platform.job_leases AS l
      WHERE l.tenant_id=h.tenant_id AND l.attempt_id=h.original_invocation_attempt_id
        AND l.fence=h.original_invocation_attempt_fence
    ) AS lp
  )
  SELECT CASE
      WHEN pg_catalog.bool_or(h.active_count>=2) THEN 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS'
      WHEN pg_catalog.bool_or(h.row_ok IS NOT TRUE) THEN 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID'
      ELSE NULL END,
    COALESCE(pg_catalog.array_agg(ROW(h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint)::dayu_platform.agent_run_correlations ORDER BY h.created_at,h.id)
      FILTER (WHERE h.selected_for_return),ARRAY[]::dayu_platform.agent_run_correlations[])
  INTO v_error,v_rows
  FROM checked AS h;
  IF v_error IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  FOREACH v_corr IN ARRAY v_rows LOOP RETURN NEXT v_corr; END LOOP;
  RETURN;


EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS v_sqlstate=RETURNED_SQLSTATE,v_message=MESSAGE_TEXT;
  -- 即使触发器抛 P0001，也只传播有限安全码；不传播 DETAIL/HINT/原异常。
  IF v_sqlstate='P0001' AND v_message COLLATE pg_catalog."C" IN ('JOB_NOT_FOUND','AGENT_CORRELATION_INPUT_INVALID','JOB_LEASE_LOST','JOB_STATE_CONFLICT','JOB_DEADLINE_EXCEEDED','AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH','AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID','AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS','AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY','AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND','AGENT_CORRELATION_CAS_MISMATCH','AGENT_CORRELATION_OBSERVATION_CONFLICT','AGENT_CORRELATION_VERSION_EXHAUSTED') THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_message,DETAIL='',HINT='';
  ELSIF pg_catalog.left(v_sqlstate,2)='23' THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID',DETAIL='',HINT='';
  ELSE
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_REPOSITORY_FAILURE',DETAIL='',HINT='';
  END IF;
END;

$function$;""",
    """CREATE FUNCTION dayu_platform.append_agent_run_observation_v2(
  p_tenant_id uuid,p_job_run_id uuid,p_correlation_id uuid,
  p_expected_version integer,p_host_run_id text,p_host_state text,
  p_host_completed_at timestamptz,p_observation_sha256 text
) RETURNS TABLE(correlation dayu_platform.agent_run_correlations,result_kind text)
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform
SET row_security=on
AS $function$
DECLARE

  v_context_tenant pg_catalog.uuid;
  v_error pg_catalog.text;
  v_rows dayu_platform.agent_run_correlations[];
  v_corr dayu_platform.agent_run_correlations;
  v_sqlstate pg_catalog.text;
  v_message pg_catalog.text;

  v_root record;
  v_job record;
  v_attempt record;
  v_lease record;
  v_count pg_catalog.int8;
  v_current_count pg_catalog.int8;
  v_current_id pg_catalog.uuid;
  v_current_fence pg_catalog.int8;
  v_current_token pg_catalog.text;
  v_current_state pg_catalog.text;
  v_current_expiry pg_catalog.timestamptz;

  v_before dayu_platform.agent_run_correlations; v_after dayu_platform.agent_run_correlations;
  v_expected dayu_platform.agent_run_correlations; v_written dayu_platform.agent_run_correlations;
  v_domain_ok pg_catalog.bool; v_digest pg_catalog.text; v_target pg_catalog.text;
  v_t pg_catalog.timestamptz; v_now pg_catalog.timestamptz;

BEGIN
  IF (p_tenant_id IS NOT NULL AND p_job_run_id IS NOT NULL AND p_correlation_id IS NOT NULL AND p_expected_version BETWEEN 1 AND 2147483647 AND p_host_run_id IS NOT NULL AND p_host_state IS NOT NULL AND (p_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(p_observation_sha256::pg_catalog.text)=64 AND p_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND p_host_state COLLATE pg_catalog."C" IN ('missing','created','queued','running','succeeded','failed','cancelled','unsettled')
  AND ((p_host_state COLLATE pg_catalog."C" IN ('missing','created','queued','running') AND p_host_completed_at IS NULL)
    OR (p_host_state COLLATE pg_catalog."C" IN ('succeeded','failed','cancelled','unsettled') AND p_host_completed_at IS NOT NULL)) AND (p_host_completed_at IS NULL OR (p_host_completed_at IS NOT NULL AND pg_catalog.isfinite(p_host_completed_at) AND p_host_completed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND p_host_completed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_INPUT_INVALID';
  END IF;

  BEGIN
    v_context_tenant := CAST(NULLIF(pg_catalog.current_setting('app.tenant_id',true),'') AS pg_catalog.uuid);
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END;
  IF v_context_tenant IS NULL OR v_context_tenant IS DISTINCT FROM p_tenant_id THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;

  -- root -> job -> current attempt -> historical attempts -> leases -> all correlations。
  -- Caller 必须已按同序取得 root；迟补 root 不修复已有逆序锁。
  v_count:=0;
  FOR v_root IN SELECT o.id FROM dayu_platform.organizations AS o
      WHERE o.id=p_tenant_id FOR KEY SHARE OF o LOOP
    v_count:=v_count+1;
  END LOOP;
  IF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;
  v_count:=0;
  FOR v_job IN
    SELECT j.id,j.tenant_id,j.idempotency_key,j.state,j.deadline_at,
           j.current_attempt_number,j.cancel_requested_at
    FROM dayu_platform.job_runs AS j
    WHERE j.tenant_id=p_tenant_id AND j.id=p_job_run_id FOR UPDATE OF j
  LOOP
    v_count:=v_count+1;
  END LOOP;
  IF v_count=0 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_NOT_FOUND';
  ELSIF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  v_current_count:=0; v_current_id:=NULL;
  FOR v_attempt IN
    SELECT a.id,a.tenant_id,a.job_run_id,a.attempt_number,a.state,a.fence,
           a.lease_token_sha256,a.lease_expires_at
    FROM dayu_platform.job_attempts AS a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.attempt_number=v_job.current_attempt_number
    ORDER BY a.id FOR UPDATE OF a
  LOOP
    v_current_count:=v_current_count+1;
    v_current_id:=v_attempt.id; v_current_fence:=v_attempt.fence;
    v_current_token:=v_attempt.lease_token_sha256::pg_catalog.text;
    v_current_state:=v_attempt.state; v_current_expiry:=v_attempt.lease_expires_at;
  END LOOP;
  IF v_current_count>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  FOR v_attempt IN
    SELECT a.id,a.tenant_id,a.job_run_id,a.attempt_number,a.state,a.fence,
           a.lease_token_sha256,a.lease_expires_at
    FROM dayu_platform.job_attempts AS a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.id IS DISTINCT FROM v_current_id
    ORDER BY a.id FOR UPDATE OF a
  LOOP NULL; END LOOP;
  FOR v_lease IN
    SELECT l.id,l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256,
           l.acquired_at,l.expires_at,l.released_at,l.release_reason
    FROM dayu_platform.job_leases AS l
    WHERE l.tenant_id=p_tenant_id AND l.job_run_id=p_job_run_id
    ORDER BY l.attempt_id,l.fence,l.id FOR UPDATE OF l
  LOOP NULL; END LOOP;
  FOR v_corr IN
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
    ORDER BY c.created_at,c.id FOR UPDATE OF c
  LOOP NULL; END LOOP;

  -- 全部 relation data/parents/flags/return rows 共享这一条 SQL 的 snapshot。
  WITH selected_jobs AS MATERIALIZED (
    SELECT DISTINCT c.job_run_id
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
  ), history AS MATERIALIZED (
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint,
      pg_catalog.count(*) FILTER (WHERE c.invocation_authority_slot_active IS TRUE)
        OVER (PARTITION BY c.tenant_id,c.job_run_id) AS active_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.attempt_id) AS attempt_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.id) AS id_count
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
      AND EXISTS (SELECT 1 FROM selected_jobs AS sj
                  WHERE sj.job_run_id IS NOT DISTINCT FROM c.job_run_id)
  ), checked AS MATERIALIZED (
    SELECT h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint, h.active_count,
      (h.id IS NOT NULL AND h.tenant_id IS NOT NULL AND h.job_run_id IS NOT NULL AND h.attempt_id IS NOT NULL AND h.idempotency_key IS NOT NULL AND h.reserved_host_run_id IS NOT NULL AND h.state IS NOT NULL AND h.created_at IS NOT NULL AND h.updated_at IS NOT NULL AND h.version IS NOT NULL AND h.original_invocation_attempt_id IS NOT NULL AND h.original_invocation_attempt_fence IS NOT NULL AND h.original_invocation_attempt_token_sha256 IS NOT NULL AND h.send_authority_state IS NOT NULL AND h.start_dispatch_version IS NOT NULL AND h.invocation_authority_slot_active IS NOT NULL
      AND h.tenant_id=p_tenant_id
      AND h.attempt_id=h.original_invocation_attempt_id
      AND h.idempotency_key COLLATE pg_catalog."C"<>'' AND h.idempotency_key COLLATE pg_catalog."C"=pg_catalog.btrim(h.idempotency_key,
        U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D\\001E\\001F\\0020\\0085\\00A0\\1680\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000')
      AND h.reserved_host_run_id COLLATE pg_catalog."C"='run_'||pg_catalog.replace(h.attempt_id::pg_catalog.text,'-','')
      AND h.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running','host_succeeded','host_failed','host_cancelled','host_unsettled')
      AND ((h.observed_at IS NULL)=(h.last_observation_sha256 IS NULL))
      AND (h.created_at IS NOT NULL AND pg_catalog.isfinite(h.created_at) AND h.created_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.created_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (h.updated_at IS NOT NULL AND pg_catalog.isfinite(h.updated_at) AND h.updated_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.updated_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
      AND (h.observed_at IS NULL OR (h.observed_at IS NOT NULL AND pg_catalog.isfinite(h.observed_at) AND h.observed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.observed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND h.version BETWEEN 1 AND 2147483647
      AND h.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
      AND (h.original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(h.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND h.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
      AND (h.last_observation_sha256 IS NULL OR (h.last_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(h.last_observation_sha256::pg_catalog.text)=64 AND h.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_request_fingerprint IS NULL OR (h.send_authority_request_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_request_fingerprint::pg_catalog.text)=64 AND h.send_authority_request_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_fingerprint IS NULL OR (h.send_authority_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_fingerprint::pg_catalog.text)=64 AND h.send_authority_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.sink_key_sha256 IS NULL OR (h.sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(h.sink_key_sha256::pg_catalog.text)=64 AND h.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.invocation_authority_slot_fingerprint IS NULL OR (h.invocation_authority_slot_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.invocation_authority_slot_fingerprint::pg_catalog.text)=64 AND h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY')
      AND ((h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND h.send_authority_id IS NULL AND h.send_authority_fence IS NULL AND h.send_authority_issued_at IS NULL AND h.send_authority_expires_at IS NULL AND h.send_authority_request_fingerprint IS NULL AND h.send_authority_fingerprint IS NULL AND h.sink_key_sha256 IS NULL)
        OR (h.send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND h.send_authority_id IS NOT NULL AND h.send_authority_fence IS NOT NULL AND h.send_authority_issued_at IS NOT NULL AND h.send_authority_expires_at IS NOT NULL AND h.send_authority_request_fingerprint IS NOT NULL AND h.send_authority_fingerprint IS NOT NULL AND h.sink_key_sha256 IS NOT NULL))
      AND (h.send_authority_fence IS NULL OR h.send_authority_fence BETWEEN 1 AND 9223372036854775807)
      AND (h.send_authority_issued_at IS NULL OR (h.send_authority_issued_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_issued_at) AND h.send_authority_issued_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_issued_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR (h.send_authority_expires_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_expires_at) AND h.send_authority_expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR h.send_authority_expires_at>h.send_authority_issued_at)
      AND h.start_dispatch_version=0
      AND (h.invocation_authority_slot_active=(h.invocation_authority_slot_fingerprint IS NOT NULL))
      AND (NOT h.invocation_authority_slot_active OR h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C"=
        pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(h.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(h.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || h.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(h.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || h.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(h.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(h.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex'))
      AND (h.send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR h.invocation_authority_slot_active IS FALSE)
      AND h.attempt_count=1 AND h.id_count=1
      AND jp.parent_count=1 AND jp.exact_count=1
      AND ap.parent_count=1 AND ap.exact_count=1
      AND lp.parent_count=1 AND lp.exact_count=1
      ) IS TRUE AS row_ok,
      (TRUE) IS TRUE AS selected_for_return
    FROM history AS h
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE j.idempotency_key COLLATE pg_catalog."C"=h.idempotency_key) AS exact_count
      FROM dayu_platform.job_runs AS j
      WHERE j.tenant_id=h.tenant_id AND j.id=h.job_run_id
    ) AS jp
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE a.job_run_id=h.job_run_id
          AND a.id=h.original_invocation_attempt_id
          AND a.fence=h.original_invocation_attempt_fence
          AND a.lease_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text)
          AS exact_count
      FROM dayu_platform.job_attempts AS a
      WHERE a.tenant_id=h.tenant_id AND a.id=h.attempt_id
    ) AS ap
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE l.job_run_id=h.job_run_id
          AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text
          AND (l.token_sha256 IS NOT NULL AND pg_catalog.octet_length(l.token_sha256::pg_catalog.text)=64 AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
          AND (l.acquired_at IS NOT NULL AND pg_catalog.isfinite(l.acquired_at) AND l.acquired_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.acquired_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (l.expires_at IS NOT NULL AND pg_catalog.isfinite(l.expires_at) AND l.expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
          AND l.expires_at>l.acquired_at
          AND ((l.released_at IS NULL)=(l.release_reason IS NULL))
          AND (l.released_at IS NULL OR ((l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.released_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
            AND l.released_at>=l.acquired_at
            AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS exact_count
      FROM dayu_platform.job_leases AS l
      WHERE l.tenant_id=h.tenant_id AND l.attempt_id=h.original_invocation_attempt_id
        AND l.fence=h.original_invocation_attempt_fence
    ) AS lp
  )
  SELECT CASE
      WHEN pg_catalog.bool_or(h.active_count>=2) THEN 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS'
      WHEN pg_catalog.bool_or(h.row_ok IS NOT TRUE) THEN 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID'
      ELSE NULL END,
    COALESCE(pg_catalog.array_agg(ROW(h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint)::dayu_platform.agent_run_correlations ORDER BY h.created_at,h.id)
      FILTER (WHERE h.selected_for_return),ARRAY[]::dayu_platform.agent_run_correlations[])
  INTO v_error,v_rows
  FROM checked AS h;
  IF v_error IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;

  v_count:=0;
  FOREACH v_corr IN ARRAY v_rows LOOP
    IF v_corr.id=p_correlation_id THEN v_count:=v_count+1; v_before:=v_corr; END IF;
  END LOOP;
  IF v_count=0 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_NOT_FOUND';
  ELSIF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  IF (p_host_run_id COLLATE pg_catalog."C"=v_before.reserved_host_run_id) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_OBSERVATION_CONFLICT';
  END IF;

  WITH input AS (
    SELECT p_correlation_id AS correlation_id,p_host_run_id AS host_run_id,
           p_host_state AS host_state,p_host_completed_at AS host_completed_at
  ), domain_checked AS (
    SELECT i.correlation_id,i.host_run_id,i.host_state,i.host_completed_at,
      (i.correlation_id IS NOT NULL AND i.host_run_id IS NOT NULL
      AND pg_catalog.octet_length(i.host_run_id)=36 AND i.host_run_id COLLATE pg_catalog."C" ~ '^run_[0-9a-f]{32}$'
      AND i.host_state IS NOT NULL
      AND i.host_state COLLATE pg_catalog."C" IN ('missing','created','queued','running','succeeded','failed','cancelled','unsettled')
      AND ((i.host_state COLLATE pg_catalog."C" IN ('missing','created','queued','running') AND i.host_completed_at IS NULL)
        OR (i.host_state COLLATE pg_catalog."C" IN ('succeeded','failed','cancelled','unsettled') AND i.host_completed_at IS NOT NULL))
      AND (i.host_completed_at IS NULL OR (pg_catalog.isfinite(i.host_completed_at)
        AND i.host_completed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00'
        AND i.host_completed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')))
        AS input_domain_ok
    FROM input AS i
  ), formatted AS (
    SELECT d.correlation_id,d.host_run_id,d.host_state,d.host_completed_at,d.input_domain_ok,
      CASE WHEN d.input_domain_ok AND d.host_completed_at IS NOT NULL THEN
        pg_catalog.to_char(d.host_completed_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS')
        ||CASE WHEN pg_catalog.mod(EXTRACT(MICROSECONDS FROM d.host_completed_at AT TIME ZONE 'UTC')::pg_catalog.int8,1000000)=0
          THEN '' ELSE '.'||pg_catalog.to_char(d.host_completed_at AT TIME ZONE 'UTC','US') END||'+00:00'
      ELSE NULL END AS completed_iso
    FROM domain_checked AS d
  ), encoded AS (
    SELECT f.input_domain_ok,CASE WHEN f.input_domain_ok THEN pg_catalog.convert_to(
      '{"correlation_id":"'||f.correlation_id::pg_catalog.text||'","host_completed_at":'
      ||CASE WHEN f.host_completed_at IS NULL THEN 'null' ELSE '"'||f.completed_iso||'"' END
      ||',"host_run_id":"'||f.host_run_id||'","host_state":"'||f.host_state||'"}','UTF8')
      ELSE NULL END AS canonical_utf8
    FROM formatted AS f
  ) SELECT e.input_domain_ok,pg_catalog.encode(pg_catalog.sha256(e.canonical_utf8),'hex')
    INTO v_domain_ok,v_digest FROM encoded AS e;
  IF (v_domain_ok IS TRUE) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_INPUT_INVALID';
  END IF;
  IF (v_digest COLLATE pg_catalog."C" IS NOT DISTINCT FROM p_observation_sha256 COLLATE pg_catalog."C") IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_OBSERVATION_CONFLICT';
  END IF;

  v_target:=CASE p_host_state
    WHEN 'missing' THEN 'reserved' WHEN 'created' THEN 'host_created' WHEN 'queued' THEN 'host_created'
    WHEN 'running' THEN 'host_running' WHEN 'succeeded' THEN 'host_succeeded'
    WHEN 'failed' THEN 'host_failed' WHEN 'cancelled' THEN 'host_cancelled'
    WHEN 'unsettled' THEN 'host_unsettled' ELSE NULL END;
  IF v_before.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C"=p_observation_sha256 THEN
    IF v_before.state COLLATE pg_catalog."C" IS DISTINCT FROM v_target COLLATE pg_catalog."C" THEN
      RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_OBSERVATION_CONFLICT';
    END IF;
    correlation:=v_before; result_kind:='EXACT_REPLAY'; RETURN NEXT; RETURN;
  END IF;
  IF (v_before.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running') AND ((v_before.state COLLATE pg_catalog."C"='reserved' AND v_target COLLATE pg_catalog."C" IN ('reserved','host_created','host_running')) OR (v_before.state COLLATE pg_catalog."C"='host_created' AND v_target COLLATE pg_catalog."C" IN ('host_created','host_running')) OR (v_before.state COLLATE pg_catalog."C"='host_running' AND v_target='host_running') OR v_target COLLATE pg_catalog."C" IN ('host_succeeded','host_failed','host_cancelled','host_unsettled'))) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_OBSERVATION_CONFLICT';
  END IF;
  IF (v_before.version=p_expected_version) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_CAS_MISMATCH';
  END IF;
  IF (v_before.version<2147483647) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_VERSION_EXHAUSTED';
  END IF;

  v_t:=pg_catalog.transaction_timestamp(); v_now:=pg_catalog.clock_timestamp();
  v_expected:=v_before; v_expected.state:=v_target; v_expected.observed_at:=v_now;
  v_expected.last_observation_sha256:=p_observation_sha256;
  v_expected.updated_at:=v_t; v_expected.version:=v_before.version+1;
  UPDATE dayu_platform.agent_run_correlations AS c
    SET state=v_target,observed_at=v_now,last_observation_sha256=p_observation_sha256,
        updated_at=v_t,version=c.version+1
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
      AND c.id=p_correlation_id AND c.version=p_expected_version
    RETURNING c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint INTO v_written;
  GET DIAGNOSTICS v_count=ROW_COUNT;
  IF (v_count=1) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_CAS_MISMATCH';
  END IF;
  IF ((v_written.id IS NOT DISTINCT FROM v_expected.id)
    AND (v_written.tenant_id IS NOT DISTINCT FROM v_expected.tenant_id)
    AND (v_written.job_run_id IS NOT DISTINCT FROM v_expected.job_run_id)
    AND (v_written.attempt_id IS NOT DISTINCT FROM v_expected.attempt_id)
    AND (pg_catalog.convert_to(v_written.idempotency_key::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.idempotency_key::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.reserved_host_run_id::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.reserved_host_run_id::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.state::pg_catalog.text,'UTF8'))
    AND (v_written.observed_at IS NOT DISTINCT FROM v_expected.observed_at)
    AND (pg_catalog.convert_to(v_written.last_observation_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.last_observation_sha256::pg_catalog.text,'UTF8'))
    AND (v_written.created_at IS NOT DISTINCT FROM v_expected.created_at)
    AND (v_written.updated_at IS NOT DISTINCT FROM v_expected.updated_at)
    AND (v_written.version IS NOT DISTINCT FROM v_expected.version)
    AND (v_written.original_invocation_attempt_id IS NOT DISTINCT FROM v_expected.original_invocation_attempt_id)
    AND (v_written.original_invocation_attempt_fence IS NOT DISTINCT FROM v_expected.original_invocation_attempt_fence)
    AND (pg_catalog.convert_to(v_written.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8'))
    AND (v_written.send_authority_id IS NOT DISTINCT FROM v_expected.send_authority_id)
    AND (v_written.send_authority_fence IS NOT DISTINCT FROM v_expected.send_authority_fence)
    AND (v_written.send_authority_issued_at IS NOT DISTINCT FROM v_expected.send_authority_issued_at)
    AND (v_written.send_authority_expires_at IS NOT DISTINCT FROM v_expected.send_authority_expires_at)
    AND (pg_catalog.convert_to(v_written.send_authority_request_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_request_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.send_authority_state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_state::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.send_authority_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_written.sink_key_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.sink_key_sha256::pg_catalog.text,'UTF8'))
    AND (v_written.start_dispatch_version IS NOT DISTINCT FROM v_expected.start_dispatch_version)
    AND (v_written.invocation_authority_slot_active IS NOT DISTINCT FROM v_expected.invocation_authority_slot_active)
    AND (pg_catalog.convert_to(v_written.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8'))) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;

  -- 全部 relation data/parents/flags/return rows 共享这一条 SQL 的 snapshot。
  WITH selected_jobs AS MATERIALIZED (
    SELECT DISTINCT c.job_run_id
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
  ), history AS MATERIALIZED (
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint,
      pg_catalog.count(*) FILTER (WHERE c.invocation_authority_slot_active IS TRUE)
        OVER (PARTITION BY c.tenant_id,c.job_run_id) AS active_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.attempt_id) AS attempt_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.id) AS id_count
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
      AND EXISTS (SELECT 1 FROM selected_jobs AS sj
                  WHERE sj.job_run_id IS NOT DISTINCT FROM c.job_run_id)
  ), checked AS MATERIALIZED (
    SELECT h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint, h.active_count,
      (h.id IS NOT NULL AND h.tenant_id IS NOT NULL AND h.job_run_id IS NOT NULL AND h.attempt_id IS NOT NULL AND h.idempotency_key IS NOT NULL AND h.reserved_host_run_id IS NOT NULL AND h.state IS NOT NULL AND h.created_at IS NOT NULL AND h.updated_at IS NOT NULL AND h.version IS NOT NULL AND h.original_invocation_attempt_id IS NOT NULL AND h.original_invocation_attempt_fence IS NOT NULL AND h.original_invocation_attempt_token_sha256 IS NOT NULL AND h.send_authority_state IS NOT NULL AND h.start_dispatch_version IS NOT NULL AND h.invocation_authority_slot_active IS NOT NULL
      AND h.tenant_id=p_tenant_id
      AND h.attempt_id=h.original_invocation_attempt_id
      AND h.idempotency_key COLLATE pg_catalog."C"<>'' AND h.idempotency_key COLLATE pg_catalog."C"=pg_catalog.btrim(h.idempotency_key,
        U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D\\001E\\001F\\0020\\0085\\00A0\\1680\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000')
      AND h.reserved_host_run_id COLLATE pg_catalog."C"='run_'||pg_catalog.replace(h.attempt_id::pg_catalog.text,'-','')
      AND h.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running','host_succeeded','host_failed','host_cancelled','host_unsettled')
      AND ((h.observed_at IS NULL)=(h.last_observation_sha256 IS NULL))
      AND (h.created_at IS NOT NULL AND pg_catalog.isfinite(h.created_at) AND h.created_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.created_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (h.updated_at IS NOT NULL AND pg_catalog.isfinite(h.updated_at) AND h.updated_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.updated_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
      AND (h.observed_at IS NULL OR (h.observed_at IS NOT NULL AND pg_catalog.isfinite(h.observed_at) AND h.observed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.observed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND h.version BETWEEN 1 AND 2147483647
      AND h.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
      AND (h.original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(h.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND h.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
      AND (h.last_observation_sha256 IS NULL OR (h.last_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(h.last_observation_sha256::pg_catalog.text)=64 AND h.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_request_fingerprint IS NULL OR (h.send_authority_request_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_request_fingerprint::pg_catalog.text)=64 AND h.send_authority_request_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_fingerprint IS NULL OR (h.send_authority_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_fingerprint::pg_catalog.text)=64 AND h.send_authority_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.sink_key_sha256 IS NULL OR (h.sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(h.sink_key_sha256::pg_catalog.text)=64 AND h.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.invocation_authority_slot_fingerprint IS NULL OR (h.invocation_authority_slot_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.invocation_authority_slot_fingerprint::pg_catalog.text)=64 AND h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY')
      AND ((h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND h.send_authority_id IS NULL AND h.send_authority_fence IS NULL AND h.send_authority_issued_at IS NULL AND h.send_authority_expires_at IS NULL AND h.send_authority_request_fingerprint IS NULL AND h.send_authority_fingerprint IS NULL AND h.sink_key_sha256 IS NULL)
        OR (h.send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND h.send_authority_id IS NOT NULL AND h.send_authority_fence IS NOT NULL AND h.send_authority_issued_at IS NOT NULL AND h.send_authority_expires_at IS NOT NULL AND h.send_authority_request_fingerprint IS NOT NULL AND h.send_authority_fingerprint IS NOT NULL AND h.sink_key_sha256 IS NOT NULL))
      AND (h.send_authority_fence IS NULL OR h.send_authority_fence BETWEEN 1 AND 9223372036854775807)
      AND (h.send_authority_issued_at IS NULL OR (h.send_authority_issued_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_issued_at) AND h.send_authority_issued_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_issued_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR (h.send_authority_expires_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_expires_at) AND h.send_authority_expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR h.send_authority_expires_at>h.send_authority_issued_at)
      AND h.start_dispatch_version=0
      AND (h.invocation_authority_slot_active=(h.invocation_authority_slot_fingerprint IS NOT NULL))
      AND (NOT h.invocation_authority_slot_active OR h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C"=
        pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(h.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(h.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || h.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(h.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || h.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(h.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(h.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex'))
      AND (h.send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR h.invocation_authority_slot_active IS FALSE)
      AND h.attempt_count=1 AND h.id_count=1
      AND jp.parent_count=1 AND jp.exact_count=1
      AND ap.parent_count=1 AND ap.exact_count=1
      AND lp.parent_count=1 AND lp.exact_count=1
      ) IS TRUE AS row_ok,
      (TRUE) IS TRUE AS selected_for_return
    FROM history AS h
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE j.idempotency_key COLLATE pg_catalog."C"=h.idempotency_key) AS exact_count
      FROM dayu_platform.job_runs AS j
      WHERE j.tenant_id=h.tenant_id AND j.id=h.job_run_id
    ) AS jp
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE a.job_run_id=h.job_run_id
          AND a.id=h.original_invocation_attempt_id
          AND a.fence=h.original_invocation_attempt_fence
          AND a.lease_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text)
          AS exact_count
      FROM dayu_platform.job_attempts AS a
      WHERE a.tenant_id=h.tenant_id AND a.id=h.attempt_id
    ) AS ap
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE l.job_run_id=h.job_run_id
          AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text
          AND (l.token_sha256 IS NOT NULL AND pg_catalog.octet_length(l.token_sha256::pg_catalog.text)=64 AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
          AND (l.acquired_at IS NOT NULL AND pg_catalog.isfinite(l.acquired_at) AND l.acquired_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.acquired_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (l.expires_at IS NOT NULL AND pg_catalog.isfinite(l.expires_at) AND l.expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
          AND l.expires_at>l.acquired_at
          AND ((l.released_at IS NULL)=(l.release_reason IS NULL))
          AND (l.released_at IS NULL OR ((l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.released_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
            AND l.released_at>=l.acquired_at
            AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS exact_count
      FROM dayu_platform.job_leases AS l
      WHERE l.tenant_id=h.tenant_id AND l.attempt_id=h.original_invocation_attempt_id
        AND l.fence=h.original_invocation_attempt_fence
    ) AS lp
  )
  SELECT CASE
      WHEN pg_catalog.bool_or(h.active_count>=2) THEN 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS'
      WHEN pg_catalog.bool_or(h.row_ok IS NOT TRUE) THEN 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID'
      ELSE NULL END,
    COALESCE(pg_catalog.array_agg(ROW(h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint)::dayu_platform.agent_run_correlations ORDER BY h.created_at,h.id)
      FILTER (WHERE h.selected_for_return),ARRAY[]::dayu_platform.agent_run_correlations[])
  INTO v_error,v_rows
  FROM checked AS h;
  IF v_error IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;

  v_count:=0;
  FOREACH v_corr IN ARRAY v_rows LOOP
    IF v_corr.id=p_correlation_id THEN v_count:=v_count+1; v_after:=v_corr; END IF;
  END LOOP;
  IF (v_count=1 AND (v_after.id IS NOT DISTINCT FROM v_expected.id)
    AND (v_after.tenant_id IS NOT DISTINCT FROM v_expected.tenant_id)
    AND (v_after.job_run_id IS NOT DISTINCT FROM v_expected.job_run_id)
    AND (v_after.attempt_id IS NOT DISTINCT FROM v_expected.attempt_id)
    AND (pg_catalog.convert_to(v_after.idempotency_key::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.idempotency_key::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_after.reserved_host_run_id::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.reserved_host_run_id::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_after.state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.state::pg_catalog.text,'UTF8'))
    AND (v_after.observed_at IS NOT DISTINCT FROM v_expected.observed_at)
    AND (pg_catalog.convert_to(v_after.last_observation_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.last_observation_sha256::pg_catalog.text,'UTF8'))
    AND (v_after.created_at IS NOT DISTINCT FROM v_expected.created_at)
    AND (v_after.updated_at IS NOT DISTINCT FROM v_expected.updated_at)
    AND (v_after.version IS NOT DISTINCT FROM v_expected.version)
    AND (v_after.original_invocation_attempt_id IS NOT DISTINCT FROM v_expected.original_invocation_attempt_id)
    AND (v_after.original_invocation_attempt_fence IS NOT DISTINCT FROM v_expected.original_invocation_attempt_fence)
    AND (pg_catalog.convert_to(v_after.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.original_invocation_attempt_token_sha256::pg_catalog.text,'UTF8'))
    AND (v_after.send_authority_id IS NOT DISTINCT FROM v_expected.send_authority_id)
    AND (v_after.send_authority_fence IS NOT DISTINCT FROM v_expected.send_authority_fence)
    AND (v_after.send_authority_issued_at IS NOT DISTINCT FROM v_expected.send_authority_issued_at)
    AND (v_after.send_authority_expires_at IS NOT DISTINCT FROM v_expected.send_authority_expires_at)
    AND (pg_catalog.convert_to(v_after.send_authority_request_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_request_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_after.send_authority_state::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_state::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_after.send_authority_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.send_authority_fingerprint::pg_catalog.text,'UTF8'))
    AND (pg_catalog.convert_to(v_after.sink_key_sha256::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.sink_key_sha256::pg_catalog.text,'UTF8'))
    AND (v_after.start_dispatch_version IS NOT DISTINCT FROM v_expected.start_dispatch_version)
    AND (v_after.invocation_authority_slot_active IS NOT DISTINCT FROM v_expected.invocation_authority_slot_active)
    AND (pg_catalog.convert_to(v_after.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8') IS NOT DISTINCT FROM pg_catalog.convert_to(v_expected.invocation_authority_slot_fingerprint::pg_catalog.text,'UTF8'))) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  correlation:=v_after; result_kind:='APPLIED'; RETURN NEXT; RETURN;


EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS v_sqlstate=RETURNED_SQLSTATE,v_message=MESSAGE_TEXT;
  -- 即使触发器抛 P0001，也只传播有限安全码；不传播 DETAIL/HINT/原异常。
  IF v_sqlstate='P0001' AND v_message COLLATE pg_catalog."C" IN ('JOB_NOT_FOUND','AGENT_CORRELATION_INPUT_INVALID','JOB_LEASE_LOST','JOB_STATE_CONFLICT','JOB_DEADLINE_EXCEEDED','AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH','AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID','AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS','AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY','AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND','AGENT_CORRELATION_CAS_MISMATCH','AGENT_CORRELATION_OBSERVATION_CONFLICT','AGENT_CORRELATION_VERSION_EXHAUSTED') THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_message,DETAIL='',HINT='';
  ELSIF pg_catalog.left(v_sqlstate,2)='23' THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID',DETAIL='',HINT='';
  ELSE
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_REPOSITORY_FAILURE',DETAIL='',HINT='';
  END IF;
END;

$function$;""",
    """CREATE FUNCTION dayu_platform.reconcile_agent_run_correlation_v2(
  p_tenant_id uuid,p_job_run_id uuid
) RETURNS SETOF dayu_platform.agent_run_correlations
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform
SET row_security=on
AS $function$
DECLARE

  v_context_tenant pg_catalog.uuid;
  v_error pg_catalog.text;
  v_rows dayu_platform.agent_run_correlations[];
  v_corr dayu_platform.agent_run_correlations;
  v_sqlstate pg_catalog.text;
  v_message pg_catalog.text;

  v_root record;
  v_job record;
  v_attempt record;
  v_lease record;
  v_count pg_catalog.int8;
  v_current_count pg_catalog.int8;
  v_current_id pg_catalog.uuid;
  v_current_fence pg_catalog.int8;
  v_current_token pg_catalog.text;
  v_current_state pg_catalog.text;
  v_current_expiry pg_catalog.timestamptz;

BEGIN
  IF (p_tenant_id IS NOT NULL AND p_job_run_id IS NOT NULL) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_INPUT_INVALID';
  END IF;

  BEGIN
    v_context_tenant := CAST(NULLIF(pg_catalog.current_setting('app.tenant_id',true),'') AS pg_catalog.uuid);
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END;
  IF v_context_tenant IS NULL OR v_context_tenant IS DISTINCT FROM p_tenant_id THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;

  -- root -> job -> current attempt -> historical attempts -> leases -> all correlations。
  -- Caller 必须已按同序取得 root；迟补 root 不修复已有逆序锁。
  v_count:=0;
  FOR v_root IN SELECT o.id FROM dayu_platform.organizations AS o
      WHERE o.id=p_tenant_id FOR KEY SHARE OF o LOOP
    v_count:=v_count+1;
  END LOOP;
  IF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH';
  END IF;
  v_count:=0;
  FOR v_job IN
    SELECT j.id,j.tenant_id,j.idempotency_key,j.state,j.deadline_at,
           j.current_attempt_number,j.cancel_requested_at
    FROM dayu_platform.job_runs AS j
    WHERE j.tenant_id=p_tenant_id AND j.id=p_job_run_id FOR UPDATE OF j
  LOOP
    v_count:=v_count+1;
  END LOOP;
  IF v_count=0 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_NOT_FOUND';
  ELSIF v_count<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  v_current_count:=0; v_current_id:=NULL;
  FOR v_attempt IN
    SELECT a.id,a.tenant_id,a.job_run_id,a.attempt_number,a.state,a.fence,
           a.lease_token_sha256,a.lease_expires_at
    FROM dayu_platform.job_attempts AS a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.attempt_number=v_job.current_attempt_number
    ORDER BY a.id FOR UPDATE OF a
  LOOP
    v_current_count:=v_current_count+1;
    v_current_id:=v_attempt.id; v_current_fence:=v_attempt.fence;
    v_current_token:=v_attempt.lease_token_sha256::pg_catalog.text;
    v_current_state:=v_attempt.state; v_current_expiry:=v_attempt.lease_expires_at;
  END LOOP;
  IF v_current_count>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID';
  END IF;
  FOR v_attempt IN
    SELECT a.id,a.tenant_id,a.job_run_id,a.attempt_number,a.state,a.fence,
           a.lease_token_sha256,a.lease_expires_at
    FROM dayu_platform.job_attempts AS a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.id IS DISTINCT FROM v_current_id
    ORDER BY a.id FOR UPDATE OF a
  LOOP NULL; END LOOP;
  FOR v_lease IN
    SELECT l.id,l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256,
           l.acquired_at,l.expires_at,l.released_at,l.release_reason
    FROM dayu_platform.job_leases AS l
    WHERE l.tenant_id=p_tenant_id AND l.job_run_id=p_job_run_id
    ORDER BY l.attempt_id,l.fence,l.id FOR UPDATE OF l
  LOOP NULL; END LOOP;
  FOR v_corr IN
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
    ORDER BY c.created_at,c.id FOR UPDATE OF c
  LOOP NULL; END LOOP;

  -- 全部 relation data/parents/flags/return rows 共享这一条 SQL 的 snapshot。
  WITH selected_jobs AS MATERIALIZED (
    SELECT DISTINCT c.job_run_id
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id AND c.job_run_id=p_job_run_id
  ), history AS MATERIALIZED (
    SELECT c.id,
        c.tenant_id,
        c.job_run_id,
        c.attempt_id,
        c.idempotency_key,
        c.reserved_host_run_id,
        c.state,
        c.observed_at,
        c.last_observation_sha256,
        c.created_at,
        c.updated_at,
        c.version,
        c.original_invocation_attempt_id,
        c.original_invocation_attempt_fence,
        c.original_invocation_attempt_token_sha256,
        c.send_authority_id,
        c.send_authority_fence,
        c.send_authority_issued_at,
        c.send_authority_expires_at,
        c.send_authority_request_fingerprint,
        c.send_authority_state,
        c.send_authority_fingerprint,
        c.sink_key_sha256,
        c.start_dispatch_version,
        c.invocation_authority_slot_active,
        c.invocation_authority_slot_fingerprint,
      pg_catalog.count(*) FILTER (WHERE c.invocation_authority_slot_active IS TRUE)
        OVER (PARTITION BY c.tenant_id,c.job_run_id) AS active_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.attempt_id) AS attempt_count,
      pg_catalog.count(*) OVER (PARTITION BY c.tenant_id,c.id) AS id_count
    FROM dayu_platform.agent_run_correlations AS c
    WHERE c.tenant_id=p_tenant_id
      AND EXISTS (SELECT 1 FROM selected_jobs AS sj
                  WHERE sj.job_run_id IS NOT DISTINCT FROM c.job_run_id)
  ), checked AS MATERIALIZED (
    SELECT h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint, h.active_count,
      (h.id IS NOT NULL AND h.tenant_id IS NOT NULL AND h.job_run_id IS NOT NULL AND h.attempt_id IS NOT NULL AND h.idempotency_key IS NOT NULL AND h.reserved_host_run_id IS NOT NULL AND h.state IS NOT NULL AND h.created_at IS NOT NULL AND h.updated_at IS NOT NULL AND h.version IS NOT NULL AND h.original_invocation_attempt_id IS NOT NULL AND h.original_invocation_attempt_fence IS NOT NULL AND h.original_invocation_attempt_token_sha256 IS NOT NULL AND h.send_authority_state IS NOT NULL AND h.start_dispatch_version IS NOT NULL AND h.invocation_authority_slot_active IS NOT NULL
      AND h.tenant_id=p_tenant_id
      AND h.attempt_id=h.original_invocation_attempt_id
      AND h.idempotency_key COLLATE pg_catalog."C"<>'' AND h.idempotency_key COLLATE pg_catalog."C"=pg_catalog.btrim(h.idempotency_key,
        U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D\\001E\\001F\\0020\\0085\\00A0\\1680\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000')
      AND h.reserved_host_run_id COLLATE pg_catalog."C"='run_'||pg_catalog.replace(h.attempt_id::pg_catalog.text,'-','')
      AND h.state COLLATE pg_catalog."C" IN ('reserved','host_created','host_running','host_succeeded','host_failed','host_cancelled','host_unsettled')
      AND ((h.observed_at IS NULL)=(h.last_observation_sha256 IS NULL))
      AND (h.created_at IS NOT NULL AND pg_catalog.isfinite(h.created_at) AND h.created_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.created_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (h.updated_at IS NOT NULL AND pg_catalog.isfinite(h.updated_at) AND h.updated_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.updated_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
      AND (h.observed_at IS NULL OR (h.observed_at IS NOT NULL AND pg_catalog.isfinite(h.observed_at) AND h.observed_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.observed_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND h.version BETWEEN 1 AND 2147483647
      AND h.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
      AND (h.original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(h.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND h.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
      AND (h.last_observation_sha256 IS NULL OR (h.last_observation_sha256 IS NOT NULL AND pg_catalog.octet_length(h.last_observation_sha256::pg_catalog.text)=64 AND h.last_observation_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_request_fingerprint IS NULL OR (h.send_authority_request_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_request_fingerprint::pg_catalog.text)=64 AND h.send_authority_request_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.send_authority_fingerprint IS NULL OR (h.send_authority_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.send_authority_fingerprint::pg_catalog.text)=64 AND h.send_authority_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.sink_key_sha256 IS NULL OR (h.sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(h.sink_key_sha256::pg_catalog.text)=64 AND h.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND (h.invocation_authority_slot_fingerprint IS NULL OR (h.invocation_authority_slot_fingerprint IS NOT NULL AND pg_catalog.octet_length(h.invocation_authority_slot_fingerprint::pg_catalog.text)=64 AND h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'))
      AND h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY')
      AND ((h.send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND h.send_authority_id IS NULL AND h.send_authority_fence IS NULL AND h.send_authority_issued_at IS NULL AND h.send_authority_expires_at IS NULL AND h.send_authority_request_fingerprint IS NULL AND h.send_authority_fingerprint IS NULL AND h.sink_key_sha256 IS NULL)
        OR (h.send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND h.send_authority_id IS NOT NULL AND h.send_authority_fence IS NOT NULL AND h.send_authority_issued_at IS NOT NULL AND h.send_authority_expires_at IS NOT NULL AND h.send_authority_request_fingerprint IS NOT NULL AND h.send_authority_fingerprint IS NOT NULL AND h.sink_key_sha256 IS NOT NULL))
      AND (h.send_authority_fence IS NULL OR h.send_authority_fence BETWEEN 1 AND 9223372036854775807)
      AND (h.send_authority_issued_at IS NULL OR (h.send_authority_issued_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_issued_at) AND h.send_authority_issued_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_issued_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR (h.send_authority_expires_at IS NOT NULL AND pg_catalog.isfinite(h.send_authority_expires_at) AND h.send_authority_expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND h.send_authority_expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00'))
      AND (h.send_authority_expires_at IS NULL OR h.send_authority_expires_at>h.send_authority_issued_at)
      AND h.start_dispatch_version=0
      AND (h.invocation_authority_slot_active=(h.invocation_authority_slot_fingerprint IS NOT NULL))
      AND (NOT h.invocation_authority_slot_active OR h.invocation_authority_slot_fingerprint::pg_catalog.text COLLATE pg_catalog."C"=
        pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1','UTF8')
      || pg_catalog.decode('00','hex')
      || pg_catalog.convert_to(
       '{"correlation_id":"' || pg_catalog.replace(h.id::pg_catalog.text,'-','') ||
       '","job_run_id":"' || pg_catalog.replace(h.job_run_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_fence":' || h.original_invocation_attempt_fence::pg_catalog.text ||
       ',"original_invocation_attempt_id":"' || pg_catalog.replace(h.original_invocation_attempt_id::pg_catalog.text,'-','') ||
       '","original_invocation_attempt_token_sha256":"' || h.original_invocation_attempt_token_sha256::pg_catalog.text ||
       '","reserved_host_run_id_utf8_hex":"' || pg_catalog.encode(pg_catalog.convert_to(h.reserved_host_run_id,'UTF8'),'hex') ||
       '","schema_version":1,"tenant_id":"' || pg_catalog.replace(h.tenant_id::pg_catalog.text,'-','') || '"}','UTF8')
      ),'hex'))
      AND (h.send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR h.invocation_authority_slot_active IS FALSE)
      AND h.attempt_count=1 AND h.id_count=1
      AND jp.parent_count=1 AND jp.exact_count=1
      AND ap.parent_count=1 AND ap.exact_count=1
      AND lp.parent_count=1 AND lp.exact_count=1
      ) IS TRUE AS row_ok,
      (TRUE) IS TRUE AS selected_for_return
    FROM history AS h
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE j.idempotency_key COLLATE pg_catalog."C"=h.idempotency_key) AS exact_count
      FROM dayu_platform.job_runs AS j
      WHERE j.tenant_id=h.tenant_id AND j.id=h.job_run_id
    ) AS jp
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE a.job_run_id=h.job_run_id
          AND a.id=h.original_invocation_attempt_id
          AND a.fence=h.original_invocation_attempt_fence
          AND a.lease_token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text)
          AS exact_count
      FROM dayu_platform.job_attempts AS a
      WHERE a.tenant_id=h.tenant_id AND a.id=h.attempt_id
    ) AS ap
    CROSS JOIN LATERAL (
      SELECT pg_catalog.count(*) AS parent_count,
        pg_catalog.count(*) FILTER (WHERE l.job_run_id=h.job_run_id
          AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C"=h.original_invocation_attempt_token_sha256::pg_catalog.text
          AND (l.token_sha256 IS NOT NULL AND pg_catalog.octet_length(l.token_sha256::pg_catalog.text)=64 AND l.token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
          AND (l.acquired_at IS NOT NULL AND pg_catalog.isfinite(l.acquired_at) AND l.acquired_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.acquired_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00') AND (l.expires_at IS NOT NULL AND pg_catalog.isfinite(l.expires_at) AND l.expires_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.expires_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
          AND l.expires_at>l.acquired_at
          AND ((l.released_at IS NULL)=(l.release_reason IS NULL))
          AND (l.released_at IS NULL OR ((l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at >= TIMESTAMP WITH TIME ZONE '0001-01-01 00:00:00+00' AND l.released_at <= TIMESTAMP WITH TIME ZONE '9999-12-31 23:59:59.999999+00')
            AND l.released_at>=l.acquired_at
            AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS exact_count
      FROM dayu_platform.job_leases AS l
      WHERE l.tenant_id=h.tenant_id AND l.attempt_id=h.original_invocation_attempt_id
        AND l.fence=h.original_invocation_attempt_fence
    ) AS lp
  )
  SELECT CASE
      WHEN pg_catalog.bool_or(h.active_count>=2) THEN 'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS'
      WHEN pg_catalog.bool_or(h.row_ok IS NOT TRUE) THEN 'AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID'
      ELSE NULL END,
    COALESCE(pg_catalog.array_agg(ROW(h.id,
        h.tenant_id,
        h.job_run_id,
        h.attempt_id,
        h.idempotency_key,
        h.reserved_host_run_id,
        h.state,
        h.observed_at,
        h.last_observation_sha256,
        h.created_at,
        h.updated_at,
        h.version,
        h.original_invocation_attempt_id,
        h.original_invocation_attempt_fence,
        h.original_invocation_attempt_token_sha256,
        h.send_authority_id,
        h.send_authority_fence,
        h.send_authority_issued_at,
        h.send_authority_expires_at,
        h.send_authority_request_fingerprint,
        h.send_authority_state,
        h.send_authority_fingerprint,
        h.sink_key_sha256,
        h.start_dispatch_version,
        h.invocation_authority_slot_active,
        h.invocation_authority_slot_fingerprint)::dayu_platform.agent_run_correlations ORDER BY h.created_at,h.id)
      FILTER (WHERE h.selected_for_return),ARRAY[]::dayu_platform.agent_run_correlations[])
  INTO v_error,v_rows
  FROM checked AS h;
  IF v_error IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  FOREACH v_corr IN ARRAY v_rows LOOP RETURN NEXT v_corr; END LOOP;
  RETURN;


EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS v_sqlstate=RETURNED_SQLSTATE,v_message=MESSAGE_TEXT;
  -- 即使触发器抛 P0001，也只传播有限安全码；不传播 DETAIL/HINT/原异常。
  IF v_sqlstate='P0001' AND v_message COLLATE pg_catalog."C" IN ('JOB_NOT_FOUND','AGENT_CORRELATION_INPUT_INVALID','JOB_LEASE_LOST','JOB_STATE_CONFLICT','JOB_DEADLINE_EXCEEDED','AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH','AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID','AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS','AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY','AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND','AGENT_CORRELATION_CAS_MISMATCH','AGENT_CORRELATION_OBSERVATION_CONFLICT','AGENT_CORRELATION_VERSION_EXHAUSTED') THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_message,DETAIL='',HINT='';
  ELSIF pg_catalog.left(v_sqlstate,2)='23' THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID',DETAIL='',HINT='';
  ELSE
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_REPOSITORY_FAILURE',DETAIL='',HINT='';
  END IF;
END;

$function$;""",
)

_FUNCTION_ACL = (
    """ALTER FUNCTION dayu_platform.reserve_agent_run_correlation_v2(uuid,uuid,uuid,bigint,text) OWNER TO dayu_platform_function_owner;""",
    """REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.reserve_agent_run_correlation_v2(uuid,uuid,uuid,bigint,text) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """GRANT EXECUTE ON FUNCTION dayu_platform.reserve_agent_run_correlation_v2(uuid,uuid,uuid,bigint,text) TO dayu_platform_app,dayu_platform_function_owner;""",
    """ALTER FUNCTION dayu_platform.read_agent_run_correlation_v2(uuid,uuid,uuid,uuid) OWNER TO dayu_platform_function_owner;""",
    """REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.read_agent_run_correlation_v2(uuid,uuid,uuid,uuid) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """GRANT EXECUTE ON FUNCTION dayu_platform.read_agent_run_correlation_v2(uuid,uuid,uuid,uuid) TO dayu_platform_app,dayu_platform_function_owner;""",
    """ALTER FUNCTION dayu_platform.append_agent_run_observation_v2(uuid,uuid,uuid,integer,text,text,timestamptz,text) OWNER TO dayu_platform_function_owner;""",
    """REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.append_agent_run_observation_v2(uuid,uuid,uuid,integer,text,text,timestamptz,text) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """GRANT EXECUTE ON FUNCTION dayu_platform.append_agent_run_observation_v2(uuid,uuid,uuid,integer,text,text,timestamptz,text) TO dayu_platform_app,dayu_platform_function_owner;""",
    """ALTER FUNCTION dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid) OWNER TO dayu_platform_function_owner;""",
    """REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """GRANT EXECUTE ON FUNCTION dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid) TO dayu_platform_app,dayu_platform_function_owner;""",
)

_CORRELATION_ACL = (
    """GRANT SELECT(id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint),INSERT(id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint),UPDATE(state,observed_at,last_observation_sha256,updated_at,version) ON dayu_platform.agent_run_correlations TO dayu_platform_function_owner;""",
    """REVOKE ALL PRIVILEGES ON TABLE dayu_platform.agent_run_correlations FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """REVOKE SELECT(id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint) ON TABLE dayu_platform.agent_run_correlations FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """REVOKE INSERT(id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint) ON TABLE dayu_platform.agent_run_correlations FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """REVOKE UPDATE(id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint) ON TABLE dayu_platform.agent_run_correlations FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """REVOKE REFERENCES(id,tenant_id,job_run_id,attempt_id,idempotency_key,reserved_host_run_id,state,observed_at,last_observation_sha256,created_at,updated_at,version,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_state,send_authority_fingerprint,sink_key_sha256,start_dispatch_version,invocation_authority_slot_active,invocation_authority_slot_fingerprint) ON TABLE dayu_platform.agent_run_correlations FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;""",
    """GRANT SELECT ON TABLE dayu_platform.agent_run_correlations TO dayu_platform_app,dayu_platform_audit;""",
)
