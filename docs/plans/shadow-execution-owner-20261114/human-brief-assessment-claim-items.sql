-- Private O42 ASSESSMENT_CLAIM source. Q72 ordinals and sealing belong to O42.
CREATE FUNCTION dayu_platform._read_brief_assessment_claim_items_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha char(64)
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    assessment dayu_platform.agent_assessments%ROWTYPE;
    claim record;
    label_count bigint;
    applicable_count bigint:=0;
    label_root text;
    invalid constant text:='OUTCOME_BRIEF_ASSESSMENT_CLAIM_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_ASSESSMENT_CLAIM_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND s.snapshot_state='SEALED' AND s.row_version=2 AND s.cost_set_state='SEALED'
      AND isfinite(s.cut_sealed_at) AND isfinite(s.sealed_at) AND s.sealed_at>=s.cut_sealed_at;

    IF to_regprocedure('dayu_platform.experiment_frozen_unit_population_root_v1(uuid,uuid,bigint)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_OUTCOME_POPULATION_VERIFIER_UNAVAILABLE';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM dayu_platform.quant_experiments x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
               x.frozen_materialized_unit_count,x.frozen_materialized_unit_manifest_root_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
              common.materialized_unit_count,common.materialized_unit_manifest_root_sha256)
          AND x.state IN ('FROZEN','EVALUATED')
    ) OR dayu_platform.experiment_frozen_unit_population_root_v1(p_tenant,p_experiment,p_experiment_version)
        IS DISTINCT FROM common.materialized_unit_manifest_root_sha256::text
      OR (SELECT count(*) FROM dayu_platform.quant_experiment_units u
          WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
            AND u.eligibility_result IN ('ELIGIBLE','INELIGIBLE') AND u.horizon_id=common.horizon_id
            AND (u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
                =(common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256)
          ) IS DISTINCT FROM common.materialized_unit_count::bigint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT count(*),dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CORRECTNESS_LABELS_V1',
        coalesce(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(l))
            ORDER BY l.decision_batch_id,l.unit_id,l.unit_version,l.assessment_id,l.assessment_version),'[]'::jsonb))
    INTO label_count,label_root
    FROM dayu_platform.assessment_correctness_labels l
    WHERE (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version)=(p_tenant,p_snapshot,p_snapshot_version);
    IF label_count IS DISTINCT FROM common.expected_label_count::bigint
       OR label_root IS DISTINCT FROM common.label_manifest_root_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Mirror the original O33 applicable assessment join. Full physical FKs
    -- also bind the bundle and invocation when selecting children by parent PK.
    FOR assessment IN
        SELECT a.* FROM dayu_platform.agent_assessment_execution_evidence e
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
        JOIN dayu_platform.quant_experiment_units u USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
          AND u.eligibility_result='ELIGIBLE' AND r.role='PRIMARY' AND e.consumption_disposition='USABLE'
          AND e.evidence_state IN ('VALIDATED','ABSTAINED') AND a.state='SEALED' AND a.row_version=1
          AND isfinite(e.created_at) AND isfinite(a.created_at) AND isfinite(a.sealed_at)
          AND e.created_at<=a.created_at AND a.created_at<=a.sealed_at AND a.sealed_at<=common.cut_sealed_at
        ORDER BY a.decision_batch_id,a.unit_id,a.unit_version,a.assessment_id,a.assessment_version
    LOOP
        applicable_count:=applicable_count+1;
        IF 1<>(SELECT count(*) FROM dayu_platform.assessment_correctness_labels l
            WHERE (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version)=(p_tenant,p_snapshot,p_snapshot_version)
              AND (l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,l.unit_id,l.unit_version,
                   l.unit_sha256,l.candidate_id,l.security_id,l.assessment_execution_evidence_id,l.evidence_version,
                   l.evidence_sha256,l.assessment_id,l.assessment_version,l.assessment_sha256,l.assessment_decision,l.confidence_ppm)
                =(assessment.decision_batch_id,assessment.decision_batch_version,assessment.decision_batch_sha256,
                  assessment.unit_id,assessment.unit_version,assessment.unit_sha256,assessment.candidate_id,
                  assessment.security_id,assessment.assessment_execution_evidence_id,assessment.evidence_version,
                  assessment.evidence_sha256,assessment.assessment_id,assessment.assessment_version,
                  assessment.assessment_sha256,assessment.decision,assessment.confidence_ppm)
              AND l.created_at BETWEEN common.cut_sealed_at AND common.sealed_at
              AND l.label_sha256=dayu_platform._outcome_label_hash_v1(l)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        -- Verify the retained O24 coverage rules without re-encoding the model
        -- document. In particular, DECISION/RISK citations cannot cover a claim.
        IF NOT EXISTS (
            SELECT 1 FROM dayu_platform.agent_assessment_claims c
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            HAVING count(*)=assessment.expected_claim_count AND min(c.claim_ordinal)=0
               AND max(c.claim_ordinal)=count(*)-1 AND count(DISTINCT c.claim_ordinal)=count(*)
               AND bool_and(c.claim_id='C'||lpad(c.claim_ordinal::text,4,'0') AND c.claim_ordinal<=9999
                    AND c.created_at BETWEEN assessment.created_at AND assessment.sealed_at
                    AND octet_length(c.display_text) BETWEEN 1 AND 800)
               AND bool_or(c.claim_kind='THESIS')=(assessment.decision<>'ABSTAIN')
               AND (assessment.decision='SUPPORT' OR bool_or(c.claim_kind='UNCERTAINTY'))
        ) OR NOT EXISTS (
            SELECT 1 FROM dayu_platform.agent_assessment_citations t
            LEFT JOIN dayu_platform.quant_evidence_bundle_items i
              ON (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256,
                  i.item_ordinal,i.artifact_id,i.artifact_version,i.artifact_content_sha256,i.item_sha256)
                =(t.tenant_id,t.evidence_bundle_id,t.evidence_bundle_version,t.evidence_bundle_sha256,
                  t.bundle_item_ordinal,t.artifact_id,t.artifact_version,t.artifact_content_sha256,t.item_sha256)
            WHERE (t.tenant_id,t.assessment_id,t.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            HAVING count(*)=assessment.expected_citation_count AND min(t.citation_ordinal)=0
               AND max(t.citation_ordinal)=count(*)-1 AND count(i.item_ordinal)=count(*)
               AND bool_and(t.created_at BETWEEN assessment.created_at AND assessment.sealed_at
                         AND i.created_at<=assessment.sealed_at)
               AND (assessment.decision='ABSTAIN' OR bool_or(t.target_kind='DECISION'))
        ) OR NOT EXISTS (
            SELECT 1 FROM dayu_platform.agent_assessment_risk_flags f
            WHERE (f.tenant_id,f.assessment_id,f.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            HAVING count(*)=assessment.expected_risk_flag_count AND (count(*)=0 OR
              (min(f.flag_ordinal)=0 AND max(f.flag_ordinal)=count(*)-1 AND count(DISTINCT f.flag_ordinal)=count(*)
               AND bool_and(f.created_at BETWEEN assessment.created_at AND assessment.sealed_at AND EXISTS (
                SELECT 1 FROM dayu_platform.agent_assessment_citations t
                WHERE (t.tenant_id,t.assessment_id,t.assessment_version)=(f.tenant_id,f.assessment_id,f.assessment_version)
                  AND t.target_kind='RISK' AND t.target_risk_flag=f.risk_flag))))
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        FOR claim IN
            SELECT c.claim_id,c.claim_sha256,jsonb_agg(jsonb_build_array(
                t.citation_ordinal,t.citation_sha256,t.bundle_item_ordinal,t.artifact_id,t.artifact_version,
                t.artifact_content_sha256,t.item_sha256) ORDER BY t.citation_ordinal)
                FILTER (WHERE t.citation_ordinal IS NOT NULL) AS citations
            FROM dayu_platform.agent_assessment_claims c
            LEFT JOIN dayu_platform.agent_assessment_citations t
              ON (t.tenant_id,t.assessment_id,t.assessment_version)=(c.tenant_id,c.assessment_id,c.assessment_version)
             AND t.target_kind='CLAIM' AND t.target_claim_id=c.claim_id
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            GROUP BY c.claim_ordinal,c.claim_id,c.claim_sha256 ORDER BY c.claim_ordinal
        LOOP
            IF claim.citations IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            RETURN NEXT jsonb_populate_record(NULL::dayu_platform.human_decision_brief_input_items,
                (to_jsonb(common)-'created_at')||jsonb_build_object(
                    'source_kind','ASSESSMENT_CLAIM',
                    'source_sha256',dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_ASSESSMENT_CLAIM_SOURCE_V1',
                        jsonb_build_array(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
                            p_snapshot,p_snapshot_version,p_snapshot_sha,common.horizon_id,
                            dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
                            common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version,
                            common.evaluation_policy_sha256,common.label_manifest_root_sha256,
                            assessment.content_root_sha256,assessment.evidence_sha256,assessment.assessment_sha256,
                            claim.claim_id,claim.claim_sha256,claim.citations)),
                    'ac_decision_batch_id',assessment.decision_batch_id,
                    'ac_decision_batch_version',assessment.decision_batch_version,
                    'ac_decision_batch_sha256',assessment.decision_batch_sha256,
                    'ac_unit_id',assessment.unit_id,'ac_unit_version',assessment.unit_version,'ac_unit_sha256',assessment.unit_sha256,
                    'ac_candidate_id',assessment.candidate_id,'ac_security_id',assessment.security_id,
                    'ac_assessment_execution_evidence_id',assessment.assessment_execution_evidence_id,
                    'ac_evidence_version',assessment.evidence_version,'ac_evidence_sha256',assessment.evidence_sha256,
                    'ac_assessment_id',assessment.assessment_id,'ac_assessment_version',assessment.assessment_version,
                    'ac_assessment_sha256',assessment.assessment_sha256,'ac_claim_id',claim.claim_id,'ac_claim_sha256',claim.claim_sha256));
        END LOOP;
    END LOOP;
    IF applicable_count IS DISTINCT FROM label_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_assessment_claim_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_assessment_claim_items_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT (state,frozen_materialized_unit_count,frozen_materialized_unit_manifest_root_sha256)
    ON dayu_platform.quant_experiments TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,assessment_id,assessment_version,claim_ordinal,claim_id,claim_kind,
    display_text,claim_sha256,created_at) ON dayu_platform.agent_assessment_claims TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,assessment_id,assessment_version,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
    citation_ordinal,bundle_item_ordinal,artifact_id,artifact_version,artifact_content_sha256,item_sha256,
    target_kind,target_claim_id,target_risk_flag,citation_sha256,created_at)
    ON dayu_platform.agent_assessment_citations TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,assessment_id,assessment_version,flag_ordinal,risk_flag,created_at)
    ON dayu_platform.agent_assessment_risk_flags TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
    item_ordinal,artifact_id,artifact_version,artifact_content_sha256,item_sha256,created_at)
    ON dayu_platform.quant_evidence_bundle_items TO dayu_platform_function_owner;
