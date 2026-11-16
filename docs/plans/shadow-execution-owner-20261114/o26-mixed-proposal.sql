-- Isolated native O26/O27 candidate. The adopted 64-row continuation size
-- never bounds the population used to derive the prospective final content.
GRANT UPDATE (fallback_count,cancelled_count,failed_closed_count) ON dayu_platform.trade_proposals
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._assert_staged_o26_prefix_v1(
    p_batch dayu_platform.quant_decision_batches,p_parent dayu_platform.trade_proposals
) RETURNS TABLE (expected_parent dayu_platform.trade_proposals,expected_lines dayu_platform.trade_proposal_lines[],
    stored_lines dayu_platform.trade_proposal_lines[])
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    built record;
    expected_state dayu_platform.trade_proposals%ROWTYPE;
    checked_line dayu_platform.trade_proposal_lines%ROWTYPE;
    stored_line dayu_platform.trade_proposal_lines%ROWTYPE;
    previous_at timestamptz:=p_parent.created_at;
    position integer:=0;
    invalid constant text:='PROPOSAL_MANIFEST_CONSTRAINT_VIOLATION';
BEGIN
    SELECT * INTO STRICT built
    FROM dayu_platform._staged_o26_proposal_expected_v1(p_batch,p_parent.arm_code,p_parent.created_at,true);
    expected_parent:=built.proposal;
    expected_state:=expected_parent;
    expected_lines:=built.lines;
    IF p_parent.state='DRAFT' THEN
        expected_state.state:='DRAFT'; expected_state.row_version:=0; expected_state.sealed_at:=NULL;
        expected_state.fallback_count:=0; expected_state.cancelled_count:=0;
        expected_state.failed_closed_count:=0; expected_state.ineligible_count:=0;
    ELSE
        expected_state.sealed_at:=p_parent.sealed_at;
    END IF;
    IF p_parent IS DISTINCT FROM expected_state OR p_parent.created_at>statement_timestamp() THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    stored_lines:=ARRAY(
        SELECT l FROM dayu_platform.trade_proposal_lines l
        WHERE (l.tenant_id,l.proposal_id,l.proposal_version)=(p_parent.tenant_id,p_parent.proposal_id,p_parent.proposal_version)
        ORDER BY l.line_ordinal);
    IF cardinality(stored_lines)>cardinality(expected_lines)
       OR (p_parent.state<>'DRAFT' AND cardinality(stored_lines)<>cardinality(expected_lines)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH stored_line IN ARRAY stored_lines LOOP
        position:=position+1;
        checked_line:=expected_lines[position];
        checked_line.created_at:=stored_line.created_at;
        IF NOT isfinite(stored_line.created_at) OR stored_line.created_at<previous_at
           OR stored_line.created_at>statement_timestamp()
           OR stored_line IS DISTINCT FROM checked_line THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        previous_at:=stored_line.created_at;
    END LOOP;
    IF p_parent.state<>'DRAFT' AND (NOT isfinite(p_parent.sealed_at) OR p_parent.sealed_at<previous_at
                                   OR p_parent.sealed_at>statement_timestamp()) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform.build_staged_o26_proposal_range_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,p_arm text,
    p_baseline uuid,p_baseline_version bigint,p_baseline_sha character,p_start integer
) RETURNS SETOF dayu_platform.trade_proposal_lines
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    source record;
    built record;
    kept dayu_platform.trade_proposals%ROWTYPE;
    requested dayu_platform.trade_proposals%ROWTYPE;
    next_line dayu_platform.trade_proposal_lines%ROWTYPE;
    written dayu_platform.trade_proposal_lines%ROWTYPE;
    append_at timestamptz;
    upper_bound integer;
    prefix integer;
    invalid constant text:='O26_PROPOSAL_RANGE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    -- C13 serializes the full scope before any Q40 lookup or insertion.
    SELECT * INTO STRICT source FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,true);
    IF (p_arm IN ('Q0','A1','A2') AND p_start BETWEEN 0 AND (source.batch).expected_unit_count) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO kept FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.arm_code)
       =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,p_arm);
    IF (SELECT count(*) FROM dayu_platform.trade_proposals p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
               p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.arm_code)
           =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,p_arm))>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF kept.proposal_id IS NULL THEN
        IF p_start<>0 OR (source.batch).execution_state<>'OPEN' OR (source.batch).ineligible_finalization_state<>'DRAFT' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT * INTO STRICT built FROM dayu_platform._staged_o26_proposal_expected_v1(
            source.batch,p_arm,statement_timestamp(),true);
        requested:=built.proposal;
        IF (requested.baseline_allocation_batch_id,requested.baseline_version,requested.baseline_sha256)
              IS DISTINCT FROM (p_baseline,p_baseline_version,p_baseline_sha) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        requested.state:='DRAFT'; requested.row_version:=0; requested.sealed_at:=NULL;
        requested.fallback_count:=0; requested.cancelled_count:=0; requested.failed_closed_count:=0; requested.ineligible_count:=0;
        INSERT INTO dayu_platform.trade_proposals SELECT (requested).* RETURNING * INTO STRICT kept;
        IF kept IS DISTINCT FROM requested THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    ELSIF (kept.baseline_allocation_batch_id,kept.baseline_version,kept.baseline_sha256)
          IS DISTINCT FROM (p_baseline,p_baseline_version,p_baseline_sha) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT built FROM dayu_platform._assert_staged_o26_prefix_v1(source.batch,kept);
    upper_bound:=least(kept.expected_line_count,p_start+64);
    prefix:=cardinality(built.stored_lines);
    IF p_start>prefix THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF prefix<upper_bound THEN
        IF kept.state<>'DRAFT' OR (source.batch).execution_state<>'OPEN' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        append_at:=statement_timestamp();
        FOR ordinal IN prefix+1..upper_bound LOOP
            next_line:=(built.expected_lines)[ordinal];
            next_line.created_at:=append_at;
            INSERT INTO dayu_platform.trade_proposal_lines SELECT (next_line).* RETURNING * INTO written;
            IF NOT FOUND OR written IS DISTINCT FROM next_line THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END LOOP;
    END IF;
    RETURN QUERY SELECT l.* FROM dayu_platform.trade_proposal_lines l
    WHERE (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256)
        =(kept.tenant_id,kept.proposal_id,kept.proposal_version,kept.proposal_sha256)
      AND l.line_ordinal>=p_start AND l.line_ordinal<upper_bound
    ORDER BY l.line_ordinal;
