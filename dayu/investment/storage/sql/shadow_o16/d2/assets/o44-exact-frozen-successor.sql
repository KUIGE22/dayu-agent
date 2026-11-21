CREATE OR REPLACE FUNCTION dayu_platform._economic_plan_authority_v1_internal(p_portfolio dayu_platform.shadow_portfolios,p_operation_key char(64),p_kind text,p_manifest bytea,p_time timestamptz)
RETURNS dayu_platform.shadow_projection_receipts
LANGUAGE plpgsql IMMUTABLE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone='UTC' AS $new$
DECLARE r dayu_platform.shadow_projection_receipts%ROWTYPE;scope_json text COLLATE pg_catalog."C";seed bytea;gen text COLLATE pg_catalog."C";
BEGIN
 IF p_kind IS NULL OR p_kind NOT IN ('ECONOMIC_GENESIS','OPENING','ADMISSION','PARTIAL_FILL','FILL','CANCEL','EXPIRE','SETTLEMENT','REVERSAL') OR p_operation_key IS NULL OR p_operation_key::text!~'^[0-9a-f]{64}$' OR p_manifest IS NULL OR p_time IS NULL OR NOT pg_catalog.isfinite(p_time) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';END IF;
r.tenant_id:=NULL;
r.experiment_id:=NULL;
r.experiment_version:=NULL;
r.experiment_config_sha256:=NULL;
r.arm_id:=NULL;
r.arm_code:=NULL;
r.portfolio_id:=NULL;
r.portfolio_version:=NULL;
r.portfolio_sha256:=NULL;
r.projection_receipt_id:=NULL;
r.projection_receipt_version:=NULL;
r.subject_kind:=NULL;
r.economic_operation_key_sha256:=NULL;
r.economic_commit_ordinal:=NULL;
r.economic_manifest_root_sha256:=NULL;
r.economic_commit_sha256:=NULL;
r.authority_commit_ordinal:=NULL;
r.authority_manifest_root_sha256:=NULL;
r.authority_commit_sha256:=NULL;
r.prior_commit_ordinal:=NULL;
r.prior_manifest_root_sha256:=NULL;
r.prior_commit_sha256:=NULL;
r.economic_operation_kind:=NULL;
r.economic_business_manifest_sha256:=NULL;
r.observed_row_version:=NULL;
r.observed_projection_sha256:=NULL;
r.lot_id:=NULL;
r.lot_security_id:=NULL;
r.lot_creation_sha256:=NULL;
r.reservation_decision_batch_id:=NULL;
r.reservation_decision_batch_version:=NULL;
r.reservation_decision_batch_sha256:=NULL;
r.reservation_unit_id:=NULL;
r.reservation_unit_version:=NULL;
r.reservation_unit_sha256:=NULL;
r.reservation_candidate_id:=NULL;
r.reservation_security_id:=NULL;
r.reservation_execution_window_id:=NULL;
r.reservation_id:=NULL;
r.reservation_effect_key_sha256:=NULL;
r.reservation_purpose:=NULL;
r.reservation_resource_kind:=NULL;
r.reservation_cash_account_id:=NULL;
r.reservation_cash_currency:=NULL;
r.reservation_position_lot_id:=NULL;
r.reservation_position_security_id:=NULL;
r.reservation_position_lot_creation_sha256:=NULL;
r.reservation_resource_identity_sha256:=NULL;
r.reservation_creation_sha256:=NULL;
r.projection_receipt_sha256:=NULL;
r.observed_at:=NULL;
r.created_at:=NULL;
r.tenant_id:=p_portfolio.tenant_id;
r.experiment_id:=p_portfolio.experiment_id;
r.experiment_version:=p_portfolio.experiment_version;
r.experiment_config_sha256:=p_portfolio.experiment_config_sha256;
r.arm_id:=p_portfolio.arm_id;
r.arm_code:=p_portfolio.arm_code;
r.portfolio_id:=p_portfolio.portfolio_id;
r.portfolio_version:=p_portfolio.portfolio_version;
r.portfolio_sha256:=p_portfolio.portfolio_sha256;
scope_json:=pg_catalog.convert_from(dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object('tenant_id',p_portfolio.tenant_id,'experiment_id',p_portfolio.experiment_id,'experiment_version',p_portfolio.experiment_version,'experiment_config_sha256',p_portfolio.experiment_config_sha256,'arm_id',p_portfolio.arm_id,'arm_code',p_portfolio.arm_code,'portfolio_id',p_portfolio.portfolio_id,'portfolio_version',p_portfolio.portfolio_version,'portfolio_sha256',p_portfolio.portfolio_sha256),1),'UTF8');
 r.subject_kind:='ECONOMIC_COMMIT';r.economic_operation_key_sha256:=p_operation_key;r.projection_receipt_version:=1;r.economic_operation_kind:=p_kind;r.economic_business_manifest_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_BUSINESS_MANIFEST_V1',pg_catalog.convert_to(pg_catalog.convert_from(p_manifest,'UTF8'),'UTF8'));
 IF p_kind='ECONOMIC_GENESIS' THEN
  r.economic_commit_ordinal:=0;r.economic_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_MANIFEST_V1',pg_catalog.convert_to(scope_json||':ECONOMIC_GENESIS','UTF8'));r.economic_commit_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_COMMIT_V1',pg_catalog.convert_to(scope_json||':ECONOMIC_GENESIS','UTF8'));
 ELSE
  IF p_portfolio.head_economic_commit_ordinal=9223372036854775807 THEN RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='ECONOMIC_ORDINAL_OVERFLOW';END IF;
  r.prior_commit_ordinal:=p_portfolio.head_economic_commit_ordinal;r.prior_manifest_root_sha256:=p_portfolio.head_economic_manifest_root_sha256;r.prior_commit_sha256:=p_portfolio.head_economic_commit_sha256;r.economic_commit_ordinal:=r.prior_commit_ordinal+1;
  seed:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(pg_catalog.json_build_object('tenant_id',p_portfolio.tenant_id,'experiment_id',p_portfolio.experiment_id,'experiment_version',p_portfolio.experiment_version,'experiment_config_sha256',p_portfolio.experiment_config_sha256,'arm_id',p_portfolio.arm_id,'arm_code',p_portfolio.arm_code,'portfolio_id',p_portfolio.portfolio_id,'portfolio_version',p_portfolio.portfolio_version,'portfolio_sha256',p_portfolio.portfolio_sha256),r.prior_commit_ordinal,r.prior_manifest_root_sha256,r.prior_commit_sha256,p_operation_key,p_kind,r.economic_business_manifest_sha256,dayu_platform.knowledge_timestamp_json_v1(p_time)::json),1);
  r.economic_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_MANIFEST_ROOT_V1',seed);
  seed:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(pg_catalog.json_build_object('tenant_id',p_portfolio.tenant_id,'experiment_id',p_portfolio.experiment_id,'experiment_version',p_portfolio.experiment_version,'experiment_config_sha256',p_portfolio.experiment_config_sha256,'arm_id',p_portfolio.arm_id,'arm_code',p_portfolio.arm_code,'portfolio_id',p_portfolio.portfolio_id,'portfolio_version',p_portfolio.portfolio_version,'portfolio_sha256',p_portfolio.portfolio_sha256),r.economic_commit_ordinal,r.economic_manifest_root_sha256,p_operation_key,p_kind,r.economic_business_manifest_sha256),1);
  r.economic_commit_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_COMMIT_V1',seed);
 END IF;
 r.authority_commit_ordinal:=r.economic_commit_ordinal;r.authority_manifest_root_sha256:=r.economic_manifest_root_sha256;r.authority_commit_sha256:=r.economic_commit_sha256;
 r.observed_row_version:=r.economic_commit_ordinal;r.observed_projection_sha256:=r.economic_manifest_root_sha256;r.observed_at:=p_time;r.created_at:=p_time;
 r.projection_receipt_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(scope_json||':'||p_operation_key::text||':ECONOMIC_COMMIT','UTF8'));
 r.projection_receipt_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(r),'UTF8'));RETURN r;
