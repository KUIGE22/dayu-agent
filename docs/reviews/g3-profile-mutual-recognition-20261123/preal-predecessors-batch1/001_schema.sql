-- 授权扩展：原88表保留，新建1张请求表；不自动建立任何用户或业务grant。
-- 仅由既有授权migration owner在单一事务内按文件序安装；本源码包未执行。
CREATE SCHEMA dayu_shadow_execution AUTHORIZATION dayu_platform_function_owner;
REVOKE ALL ON SCHEMA dayu_shadow_execution FROM PUBLIC;

CREATE TYPE dayu_shadow_execution.economic_effect_ref_v1 AS (
 economic_operation_key_sha256 character(64), economic_commit_ordinal bigint,
 economic_manifest_root_sha256 character(64), economic_commit_sha256 character(64),
 effect_id uuid, effect_version bigint, effect_sha256 character(64)
);
CREATE TYPE dayu_shadow_execution.ledger_transaction_ref_v1 AS (
 ledger_transaction_id uuid, transaction_version bigint,
 transaction_fingerprint character(64), economic_commit_ordinal bigint,
 economic_transaction_ordinal integer
);
CREATE TYPE dayu_shadow_execution.shadow_commit_result_v1 AS (
 tenant_id uuid, request_id uuid, job_run_id uuid, proposal_id uuid,
 proposal_version bigint, proposal_sha256 character(64),
 effects dayu_shadow_execution.economic_effect_ref_v1[],
 transactions dayu_shadow_execution.ledger_transaction_ref_v1[],
 result_bytes bytea, result_sha256 character(64), replayed boolean
);
ALTER TYPE dayu_shadow_execution.economic_effect_ref_v1 OWNER TO dayu_platform_function_owner;
ALTER TYPE dayu_shadow_execution.ledger_transaction_ref_v1 OWNER TO dayu_platform_function_owner;
ALTER TYPE dayu_shadow_execution.shadow_commit_result_v1 OWNER TO dayu_platform_function_owner;

CREATE TABLE dayu_shadow_execution.shadow_execution_requests (
 tenant_id uuid NOT NULL, request_id uuid NOT NULL, job_run_id uuid NOT NULL,
 definition_id uuid NOT NULL, actor_id uuid NOT NULL, token_id uuid NOT NULL,
 permission_key text NOT NULL, proposal_id uuid NOT NULL, proposal_version bigint NOT NULL,
 proposal_sha256 character(64) NOT NULL, source_refs_sha256 character(64) NOT NULL,
 job_payload_sha256 character(64) NOT NULL, job_request_fingerprint character(64) NOT NULL,
 idempotency_key text NOT NULL, available_at timestamptz NOT NULL, deadline_at timestamptz NOT NULL,
 auth_checked_at timestamptz NOT NULL, enqueue_user_role_id uuid NOT NULL,
 enqueue_role_id uuid NOT NULL, enqueue_role_permission_id uuid NOT NULL,
 enqueue_permission_id uuid NOT NULL, request_record_sha256 character(64) NOT NULL,
 created_at timestamptz NOT NULL,
 CONSTRAINT pk_shadow_execution_requests PRIMARY KEY (tenant_id,request_id),
 CONSTRAINT uq_shadow_execution_requests_job UNIQUE (tenant_id,job_run_id),
 CONSTRAINT fk_shadow_request_tenant FOREIGN KEY (tenant_id) REFERENCES dayu_platform.organizations(id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
 CONSTRAINT fk_shadow_request_actor FOREIGN KEY (tenant_id,actor_id) REFERENCES dayu_platform.users(tenant_id,id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
 CONSTRAINT fk_shadow_request_token FOREIGN KEY (tenant_id,token_id) REFERENCES dayu_platform.api_tokens(tenant_id,id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
 CONSTRAINT fk_shadow_request_job FOREIGN KEY (tenant_id,job_run_id) REFERENCES dayu_platform.job_runs(tenant_id,id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
 CONSTRAINT fk_shadow_request_definition FOREIGN KEY (tenant_id,definition_id) REFERENCES dayu_platform.job_definitions(tenant_id,id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
 CONSTRAINT fk_shadow_request_proposal FOREIGN KEY (tenant_id,proposal_id,proposal_version) REFERENCES dayu_platform.trade_proposals(tenant_id,proposal_id,proposal_version) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
 CONSTRAINT ck_shadow_request_permission CHECK (permission_key='investment.shadow.simulation.execute'),
 CONSTRAINT ck_shadow_request_version CHECK (proposal_version>0),
 CONSTRAINT ck_shadow_request_idempotency CHECK (idempotency_key='shadow-execution/v1/'||request_id::text),
 CONSTRAINT ck_shadow_request_times CHECK (available_at<deadline_at AND auth_checked_at=created_at),
 CONSTRAINT ck_shadow_request_hashes CHECK (
 proposal_sha256::text~'^[0-9a-f]{64}$' AND source_refs_sha256::text~'^[0-9a-f]{64}$'
 AND job_payload_sha256::text~'^[0-9a-f]{64}$' AND job_request_fingerprint::text~'^[0-9a-f]{64}$'
 AND request_record_sha256::text~'^[0-9a-f]{64}$')
);
ALTER TABLE dayu_shadow_execution.shadow_execution_requests OWNER TO dayu_platform_function_owner;
ALTER TABLE dayu_shadow_execution.shadow_execution_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.shadow_execution_requests FORCE ROW LEVEL SECURITY;
CREATE POLICY shadow_request_owner_select ON dayu_shadow_execution.shadow_execution_requests
 FOR SELECT TO dayu_platform_function_owner
 USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
CREATE POLICY shadow_request_owner_insert ON dayu_shadow_execution.shadow_execution_requests
 FOR INSERT TO dayu_platform_function_owner
 WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_shadow_execution.shadow_execution_requests FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_execution._immutable_request_v1() RETURNS trigger
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
 AS $fn$
BEGIN
 RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_REQUEST_IMMUTABLE';
END;
$fn$;
ALTER FUNCTION dayu_shadow_execution._immutable_request_v1() OWNER TO dayu_platform_function_owner;
CREATE TRIGGER shadow_execution_request_immutable BEFORE UPDATE OR DELETE
 ON dayu_shadow_execution.shadow_execution_requests FOR EACH ROW
 EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