EXCEPTION WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O26_PROPOSAL_RETRY';
END;
$body$;

CREATE FUNCTION dayu_platform._staged_o26_finalize_expected_v1(p_batch dayu_platform.quant_decision_batches)
RETURNS dayu_platform.quant_decision_batches
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    parents dayu_platform.trade_proposals[];
    parent dayu_platform.trade_proposals%ROWTYPE;
    checked record;
    line dayu_platform.trade_proposal_lines%ROWTYPE;
    treatment_items jsonb:='[]'::jsonb;
    proposal_items jsonb:='[]'::jsonb;
    candidate dayu_platform.quant_decision_batches%ROWTYPE:=p_batch;
    invalid constant text:='O26_PROPOSAL_FINALIZATION_INVALID';
BEGIN
    parents:=ARRAY(SELECT p FROM dayu_platform.trade_proposals p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
               p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256)
           =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
             p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],p.arm_code::text));
    IF cardinality(parents)>3 OR (SELECT count(DISTINCT p.arm_code) FROM unnest(parents) p)<>cardinality(parents) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF cardinality(parents)<3 OR EXISTS (SELECT 1 FROM unnest(parents) p WHERE p.state='DRAFT') THEN
        IF p_batch.ineligible_finalization_state<>'DRAFT' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN p_batch;
    END IF;
    candidate.ineligible_finalized_at:=coalesce(p_batch.ineligible_finalized_at,statement_timestamp());
    IF (SELECT count(*) FROM dayu_platform.treatment_lines t
        WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
               t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256)
           =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
             p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256))
        <>3*p_batch.expected_unit_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH parent IN ARRAY parents LOOP
        IF parent.sealed_at>candidate.ineligible_finalized_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT * INTO STRICT checked FROM dayu_platform._assert_staged_o26_prefix_v1(p_batch,parent);
        FOR line IN SELECT l.* FROM unnest(checked.stored_lines::dayu_platform.trade_proposal_lines[]) l
            WHERE l.line_disposition='INELIGIBLE' ORDER BY l.line_ordinal
        LOOP
            treatment_items:=treatment_items||jsonb_build_array(jsonb_build_array(
                line.arm_id,line.arm_code,line.portfolio_id,line.portfolio_version,line.portfolio_sha256,
                line.unit_id,line.unit_version,line.unit_sha256,line.candidate_id,line.security_id,
                line.baseline_allocation_batch_id,line.baseline_version,line.baseline_sha256,line.baseline_line_ordinal,
                line.baseline_line_sha256,line.treatment_line_id,line.treatment_line_version,line.treatment_line_sha256));
            proposal_items:=proposal_items||jsonb_build_array(jsonb_build_array(
                line.arm_id,line.arm_code,line.portfolio_id,line.portfolio_version,line.portfolio_sha256,
                line.unit_id,line.unit_version,line.unit_sha256,line.candidate_id,line.security_id,
                line.proposal_id,line.proposal_version,line.proposal_sha256,line.line_ordinal,line.line_sha256));
        END LOOP;
    END LOOP;
    IF jsonb_array_length(treatment_items) IS DISTINCT FROM p_batch.ineligible_expected_treatment_count
       OR jsonb_array_length(proposal_items) IS DISTINCT FROM p_batch.ineligible_expected_proposal_line_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN dayu_platform._staged_o26_batch_receipt_v1(candidate,treatment_items,proposal_items);
