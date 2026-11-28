-- 首笔正额 BUY 的私有 Q44/Q45 写入候选。原表、原 FK、原 O14 读取与账本均保留。
-- v6 native-leaf-matrix.json SHA-256 679ae19fa3e4ae92028b17b3f654f1a04b06267c2f08eead6b4d800170c798cc。
-- 订单哈希采用冻结 v6 候选域；Q45 载荷和状态 CAS 为独立版本候选，须与发布注册表核验后启用。
GRANT INSERT ON dayu_platform.shadow_orders,dayu_platform.shadow_order_events TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,projection_sha256) ON dayu_platform.shadow_orders TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._plan_buy_admission_order_id_v1(p_intent_root char(64)) RETURNS uuid
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on
AS $body$
BEGIN
    IF (p_intent_root COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_ORDER_INVALID';
    END IF;
    RETURN dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('ADMISSION_ORDER_V6:'||p_intent_root,'UTF8'));
END;
$body$;

-- 候选事件文档绑定原 Q45 列和完整前后投影；事件序数是同一 owner 时间内的顺序。
CREATE FUNCTION dayu_shadow_execution._build_buy_admission_order_event_v1(
    p_order dayu_platform.shadow_orders,p_prior dayu_platform.shadow_orders,
    p_prior_event dayu_platform.shadow_order_events
) RETURNS dayu_platform.shadow_order_events
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    candidate dayu_platform.shadow_order_events%ROWTYPE;
    event_payload jsonb;
BEGIN
    candidate:=ROW(
        p_order.tenant_id,p_order.experiment_id,p_order.experiment_version,p_order.experiment_config_sha256,
        p_order.decision_batch_id,p_order.decision_batch_version,p_order.decision_batch_sha256,
        p_order.arm_id,p_order.arm_code,p_order.portfolio_id,p_order.portfolio_version,p_order.portfolio_sha256,
        p_order.unit_id,p_order.unit_version,p_order.unit_sha256,p_order.candidate_id,p_order.security_id,
        p_order.execution_window_id,p_order.order_id,p_order.order_version,p_order.order_sha256,
        (p_order.row_version-1)::integer,p_order.state,
        p_order.last_effect_kind,p_order.last_effect_ordinal,p_order.last_effect_bundle_id,
        p_order.last_effect_bundle_version,p_order.last_effect_bundle_sha256,NULL,NULL,p_order.created_at
    );
    event_payload:=(pg_catalog.to_jsonb(candidate)-ARRAY['event_bytes','event_sha256','occurred_at'])
        ||pg_catalog.jsonb_build_object(
            'schema','investment.shadow-buy-admission-order-event-candidate/v1',
            'occurred_at',dayu_platform.knowledge_timestamp_json_v1(candidate.occurred_at)::jsonb,
            'prior_event_sha256',p_prior_event.event_sha256,
            'prior_state',p_prior.state,'prior_row_version',p_prior.row_version,
            'prior_projection_sha256',p_prior.projection_sha256,
            'new_state',p_order.state,'new_row_version',p_order.row_version,
            'new_projection_sha256',p_order.projection_sha256);
    candidate.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1(event_payload::json,1);
    candidate.event_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_BUY_ADMISSION_ORDER_EVENT_CANDIDATE_V1',candidate.event_bytes);
    RETURN candidate;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_admission_order_preimages_v6(p_row dayu_platform.shadow_orders)
