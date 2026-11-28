-- 期初基准以真实 OPENING 账本和当时已可用的最近收盘估值。保留原时间、原生证据和精确重放。
DO $install$
DECLARE
    target constant regprocedure:=
        'dayu_platform._generate_held_lot_portfolio_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,varchar,character)'::regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
    definition text;
    invalid constant text:='HELD_PORTFOLIO_INCEPTION_INSTALL_CONFLICT';
BEGIN
    SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper)
       OR predecessor.proowner<>'dayu_platform_function_owner'::regrole OR predecessor.prosecdef
       OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex')
           <> 'a523bbadeaad27d437ab2326c541199338a2d58f03a2b958dc04bb0bd4581d4b' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=predecessor.prosrc;
    successor:=replace(successor,$before$    point_at timestamptz;
    opening_at timestamptz;$before$,$after$    point_at timestamptz;
    opening_at timestamptz;
    opening_mark_at timestamptz;
    approved_market json;$after$);
    successor:=replace(successor,$before$    IF marks IS NULL OR NOT EXISTS (
        SELECT 1 FROM jsonb_to_recordset(marks) m(mark_at timestamptz) WHERE m.mark_at=opening_at) THEN$before$,$after$    -- 期初持仓与分录仍用真实开仓头；估值只取网格中不晚于该时点的最近完整批准收盘。
    SELECT max(m.mark_at) INTO opening_mark_at
    FROM jsonb_to_recordset(marks) m(mark_at timestamptz) WHERE m.mark_at=opening_at;
    IF opening_mark_at IS NULL THEN
        -- 网格已在同一快照逐笔核验。沿批准键读回精确原字节，禁止使用期初尚未发布的修订报价。
        SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT approved_market
        FROM dayu_platform.staged_outcome_mark_grid_approvals_v1 g
        JOIN dayu_platform.quant_market_event_snapshots m USING (tenant_id,market_event_snapshot_id,
            market_event_snapshot_version,market_event_snapshot_sha256)
        JOIN dayu_platform.quant_artifacts a USING (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
        WHERE (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,
               g.outcome_snapshot_id,g.outcome_snapshot_version,g.outcome_snapshot_sha256)
            =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
              common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256)
          AND encode(sha256(a.inline_bytes),'hex')=g.market_bytes_sha256::text;
        SELECT max(available.mark_at) INTO opening_mark_at FROM (
            SELECT m.mark_at
            FROM jsonb_to_recordset(marks) m(mark_at timestamptz,quote_ordinal bigint,security_id uuid)
            LEFT JOIN json_array_elements(approved_market->'quotes') q ON
                (q.value->>'ordinal')::bigint=m.quote_ordinal AND (q.value->>'security_id')::uuid=m.security_id
                AND (q.value->>'event_at')::timestamptz=m.mark_at AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE'
            WHERE m.mark_at<opening_at
            GROUP BY m.mark_at
            HAVING bool_and(((q.value->>'published_at')::timestamptz<=opening_at) IS TRUE)
        ) available;
    END IF;
    IF opening_mark_at IS NULL THEN$after$);
    successor:=replace(successor,$before$        ) g WHERE g.mark_at>=opening_at ORDER BY g.grid_ordinal
    LOOP
        point_at:=schedule.mark_at;$before$,$after$        ) g WHERE g.mark_at=opening_mark_at OR g.mark_at>opening_at ORDER BY g.grid_ordinal
    LOOP
        point_at:=greatest(schedule.mark_at,opening_at);$after$);
    successor:=replace(successor,$before$             price_minor numeric,currency character(3)) ON m.mark_at=point_at AND m.security_id=q.security_id;$before$,$after$             price_minor numeric,currency character(3)) ON m.mark_at=schedule.mark_at AND m.security_id=q.security_id;$after$);
    successor:=replace(successor,$before$            point_prefix.ledger_root_sha256,trunc(point_cash)::text,trunc(point_market)::text,trunc(point_reserve)::text,'0'));$before$,$after$            point_prefix.ledger_root_sha256,trunc(point_cash)::text,trunc(point_market)::text,trunc(point_reserve)::text,'0')
            ||CASE WHEN schedule.mark_at<point_at THEN jsonb_build_array(
                'PRIOR_OFFICIAL_CLOSE',dayu_platform.knowledge_timestamp_json_v1(schedule.mark_at)::jsonb)
              ELSE '[]'::jsonb END);$after$);
    definition:=pg_get_functiondef(target);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'e1b6ec0447174152db81066d3111a2213764c59268c488edaf8be3e3bc637251'
       OR length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(definition,predecessor.prosrc,successor);
    SELECT * INTO STRICT installed FROM pg_proc WHERE oid=target;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$install$;