END;
$body$;

CREATE FUNCTION dayu_platform.seal_staged_o26_proposal_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,p_proposal uuid,p_proposal_version bigint,p_proposal_sha character
) RETURNS TABLE (proposal dayu_platform.trade_proposals,finalization_state text,receipt_id uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    source record;
    checked record;
    kept dayu_platform.trade_proposals%ROWTYPE;
    expected dayu_platform.trade_proposals%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    candidate dayu_platform.quant_decision_batches%ROWTYPE;
    stored dayu_platform.quant_decision_batches%ROWTYPE;
    invalid constant text:='O26_PROPOSAL_SEAL_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT * INTO STRICT source FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,true);
    batch:=source.batch;
    SELECT p.* INTO STRICT kept FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.proposal_id,p.proposal_version,p.proposal_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
          p_proposal,p_proposal_version,p_proposal_sha);
    SELECT * INTO STRICT checked FROM dayu_platform._assert_staged_o26_prefix_v1(batch,kept);
    IF kept.state='DRAFT' THEN
        IF batch.execution_state<>'OPEN' OR cardinality(checked.stored_lines)<>kept.expected_line_count THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=checked.expected_parent;
        expected.sealed_at:=statement_timestamp();
        UPDATE dayu_platform.trade_proposals p
        SET state=expected.state,row_version=expected.row_version,sealed_at=expected.sealed_at,
            fallback_count=expected.fallback_count,cancelled_count=expected.cancelled_count,
            failed_closed_count=expected.failed_closed_count,ineligible_count=expected.ineligible_count
        WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256,p.state,p.row_version)
            =(kept.tenant_id,kept.proposal_id,kept.proposal_version,kept.proposal_sha256,'DRAFT',0)
        RETURNING p.* INTO STRICT kept;
        IF kept IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    END IF;
    candidate:=dayu_platform._staged_o26_finalize_expected_v1(batch);
    IF batch.ineligible_finalization_state='SEALED' AND candidate IS DISTINCT FROM batch THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    ELSIF candidate IS DISTINCT FROM batch THEN
        UPDATE dayu_platform.quant_decision_batches b SET
            ineligible_finalization_state=candidate.ineligible_finalization_state,
            ineligible_treatment_root_sha256=candidate.ineligible_treatment_root_sha256,
            ineligible_proposal_line_root_sha256=candidate.ineligible_proposal_line_root_sha256,
            ineligible_finalization_receipt_id=candidate.ineligible_finalization_receipt_id,
            ineligible_finalization_receipt_version=candidate.ineligible_finalization_receipt_version,
            ineligible_finalization_receipt_sha256=candidate.ineligible_finalization_receipt_sha256,
            ineligible_finalized_at=candidate.ineligible_finalized_at,
            ineligible_finalization_row_version=candidate.ineligible_finalization_row_version
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.ineligible_finalization_state,
               b.ineligible_finalization_row_version)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,'DRAFT',0)
        RETURNING b.* INTO STRICT stored;
        IF stored IS DISTINCT FROM candidate THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    END IF;
    proposal:=kept;
    finalization_state:=CASE candidate.ineligible_finalization_state WHEN 'SEALED' THEN 'SEALED' ELSE 'PENDING' END;
    receipt_id:=candidate.ineligible_finalization_receipt_id;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O26_PROPOSAL_RETRY';