RETURNS TABLE (creation_preimage bytea,projection_preimage bytea)
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT pg_catalog.convert_to('['||pg_catalog.string_agg(entry,',' ORDER BY ordinal) FILTER (WHERE creation)||']','UTF8'),
           pg_catalog.convert_to('['||pg_catalog.string_agg(entry,',' ORDER BY ordinal)||']','UTF8')
    FROM (VALUES
        (1,'tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.tenant_id::pg_catalog.text),true),
        (2,'experiment_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.experiment_id::pg_catalog.text),true),
        (3,'experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.experiment_version),true),
        (4,'experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256),true),
        (5,'decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.decision_batch_id::pg_catalog.text),true),
        (6,'decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.decision_batch_version),true),
        (7,'decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.decision_batch_sha256),true),
        (8,'arm_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.arm_id::pg_catalog.text),true),
        (9,'arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(p_row.arm_code::pg_catalog.text),true),
        (10,'portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::pg_catalog.text),true),
        (11,'portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version),true),
        (12,'portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256),true),
        (13,'unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.unit_id::pg_catalog.text),true),
        (14,'unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.unit_version),true),
        (15,'unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.unit_sha256),true),
        (16,'candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.candidate_id::pg_catalog.text),true),
        (17,'security_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.security_id::pg_catalog.text),true),
        (18,'execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.execution_window_id::pg_catalog.text),true),
        (19,'admission_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.admission_id::pg_catalog.text),true),
        (20,'admission_effect_key_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.admission_effect_key_sha256),true),
        (21,'admission_reservation_manifest_root_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.admission_reservation_manifest_root_sha256),true),
        (22,'order_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.order_id::pg_catalog.text),true),
        (23,'order_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.order_version),true),
        (24,'order_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.order_sha256),false),
        (25,'current_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.current_quantity),true),
        (26,'accepted_target_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.accepted_target_quantity),true),
        (27,'accepted_delta_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.accepted_delta_quantity),true),
        (28,'side','varchar(4)',dayu_platform.knowledge_text_json_v1(p_row.side::pg_catalog.text),true),
        (29,'ordered_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.ordered_quantity),true),
        (30,'lot_size','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.lot_size),true),
        (31,'filled_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_row.filled_quantity),false),
        (32,'state','varchar(20)',dayu_platform.knowledge_text_json_v1(p_row.state::pg_catalog.text),false),
        (33,'created_decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.created_decision_batch_id::pg_catalog.text),true),
        (34,'created_decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.created_decision_batch_version),true),
        (35,'created_decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.created_decision_batch_sha256),true),
        (36,'created_unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.created_unit_id::pg_catalog.text),true),
        (37,'created_unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.created_unit_version),true),
        (38,'created_unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.created_unit_sha256),true),
        (39,'created_candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.created_candidate_id::pg_catalog.text),true),
        (40,'created_security_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.created_security_id::pg_catalog.text),true),
        (41,'created_execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.created_execution_window_id::pg_catalog.text),true),
        (42,'created_effect_kind','varchar(24)',dayu_platform.knowledge_text_json_v1(p_row.created_effect_kind::pg_catalog.text),true),
        (43,'created_effect_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_row.created_effect_ordinal),true),
        (44,'created_effect_bundle_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.created_effect_bundle_id::pg_catalog.text),true),
        (45,'created_effect_bundle_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.created_effect_bundle_version),true),
        (46,'created_effect_bundle_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.created_effect_bundle_sha256),true),
        (47,'last_decision_batch_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.last_decision_batch_id::pg_catalog.text),false),
        (48,'last_decision_batch_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.last_decision_batch_version),false),
        (49,'last_decision_batch_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.last_decision_batch_sha256),false),
        (50,'last_unit_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.last_unit_id::pg_catalog.text),false),
        (51,'last_unit_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.last_unit_version),false),
        (52,'last_unit_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.last_unit_sha256),false),
        (53,'last_candidate_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.last_candidate_id::pg_catalog.text),false),
        (54,'last_security_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.last_security_id::pg_catalog.text),false),
        (55,'last_execution_window_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.last_execution_window_id::pg_catalog.text),false),
        (56,'last_effect_kind','varchar(24)',dayu_platform.knowledge_text_json_v1(p_row.last_effect_kind::pg_catalog.text),false),
        (57,'last_effect_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_row.last_effect_ordinal),false),
        (58,'last_effect_bundle_id','uuid',dayu_platform.knowledge_text_json_v1(p_row.last_effect_bundle_id::pg_catalog.text),false),
        (59,'last_effect_bundle_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.last_effect_bundle_version),false),
        (60,'last_effect_bundle_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_row.last_effect_bundle_sha256),false),
        (61,'row_version','bigint',dayu_platform.knowledge_int8_json_v1(p_row.row_version),false),
        (62,'created_at','timestamptz',dayu_platform.knowledge_timestamp_json_v1(p_row.created_at),true),
        (63,'closed_at','timestamptz',dayu_platform.knowledge_timestamp_json_v1(p_row.closed_at),false)
    ) v(ordinal,name,sql_type,token,creation)
    CROSS JOIN LATERAL (
        SELECT '{"name":"'||v.name||'","sql_type":"'||v.sql_type||'","value":'||v.token||'}' AS entry
    ) wire
$body$;

CREATE FUNCTION dayu_shadow_execution._write_buy_admission_order_v1(
    p_intent_root char(64),p_effect dayu_platform.execution_effect_bundles,
    p_admission dayu_platform.shadow_admission_receipts,
    p_member dayu_platform.shadow_admission_reservation_memberships
) RETURNS TABLE (order_row dayu_platform.shadow_orders,order_events dayu_platform.shadow_order_events[])
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    order_id_v uuid;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    admission dayu_platform.shadow_admission_receipts%ROWTYPE;
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    risk dayu_platform.risk_verdicts%ROWTYPE;
    order_created dayu_platform.shadow_orders%ROWTYPE;
    order_accepted dayu_platform.shadow_orders%ROWTYPE;
    observed dayu_platform.shadow_orders%ROWTYPE;
    event_created dayu_platform.shadow_order_events%ROWTYPE;
    event_accepted dayu_platform.shadow_order_events%ROWTYPE;
    preimage record;
    invalid constant text:='SHADOW_BUY_ADMISSION_ORDER_INVALID';
BEGIN
    order_id_v:=dayu_shadow_execution._plan_buy_admission_order_id_v1(p_intent_root);
    IF p_effect.tenant_id IS NULL OR p_effect.tenant_id IS DISTINCT FROM
        NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;

    -- 同一 owner 事务已按全局顺序锁定操作来源；本叶节点从原关系重选全部持久父项。
    SELECT e.* INTO effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)=
        (p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    SELECT a.* INTO admission FROM dayu_platform.shadow_admission_receipts a
    WHERE (a.tenant_id,a.admission_id)=(p_effect.tenant_id,p_admission.admission_id);
    SELECT m.* INTO member FROM dayu_platform.shadow_admission_reservation_memberships m
    WHERE (m.tenant_id,m.admission_id,m.membership_ordinal)=(admission.tenant_id,admission.admission_id,0);
    SELECT r.* INTO risk FROM dayu_platform.risk_verdicts r
    WHERE (r.tenant_id,r.risk_verdict_id,r.verdict_sha256)=(effect.tenant_id,effect.risk_verdict_id,effect.verdict_sha256);
    IF ROW(effect,admission,member) IS DISTINCT FROM ROW(p_effect,p_admission,p_member)
       OR (
        (effect.effect_kind,effect.effect_ordinal,effect.effect_bundle_version) = ('ADMISSION',0,1)
        AND effect.expected_order_event_count=2 AND effect.expected_admission_reservation_membership_count=1
        AND effect.execution_effect_bundle_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_EFFECT_V5:'||p_intent_root,'UTF8'))
        AND effect.effect_key_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_OPERATION_KEY_V5',pg_catalog.convert_to(p_intent_root::text,'UTF8'))
        AND effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',
            pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
        AND (admission.execution_effect_bundle_id,admission.effect_bundle_version,admission.effect_bundle_sha256,
             admission.effect_kind,admission.effect_ordinal,admission.effect_key_sha256)
            = (effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256,
               effect.effect_kind,effect.effect_ordinal,effect.effect_key_sha256)
        AND (admission.proposal_id,admission.proposal_version,admission.proposal_sha256,
             admission.risk_verdict_id,admission.verdict_sha256)
            = (effect.proposal_id,effect.proposal_version,effect.proposal_sha256,effect.risk_verdict_id,effect.verdict_sha256)
        AND admission.admission_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_RECEIPT_V5:'||p_intent_root,'UTF8'))
        AND admission.reservation_manifest_root_sha256=p_intent_root
        AND admission.side='BUY' AND admission.ordered_quantity>0 AND admission.lot_size>0
        AND admission.ordered_quantity=admission.accepted_delta_quantity
        AND admission.expected_reservation_member_count=1 AND pg_catalog.isfinite(effect.created_at)
        AND admission.created_at=effect.created_at AND member.created_at=effect.created_at
        AND risk.verdict='ACCEPT' AND (risk.current_quantity,risk.accepted_target_quantity,
             risk.accepted_delta_quantity,risk.lot_size)=(admission.current_quantity,
             admission.accepted_target_quantity,admission.accepted_delta_quantity,admission.lot_size)
        AND member.reservation_purpose='BUY_CASH_CEILING' AND member.resource_kind='CASH'
        AND member.reservation_resource_kind='CASH' AND member.required_amount>0
        AND member.reservation_effect_key_sha256=effect.effect_key_sha256
        AND member.reservation_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_RESERVATION_V5:'||p_intent_root||':0','UTF8'))
        AND member.reservation_projection_receipt_version=1 AND member.reservation_observed_row_version=1
       ) IS NOT TRUE OR (
        SELECT pg_catalog.count(*) FROM dayu_platform.shadow_admission_reservation_memberships m
        WHERE (m.tenant_id,m.admission_id)=(admission.tenant_id,admission.admission_id)
       )<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    order_created:=ROW(
        admission.tenant_id,admission.experiment_id,admission.experiment_version,admission.experiment_config_sha256,
        admission.decision_batch_id,admission.decision_batch_version,admission.decision_batch_sha256,
        admission.arm_id,admission.arm_code,admission.portfolio_id,admission.portfolio_version,admission.portfolio_sha256,
        admission.unit_id,admission.unit_version,admission.unit_sha256,admission.candidate_id,admission.security_id,
        admission.execution_window_id,admission.admission_id,admission.effect_key_sha256,
        admission.reservation_manifest_root_sha256,order_id_v,1,NULL,admission.current_quantity,
        admission.accepted_target_quantity,admission.accepted_delta_quantity,admission.side,admission.ordered_quantity,
        admission.lot_size,0,'CREATED',
        effect.decision_batch_id,effect.decision_batch_version,effect.decision_batch_sha256,
        effect.unit_id,effect.unit_version,effect.unit_sha256,effect.candidate_id,effect.security_id,
        effect.execution_window_id,effect.effect_kind,effect.effect_ordinal,effect.execution_effect_bundle_id,
        effect.effect_bundle_version,effect.effect_bundle_sha256,
        effect.decision_batch_id,effect.decision_batch_version,effect.decision_batch_sha256,
        effect.unit_id,effect.unit_version,effect.unit_sha256,effect.candidate_id,effect.security_id,
        effect.execution_window_id,effect.effect_kind,effect.effect_ordinal,effect.execution_effect_bundle_id,
        effect.effect_bundle_version,effect.effect_bundle_sha256,NULL,1,effect.created_at,NULL
    );
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_created);
    order_created.order_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_CREATION_V6',
        preimage.creation_preimage);
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_created);
    order_created.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_PROJECTION_V6',
        preimage.projection_preimage);
    order_accepted:=order_created;
    order_accepted.state:='ACCEPTED';
    order_accepted.row_version:=order_created.row_version+1;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_accepted);
    order_accepted.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_PROJECTION_V6',
        preimage.projection_preimage);
    event_created:=dayu_shadow_execution._build_buy_admission_order_event_v1(order_created,NULL,NULL);
    event_accepted:=dayu_shadow_execution._build_buy_admission_order_event_v1(order_accepted,order_created,event_created);

    SELECT o.* INTO observed FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.order_id,o.order_version)=(order_created.tenant_id,order_id_v,1)
    FOR UPDATE;
    IF NOT FOUND THEN
        INSERT INTO dayu_platform.shadow_orders SELECT (order_created).* RETURNING * INTO observed;
        IF observed IS DISTINCT FROM order_created THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        INSERT INTO dayu_platform.shadow_order_events SELECT (event_created).*;
        UPDATE dayu_platform.shadow_orders o
        SET state=order_accepted.state,row_version=order_accepted.row_version,
            projection_sha256=order_accepted.projection_sha256
        WHERE (o.tenant_id,o.order_id,o.order_version)=(order_created.tenant_id,order_id_v,1)
          AND o IS NOT DISTINCT FROM order_created
        RETURNING * INTO observed;
        IF NOT FOUND OR observed IS DISTINCT FROM order_accepted THEN
            RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid;
        END IF;
        INSERT INTO dayu_platform.shadow_order_events SELECT (event_accepted).*;
    END IF;
    -- 已有记录只在与相同计划、完整候选版本和事件逐值相等时读回。后继效果由外层处理。
    SELECT o.* INTO order_row FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.order_id,o.order_version)=(order_created.tenant_id,order_id_v,1);
    SELECT pg_catalog.array_agg(x ORDER BY x.event_ordinal) INTO order_events FROM dayu_platform.shadow_order_events x
    WHERE (x.tenant_id,x.order_id,x.order_version)=(order_created.tenant_id,order_id_v,1);
    IF order_row IS DISTINCT FROM order_accepted OR order_events IS DISTINCT FROM ARRAY[event_created,event_accepted] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_buy_admission_order_id_v1(char) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_admission_order_preimages_v6(dayu_platform.shadow_orders)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._build_buy_admission_order_event_v1(dayu_platform.shadow_orders,
    dayu_platform.shadow_orders,dayu_platform.shadow_order_events) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._write_buy_admission_order_v1(char,dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_buy_admission_order_id_v1(char),
    dayu_shadow_execution._buy_admission_order_preimages_v6(dayu_platform.shadow_orders),
    dayu_shadow_execution._build_buy_admission_order_event_v1(dayu_platform.shadow_orders,dayu_platform.shadow_orders,
        dayu_platform.shadow_order_events),
    dayu_shadow_execution._write_buy_admission_order_v1(char,dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
