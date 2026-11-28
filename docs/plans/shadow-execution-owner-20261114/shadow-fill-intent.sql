-- 首笔 BUY 的 ADMISSION v5 前置 Q02 候选。F2 的锁后订单、数量和后置效果不进入此文档。
-- 安装在配置发布、来源选择和锁后 claim 复验之后。
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INSTALL_DENIED';
    END IF;
    IF EXISTS (SELECT 1 FROM dayu_platform.quant_artifacts
               WHERE schema_name='investment.shadow-buy-simulation-intent') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE ROLE dayu_shadow_buy_intent_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform,dayu_shadow_execution TO dayu_shadow_buy_intent_writer;
CREATE POLICY shadow_buy_intent_writer_read ON dayu_platform.quant_artifacts FOR SELECT TO dayu_shadow_buy_intent_writer
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       AND schema_name='investment.shadow-buy-simulation-intent');
CREATE POLICY shadow_buy_intent_writer_insert ON dayu_platform.quant_artifacts FOR INSERT TO dayu_shadow_buy_intent_writer
WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
            AND schema_name='investment.shadow-buy-simulation-intent');
CREATE POLICY shadow_buy_intent_writer_update ON dayu_platform.quant_artifacts FOR UPDATE TO dayu_shadow_buy_intent_writer
USING (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       AND schema_name='investment.shadow-buy-simulation-intent')
WITH CHECK (tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
            AND schema_name='investment.shadow-buy-simulation-intent');
CREATE POLICY shadow_buy_intent_app_private ON dayu_platform.quant_artifacts AS RESTRICTIVE FOR SELECT TO dayu_platform_app
USING (schema_name<>'investment.shadow-buy-simulation-intent');

GRANT INSERT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,media_type,
              content_mode,inline_bytes,producer_receipt_schema_name,producer_receipt_schema_version,
              producer_receipt_bytes,producer_receipt_sha256,state,row_version,created_at),
      UPDATE (state,row_version,sealed_at),
      SELECT (tenant_id,artifact_id,artifact_version,state,row_version)
ON dayu_platform.quant_artifacts TO dayu_shadow_buy_intent_writer;

