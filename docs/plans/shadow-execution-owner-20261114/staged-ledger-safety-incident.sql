-- Staged O45 ledger branch. Q80/Q81 canonical bytes come from the frozen
-- original codecs. The UUIDv5 namespace and name serialization are a new
-- staged choice pending recovery/adoption of the original INCIDENT_V1 bytes.
-- Require the original physical two-sided deferred guards before authoring.
DO $verify$
BEGIN
    IF (SELECT count(*) FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
        WHERE t.tgrelid IN ('dayu_platform.human_decision_safety_incident_receipts'::regclass,
                           'dayu_platform.human_decision_safety_incident_commits'::regclass)
          AND t.tgname='ct_incident_knowledge_exact_one' AND NOT t.tgisinternal
          AND t.tgtype=29 AND t.tgconstraint<>0 AND t.tgdeferrable AND t.tginitdeferred AND t.tgenabled IN ('O','A')
          AND p.oid=to_regprocedure('dayu_platform.guard_incident_knowledge_exact_one_v1()')
          AND p.proowner='dayu_platform_function_owner'::regrole AND p.prosecdef
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
              '7f72ca7a79317af567912785f5f1c4e5a0b420b9a65f19b0055b21f0a60279b8')<>2
       OR (SELECT count(*) FROM pg_constraint c
           WHERE c.conname IN ('fk_safety_incident_event_commit','fk_safety_ledger_verifier','fk_incident_head_commit',
                               'fk_incident_commit_prior','fk_incident_commit_experiment')
             AND c.contype='f' AND c.convalidated AND c.conrelid IN
                 ('dayu_platform.human_decision_safety_incident_receipts'::regclass,
                  'dayu_platform.human_decision_safety_incident_commits'::regclass,
                  'dayu_platform.human_decision_safety_incident_heads'::regclass))<>5 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_LEDGER_INCIDENT_NATIVE_GUARD_REQUIRED';
    END IF;
END;
$verify$;
CREATE ROLE dayu_staged_ledger_incident_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
-- UUID extension is installed once by the frozen deployment in a closed schema.

GRANT USAGE ON SCHEMA dayu_platform,dayu_ineligible_identity TO dayu_staged_ledger_incident_owner;
GRANT EXECUTE ON FUNCTION dayu_ineligible_identity.uuid_generate_v5(uuid,text) TO dayu_staged_ledger_incident_owner;
GRANT EXECUTE ON FUNCTION
    dayu_platform._stage_o15_assert_system_v1(uuid),
    dayu_platform.encode_pg_retained_json_value_v1(json,integer),
    dayu_platform.knowledge_incident_genesis_root_preimage_v1(dayu_platform.human_decision_safety_incident_heads),
    dayu_platform.knowledge_incident_genesis_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads),
    dayu_platform.knowledge_incident_subject_preimage_v1(dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_content_preimage_v1(dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_manifest_preimage_v1(dayu_platform.human_decision_safety_incident_heads,
        dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts),
    dayu_platform.knowledge_incident_commit_preimage_v1(dayu_platform.human_decision_safety_incident_heads,
        dayu_platform.human_decision_safety_incident_commits,dayu_platform.human_decision_safety_incident_receipts)
TO dayu_staged_ledger_incident_owner;

GRANT SELECT,INSERT ON dayu_platform.human_decision_safety_incident_receipts,
    dayu_platform.human_decision_safety_incident_commits TO dayu_staged_ledger_incident_owner;
GRANT SELECT,UPDATE (head_incident_commit_ordinal,head_incident_manifest_root_sha256,head_incident_commit_sha256,
    row_version,updated_at) ON dayu_platform.human_decision_safety_incident_heads TO dayu_staged_ledger_incident_owner;
CREATE POLICY staged_ledger_incident_owner_v1 ON dayu_platform.human_decision_safety_incident_receipts
TO dayu_staged_ledger_incident_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY staged_ledger_incident_owner_v1 ON dayu_platform.human_decision_safety_incident_commits
TO dayu_staged_ledger_incident_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY staged_ledger_incident_owner_v1 ON dayu_platform.human_decision_safety_incident_heads
TO dayu_staged_ledger_incident_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));

