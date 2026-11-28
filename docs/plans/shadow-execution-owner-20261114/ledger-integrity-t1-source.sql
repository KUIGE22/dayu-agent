-- O47 staged read-only witness for the original T1_RELEASE transaction.
-- A persisted Q84 receipt still requires an approved receipt identity/codec.
CREATE FUNCTION dayu_platform._ledger_t1_posting_set_sha_v1(
    p_tx dayu_platform.shadow_ledger_transactions,p_members json
) RETURNS character(64)
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_LEDGER_POSTING_SET_V2',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
          'members',p_members,'posting_count',json_array_length(p_members),
          'scope',json_build_object('arm_code',p_tx.arm_code,'arm_id',p_tx.arm_id,
            'experiment_config_sha256',p_tx.experiment_config_sha256,'experiment_id',p_tx.experiment_id,
            'experiment_version',p_tx.experiment_version,'ledger_transaction_id',p_tx.ledger_transaction_id,
            'portfolio_id',p_tx.portfolio_id,'portfolio_sha256',p_tx.portfolio_sha256,
            'portfolio_version',p_tx.portfolio_version,'tenant_id',p_tx.tenant_id,'transaction_version',p_tx.transaction_version),
          'transaction_context',json_build_object('operation_kind','SETTLEMENT','transaction_role','T1_RELEASE')),1));
$body$;

