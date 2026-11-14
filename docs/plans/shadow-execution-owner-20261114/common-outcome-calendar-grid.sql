-- Independent complete-window source gate for the staged close-only risk grid.
-- The independent schedule also approves the logical economic operation-time rule for interior points.
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='OUTCOME_CALENDAR_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE TABLE dayu_platform.staged_outcome_calendar_approvals_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 char(64) NOT NULL,
    calendar_snapshot_sha256 char(64) NOT NULL CHECK (calendar_snapshot_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    schedule_artifact_id uuid NOT NULL,
    schedule_artifact_version bigint NOT NULL CHECK (schedule_artifact_version>0),
    schedule_artifact_content_sha256 char(64) NOT NULL CHECK (schedule_artifact_content_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    schedule_receipt_sha256 char(64) NOT NULL CHECK (schedule_receipt_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                 outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        REFERENCES dayu_platform.common_outcome_snapshots (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
        REFERENCES dayu_platform.staged_outcome_mark_grid_approvals_v1 (
            tenant_id,outcome_snapshot_id,outcome_snapshot_version
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,schedule_artifact_id,schedule_artifact_version,schedule_artifact_content_sha256)
        REFERENCES dayu_platform.quant_artifacts (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
        MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_outcome_calendar_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_outcome_calendar_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_outcome_calendar_tenant_read_v1
ON dayu_platform.staged_outcome_calendar_approvals_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_outcome_calendar_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_outcome_calendar_approvals_v1 TO dayu_platform_function_owner;
CREATE TRIGGER staged_outcome_calendar_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_outcome_calendar_approvals_v1 FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_outcome_calendar_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_outcome_calendar_approvals_v1 FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_outcome_calendar_approvals_v1 ENABLE ALWAYS TRIGGER staged_outcome_calendar_no_change_v1;
ALTER TABLE dayu_platform.staged_outcome_calendar_approvals_v1 ENABLE ALWAYS TRIGGER staged_outcome_calendar_no_truncate_v1;

CREATE FUNCTION dayu_platform._derive_outcome_calendar_grid_v1(
    p_common dayu_platform.common_outcome_snapshots,
    p_approval dayu_platform.staged_outcome_calendar_approvals_v1
) RETURNS TABLE(mark_at timestamptz,grid_ordinal bigint,calendar_schedule_sha256 char(64),mark_grid_sha256 char(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    grid dayu_platform.staged_outcome_mark_grid_approvals_v1%ROWTYPE;
    calendar_artifact record;
    schedule_artifact record;
    market jsonb;
    calendar_identity jsonb;
    native_calendar jsonb;
    close_calendar jsonb;
    expected_native jsonb;
    actual_native jsonb;
    points timestamptz[];
    actual_points timestamptz[];
    first_day date;
    last_day date;
    one_day date;
    weekday_item jsonb;
    is_open boolean;
    opening timestamptz;
    closing timestamptz;
    first_grid_root character(64);
    root_count bigint;
    invalid constant text:='OUTCOME_CALENDAR_GRID_INVALID';
BEGIN
    IF (p_common.snapshot_state IN ('DRAFT','CUT_SEALED','SEALED')
        AND p_common.valuation_method='REVIEWED_OFFICIAL_CLOSE_V1'
        AND p_common.return_anchor_kind='OUTCOME_AS_OF'
        AND p_common.return_observation_end_at=p_common.as_of_at
        AND isfinite(p_common.return_observation_start_at) AND isfinite(p_common.as_of_at) AND isfinite(p_common.cutoff_at)
        AND p_common.return_observation_start_at<p_common.as_of_at
        AND p_common.as_of_at<=p_common.cutoff_at AND p_common.cutoff_at<=p_approval.approved_at
        AND (p_common.cut_sealed_at IS NULL OR p_approval.approved_at<=p_common.cut_sealed_at)
        AND p_common.calendar_snapshot_sha256=p_approval.calendar_snapshot_sha256
        AND ROW(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
            =ROW(p_approval.tenant_id,p_approval.experiment_id,p_approval.experiment_version,p_approval.experiment_config_sha256,
                 p_approval.outcome_snapshot_id,p_approval.outcome_snapshot_version,p_approval.outcome_snapshot_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    first_day:=(p_common.return_observation_start_at AT TIME ZONE p_common.return_anchor_timezone)::date;
    last_day:=(p_common.as_of_at AT TIME ZONE p_common.return_anchor_timezone)::date;
    IF last_day-first_day NOT BETWEEN 1 AND 365 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT g.* INTO STRICT grid FROM dayu_platform.staged_outcome_mark_grid_approvals_v1 g
    WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,
           g.outcome_snapshot_id,g.outcome_snapshot_version,g.outcome_snapshot_sha256)
        =(p_approval.tenant_id,p_approval.experiment_id,p_approval.experiment_version,p_approval.experiment_config_sha256,
          p_approval.outcome_snapshot_id,p_approval.outcome_snapshot_version,p_approval.outcome_snapshot_sha256)
      AND g.approved_at<=p_approval.approved_at;

    -- This also revalidates original market receipt, semantic content, roster, exact quotes and raw evidence.
    SELECT array_agg(DISTINCT m.mark_at ORDER BY m.mark_at),min(m.mark_grid_sha256),count(DISTINCT m.mark_grid_sha256)
    INTO actual_points,first_grid_root,root_count
    FROM dayu_platform._derive_approved_outcome_mark_grid_v1(p_common,grid) m;
    IF root_count<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes)::jsonb INTO STRICT market
    FROM dayu_platform.quant_market_event_snapshots m JOIN dayu_platform.quant_artifacts a
    USING (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
    WHERE (m.tenant_id,m.market_event_snapshot_id,m.market_event_snapshot_version,m.market_event_snapshot_sha256)
        =(grid.tenant_id,grid.market_event_snapshot_id,grid.market_event_snapshot_version,grid.market_event_snapshot_sha256);
    calendar_identity:=market->'knowledge'->'calendar';
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.artifact_content_sha256,a.producer_receipt_sha256
    INTO STRICT calendar_artifact FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        =(p_common.tenant_id,(calendar_identity->>'artifact_id')::uuid,(calendar_identity->>'artifact_version')::bigint,
          p_common.calendar_snapshot_sha256,'investment.shadow-market-calendar',1,
          calendar_identity->>'producer_receipt_schema_name',(calendar_identity->>'producer_receipt_schema_version')::integer,
          calendar_identity->>'producer_receipt_sha256')
      AND calendar_identity @> jsonb_build_object('tenant_id',p_common.tenant_id,'schema_name','investment.shadow-market-calendar',
           'schema_version',1,'state','SEALED')
      AND a.state='SEALED' AND a.media_type='application/json' AND a.content_mode='INLINE'
      AND a.sealed_at<=grid.approved_at;
    IF (encode(sha256(calendar_artifact.inline_bytes),'hex')=calendar_artifact.artifact_content_sha256::text AND
        encode(sha256(calendar_artifact.producer_receipt_bytes),'hex')=calendar_artifact.producer_receipt_sha256::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    native_calendar:=dayu_platform.parse_pg_retained_canonical_document_v1(calendar_artifact.inline_bytes)::jsonb;
    IF native_calendar-'days' IS DISTINCT FROM jsonb_build_object(
            'schema','investment.shadow-market-calendar.v1','timezone',p_common.return_anchor_timezone)
       OR jsonb_typeof(native_calendar->'days') IS DISTINCT FROM 'array'
       OR jsonb_array_length(native_calendar->'days') NOT BETWEEN 1 AND 4096
       OR EXISTS (
            SELECT 1 FROM (
                SELECT d.value,lag(d.value->>'market_date') OVER (ORDER BY d.idx) AS prev
                FROM jsonb_array_elements(native_calendar->'days') WITH ORDINALITY d(value,idx)
            ) n WHERE (jsonb_typeof(n.value)='object' AND n.value-ARRAY['market_date','open_pg_us']='{}'::jsonb
               AND jsonb_typeof(n.value->'market_date')='string' AND jsonb_typeof(n.value->'open_pg_us')='string'
               AND n.value->>'market_date'=to_char((n.value->>'market_date')::date,'YYYY-MM-DD')
               AND (n.value->>'open_pg_us') COLLATE "C" ~ '^(0|-?[1-9][0-9]{0,18})$'
               AND (n.value->>'open_pg_us')::numeric BETWEEN -211813488000000000 AND 9223371331199999999
               AND (n.prev IS NULL OR (n.prev::date)<(n.value->>'market_date')::date)) IS NOT TRUE) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.producer_receipt_sha256 INTO STRICT schedule_artifact
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
        =(p_common.tenant_id,p_approval.schedule_artifact_id,p_approval.schedule_artifact_version,
          p_approval.schedule_artifact_content_sha256,p_approval.schedule_receipt_sha256)
      AND a.schema_name='investment.staged-outcome-close-calendar' AND a.schema_version=2
      AND a.state='SEALED' AND a.media_type='application/json' AND a.content_mode='INLINE'
      AND a.sealed_at<=p_approval.approved_at;
    IF (octet_length(schedule_artifact.inline_bytes) BETWEEN 1 AND 131072
        AND encode(sha256(schedule_artifact.inline_bytes),'hex')=p_approval.schedule_artifact_content_sha256::text
        AND encode(sha256(schedule_artifact.producer_receipt_bytes),'hex')=p_approval.schedule_receipt_sha256::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    close_calendar:=dayu_platform.parse_pg_retained_canonical_document_v1(schedule_artifact.inline_bytes)::jsonb;
    IF close_calendar-'days' IS DISTINCT FROM jsonb_build_object(
          'schema_name','investment.staged-outcome-close-calendar','schema_version',2,
          'calendar',calendar_identity,'timezone_name',p_common.return_anchor_timezone,
          'economic_cut_selection','LOGICAL_OPERATION_AT_INCLUSIVE_V1',
          'first_local_date',to_char(first_day,'YYYY-MM-DD'),'last_local_date',to_char(last_day,'YYYY-MM-DD'))
       OR jsonb_typeof(close_calendar->'days') IS DISTINCT FROM 'array'
       OR jsonb_array_length(close_calendar->'days') IS DISTINCT FROM last_day-first_day+1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    points:=ARRAY[]::timestamptz[];
    expected_native:='[]'::jsonb;
    one_day:=first_day;
    FOR weekday_item IN SELECT e.value FROM jsonb_array_elements(close_calendar->'days') e LOOP
        is_open:=weekday_item->>'state'='OPEN';
        IF (jsonb_typeof(weekday_item)='object' AND weekday_item->>'market_date'=to_char(one_day,'YYYY-MM-DD')
            AND (is_open OR weekday_item->>'state'='CLOSED')
            AND weekday_item-ARRAY['state','market_date','open_at','close_at']='{}'::jsonb
            AND (CASE WHEN is_open THEN jsonb_typeof(weekday_item->'open_at')='string'
                                        AND jsonb_typeof(weekday_item->'close_at')='string'
                      ELSE NOT (weekday_item ?| ARRAY['open_at','close_at']) END)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF is_open THEN
            opening:=(weekday_item->>'open_at')::timestamptz;
            closing:=(weekday_item->>'close_at')::timestamptz;
            IF (isfinite(opening) AND isfinite(closing) AND opening<closing
                AND (opening AT TIME ZONE p_common.return_anchor_timezone)::date=one_day
                AND (closing AT TIME ZONE p_common.return_anchor_timezone)::date=one_day
                AND weekday_item->>'open_at'=to_char(opening AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
                AND weekday_item->>'close_at'=to_char(closing AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
                AND (cardinality(points)=0 OR closing>points[cardinality(points)])) IS NOT TRUE THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            points:=array_append(points,closing);
            expected_native:=expected_native||jsonb_build_array(jsonb_build_object(
                'market_date',to_char(one_day,'YYYY-MM-DD'),
                'open_pg_us',dayu_platform.knowledge_timestamp_json_v1(opening)::jsonb));
        END IF;
        one_day:=one_day+1;
    END LOOP;
    SELECT coalesce(jsonb_agg(n.value ORDER BY n.idx),'[]'::jsonb) INTO actual_native
    FROM jsonb_array_elements(native_calendar->'days') WITH ORDINALITY n(value,idx)
    WHERE (n.value->>'market_date')::date BETWEEN first_day AND last_day;
    IF points[1] IS DISTINCT FROM p_common.return_observation_start_at
       OR points[cardinality(points)] IS DISTINCT FROM p_common.as_of_at
       OR expected_native IS DISTINCT FROM actual_native
       OR points IS DISTINCT FROM actual_points
       OR EXISTS (
            SELECT 1 FROM jsonb_array_elements(market->'quotes') q
            WHERE q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE'
              AND (q.value->>'event_at')::timestamptz=ANY(points)
              AND NOT EXISTS (
                  SELECT 1 FROM jsonb_array_elements(native_calendar->'days') WITH ORDINALITY n(value,idx)
                  WHERE n.idx-1=(q.value->'calendar_session'->>'record_ordinal')::bigint
                    AND n.value->>'market_date'=q.value->'calendar_session'->>'calendar_session_id'
              )
        ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    calendar_schedule_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_COMPLETE_CLOSE_GRID_V1',
        jsonb_build_array(to_jsonb(p_approval),calendar_identity,first_grid_root,
            p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256,
            p_common.evaluation_policy_sha256,p_common.valuation_method));
    mark_grid_sha256:=first_grid_root;
    FOR mark_at,grid_ordinal IN SELECT p.at,p.ord-1 FROM unnest(points) WITH ORDINALITY p(at,ord) LOOP
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation OR invalid_parameter_value
               OR invalid_datetime_format OR datetime_field_overflow OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._validate_outcome_calendar_grid_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE common dayu_platform.common_outcome_snapshots%ROWTYPE;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper)
       OR NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='OUTCOME_CALENDAR_APPROVAL_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
    FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256)
      AND s.snapshot_state='DRAFT' AND s.row_version=0 FOR UPDATE;
    NEW.approved_at:=clock_timestamp();
    PERFORM 1 FROM dayu_platform._derive_outcome_calendar_grid_v1(common,NEW);
    RETURN NEW;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_CALENDAR_APPROVAL_REQUIRES_DRAFT';
END;
$body$;
CREATE TRIGGER staged_outcome_calendar_validate_v1 BEFORE INSERT ON dayu_platform.staged_outcome_calendar_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_outcome_calendar_grid_approval_v1();
ALTER TABLE dayu_platform.staged_outcome_calendar_approvals_v1 ENABLE ALWAYS TRIGGER staged_outcome_calendar_validate_v1;

CREATE FUNCTION dayu_platform._verify_outcome_calendar_grid_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha char(64)
) RETURNS TABLE(mark_at timestamptz,grid_ordinal bigint,calendar_schedule_sha256 char(64),mark_grid_sha256 char(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    approved dayu_platform.staged_outcome_calendar_approvals_v1%ROWTYPE;
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_CALENDAR_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') AND s.cut_sealed_at IS NOT NULL;
    SELECT a.* INTO approved FROM dayu_platform.staged_outcome_calendar_approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_CALENDAR_APPROVAL_UNAVAILABLE';
    END IF;
    RETURN QUERY SELECT g.* FROM dayu_platform._derive_outcome_calendar_grid_v1(common,approved) g;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_CALENDAR_GRID_INVALID';
END;
$body$;
ALTER FUNCTION dayu_platform._derive_outcome_calendar_grid_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.staged_outcome_calendar_approvals_v1)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_outcome_calendar_grid_approval_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._verify_outcome_calendar_grid_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_outcome_calendar_grid_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.staged_outcome_calendar_approvals_v1),
    dayu_platform._validate_outcome_calendar_grid_approval_v1(),
    dayu_platform._verify_outcome_calendar_grid_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