END;
$new$;
ALTER FUNCTION dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,char(64),text,bytea,timestamptz) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._economic_plan_authority_v1_internal(dayu_platform.shadow_portfolios,char(64),text,bytea,timestamptz) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE OR REPLACE FUNCTION dayu_platform._append_shadow_projection_receipt_v1_internal(p_tenant uuid,p_portfolio uuid,p_version bigint,p_subject_kind text,p_subject uuid,p_operation_key char(64),p_operation_kind text,p_manifest bytea,p_time timestamptz)
RETURNS dayu_platform.shadow_projection_receipts
LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone='UTC' AS $new$
DECLARE p dayu_platform.shadow_portfolios%ROWTYPE;r dayu_platform.shadow_projection_receipts%ROWTYPE;a dayu_platform.shadow_projection_receipts%ROWTYPE;oldr dayu_platform.shadow_projection_receipts%ROWTYPE;l dayu_platform.shadow_position_lots%ROWTYPE;s dayu_platform.shadow_reservations%ROWTYPE;chainrow dayu_platform.shadow_projection_receipts%ROWTYPE;prior_ordinal bigint;prior_root char(64);prior_commit char(64);seed bytea;expected_root char(64);expected_commit char(64);
 replay_portfolio dayu_platform.shadow_portfolios%ROWTYPE;
 scope_value json;
 scope_bytes bytea;
 economic_population_count bigint;
 replaying boolean;
 winning_member_found boolean:=false;