CREATE FUNCTION dayu_platform._inspect_ledger_t1_posting_integrity_v1(
    p_tenant uuid,p_tx uuid,p_version bigint,p_fingerprint character(64)
) RETURNS TABLE(
    verified_transaction dayu_platform.shadow_ledger_transactions,
    verification_kind varchar(32),expected_posting_count integer,observed_posting_count integer,
    expected_posting_root_sha256 character(64),observed_posting_root_sha256 character(64),
    stored_posting_root_sha256 character(64),observed_debit numeric,observed_credit numeric
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    posting dayu_platform.shadow_ledger_postings%ROWTYPE;
    manifest jsonb;
    scope jsonb;
    plan jsonb;
    member jsonb;
    leaf character(64);
    expected jsonb:='[]';
    observed jsonb:='[]';
    stored jsonb:='[]';
    balanced boolean:=true;
    ordinal integer;
    invalid constant text:='LEDGER_T1_INTEGRITY_AUTHORITY_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='LEDGER_T1_INTEGRITY_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT t.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint)
        =(p_tenant,p_tx,p_version,p_fingerprint) FOR SHARE;
    IF tx.transaction_kind IS DISTINCT FROM 'T1_RELEASE' OR tx.effect_effect_kind IS DISTINCT FROM 'SETTLEMENT' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='LEDGER_T1_INTEGRITY_SCOPE_UNSUPPORTED';
    END IF;
    -- Q19's validated full effect and economic FKs are preserved. Verify the
    -- independent immutable Q66 bytes and the Q74 economic receipt as well.
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(tx.tenant_id,tx.effect_effect_bundle_id,tx.effect_effect_bundle_version,tx.effect_effect_bundle_sha256)
    FOR SHARE;
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code,
           a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.authority_commit_ordinal,
           a.authority_manifest_root_sha256,a.authority_commit_sha256)
        =(tx.tenant_id,tx.experiment_id,tx.experiment_version,tx.experiment_config_sha256,tx.arm_id,tx.arm_code,
          tx.portfolio_id,tx.portfolio_version,tx.portfolio_sha256,tx.economic_commit_ordinal,
          tx.economic_manifest_root_sha256,tx.economic_commit_sha256)
      AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='SETTLEMENT';
    IF (ROW(effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256)
            =ROW(tx.economic_commit_ordinal,tx.economic_manifest_root_sha256,tx.economic_commit_sha256)
        AND effect.effect_kind='SETTLEMENT' AND effect.expected_ledger_transaction_count=1
        AND effect.expected_ledger_posting_count=2 AND effect.expected_reversal_manifest_count=0
        AND tx.economic_transaction_ordinal=0 AND tx.transaction_amount_minor>0
        AND tx.transaction_version=1 AND effect.effect_bundle_version=1
        AND tx.ledger_transaction_id=dayu_platform._economic_uuid_v1_internal(
            convert_to(effect.effect_key_sha256::text||':T1_RELEASE:0','UTF8'))
        AND effect.execution_effect_bundle_id=dayu_platform._economic_uuid_v1_internal(
            convert_to(effect.effect_key_sha256::text||':EFFECT','UTF8'))
        AND num_nonnulls(tx.reverse_of_transaction_id,tx.reverse_of_version,tx.reverse_of_fingerprint)=0
        AND tx.created_at=effect.created_at AND effect.created_at=anchor.created_at AND isfinite(anchor.created_at)
        AND anchor.economic_operation_key_sha256=effect.effect_key_sha256
        AND dayu_platform._outcome_cut_q74_valid_v1(anchor)
        AND anchor.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(anchor),'UTF8'))
        AND effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
        AND effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(effect.child_manifest_bytes)::jsonb;
    scope:=jsonb_build_object('tenant_id',tx.tenant_id,'experiment_id',tx.experiment_id,
        'experiment_version',tx.experiment_version,'experiment_config_sha256',tx.experiment_config_sha256,
        'arm_id',tx.arm_id,'arm_code',tx.arm_code,'portfolio_id',tx.portfolio_id,'portfolio_version',tx.portfolio_version,
        'portfolio_sha256',tx.portfolio_sha256,'ledger_transaction_id',tx.ledger_transaction_id,
        'transaction_version',tx.transaction_version,'security_id',tx.security_id);
    member:=manifest->'families'->'ledger_transactions'->0;
    plan:=member->'detail'->'plan';
    IF (manifest->'schema'='{"schema_name":"investment.effect-child-manifest-ledger-v2","schema_version":1}'::jsonb
        AND manifest->'operation'=((scope-ARRAY['ledger_transaction_id','transaction_version'])||jsonb_build_object(
            'decision_batch_id',effect.decision_batch_id,'decision_batch_version',effect.decision_batch_version,
            'decision_batch_sha256',effect.decision_batch_sha256,
            'unit_id',effect.unit_id,'unit_version',effect.unit_version,'unit_sha256',effect.unit_sha256,
            'candidate_id',effect.candidate_id,'execution_window_id',effect.execution_window_id,
            'effect_kind',effect.effect_kind,'effect_ordinal',effect.effect_ordinal,
            'execution_effect_bundle_id',effect.execution_effect_bundle_id,'effect_bundle_version',effect.effect_bundle_version))
        AND jsonb_array_length(manifest->'families'->'ledger_transactions')=1
        AND jsonb_array_length(manifest->'families'->'ledger_postings')=2
        AND jsonb_array_length(manifest->'families'->'reversal_manifests')=0
        AND manifest->'transaction_plan'=jsonb_build_array(plan)
        AND member->'child_ordinal'='0'::jsonb AND member->'identity'=scope
        AND member->'detail'->>'transaction_fingerprint'=tx.transaction_fingerprint::text
        AND plan->>'role'='T1_RELEASE' AND plan->>'ledger_transaction_id'=tx.ledger_transaction_id::text
        AND plan->'transaction_version'=to_jsonb(tx.transaction_version)
        AND plan->'economic_transaction_ordinal'='0'::jsonb AND plan->>'currency'=tx.currency::text
        AND plan->>'amount'=trunc(tx.transaction_amount_minor)::text AND plan->>'security_id'=tx.security_id::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR ordinal IN 0..1 LOOP
        member:=manifest->'families'->'ledger_postings'->ordinal;
        IF (member->'child_ordinal'=to_jsonb(ordinal)
            AND member->'identity'=scope||jsonb_build_object('posting_ordinal',ordinal)
            AND member->'detail'->'posting_ordinal'=to_jsonb(ordinal)
            AND member->'detail'->>'posting_sha256'~'^[0-9a-f]{64}$') IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=expected||jsonb_build_array(member->'detail');
    END LOOP;

    observed_debit:=0;
    observed_credit:=0;
    FOR posting IN
        SELECT p.* FROM dayu_platform.shadow_ledger_postings p
        WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
            =(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint)
        ORDER BY p.posting_ordinal FOR SHARE
    LOOP
        -- The original leaf codec accepts the two retained T1_RELEASE account
        -- types. Another physical account kind is itself a typed mismatch.
        IF posting.account_kind IN ('POSITION_AVAILABLE','SETTLEMENT_OBLIGATION') THEN
            leaf:=dayu_platform._economic_hash_v1_internal('DAYU_LEDGER_POSTING_SOURCE_LEAF_V2',
                dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
                    'context',json_build_object('account_kind',posting.account_kind,'operation_kind','SETTLEMENT',
                        'transaction_role','T1_RELEASE'),
                    'source',dayu_platform._ledger_posting_projection_v2(posting,'SETTLEMENT','T1_RELEASE')::json),1));
        ELSE
            leaf:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_T1_UNEXPECTED_POSTING_V1',
                convert_to(dayu_platform._economic_q020_full_json_v1_internal(posting),'UTF8'));
        END IF;
        observed:=observed||jsonb_build_array(jsonb_build_object('posting_ordinal',posting.posting_ordinal,'posting_sha256',leaf));
        stored:=stored||jsonb_build_array(jsonb_build_object(
            'posting_ordinal',posting.posting_ordinal,'posting_sha256',posting.posting_sha256));
        observed_debit:=observed_debit+posting.debit;
        observed_credit:=observed_credit+posting.credit;
        balanced:=balanced AND (ROW(posting.currency,posting.security_id) IS NOT DISTINCT FROM ROW(tx.currency,tx.security_id)
            AND CASE posting.posting_ordinal
                WHEN 0 THEN ROW(posting.account_kind,posting.debit,posting.credit)
                    =ROW('POSITION_AVAILABLE',tx.transaction_amount_minor,0::numeric)
                WHEN 1 THEN ROW(posting.account_kind,posting.debit,posting.credit)
                    =ROW('SETTLEMENT_OBLIGATION',0::numeric,tx.transaction_amount_minor)
                ELSE false END) IS TRUE;
    END LOOP;
    verified_transaction:=tx;
    expected_posting_count:=jsonb_array_length(expected);
    observed_posting_count:=jsonb_array_length(observed);
    expected_posting_root_sha256:=dayu_platform._ledger_t1_posting_set_sha_v1(tx,expected::json);
    observed_posting_root_sha256:=dayu_platform._ledger_t1_posting_set_sha_v1(tx,observed::json);
    stored_posting_root_sha256:=dayu_platform._ledger_t1_posting_set_sha_v1(tx,stored::json);
    IF (balanced AND observed_debit=tx.transaction_amount_minor AND observed_credit=tx.transaction_amount_minor
        AND observed=expected AND stored=expected) IS NOT TRUE THEN
        verification_kind:='POSTING_IMBALANCE';
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._ledger_t1_posting_set_sha_v1(dayu_platform.shadow_ledger_transactions,json)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._inspect_ledger_t1_posting_integrity_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._ledger_t1_posting_set_sha_v1(dayu_platform.shadow_ledger_transactions,json),
    dayu_platform._inspect_ledger_t1_posting_integrity_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

GRANT SELECT ON dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings,
    dayu_platform.execution_effect_bundles TO dayu_platform_function_owner;
-- PostgreSQL needs a column UPDATE grant for FOR SHARE. Restrictive RLS
-- permits the row lock and rejects any actual update, including these columns.
GRANT UPDATE (created_at) ON dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings,
    dayu_platform.execution_effect_bundles TO dayu_platform_function_owner;
CREATE POLICY o47_lock_ledger_transaction_v1 ON dayu_platform.shadow_ledger_transactions
    AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
CREATE POLICY o47_lock_ledger_posting_v1 ON dayu_platform.shadow_ledger_postings
    AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
CREATE POLICY o47_lock_effect_v1 ON dayu_platform.execution_effect_bundles
    AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