END;
$body$;

-- Keep all prospective commitments immutable even while the parent is DRAFT.
CREATE FUNCTION dayu_platform._guard_staged_o26_proposal_parent_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $body$
DECLARE
    seal_columns constant text[]:=ARRAY['state','row_version','sealed_at','fallback_count','cancelled_count',
                                        'failed_closed_count','ineligible_count'];
BEGIN
    IF TG_OP='DELETE' OR OLD.state<>'DRAFT' OR NEW.state NOT IN ('SEALED','FAILED_CLOSED')
       OR to_jsonb(NEW)-seal_columns IS DISTINCT FROM to_jsonb(OLD)-seal_columns THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_REQUEST_IMMUTABLE';
    END IF;
    RETURN NEW;
END;
$body$;
ALTER FUNCTION dayu_platform._assert_staged_o26_prefix_v1(dayu_platform.quant_decision_batches,dayu_platform.trade_proposals)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o26_finalize_expected_v1(dayu_platform.quant_decision_batches)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_staged_o26_proposal_parent_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.build_staged_o26_proposal_range_v1(uuid,uuid,bigint,character,uuid,bigint,character,text,uuid,bigint,character,integer)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.seal_staged_o26_proposal_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o26_prefix_v1(dayu_platform.quant_decision_batches,dayu_platform.trade_proposals),
    dayu_platform._staged_o26_finalize_expected_v1(dayu_platform.quant_decision_batches),
    dayu_platform._guard_staged_o26_proposal_parent_v1(),
    dayu_platform.build_staged_o26_proposal_range_v1(uuid,uuid,bigint,character,uuid,bigint,character,text,uuid,bigint,character,integer),
    dayu_platform.seal_staged_o26_proposal_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.build_staged_o26_proposal_range_v1(uuid,uuid,bigint,character,uuid,bigint,character,text,uuid,bigint,character,integer),
    dayu_platform.seal_staged_o26_proposal_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
TO dayu_platform_system_executor;

CREATE TRIGGER staged_o26_proposal_parent_immutable_v1 BEFORE UPDATE OR DELETE ON dayu_platform.trade_proposals
FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_staged_o26_proposal_parent_v1();
ALTER TABLE dayu_platform.trade_proposals ENABLE ALWAYS TRIGGER staged_o26_proposal_parent_immutable_v1;
CREATE TRIGGER staged_o26_proposal_parent_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.trade_proposals
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_o26_proposal_line_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.trade_proposal_lines
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.trade_proposals ENABLE ALWAYS TRIGGER staged_o26_proposal_parent_no_truncate_v1;
ALTER TABLE dayu_platform.trade_proposal_lines ENABLE ALWAYS TRIGGER staged_o26_proposal_line_no_truncate_v1;
