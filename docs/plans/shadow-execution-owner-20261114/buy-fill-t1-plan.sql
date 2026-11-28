-- 零费用首笔 BUY FILL 的 O15/T1 计划候选。原 O14/O15 阶段、锁与 FK 不变。
-- Q021 字段地图 SHA-256 fc1d44be1bbcebc8bac4f057102ccaac5634f3a114f0ab566f00e9ff91400b80。
-- 安装于已批准来源选择、SEALED simulation 和 staged O15 定义读取策略之后。
GRANT SELECT (status) ON dayu_platform.job_definitions TO dayu_platform_function_owner;
-- 原日历验证读取 Q02 整行。其他列已由批准来源/发布路径授予。
GRANT SELECT (resource_reference_bytes) ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_t1_ids_v1(
    p_effect_id uuid,p_operation_key char(64),p_fill_id uuid
) RETURNS TABLE(obligation_id uuid,ledger_transaction_id uuid)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on
AS $body$
DECLARE
    digest_bytes bytea;
    hex_value text;
BEGIN
    IF p_effect_id IS NULL OR p_fill_id IS NULL
       OR (p_operation_key COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_T1_PLAN_INVALID';
    END IF;
    -- 按冻结初始义务候选使用 effect UUID 作为 UUIDv5 namespace，fill ordinal 固定为 0。
    digest_bytes:=pg_catalog.substr(dayu_platform.sha1_pg_retained_uuid_name_v1(
        pg_catalog.uuid_send(p_effect_id)||pg_catalog.convert_to('BUY_OBLIGATION_V1:'||p_fill_id||':0','UTF8')),1,16);
    digest_bytes:=pg_catalog.set_byte(digest_bytes,6,(pg_catalog.get_byte(digest_bytes,6)&15)|80);
    digest_bytes:=pg_catalog.set_byte(digest_bytes,8,(pg_catalog.get_byte(digest_bytes,8)&63)|128);
    hex_value:=pg_catalog.encode(digest_bytes,'hex');
    obligation_id:=hex_value::uuid;
    ledger_transaction_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to(p_operation_key||':LEDGER:2:T1_CREATE','UTF8'));
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_fill_t1_immutable_v1(p_ob dayu_platform.shadow_settlement_obligations)
RETURNS json LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT ('['||pg_catalog.string_agg(
        '{"name":"'||name||'","sql_type":"'||sql_type||'","value":'||token||'}',',' ORDER BY ordinal)||']')::json
    FROM (VALUES
        (1,'tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.tenant_id::pg_catalog.text)),
        (2,'experiment_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.experiment_id::pg_catalog.text)),
        (3,'experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.experiment_version)),
        (4,'experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.experiment_config_sha256)),
        (5,'decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.decision_batch_id::pg_catalog.text)),
        (6,'decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.decision_batch_version)),
        (7,'decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.decision_batch_sha256)),
        (8,'arm_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.arm_id::pg_catalog.text)),
        (9,'arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(p_ob.arm_code::pg_catalog.text)),
        (10,'portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.portfolio_id::pg_catalog.text)),
        (11,'portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.portfolio_version)),
        (12,'portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.portfolio_sha256)),
        (13,'unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.unit_id::pg_catalog.text)),
        (14,'unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.unit_version)),
        (15,'unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.unit_sha256)),
        (16,'candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.candidate_id::pg_catalog.text)),
        (17,'security_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.security_id::pg_catalog.text)),
        (18,'execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.execution_window_id::pg_catalog.text)),
        (19,'order_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.order_id::pg_catalog.text)),
        (20,'order_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.order_version)),
        (21,'order_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.order_sha256)),
        (22,'fill_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.fill_id::pg_catalog.text)),
        (23,'fill_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_ob.fill_ordinal)),
        (24,'fill_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.fill_sha256)),
        (25,'lot_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.lot_id::pg_catalog.text)),
        (26,'lot_creation_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.lot_creation_sha256)),
        (27,'lot_projection_receipt_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.lot_projection_receipt_id::pg_catalog.text)),
        (28,'lot_projection_receipt_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.lot_projection_receipt_version)),
        (29,'lot_observed_row_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.lot_observed_row_version)),
        (30,'lot_observed_projection_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.lot_observed_projection_sha256)),
        (31,'lot_projection_receipt_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.lot_projection_receipt_sha256)),
        (32,'obligation_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.obligation_id::pg_catalog.text)),
        (33,'quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_ob.quantity)),
        (34,'ledger_transaction_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.ledger_transaction_id::pg_catalog.text)),
        (35,'transaction_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.transaction_version)),
        (36,'transaction_fingerprint','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.transaction_fingerprint)),
        (37,'created_decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.created_decision_batch_id::pg_catalog.text)),
        (38,'created_decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.created_decision_batch_version)),
        (39,'created_decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.created_decision_batch_sha256)),
        (40,'created_unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.created_unit_id::pg_catalog.text)),
        (41,'created_unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.created_unit_version)),
        (42,'created_unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.created_unit_sha256)),
        (43,'created_candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.created_candidate_id::pg_catalog.text)),
        (44,'created_security_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.created_security_id::pg_catalog.text)),
        (45,'created_execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.created_execution_window_id::pg_catalog.text)),
        (46,'created_effect_kind','varchar(24)',dayu_platform.knowledge_text_json_v1(p_ob.created_effect_kind::pg_catalog.text)),
        (47,'created_effect_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_ob.created_effect_ordinal)),
        (48,'created_effect_bundle_id','uuid',dayu_platform.knowledge_text_json_v1(p_ob.created_effect_bundle_id::pg_catalog.text)),
        (49,'created_effect_bundle_version','bigint',dayu_platform.knowledge_int8_json_v1(p_ob.created_effect_bundle_version)),
        (50,'created_effect_bundle_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_ob.created_effect_bundle_sha256))
    ) fields(ordinal,name,sql_type,token)
$body$;

-- Python datetime.isoformat() 的 aware UTC 格式。秒为整数时不加 .000000。
CREATE FUNCTION dayu_shadow_execution._buy_fill_t1_job_time_v1(p_time timestamptz)
RETURNS text LANGUAGE sql STABLE STRICT SECURITY INVOKER PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT pg_catalog.to_char(p_time,'YYYY-MM-DD"T"HH24:MI:SS')||
        CASE WHEN EXTRACT(MICROSECONDS FROM p_time)::bigint%1000000=0 THEN ''
             ELSE pg_catalog.to_char(p_time,'.US') END||'+00:00'
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_t1_v1(
    p_request uuid,p_fill dayu_platform.shadow_fills,p_lot dayu_platform.shadow_position_lots,
    p_proof dayu_platform.shadow_projection_receipts,p_effect dayu_platform.execution_effect_bundles
) RETURNS TABLE(
    obligation dayu_platform.shadow_settlement_obligations,
    t1_transaction dayu_platform.shadow_ledger_transactions,
    t1_postings dayu_platform.shadow_ledger_postings[]
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    f dayu_platform.shadow_fills%ROWTYPE;
    l dayu_platform.shadow_position_lots%ROWTYPE;
    proof dayu_platform.shadow_projection_receipts%ROWTYPE;
    e dayu_platform.execution_effect_bundles%ROWTYPE;
    d record;
    ids record;
    src record;
    hashes record;
    market_calendar json;
    descriptor json;
    template json;
    payload_sha text;
    debit_row dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_row dayu_platform.shadow_ledger_postings%ROWTYPE;
    simulation dayu_platform.quant_artifacts%ROWTYPE;
    simulation_doc json;
    invalid constant text:='SHADOW_BUY_FILL_T1_PLAN_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_effect.tenant_id);
    SELECT x.* INTO STRICT e FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version)=
          (p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    SELECT x.* INTO STRICT f FROM dayu_platform.shadow_fills x
    WHERE (x.tenant_id,x.fill_id)=(e.tenant_id,p_fill.fill_id)
      AND (x.bundle_effect_kind,x.bundle_effect_ordinal,x.execution_effect_bundle_id,
           x.effect_bundle_version,x.effect_bundle_sha256)=
          (e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256);
    SELECT x.* INTO STRICT l FROM dayu_platform.shadow_position_lots x
    WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version,x.lot_id)=
          (e.tenant_id,e.portfolio_id,e.portfolio_version,p_lot.lot_id)
      AND (x.creating_order_id,x.creating_order_version,x.creating_order_sha256,
           x.creating_fill_id,x.creating_fill_ordinal,x.creating_fill_sha256)=
          (f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256);
    SELECT x.* INTO STRICT proof FROM dayu_platform.shadow_projection_receipts x
    WHERE (x.tenant_id,x.projection_receipt_id,x.projection_receipt_version)=
          (e.tenant_id,p_proof.projection_receipt_id,p_proof.projection_receipt_version)
      AND (x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.subject_kind,x.lot_id,x.lot_security_id,
           x.lot_creation_sha256,x.observed_row_version,x.observed_projection_sha256)=
          (l.portfolio_id,l.portfolio_version,l.portfolio_sha256,'LOT',l.lot_id,l.security_id,l.lot_creation_sha256,
           l.row_version,l.projection_sha256)
      AND (x.economic_commit_ordinal,x.economic_manifest_root_sha256,x.economic_commit_sha256,
           x.economic_operation_key_sha256,x.created_at)=
          (e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256,e.effect_key_sha256,
           e.created_at)
      AND x.economic_operation_kind IS NULL;
    IF ROW(e,f,l,proof) IS DISTINCT FROM ROW(p_effect,p_fill,p_lot,p_proof)
       OR ((e.effect_kind,e.effect_ordinal,e.effect_bundle_version)=('FILL',0,1)
        AND e.expected_settlement_obligation_count=1 AND e.expected_fill_count=1
        AND f.fill_side='BUY' AND f.fill_ordinal=0 AND f.occurred_at=e.created_at
        AND f.quantity>0 AND f.quantity<1e26::numeric AND f.quantity=pg_catalog.trunc(f.quantity)
        AND (l.creation_origin,l.security_id,l.quantity,l.unit_cost_minor,l.settled_quantity,l.reserved_quantity)
            =('EXECUTION',f.security_id,f.quantity,f.price_minor,0,0)
        AND l.created_at=e.created_at
        AND l.projection_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_LOT_FULL_PROJECTION_V1',
            pg_catalog.convert_to(dayu_platform._economic_q017_hash_json_v1_internal(l),'UTF8'))
        AND proof.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
            pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(proof),'UTF8'))
       ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(f);
    PERFORM 1 FROM dayu_shadow_execution.shadow_execution_requests q
    WHERE (q.tenant_id,q.request_id,q.proposal_id,q.proposal_version,q.proposal_sha256)=
        (e.tenant_id,p_request,e.proposal_id,e.proposal_version,e.proposal_sha256)
      AND q.request_record_sha256=dayu_shadow_execution._request_hash_v1(q);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    simulation:=dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(e.tenant_id,p_request);
    simulation_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(simulation.inline_bytes);
    SELECT * INTO STRICT src
    FROM dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(e.tenant_id,p_request);
    market_calendar:=dayu_platform.parse_pg_retained_canonical_document_v1(
        pg_catalog.decode(simulation_doc->'calendar'->>'inline_bytes','base64'));
    IF (src.decision='CANDIDATE' AND src.market_date=l.acquired_market_date
        AND src.market_event_snapshot_sha256=f.market_snapshot_sha256
        AND src.config_sha256=f.simulation_policy_sha256
        AND (src.quote->>'price_minor')::numeric=f.price_minor AND src.quote->'currency_unit'->>'currency'=l.currency
        AND pg_catalog.isfinite(e.created_at) AND e.created_at<src.next_open_at
        AND src.next_open_at<src.settlement_deadline_at
        AND EXTRACT(YEAR FROM src.next_open_at) BETWEEN 1 AND 9999
        AND EXTRACT(YEAR FROM src.settlement_deadline_at) BETWEEN 1 AND 9999) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT j.id,j.job_type,j.payload_schema_name,j.payload_schema_version,j.max_attempts,
           j.retry_base_seconds,j.retry_max_seconds,j.lease_duration_seconds INTO STRICT d
    FROM dayu_platform.job_definitions j
    WHERE j.tenant_id=e.tenant_id AND j.status='active'
      AND (j.job_type,j.payload_schema_name,j.payload_schema_version,j.max_attempts,
           j.retry_base_seconds,j.retry_max_seconds,j.lease_duration_seconds)=
          ('SHADOW_T1_SETTLEMENT','investment.shadow-settlement-continuation',1,1,30,30,900);
    SELECT * INTO STRICT ids FROM dayu_shadow_execution._plan_buy_fill_t1_ids_v1(
        e.execution_effect_bundle_id,e.effect_key_sha256,f.fill_id);

    obligation:=ROW(
        f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256,
        f.decision_batch_id,f.decision_batch_version,f.decision_batch_sha256,
        f.arm_id,f.arm_code,f.portfolio_id,f.portfolio_version,f.portfolio_sha256,
        f.unit_id,f.unit_version,f.unit_sha256,f.candidate_id,f.security_id,f.execution_window_id,
        f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256,l.lot_id,l.lot_creation_sha256,
        proof.projection_receipt_id,proof.projection_receipt_version,proof.observed_row_version,
        proof.observed_projection_sha256,proof.projection_receipt_sha256,ids.obligation_id,f.quantity,
        (SELECT pg_catalog.min((day_entry->>'market_date')::date)
         FROM pg_catalog.json_array_elements(market_calendar->'days') day_entry
         WHERE (day_entry->>'market_date')::date>l.acquired_market_date),
        simulation_doc->'calendar'->'artifact'->>'artifact_content_sha256',
        ids.ledger_transaction_id,1,NULL,d.id,d.job_type,d.payload_schema_name,d.payload_schema_version,
        d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,
        NULL,NULL,0,'shadow-t1:'||ids.obligation_id||':g:0',NULL,NULL,src.next_open_at,src.settlement_deadline_at,
        NULL,NULL,NULL,'PENDING',NULL,NULL,NULL,NULL,'PENDING_T1',
        e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,
        e.candidate_id,e.security_id,e.execution_window_id,e.effect_kind,e.effect_ordinal,
        e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,
        e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,
        e.candidate_id,e.security_id,e.execution_window_id,e.effect_kind,e.effect_ordinal,
        e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,NULL,0,e.created_at,NULL
    );
    PERFORM dayu_platform._normal_settlement_assert_calendar_v1_internal(obligation,l.acquired_market_date);

    t1_transaction:=ROW(
        e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
        e.portfolio_id,e.portfolio_version,e.portfolio_sha256,ids.ledger_transaction_id,1,NULL,
        e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256,2,'T1_CREATE',f.quantity,
        NULL,NULL,NULL,e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
        e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id,
        e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,
        l.currency,f.security_id,e.created_at
    );

    debit_row.tenant_id:=e.tenant_id;
    debit_row.experiment_id:=e.experiment_id;
    debit_row.experiment_version:=e.experiment_version;
    debit_row.experiment_config_sha256:=e.experiment_config_sha256;
    debit_row.arm_id:=e.arm_id;
    debit_row.arm_code:=e.arm_code;
    debit_row.portfolio_id:=e.portfolio_id;
    debit_row.portfolio_version:=e.portfolio_version;
    debit_row.portfolio_sha256:=e.portfolio_sha256;
    debit_row.ledger_transaction_id:=ids.ledger_transaction_id;
    debit_row.transaction_version:=1;
    debit_row.currency:=l.currency;
    debit_row.security_id:=f.security_id;
    debit_row.created_at:=e.created_at;
    credit_row:=debit_row;

    debit_row.posting_ordinal:=0;
    debit_row.account_kind:='SETTLEMENT_OBLIGATION';
    debit_row.debit:=f.quantity;
    debit_row.credit:=0;
    debit_row.obligation_decision_batch_id:=f.decision_batch_id;
    debit_row.obligation_decision_batch_version:=f.decision_batch_version;
    debit_row.obligation_decision_batch_sha256:=f.decision_batch_sha256;
    debit_row.obligation_unit_id:=f.unit_id;
    debit_row.obligation_unit_version:=f.unit_version;
    debit_row.obligation_unit_sha256:=f.unit_sha256;
    debit_row.obligation_candidate_id:=f.candidate_id;
    debit_row.obligation_security_id:=f.security_id;
    debit_row.obligation_execution_window_id:=f.execution_window_id;
    debit_row.obligation_order_id:=f.order_id;
    debit_row.obligation_order_version:=f.order_version;
    debit_row.obligation_order_sha256:=f.order_sha256;
    debit_row.obligation_fill_id:=f.fill_id;
    debit_row.obligation_fill_ordinal:=f.fill_ordinal;
    debit_row.obligation_fill_sha256:=f.fill_sha256;
    debit_row.settlement_obligation_id:=ids.obligation_id;
    debit_row.obligation_lot_id:=l.lot_id;
    debit_row.obligation_lot_creation_sha256:=l.lot_creation_sha256;
    debit_row.obligation_lot_projection_receipt_id:=proof.projection_receipt_id;
    debit_row.obligation_lot_projection_receipt_version:=proof.projection_receipt_version;
    debit_row.obligation_lot_observed_row_version:=proof.observed_row_version;
    debit_row.obligation_lot_observed_projection_sha256:=proof.observed_projection_sha256;
    debit_row.obligation_lot_projection_receipt_sha256:=proof.projection_receipt_sha256;
    credit_row.posting_ordinal:=1;
    credit_row.account_kind:='POSITION_AVAILABLE';
    credit_row.debit:=0;
    credit_row.credit:=f.quantity;
    credit_row.position_lot_id:=l.lot_id;
    credit_row.position_security_id:=l.security_id;
    credit_row.position_lot_creation_sha256:=l.lot_creation_sha256;

    -- 原 T1 hash 在真实 Q21 前仅用其 LOT/obligation 物理外键值，排除 continuation SHA。
    SELECT * INTO STRICT hashes FROM dayu_platform._ledger_build_native_hashes_v1_internal(
        t1_transaction,ARRAY[debit_row,credit_row],'FILL','T1_CREATE');
    t1_transaction:=hashes.transaction_row;
    t1_postings:=hashes.posting_rows;
    obligation.transaction_fingerprint:=t1_transaction.transaction_fingerprint;

    descriptor:=pg_catalog.json_build_object(
        'job_type',d.job_type,'payload_schema_name',d.payload_schema_name,
        'payload_schema_version',d.payload_schema_version,'max_attempts',d.max_attempts,
        'retry_base_seconds',d.retry_base_seconds,'retry_max_seconds',d.retry_max_seconds,
        'lease_duration_seconds',d.lease_duration_seconds);
    template:=pg_catalog.json_build_object(
        'encoding_contract','initial-buy-v1','immutable',dayu_shadow_execution._buy_fill_t1_immutable_v1(obligation),
        'descriptor',descriptor,'definition_id',d.id,'calendar_snapshot_sha256',obligation.calendar_snapshot_sha256,
        'due_market_date',pg_catalog.to_char(obligation.due_market_date,'YYYY-MM-DD'),
        'original_available_at',dayu_platform.knowledge_timestamp_json_v1(obligation.original_available_at)::json,
        'deadline_at',dayu_platform.knowledge_timestamp_json_v1(obligation.deadline_at)::json);
    obligation.continuation_template_bytes:=dayu_platform.encode_pg_retained_json_value_v1(template,1);
    obligation.continuation_template_sha256:=pg_catalog.encode(pg_catalog.sha256(obligation.continuation_template_bytes),'hex');
    obligation.generation_chain_root_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_SETTLEMENT_GENERATION_GENESIS_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
            e.tenant_id,obligation.obligation_id,0,obligation.continuation_template_sha256),1));
    obligation.continuation_payload_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'encoding_contract','initial-buy-v1','template',template,'continuation_generation',0,
        'generation_chain_root_sha256',obligation.generation_chain_root_sha256),1);
    payload_sha:=pg_catalog.encode(pg_catalog.sha256(obligation.continuation_payload_bytes),'hex');
    obligation.continuation_payload_sha256:=payload_sha;
    obligation.continuation_request_fingerprint:=pg_catalog.encode(pg_catalog.sha256(
        dayu_platform.encode_pg_retained_json_value_v1((descriptor::jsonb||pg_catalog.jsonb_build_object(
            'request_payload_schema_name',d.payload_schema_name,'request_payload_schema_version',d.payload_schema_version,
            'request_payload_sha256',payload_sha,
            'available_at',dayu_shadow_execution._buy_fill_t1_job_time_v1(obligation.original_available_at),
            'deadline_at',dayu_shadow_execution._buy_fill_t1_job_time_v1(obligation.deadline_at)))::json,1)),'hex');
    obligation.continuation_request_identity_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_INITIAL_SETTLEMENT_REQUEST_IDENTITY_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
            'definition_id',d.id,'descriptor',descriptor,'idempotency_key',obligation.continuation_job_idempotency_key,
            'payload_bytes',dayu_platform.knowledge_bytea_json_v1(obligation.continuation_payload_bytes)::json,
            'payload_sha256',payload_sha,
            'original_available_at',dayu_platform.knowledge_timestamp_json_v1(obligation.original_available_at)::json,
            'deadline_at',dayu_platform.knowledge_timestamp_json_v1(obligation.deadline_at)::json,
            'request_fingerprint',obligation.continuation_request_fingerprint),1));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_t1_ids_v1(uuid,char,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_t1_immutable_v1(dayu_platform.shadow_settlement_obligations)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_t1_job_time_v1(timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_t1_v1(uuid,dayu_platform.shadow_fills,
    dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts,dayu_platform.execution_effect_bundles)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_buy_fill_t1_ids_v1(uuid,char,uuid),
    dayu_shadow_execution._buy_fill_t1_immutable_v1(dayu_platform.shadow_settlement_obligations),
    dayu_shadow_execution._buy_fill_t1_job_time_v1(timestamptz),
    dayu_shadow_execution._plan_buy_fill_t1_v1(uuid,dayu_platform.shadow_fills,
        dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts,dayu_platform.execution_effect_bundles)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