BEGIN
 SELECT * INTO STRICT p FROM dayu_platform.shadow_portfolios x WHERE x.tenant_id=p_tenant AND x.portfolio_id=p_portfolio AND x.portfolio_version=p_version FOR UPDATE;
 IF p_subject_kind IS NULL OR p_subject_kind NOT IN ('ECONOMIC_COMMIT','LOT','RESERVATION') THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PROJECTION_SUBJECT_INVALID';END IF;
 IF p_subject_kind='ECONOMIC_COMMIT' THEN
  SELECT * INTO oldr FROM dayu_platform.shadow_projection_receipts x WHERE x.tenant_id IS NOT DISTINCT FROM p.tenant_id AND x.experiment_id IS NOT DISTINCT FROM p.experiment_id AND x.experiment_version IS NOT DISTINCT FROM p.experiment_version AND x.experiment_config_sha256 IS NOT DISTINCT FROM p.experiment_config_sha256 AND x.arm_id IS NOT DISTINCT FROM p.arm_id AND x.arm_code IS NOT DISTINCT FROM p.arm_code AND x.portfolio_id IS NOT DISTINCT FROM p.portfolio_id AND x.portfolio_version IS NOT DISTINCT FROM p.portfolio_version AND x.portfolio_sha256 IS NOT DISTINCT FROM p.portfolio_sha256 AND x.subject_kind='ECONOMIC_COMMIT' AND x.economic_operation_key_sha256=p_operation_key;
  replaying:=FOUND;
  IF replaying THEN
   -- 用原回执的 prior 重建重放请求，保留锁定的 Q15 当前头。
   replay_portfolio:=p;
   replay_portfolio.head_economic_commit_ordinal:=oldr.prior_commit_ordinal;
   replay_portfolio.head_economic_manifest_root_sha256:=oldr.prior_manifest_root_sha256;
   replay_portfolio.head_economic_commit_sha256:=oldr.prior_commit_sha256;
   r:=dayu_platform._economic_plan_authority_v1_internal(replay_portfolio,p_operation_key,p_operation_kind,p_manifest,p_time);
   IF pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(oldr),'UTF8')
       IS DISTINCT FROM pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(r),'UTF8') THEN
    RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='ECONOMIC_IDEMPOTENCY_CONFLICT';
   END IF;
  END IF;
  -- 从头到 genesis 的每个序号只对应一条经济回执，拒绝同一范围的游离分支。
  SELECT pg_catalog.count(*) INTO economic_population_count
  FROM dayu_platform.shadow_projection_receipts x
  WHERE x.tenant_id=p.tenant_id
    AND x.experiment_id=p.experiment_id
    AND x.experiment_version=p.experiment_version
    AND x.experiment_config_sha256=p.experiment_config_sha256
    AND x.arm_id=p.arm_id
    AND x.arm_code=p.arm_code
    AND x.portfolio_id=p.portfolio_id
    AND x.portfolio_version=p.portfolio_version
    AND x.portfolio_sha256=p.portfolio_sha256
    AND x.subject_kind='ECONOMIC_COMMIT';
  -- 创世先暂存 Q15；只有没有既存权威行时才允许这个 deferred-FK 顺序。
  IF NOT replaying AND p_operation_kind='ECONOMIC_GENESIS' THEN
   IF economic_population_count<>0 THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
   END IF;
  ELSE
   prior_ordinal:=p.head_economic_commit_ordinal;
   prior_root:=p.head_economic_manifest_root_sha256;
   prior_commit:=p.head_economic_commit_sha256;
   IF prior_ordinal IS NULL OR prior_ordinal<0 OR (replaying AND prior_ordinal<oldr.economic_commit_ordinal) THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
   END IF;
   IF economic_population_count::numeric IS DISTINCT FROM (prior_ordinal::numeric+1) THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
   END IF;
   scope_value:=pg_catalog.json_build_object(
    'tenant_id',p.tenant_id,'experiment_id',p.experiment_id,'experiment_version',p.experiment_version,
    'experiment_config_sha256',p.experiment_config_sha256,'arm_id',p.arm_id,'arm_code',p.arm_code,
    'portfolio_id',p.portfolio_id,'portfolio_version',p.portfolio_version,'portfolio_sha256',p.portfolio_sha256);
   scope_bytes:=dayu_platform.encode_pg_retained_json_value_v1(scope_value,1);

   -- 新提交与重放均在锁定的 Q15 范围内沿真实头回溯并核对完整前驱。
   LOOP
    SELECT x.* INTO STRICT chainrow
    FROM dayu_platform.shadow_projection_receipts x
    WHERE x.tenant_id=p.tenant_id
      AND x.experiment_id=p.experiment_id
      AND x.experiment_version=p.experiment_version
      AND x.experiment_config_sha256=p.experiment_config_sha256
      AND x.arm_id=p.arm_id
      AND x.arm_code=p.arm_code
      AND x.portfolio_id=p.portfolio_id
      AND x.portfolio_version=p.portfolio_version
      AND x.portfolio_sha256=p.portfolio_sha256
      AND x.subject_kind='ECONOMIC_COMMIT'
      AND x.authority_commit_ordinal=prior_ordinal
      AND x.authority_manifest_root_sha256=prior_root
      AND x.authority_commit_sha256=prior_commit
    FOR UPDATE;
    IF ROW(chainrow.economic_commit_ordinal,chainrow.economic_manifest_root_sha256,chainrow.economic_commit_sha256)
        IS DISTINCT FROM ROW(prior_ordinal,prior_root,prior_commit)
        OR chainrow.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
         scope_bytes||pg_catalog.convert_to(':'||chainrow.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
        OR dayu_platform._economic_hash_v1_internal(
         'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
         pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(chainrow),'UTF8'))
        IS DISTINCT FROM chainrow.projection_receipt_sha256 THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
    END IF;

    IF replaying AND prior_ordinal=oldr.economic_commit_ordinal THEN
     IF pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(chainrow),'UTF8')
         IS DISTINCT FROM pg_catalog.convert_to(dayu_platform._economic_q074_full_json_v1_internal(oldr),'UTF8') THEN
      RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
     END IF;
     winning_member_found:=true;
    END IF;

    IF prior_ordinal=0 THEN
     IF chainrow.economic_operation_kind IS DISTINCT FROM 'ECONOMIC_GENESIS'
        OR chainrow.prior_commit_ordinal IS NOT NULL
        OR chainrow.prior_manifest_root_sha256 IS NOT NULL
        OR chainrow.prior_commit_sha256 IS NOT NULL THEN
      RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
     END IF;
     seed:=scope_bytes||pg_catalog.convert_to(':ECONOMIC_GENESIS','UTF8');
     expected_root:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_MANIFEST_V1',seed);
     expected_commit:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_COMMIT_V1',seed);
    ELSE
     IF (chainrow.economic_operation_kind IN ('OPENING','ADMISSION','PARTIAL_FILL','FILL','CANCEL','EXPIRE','SETTLEMENT','REVERSAL')) IS NOT TRUE
        OR chainrow.prior_commit_ordinal IS DISTINCT FROM prior_ordinal-1
        OR chainrow.prior_manifest_root_sha256 IS NULL
        OR chainrow.prior_commit_sha256 IS NULL THEN
      RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
     END IF;
     seed:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
      scope_value,chainrow.prior_commit_ordinal,chainrow.prior_manifest_root_sha256,
      chainrow.prior_commit_sha256,chainrow.economic_operation_key_sha256,chainrow.economic_operation_kind,
      chainrow.economic_business_manifest_sha256,dayu_platform.knowledge_timestamp_json_v1(chainrow.created_at)::json),1);
     expected_root:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_MANIFEST_ROOT_V1',seed);
     seed:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
      scope_value,chainrow.economic_commit_ordinal,chainrow.economic_manifest_root_sha256,
      chainrow.economic_operation_key_sha256,chainrow.economic_operation_kind,chainrow.economic_business_manifest_sha256),1);
     expected_commit:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_COMMIT_V1',seed);
    END IF;
    IF ROW(chainrow.economic_manifest_root_sha256,chainrow.economic_commit_sha256)
        IS DISTINCT FROM ROW(expected_root,expected_commit) THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
    END IF;
    EXIT WHEN prior_ordinal=0;
    prior_ordinal:=chainrow.prior_commit_ordinal;
    prior_root:=chainrow.prior_manifest_root_sha256;
    prior_commit:=chainrow.prior_commit_sha256;
   END LOOP;
   IF replaying THEN
    IF NOT winning_member_found THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
    END IF;
    RETURN oldr;
   END IF;
  END IF;
  r:=dayu_platform._economic_plan_authority_v1_internal(p,p_operation_key,p_operation_kind,p_manifest,p_time);
 ELSE
  SELECT * INTO STRICT a FROM dayu_platform.shadow_projection_receipts x WHERE x.tenant_id IS NOT DISTINCT FROM p.tenant_id AND x.experiment_id IS NOT DISTINCT FROM p.experiment_id AND x.experiment_version IS NOT DISTINCT FROM p.experiment_version AND x.experiment_config_sha256 IS NOT DISTINCT FROM p.experiment_config_sha256 AND x.arm_id IS NOT DISTINCT FROM p.arm_id AND x.arm_code IS NOT DISTINCT FROM p.arm_code AND x.portfolio_id IS NOT DISTINCT FROM p.portfolio_id AND x.portfolio_version IS NOT DISTINCT FROM p.portfolio_version AND x.portfolio_sha256 IS NOT DISTINCT FROM p.portfolio_sha256 AND x.subject_kind='ECONOMIC_COMMIT' AND x.economic_operation_key_sha256=p_operation_key;
  -- 首写与重放采用相同的经济锚点。调用者可在 Q15 CAS 前观察本事务暂存的权威。
  IF a.economic_operation_kind IS DISTINCT FROM p_operation_kind
     OR a.created_at IS DISTINCT FROM p_time
     OR p_manifest IS NULL THEN
   RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='PROJECTION_IDEMPOTENCY_CONFLICT';
  END IF;
  IF a.economic_business_manifest_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
      'DAYU_ECONOMIC_BUSINESS_MANIFEST_V1',pg_catalog.convert_to(pg_catalog.convert_from(p_manifest,'UTF8'),'UTF8')) THEN
   RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='PROJECTION_IDEMPOTENCY_CONFLICT';
  END IF;
  SELECT * INTO oldr FROM dayu_platform.shadow_projection_receipts x WHERE x.tenant_id IS NOT DISTINCT FROM p.tenant_id AND x.experiment_id IS NOT DISTINCT FROM p.experiment_id AND x.experiment_version IS NOT DISTINCT FROM p.experiment_version AND x.experiment_config_sha256 IS NOT DISTINCT FROM p.experiment_config_sha256 AND x.arm_id IS NOT DISTINCT FROM p.arm_id AND x.arm_code IS NOT DISTINCT FROM p.arm_code AND x.portfolio_id IS NOT DISTINCT FROM p.portfolio_id AND x.portfolio_version IS NOT DISTINCT FROM p.portfolio_version AND x.portfolio_sha256 IS NOT DISTINCT FROM p.portfolio_sha256 AND x.subject_kind=p_subject_kind AND x.economic_operation_key_sha256=p_operation_key AND ((p_subject_kind='LOT' AND x.lot_id=p_subject) OR (p_subject_kind='RESERVATION' AND x.reservation_id=p_subject));
  IF FOUND THEN
   IF (SELECT count(*) FROM dayu_platform.shadow_projection_receipts x WHERE x.tenant_id IS NOT DISTINCT FROM p.tenant_id AND x.experiment_id IS NOT DISTINCT FROM p.experiment_id AND x.experiment_version IS NOT DISTINCT FROM p.experiment_version AND x.experiment_config_sha256 IS NOT DISTINCT FROM p.experiment_config_sha256 AND x.arm_id IS NOT DISTINCT FROM p.arm_id AND x.arm_code IS NOT DISTINCT FROM p.arm_code AND x.portfolio_id IS NOT DISTINCT FROM p.portfolio_id AND x.portfolio_version IS NOT DISTINCT FROM p.portfolio_version AND x.portfolio_sha256 IS NOT DISTINCT FROM p.portfolio_sha256 AND x.subject_kind=p_subject_kind AND x.economic_operation_key_sha256=p_operation_key AND ((p_subject_kind='LOT' AND x.lot_id=p_subject) OR (p_subject_kind='RESERVATION' AND x.reservation_id=p_subject)))<>1 OR ROW(oldr.economic_commit_ordinal,oldr.economic_manifest_root_sha256,oldr.economic_commit_sha256) IS DISTINCT FROM ROW(a.economic_commit_ordinal,a.economic_manifest_root_sha256,a.economic_commit_sha256) OR oldr.created_at IS DISTINCT FROM p_time OR dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(oldr),'UTF8')) IS DISTINCT FROM oldr.projection_receipt_sha256 THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='PROJECTION_IDEMPOTENCY_CONFLICT';END IF;RETURN oldr;
  END IF;
