-- O42 native policy extraction. A staged brief identity commits to the exact
-- nested canonical body by raw SHA-256. External gate authority is separate.
CREATE FUNCTION dayu_platform._read_brief_policy_authority_v1(
    p_common dayu_platform.common_outcome_snapshots
) RETURNS TABLE(policy_bytes_sha256 character(64),brief_policy_sha256 character(64),brief_policy_body jsonb)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    document json;
    envelope json;
    body_bytes bytea;
    rule_count integer;
    distinct_codes integer;
    out_of_order boolean;
    invalid constant text:='BRIEF_EVALUATION_POLICY_CONFLICT';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED');
    IF common IS DISTINCT FROM p_common OR NOT isfinite(common.cut_sealed_at) OR NOT isfinite(common.sealed_at)
       OR common.sealed_at<common.cut_sealed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Reuse the original full34 canonical checker, nested closed-document
    -- validation and exact semantic threshold-policy digest via the O39 lane.
    policy_bytes_sha256:=dayu_platform._stage_confidence_partition_parent_v1(
        common.tenant_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,
        common.threshold_policy_version,common.threshold_policy_sha256);
    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,
           p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,p.return_window_seconds,
           p.return_anchor_kind,p.return_anchor_timezone,p.brief_policy_version,p.brief_policy_sha256,p.billing_limitation_mode)
        =(common.tenant_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,
          common.threshold_policy_version,common.threshold_policy_sha256,common.return_method_version,
          common.return_window_seconds,common.return_anchor_kind,common.return_anchor_timezone,
          common.brief_policy_version,common.brief_policy_sha256,common.billing_limitation_mode)
      AND p.state='SEALED' AND isfinite(p.sealed_at) AND p.sealed_at<=common.cut_sealed_at;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    envelope:=document->'brief_policy';
    IF (envelope->'schema')::jsonb IS DISTINCT FROM
          '{"schema_name":"investment.human-brief-policy","schema_version":1}'::jsonb
       OR common.brief_policy_version<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    body_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(envelope->>'canonical_bytes_base64');
    brief_policy_body:=dayu_platform.parse_pg_retained_canonical_document_v1(body_bytes)::jsonb;
    brief_policy_sha256:=encode(sha256(body_bytes),'hex');
    IF brief_policy_sha256 IS DISTINCT FROM common.brief_policy_sha256
       OR brief_policy_sha256::text IS DISTINCT FROM envelope->>'raw_sha256'
       OR policy_bytes_sha256 IS DISTINCT FROM encode(sha256(policy.policy_bytes),'hex')::character(64) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT count(*),count(DISTINCT rule.value->>'threshold_code' COLLATE "C"),
           coalesce(bool_or((rule.value->>'ordinal')::bigint<>rule.position-1),false)
        INTO rule_count,distinct_codes,out_of_order
    FROM jsonb_array_elements(brief_policy_body->'threshold_rules') WITH ORDINALITY rule(value,position);
    IF rule_count<>distinct_codes OR out_of_order THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
