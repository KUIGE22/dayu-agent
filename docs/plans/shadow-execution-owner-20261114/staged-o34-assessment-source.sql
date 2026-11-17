-- 从同一快照读取原 C1 和封存证据。运行角色仅提供 PRIMARY 调用定位键。
CREATE FUNCTION dayu_platform.read_staged_research_assessment_source_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha text
) RETURNS TABLE (
    result_id uuid,result_version bigint,result_sha256 text,
    envelope_bytes bytea,envelope_sha256 text,result_bytes bytea,
    experiment_id uuid,unit_id uuid,candidate_id uuid,security_id uuid,horizon_id text,
    evidence_bundle_id uuid,evidence_bundle_version bigint,evidence_bundle_sha256 text,
    expected_item_count integer,bundle_items_json text
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role')<>'origin'
       OR (p_invocation IS NOT NULL AND p_invocation_version>0 AND p_intent_sha COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_ASSESSMENT_SOURCE_READ_INVALID';
    END IF;
    RETURN QUERY
    SELECT r.result_id,r.result_version,r.result_sha256::text,
           o.envelope_bytes,o.envelope_sha256::text,r.result_bytes,
           u.experiment_id,u.unit_id,u.candidate_id,u.security_id,u.horizon_id::text,
           b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256::text,b.expected_item_count,
           items.members::text
    FROM dayu_platform.agent_research_invocations i
    JOIN dayu_platform.agent_research_invocation_results r
      USING (tenant_id,invocation_id,invocation_version,intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits o
      ON (o.tenant_id,o.job_run_id,o.correlation_id,o.reserved_host_run_id,o.sink_key_sha256,
          o.original_invocation_attempt_id,o.original_invocation_attempt_fence,o.original_invocation_attempt_token_sha256,
          o.envelope_sha256,o.result_document_sha256,o.completing_attempt_id,o.host_outcome)
       =(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.sink_key_sha256,
         i.original_invocation_attempt_id,i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,
         r.generic_envelope_sha256,r.generic_result_document_sha256,r.completing_attempt_id,r.host_outcome)
    JOIN dayu_platform.quant_experiment_units u
      ON (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.decision_batch_id,
          u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,
          u.evidence_bundle_id,u.evidence_bundle_version,u.evidence_bundle_sha256)
       =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,i.decision_batch_id,
         i.decision_batch_version,i.decision_batch_sha256,i.unit_id,i.unit_version,i.unit_sha256,i.candidate_id,i.security_id,
         i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256)
    JOIN dayu_platform.quant_evidence_bundles b
      ON (b.tenant_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
       =(u.tenant_id,u.evidence_bundle_id,u.evidence_bundle_version,u.evidence_bundle_sha256)
    CROSS JOIN LATERAL (
        SELECT coalesce(json_agg(json_build_array(
            it.item_ordinal,it.artifact_id,it.artifact_version,it.artifact_content_sha256::text)
            ORDER BY it.item_ordinal),'[]'::json) AS members,count(*) AS member_count
        FROM dayu_platform.quant_evidence_bundle_items it
        JOIN dayu_platform.quant_artifacts a
          USING (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
        WHERE (it.tenant_id,it.evidence_bundle_id,it.evidence_bundle_version,it.evidence_bundle_sha256)
            =(b.tenant_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
          AND a.state='SEALED'
    ) items
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64),'PRIMARY')
      AND (r.host_outcome,r.consumption_disposition,r.sink_key_sha256,r.original_invocation_attempt_id)
        =('RESULT_COMMITTED','USABLE',o.sink_key_sha256,o.original_invocation_attempt_id)
      AND r.result_bytes=o.result_document_bytes AND r.committed_at=o.committed_at
      AND isfinite(r.committed_at) AND r.committed_at>=i.created_at
      AND u.eligibility_result='ELIGIBLE' AND b.state='SEALED'
      AND items.member_count=b.expected_item_count;
END;
$body$;
ALTER FUNCTION dayu_platform.read_staged_research_assessment_source_v1(uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.read_staged_research_assessment_source_v1(uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.read_staged_research_assessment_source_v1(uuid,uuid,bigint,text)
TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.agent_research_invocations,dayu_platform.agent_research_invocation_results,
    dayu_platform.agent_run_outcome_commits,dayu_platform.quant_experiment_units,dayu_platform.quant_evidence_bundles,
    dayu_platform.quant_evidence_bundle_items
TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,state)
ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;