r.tenant_id:=NULL;
r.experiment_id:=NULL;
r.experiment_version:=NULL;
r.experiment_config_sha256:=NULL;
r.arm_id:=NULL;
r.arm_code:=NULL;
r.portfolio_id:=NULL;
r.portfolio_version:=NULL;
r.portfolio_sha256:=NULL;
r.projection_receipt_id:=NULL;
r.projection_receipt_version:=NULL;
r.subject_kind:=NULL;
r.economic_operation_key_sha256:=NULL;
r.economic_commit_ordinal:=NULL;
r.economic_manifest_root_sha256:=NULL;
r.economic_commit_sha256:=NULL;
r.authority_commit_ordinal:=NULL;
r.authority_manifest_root_sha256:=NULL;
r.authority_commit_sha256:=NULL;
r.prior_commit_ordinal:=NULL;
r.prior_manifest_root_sha256:=NULL;
r.prior_commit_sha256:=NULL;
r.economic_operation_kind:=NULL;
r.economic_business_manifest_sha256:=NULL;
r.observed_row_version:=NULL;
r.observed_projection_sha256:=NULL;
r.lot_id:=NULL;
r.lot_security_id:=NULL;
r.lot_creation_sha256:=NULL;
r.reservation_decision_batch_id:=NULL;
r.reservation_decision_batch_version:=NULL;
r.reservation_decision_batch_sha256:=NULL;
r.reservation_unit_id:=NULL;
r.reservation_unit_version:=NULL;
r.reservation_unit_sha256:=NULL;
r.reservation_candidate_id:=NULL;
r.reservation_security_id:=NULL;
r.reservation_execution_window_id:=NULL;
r.reservation_id:=NULL;
r.reservation_effect_key_sha256:=NULL;
r.reservation_purpose:=NULL;
r.reservation_resource_kind:=NULL;
r.reservation_cash_account_id:=NULL;
r.reservation_cash_currency:=NULL;
r.reservation_position_lot_id:=NULL;
r.reservation_position_security_id:=NULL;
r.reservation_position_lot_creation_sha256:=NULL;
r.reservation_resource_identity_sha256:=NULL;
r.reservation_creation_sha256:=NULL;
r.projection_receipt_sha256:=NULL;
r.observed_at:=NULL;
r.created_at:=NULL;
r.tenant_id:=p.tenant_id;
r.experiment_id:=p.experiment_id;
r.experiment_version:=p.experiment_version;
r.experiment_config_sha256:=p.experiment_config_sha256;
r.arm_id:=p.arm_id;
r.arm_code:=p.arm_code;
r.portfolio_id:=p.portfolio_id;
r.portfolio_version:=p.portfolio_version;
r.portfolio_sha256:=p.portfolio_sha256;
r.subject_kind:=p_subject_kind;r.economic_operation_key_sha256:=a.economic_operation_key_sha256;r.economic_commit_ordinal:=a.economic_commit_ordinal;r.economic_manifest_root_sha256:=a.economic_manifest_root_sha256;r.economic_commit_sha256:=a.economic_commit_sha256;r.projection_receipt_version:=1;r.observed_at:=a.created_at;r.created_at:=a.created_at;
  IF p_subject_kind='LOT' THEN
   SELECT * INTO STRICT l FROM dayu_platform.shadow_position_lots x WHERE x.tenant_id IS NOT DISTINCT FROM p.tenant_id AND x.experiment_id IS NOT DISTINCT FROM p.experiment_id AND x.experiment_version IS NOT DISTINCT FROM p.experiment_version AND x.experiment_config_sha256 IS NOT DISTINCT FROM p.experiment_config_sha256 AND x.arm_id IS NOT DISTINCT FROM p.arm_id AND x.arm_code IS NOT DISTINCT FROM p.arm_code AND x.portfolio_id IS NOT DISTINCT FROM p.portfolio_id AND x.portfolio_version IS NOT DISTINCT FROM p.portfolio_version AND x.portfolio_sha256 IS NOT DISTINCT FROM p.portfolio_sha256 AND x.lot_id=p_subject FOR UPDATE;
   IF l.last_effect_bundle_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM dayu_platform.execution_effect_bundles b WHERE b.tenant_id=l.tenant_id AND b.execution_effect_bundle_id=l.last_effect_bundle_id AND b.effect_bundle_version=l.last_effect_bundle_version AND b.effect_bundle_sha256=l.last_effect_bundle_sha256 AND b.economic_commit_ordinal=a.economic_commit_ordinal AND b.economic_manifest_root_sha256=a.economic_manifest_root_sha256 AND b.economic_commit_sha256=a.economic_commit_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PROJECTION_OPERATION_SOURCE_INVALID';END IF;
   r.lot_id:=l.lot_id;r.lot_security_id:=l.security_id;r.lot_creation_sha256:=l.lot_creation_sha256;r.observed_row_version:=l.row_version;r.observed_projection_sha256:=l.projection_sha256;
  ELSE
   SELECT * INTO STRICT s FROM dayu_platform.shadow_reservations x WHERE x.tenant_id IS NOT DISTINCT FROM p.tenant_id AND x.experiment_id IS NOT DISTINCT FROM p.experiment_id AND x.experiment_version IS NOT DISTINCT FROM p.experiment_version AND x.experiment_config_sha256 IS NOT DISTINCT FROM p.experiment_config_sha256 AND x.arm_id IS NOT DISTINCT FROM p.arm_id AND x.arm_code IS NOT DISTINCT FROM p.arm_code AND x.portfolio_id IS NOT DISTINCT FROM p.portfolio_id AND x.portfolio_version IS NOT DISTINCT FROM p.portfolio_version AND x.portfolio_sha256 IS NOT DISTINCT FROM p.portfolio_sha256 AND x.reservation_id=p_subject FOR UPDATE;

   IF s.last_effect_bundle_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM dayu_platform.execution_effect_bundles b WHERE b.tenant_id=s.tenant_id AND b.execution_effect_bundle_id=s.last_effect_bundle_id AND b.effect_bundle_version=s.last_effect_bundle_version AND b.effect_bundle_sha256=s.last_effect_bundle_sha256 AND b.economic_commit_ordinal=a.economic_commit_ordinal AND b.economic_manifest_root_sha256=a.economic_manifest_root_sha256 AND b.economic_commit_sha256=a.economic_commit_sha256) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PROJECTION_OPERATION_SOURCE_INVALID';END IF;
   r.reservation_decision_batch_id:=s.decision_batch_id;
   r.reservation_decision_batch_version:=s.decision_batch_version;
   r.reservation_decision_batch_sha256:=s.decision_batch_sha256;
   r.reservation_unit_id:=s.unit_id;
   r.reservation_unit_version:=s.unit_version;
   r.reservation_unit_sha256:=s.unit_sha256;
   r.reservation_candidate_id:=s.candidate_id;
   r.reservation_security_id:=s.security_id;
   r.reservation_execution_window_id:=s.execution_window_id;
   r.reservation_id:=s.reservation_id;r.reservation_effect_key_sha256:=s.effect_key_sha256;r.reservation_creation_sha256:=s.reservation_creation_sha256;
   r.reservation_resource_kind:=s.resource_kind;
   r.reservation_cash_account_id:=s.cash_account_id;
   r.reservation_cash_currency:=s.cash_currency;
   r.reservation_position_lot_id:=s.position_lot_id;
   r.reservation_position_security_id:=s.position_security_id;
   r.reservation_position_lot_creation_sha256:=s.position_lot_creation_sha256;
   r.reservation_resource_identity_sha256:=s.resource_identity_sha256;
   r.reservation_purpose:=s.reservation_purpose;r.observed_row_version:=s.row_version;r.observed_projection_sha256:=s.projection_sha256;
  END IF;
  r.projection_receipt_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(p_operation_key::text||':'||p_subject_kind||':'||p_subject::text||':'||r.observed_row_version::text,'UTF8'));
  r.projection_receipt_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(r),'UTF8'));
 END IF;
