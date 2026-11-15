-- 仅供原六参入口在认证原始 lease token 后分发。准入、原账本和请求回执同事务。
CREATE TABLE dayu_shadow_execution.sell_admission_job_receipts_v1 (
    tenant_id uuid NOT NULL,
    request_id uuid NOT NULL,
    request_record_sha256 char(64) NOT NULL CHECK (request_record_sha256 COLLATE "C"~'^[0-9a-f]{64}$'),
    producer_rule_version bigint NOT NULL,
    config_version bigint NOT NULL,
    config_hash char(64) NOT NULL,
    operation_key_sha256 char(64) NOT NULL,
    result_sha256 char(64) NOT NULL CHECK (result_sha256 COLLATE "C"~'^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,request_id),
    UNIQUE (tenant_id,operation_key_sha256),
    FOREIGN KEY (tenant_id,request_id) REFERENCES
        dayu_shadow_execution.shadow_execution_requests (tenant_id,request_id) ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,producer_rule_version,config_version,config_hash) REFERENCES
        dayu_fill_control.producer_config_v1 (tenant_id,producer_rule_version,config_version,config_hash) ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,operation_key_sha256) REFERENCES
        dayu_shadow_execution.sell_admission_replay_v1 (tenant_id,operation_key_sha256) ON DELETE RESTRICT
);
ALTER TABLE dayu_shadow_execution.sell_admission_job_receipts_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.sell_admission_job_receipts_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY sell_admission_job_receipt_read ON dayu_shadow_execution.sell_admission_job_receipts_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY sell_admission_job_receipt_write ON dayu_shadow_execution.sell_admission_job_receipts_v1
    FOR INSERT TO dayu_platform_function_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.sell_admission_job_receipts_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT SELECT,INSERT ON dayu_shadow_execution.sell_admission_job_receipts_v1 TO dayu_platform_function_owner;
CREATE TRIGGER sell_admission_job_receipt_no_change
    BEFORE UPDATE OR DELETE ON dayu_shadow_execution.sell_admission_job_receipts_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER sell_admission_job_receipt_no_truncate
    BEFORE TRUNCATE ON dayu_shadow_execution.sell_admission_job_receipts_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.sell_admission_job_receipts_v1
    ENABLE ALWAYS TRIGGER sell_admission_job_receipt_no_change;
ALTER TABLE dayu_shadow_execution.sell_admission_job_receipts_v1
    ENABLE ALWAYS TRIGGER sell_admission_job_receipt_no_truncate;