CREATE FUNCTION dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(p_tenant uuid,p_request uuid)
RETURNS uuid LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,dayu_platform
AS $body$
    SELECT dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('DAYU_SHADOW_BUY_SIMULATION_INTENT_ID_V1','UTF8')||pg_catalog.decode('00','hex')||
        pg_catalog.uuid_send(p_tenant)||pg_catalog.uuid_send(p_request))
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(p_tenant uuid,p_request uuid)
RETURNS dayu_platform.quant_artifacts
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    cfg dayu_fill_control.producer_config_v1%ROWTYPE;
    artifact dayu_platform.quant_artifacts%ROWTYPE;
    selected record;
    config_bytes bytea;
    config_receipt bytea;
    config_doc json;
    request_binding json;
    config_identity json;
    calendar_source json;
    calendar_bytes bytea;
    trading json;
    document json;
    invalid constant text:='SHADOW_BUY_SIMULATION_INTENT_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_tenant);
    SELECT r.* INTO STRICT q FROM dayu_shadow_execution.shadow_execution_requests r
    WHERE (r.tenant_id,r.request_id)=(p_tenant,p_request);
    IF q.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(q) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    cfg:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    SELECT c.config_bytes INTO STRICT config_bytes
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_tenant,cfg.config_artifact_id,cfg.config_artifact_version,cfg.config_artifact_content_sha256) AS c;
    SELECT a.producer_receipt_bytes INTO STRICT config_receipt FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.state,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        = (p_tenant,cfg.config_artifact_id,cfg.config_artifact_version,cfg.config_artifact_content_sha256,
           cfg.config_schema_name,cfg.config_schema_version,cfg.config_artifact_state,
           cfg.producer_receipt_schema_name,cfg.producer_receipt_schema_version,cfg.producer_receipt_sha256);
    config_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(config_bytes);
    SELECT s.* INTO STRICT selected FROM dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(p_tenant,p_request) s;
    IF (selected.config_sha256=cfg.config_hash AND selected.decision IN ('CANDIDATE','NO_FILL')
        AND selected.market_artifact IS NOT NULL AND selected.market_event_snapshot_sha256 IS NOT NULL
        AND selected.tradability IS NOT NULL AND selected.tradability_raw_bytes IS NOT NULL
        AND (selected.quote IS NULL)=(selected.quote_raw_bytes IS NULL)
        AND (selected.decision<>'CANDIDATE' OR selected.quote IS NOT NULL)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    calendar_source:=config_doc->'calendar';
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,calendar_source,cfg.config_hash);
    calendar_bytes:=dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(p_tenant,calendar_source);
    -- 选择器校验了这份 raw JSON。使用其中的原 TimestampV1 token，不重编码成 PG 显示时间。
    trading:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.tradability_raw_bytes);
    request_binding:=pg_catalog.json_build_object(
        'request_id',q.request_id,'request_record_sha256',q.request_record_sha256,'job_run_id',q.job_run_id,
        'proposal_id',q.proposal_id,'proposal_version',q.proposal_version,'proposal_sha256',q.proposal_sha256);
    config_identity:=pg_catalog.json_build_object(
        'tenant_id',p_tenant,'artifact_id',cfg.config_artifact_id,'artifact_version',cfg.config_artifact_version,
        'artifact_content_sha256',cfg.config_artifact_content_sha256,'schema_name',cfg.config_schema_name,
        'schema_version',cfg.config_schema_version,'state',cfg.config_artifact_state,
        'producer_receipt_schema_name',cfg.producer_receipt_schema_name,
        'producer_receipt_schema_version',cfg.producer_receipt_schema_version,
        'producer_receipt_sha256',cfg.producer_receipt_sha256);
    document:=pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object('schema_name','investment.shadow-buy-simulation-intent','schema_version',1),
        'tenant_id',p_tenant,'request',request_binding,
        'config',pg_catalog.json_build_object(
            'producer_rule_version',cfg.producer_rule_version,'producer_body_sha256',cfg.producer_body_sha256,
            'config_version',cfg.config_version,'config_hash',cfg.config_hash,'artifact',config_identity,
            'inline_bytes',dayu_platform.knowledge_bytea_json_v1(config_bytes)::json,
            'producer_receipt_bytes',dayu_platform.knowledge_bytea_json_v1(config_receipt)::json),
        'window',config_doc->'window',
        'market_event_snapshot_sha256',selected.market_event_snapshot_sha256,
        'market',pg_catalog.json_build_object(
            'artifact',selected.market_artifact,'quote',selected.quote,
            'resolved_raw_bytes',dayu_platform.knowledge_bytea_json_v1(selected.quote_raw_bytes)::json),
        'tradability',pg_catalog.json_build_object(
            'artifact',config_doc->'selection'->'tradability_source',
            'record_ordinal',selected.tradability->'record_ordinal','security_id',trading->'security_id',
            'execution_window_id',trading->'execution_window_id','tradable',trading->'tradable',
            'event_at',trading->'event_at','published_at',trading->'published_at',
            'source_record',selected.tradability->'source_record',
            'resolved_raw_bytes',dayu_platform.knowledge_bytea_json_v1(selected.tradability_raw_bytes)::json),
        'calendar',pg_catalog.json_build_object(
            'artifact',calendar_source,'inline_bytes',dayu_platform.knowledge_bytea_json_v1(calendar_bytes)::json,
            'market_date',pg_catalog.to_char(selected.market_date,'YYYY-MM-DD'),
            'next_open_pg_us',dayu_platform.knowledge_timestamp_json_v1(selected.next_open_at)::json,
            'settlement_deadline_pg_us',dayu_platform.knowledge_timestamp_json_v1(selected.settlement_deadline_at)::json),
        'decision',selected.decision);
    artifact.tenant_id:=p_tenant;
    artifact.artifact_id:=dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(p_tenant,p_request);
    artifact.artifact_version:=1;
    artifact.schema_name:='investment.shadow-buy-simulation-intent';
    artifact.schema_version:=1;
    artifact.media_type:='application/json';
    artifact.content_mode:='INLINE';
    artifact.inline_bytes:=dayu_platform.encode_pg_retained_json_value_v1(document,1);
    artifact.artifact_content_sha256:=pg_catalog.encode(pg_catalog.sha256(artifact.inline_bytes),'hex');
    artifact.producer_receipt_schema_name:='investment.shadow-buy-simulation-intent-receipt';
    artifact.producer_receipt_schema_version:=1;
    artifact.producer_receipt_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object('schema_name',artifact.producer_receipt_schema_name,'schema_version',1),
        'tenant_id',p_tenant,'request_id',q.request_id,'request_record_sha256',q.request_record_sha256,
        'config_hash',cfg.config_hash,'artifact',pg_catalog.json_build_object(
            'artifact_id',artifact.artifact_id,'artifact_version',artifact.artifact_version,
            'artifact_content_sha256',artifact.artifact_content_sha256,'schema_name',artifact.schema_name,
            'schema_version',artifact.schema_version,'state','SEALED')),1);
    artifact.producer_receipt_sha256:=pg_catalog.encode(pg_catalog.sha256(artifact.producer_receipt_bytes),'hex');
    RETURN artifact;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.quant_artifacts%ROWTYPE;
    doc json;
    immutable_error constant text:='SHADOW_BUY_SIMULATION_INTENT_IMMUTABLE';
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.schema_name='investment.shadow-buy-simulation-intent' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=immutable_error;
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='UPDATE' AND OLD.schema_name='investment.shadow-buy-simulation-intent' THEN
        IF (OLD.state,OLD.row_version,NEW.state,NEW.row_version) NOT IN
                (('CREATED',0,'VERIFIED',1),('VERIFIED',1,'SEALED',2))
           OR (pg_catalog.to_jsonb(OLD)-ARRAY['state','row_version','sealed_at'])
              IS DISTINCT FROM (pg_catalog.to_jsonb(NEW)-ARRAY['state','row_version','sealed_at'])
           OR NEW.sealed_at IS DISTINCT FROM (CASE WHEN NEW.state='SEALED' THEN NEW.created_at END) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=immutable_error;
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.schema_name<>'investment.shadow-buy-simulation-intent' THEN
        RETURN NEW;
    END IF;
    IF TG_OP<>'INSERT' OR (NEW.state,NEW.row_version) IS DISTINCT FROM ('CREATED'::varchar,0::bigint)
       OR NEW.sealed_at IS NOT NULL OR pg_catalog.isfinite(NEW.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=immutable_error;
    END IF;
    PERFORM dayu_shadow_execution._assert_application_v1(NEW.tenant_id);
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(NEW.inline_bytes);
    PERFORM dayu_platform._rr_t_uuid_2a898bc9(doc->'request'->'request_id');
    expected:=dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(
        NEW.tenant_id,(doc->'request'->>'request_id')::uuid);
    expected.state:='CREATED';
    expected.row_version:=0;
    expected.created_at:=NEW.created_at;
    IF NEW IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INVALID';
    END IF;
    RETURN NEW;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(p_artifact dayu_platform.quant_artifacts)
RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stamp timestamptz:=pg_catalog.clock_timestamp();
    retry constant text:='SHADOW_BUY_SIMULATION_INTENT_RETRY';
BEGIN
    INSERT INTO dayu_platform.quant_artifacts (
        tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,media_type,content_mode,
        inline_bytes,producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_bytes,
        producer_receipt_sha256,state,row_version,created_at
    ) VALUES (
        p_artifact.tenant_id,p_artifact.artifact_id,p_artifact.artifact_version,p_artifact.artifact_content_sha256,
        'investment.shadow-buy-simulation-intent',1,'application/json','INLINE',p_artifact.inline_bytes,
        'investment.shadow-buy-simulation-intent-receipt',1,p_artifact.producer_receipt_bytes,
        p_artifact.producer_receipt_sha256,'CREATED',0,stamp
    ) ON CONFLICT ON CONSTRAINT pk_quant_artifacts DO NOTHING;
    IF NOT FOUND THEN RETURN; END IF;
    UPDATE dayu_platform.quant_artifacts SET state='VERIFIED',row_version=1
    WHERE (tenant_id,artifact_id,artifact_version,state,row_version)
        = (p_artifact.tenant_id,p_artifact.artifact_id,p_artifact.artifact_version,'CREATED',0);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry; END IF;
    UPDATE dayu_platform.quant_artifacts SET state='SEALED',row_version=2,sealed_at=stamp
    WHERE (tenant_id,artifact_id,artifact_version,state,row_version)
        = (p_artifact.tenant_id,p_artifact.artifact_id,p_artifact.artifact_version,'VERIFIED',1);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=retry; END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(p_tenant uuid,p_request uuid)
RETURNS dayu_platform.quant_artifacts LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stored dayu_platform.quant_artifacts%ROWTYPE;
    expected dayu_platform.quant_artifacts%ROWTYPE;
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_tenant);
    -- 原 Q02 INLINE 物理形状保证 resource_reference_bytes 为 NULL。其余字段均读取实际列。
    SELECT a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.media_type,a.content_mode,a.inline_bytes,NULL::bytea,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_bytes,
           a.producer_receipt_sha256,a.state,a.row_version,a.created_at,a.sealed_at
    INTO stored FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version) =
        (p_tenant,dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(p_tenant,p_request),1);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_UNAVAILABLE';
    END IF;
    expected:=dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(p_tenant,p_request);
    expected.state:='SEALED';
    expected.row_version:=2;
    expected.created_at:=stored.created_at;
    expected.sealed_at:=stored.created_at;
    IF pg_catalog.isfinite(stored.created_at) IS NOT TRUE OR stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INVALID';
    END IF;
    RETURN stored;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_platform.quant_artifacts LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    planned dayu_platform.quant_artifacts%ROWTYPE;
    retained dayu_platform.quant_artifacts%ROWTYPE;
