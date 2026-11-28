-- B03 截止终态的纯值计划。调用者仍须提供锁定的原 Q21/Q75 与唯一锁后数据库时钟。
-- 复用原 Q21 帧预算及 Q75 编码。Q78 归属在外层持久化阶段补全。
DO $verify$
DECLARE
    source record;
    installed pg_catalog.pg_proc%ROWTYPE;
    q21_body text;
    expected_config text[];
    invalid constant text:='O15_DEADLINE_VALUE_CODEC_SOURCE_INVALID';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
        OR current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0
        OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    FOR source IN SELECT * FROM (VALUES
        ('dayu_platform._normal_settlement_q021_hash_v1_internal(dayu_platform.shadow_settlement_obligations)',
            '9fd4ebc0481683956041e38b77cff37f4ce0b3a2190637f15c3d667a08032b2a','character',true),
        ('dayu_platform.knowledge_q075_content_json_v1(dayu_platform.shadow_settlement_obligation_events)',
            '256d770e7c9a301791611fc8990b4eb3fce56f07c66d70eded7f9a4c64a1c544','text',false),
        ('dayu_platform.knowledge_settlement_content_preimage_v1(dayu_platform.shadow_settlement_obligation_events)',
            'fd5401634fcd8a6b748df37b59d8baf1e6ffa443bcf513ae0afb627221282b6f','bytea',false)
    ) AS s(signature,body_sha,return_type,utc)
    LOOP
        SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=to_regprocedure(source.signature);
        expected_config:=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
            || CASE WHEN source.utc THEN ARRAY['TimeZone=UTC'] ELSE ARRAY[]::text[] END;
        IF installed.proowner<>'dayu_platform_function_owner'::regrole OR installed.prokind<>'f'
           OR installed.provolatile<>'i' OR installed.proparallel<>'u'
           OR NOT installed.prosecdef OR installed.proisstrict OR installed.proretset
           OR installed.prorettype IS DISTINCT FROM to_regtype(source.return_type)::oid
           OR installed.proconfig IS DISTINCT FROM expected_config
           OR encode(sha256(convert_to(installed.prosrc,'UTF8')),'hex') IS DISTINCT FROM source.body_sha
           OR EXISTS (
               SELECT 1 FROM aclexplode(coalesce(installed.proacl,acldefault('f',installed.proowner))) a
               WHERE a.grantee<>installed.proowner
           ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=source.signature;
        END IF;
        IF source.utc THEN
            q21_body:=replace(installed.prosrc,'RETURN v_b03_digest21::char(64);','RETURN v_b03_preimage21;');
        END IF;
    END LOOP;
    -- 归档 B03 固定 94 字段构造器与原 Q21 哈希中的嵌套投影片段逐字节相同
    -- （仅局部变量名不同）。只改变外层返回值，保留原编码、原预算及全部原检查。
    IF encode(sha256(convert_to(q21_body,'UTF8')),'hex')
        IS DISTINCT FROM 'ce8626504ffc31b0072e9742bb02c5fc340ee4ffb2aaf7f3c23b852a71b50891' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE format(
        'CREATE FUNCTION dayu_platform._o15_deadline_q021_preimage_v1(p_row dayu_platform.shadow_settlement_obligations)
          RETURNS bytea LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
          SET search_path=pg_catalog,dayu_platform SET row_security=on SET TimeZone=''UTC'' AS %L',q21_body);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$verify$;

ALTER FUNCTION dayu_platform._o15_deadline_q021_preimage_v1(dayu_platform.shadow_settlement_obligations)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._o15_deadline_q021_preimage_v1(dayu_platform.shadow_settlement_obligations)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._plan_o15_deadline_values_v1(
    p_old dayu_platform.shadow_settlement_obligations,
    p_previous dayu_platform.shadow_settlement_obligation_events,
    p_observed_at timestamptz
) RETURNS TABLE(
    planned_obligation dayu_platform.shadow_settlement_obligations,
    planned_event dayu_platform.shadow_settlement_obligation_events,
    obligation_preimage bytea,event_preimage bytea
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invalid constant text:='O15_DEADLINE_VALUE_SOURCE_INVALID';
BEGIN
    IF (p_old.economic_state IN ('PENDING_T1','DUE') AND p_old.enqueue_state IN ('PENDING','CONFIRMED')
        AND p_old.row_version>=0 AND p_previous.event_ordinal>=0 AND p_previous.knowledge_commit_ordinal>0
        AND isfinite(p_old.original_available_at) AND isfinite(p_old.deadline_at)
        AND p_old.original_available_at<p_old.deadline_at
        AND isfinite(p_old.created_at) AND isfinite(p_previous.created_at) AND isfinite(p_previous.business_effective_at)
        AND p_previous.business_effective_at<=p_previous.created_at AND p_old.created_at<=p_previous.created_at
        AND isfinite(p_observed_at) AND p_observed_at>=greatest(p_old.deadline_at,p_previous.created_at)
        AND ((p_old.enqueue_state='PENDING' AND num_nonnulls(p_old.continuation_job_run_id,
                p_old.job_request_receipt_id,p_old.job_request_receipt_version,p_old.job_request_receipt_sha256)=0)
              OR (p_old.enqueue_state='CONFIRMED' AND num_nonnulls(p_old.continuation_job_run_id,
                p_old.job_request_receipt_id,p_old.job_request_receipt_version,p_old.job_request_receipt_sha256)=4))
        AND ROW(p_previous.new_row_version,p_previous.new_continuation_sha256,p_previous.new_enqueue_state,
                p_previous.new_economic_state)
            =ROW(p_old.row_version,p_old.continuation_sha256,p_old.enqueue_state,p_old.economic_state)
        AND p_previous.event_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_content_preimage_v1(p_previous)),'hex')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF p_old.row_version=9223372036854775807 OR p_previous.event_ordinal=9223372036854775807 THEN
        RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='B03_NATIVE_INCREMENT_OVERFLOW';
    END IF;
    -- 以下完整固定字段已来自 OLD21。相等后可直接复用原 Q75 的类型和字段顺序。
    IF ROW(p_previous.tenant_id,p_previous.experiment_id,p_previous.experiment_version,p_previous.experiment_config_sha256,
           p_previous.decision_batch_id,p_previous.decision_batch_version,p_previous.decision_batch_sha256,
           p_previous.arm_id,p_previous.arm_code,p_previous.portfolio_id,p_previous.portfolio_version,p_previous.portfolio_sha256,
           p_previous.unit_id,p_previous.unit_version,p_previous.unit_sha256,p_previous.candidate_id,p_previous.security_id,
           p_previous.execution_window_id,p_previous.order_id,p_previous.order_version,p_previous.order_sha256,
           p_previous.fill_id,p_previous.fill_ordinal,p_previous.fill_sha256,p_previous.obligation_id,
           p_previous.lot_id,p_previous.lot_creation_sha256,p_previous.lot_projection_receipt_id,
           p_previous.lot_projection_receipt_version,p_previous.lot_observed_row_version,
           p_previous.lot_observed_projection_sha256,p_previous.lot_projection_receipt_sha256,
           p_previous.calendar_snapshot_sha256,p_previous.continuation_generation,p_previous.continuation_request_identity_sha256,
           p_previous.generation_chain_root_sha256,p_previous.job_run_id,p_previous.job_request_receipt_id,
           p_previous.job_request_receipt_version,p_previous.job_request_receipt_sha256,
           p_previous.original_available_at,p_previous.deadline_at)
        IS DISTINCT FROM
        ROW(p_old.tenant_id,p_old.experiment_id,p_old.experiment_version,p_old.experiment_config_sha256,
            p_old.decision_batch_id,p_old.decision_batch_version,p_old.decision_batch_sha256,
            p_old.arm_id,p_old.arm_code,p_old.portfolio_id,p_old.portfolio_version,p_old.portfolio_sha256,
            p_old.unit_id,p_old.unit_version,p_old.unit_sha256,p_old.candidate_id,p_old.security_id,
            p_old.execution_window_id,p_old.order_id,p_old.order_version,p_old.order_sha256,
            p_old.fill_id,p_old.fill_ordinal,p_old.fill_sha256,p_old.obligation_id,
            p_old.lot_id,p_old.lot_creation_sha256,p_old.lot_projection_receipt_id,
            p_old.lot_projection_receipt_version,p_old.lot_observed_row_version,
            p_old.lot_observed_projection_sha256,p_old.lot_projection_receipt_sha256,
            p_old.calendar_snapshot_sha256,p_old.continuation_generation,p_old.continuation_request_identity_sha256,
            p_old.generation_chain_root_sha256,p_old.continuation_job_run_id,p_old.job_request_receipt_id,
            p_old.job_request_receipt_version,p_old.job_request_receipt_sha256,p_old.original_available_at,p_old.deadline_at)
       OR p_old.continuation_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q021_hash_v1_internal(p_old) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    planned_obligation:=p_old;
    planned_obligation.economic_state:='FAILED_CLOSED';
    planned_obligation.row_version:=p_old.row_version+1;
    planned_obligation.closed_at:=coalesce(p_old.closed_at,p_observed_at);
    obligation_preimage:=dayu_platform._o15_deadline_q021_preimage_v1(planned_obligation);
    planned_obligation.continuation_sha256:=encode(sha256(obligation_preimage),'hex');

    planned_event:=p_previous;
    planned_event.event_ordinal:=p_previous.event_ordinal+1;
    planned_event.event_kind:='FAILED_CLOSED';
    planned_event.business_effective_at:=p_observed_at;
    planned_event.knowledge_commit_ordinal:=NULL;
    planned_event.knowledge_manifest_root_sha256:=NULL;
    planned_event.knowledge_commit_sha256:=NULL;
    planned_event.prior_event_ordinal:=p_previous.event_ordinal;
    planned_event.prior_event_sha256:=p_previous.event_sha256;
    planned_event.prior_row_version:=p_old.row_version;
    planned_event.prior_continuation_sha256:=p_old.continuation_sha256;
    planned_event.prior_enqueue_state:=p_old.enqueue_state;
    planned_event.prior_economic_state:=p_old.economic_state;
    planned_event.new_row_version:=planned_obligation.row_version;
    planned_event.new_continuation_sha256:=planned_obligation.continuation_sha256;
    planned_event.new_enqueue_state:=planned_obligation.enqueue_state;
    planned_event.new_economic_state:=planned_obligation.economic_state;
    planned_event.created_at:=p_observed_at;
    -- 固定原编码器读取这 56 个普通字段，不读取未来 Q78 三元组或自身 event SHA。
    event_preimage:=dayu_platform.knowledge_settlement_content_preimage_v1(planned_event);
    IF octet_length(event_preimage) NOT BETWEEN 1 AND 67108864 THEN
        RAISE EXCEPTION USING ERRCODE='22003',MESSAGE='B03_WHOLE_FRAME_BOUND';
    END IF;
    planned_event.event_sha256:=encode(sha256(event_preimage),'hex');
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_platform._plan_o15_deadline_values_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._plan_o15_deadline_values_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
