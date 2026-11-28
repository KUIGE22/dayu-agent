"""冻结 Q01/O01 owner 安装与运行授权 SQL。"""

# 逐字复用 literal-o01-functions.sql 与原 literal-f0-acl-DRAFT.sql 的第 4–15 行。
# Python 模块随迁移包分发，运行时无需仓库文档或 Git。

_CREATE_OUTCOME_ROUTINES = r"""-- ISOLATED CANDIDATE / NOT AN INSTALLER.
-- Frozen f8e93c30ad8716e1ac281d76a3e7086b0f814558 body with explicit builtin type qualification.
-- Requires full88 literal row1, real complete0009/B5 and B1 four-function installation.
-- No CREATE OR REPLACE, helper function, issuer, Host or Provider activation.
CREATE FUNCTION dayu_platform.commit_agent_run_outcome_v1(
  p_tenant_id pg_catalog.uuid,
  p_sink_key_sha256 pg_catalog.text,
  p_job_run_id pg_catalog.uuid,
  p_correlation_id pg_catalog.uuid,
  p_reserved_host_run_id pg_catalog.text,
  p_original_invocation_attempt_id pg_catalog.uuid,
  p_original_invocation_attempt_fence pg_catalog.int8,
  p_original_invocation_attempt_token_sha256 pg_catalog.text,
  p_completing_attempt_id pg_catalog.uuid,
  p_completing_attempt_fence pg_catalog.int8,
  p_completing_attempt_token_sha256 pg_catalog.text,
  p_host_outcome pg_catalog.text,
  p_envelope_bytes pg_catalog.bytea,
  p_envelope_sha256 pg_catalog.text,
  p_result_schema_name pg_catalog.text,
  p_result_schema_version pg_catalog.int4,
  p_result_document_bytes pg_catalog.bytea,
  p_result_document_sha256 pg_catalog.text,
  p_authorizing_attempt_id pg_catalog.uuid,
  p_authorizing_fence pg_catalog.int8,
  p_authorizing_token_sha256 pg_catalog.text
) RETURNS SETOF dayu_platform.agent_run_outcome_commits
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform SET row_security=on
AS $f0_commit$
DECLARE

  v_row dayu_platform.agent_run_outcome_commits;
  v_other dayu_platform.agent_run_outcome_commits;
  v_corr dayu_platform.agent_run_correlations;
  v_context pg_catalog.uuid;
  v_n pg_catalog.int8;
  v_seen pg_catalog.int8;
  v_good pg_catalog.int8;
  v_error pg_catalog.text;
  v_j pg_catalog.json;
  v_json_text pg_catalog.text;
  v_env_expected pg_catalog.text;
  v_document_preimage pg_catalog.text;
  v_sink_preimage pg_catalog.text;
  v_history_b64 pg_catalog.text;
  v_history_bytes pg_catalog.bytea;
  v_terminal pg_catalog.text;
  v_run_q pg_catalog.text;
  v_schema_q pg_catalog.text;
  v_q pg_catalog.text;
  v_input pg_catalog.text;
  v_ch pg_catalog.text;
  v_code pg_catalog.int4;
  v_i pg_catalog.int4;
  v_index pg_catalog.int4;
  v_ws pg_catalog.text;
  v_job_state pg_catalog.text;
  v_current_number pg_catalog.int4;
  v_job_deadline pg_catalog.timestamptz;
  v_now pg_catalog.timestamptz;
  v_current_id pg_catalog.uuid;
  v_current_fence pg_catalog.int8;
  v_current_token pg_catalog.text;
  v_current_state pg_catalog.text;
  v_current_expiry pg_catalog.timestamptz;

BEGIN

  -- ACL 不是 tenant 证明；运行调用者须是非超管 app login。
  IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles r
    WHERE r.rolname=SESSION_USER AND NOT r.rolsuper AND NOT r.rolbypassrls
      AND pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_app','MEMBER')
      AND NOT pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_audit','MEMBER')
      AND NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles x
        WHERE x.rolname='dayu_platform_system_executor'
          AND pg_catalog.pg_has_role(SESSION_USER,x.oid,'MEMBER')
      )
  ) THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_CALLER_INVALID';
  END IF;
  BEGIN
    v_context:=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::pg_catalog.uuid;
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH';
  END;
  IF p_tenant_id IS NULL OR v_context IS DISTINCT FROM p_tenant_id THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH';
  END IF;

  v_error:='AGENT_OUTCOME_INPUT_INVALID';

  -- 在 char/varchar 类型赋值前检查原始 text，防止显式 typmod 截断掩盖坏输入。
  IF ((p_sink_key_sha256 IS NOT NULL AND pg_catalog.octet_length(p_sink_key_sha256)=64 AND p_sink_key_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (p_original_invocation_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(p_original_invocation_attempt_token_sha256)=64 AND p_original_invocation_attempt_token_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (p_completing_attempt_token_sha256 IS NOT NULL AND pg_catalog.octet_length(p_completing_attempt_token_sha256)=64 AND p_completing_attempt_token_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (p_envelope_sha256 IS NOT NULL AND pg_catalog.octet_length(p_envelope_sha256)=64 AND p_envelope_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (p_result_document_sha256 IS NOT NULL AND pg_catalog.octet_length(p_result_document_sha256)=64 AND p_result_document_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')) IS NOT TRUE OR p_host_outcome IS NULL
    OR pg_catalog.char_length(p_host_outcome)>32
    OR p_result_schema_name IS NULL OR pg_catalog.char_length(p_result_schema_name)>96
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
  v_row.tenant_id:=p_tenant_id;
  v_row.sink_key_sha256:=p_sink_key_sha256;
  v_row.job_run_id:=p_job_run_id;
  v_row.correlation_id:=p_correlation_id;
  v_row.reserved_host_run_id:=p_reserved_host_run_id;
  v_row.original_invocation_attempt_id:=p_original_invocation_attempt_id;
  v_row.original_invocation_attempt_fence:=p_original_invocation_attempt_fence;
  v_row.original_invocation_attempt_token_sha256:=p_original_invocation_attempt_token_sha256;
  v_row.completing_attempt_id:=p_completing_attempt_id;
  v_row.completing_attempt_fence:=p_completing_attempt_fence;
  v_row.completing_attempt_token_sha256:=p_completing_attempt_token_sha256;
  v_row.host_outcome:=p_host_outcome;
  v_row.envelope_bytes:=p_envelope_bytes;
  v_row.envelope_sha256:=p_envelope_sha256;
  v_row.result_schema_name:=p_result_schema_name;
  v_row.result_schema_version:=p_result_schema_version;
  v_row.result_document_bytes:=p_result_document_bytes;
  v_row.result_document_sha256:=p_result_document_sha256;

  -- C2 原始标量域：不补全、不截断、不把摘要当事实授权。
  IF (v_row.tenant_id IS NOT NULL AND v_row.sink_key_sha256 IS NOT NULL AND v_row.job_run_id IS NOT NULL AND v_row.correlation_id IS NOT NULL AND v_row.reserved_host_run_id IS NOT NULL AND v_row.original_invocation_attempt_id IS NOT NULL AND v_row.original_invocation_attempt_fence IS NOT NULL AND v_row.original_invocation_attempt_token_sha256 IS NOT NULL AND v_row.completing_attempt_id IS NOT NULL AND v_row.completing_attempt_fence IS NOT NULL AND v_row.completing_attempt_token_sha256 IS NOT NULL AND v_row.host_outcome IS NOT NULL AND v_row.envelope_bytes IS NOT NULL AND v_row.envelope_sha256 IS NOT NULL AND v_row.result_schema_name IS NOT NULL AND v_row.result_schema_version IS NOT NULL AND v_row.result_document_bytes IS NOT NULL AND v_row.result_document_sha256 IS NOT NULL) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  IF ((pg_catalog.octet_length(v_row.sink_key_sha256::pg_catalog.text)=64 AND v_row.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND v_row.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.completing_attempt_token_sha256::pg_catalog.text)=64 AND v_row.completing_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.envelope_sha256::pg_catalog.text)=64 AND v_row.envelope_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.result_document_sha256::pg_catalog.text)=64 AND v_row.result_document_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  v_ws:=pg_catalog.chr(9)||pg_catalog.chr(10)||pg_catalog.chr(11)||pg_catalog.chr(12)
        ||pg_catalog.chr(13)||pg_catalog.chr(28)||pg_catalog.chr(29)||pg_catalog.chr(30)
        ||pg_catalog.chr(31)||pg_catalog.chr(32)||pg_catalog.chr(133)||pg_catalog.chr(160)
        ||pg_catalog.chr(5760)||pg_catalog.chr(8192)||pg_catalog.chr(8193)
        ||pg_catalog.chr(8194)||pg_catalog.chr(8195)||pg_catalog.chr(8196)
        ||pg_catalog.chr(8197)||pg_catalog.chr(8198)||pg_catalog.chr(8199)
        ||pg_catalog.chr(8200)||pg_catalog.chr(8201)||pg_catalog.chr(8202)
        ||pg_catalog.chr(8232)||pg_catalog.chr(8233)||pg_catalog.chr(8239)
        ||pg_catalog.chr(8287)||pg_catalog.chr(12288);
  IF (
    v_row.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
    AND v_row.completing_attempt_fence BETWEEN 1 AND 9223372036854775807
    AND v_row.result_schema_version BETWEEN 1 AND 2147483647
    AND pg_catalog.char_length(v_row.reserved_host_run_id) BETWEEN 1 AND 256
    AND pg_catalog.octet_length(pg_catalog.convert_to(v_row.reserved_host_run_id,'UTF8')) BETWEEN 1 AND 256
    AND v_row.reserved_host_run_id=pg_catalog.btrim(v_row.reserved_host_run_id,v_ws)
    AND v_row.reserved_host_run_id IS NFC NORMALIZED
    AND pg_catalog.char_length(v_row.result_schema_name) BETWEEN 1 AND 96
    AND pg_catalog.octet_length(pg_catalog.convert_to(v_row.result_schema_name,'UTF8')) BETWEEN 1 AND 96
    AND v_row.result_schema_name=pg_catalog.btrim(v_row.result_schema_name,v_ws)
    AND v_row.result_schema_name IS NFC NORMALIZED
    AND pg_catalog.octet_length(v_row.envelope_bytes) BETWEEN 1 AND 131072
    AND pg_catalog.octet_length(v_row.result_document_bytes) BETWEEN 1 AND 65536
    AND v_row.host_outcome IN ('NO_SEND_PROVEN','RESULT_COMMITTED','HOST_FAILED',
      'HOST_CANCELLED','HOST_UNSETTLED','SINK_COMMIT_UNKNOWN','INTEGRITY_QUARANTINED')
  ) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;

  -- C0/C2 同一 JSON 字符串规则的窄投影：只编码 run/schema 两个标量。
  -- 不调用 jsonb::text，不解析或重新生成 opaque AppResult 树。
  FOR v_index IN 1..2 LOOP
    IF v_index=1 THEN v_input:=v_row.reserved_host_run_id;
    ELSE v_input:=v_row.result_schema_name; END IF;
    v_q:='"';
    FOR v_i IN 1..pg_catalog.char_length(v_input) LOOP
      v_ch:=pg_catalog.substr(v_input,v_i,1); v_code:=pg_catalog.ascii(v_ch);
      CASE v_code
        WHEN 34 THEN v_q:=v_q||pg_catalog.chr(92)||'"';
        WHEN 92 THEN v_q:=v_q||pg_catalog.chr(92)||pg_catalog.chr(92);
        WHEN 8 THEN v_q:=v_q||pg_catalog.chr(92)||'b';
        WHEN 9 THEN v_q:=v_q||pg_catalog.chr(92)||'t';
        WHEN 10 THEN v_q:=v_q||pg_catalog.chr(92)||'n';
        WHEN 12 THEN v_q:=v_q||pg_catalog.chr(92)||'f';
        WHEN 13 THEN v_q:=v_q||pg_catalog.chr(92)||'r';
        ELSE
          IF v_code<32 THEN
            v_q:=v_q||pg_catalog.chr(92)||'u'||pg_catalog.lpad(pg_catalog.to_hex(v_code),4,'0');
          ELSE v_q:=v_q||v_ch; END IF;
      END CASE;
    END LOOP;
    v_q:=v_q||'"';
    IF v_index=1 THEN v_run_q:=v_q; ELSE v_schema_q:=v_q; END IF;
  END LOOP;
  v_sink_preimage:='{"correlation_id":"'||pg_catalog.replace(v_row.correlation_id::pg_catalog.text,'-','')
    ||'","job_run_id":"'||pg_catalog.replace(v_row.job_run_id::pg_catalog.text,'-','')
    ||'","reserved_host_run_id":'||v_run_q||',"schema_version":1,"tenant_id":"'
    ||pg_catalog.replace(v_row.tenant_id::pg_catalog.text,'-','')||'"}';
  v_document_preimage:='{"canonical_bytes":"'
    ||pg_catalog.replace(pg_catalog.encode(v_row.result_document_bytes,'base64'),pg_catalog.chr(10),'')
    ||'","schema_name":'||v_schema_q||',"schema_version":'||v_row.result_schema_version::pg_catalog.text||'}';
  IF v_row.sink_key_sha256::pg_catalog.text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.sink-key/v1','UTF8')||pg_catalog.decode('00','hex')
      ||pg_catalog.convert_to(v_sink_preimage,'UTF8')),'hex')
    OR v_row.envelope_sha256::pg_catalog.text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.outcome-envelope/v1','UTF8')||pg_catalog.decode('00','hex')
      ||v_row.envelope_bytes),'hex')
    OR v_row.result_document_sha256::pg_catalog.text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.outcome-document/v1','UTF8')||pg_catalog.decode('00','hex')
      ||pg_catalog.convert_to(v_document_preimage,'UTF8')),'hex')
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;

  -- 只验证 envelope 顶层二十个标量/opaque bytes 的 exact wire 对应。
  -- 完整 C1 历史/evidence/schema 解释由唯一 typed adapter 重用 accepted parser。
  BEGIN
    v_json_text:=pg_catalog.convert_from(v_row.envelope_bytes,'UTF8');
    v_j:=v_json_text::pg_catalog.json;
    IF pg_catalog.json_typeof(v_j) IS DISTINCT FROM 'object' THEN
      RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
    END IF;
    SELECT pg_catalog.count(*),pg_catalog.count(DISTINCT e.key) INTO v_n,v_seen
    FROM pg_catalog.json_each(v_j) AS e;
    IF v_n<>20 OR v_seen<>20 OR EXISTS (
      SELECT 1 FROM pg_catalog.json_each(v_j) AS e WHERE e.key<>ALL(ARRAY[
        'schema_version','tenant_id','job_run_id','correlation_id','reserved_host_run_id',
        'sink_key_sha256','original_attempt_id','original_fence','original_token_sha256',
        'initial_completing_attempt_id','initial_completing_fence','initial_completing_token_sha256',
        'host_invocation_outcome','result_schema_name','result_schema_version',
        'result_canonical_bytes','result_sha256','lifecycle_receipt_set_canonical_bytes',
        'lifecycle_receipt_set_sha256','terminal_ordinal']::pg_catalog.text[])
    ) THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    v_history_b64:=v_j->>'lifecycle_receipt_set_canonical_bytes';
    v_terminal:=v_j->>'terminal_ordinal';
    IF pg_catalog.json_typeof(v_j->'lifecycle_receipt_set_canonical_bytes') IS DISTINCT FROM 'string'
      OR pg_catalog.json_typeof(v_j->'lifecycle_receipt_set_sha256') IS DISTINCT FROM 'string'
      OR pg_catalog.json_typeof(v_j->'terminal_ordinal') IS DISTINCT FROM 'number'
      OR pg_catalog.octet_length(v_j->>'lifecycle_receipt_set_sha256')<>64
      OR (v_j->>'lifecycle_receipt_set_sha256') COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$'
      OR v_terminal COLLATE pg_catalog."C" !~ '^[1-9][0-9]{0,18}$'
      OR v_terminal::pg_catalog.numeric>9223372036854775807
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    v_history_bytes:=pg_catalog.decode(v_history_b64,'base64');
    IF pg_catalog.octet_length(v_history_bytes) NOT BETWEEN 1 AND 61440
      OR v_history_b64 IS DISTINCT FROM pg_catalog.replace(
        pg_catalog.encode(v_history_bytes,'base64'),pg_catalog.chr(10),'')
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    IF (v_j->>'lifecycle_receipt_set_sha256') IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.provider-receipt-set/v1','UTF8')||pg_catalog.decode('00','hex')
      ||v_history_bytes),'hex')
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    SELECT '{'||pg_catalog.string_agg('"'||a.key||'":'||a.value,',' ORDER BY a.key COLLATE pg_catalog."C")||'}'
      INTO v_env_expected FROM (VALUES
        ('schema_version','1'),
        ('tenant_id','"'||pg_catalog.replace(v_row.tenant_id::pg_catalog.text,'-','')||'"'),
        ('job_run_id','"'||pg_catalog.replace(v_row.job_run_id::pg_catalog.text,'-','')||'"'),
        ('correlation_id','"'||pg_catalog.replace(v_row.correlation_id::pg_catalog.text,'-','')||'"'),
        ('reserved_host_run_id',v_run_q),
        ('sink_key_sha256','"'||v_row.sink_key_sha256::pg_catalog.text||'"'),
        ('original_attempt_id','"'||pg_catalog.replace(v_row.original_invocation_attempt_id::pg_catalog.text,'-','')||'"'),
        ('original_fence',v_row.original_invocation_attempt_fence::pg_catalog.text),
        ('original_token_sha256','"'||v_row.original_invocation_attempt_token_sha256::pg_catalog.text||'"'),
        ('initial_completing_attempt_id','"'||pg_catalog.replace(v_row.completing_attempt_id::pg_catalog.text,'-','')||'"'),
        ('initial_completing_fence',v_row.completing_attempt_fence::pg_catalog.text),
        ('initial_completing_token_sha256','"'||v_row.completing_attempt_token_sha256::pg_catalog.text||'"'),
        ('host_invocation_outcome','"'||v_row.host_outcome::pg_catalog.text||'"'),
        ('result_schema_name',v_schema_q),
        ('result_schema_version',v_row.result_schema_version::pg_catalog.text),
        ('result_canonical_bytes','"'||pg_catalog.replace(pg_catalog.encode(v_row.result_document_bytes,'base64'),pg_catalog.chr(10),'')||'"'),
        ('result_sha256','"'||v_row.result_document_sha256::pg_catalog.text||'"'),
        ('lifecycle_receipt_set_canonical_bytes','"'||v_history_b64||'"'),
        ('lifecycle_receipt_set_sha256','"'||(v_j->>'lifecycle_receipt_set_sha256')||'"'),
        ('terminal_ordinal',v_terminal)
      ) AS a(key,value);
    IF v_row.envelope_bytes IS DISTINCT FROM pg_catalog.convert_to(v_env_expected,'UTF8') THEN
      RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
    END IF;
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END;

  -- R7 / frozen B1 L 已实现且独立验过的同一锁链，只调用一次，不复制锁算法。
  -- 调用者 owning Session 从根前缀开始；不得先持 child 锁再进入本函数。
  v_seen:=0;
  FOR v_corr IN SELECT c.* FROM dayu_platform.reconcile_agent_run_correlation_v2(
    p_tenant_id,p_job_run_id) AS c LOOP
    IF v_corr.id=p_correlation_id THEN
      v_seen:=v_seen+1;
      IF v_corr.job_run_id IS DISTINCT FROM p_job_run_id
        OR v_corr.reserved_host_run_id IS DISTINCT FROM p_reserved_host_run_id
        OR v_corr.original_invocation_attempt_id IS DISTINCT FROM p_original_invocation_attempt_id
        OR v_corr.original_invocation_attempt_fence IS DISTINCT FROM p_original_invocation_attempt_fence
        OR v_corr.original_invocation_attempt_token_sha256::pg_catalog.text IS DISTINCT FROM p_original_invocation_attempt_token_sha256
        OR (v_corr.sink_key_sha256 IS NOT NULL AND v_corr.sink_key_sha256::pg_catalog.text IS DISTINCT FROM p_sink_key_sha256)
      THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_LINEAGE_INVALID'; END IF;
    END IF;
  END LOOP;
  IF v_seen<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_LINEAGE_INVALID';
  END IF;

  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (
    WHERE a.job_run_id=v_row.job_run_id AND a.fence=v_row.original_invocation_attempt_fence
      AND a.lease_token_sha256::pg_catalog.text=v_row.original_invocation_attempt_token_sha256::pg_catalog.text)
    INTO v_n,v_good FROM dayu_platform.job_attempts a
    WHERE a.tenant_id=v_row.tenant_id AND a.id=v_row.original_invocation_attempt_id;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_LINEAGE_INVALID';
  END IF;
  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (
    WHERE l.job_run_id=v_row.job_run_id AND l.token_sha256::pg_catalog.text=v_row.original_invocation_attempt_token_sha256::pg_catalog.text
      AND pg_catalog.isfinite(l.acquired_at) AND pg_catalog.isfinite(l.expires_at)
      AND l.expires_at>l.acquired_at
      AND ((l.released_at IS NULL AND l.release_reason IS NULL)
        OR (l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at)
            AND l.released_at>=l.acquired_at AND l.release_reason COLLATE pg_catalog."C"
              IN ('completion','failure','cancel_intent','deadline','lease_expired'))))
    INTO v_n,v_good FROM dayu_platform.job_leases l
    WHERE l.tenant_id=v_row.tenant_id AND l.attempt_id=v_row.original_invocation_attempt_id AND l.fence=v_row.original_invocation_attempt_fence;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_LINEAGE_INVALID';
  END IF;

  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (
    WHERE a.job_run_id=v_row.job_run_id AND a.fence=v_row.completing_attempt_fence
      AND a.lease_token_sha256::pg_catalog.text=v_row.completing_attempt_token_sha256::pg_catalog.text)
    INTO v_n,v_good FROM dayu_platform.job_attempts a
    WHERE a.tenant_id=v_row.tenant_id AND a.id=v_row.completing_attempt_id;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_LINEAGE_INVALID';
  END IF;
  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (
    WHERE l.job_run_id=v_row.job_run_id AND l.token_sha256::pg_catalog.text=v_row.completing_attempt_token_sha256::pg_catalog.text
      AND pg_catalog.isfinite(l.acquired_at) AND pg_catalog.isfinite(l.expires_at)
      AND l.expires_at>l.acquired_at
      AND ((l.released_at IS NULL AND l.release_reason IS NULL)
        OR (l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at)
            AND l.released_at>=l.acquired_at AND l.release_reason COLLATE pg_catalog."C"
              IN ('completion','failure','cancel_intent','deadline','lease_expired'))))
    INTO v_n,v_good FROM dayu_platform.job_leases l
    WHERE l.tenant_id=v_row.tenant_id AND l.attempt_id=v_row.completing_attempt_id AND l.fence=v_row.completing_attempt_fence;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_LINEAGE_INVALID';
  END IF;

  -- 精确 replay 先于任何 fresh authorizing/live/deadline 要求与 clock。
  v_n:=0;
  FOR v_other IN SELECT o.* FROM dayu_platform.agent_run_outcome_commits o
    WHERE o.tenant_id=p_tenant_id AND o.sink_key_sha256=p_sink_key_sha256 LOOP
    v_n:=v_n+1;
  END LOOP;
  IF v_n>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_PERSISTED_INVALID';
  ELSIF v_n=1 THEN
    IF (v_other.tenant_id IS NOT DISTINCT FROM v_row.tenant_id AND v_other.sink_key_sha256 IS NOT DISTINCT FROM v_row.sink_key_sha256 AND v_other.job_run_id IS NOT DISTINCT FROM v_row.job_run_id AND v_other.correlation_id IS NOT DISTINCT FROM v_row.correlation_id AND v_other.reserved_host_run_id IS NOT DISTINCT FROM v_row.reserved_host_run_id AND v_other.original_invocation_attempt_id IS NOT DISTINCT FROM v_row.original_invocation_attempt_id AND v_other.original_invocation_attempt_fence IS NOT DISTINCT FROM v_row.original_invocation_attempt_fence AND v_other.original_invocation_attempt_token_sha256 IS NOT DISTINCT FROM v_row.original_invocation_attempt_token_sha256 AND v_other.completing_attempt_id IS NOT DISTINCT FROM v_row.completing_attempt_id AND v_other.completing_attempt_fence IS NOT DISTINCT FROM v_row.completing_attempt_fence AND v_other.completing_attempt_token_sha256 IS NOT DISTINCT FROM v_row.completing_attempt_token_sha256 AND v_other.host_outcome IS NOT DISTINCT FROM v_row.host_outcome AND v_other.envelope_bytes IS NOT DISTINCT FROM v_row.envelope_bytes AND v_other.envelope_sha256 IS NOT DISTINCT FROM v_row.envelope_sha256 AND v_other.result_schema_name IS NOT DISTINCT FROM v_row.result_schema_name AND v_other.result_schema_version IS NOT DISTINCT FROM v_row.result_schema_version AND v_other.result_document_bytes IS NOT DISTINCT FROM v_row.result_document_bytes AND v_other.result_document_sha256 IS NOT DISTINCT FROM v_row.result_document_sha256) IS NOT TRUE THEN
      RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_INTEGRITY_CONFLICT';
    END IF;
    IF v_other.committed_at IS NULL OR NOT pg_catalog.isfinite(v_other.committed_at)
      OR v_other.committed_at<'0001-01-01 00:00:00+00'::pg_catalog.timestamptz
      OR v_other.committed_at>='10000-01-01 00:00:00+00'::pg_catalog.timestamptz
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_PERSISTED_INVALID'; END IF;
    RETURN NEXT v_other; RETURN;
  END IF;
  IF EXISTS (SELECT 1 FROM dayu_platform.agent_run_outcome_commits o
    WHERE o.tenant_id=p_tenant_id AND o.job_run_id=p_job_run_id
      AND o.correlation_id=p_correlation_id AND o.reserved_host_run_id=p_reserved_host_run_id)
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_INTEGRITY_CONFLICT'; END IF;

  -- 三个 admission 参数不写入原18字段，不改冻结的 initial-completing 身份。
  IF (p_authorizing_attempt_id IS NOT NULL AND p_authorizing_fence BETWEEN 1 AND 9223372036854775807
    AND p_authorizing_token_sha256 IS NOT NULL
    AND pg_catalog.octet_length(p_authorizing_token_sha256)=64
    AND p_authorizing_token_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_INPUT_INVALID'; END IF;
  SELECT j.state,j.current_attempt_number,j.deadline_at
    INTO STRICT v_job_state,v_current_number,v_job_deadline
    FROM dayu_platform.job_runs j WHERE j.tenant_id=p_tenant_id AND j.id=p_job_run_id;
  SELECT pg_catalog.count(*) INTO v_n FROM dayu_platform.job_attempts a
    WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.attempt_number=v_current_number;
  IF v_n<>1 THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST'; END IF;
  SELECT a.id,a.fence,a.lease_token_sha256::pg_catalog.text,a.state,a.lease_expires_at
    INTO STRICT v_current_id,v_current_fence,v_current_token,v_current_state,v_current_expiry
    FROM dayu_platform.job_attempts a WHERE a.tenant_id=p_tenant_id AND a.job_run_id=p_job_run_id
      AND a.attempt_number=v_current_number;
  IF v_current_id IS DISTINCT FROM p_authorizing_attempt_id
    OR v_current_fence IS DISTINCT FROM p_authorizing_fence
    OR v_current_token IS DISTINCT FROM p_authorizing_token_sha256
    OR v_current_state IS DISTINCT FROM 'leased'
    OR v_job_state NOT IN ('leased','cancel_requested')
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST'; END IF;

  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (
    WHERE a.job_run_id=v_row.job_run_id AND a.fence=p_authorizing_fence
      AND a.lease_token_sha256::pg_catalog.text=p_authorizing_token_sha256::pg_catalog.text)
    INTO v_n,v_good FROM dayu_platform.job_attempts a
    WHERE a.tenant_id=v_row.tenant_id AND a.id=p_authorizing_attempt_id;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST';
  END IF;
  SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (
    WHERE l.job_run_id=v_row.job_run_id AND l.token_sha256::pg_catalog.text=p_authorizing_token_sha256::pg_catalog.text
      AND pg_catalog.isfinite(l.acquired_at) AND pg_catalog.isfinite(l.expires_at)
      AND l.expires_at>l.acquired_at
      AND ((l.released_at IS NULL AND l.release_reason IS NULL)
        OR (l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at)
            AND l.released_at>=l.acquired_at AND l.release_reason COLLATE pg_catalog."C"
              IN ('completion','failure','cancel_intent','deadline','lease_expired'))))
    INTO v_n,v_good FROM dayu_platform.job_leases l
    WHERE l.tenant_id=v_row.tenant_id AND l.attempt_id=p_authorizing_attempt_id AND l.fence=p_authorizing_fence;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST';
  END IF;

  IF NOT EXISTS (SELECT 1 FROM dayu_platform.job_leases l
    WHERE l.tenant_id=p_tenant_id AND l.job_run_id=p_job_run_id
      AND l.attempt_id=p_authorizing_attempt_id AND l.fence=p_authorizing_fence
      AND l.token_sha256::pg_catalog.text=p_authorizing_token_sha256
      AND l.released_at IS NULL AND l.release_reason IS NULL)
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST'; END IF;
  -- 全锁后唯一 clock。历史 job_leases.expires_at 不是 renewable expiry。
  v_now:=pg_catalog.clock_timestamp();
  IF NOT pg_catalog.isfinite(v_now) OR v_now<'0001-01-01 00:00:00+00'::pg_catalog.timestamptz
    OR v_now>='10000-01-01 00:00:00+00'::pg_catalog.timestamptz
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_REPOSITORY_FAILURE'; END IF;
  IF v_current_expiry IS NULL OR NOT pg_catalog.isfinite(v_current_expiry) OR v_current_expiry<=v_now
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_LEASE_LOST'; END IF;
  IF v_job_deadline IS NULL OR NOT pg_catalog.isfinite(v_job_deadline) OR v_job_deadline<=v_now
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_DEADLINE_EXCEEDED'; END IF;
  v_row.committed_at:=v_now;
  INSERT INTO dayu_platform.agent_run_outcome_commits AS w (tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at)
    VALUES (v_row.tenant_id,v_row.sink_key_sha256,v_row.job_run_id,v_row.correlation_id,v_row.reserved_host_run_id,v_row.original_invocation_attempt_id,v_row.original_invocation_attempt_fence,v_row.original_invocation_attempt_token_sha256,v_row.completing_attempt_id,v_row.completing_attempt_fence,v_row.completing_attempt_token_sha256,v_row.host_outcome,v_row.envelope_bytes,v_row.envelope_sha256,v_row.result_schema_name,v_row.result_schema_version,v_row.result_document_bytes,v_row.result_document_sha256,v_row.committed_at) RETURNING w.tenant_id,w.sink_key_sha256,w.job_run_id,w.correlation_id,w.reserved_host_run_id,w.original_invocation_attempt_id,w.original_invocation_attempt_fence,w.original_invocation_attempt_token_sha256,w.completing_attempt_id,w.completing_attempt_fence,w.completing_attempt_token_sha256,w.host_outcome,w.envelope_bytes,w.envelope_sha256,w.result_schema_name,w.result_schema_version,w.result_document_bytes,w.result_document_sha256,w.committed_at INTO STRICT v_other;
  IF v_other IS DISTINCT FROM v_row THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_PERSISTED_INVALID';
  END IF;
  v_n:=0;
  FOR v_other IN SELECT o.* FROM dayu_platform.agent_run_outcome_commits o
    WHERE o.tenant_id=p_tenant_id AND o.sink_key_sha256=p_sink_key_sha256 LOOP
    v_n:=v_n+1;
  END LOOP;
  IF v_n<>1 OR v_other IS DISTINCT FROM v_row THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_PERSISTED_INVALID';
  END IF;
  RETURN NEXT v_other; RETURN;
END;
$f0_commit$;

CREATE FUNCTION dayu_platform.read_agent_run_outcome_v1(
  p_tenant_id pg_catalog.uuid,p_sink_key_sha256 pg_catalog.text
) RETURNS SETOF dayu_platform.agent_run_outcome_commits
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE CALLED ON NULL INPUT SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform SET row_security=on
AS $f0_read$
DECLARE

  v_row dayu_platform.agent_run_outcome_commits;
  v_other dayu_platform.agent_run_outcome_commits;
  v_corr dayu_platform.agent_run_correlations;
  v_context pg_catalog.uuid;
  v_n pg_catalog.int8;
  v_seen pg_catalog.int8;
  v_good pg_catalog.int8;
  v_error pg_catalog.text;
  v_j pg_catalog.json;
  v_json_text pg_catalog.text;
  v_env_expected pg_catalog.text;
  v_document_preimage pg_catalog.text;
  v_sink_preimage pg_catalog.text;
  v_history_b64 pg_catalog.text;
  v_history_bytes pg_catalog.bytea;
  v_terminal pg_catalog.text;
  v_run_q pg_catalog.text;
  v_schema_q pg_catalog.text;
  v_q pg_catalog.text;
  v_input pg_catalog.text;
  v_ch pg_catalog.text;
  v_code pg_catalog.int4;
  v_i pg_catalog.int4;
  v_index pg_catalog.int4;
  v_ws pg_catalog.text;
  v_job_state pg_catalog.text;
  v_current_number pg_catalog.int4;
  v_job_deadline pg_catalog.timestamptz;
  v_now pg_catalog.timestamptz;
  v_current_id pg_catalog.uuid;
  v_current_fence pg_catalog.int8;
  v_current_token pg_catalog.text;
  v_current_state pg_catalog.text;
  v_current_expiry pg_catalog.timestamptz;

  v_rows dayu_platform.agent_run_outcome_commits[];
BEGIN

  -- ACL 不是 tenant 证明；运行调用者须是非超管 app login。
  IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles r
    WHERE r.rolname=SESSION_USER AND NOT r.rolsuper AND NOT r.rolbypassrls
      AND pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_app','MEMBER')
      AND NOT pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_audit','MEMBER')
      AND NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles x
        WHERE x.rolname='dayu_platform_system_executor'
          AND pg_catalog.pg_has_role(SESSION_USER,x.oid,'MEMBER')
      )
  ) THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_CALLER_INVALID';
  END IF;
  BEGIN
    v_context:=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::pg_catalog.uuid;
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH';
  END;
  IF p_tenant_id IS NULL OR v_context IS DISTINCT FROM p_tenant_id THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH';
  END IF;

  IF p_sink_key_sha256 IS NULL OR pg_catalog.octet_length(p_sink_key_sha256)<>64
    OR p_sink_key_sha256 COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$'
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_INPUT_INVALID'; END IF;
  WITH selected AS MATERIALIZED (
    SELECT o.* FROM dayu_platform.agent_run_outcome_commits o
    WHERE o.tenant_id=p_tenant_id AND o.sink_key_sha256=p_sink_key_sha256
  ), checked AS MATERIALIZED (
    SELECT o.*,
      (SELECT pg_catalog.count(*) FROM dayu_platform.organizations t WHERE t.id=o.tenant_id) AS root_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_runs j
        WHERE j.tenant_id=o.tenant_id AND j.id=o.job_run_id) AS job_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.agent_run_correlations c
        WHERE c.tenant_id=o.tenant_id AND c.id=o.correlation_id) AS correlation_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.agent_run_correlations c
        WHERE c.tenant_id=o.tenant_id AND c.job_run_id=o.job_run_id AND c.id=o.correlation_id
          AND c.reserved_host_run_id=o.reserved_host_run_id
          AND c.original_invocation_attempt_id=o.original_invocation_attempt_id
          AND c.original_invocation_attempt_fence=o.original_invocation_attempt_fence
          AND c.original_invocation_attempt_token_sha256=o.original_invocation_attempt_token_sha256
          AND (c.sink_key_sha256 IS NULL OR c.sink_key_sha256=o.sink_key_sha256)) AS exact_correlation_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_attempts a WHERE a.tenant_id=o.tenant_id AND a.id=o.original_invocation_attempt_id) AS orig_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_attempts a WHERE a.tenant_id=o.tenant_id AND a.id=o.original_invocation_attempt_id AND a.job_run_id=o.job_run_id AND a.fence=o.original_invocation_attempt_fence AND a.lease_token_sha256=o.original_invocation_attempt_token_sha256) AS orig_exact_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_leases l WHERE l.tenant_id=o.tenant_id AND l.attempt_id=o.original_invocation_attempt_id AND l.fence=o.original_invocation_attempt_fence) AS orig_lease_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_leases l WHERE l.tenant_id=o.tenant_id AND l.job_run_id=o.job_run_id AND l.attempt_id=o.original_invocation_attempt_id AND l.fence=o.original_invocation_attempt_fence AND l.token_sha256=o.original_invocation_attempt_token_sha256 AND pg_catalog.isfinite(l.acquired_at) AND pg_catalog.isfinite(l.expires_at) AND l.expires_at>l.acquired_at AND ((l.released_at IS NULL AND l.release_reason IS NULL) OR (l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at>=l.acquired_at AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS orig_lease_exact_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_attempts a WHERE a.tenant_id=o.tenant_id AND a.id=o.completing_attempt_id) AS comp_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_attempts a WHERE a.tenant_id=o.tenant_id AND a.id=o.completing_attempt_id AND a.job_run_id=o.job_run_id AND a.fence=o.completing_attempt_fence AND a.lease_token_sha256=o.completing_attempt_token_sha256) AS comp_exact_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_leases l WHERE l.tenant_id=o.tenant_id AND l.attempt_id=o.completing_attempt_id AND l.fence=o.completing_attempt_fence) AS comp_lease_count,
      (SELECT pg_catalog.count(*) FROM dayu_platform.job_leases l WHERE l.tenant_id=o.tenant_id AND l.job_run_id=o.job_run_id AND l.attempt_id=o.completing_attempt_id AND l.fence=o.completing_attempt_fence AND l.token_sha256=o.completing_attempt_token_sha256 AND pg_catalog.isfinite(l.acquired_at) AND pg_catalog.isfinite(l.expires_at) AND l.expires_at>l.acquired_at AND ((l.released_at IS NULL AND l.release_reason IS NULL) OR (l.released_at IS NOT NULL AND pg_catalog.isfinite(l.released_at) AND l.released_at>=l.acquired_at AND l.release_reason COLLATE pg_catalog."C" IN ('completion','failure','cancel_intent','deadline','lease_expired')))) AS comp_lease_exact_count
    FROM selected o
  ) SELECT pg_catalog.count(*),pg_catalog.count(*) FILTER (WHERE
    root_count=1 AND job_count=1 AND correlation_count=1 AND exact_correlation_count=1
    AND orig_count=1 AND orig_exact_count=1 AND orig_lease_count=1 AND orig_lease_exact_count=1
    AND comp_count=1 AND comp_exact_count=1 AND comp_lease_count=1 AND comp_lease_exact_count=1),
    COALESCE(pg_catalog.array_agg(ROW(x.tenant_id,x.sink_key_sha256,x.job_run_id,x.correlation_id,x.reserved_host_run_id,x.original_invocation_attempt_id,x.original_invocation_attempt_fence,x.original_invocation_attempt_token_sha256,x.completing_attempt_id,x.completing_attempt_fence,x.completing_attempt_token_sha256,x.host_outcome,x.envelope_bytes,x.envelope_sha256,x.result_schema_name,x.result_schema_version,x.result_document_bytes,x.result_document_sha256,x.committed_at)::dayu_platform.agent_run_outcome_commits),
      ARRAY[]::dayu_platform.agent_run_outcome_commits[])
    INTO v_n,v_good,v_rows FROM checked x;
  IF v_n=0 THEN RETURN; END IF;
  IF v_n<>1 OR v_good<>1 THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_PERSISTED_INVALID';
  END IF;
  v_row:=v_rows[1];
  v_error:='AGENT_OUTCOME_PERSISTED_INVALID';

  -- C2 原始标量域：不补全、不截断、不把摘要当事实授权。
  IF (v_row.tenant_id IS NOT NULL AND v_row.sink_key_sha256 IS NOT NULL AND v_row.job_run_id IS NOT NULL AND v_row.correlation_id IS NOT NULL AND v_row.reserved_host_run_id IS NOT NULL AND v_row.original_invocation_attempt_id IS NOT NULL AND v_row.original_invocation_attempt_fence IS NOT NULL AND v_row.original_invocation_attempt_token_sha256 IS NOT NULL AND v_row.completing_attempt_id IS NOT NULL AND v_row.completing_attempt_fence IS NOT NULL AND v_row.completing_attempt_token_sha256 IS NOT NULL AND v_row.host_outcome IS NOT NULL AND v_row.envelope_bytes IS NOT NULL AND v_row.envelope_sha256 IS NOT NULL AND v_row.result_schema_name IS NOT NULL AND v_row.result_schema_version IS NOT NULL AND v_row.result_document_bytes IS NOT NULL AND v_row.result_document_sha256 IS NOT NULL) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  IF ((pg_catalog.octet_length(v_row.sink_key_sha256::pg_catalog.text)=64 AND v_row.sink_key_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.original_invocation_attempt_token_sha256::pg_catalog.text)=64 AND v_row.original_invocation_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.completing_attempt_token_sha256::pg_catalog.text)=64 AND v_row.completing_attempt_token_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.envelope_sha256::pg_catalog.text)=64 AND v_row.envelope_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') AND (pg_catalog.octet_length(v_row.result_document_sha256::pg_catalog.text)=64 AND v_row.result_document_sha256::pg_catalog.text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;
  v_ws:=pg_catalog.chr(9)||pg_catalog.chr(10)||pg_catalog.chr(11)||pg_catalog.chr(12)
        ||pg_catalog.chr(13)||pg_catalog.chr(28)||pg_catalog.chr(29)||pg_catalog.chr(30)
        ||pg_catalog.chr(31)||pg_catalog.chr(32)||pg_catalog.chr(133)||pg_catalog.chr(160)
        ||pg_catalog.chr(5760)||pg_catalog.chr(8192)||pg_catalog.chr(8193)
        ||pg_catalog.chr(8194)||pg_catalog.chr(8195)||pg_catalog.chr(8196)
        ||pg_catalog.chr(8197)||pg_catalog.chr(8198)||pg_catalog.chr(8199)
        ||pg_catalog.chr(8200)||pg_catalog.chr(8201)||pg_catalog.chr(8202)
        ||pg_catalog.chr(8232)||pg_catalog.chr(8233)||pg_catalog.chr(8239)
        ||pg_catalog.chr(8287)||pg_catalog.chr(12288);
  IF (
    v_row.original_invocation_attempt_fence BETWEEN 1 AND 9223372036854775807
    AND v_row.completing_attempt_fence BETWEEN 1 AND 9223372036854775807
    AND v_row.result_schema_version BETWEEN 1 AND 2147483647
    AND pg_catalog.char_length(v_row.reserved_host_run_id) BETWEEN 1 AND 256
    AND pg_catalog.octet_length(pg_catalog.convert_to(v_row.reserved_host_run_id,'UTF8')) BETWEEN 1 AND 256
    AND v_row.reserved_host_run_id=pg_catalog.btrim(v_row.reserved_host_run_id,v_ws)
    AND v_row.reserved_host_run_id IS NFC NORMALIZED
    AND pg_catalog.char_length(v_row.result_schema_name) BETWEEN 1 AND 96
    AND pg_catalog.octet_length(pg_catalog.convert_to(v_row.result_schema_name,'UTF8')) BETWEEN 1 AND 96
    AND v_row.result_schema_name=pg_catalog.btrim(v_row.result_schema_name,v_ws)
    AND v_row.result_schema_name IS NFC NORMALIZED
    AND pg_catalog.octet_length(v_row.envelope_bytes) BETWEEN 1 AND 131072
    AND pg_catalog.octet_length(v_row.result_document_bytes) BETWEEN 1 AND 65536
    AND v_row.host_outcome IN ('NO_SEND_PROVEN','RESULT_COMMITTED','HOST_FAILED',
      'HOST_CANCELLED','HOST_UNSETTLED','SINK_COMMIT_UNKNOWN','INTEGRITY_QUARANTINED')
  ) IS NOT TRUE THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END IF;

  -- C0/C2 同一 JSON 字符串规则的窄投影：只编码 run/schema 两个标量。
  -- 不调用 jsonb::text，不解析或重新生成 opaque AppResult 树。
  FOR v_index IN 1..2 LOOP
    IF v_index=1 THEN v_input:=v_row.reserved_host_run_id;
    ELSE v_input:=v_row.result_schema_name; END IF;
    v_q:='"';
    FOR v_i IN 1..pg_catalog.char_length(v_input) LOOP
      v_ch:=pg_catalog.substr(v_input,v_i,1); v_code:=pg_catalog.ascii(v_ch);
      CASE v_code
        WHEN 34 THEN v_q:=v_q||pg_catalog.chr(92)||'"';
        WHEN 92 THEN v_q:=v_q||pg_catalog.chr(92)||pg_catalog.chr(92);
        WHEN 8 THEN v_q:=v_q||pg_catalog.chr(92)||'b';
        WHEN 9 THEN v_q:=v_q||pg_catalog.chr(92)||'t';
        WHEN 10 THEN v_q:=v_q||pg_catalog.chr(92)||'n';
        WHEN 12 THEN v_q:=v_q||pg_catalog.chr(92)||'f';
        WHEN 13 THEN v_q:=v_q||pg_catalog.chr(92)||'r';
        ELSE
          IF v_code<32 THEN
            v_q:=v_q||pg_catalog.chr(92)||'u'||pg_catalog.lpad(pg_catalog.to_hex(v_code),4,'0');
          ELSE v_q:=v_q||v_ch; END IF;
      END CASE;
    END LOOP;
    v_q:=v_q||'"';
    IF v_index=1 THEN v_run_q:=v_q; ELSE v_schema_q:=v_q; END IF;
  END LOOP;
  v_sink_preimage:='{"correlation_id":"'||pg_catalog.replace(v_row.correlation_id::pg_catalog.text,'-','')
    ||'","job_run_id":"'||pg_catalog.replace(v_row.job_run_id::pg_catalog.text,'-','')
    ||'","reserved_host_run_id":'||v_run_q||',"schema_version":1,"tenant_id":"'
    ||pg_catalog.replace(v_row.tenant_id::pg_catalog.text,'-','')||'"}';
  v_document_preimage:='{"canonical_bytes":"'
    ||pg_catalog.replace(pg_catalog.encode(v_row.result_document_bytes,'base64'),pg_catalog.chr(10),'')
    ||'","schema_name":'||v_schema_q||',"schema_version":'||v_row.result_schema_version::pg_catalog.text||'}';
  IF v_row.sink_key_sha256::pg_catalog.text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.sink-key/v1','UTF8')||pg_catalog.decode('00','hex')
      ||pg_catalog.convert_to(v_sink_preimage,'UTF8')),'hex')
    OR v_row.envelope_sha256::pg_catalog.text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.outcome-envelope/v1','UTF8')||pg_catalog.decode('00','hex')
      ||v_row.envelope_bytes),'hex')
    OR v_row.result_document_sha256::pg_catalog.text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.outcome-document/v1','UTF8')||pg_catalog.decode('00','hex')
      ||pg_catalog.convert_to(v_document_preimage,'UTF8')),'hex')
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;

  -- 只验证 envelope 顶层二十个标量/opaque bytes 的 exact wire 对应。
  -- 完整 C1 历史/evidence/schema 解释由唯一 typed adapter 重用 accepted parser。
  BEGIN
    v_json_text:=pg_catalog.convert_from(v_row.envelope_bytes,'UTF8');
    v_j:=v_json_text::pg_catalog.json;
    IF pg_catalog.json_typeof(v_j) IS DISTINCT FROM 'object' THEN
      RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
    END IF;
    SELECT pg_catalog.count(*),pg_catalog.count(DISTINCT e.key) INTO v_n,v_seen
    FROM pg_catalog.json_each(v_j) AS e;
    IF v_n<>20 OR v_seen<>20 OR EXISTS (
      SELECT 1 FROM pg_catalog.json_each(v_j) AS e WHERE e.key<>ALL(ARRAY[
        'schema_version','tenant_id','job_run_id','correlation_id','reserved_host_run_id',
        'sink_key_sha256','original_attempt_id','original_fence','original_token_sha256',
        'initial_completing_attempt_id','initial_completing_fence','initial_completing_token_sha256',
        'host_invocation_outcome','result_schema_name','result_schema_version',
        'result_canonical_bytes','result_sha256','lifecycle_receipt_set_canonical_bytes',
        'lifecycle_receipt_set_sha256','terminal_ordinal']::pg_catalog.text[])
    ) THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    v_history_b64:=v_j->>'lifecycle_receipt_set_canonical_bytes';
    v_terminal:=v_j->>'terminal_ordinal';
    IF pg_catalog.json_typeof(v_j->'lifecycle_receipt_set_canonical_bytes') IS DISTINCT FROM 'string'
      OR pg_catalog.json_typeof(v_j->'lifecycle_receipt_set_sha256') IS DISTINCT FROM 'string'
      OR pg_catalog.json_typeof(v_j->'terminal_ordinal') IS DISTINCT FROM 'number'
      OR pg_catalog.octet_length(v_j->>'lifecycle_receipt_set_sha256')<>64
      OR (v_j->>'lifecycle_receipt_set_sha256') COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$'
      OR v_terminal COLLATE pg_catalog."C" !~ '^[1-9][0-9]{0,18}$'
      OR v_terminal::pg_catalog.numeric>9223372036854775807
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    v_history_bytes:=pg_catalog.decode(v_history_b64,'base64');
    IF pg_catalog.octet_length(v_history_bytes) NOT BETWEEN 1 AND 61440
      OR v_history_b64 IS DISTINCT FROM pg_catalog.replace(
        pg_catalog.encode(v_history_bytes,'base64'),pg_catalog.chr(10),'')
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    IF (v_j->>'lifecycle_receipt_set_sha256') IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
      pg_catalog.convert_to('dayu.agent.provider-receipt-set/v1','UTF8')||pg_catalog.decode('00','hex')
      ||v_history_bytes),'hex')
    THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error; END IF;
    SELECT '{'||pg_catalog.string_agg('"'||a.key||'":'||a.value,',' ORDER BY a.key COLLATE pg_catalog."C")||'}'
      INTO v_env_expected FROM (VALUES
        ('schema_version','1'),
        ('tenant_id','"'||pg_catalog.replace(v_row.tenant_id::pg_catalog.text,'-','')||'"'),
        ('job_run_id','"'||pg_catalog.replace(v_row.job_run_id::pg_catalog.text,'-','')||'"'),
        ('correlation_id','"'||pg_catalog.replace(v_row.correlation_id::pg_catalog.text,'-','')||'"'),
        ('reserved_host_run_id',v_run_q),
        ('sink_key_sha256','"'||v_row.sink_key_sha256::pg_catalog.text||'"'),
        ('original_attempt_id','"'||pg_catalog.replace(v_row.original_invocation_attempt_id::pg_catalog.text,'-','')||'"'),
        ('original_fence',v_row.original_invocation_attempt_fence::pg_catalog.text),
        ('original_token_sha256','"'||v_row.original_invocation_attempt_token_sha256::pg_catalog.text||'"'),
        ('initial_completing_attempt_id','"'||pg_catalog.replace(v_row.completing_attempt_id::pg_catalog.text,'-','')||'"'),
        ('initial_completing_fence',v_row.completing_attempt_fence::pg_catalog.text),
        ('initial_completing_token_sha256','"'||v_row.completing_attempt_token_sha256::pg_catalog.text||'"'),
        ('host_invocation_outcome','"'||v_row.host_outcome::pg_catalog.text||'"'),
        ('result_schema_name',v_schema_q),
        ('result_schema_version',v_row.result_schema_version::pg_catalog.text),
        ('result_canonical_bytes','"'||pg_catalog.replace(pg_catalog.encode(v_row.result_document_bytes,'base64'),pg_catalog.chr(10),'')||'"'),
        ('result_sha256','"'||v_row.result_document_sha256::pg_catalog.text||'"'),
        ('lifecycle_receipt_set_canonical_bytes','"'||v_history_b64||'"'),
        ('lifecycle_receipt_set_sha256','"'||(v_j->>'lifecycle_receipt_set_sha256')||'"'),
        ('terminal_ordinal',v_terminal)
      ) AS a(key,value);
    IF v_row.envelope_bytes IS DISTINCT FROM pg_catalog.convert_to(v_env_expected,'UTF8') THEN
      RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
    END IF;
  EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=v_error;
  END;

  IF v_row.committed_at IS NULL OR NOT pg_catalog.isfinite(v_row.committed_at)
    OR v_row.committed_at<'0001-01-01 00:00:00+00'::pg_catalog.timestamptz
    OR v_row.committed_at>='10000-01-01 00:00:00+00'::pg_catalog.timestamptz
  THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='AGENT_OUTCOME_PERSISTED_INVALID'; END IF;
  RETURN NEXT v_row; RETURN;
END;
$f0_read$;
"""

