-- Isolated O47 candidate. The frozen contract specifies Q84's native row and O47
-- ownership, with no literal receipt codec found. The two DAYU_STAGED domains
-- below and the SHA-256 UUIDv8 choice are new. Only T1_RELEASE POSTING_IMBALANCE
-- is publishable. The witness must be observed in this transaction.
CREATE ROLE dayu_staged_q84_publisher NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_staged_q84_publisher;

-- The canonical preimage is the original retained compact UTF-8 JSON encoding
-- of this ordered array. Scope includes the complete Q19 authority.
CREATE FUNCTION dayu_platform._staged_t1_ledger_integrity_key_v1(
    r dayu_platform.ledger_integrity_incident_verifier_receipts
) RETURNS json
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT json_build_array(r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
        r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
        r.ledger_transaction_id,r.transaction_version,r.transaction_fingerprint,
        r.ledger_receipt_version,r.verification_algorithm_version,r.verification_kind);
$body$;

CREATE FUNCTION dayu_platform._staged_t1_ledger_integrity_id_v1(
    r dayu_platform.ledger_integrity_incident_verifier_receipts
) RETURNS uuid
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform._economic_uuid_v1_internal(
        convert_to('DAYU_STAGED_T1_LEDGER_INTEGRITY_ID_V1','UTF8')||decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(dayu_platform._staged_t1_ledger_integrity_key_v1(r),1));
$body$;

CREATE FUNCTION dayu_platform._staged_t1_ledger_integrity_hash_v1(
    r dayu_platform.ledger_integrity_incident_verifier_receipts
) RETURNS character(64)
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_STAGED_T1_LEDGER_INTEGRITY_RECEIPT_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            dayu_platform._staged_t1_ledger_integrity_key_v1(r),r.ledger_receipt_id,
            r.expected_posting_count,r.observed_posting_count,r.expected_posting_root_sha256,r.observed_posting_root_sha256,
            dayu_platform.knowledge_timestamp_json_v1(r.observed_at)::json,
            dayu_platform.knowledge_timestamp_json_v1(r.created_at)::json),1));
$body$;

CREATE FUNCTION dayu_platform._valid_staged_t1_ledger_integrity_v1(
    r dayu_platform.ledger_integrity_incident_verifier_receipts
) RETURNS boolean
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT (r.ledger_receipt_version=1 AND r.verification_algorithm_version=1
        AND r.verification_kind='POSTING_IMBALANCE' AND r.expected_posting_count=2
        AND (r.expected_posting_count<>r.observed_posting_count
             OR r.expected_posting_root_sha256<>r.observed_posting_root_sha256)
        AND isfinite(r.observed_at) AND r.created_at=r.observed_at
        AND r.ledger_receipt_id=dayu_platform._staged_t1_ledger_integrity_id_v1(r)
        AND r.ledger_receipt_sha256=dayu_platform._staged_t1_ledger_integrity_hash_v1(r)) IS TRUE;
$body$;