-- 以原公开结果语义编码一笔或两笔本地有序账本交易。
CREATE FUNCTION dayu_shadow_execution._sell_admission_job_result_v1(
    p_request dayu_shadow_execution.shadow_execution_requests,
    p_effect dayu_platform.execution_effect_bundles,p_transactions dayu_platform.shadow_ledger_transactions[],
    p_replayed boolean
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    result dayu_shadow_execution.shadow_commit_result_v1;
BEGIN
    result.tenant_id:=p_request.tenant_id;
    result.request_id:=p_request.request_id;
    result.job_run_id:=p_request.job_run_id;
    result.proposal_id:=p_request.proposal_id;
    result.proposal_version:=p_request.proposal_version;
    result.proposal_sha256:=p_request.proposal_sha256;
    result.effects:=ARRAY[ROW(p_effect.effect_key_sha256,p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,
        p_effect.economic_commit_sha256,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256)
        ::dayu_shadow_execution.economic_effect_ref_v1];
    SELECT array_agg(ROW(t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,
        t.economic_commit_ordinal,t.economic_transaction_ordinal)::dayu_shadow_execution.ledger_transaction_ref_v1
        ORDER BY t.economic_transaction_ordinal) INTO result.transactions
    FROM unnest(p_transactions) t;
    result.result_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','shadow_execution_result.v1','schema_version',1,'tenant_id',result.tenant_id,
        'request_id',result.request_id,'job_run_id',result.job_run_id,'proposal_id',result.proposal_id,
        'proposal_version',result.proposal_version,'proposal_sha256',result.proposal_sha256,
        'effects',array_to_json(result.effects),'transactions',array_to_json(result.transactions)),1);
    result.result_sha256:=encode(sha256(result.result_bytes),'hex');
    result.replayed:=p_replayed;
    RETURN result;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._execute_locked_sell_admission_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests;
    config dayu_fill_control.producer_config_v1;
    receipt dayu_shadow_execution.sell_admission_job_receipts_v1;
    retained dayu_shadow_execution.sell_admission_replay_v1;
    result dayu_shadow_execution.shadow_commit_result_v1;
    source record;
    refreshed record;
    risk dayu_platform.risk_verdicts;
    portfolio dayu_platform.shadow_portfolios;
    lot dayu_platform.shadow_position_lots;
    observation dayu_platform.shadow_projection_receipts;
    selected record;
    written record;
    operation_key char(64);
    invalid constant text:='SHADOW_SELL_ADMISSION_JOB_INVALID';
    conflict constant text:='SHADOW_REQUEST_CONFLICT';
    constraint_name text;
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    SELECT r.* INTO receipt FROM dayu_shadow_execution.sell_admission_job_receipts_v1 r
    WHERE (r.tenant_id,r.request_id)=(p_tenant,p_request);
    IF FOUND THEN
        IF (receipt.request_record_sha256,receipt.producer_rule_version,receipt.config_version,receipt.config_hash)
            IS DISTINCT FROM (request_row.request_record_sha256,config.producer_rule_version,config.config_version,config.config_hash) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT r.* INTO STRICT retained FROM dayu_shadow_execution.sell_admission_replay_v1 r
        WHERE (r.tenant_id,r.operation_key_sha256)=(p_tenant,receipt.operation_key_sha256);
        SELECT r.* INTO STRICT written FROM dayu_shadow_execution._read_sell_admission_commit_v1(retained) r;
        result:=dayu_shadow_execution._sell_admission_job_result_v1(request_row,written.effect,written.transactions,true);
        IF result.result_sha256 IS DISTINCT FROM receipt.result_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_shadow_execution._validate_commit_v1(request_row,result);
        PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
        RETURN result;
    END IF;

    SELECT s.* INTO STRICT source FROM dayu_shadow_execution._read_single_sell_admission_source_v1(p_tenant,p_request) s;
    risk:=source.risk;
    operation_key:=dayu_shadow_execution._sell_admission_operation_key_v1(risk,source.execution_window_id);
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||source.decision_slot_id::text||':'||source.execution_window_id::text,0));
    IF EXISTS (SELECT 1 FROM dayu_shadow_execution.sell_admission_replay_v1 r
               WHERE (r.tenant_id,r.operation_key_sha256)=(p_tenant,operation_key)) THEN
        -- 不允许将私有提交或另一请求的同语义操作事后归给当前 Job。
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE=conflict;
    END IF;
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    PERFORM dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(p_tenant,p_request);

    SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256)
    FOR UPDATE OF p;
    -- 当前发行使用可满足整笔数量的最小可用批次。同量按取得日期和批次身份排序。
    -- 组合锁保护选择，随后原资源规划器锁现金及所有同证券批次并复核观察。
    SELECT l.* INTO STRICT lot
    FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.arm_id,l.arm_code,
           l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.security_id,l.currency)
        =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,risk.security_id,portfolio.base_currency)
      AND l.settled_quantity-l.reserved_quantity>=-risk.accepted_delta_quantity
    ORDER BY l.settled_quantity-l.reserved_quantity,l.acquired_market_date,l.lot_id
    LIMIT 1;
    SELECT r.* INTO STRICT observation FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
           r.portfolio_id,r.portfolio_version,r.portfolio_sha256,r.subject_kind,r.lot_security_id,
           r.lot_id,r.lot_creation_sha256,r.observed_row_version,r.observed_projection_sha256)
        =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,'LOT',risk.security_id,
          lot.lot_id,lot.lot_creation_sha256,lot.row_version,lot.projection_sha256)
      AND r.economic_commit_ordinal<=portfolio.head_economic_commit_ordinal
    ORDER BY r.economic_commit_ordinal DESC FETCH FIRST 1 ROW WITH TIES;
    SELECT s.* INTO STRICT selected FROM dayu_shadow_execution._plan_locked_sell_admission_resources_v1(
        p_tenant,risk.risk_verdict_id,risk.verdict_sha256,operation_key,
        portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256,
        source.cash_account_id,observation.projection_receipt_id,observation.projection_receipt_version,
        observation.projection_receipt_sha256) s;
    SELECT s.* INTO STRICT refreshed FROM dayu_shadow_execution._read_single_sell_admission_source_v1(p_tenant,p_request) s;
    IF refreshed IS DISTINCT FROM source OR selected.risk IS DISTINCT FROM risk
       OR selected.lot_before IS DISTINCT FROM lot OR selected.lot_receipt IS DISTINCT FROM observation
       OR selected.execution_window_id IS DISTINCT FROM source.execution_window_id THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    SELECT r.* INTO STRICT written FROM dayu_shadow_execution._commit_locked_sell_admission_v1(
        p_tenant,risk.risk_verdict_id,risk.verdict_sha256,operation_key,
        portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256,
        source.cash_account_id,observation.projection_receipt_id,observation.projection_receipt_version,
        observation.projection_receipt_sha256) r;
    IF written.replayed IS DISTINCT FROM false THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE=conflict;
    END IF;
    result:=dayu_shadow_execution._sell_admission_job_result_v1(request_row,written.effect,written.transactions,false);
    PERFORM dayu_shadow_execution._validate_commit_v1(request_row,result);
    INSERT INTO dayu_shadow_execution.sell_admission_job_receipts_v1(
        tenant_id,request_id,request_record_sha256,producer_rule_version,config_version,config_hash,
        operation_key_sha256,result_sha256
    ) VALUES (p_tenant,p_request,request_row.request_record_sha256,config.producer_rule_version,
        config.config_version,config.config_hash,operation_key,result.result_sha256);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN result;
EXCEPTION
    WHEN no_data_found OR too_many_rows THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    WHEN unique_violation THEN
        GET STACKED DIAGNOSTICS constraint_name=CONSTRAINT_NAME;
        -- BUY 与 SELL 同经济槽发生竞争时仍以原 Q66 唯一键为最终裁决。
        IF constraint_name='uq_q66_effect_operation' THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE=conflict;
        END IF;
        RAISE;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._sell_admission_job_result_v1(dayu_shadow_execution.shadow_execution_requests,
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions[],boolean) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._execute_locked_sell_admission_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._sell_admission_job_result_v1(dayu_shadow_execution.shadow_execution_requests,
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions[],boolean),
    dayu_shadow_execution._execute_locked_sell_admission_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
