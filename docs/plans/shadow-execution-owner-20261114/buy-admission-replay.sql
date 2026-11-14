-- Isolated owner continuation. Retention and the original economic write share one transaction.
-- The five-key helpers require the current raw-token-authenticated execute statement.
CREATE TABLE dayu_shadow_execution.buy_admission_replay_v1 (
    tenant_id uuid NOT NULL,
    request_id uuid NOT NULL,
    request_record_sha256 char(64) NOT NULL CHECK (request_record_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    producer_rule_version bigint NOT NULL,
    config_version bigint NOT NULL,
    config_hash char(64) NOT NULL CHECK (config_hash COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    pre_e_bytes bytea NOT NULL,
    operation_key char(64) NOT NULL CHECK (operation_key COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    anchor dayu_platform.shadow_projection_receipts NOT NULL,
    occurred_at timestamptz NOT NULL CHECK (pg_catalog.isfinite(occurred_at)),
    result dayu_shadow_execution.shadow_commit_result_v1 NOT NULL,
    PRIMARY KEY (tenant_id,request_id),
    UNIQUE (tenant_id,operation_key),
    FOREIGN KEY (tenant_id,request_id)
        REFERENCES dayu_shadow_execution.shadow_execution_requests (tenant_id,request_id) MATCH FULL ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,producer_rule_version,config_version,config_hash)
        REFERENCES dayu_fill_control.producer_config_v1 (tenant_id,producer_rule_version,config_version,config_hash)
        MATCH FULL ON DELETE RESTRICT
);

ALTER TABLE dayu_shadow_execution.buy_admission_replay_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.buy_admission_replay_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY buy_admission_replay_v1_read ON dayu_shadow_execution.buy_admission_replay_v1
FOR SELECT TO dayu_platform_function_owner
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
CREATE POLICY buy_admission_replay_v1_retain ON dayu_shadow_execution.buy_admission_replay_v1
FOR INSERT TO dayu_platform_function_owner
WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON TABLE dayu_shadow_execution.buy_admission_replay_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON TABLE dayu_shadow_execution.buy_admission_replay_v1 TO dayu_platform_function_owner;

CREATE TRIGGER buy_admission_replay_v1_no_change
BEFORE UPDATE OR DELETE ON dayu_shadow_execution.buy_admission_replay_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER buy_admission_replay_v1_no_truncate
BEFORE TRUNCATE ON dayu_shadow_execution.buy_admission_replay_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.buy_admission_replay_v1 ENABLE ALWAYS TRIGGER buy_admission_replay_v1_no_change;
ALTER TABLE dayu_shadow_execution.buy_admission_replay_v1 ENABLE ALWAYS TRIGGER buy_admission_replay_v1_no_truncate;

CREATE FUNCTION dayu_shadow_execution._assert_buy_admission_replay_v1(
    p_request dayu_shadow_execution.shadow_execution_requests,
    p_replay dayu_shadow_execution.buy_admission_replay_v1
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    simulation dayu_platform.quant_artifacts%ROWTYPE;
    actual_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    effect_ref dayu_shadow_execution.economic_effect_ref_v1;
    transaction_ref dayu_shadow_execution.ledger_transaction_ref_v1;
    pre_e json;
    intent_root char(64);
    invalid constant text:='SHADOW_BUY_ADMISSION_REPLAY_INVALID';
BEGIN
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_request.tenant_id,p_request.request_id);
    IF ROW(p_replay.tenant_id,p_replay.request_id,p_replay.request_record_sha256,
           p_replay.producer_rule_version,p_replay.config_version,p_replay.config_hash)
       IS DISTINCT FROM ROW(p_request.tenant_id,p_request.request_id,p_request.request_record_sha256,
                            config.producer_rule_version,config.config_version,config.config_hash)
       OR pg_catalog.cardinality((p_replay.result).effects) IS DISTINCT FROM 1
       OR pg_catalog.cardinality((p_replay.result).transactions) IS DISTINCT FROM 1
       OR (p_replay.result).replayed IS DISTINCT FROM false
       OR p_replay.occurred_at IS DISTINCT FROM (p_replay.anchor).created_at
       OR (p_replay.anchor).tenant_id IS DISTINCT FROM p_replay.tenant_id
       OR (p_replay.anchor).subject_kind IS DISTINCT FROM 'ECONOMIC_COMMIT'
       OR (p_replay.anchor).economic_operation_kind IS DISTINCT FROM 'ADMISSION'
       OR (p_replay.anchor).economic_commit_ordinal IS DISTINCT FROM 2
       OR (p_replay.anchor).prior_commit_ordinal IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    pre_e:=dayu_platform.parse_pg_retained_canonical_document_v1(p_replay.pre_e_bytes);
    IF pg_catalog.json_typeof(pre_e) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF pg_catalog.json_array_length(pre_e)<>18
       OR (pre_e->0)::jsonb IS DISTINCT FROM '[{"name":"schema_version","sql_type":"integer","value":5}]'::jsonb
       OR (pre_e->1)::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_array(
            pg_catalog.jsonb_build_object('name','tenant_id','sql_type','uuid','value',p_request.tenant_id),
            pg_catalog.jsonb_build_object('name','request_id','sql_type','uuid','value',p_request.request_id),
            pg_catalog.jsonb_build_object('name','request_record_sha256','sql_type','char(64)',
                                         'value',p_request.request_record_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    simulation:=dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(p_request.tenant_id,p_request.request_id);
    IF (pre_e->2)::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_array(
            pg_catalog.jsonb_build_object('name','tenant_id','sql_type','uuid','value',simulation.tenant_id),
            pg_catalog.jsonb_build_object('name','artifact_id','sql_type','uuid','value',simulation.artifact_id),
            pg_catalog.jsonb_build_object('name','artifact_version','sql_type','bigint','value',simulation.artifact_version),
            pg_catalog.jsonb_build_object('name','content_sha256','sql_type','char(64)',
                                         'value',simulation.artifact_content_sha256),
            pg_catalog.jsonb_build_object('name','schema_name','sql_type','varchar(96)','value',simulation.schema_name),
            pg_catalog.jsonb_build_object('name','schema_version','sql_type','integer','value',simulation.schema_version),
            pg_catalog.jsonb_build_object('name','state','sql_type','varchar(8)','value',simulation.state)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    intent_root:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_PRE_E_INTENT_V5',p_replay.pre_e_bytes);
    IF p_replay.operation_key IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_OPERATION_KEY_V5',pg_catalog.convert_to(intent_root::text,'UTF8'))
       OR p_replay.operation_key IS DISTINCT FROM (p_replay.anchor).economic_operation_key_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO STRICT actual_anchor FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.projection_receipt_id,r.projection_receipt_version)
        = (p_replay.tenant_id,(p_replay.anchor).projection_receipt_id,(p_replay.anchor).projection_receipt_version);
    IF pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(actual_anchor),'UTF8')
       IS DISTINCT FROM pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(p_replay.anchor),'UTF8') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        = (actual_anchor.tenant_id,actual_anchor.experiment_id,actual_anchor.experiment_version,
           actual_anchor.experiment_config_sha256,actual_anchor.arm_id,actual_anchor.arm_code,
           actual_anchor.portfolio_id,actual_anchor.portfolio_version,actual_anchor.portfolio_sha256);
    IF portfolio.head_economic_commit_ordinal<actual_anchor.economic_commit_ordinal
       OR (portfolio.head_economic_commit_ordinal=actual_anchor.economic_commit_ordinal
           AND ROW(portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256)
               IS DISTINCT FROM ROW(actual_anchor.economic_manifest_root_sha256,actual_anchor.economic_commit_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    portfolio.head_economic_commit_ordinal:=actual_anchor.prior_commit_ordinal;
    portfolio.head_economic_manifest_root_sha256:=actual_anchor.prior_manifest_root_sha256;
    portfolio.head_economic_commit_sha256:=actual_anchor.prior_commit_sha256;
    IF pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(actual_anchor),'UTF8')
       IS DISTINCT FROM pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(
           dayu_platform._economic_plan_authority_v1_internal(portfolio,p_replay.operation_key,'ADMISSION',
                                                               p_replay.pre_e_bytes,p_replay.occurred_at)),'UTF8') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    effect_ref:=((p_replay.result).effects)[1];
    transaction_ref:=((p_replay.result).transactions)[1];
    IF effect_ref.effect_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           pg_catalog.convert_to('ADMISSION_EFFECT_V5:'||intent_root::text,'UTF8'))
       OR transaction_ref.ledger_transaction_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           pg_catalog.convert_to('ADMISSION_RESERVE_TX_V8:'||intent_root::text||':0','UTF8'))
       OR ROW(effect_ref.economic_operation_key_sha256,effect_ref.economic_commit_ordinal,
              effect_ref.economic_manifest_root_sha256,effect_ref.economic_commit_sha256)
          IS DISTINCT FROM ROW(p_replay.operation_key,actual_anchor.economic_commit_ordinal,
                               actual_anchor.economic_manifest_root_sha256,actual_anchor.economic_commit_sha256)
       OR ROW(effect_ref.effect_version,transaction_ref.transaction_version,
              transaction_ref.economic_commit_ordinal,transaction_ref.economic_transaction_ordinal)
          IS DISTINCT FROM ROW(1::bigint,1::bigint,actual_anchor.economic_commit_ordinal,0) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._validate_commit_v1(p_request,p_replay.result);
    IF NOT EXISTS (SELECT 1 FROM dayu_platform.execution_effect_bundles e
        JOIN dayu_platform.shadow_ledger_transactions t
          ON (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
           = (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
            = (p_replay.tenant_id,effect_ref.effect_id,effect_ref.effect_version,effect_ref.effect_sha256)
          AND (t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint)
            = (transaction_ref.ledger_transaction_id,transaction_ref.transaction_version,transaction_ref.transaction_fingerprint)
          AND (e.effect_kind,e.effect_ordinal,e.effect_key_sha256,e.created_at,t.transaction_kind,t.created_at)
            = ('ADMISSION',0,p_replay.operation_key,p_replay.occurred_at,'RESERVE',p_replay.occurred_at)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._read_buy_admission_replay_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.buy_admission_replay_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    retained dayu_shadow_execution.buy_admission_replay_v1%ROWTYPE;
    replay_result dayu_shadow_execution.shadow_commit_result_v1;
BEGIN
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    SELECT r.* INTO retained FROM dayu_shadow_execution.buy_admission_replay_v1 r
    WHERE (r.tenant_id,r.request_id)=(p_tenant,p_request);
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    PERFORM dayu_shadow_execution._assert_buy_admission_replay_v1(request_row,retained);
    replay_result:=retained.result;
    replay_result.replayed:=true;
    retained.result:=replay_result;
    RETURN retained;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._retain_buy_admission_replay_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_pre_e_bytes bytea,
    p_anchor dayu_platform.shadow_projection_receipts,p_occurred_at timestamptz,
    p_result dayu_shadow_execution.shadow_commit_result_v1
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    retained dayu_shadow_execution.buy_admission_replay_v1%ROWTYPE;
BEGIN
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    retained:=ROW(p_tenant,p_request,request_row.request_record_sha256,config.producer_rule_version,
                  config.config_version,config.config_hash,p_pre_e_bytes,p_anchor.economic_operation_key_sha256,
                  p_anchor,p_occurred_at,p_result);
    PERFORM dayu_shadow_execution._assert_buy_admission_replay_v1(request_row,retained);
    INSERT INTO dayu_shadow_execution.buy_admission_replay_v1 SELECT (retained).*;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._assert_buy_admission_replay_v1(
    dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.buy_admission_replay_v1)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_buy_admission_replay_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._retain_buy_admission_replay_v1(
    uuid,uuid,uuid,uuid,bigint,bytea,dayu_platform.shadow_projection_receipts,timestamptz,
    dayu_shadow_execution.shadow_commit_result_v1)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_buy_admission_replay_v1(
    dayu_shadow_execution.shadow_execution_requests,dayu_shadow_execution.buy_admission_replay_v1),
    dayu_shadow_execution._read_buy_admission_replay_v1(uuid,uuid,uuid,uuid,bigint),
    dayu_shadow_execution._retain_buy_admission_replay_v1(
        uuid,uuid,uuid,uuid,bigint,bytea,dayu_platform.shadow_projection_receipts,timestamptz,
        dayu_shadow_execution.shadow_commit_result_v1)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