-- No login or inherited role can call this bridge. It runs the committed
-- original-owner witness without granting Q19/Q20/Q66 access to the writer.
CREATE FUNCTION dayu_platform._inspect_staged_t1_integrity_publication_v1(
    p_tenant uuid,p_tx uuid,p_version bigint,p_fingerprint character(64)
) RETURNS TABLE(
    verified_transaction dayu_platform.shadow_ledger_transactions,
    verification_kind varchar(32),expected_posting_count integer,observed_posting_count integer,
    expected_posting_root_sha256 character(64),observed_posting_root_sha256 character(64),
    stored_posting_root_sha256 character(64),observed_debit numeric,observed_credit numeric
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT * FROM dayu_platform._inspect_ledger_t1_posting_integrity_v1(p_tenant,p_tx,p_version,p_fingerprint);
$body$;

CREATE FUNCTION dayu_platform._read_published_t1_ledger_integrity_v1(
    p_tenant uuid,p_receipt uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.ledger_integrity_incident_verifier_receipts
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    retained dayu_platform.ledger_integrity_incident_verifier_receipts%ROWTYPE;
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT q.* INTO STRICT retained FROM dayu_platform.ledger_integrity_incident_verifier_receipts q
    WHERE (q.tenant_id,q.ledger_receipt_id,q.ledger_receipt_version,q.ledger_receipt_sha256)
        =(p_tenant,p_receipt,p_version,p_hash);
    IF NOT dayu_platform._valid_staged_t1_ledger_integrity_v1(retained) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_T1_LEDGER_INTEGRITY_RECEIPT_INVALID';
    END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_T1_LEDGER_INTEGRITY_RECEIPT_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform._guard_staged_t1_integrity_receipt_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF TG_OP='INSERT' AND current_user='dayu_staged_q84_publisher'
       AND dayu_platform._valid_staged_t1_ledger_integrity_v1(NEW) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_T1_LEDGER_INTEGRITY_RECEIPT_IMMUTABLE';
END;
$body$;

CREATE FUNCTION dayu_platform.publish_staged_t1_ledger_integrity_v1(
    p_tenant uuid,p_tx uuid,p_version bigint,p_fingerprint character(64)
) RETURNS SETOF dayu_platform.ledger_integrity_incident_verifier_receipts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness record;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    expected dayu_platform.ledger_integrity_incident_verifier_receipts%ROWTYPE;
    retained dayu_platform.ledger_integrity_incident_verifier_receipts%ROWTYPE;
    invalid constant text:='STAGED_T1_LEDGER_INTEGRITY_RECEIPT_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_T1_LEDGER_INTEGRITY_REQUIRES_REPEATABLE_READ';
    END IF;
    -- Lookup uses the native Q19 locator first; the retained receipt validates
    -- all full scope fields and its deterministic ID. Never replay current Q20.
    SELECT q.* INTO retained FROM dayu_platform.ledger_integrity_incident_verifier_receipts q
    WHERE (q.tenant_id,q.ledger_transaction_id,q.transaction_version,q.transaction_fingerprint)
        =(p_tenant,p_tx,p_version,p_fingerprint);
    IF FOUND THEN
        RETURN NEXT dayu_platform._read_published_t1_ledger_integrity_v1(
            p_tenant,retained.ledger_receipt_id,retained.ledger_receipt_version,retained.ledger_receipt_sha256);
        RETURN;
    END IF;

    SELECT w.* INTO STRICT witness
    FROM dayu_platform._inspect_staged_t1_integrity_publication_v1(p_tenant,p_tx,p_version,p_fingerprint) w;
    IF witness.verification_kind IS NULL THEN RETURN; END IF;
    IF witness.verification_kind IS DISTINCT FROM 'POSTING_IMBALANCE' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    tx:=witness.verified_transaction;
    expected:=jsonb_populate_record(expected,to_jsonb(tx));
    expected.ledger_receipt_version:=1;
    expected.verification_algorithm_version:=1;
    expected.verification_kind:=witness.verification_kind;
    expected.expected_posting_count:=witness.expected_posting_count;
    expected.observed_posting_count:=witness.observed_posting_count;
    expected.expected_posting_root_sha256:=witness.expected_posting_root_sha256;
    -- A changed stored leaf can be genuine even if its underlying semantics
    -- still recompute to the expected root. Retain the disagreeing projection.
    expected.observed_posting_root_sha256:=CASE
        WHEN witness.expected_posting_root_sha256 IS DISTINCT FROM witness.observed_posting_root_sha256
        THEN witness.observed_posting_root_sha256 ELSE witness.stored_posting_root_sha256 END;
    expected.observed_at:=clock_timestamp();
    expected.created_at:=expected.observed_at;
    expected.ledger_receipt_id:=dayu_platform._staged_t1_ledger_integrity_id_v1(expected);
    expected.ledger_receipt_sha256:=dayu_platform._staged_t1_ledger_integrity_hash_v1(expected);
    IF NOT dayu_platform._valid_staged_t1_ledger_integrity_v1(expected) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_platform.ledger_integrity_incident_verifier_receipts AS q
    SELECT (expected).* RETURNING q.* INTO STRICT retained;
    IF retained IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN NEXT retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN unique_violation OR serialization_failure THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_T1_LEDGER_INTEGRITY_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._staged_t1_ledger_integrity_key_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_t1_ledger_integrity_id_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_t1_ledger_integrity_hash_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._valid_staged_t1_ledger_integrity_v1(dayu_platform.ledger_integrity_incident_verifier_receipts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._inspect_staged_t1_integrity_publication_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_published_t1_ledger_integrity_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_staged_t1_integrity_receipt_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.publish_staged_t1_ledger_integrity_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_staged_q84_publisher;

REVOKE ALL ON FUNCTION
    dayu_platform._staged_t1_ledger_integrity_key_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._staged_t1_ledger_integrity_id_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._staged_t1_ledger_integrity_hash_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._valid_staged_t1_ledger_integrity_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._inspect_staged_t1_integrity_publication_v1(uuid,uuid,bigint,character),
    dayu_platform._read_published_t1_ledger_integrity_v1(uuid,uuid,bigint,character),
    dayu_platform._guard_staged_t1_integrity_receipt_v1(),
    dayu_platform.publish_staged_t1_ledger_integrity_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

GRANT EXECUTE ON FUNCTION dayu_platform.publish_staged_t1_ledger_integrity_v1(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform._stage_o15_assert_system_v1(uuid),
    dayu_platform._staged_t1_ledger_integrity_key_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._staged_t1_ledger_integrity_id_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._staged_t1_ledger_integrity_hash_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._valid_staged_t1_ledger_integrity_v1(dayu_platform.ledger_integrity_incident_verifier_receipts),
    dayu_platform._inspect_staged_t1_integrity_publication_v1(uuid,uuid,bigint,character),
    dayu_platform._read_published_t1_ledger_integrity_v1(uuid,uuid,bigint,character),
    dayu_platform._economic_uuid_v1_internal(bytea),dayu_platform._economic_hash_v1_internal(text,bytea),
    dayu_platform.encode_pg_retained_json_value_v1(json,integer),dayu_platform.knowledge_timestamp_json_v1(timestamptz)
TO dayu_staged_q84_publisher;

REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON dayu_platform.ledger_integrity_incident_verifier_receipts
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_function_owner,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.ledger_integrity_incident_verifier_receipts TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.ledger_integrity_incident_verifier_receipts TO dayu_staged_q84_publisher;
CREATE POLICY staged_t1_q84_publish_v1 ON dayu_platform.ledger_integrity_incident_verifier_receipts
    TO dayu_staged_q84_publisher
    USING (tenant_id::text=current_setting('app.tenant_id',true))
    WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));

-- Scope marker is explicitly staged and currently owns all Q84 inserts in
-- this isolated install. Existing read or audit permissions are preserved.
CREATE UNIQUE INDEX uq_staged_t1_q84_receipt_locator_v1 ON dayu_platform.ledger_integrity_incident_verifier_receipts
    (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint);
CREATE TRIGGER staged_t1_q84_receipt_immutable_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.ledger_integrity_incident_verifier_receipts
    FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_staged_t1_integrity_receipt_v1();
CREATE TRIGGER staged_t1_q84_receipt_no_truncate_v1 BEFORE TRUNCATE
    ON dayu_platform.ledger_integrity_incident_verifier_receipts
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_platform._guard_staged_t1_integrity_receipt_v1();
ALTER TABLE dayu_platform.ledger_integrity_incident_verifier_receipts ENABLE ALWAYS TRIGGER staged_t1_q84_receipt_immutable_v1;
ALTER TABLE dayu_platform.ledger_integrity_incident_verifier_receipts ENABLE ALWAYS TRIGGER staged_t1_q84_receipt_no_truncate_v1;
