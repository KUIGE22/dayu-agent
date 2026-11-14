-- Read retained recovery evidence at an exact Q78 cutoff. Both Q75 clocks are
-- returned because the installed O15 and adopted P09 assign them differently.
CREATE FUNCTION dayu_platform._read_brief_settlement_recovery_prefix_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits
) RETURNS TABLE(created_event dayu_platform.shadow_settlement_obligation_events,
    first_terminal_event dayu_platform.shadow_settlement_obligation_events,
    latest_event dayu_platform.shadow_settlement_obligation_events,event_count bigint)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    member record;
    prefix_count numeric:=0;
    invalid constant text:='BRIEF_SETTLEMENT_RECOVERY_PREFIX_INVALID';
BEGIN
    -- Use the installed historical validator for Q53, tenant/stable snapshot,
    -- exact Q78/Q75 membership, preimages, and each event's predecessor tuple.
    PERFORM 1 FROM dayu_platform._read_brief_settlement_cut_v1(p_common,p_cut);

    -- Admit clock ordering without identifying a legacy business-effective
    -- timestamp as the later P09 terminal execution clock.
    IF EXISTS (
        SELECT 1 FROM (
            SELECT k.created_at,lag(k.created_at) OVER (ORDER BY k.knowledge_commit_ordinal) AS previous_created_at
            FROM dayu_platform.settlement_knowledge_commits k
            WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
                =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
              AND k.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
        ) clock_prefix
        WHERE clock_prefix.created_at<clock_prefix.previous_created_at
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR member IN
        WITH bounded AS MATERIALIZED (
            SELECT e.* FROM dayu_platform.shadow_settlement_obligation_events e
            WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
                =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
              AND e.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
        -- C9 NEW-C9-21 orders the generation/request and economic edges independently.
        ), history AS (
            SELECT e.obligation_id,
                min(e.event_ordinal) FILTER (WHERE e.new_economic_state IN ('SETTLED','REVERSED','FAILED_CLOSED'))
                    AS terminal_ordinal,
                max(e.event_ordinal) AS latest_ordinal,count(*) AS member_count,
                bool_and((isfinite(e.original_available_at) AND isfinite(e.deadline_at)
                    AND e.original_available_at<e.deadline_at AND isfinite(e.created_at) AND isfinite(e.business_effective_at)
                    AND e.business_effective_at<=e.created_at
                    AND ROW(e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.arm_id,e.arm_code,
                            e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.unit_id,e.unit_version,e.unit_sha256,
                            e.candidate_id,e.security_id,e.execution_window_id,e.order_id,e.order_version,e.order_sha256,
                            e.fill_id,e.fill_ordinal,e.fill_sha256,e.lot_id,e.lot_creation_sha256,e.lot_projection_receipt_id,
                            e.lot_projection_receipt_version,e.lot_observed_row_version,e.lot_observed_projection_sha256,
                            e.lot_projection_receipt_sha256,e.calendar_snapshot_sha256,e.original_available_at,e.deadline_at)
                        IS NOT DISTINCT FROM
                        ROW(c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.arm_id,c.arm_code,
                            c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.unit_id,c.unit_version,c.unit_sha256,
                            c.candidate_id,c.security_id,c.execution_window_id,c.order_id,c.order_version,c.order_sha256,
                            c.fill_id,c.fill_ordinal,c.fill_sha256,c.lot_id,c.lot_creation_sha256,c.lot_projection_receipt_id,
                            c.lot_projection_receipt_version,c.lot_observed_row_version,c.lot_observed_projection_sha256,
                            c.lot_projection_receipt_sha256,c.calendar_snapshot_sha256,c.original_available_at,c.deadline_at)
                    AND CASE e.event_kind
                        WHEN 'CREATED' THEN e.event_ordinal=0
                        WHEN 'ENQUEUE_CONFIRMED' THEN e.continuation_generation=0
                            AND (e.prior_enqueue_state,e.new_enqueue_state)=('PENDING','CONFIRMED')
                            AND (e.prior_economic_state,e.new_economic_state)=('PENDING_T1','PENDING_T1')
                        WHEN 'REPAIR_CONFIRMED' THEN e.continuation_generation>0
                            AND (e.prior_enqueue_state,e.new_enqueue_state)=('PENDING','CONFIRMED')
                            AND (e.prior_economic_state,e.new_economic_state)=('PENDING_T1','PENDING_T1')
                        WHEN 'EARLY_REPAIR_PENDING' THEN (e.prior_enqueue_state,e.new_enqueue_state)=('CONFIRMED','PENDING')
                            AND (e.prior_economic_state,e.new_economic_state)=('PENDING_T1','PENDING_T1')
                        WHEN 'DUE' THEN e.new_enqueue_state='CONFIRMED'
                            AND (e.prior_economic_state,e.new_economic_state)=('PENDING_T1','DUE')
                        WHEN 'SETTLED' THEN e.new_enqueue_state='CONFIRMED'
                            AND (e.prior_economic_state,e.new_economic_state)=('DUE','SETTLED')
                        WHEN 'FAILED_CLOSED' THEN e.prior_economic_state IN ('PENDING_T1','DUE')
                            AND e.new_economic_state='FAILED_CLOSED'
                        WHEN 'REVERSED' THEN e.prior_economic_state IN ('PENDING_T1','DUE','SETTLED','FAILED_CLOSED')
                            AND e.new_economic_state='REVERSED'
                        ELSE false
                    END
                    AND CASE e.event_kind
                        WHEN 'CREATED' THEN true
                        WHEN 'EARLY_REPAIR_PENDING' THEN e.continuation_generation=prev.continuation_generation+1
                             AND e.continuation_request_identity_sha256<>prev.continuation_request_identity_sha256
                             AND e.generation_chain_root_sha256<>prev.generation_chain_root_sha256
                        ELSE (e.continuation_generation,e.continuation_request_identity_sha256,e.generation_chain_root_sha256)
                           =(prev.continuation_generation,prev.continuation_request_identity_sha256,prev.generation_chain_root_sha256)
                    END
                    AND (e.event_kind IN ('CREATED','ENQUEUE_CONFIRMED','REPAIR_CONFIRMED','EARLY_REPAIR_PENDING')
                        OR (e.new_enqueue_state,e.job_run_id,e.job_request_receipt_id,e.job_request_receipt_version,
                             e.job_request_receipt_sha256) IS NOT DISTINCT FROM
                           (prev.new_enqueue_state,prev.job_run_id,prev.job_request_receipt_id,prev.job_request_receipt_version,
                             prev.job_request_receipt_sha256))) IS TRUE)
                    AS valid_lineage
            FROM bounded e
            LEFT JOIN bounded c ON c.obligation_id=e.obligation_id AND c.event_ordinal=0
            LEFT JOIN bounded prev ON prev.obligation_id=e.obligation_id AND prev.event_ordinal=e.event_ordinal-1
            GROUP BY e.obligation_id
        )
        SELECT c AS creation,t AS terminal,l AS latest,h.member_count,h.valid_lineage,
            ROW(o.calendar_snapshot_sha256,o.original_available_at,o.deadline_at,o.created_at)
                IS NOT DISTINCT FROM ROW(c.calendar_snapshot_sha256,c.original_available_at,c.deadline_at,c.created_at)
                AS valid_origin
        FROM history h
        JOIN bounded c ON c.obligation_id=h.obligation_id AND c.event_ordinal=0
        JOIN bounded l ON l.obligation_id=h.obligation_id AND l.event_ordinal=h.latest_ordinal
        LEFT JOIN bounded t ON t.obligation_id=h.obligation_id AND t.event_ordinal=h.terminal_ordinal
        LEFT JOIN dayu_platform.shadow_settlement_obligations o
          ON (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,o.obligation_id)
            =(c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.obligation_id)
        ORDER BY h.obligation_id
    LOOP
        -- The retained native FK binds the full immutable Q21 lineage; only
        -- creation facts outside that FK are read above. Mutable Q21 is unused.
        IF member.valid_lineage IS NOT TRUE OR member.valid_origin IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        created_event:=member.creation;
        first_terminal_event:=member.terminal;
        latest_event:=member.latest;
        event_count:=member.member_count;
        prefix_count:=prefix_count+event_count;
        RETURN NEXT;
    END LOOP;
    IF prefix_count IS DISTINCT FROM p_cut.knowledge_commit_ordinal::numeric THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_settlement_recovery_prefix_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_settlement_recovery_prefix_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
