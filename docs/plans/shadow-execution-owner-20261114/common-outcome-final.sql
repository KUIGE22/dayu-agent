-- O33 final admission candidate for the original typed common-outcome relations.
-- Staged native metric families are rederived from their exact same-cut sources.
-- Verify the complete native child population before the only final CAS.
CREATE FUNCTION dayu_platform._outcome_snapshot_state_guard_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    mutable_fields text[];
    invalid constant text:='COMMON_OUTCOME_SNAPSHOT_TRANSITION_INVALID';
BEGIN
    IF TG_OP='INSERT' THEN
        IF (NEW.snapshot_state,NEW.row_version)=('DRAFT',0) THEN RETURN NEW; END IF;
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF TG_OP<>'UPDATE' OR OLD.snapshot_state='SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF (OLD.snapshot_state,OLD.row_version,NEW.snapshot_state,NEW.row_version)=('DRAFT',0,'DRAFT',0) THEN
        RETURN NEW;
    END IF;
    IF CURRENT_USER<>'dayu_platform_function_owner' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF (OLD.snapshot_state,OLD.row_version)=('CUT_SEALED',1) AND NEW IS NOT DISTINCT FROM OLD THEN
        RETURN NEW;
    END IF;
    IF (OLD.snapshot_state,OLD.row_version,NEW.snapshot_state,NEW.row_version)=('DRAFT',0,'CUT_SEALED',1)
       AND isfinite(NEW.cut_sealed_at) AND NEW.cut_sealed_at>=greatest(OLD.cutoff_at,OLD.cost_cutoff_at) THEN
        mutable_fields:=ARRAY['snapshot_state','row_version','cut_sealed_at','ledger_cut_manifest_root_sha256'];
    ELSIF (OLD.snapshot_state,OLD.row_version,NEW.snapshot_state,NEW.row_version)=('CUT_SEALED',1,'SEALED',2)
       AND isfinite(NEW.sealed_at) AND NEW.sealed_at>=greatest(OLD.cut_sealed_at,OLD.as_of_at) THEN
        mutable_fields:=ARRAY['snapshot_state','row_version','sealed_at',
            'portfolio_snapshot_manifest_root_sha256','portfolio_outcome_manifest_root_sha256',
            'unit_outcome_manifest_root_sha256','forward_snapshot_manifest_root_sha256','label_manifest_root_sha256',
            'pair_comparison_manifest_root_sha256','calibration_metric_manifest_root_sha256'];
    END IF;
    IF mutable_fields IS NULL OR (to_jsonb(NEW)-mutable_fields) IS DISTINCT FROM (to_jsonb(OLD)-mutable_fields) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEW;
END;
$body$;
ALTER FUNCTION dayu_platform._outcome_snapshot_state_guard_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._outcome_snapshot_state_guard_v1()
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE TRIGGER outcome_snapshot_state_guard_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.common_outcome_snapshots FOR EACH ROW
    EXECUTE FUNCTION dayu_platform._outcome_snapshot_state_guard_v1();
CREATE TRIGGER outcome_snapshot_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.common_outcome_snapshots FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.common_outcome_snapshots ENABLE ALWAYS TRIGGER outcome_snapshot_state_guard_v1;
ALTER TABLE dayu_platform.common_outcome_snapshots ENABLE ALWAYS TRIGGER outcome_snapshot_no_truncate_v1;

CREATE FUNCTION dayu_platform._outcome_final_stage_guard_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    -- The equal-valued parent write makes a stale RR transaction see a write
    -- conflict even when a child committed before it requested the parent lock.
    UPDATE dayu_platform.common_outcome_snapshots s SET row_version=s.row_version
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,
           s.horizon_id,s.cost_cutoff_at,s.cost_set_id,s.cost_set_version,s.cost_set_sha256,s.evaluation_version)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256,
          NEW.horizon_id,NEW.cost_cutoff_at,NEW.cost_set_id,NEW.cost_set_version,NEW.cost_set_sha256,
          NEW.evaluation_version)
      AND s.snapshot_state='CUT_SEALED' AND s.row_version=1;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_STAGING_REQUIRES_CUT_SEALED';
    END IF;
    RETURN NEW;
END;
$body$;