INSERT INTO dayu_platform.shadow_projection_receipts (tenant_id, experiment_id, experiment_version, experiment_config_sha256, arm_id, arm_code, portfolio_id, portfolio_version, portfolio_sha256, projection_receipt_id, projection_receipt_version, subject_kind, economic_operation_key_sha256, economic_commit_ordinal, economic_manifest_root_sha256, economic_commit_sha256, authority_commit_ordinal, authority_manifest_root_sha256, authority_commit_sha256, prior_commit_ordinal, prior_manifest_root_sha256, prior_commit_sha256, economic_operation_kind, economic_business_manifest_sha256, observed_row_version, observed_projection_sha256, lot_id, lot_security_id, lot_creation_sha256, reservation_decision_batch_id, reservation_decision_batch_version, reservation_decision_batch_sha256, reservation_unit_id, reservation_unit_version, reservation_unit_sha256, reservation_candidate_id, reservation_security_id, reservation_execution_window_id, reservation_id, reservation_effect_key_sha256, reservation_purpose, reservation_resource_kind, reservation_cash_account_id, reservation_cash_currency, reservation_position_lot_id, reservation_position_security_id, reservation_position_lot_creation_sha256, reservation_resource_identity_sha256, reservation_creation_sha256, projection_receipt_sha256, observed_at, created_at)
VALUES (r.tenant_id, r.experiment_id, r.experiment_version, r.experiment_config_sha256, r.arm_id, r.arm_code, r.portfolio_id, r.portfolio_version, r.portfolio_sha256, r.projection_receipt_id, r.projection_receipt_version, r.subject_kind, r.economic_operation_key_sha256, r.economic_commit_ordinal, r.economic_manifest_root_sha256, r.economic_commit_sha256, r.authority_commit_ordinal, r.authority_manifest_root_sha256, r.authority_commit_sha256, r.prior_commit_ordinal, r.prior_manifest_root_sha256, r.prior_commit_sha256, r.economic_operation_kind, r.economic_business_manifest_sha256, r.observed_row_version, r.observed_projection_sha256, r.lot_id, r.lot_security_id, r.lot_creation_sha256, r.reservation_decision_batch_id, r.reservation_decision_batch_version, r.reservation_decision_batch_sha256, r.reservation_unit_id, r.reservation_unit_version, r.reservation_unit_sha256, r.reservation_candidate_id, r.reservation_security_id, r.reservation_execution_window_id, r.reservation_id, r.reservation_effect_key_sha256, r.reservation_purpose, r.reservation_resource_kind, r.reservation_cash_account_id, r.reservation_cash_currency, r.reservation_position_lot_id, r.reservation_position_security_id, r.reservation_position_lot_creation_sha256, r.reservation_resource_identity_sha256, r.reservation_creation_sha256, r.projection_receipt_sha256, r.observed_at, r.created_at) ON CONFLICT (tenant_id,projection_receipt_id,projection_receipt_version) DO NOTHING RETURNING * INTO oldr;
 IF NOT FOUND THEN SELECT * INTO STRICT oldr FROM dayu_platform.shadow_projection_receipts x WHERE x.tenant_id=r.tenant_id AND x.projection_receipt_id=r.projection_receipt_id AND x.projection_receipt_version=r.projection_receipt_version;END IF;
 IF dayu_platform._economic_q074_full_json_v1_internal(oldr) IS DISTINCT FROM dayu_platform._economic_q074_full_json_v1_internal(r) THEN RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='PROJECTION_IDEMPOTENCY_CONFLICT';END IF;
 RETURN oldr;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ECONOMIC_COMMIT_CHAIN_INVALID';
END;
$new$;
ALTER FUNCTION dayu_platform._append_shadow_projection_receipt_v1_internal(uuid,uuid,bigint,text,uuid,char(64),text,bytea,timestamptz) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._append_shadow_projection_receipt_v1_internal(uuid,uuid,bigint,text,uuid,char(64),text,bytea,timestamptz) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