_PRIVATE_OUTCOME_ACL = r"""ALTER FUNCTION dayu_platform.commit_agent_run_outcome_v1(uuid,text,uuid,uuid,text,uuid,bigint,text,uuid,bigint,text,text,bytea,text,text,integer,bytea,text,uuid,bigint,text) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.read_agent_run_outcome_v1(uuid,text) OWNER TO dayu_platform_function_owner;
REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.commit_agent_run_outcome_v1(uuid,text,uuid,uuid,text,uuid,bigint,text,uuid,bigint,text,text,bytea,text,text,integer,bytea,text,uuid,bigint,text) FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
REVOKE ALL PRIVILEGES ON FUNCTION dayu_platform.read_agent_run_outcome_v1(uuid,text) FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
"""

_RUNTIME_OUTCOME_ACL = r"""GRANT EXECUTE ON FUNCTION dayu_platform.commit_agent_run_outcome_v1(uuid,text,uuid,uuid,text,uuid,bigint,text,uuid,bigint,text,text,bytea,text,text,integer,bytea,text,uuid,bigint,text) TO dayu_platform_app,dayu_platform_function_owner;
GRANT EXECUTE ON FUNCTION dayu_platform.read_agent_run_outcome_v1(uuid,text) TO dayu_platform_app,dayu_platform_function_owner;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_platform_function_owner;
REVOKE ALL PRIVILEGES ON TABLE dayu_platform.agent_run_outcome_commits FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
REVOKE SELECT(tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at),INSERT(tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at),UPDATE(tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at),REFERENCES(tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at)
  ON dayu_platform.agent_run_outcome_commits FROM PUBLIC,dayu_platform_app,dayu_platform_audit;
GRANT SELECT ON TABLE dayu_platform.agent_run_outcome_commits TO dayu_platform_audit;
GRANT SELECT(tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at),INSERT(tenant_id,sink_key_sha256,job_run_id,correlation_id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,completing_attempt_id,completing_attempt_fence,completing_attempt_token_sha256,host_outcome,envelope_bytes,envelope_sha256,result_schema_name,result_schema_version,result_document_bytes,result_document_sha256,committed_at) ON dayu_platform.agent_run_outcome_commits TO dayu_platform_function_owner;
"""