BEGIN
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    planned:=dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(p_tenant,p_request);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    PERFORM dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(planned);
    retained:=dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(p_tenant,p_request);
    IF retained.inline_bytes IS DISTINCT FROM planned.inline_bytes
       OR retained.producer_receipt_bytes IS DISTINCT FROM planned.producer_receipt_bytes THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_SIMULATION_INTENT_INVALID';
    END IF;
    -- 触发器和读回可能耗时。发布事务仍须在最后确认同一租约及来源授权。
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN retained;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(dayu_platform.quant_artifacts)
    OWNER TO dayu_shadow_buy_intent_writer;
ALTER FUNCTION dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._shadow_buy_simulation_intent_id_v1(uuid,uuid),
    dayu_shadow_execution._plan_shadow_buy_simulation_intent_v1(uuid,uuid),
    dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1(),
    dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(dayu_platform.quant_artifacts),
    dayu_shadow_execution._read_shadow_buy_simulation_intent_v1(uuid,uuid),
    dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution._write_shadow_buy_simulation_intent_v1(dayu_platform.quant_artifacts)
TO dayu_platform_function_owner;

CREATE TRIGGER guard_shadow_buy_simulation_intent_v1 BEFORE INSERT OR UPDATE OR DELETE ON dayu_platform.quant_artifacts
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._guard_shadow_buy_simulation_intent_v1();
ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER guard_shadow_buy_simulation_intent_v1;