CREATE TABLE dayu_platform.staged_outcome_final_source_fences_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        REFERENCES dayu_platform.quant_experiments (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        MATCH FULL
);
ALTER TABLE dayu_platform.staged_outcome_final_source_fences_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_outcome_final_source_fences_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY outcome_source_fence_owner_v1 ON dayu_platform.staged_outcome_final_source_fences_v1
TO dayu_platform_function_owner USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_platform.staged_outcome_final_source_fences_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT,INSERT,UPDATE (experiment_id) ON dayu_platform.staged_outcome_final_source_fences_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._touch_outcome_final_source_fence_v1(
    p_tenant uuid,p_experiment uuid,p_version bigint,p_hash character(64)
) RETURNS void
LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    INSERT INTO dayu_platform.staged_outcome_final_source_fences_v1
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    VALUES (p_tenant,p_experiment,p_version,p_hash)
    ON CONFLICT (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    DO UPDATE SET experiment_id=EXCLUDED.experiment_id;
$body$;
ALTER FUNCTION dayu_platform._touch_outcome_final_source_fence_v1(uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._touch_outcome_final_source_fence_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._outcome_final_source_guard_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    e record;
BEGIN
    -- Sources can advance before evaluation. Serialize them against final
    -- admission, including new rows invisible to a previously acquired snapshot.
    IF TG_OP='DELETE' THEN e:=OLD; ELSE e:=NEW; END IF;
    IF TG_OP='UPDATE' AND ROW(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
        IS DISTINCT FROM ROW(OLD.tenant_id,OLD.experiment_id,OLD.experiment_version,OLD.experiment_config_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_SOURCE_EXPERIMENT_IMMUTABLE';
    END IF;
    IF e.tenant_id IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments q
    WHERE (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256)
        =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256) FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_SOURCE_EXPERIMENT_UNAVAILABLE';
    END IF;
    PERFORM dayu_platform._touch_outcome_final_source_fence_v1(
        e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256);
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$body$;

CREATE FUNCTION dayu_platform.finalize_common_outcome_snapshot_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS dayu_platform.common_outcome_snapshots
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    s dayu_platform.common_outcome_snapshots%ROWTYPE;
    sealed dayu_platform.common_outcome_snapshots%ROWTYPE;
    written dayu_platform.common_outcome_snapshots%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    member dayu_platform.unit_outcomes%ROWTYPE;
    rebuilt dayu_platform.unit_outcomes%ROWTYPE;
    member_hash character(64);
    last_source_at timestamptz;
    invalid_source_at boolean;
    q dayu_platform.quant_experiments%ROWTYPE;
    actual bigint[];
    expected bigint[];
    roots character(64)[];
    unit_count bigint;
    eligible_count bigint;
    binding_count bigint;
    coverage_stamp timestamptz;
    confidence_stamp timestamptz;
    empirical_stamp timestamptz;
    veto dayu_platform.assessment_calibration_metrics%ROWTYPE;
    forward dayu_platform.common_forward_return_snapshots%ROWTYPE;
    applicable_count bigint;
    bad_bindings boolean;
    bad_units boolean;
    bad_portfolios boolean;
    bad_pairs boolean;
    bad_forward boolean;
    bad_labels boolean;
    bad_metrics boolean;
    invalid constant text:='UNIT_OUTCOME_SOURCE_UNIVERSE_INVALID';
    arms constant text[]:=ARRAY['Q0','A1','A2'];
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='COMMON_OUTCOME_FINAL_REQUIRES_REPEATABLE_READ';
    END IF;

    -- Policy first, then frozen experiment and snapshot. Exact row identities
    -- are re-checked by the committed O33 ingress retained-prefix reader.
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiments e
      USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash)
      AND p.state='SEALED' FOR SHARE OF p;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_FINAL_POLICY_UNAVAILABLE';
    END IF;
    SELECT e.* INTO STRICT q FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    PERFORM dayu_platform._touch_outcome_final_source_fence_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash);
    PERFORM 1 FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash)
    ORDER BY u.decision_batch_id,u.decision_batch_version,u.unit_id,u.unit_version FOR SHARE;
    SELECT c.* INTO STRICT s FROM dayu_platform.common_outcome_snapshots c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
          p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    IF (ROW(s.snapshot_state,s.row_version) IN (ROW('CUT_SEALED',1),ROW('SEALED',2))
        AND q.state='FROZEN' AND isfinite(s.cut_sealed_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_FINAL_REQUIRES_CUT_SEALED';
    END IF;
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);

    -- Original full FKs and Q53's physical PK prove that a child filtered by
    -- the three-column locator names the entire immutable common boundary.
    WITH
    units AS MATERIALIZED (
        SELECT u.* FROM dayu_platform.quant_experiment_units u
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256)
    ),
    cuts AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.common_outcome_ledger_cuts c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    portfolio_snapshots AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.shadow_portfolio_snapshots c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    portfolio_outcomes AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.portfolio_outcomes c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    unit_outcomes AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.unit_outcomes c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    forwards AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.common_forward_return_snapshots c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    labels AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.assessment_correctness_labels c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    pairs AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.pair_deltas c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    metrics AS MATERIALIZED (
        SELECT c.* FROM dayu_platform.assessment_calibration_metrics c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
    ),
    applicable AS MATERIALIZED (
        SELECT e.*,a.assessment_id,a.assessment_version,a.assessment_sha256,a.decision,a.confidence_ppm
        FROM dayu_platform.agent_assessment_execution_evidence e
        JOIN dayu_platform.agent_research_invocations r USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
            invocation_id,invocation_version,intent_sha256)
        JOIN dayu_platform.agent_assessments a USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
            invocation_id,invocation_version,intent_sha256,assessment_execution_evidence_id,evidence_version,evidence_sha256)
        JOIN units u USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        WHERE u.eligibility_result='ELIGIBLE' AND r.role='PRIMARY' AND e.consumption_disposition='USABLE'
          AND e.evidence_state IN ('VALIDATED','ABSTAINED') AND a.state='SEALED'
          AND isfinite(e.created_at) AND isfinite(a.sealed_at)
          AND e.created_at<=a.sealed_at AND a.sealed_at<=s.cut_sealed_at
    ),
    bindings AS MATERIALIZED (
        SELECT b.*,u.eligibility_result
        FROM dayu_platform.unit_primary_treatment_bindings b
        JOIN units u USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
    ),
    expected_pairs AS (
        SELECT l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
            l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,
            l.arm_id AS left_arm_id,l.arm_code AS left_arm_code,l.outcome_sha256 AS left_outcome_sha256,
            r.arm_id AS right_arm_id,r.arm_code AS right_arm_code,r.outcome_sha256 AS right_outcome_sha256
        FROM unit_outcomes l JOIN unit_outcomes r USING (
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id)
        WHERE array_position(arms,l.arm_code::text)<array_position(arms,r.arm_code::text)
    ),
    paired_metrics AS (
        SELECT p.*,l.realized_metric_ppm AS left_metric,r.realized_metric_ppm AS right_metric
        FROM pairs p
        JOIN unit_outcomes l ON
            (l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
             l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,
             l.arm_id,l.arm_code,l.outcome_sha256,l.itt_state)
            =(p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,
              p.unit_id,p.unit_version,p.unit_sha256,p.candidate_id,p.security_id,
              p.left_arm_id,p.left_arm_code,p.left_outcome_sha256,p.left_itt_state)
        JOIN unit_outcomes r ON
            (r.decision_batch_id,r.decision_batch_version,r.decision_batch_sha256,
             r.unit_id,r.unit_version,r.unit_sha256,r.candidate_id,r.security_id,
             r.arm_id,r.arm_code,r.outcome_sha256,r.itt_state)
            =(p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,
              p.unit_id,p.unit_version,p.unit_sha256,p.candidate_id,p.security_id,
              p.right_arm_id,p.right_arm_code,p.right_outcome_sha256,p.right_itt_state)
    ),
    marks(ordinal,domain,child_count,population) AS (
        SELECT 1,'PORTFOLIO_SNAPSHOTS',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t)) ORDER BY array_position(arms,t.arm_code::text))
        FROM portfolio_snapshots t UNION ALL
        SELECT 2,'PORTFOLIO_OUTCOMES',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t)) ORDER BY array_position(arms,t.arm_code::text))
        FROM portfolio_outcomes t UNION ALL
        SELECT 3,'UNIT_OUTCOMES',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t))
            ORDER BY t.decision_batch_id,t.unit_id,t.unit_version,array_position(arms,t.arm_code::text))
        FROM unit_outcomes t UNION ALL
        SELECT 4,'FORWARD_SNAPSHOTS',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t))
            ORDER BY t.decision_batch_id,t.unit_id,t.unit_version,t.forward_snapshot_id,t.forward_snapshot_version)
        FROM forwards t UNION ALL
        SELECT 5,'CORRECTNESS_LABELS',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t))
            ORDER BY t.decision_batch_id,t.unit_id,t.unit_version,t.assessment_id,t.assessment_version)
        FROM labels t UNION ALL
        SELECT 6,'PAIR_COMPARISONS',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t))
            ORDER BY t.decision_batch_id,t.unit_id,t.unit_version,
                array_position(arms,t.left_arm_code::text),array_position(arms,t.right_arm_code::text))
        FROM pairs t UNION ALL
        SELECT 7,'CALIBRATION_METRICS',count(*),jsonb_agg(
            dayu_platform._outcome_projection_json_v1(to_jsonb(t))
            ORDER BY t.metric_code COLLATE "C",t.decision_bucket COLLATE "C",t.confidence_lower_ppm,
                t.confidence_upper_ppm,t.bucket_key_sha256 COLLATE "C")
        FROM metrics t
    )
    SELECT
        (SELECT array_agg(m.child_count ORDER BY m.ordinal) FROM marks m),
        (SELECT array_agg(dayu_platform._outcome_cut_hash_v1(
            'DAYU_OUTCOME_'||m.domain||'_V1',coalesce(m.population,'[]'::jsonb)) ORDER BY m.ordinal) FROM marks m),
        (SELECT count(*) FROM units),
        (SELECT count(*) FROM units WHERE eligibility_result='ELIGIBLE'),
        (SELECT count(*) FROM bindings),
        (SELECT count(*) FROM applicable),
        EXISTS (
            SELECT 1 FROM bindings b WHERE b.eligibility_result IS DISTINCT FROM 'ELIGIBLE'
            OR NOT isfinite(b.created_at) OR b.created_at>s.cut_sealed_at
            OR (b.assessment_present AND NOT EXISTS (
                SELECT 1 FROM applicable a WHERE
                    (a.tenant_id,a.assessment_execution_evidence_id,a.evidence_version,a.evidence_sha256,
                     a.assessment_id,a.assessment_version,a.assessment_sha256)
                    =(b.tenant_id,b.assessment_execution_evidence_id,b.evidence_version,b.evidence_sha256,
                      b.assessment_id,b.assessment_version,b.assessment_sha256)
            ))
        ),
        EXISTS (
            SELECT 1 FROM units u WHERE
                (u.eligibility_result IN ('ELIGIBLE','INELIGIBLE') AND u.horizon_id=s.horizon_id
                 AND (u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
                     =(s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256)) IS NOT TRUE
        ) OR EXISTS (
            SELECT 1 FROM units u CROSS JOIN cuts c
            WHERE NOT EXISTS (
                SELECT 1 FROM unit_outcomes o WHERE
                    (o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,o.unit_id,o.unit_version,
                     o.unit_sha256,o.candidate_id,o.security_id,o.arm_id,o.arm_code)
                    =(u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,
                      u.unit_sha256,u.candidate_id,u.security_id,c.arm_id,c.arm_code)
                  AND ROW(o.eligibility_result,o.ineligible_reason,o.eligibility_policy_version,o.eligibility_policy_sha256,
                          o.eligibility_input_sha256,o.eligibility_receipt_id,o.eligibility_receipt_version,
                          o.eligibility_receipt_sha256)
                    IS NOT DISTINCT FROM
                      ROW(u.eligibility_result,u.ineligible_reason,u.eligibility_policy_version,u.eligibility_policy_sha256,
                          u.eligibility_input_sha256,u.eligibility_receipt_id,u.eligibility_receipt_version,
                          u.eligibility_receipt_sha256)
                  AND ROW(coalesce(o.eligible_source_portfolio_id,o.ineligible_source_portfolio_id),
                          coalesce(o.eligible_source_portfolio_version,o.ineligible_source_portfolio_version),
                          coalesce(o.eligible_source_portfolio_sha256,o.ineligible_source_portfolio_sha256))
                    IS NOT DISTINCT FROM ROW(c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
            )
        ),
        EXISTS (
            SELECT 1 FROM cuts c WHERE NOT EXISTS (
                SELECT 1 FROM portfolio_snapshots p JOIN portfolio_outcomes o USING (
                    arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,portfolio_snapshot_sha256)
                WHERE (p.arm_id,p.arm_code,p.portfolio_id,p.portfolio_version,p.portfolio_sha256,
                       p.ledger_cut_sha256,p.economic_commit_ordinal,p.economic_manifest_root_sha256,p.economic_commit_sha256)
                    =(c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,
                      c.ledger_cut_sha256,c.economic_commit_ordinal,c.economic_manifest_root_sha256,c.economic_commit_sha256)
            )
        ),
        (SELECT count(*) FROM paired_metrics)<>(SELECT count(*) FROM pairs) OR EXISTS (
            SELECT 1 FROM expected_pairs e WHERE NOT EXISTS (
                SELECT 1 FROM pairs p WHERE
                    (p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.unit_id,p.unit_version,
                     p.unit_sha256,p.candidate_id,p.security_id,p.left_arm_id,p.left_arm_code,p.left_outcome_sha256,
                     p.right_arm_id,p.right_arm_code,p.right_outcome_sha256)
                    =(e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,
                      e.unit_sha256,e.candidate_id,e.security_id,e.left_arm_id,e.left_arm_code,e.left_outcome_sha256,
                      e.right_arm_id,e.right_arm_code,e.right_outcome_sha256)
            )
        ) OR EXISTS (
            SELECT 1 FROM paired_metrics p WHERE
                p.comparison_state IS DISTINCT FROM CASE
                    WHEN p.left_metric IS NULL AND p.right_metric IS NULL THEN 'BOTH_MISSING'
                    WHEN p.left_metric IS NULL THEN 'LEFT_MISSING'
                    WHEN p.right_metric IS NULL THEN 'RIGHT_MISSING'
                    ELSE 'COMPARABLE' END
                OR p.delta_value IS DISTINCT FROM p.right_metric::numeric-p.left_metric::numeric
        ),
        EXISTS (
            SELECT 1 FROM units u WHERE u.eligibility_result='ELIGIBLE' AND 1<>(
                SELECT count(*) FROM forwards f
                WHERE (f.decision_batch_id,f.decision_batch_version,f.decision_batch_sha256,f.unit_id,f.unit_version,
                       f.unit_sha256,f.candidate_id,f.security_id)
                    =(u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,
                      u.unit_sha256,u.candidate_id,u.security_id)
                  AND f.state='SEALED'
                  AND ROW(f.observation_start_at,f.observation_end_at,f.calendar_snapshot_sha256,
                          f.market_snapshot_sha256,f.corporate_action_snapshot_sha256,f.fx_snapshot_sha256,f.timezone_name)
                    IS NOT DISTINCT FROM ROW(s.return_observation_start_at,s.return_observation_end_at,
                          s.calendar_snapshot_sha256,s.market_snapshot_sha256,s.corporate_action_snapshot_sha256,
                          s.fx_snapshot_sha256,s.return_anchor_timezone)
            )
        ),
        EXISTS (
            SELECT 1 FROM applicable a WHERE 1<>(
                SELECT count(*) FROM labels l WHERE
                    (l.assessment_execution_evidence_id,l.evidence_version,l.evidence_sha256,l.assessment_id,
                     l.assessment_version,l.assessment_sha256,l.assessment_decision,l.confidence_ppm)
                    =(a.assessment_execution_evidence_id,a.evidence_version,a.evidence_sha256,a.assessment_id,
                      a.assessment_version,a.assessment_sha256,a.decision,a.confidence_ppm)
            )
        ) OR EXISTS (
            SELECT 1 FROM labels l JOIN forwards f USING (forward_snapshot_id,forward_snapshot_version,forward_snapshot_sha256)
            WHERE f.missing_reason IS NOT NULL AND l.assessment_decision<>'ABSTAIN'
              AND ROW(l.label,l.missing_reason) IS DISTINCT FROM ROW('MISSING',f.missing_reason)
        ) OR EXISTS (
            SELECT 1 FROM labels l
            WHERE (
                SELECT (to_jsonb(l)-ARRAY['created_at','label_sha256']) IS DISTINCT FROM
                    (to_jsonb(x)-ARRAY['created_at','label_sha256']) OR l.created_at<x.created_at
                FROM dayu_platform._outcome_label_expected_v1(s,l.unit_id,l.unit_version,l.unit_sha256) AS x
            ) OR l.label_sha256 IS DISTINCT FROM dayu_platform._outcome_label_hash_v1(l)
        ),
        (SELECT max(t.created_at) FROM (
            SELECT created_at FROM portfolio_snapshots UNION ALL SELECT created_at FROM portfolio_outcomes
            UNION ALL SELECT created_at FROM unit_outcomes UNION ALL SELECT created_at FROM forwards
            UNION ALL SELECT created_at FROM labels UNION ALL SELECT created_at FROM pairs
            UNION ALL SELECT created_at FROM metrics
        ) t),
        (SELECT bool_or(NOT isfinite(t.created_at) OR t.created_at<s.cut_sealed_at) FROM (
            SELECT created_at FROM portfolio_snapshots UNION ALL SELECT created_at FROM portfolio_outcomes
            UNION ALL SELECT created_at FROM unit_outcomes UNION ALL SELECT created_at FROM forwards
            UNION ALL SELECT created_at FROM labels UNION ALL SELECT created_at FROM pairs
            UNION ALL SELECT created_at FROM metrics
        ) t)
    INTO actual,roots,unit_count,eligible_count,binding_count,applicable_count,bad_bindings,
         bad_units,bad_portfolios,bad_pairs,bad_forward,bad_labels,last_source_at,invalid_source_at;

    expected:=ARRAY[s.expected_portfolio_snapshot_count,s.expected_portfolio_outcome_count,
        s.expected_unit_outcome_count,s.expected_forward_snapshot_count,s.expected_label_count,
        s.expected_pair_comparison_count,s.expected_calibration_metric_count];
    IF unit_count IS DISTINCT FROM s.materialized_unit_count::bigint OR bad_units OR bad_portfolios
       OR bad_pairs OR bad_forward
       OR actual[1:4] IS DISTINCT FROM ARRAY[3::bigint,3::bigint,3*unit_count,eligible_count]
       OR actual[6] IS DISTINCT FROM 3*unit_count
       OR actual[1:4] IS DISTINCT FROM expected[1:4] OR actual[6] IS DISTINCT FROM expected[6] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF bad_labels OR actual[5] IS DISTINCT FROM applicable_count OR actual[5] IS DISTINCT FROM expected[5] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_LABEL_UNIVERSE_INVALID';
    END IF;
    IF bad_bindings OR binding_count IS DISTINCT FROM eligible_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_BINDING_LINEAGE_INVALID';
    END IF;
    -- Every eligible unit has a forward parent even without an applicable Q57.
    -- The exact retained row plus Q53 lock keeps the missing writer on replay.
    FOR forward IN
        SELECT f.* FROM dayu_platform.common_forward_return_snapshots f
        WHERE (f.tenant_id,f.outcome_snapshot_id,f.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        ORDER BY f.unit_id,f.unit_version
    LOOP
        IF forward.missing_reason IS NULL THEN
            PERFORM 1 FROM dayu_platform._verify_common_forward_present_v1(s,forward);
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_FORWARD_RECEIPT_INVALID';
            END IF;
        ELSIF forward IS DISTINCT FROM dayu_platform._seal_common_forward_return_snapshot_v1(
                p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
                p_snapshot,p_snapshot_version,p_snapshot_hash,forward.unit_id,forward.unit_version,forward.unit_sha256) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_FORWARD_RECEIPT_INVALID';
        END IF;
    END LOOP;
    -- Each branch invokes only the owner for its own typed source.
    FOR member IN
        SELECT o.* FROM dayu_platform.unit_outcomes o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text)
    LOOP
        CASE member.itt_state
        WHEN 'OUTCOME_MISSING' THEN
            rebuilt:=dayu_platform._unit_missing_outcome_expected_v1(s,member.unit_id,member.unit_version,
                member.unit_sha256,member.arm_code);
            member_hash:=dayu_platform._unit_missing_outcome_hash_v1(member);
        WHEN 'INELIGIBLE_WITH_REASON' THEN
            rebuilt:=dayu_platform._unit_ineligible_outcome_expected_v1(s,member.unit_id,member.unit_version,
                member.unit_sha256,member.arm_code);
            member_hash:=dayu_platform._unit_ineligible_outcome_hash_v1(member);
        WHEN 'EXECUTION_FAILED' THEN
            IF to_regprocedure('dayu_platform._unit_deadline_failure_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character)') IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            rebuilt:=dayu_platform._unit_deadline_failure_expected_v1(s,member.unit_id,member.unit_version,member.unit_sha256);
            member_hash:=dayu_platform._unit_deadline_failure_hash_v1(member);
        WHEN 'ELIGIBLE_TRADE','ELIGIBLE_NO_TRADE','FALLBACK','CANCELLED' THEN
            rebuilt:=dayu_platform._unit_realized_outcome_expected_v1(s,member.unit_id,member.unit_version,
                member.unit_sha256,member.arm_code);
            member_hash:=dayu_platform._unit_realized_outcome_hash_v1(member);
        ELSE
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END CASE;
        IF rebuilt.unit_id IS NULL OR NOT isfinite(member.created_at) OR member.created_at<rebuilt.created_at
           OR member.outcome_sha256 IS DISTINCT FROM member_hash THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        rebuilt.created_at:=member.created_at;
        rebuilt.outcome_sha256:=member_hash;
        IF rebuilt IS DISTINCT FROM member THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.pair_deltas p
        JOIN dayu_platform.unit_outcomes l ON
            (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version,l.unit_id,l.unit_version,l.unit_sha256,l.arm_id,l.arm_code)
          =(p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version,p.unit_id,p.unit_version,p.unit_sha256,p.left_arm_id,p.left_arm_code)
        JOIN dayu_platform.unit_outcomes r ON
            (r.tenant_id,r.outcome_snapshot_id,r.outcome_snapshot_version,r.unit_id,r.unit_version,r.unit_sha256,r.arm_id,r.arm_code)
          =(p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version,p.unit_id,p.unit_version,p.unit_sha256,p.right_arm_id,p.right_arm_code)
        WHERE (p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
          AND ((to_jsonb(p)-ARRAY['created_at','comparison_sha256']) IS DISTINCT FROM (
                SELECT to_jsonb(x)-ARRAY['created_at','comparison_sha256']
                FROM dayu_platform._outcome_pair_expected_v1(s,l,r) x
              ) OR p.created_at<greatest(s.cut_sealed_at,l.created_at,r.created_at)
                OR p.comparison_sha256 IS DISTINCT FROM dayu_platform._outcome_pair_hash_v1(p))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PAIR_COMPARISON_RECEIPT_INCOMPLETE';
    END IF;
    SELECT min(m.created_at) INTO coverage_stamp FROM dayu_platform.assessment_calibration_metrics m
    WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
        =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
      AND m.metric_code IN ('COVERAGE_PPM','ABSTENTION_PPM');
    IF coverage_stamp IS NULL OR coverage_stamp<s.cut_sealed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_DENOMINATOR_INVALID';
    END IF;
    WITH proposed AS MATERIALIZED (
        SELECT m.* FROM dayu_platform._outcome_coverage_expected_v1(s,coverage_stamp) m
    ), retained AS MATERIALIZED (
        SELECT m.* FROM dayu_platform.assessment_calibration_metrics m
        WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
          AND m.metric_code IN ('COVERAGE_PPM','ABSTENTION_PPM')
    )
    SELECT EXISTS (SELECT * FROM proposed EXCEPT ALL SELECT * FROM retained)
        OR EXISTS (SELECT * FROM retained EXCEPT ALL SELECT * FROM proposed) INTO bad_metrics;
    IF bad_metrics THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_DENOMINATOR_INVALID';
    END IF;
    SELECT min(m.created_at) INTO confidence_stamp FROM dayu_platform.assessment_calibration_metrics m
    WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
        =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
      AND m.metric_code IN ('CONFIDENCE_BUCKET_HIT_PPM','CALIBRATION_ERROR_PPM');
    IF confidence_stamp IS NULL OR confidence_stamp<s.cut_sealed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_CONFIDENCE_METRIC_UNIVERSE_INVALID';
    END IF;
    WITH proposed AS MATERIALIZED (
        SELECT m.* FROM dayu_platform._outcome_confidence_expected_v1(s,confidence_stamp) m
    ), retained AS MATERIALIZED (
        SELECT m.* FROM dayu_platform.assessment_calibration_metrics m
        WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
          AND m.metric_code IN ('CONFIDENCE_BUCKET_HIT_PPM','CALIBRATION_ERROR_PPM')
    )
    SELECT EXISTS (SELECT * FROM proposed EXCEPT ALL SELECT * FROM retained)
        OR EXISTS (SELECT * FROM retained EXCEPT ALL SELECT * FROM proposed) INTO bad_metrics;
    IF bad_metrics THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_CONFIDENCE_METRIC_UNIVERSE_INVALID';
    END IF;
    SELECT min(m.created_at) INTO empirical_stamp FROM dayu_platform.assessment_calibration_metrics m
    WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
        =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version) AND m.metric_code='EMPIRICAL_OUTCOME_PPM';
    IF empirical_stamp IS NULL OR empirical_stamp<s.cut_sealed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_METRIC_UNIVERSE_INVALID';
    END IF;
    WITH proposed AS MATERIALIZED (
        SELECT m.* FROM dayu_platform._outcome_empirical_expected_v1(s,empirical_stamp) m
    ), retained AS MATERIALIZED (
        SELECT m.* FROM dayu_platform.assessment_calibration_metrics m
        WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version) AND m.metric_code='EMPIRICAL_OUTCOME_PPM'
    )
    SELECT EXISTS (SELECT * FROM proposed EXCEPT ALL SELECT * FROM retained)
        OR EXISTS (SELECT * FROM retained EXCEPT ALL SELECT * FROM proposed) INTO bad_metrics;
    IF bad_metrics THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_METRIC_UNIVERSE_INVALID';
    END IF;
    BEGIN
        SELECT m.* INTO STRICT veto FROM dayu_platform.assessment_calibration_metrics m
        WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version) AND m.metric_code='REJECT_AVOIDED_LOSS_PPM';
    EXCEPTION WHEN no_data_found THEN
        veto:=NULL;
    WHEN too_many_rows THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_METRIC_UNIVERSE_INVALID';
    END;
    IF veto.metric_code IS NULL OR veto.created_at<s.cut_sealed_at OR veto IS DISTINCT FROM
        dayu_platform._outcome_reject_avoided_loss_expected_v1(s,veto.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_METRIC_UNIVERSE_INVALID';
    END IF;
    IF actual[7] IS DISTINCT FROM expected[7]
       OR cardinality(roots) IS DISTINCT FROM 7 OR array_position(roots,NULL) IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_DERIVED_COUNTS_OR_ROOTS_INVALID';
    END IF;
    -- The retained-only verifier requires both rows before using any writer replay.
    IF to_regprocedure('dayu_platform._verify_retained_portfolio_outcome_v1(dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_OUTCOME_PORTFOLIO_VERIFIER_UNAVAILABLE';
    END IF;
    FOR cut IN
        SELECT c.* FROM dayu_platform.common_outcome_ledger_cuts c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
            =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        ORDER BY array_position(arms,c.arm_code::text)
    LOOP
        PERFORM dayu_platform._verify_retained_portfolio_outcome_v1(s,cut);
    END LOOP;
    -- The native QPOP digest checks the exact materialized cohort, not just its cardinality.
    IF to_regprocedure('dayu_platform.experiment_frozen_unit_population_root_v1(uuid,uuid,bigint)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_OUTCOME_POPULATION_VERIFIER_UNAVAILABLE';
    END IF;
    IF dayu_platform.experiment_frozen_unit_population_root_v1(p_tenant,p_experiment,p_experiment_version)
        IS DISTINCT FROM s.materialized_unit_manifest_root_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_POPULATION_AUTHORITY_INVALID';
    END IF;
    sealed:=s;
    sealed.snapshot_state:='SEALED';
    sealed.row_version:=2;
    sealed.sealed_at:=CASE WHEN s.snapshot_state='SEALED' THEN s.sealed_at ELSE clock_timestamp() END;
    sealed.portfolio_snapshot_manifest_root_sha256:=roots[1];
    sealed.portfolio_outcome_manifest_root_sha256:=roots[2];
    sealed.unit_outcome_manifest_root_sha256:=roots[3];
    sealed.forward_snapshot_manifest_root_sha256:=roots[4];
    sealed.label_manifest_root_sha256:=roots[5];
    sealed.pair_comparison_manifest_root_sha256:=roots[6];
    sealed.calibration_metric_manifest_root_sha256:=roots[7];
    IF invalid_source_at IS DISTINCT FROM false OR NOT isfinite(sealed.sealed_at)
       OR sealed.sealed_at<greatest(s.cut_sealed_at,last_source_at,s.as_of_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_DERIVED_TIME_INVALID';
    END IF;
    IF s.snapshot_state='SEALED' THEN
        IF sealed IS DISTINCT FROM s THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='COMMON_OUTCOME_DERIVED_COUNTS_OR_ROOTS_INVALID';
        END IF;
        RETURN s;
    END IF;
    UPDATE dayu_platform.common_outcome_snapshots c
    SET snapshot_state=sealed.snapshot_state,row_version=sealed.row_version,sealed_at=sealed.sealed_at,
        portfolio_snapshot_manifest_root_sha256=sealed.portfolio_snapshot_manifest_root_sha256,
        portfolio_outcome_manifest_root_sha256=sealed.portfolio_outcome_manifest_root_sha256,
        unit_outcome_manifest_root_sha256=sealed.unit_outcome_manifest_root_sha256,
        forward_snapshot_manifest_root_sha256=sealed.forward_snapshot_manifest_root_sha256,
        label_manifest_root_sha256=sealed.label_manifest_root_sha256,
        pair_comparison_manifest_root_sha256=sealed.pair_comparison_manifest_root_sha256,
        calibration_metric_manifest_root_sha256=sealed.calibration_metric_manifest_root_sha256
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
        =(s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version) AND c IS NOT DISTINCT FROM s
    RETURNING c.* INTO written;
    IF NOT FOUND OR written IS DISTINCT FROM sealed THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='COMMON_OUTCOME_FINAL_RETRY';
    END IF;
    RETURN written;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='COMMON_OUTCOME_FINAL_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_final_stage_guard_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_final_source_guard_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.finalize_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._outcome_final_stage_guard_v1(),
    dayu_platform._outcome_final_source_guard_v1(),
    dayu_platform.finalize_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.finalize_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,state),
    UPDATE (row_version) ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256), UPDATE (row_version)
    ON dayu_platform.quant_experiments TO dayu_platform_function_owner;
GRANT UPDATE (sealed_at,portfolio_snapshot_manifest_root_sha256,portfolio_outcome_manifest_root_sha256,
    unit_outcome_manifest_root_sha256,forward_snapshot_manifest_root_sha256,label_manifest_root_sha256,
    pair_comparison_manifest_root_sha256,calibration_metric_manifest_root_sha256)
    ON dayu_platform.common_outcome_snapshots TO dayu_platform_function_owner;
GRANT SELECT,UPDATE (row_version) ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
    candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
    invocation_id,invocation_version,intent_sha256,role) ON dayu_platform.agent_research_invocations
    TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.agent_assessment_execution_evidence,dayu_platform.agent_assessments,
    dayu_platform.unit_primary_treatment_bindings,dayu_platform.shadow_portfolio_snapshots,
    dayu_platform.portfolio_outcomes,dayu_platform.unit_outcomes,dayu_platform.common_forward_return_snapshots,
    dayu_platform.assessment_correctness_labels,dayu_platform.pair_deltas,
    dayu_platform.assessment_calibration_metrics TO dayu_platform_function_owner;

DO $install$
DECLARE
    relation regclass;
BEGIN
    FOREACH relation IN ARRAY ARRAY[
        'dayu_platform.shadow_portfolio_snapshots'::regclass,
        'dayu_platform.portfolio_outcomes'::regclass,
        'dayu_platform.unit_outcomes'::regclass,
        'dayu_platform.common_forward_return_snapshots'::regclass,
        'dayu_platform.assessment_correctness_labels'::regclass,
        'dayu_platform.pair_deltas'::regclass,
        'dayu_platform.assessment_calibration_metrics'::regclass
    ] LOOP
        EXECUTE format('CREATE TRIGGER outcome_final_stage_guard_v1 BEFORE INSERT ON %s
            FOR EACH ROW EXECUTE FUNCTION dayu_platform._outcome_final_stage_guard_v1()',relation);
        EXECUTE format('CREATE TRIGGER outcome_final_no_change_v1 BEFORE UPDATE OR DELETE ON %s
            FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('CREATE TRIGGER outcome_final_no_truncate_v1 BEFORE TRUNCATE ON %s
            FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_stage_guard_v1',relation);
        EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_no_change_v1',relation);
        EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_no_truncate_v1',relation);
    END LOOP;
    FOREACH relation IN ARRAY ARRAY[
        'dayu_platform.quant_experiment_units'::regclass,
        'dayu_platform.agent_assessment_execution_evidence'::regclass,
        'dayu_platform.agent_assessments'::regclass,
        'dayu_platform.unit_primary_treatment_bindings'::regclass
    ] LOOP
        EXECUTE format('CREATE TRIGGER outcome_final_source_guard_v1 BEFORE INSERT OR UPDATE OR DELETE ON %s
            FOR EACH ROW EXECUTE FUNCTION dayu_platform._outcome_final_source_guard_v1()',relation);
        EXECUTE format('CREATE TRIGGER outcome_final_source_no_truncate_v1 BEFORE TRUNCATE ON %s
            FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',relation);
        EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_source_guard_v1',relation);
        EXECUTE format('ALTER TABLE %s ENABLE ALWAYS TRIGGER outcome_final_source_no_truncate_v1',relation);
    END LOOP;
END;
$install$;