CREATE FUNCTION dayu_platform._guard_staged_ledger_incident_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    scope dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    initial_root character(64);
    initial_commit character(64);
BEGIN
    IF TG_OP='INSERT' THEN
        IF TG_TABLE_NAME='human_decision_safety_incident_heads' THEN
            scope:=NEW;
            initial_root:=encode(sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(scope)),'hex');
            initial_commit:=encode(sha256(dayu_platform.knowledge_incident_genesis_commit_preimage_v1(scope)),'hex');
            IF (NEW.head_incident_commit_ordinal,NEW.row_version,NEW.head_incident_manifest_root_sha256,
                   NEW.head_incident_commit_sha256)=(0,0,initial_root,initial_commit) AND isfinite(NEW.updated_at) THEN
                RETURN NEW;
            END IF;
        ELSIF current_user='dayu_staged_ledger_incident_owner' THEN
            IF NEW.incident_commit_ordinal>0 THEN RETURN NEW; END IF;
        ELSIF TG_TABLE_NAME='human_decision_safety_incident_commits' THEN
            scope:=jsonb_populate_record(scope,to_jsonb(NEW));
            initial_root:=encode(sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(scope)),'hex');
            initial_commit:=encode(sha256(dayu_platform.knowledge_incident_genesis_commit_preimage_v1(scope)),'hex');
            IF (NEW.incident_commit_ordinal,NEW.incident_manifest_root_sha256,NEW.incident_commit_sha256)
                 =(0,initial_root,initial_commit) AND isfinite(NEW.created_at)
               AND num_nonnulls(NEW.prior_incident_commit_ordinal,NEW.prior_incident_manifest_root_sha256,
                    NEW.prior_incident_commit_sha256,NEW.incident_id,NEW.incident_version,NEW.incident_sha256)=0 THEN
                RETURN NEW;
            END IF;
        END IF;
    ELSIF TG_OP='UPDATE' AND TG_TABLE_NAME='human_decision_safety_incident_heads'
        AND current_user='dayu_staged_ledger_incident_owner' THEN
        IF (NEW.head_incident_commit_ordinal=OLD.head_incident_commit_ordinal+1
            AND NEW.row_version=OLD.row_version+1 AND isfinite(NEW.updated_at) AND NEW.updated_at>=OLD.updated_at
            AND ROW(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
                =ROW(OLD.tenant_id,OLD.experiment_id,OLD.experiment_version,OLD.experiment_config_sha256)) IS TRUE THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_LEDGER_INCIDENT_IMMUTABLE';
END;
$body$;

CREATE TRIGGER staged_ledger_incident_mutation_v1 BEFORE INSERT OR UPDATE OR DELETE
ON dayu_platform.human_decision_safety_incident_receipts FOR EACH ROW
EXECUTE FUNCTION dayu_platform._guard_staged_ledger_incident_v1();
CREATE TRIGGER staged_ledger_incident_mutation_v1 BEFORE INSERT OR UPDATE OR DELETE
ON dayu_platform.human_decision_safety_incident_commits FOR EACH ROW
EXECUTE FUNCTION dayu_platform._guard_staged_ledger_incident_v1();
CREATE TRIGGER staged_ledger_incident_mutation_v1 BEFORE INSERT OR UPDATE OR DELETE
ON dayu_platform.human_decision_safety_incident_heads FOR EACH ROW
EXECUTE FUNCTION dayu_platform._guard_staged_ledger_incident_v1();
CREATE TRIGGER staged_ledger_incident_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.human_decision_safety_incident_receipts FOR EACH STATEMENT
EXECUTE FUNCTION dayu_platform._guard_staged_ledger_incident_v1();
CREATE TRIGGER staged_ledger_incident_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.human_decision_safety_incident_commits FOR EACH STATEMENT
EXECUTE FUNCTION dayu_platform._guard_staged_ledger_incident_v1();
CREATE TRIGGER staged_ledger_incident_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.human_decision_safety_incident_heads FOR EACH STATEMENT
EXECUTE FUNCTION dayu_platform._guard_staged_ledger_incident_v1();
ALTER TABLE dayu_platform.human_decision_safety_incident_receipts ENABLE ALWAYS TRIGGER staged_ledger_incident_mutation_v1;
ALTER TABLE dayu_platform.human_decision_safety_incident_commits ENABLE ALWAYS TRIGGER staged_ledger_incident_mutation_v1;
ALTER TABLE dayu_platform.human_decision_safety_incident_heads ENABLE ALWAYS TRIGGER staged_ledger_incident_mutation_v1;
ALTER TABLE dayu_platform.human_decision_safety_incident_receipts ENABLE ALWAYS TRIGGER staged_ledger_incident_no_truncate_v1;
ALTER TABLE dayu_platform.human_decision_safety_incident_commits ENABLE ALWAYS TRIGGER staged_ledger_incident_no_truncate_v1;
ALTER TABLE dayu_platform.human_decision_safety_incident_heads ENABLE ALWAYS TRIGGER staged_ledger_incident_no_truncate_v1;

-- Exact retained predecessor chain. Recompute the two original codecs over
-- each event and commit before extending the head or claiming an ACK replay.
CREATE FUNCTION dayu_platform._validate_staged_incident_prefix_v1(h dayu_platform.human_decision_safety_incident_heads)
RETURNS dayu_platform.human_decision_safety_incident_commits
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    k dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    prior dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    affected dayu_platform.human_decision_safety_incident_receipts%ROWTYPE;
    expected_root character(64);
    expected_commit character(64);
    invalid constant text:='STAGED_LEDGER_INCIDENT_CHAIN_INVALID';
BEGIN
    FOR k IN
        SELECT c.* FROM dayu_platform.human_decision_safety_incident_commits c
        WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256)
            =(h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        ORDER BY c.incident_commit_ordinal
    LOOP
        IF k.incident_commit_ordinal IS DISTINCT FROM coalesce(prior.incident_commit_ordinal+1,0)
           OR isfinite(k.created_at) IS NOT TRUE
           OR (prior.created_at IS NOT NULL AND k.created_at<prior.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF k.incident_commit_ordinal=0 THEN
            IF num_nonnulls(k.prior_incident_commit_ordinal,k.prior_incident_manifest_root_sha256,
                k.prior_incident_commit_sha256,k.incident_id,k.incident_version,k.incident_sha256)<>0 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            expected_root:=encode(sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(h)),'hex');
            expected_commit:=encode(sha256(dayu_platform.knowledge_incident_genesis_commit_preimage_v1(h)),'hex');
        ELSE
            SELECT r.* INTO STRICT affected FROM dayu_platform.human_decision_safety_incident_receipts r
            WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.incident_id,
                   r.incident_version,r.incident_sha256,r.incident_commit_ordinal,r.incident_manifest_root_sha256,r.incident_commit_sha256)
                =(k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.incident_id,
                   k.incident_version,k.incident_sha256,k.incident_commit_ordinal,k.incident_manifest_root_sha256,k.incident_commit_sha256);
            IF ROW(k.prior_incident_commit_ordinal,k.prior_incident_manifest_root_sha256,k.prior_incident_commit_sha256)
               IS DISTINCT FROM ROW(prior.incident_commit_ordinal,prior.incident_manifest_root_sha256,prior.incident_commit_sha256)
               OR affected.created_at IS DISTINCT FROM k.created_at
               OR affected.incident_state IS DISTINCT FROM 'OPEN' OR affected.incident_version<>1
               OR affected.incident_subject_sha256::text IS DISTINCT FROM
                   encode(sha256(dayu_platform.knowledge_incident_subject_preimage_v1(affected)),'hex')
               OR affected.incident_sha256::text IS DISTINCT FROM
                   encode(sha256(dayu_platform.knowledge_incident_content_preimage_v1(affected)),'hex') THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            expected_root:=encode(sha256(dayu_platform.knowledge_incident_manifest_preimage_v1(h,prior,affected)),'hex');
            expected_commit:=encode(sha256(dayu_platform.knowledge_incident_commit_preimage_v1(h,prior,affected)),'hex');
        END IF;
        IF (k.incident_manifest_root_sha256,k.incident_commit_sha256) IS DISTINCT FROM (expected_root,expected_commit) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        prior:=k;
    END LOOP;
    IF (prior.incident_commit_ordinal,prior.incident_manifest_root_sha256,prior.incident_commit_sha256)
       IS DISTINCT FROM (h.head_incident_commit_ordinal,h.head_incident_manifest_root_sha256,h.head_incident_commit_sha256)
       OR (h.row_version=h.head_incident_commit_ordinal AND isfinite(h.updated_at) AND h.updated_at>=prior.created_at) IS NOT TRUE
       OR (SELECT count(*) FROM dayu_platform.human_decision_safety_incident_receipts r
           WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
               =(h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256))
            IS DISTINCT FROM h.head_incident_commit_ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN prior;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_ledger_incident_authority_v1(
    p_tenant uuid,p_receipt uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.ledger_integrity_incident_verifier_receipts
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT q.* FROM dayu_platform._read_published_t1_ledger_integrity_v1(p_tenant,p_receipt,p_version,p_hash) q;
$body$;
ALTER FUNCTION dayu_platform._read_staged_ledger_incident_authority_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_ledger_incident_authority_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform._read_staged_ledger_incident_authority_v1(uuid,uuid,bigint,character)
    TO dayu_staged_ledger_incident_owner;

CREATE FUNCTION dayu_platform.append_staged_ledger_safety_incident_v1(
    p_tenant uuid,p_receipt uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.human_decision_safety_incident_receipts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    authority dayu_platform.ledger_integrity_incident_verifier_receipts%ROWTYPE;
    head dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    advanced dayu_platform.human_decision_safety_incident_heads%ROWTYPE;
    prior dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    next_commit dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    candidate dayu_platform.human_decision_safety_incident_receipts%ROWTYPE;
    retained dayu_platform.human_decision_safety_incident_receipts%ROWTYPE;
    invalid constant text:='STAGED_LEDGER_INCIDENT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_LEDGER_INCIDENT_REQUIRES_REPEATABLE_READ';
    END IF;
    authority:=dayu_platform._read_staged_ledger_incident_authority_v1(p_tenant,p_receipt,p_version,p_hash);
    IF (authority.tenant_id,authority.ledger_receipt_id,authority.ledger_receipt_version,authority.ledger_receipt_sha256,
           authority.verification_kind) IS DISTINCT FROM (p_tenant,p_receipt,p_version,p_hash,'POSTING_IMBALANCE') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT h.* INTO STRICT head FROM dayu_platform.human_decision_safety_incident_heads h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(authority.tenant_id,authority.experiment_id,authority.experiment_version,authority.experiment_config_sha256)
    FOR UPDATE;
    prior:=dayu_platform._validate_staged_incident_prefix_v1(head);
    candidate:=jsonb_populate_record(candidate,to_jsonb(authority)||jsonb_build_object(
        'incident_version',1,'incident_kind','LEDGER_INTEGRITY','incident_state','OPEN','ledger_verification_kind',
        authority.verification_kind));
    candidate.incident_subject_sha256:=encode(sha256(dayu_platform.knowledge_incident_subject_preimage_v1(candidate)),'hex');
    candidate.incident_id:=dayu_ineligible_identity.uuid_generate_v5('ba6c4d3b-8100-5be9-bb32-16fe3d2641cc',convert_from(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_STAGED_INCIDENT_V1',
            candidate.tenant_id,candidate.experiment_id,candidate.experiment_version,candidate.experiment_config_sha256,
            candidate.incident_kind,candidate.incident_subject_sha256),1),'UTF8'));
    SELECT r.* INTO retained FROM dayu_platform.human_decision_safety_incident_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.incident_kind,r.incident_subject_sha256)
        =(candidate.tenant_id,candidate.experiment_id,candidate.experiment_version,candidate.experiment_config_sha256,
          candidate.incident_kind,candidate.incident_subject_sha256);
    IF FOUND THEN
        IF ROW(retained.incident_id,retained.incident_version,retained.incident_state,retained.ledger_receipt_id,
               retained.ledger_receipt_version,retained.ledger_receipt_sha256,retained.ledger_verification_kind,retained.observed_at)
            IS DISTINCT FROM ROW(candidate.incident_id,candidate.incident_version,candidate.incident_state,candidate.ledger_receipt_id,
               candidate.ledger_receipt_version,candidate.ledger_receipt_sha256,candidate.ledger_verification_kind,candidate.observed_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN retained;
    END IF;
    candidate.created_at:=clock_timestamp();
    IF (isfinite(candidate.observed_at) AND isfinite(authority.created_at) AND candidate.observed_at<=authority.created_at
        AND candidate.created_at>=greatest(head.updated_at,authority.created_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    candidate.incident_commit_ordinal:=prior.incident_commit_ordinal+1;
    candidate.incident_sha256:=encode(sha256(dayu_platform.knowledge_incident_content_preimage_v1(candidate)),'hex');
    candidate.incident_manifest_root_sha256:=encode(sha256(
        dayu_platform.knowledge_incident_manifest_preimage_v1(head,prior,candidate)),'hex');
    candidate.incident_commit_sha256:=encode(sha256(
        dayu_platform.knowledge_incident_commit_preimage_v1(head,prior,candidate)),'hex');
    next_commit:=ROW(candidate.tenant_id,candidate.experiment_id,candidate.experiment_version,
        candidate.experiment_config_sha256,candidate.incident_commit_ordinal,prior.incident_commit_ordinal,
        prior.incident_manifest_root_sha256,prior.incident_commit_sha256,candidate.incident_id,candidate.incident_version,
        candidate.incident_sha256,candidate.incident_manifest_root_sha256,candidate.incident_commit_sha256,candidate.created_at);
    INSERT INTO dayu_platform.human_decision_safety_incident_commits SELECT (next_commit).*;
    INSERT INTO dayu_platform.human_decision_safety_incident_receipts SELECT (candidate).* RETURNING * INTO STRICT retained;
    IF retained IS DISTINCT FROM candidate THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    UPDATE dayu_platform.human_decision_safety_incident_heads h SET
        head_incident_commit_ordinal=candidate.incident_commit_ordinal,
        head_incident_manifest_root_sha256=candidate.incident_manifest_root_sha256,
        head_incident_commit_sha256=candidate.incident_commit_sha256,row_version=head.row_version+1,updated_at=candidate.created_at
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
        =(head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256)
      AND h IS NOT DISTINCT FROM head RETURNING h.* INTO advanced;
    IF NOT FOUND OR dayu_platform._validate_staged_incident_prefix_v1(advanced) IS DISTINCT FROM next_commit THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_LEDGER_INCIDENT_RETRY';
    END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_LEDGER_INCIDENT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._guard_staged_ledger_incident_v1() OWNER TO dayu_staged_ledger_incident_owner;
ALTER FUNCTION dayu_platform._validate_staged_incident_prefix_v1(dayu_platform.human_decision_safety_incident_heads)
    OWNER TO dayu_staged_ledger_incident_owner;
ALTER FUNCTION dayu_platform.append_staged_ledger_safety_incident_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_staged_ledger_incident_owner;
REVOKE ALL ON FUNCTION dayu_platform._guard_staged_ledger_incident_v1(),
    dayu_platform._validate_staged_incident_prefix_v1(dayu_platform.human_decision_safety_incident_heads),
    dayu_platform.append_staged_ledger_safety_incident_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT EXECUTE ON FUNCTION dayu_platform.append_staged_ledger_safety_incident_v1(uuid,uuid,bigint,character)
TO dayu_platform_system_executor;
