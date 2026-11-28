-- 候选 O30。独立复核者只批准合成的单行提供商导出。SYSTEM 以摘要定位批准并写入原 Q49/Q50。
-- 导出、批次与行摘要分别使用新域。更正行使用不同的稳定提供商行号，支付/消费仍由后续已认证入口决定。
DO $role$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='dayu_staged_bill_export_reviewer') THEN
        CREATE ROLE dayu_staged_bill_export_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOREPLICATION NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname='dayu_staged_bill_export_reviewer'
          AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid)
    ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O30_REVIEW_ROLE_INVALID'; END IF;
END;
$role$;

CREATE TABLE dayu_platform.staged_o30_reviewed_bill_exports_v1 (
    tenant_id uuid NOT NULL,
    provider_billing_account_id uuid NOT NULL,
    provider_account_version bigint NOT NULL CHECK (provider_account_version>0),
    provider_account_digest character(64) NOT NULL CHECK (provider_account_digest ~ '^[0-9a-f]{64}$'),
    route_digest character(64) NOT NULL CHECK (route_digest ~ '^[0-9a-f]{64}$'),
    policy_sha256 character(64) NOT NULL CHECK (policy_sha256 =
        '1be4d86fc171d3fc12d99b1a99ea88eb294cb14fc93d4280c0ef8feb3579ca60'),
    export_ref text COLLATE "C" NOT NULL,
    provider_bill_line_id varchar(160) COLLATE "C" NOT NULL,
    authenticated_export_receipt_sha256 character(64) NOT NULL CHECK (authenticated_export_receipt_sha256 ~ '^[0-9a-f]{64}$'),
    export_bytes bytea NOT NULL CHECK (octet_length(export_bytes) BETWEEN 1 AND 16384),
    reviewed_by oid NOT NULL,
    approved_at timestamptz NOT NULL CHECK (isfinite(approved_at)),
    approval_sha256 character(64) NOT NULL CHECK (approval_sha256 ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,provider_billing_account_id,provider_account_version,authenticated_export_receipt_sha256),
    UNIQUE (tenant_id,provider_billing_account_id,export_ref),
    UNIQUE (tenant_id,provider_billing_account_id,provider_bill_line_id),
    FOREIGN KEY (tenant_id,provider_billing_account_id,provider_account_version,provider_account_digest,route_digest)
        REFERENCES dayu_platform.provider_billing_accounts
            (tenant_id,provider_billing_account_id,provider_account_version,provider_account_digest,route_digest) MATCH FULL
);
ALTER TABLE dayu_platform.staged_o30_reviewed_bill_exports_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_o30_reviewed_bill_exports_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_o30_review_export_insert_v1 ON dayu_platform.staged_o30_reviewed_bill_exports_v1
    FOR INSERT TO dayu_staged_bill_export_reviewer WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY staged_o30_read_reviewed_export_v1 ON dayu_platform.staged_o30_reviewed_bill_exports_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_o30_reviewed_bill_exports_v1 FROM PUBLIC,dayu_platform_app,dayu_platform_audit,
    dayu_platform_system_executor,dayu_platform_function_owner,dayu_staged_bill_export_reviewer;
GRANT SELECT ON dayu_platform.staged_o30_reviewed_bill_exports_v1 TO dayu_platform_function_owner;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_staged_bill_export_reviewer;
GRANT INSERT (tenant_id,provider_billing_account_id,provider_account_version,export_bytes)
    ON dayu_platform.staged_o30_reviewed_bill_exports_v1 TO dayu_staged_bill_export_reviewer;

CREATE FUNCTION dayu_platform._plan_staged_o30_bill_export_v1(
    p_account dayu_platform.provider_billing_accounts,p_bytes bytea,p_stamp timestamptz
) RETURNS TABLE(export_ref text,batch dayu_platform.provider_bill_import_batches,line dayu_platform.provider_bill_lines)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    document jsonb;
    source_line jsonb;
    start_us numeric;
    end_us numeric;
    gross numeric;
    tax numeric;
    discount numeric;
    credit numeric;
    net numeric;
    stamp_json json;
    export_sha character(64);
    epoch constant timestamptz:='1970-01-01 00:00:00+00'::timestamptz;
    max_minor constant numeric:=99999999999999999999999999999999999999;
    syntax constant text:='^synthetic:[a-z0-9][a-z0-9:-]{0,148}$';
    invalid constant text:='STAGED_O30_EXPORT_SOURCE_INVALID';
BEGIN
    IF (p_account.provider_code='CONTROLLED_NO_NETWORK' AND octet_length(p_bytes) BETWEEN 1 AND 16384
        AND isfinite(p_stamp)) IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(p_bytes)::jsonb;
    IF (jsonb_typeof(document)='object'
        AND document ?& ARRAY['schema_name','schema_version','policy_sha256','tenant_id','provider_billing_account_id',
                             'provider_account_version','provider_account_digest','route_digest','provider_code','export_ref',
                             'period_start_utc_us','period_end_utc_us','currency','line']
        AND (SELECT count(*) FROM jsonb_object_keys(document))=14
        AND document->'schema_version'='1'::jsonb
        AND document->'provider_account_version'=to_jsonb(p_account.provider_account_version)
        AND (document->>'schema_name',document->>'policy_sha256',document->>'tenant_id',document->>'provider_billing_account_id',
             document->>'provider_account_digest',document->>'route_digest',document->>'provider_code')
            =('investment.staged-provider-bill-export','1be4d86fc171d3fc12d99b1a99ea88eb294cb14fc93d4280c0ef8feb3579ca60',
              p_account.tenant_id::text,p_account.provider_billing_account_id::text,p_account.provider_account_digest::text,
              p_account.route_digest::text,p_account.provider_code)
        AND (document->>'export_ref') COLLATE "C"~syntax
        AND (document->>'currency') COLLATE "C"~'^[A-Z]{3}$'
        AND jsonb_typeof(document->'period_start_utc_us')='string'
        AND jsonb_typeof(document->'period_end_utc_us')='string'
        AND (document->>'period_start_utc_us') COLLATE "C"~'^(0|[1-9][0-9]{0,17})$'
        AND (document->>'period_end_utc_us') COLLATE "C"~'^(0|[1-9][0-9]{0,17})$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    source_line:=document->'line';
    IF (jsonb_typeof(source_line)='object'
        AND source_line ?& ARRAY['provider_bill_line_id','operation_id','logical_model','physical_model',
                                'gross_minor','tax_minor','discount_minor','credit_minor','net_minor']
        AND (SELECT count(*) FROM jsonb_object_keys(source_line))=9
        AND (source_line->>'logical_model',source_line->>'physical_model')
            =('CONTROLLED_RESEARCH','CONTROLLED_NO_PROVIDER')
        AND (source_line->>'provider_bill_line_id') COLLATE "C"~syntax
        AND (source_line->>'operation_id') COLLATE "C"~syntax) IS NOT TRUE
       OR EXISTS (
          SELECT 1 FROM unnest(ARRAY['gross_minor','tax_minor','discount_minor','credit_minor','net_minor']) f(key)
          WHERE (jsonb_typeof(source_line->f.key)='string'
                 AND (source_line->>f.key) COLLATE "C"~'^(0|[1-9][0-9]{0,37})$') IS NOT TRUE
       ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    start_us:=(document->>'period_start_utc_us')::numeric;
    end_us:=(document->>'period_end_utc_us')::numeric;
    gross:=(source_line->>'gross_minor')::numeric;
    tax:=(source_line->>'tax_minor')::numeric;
    discount:=(source_line->>'discount_minor')::numeric;
    credit:=(source_line->>'credit_minor')::numeric;
    net:=gross+tax-discount-credit;
    IF (0<=start_us AND start_us<end_us AND end_us<=253402300799999999
        AND end_us<=extract(epoch FROM p_stamp)*1000000
        AND net BETWEEN 0 AND max_minor AND net=(source_line->>'net_minor')::numeric) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    export_ref:=document->>'export_ref';
    export_sha:=encode(sha256(convert_to('DAYU_STAGED_O30_BILL_EXPORT_V1','UTF8')||decode('00','hex')||p_bytes),'hex');
    stamp_json:=dayu_platform.knowledge_timestamp_json_v1(p_stamp)::json;
    batch.tenant_id:=p_account.tenant_id;
    batch.bill_batch_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_O30_BILL_BATCH_ID_V1',p_account.tenant_id,p_account.provider_billing_account_id,export_ref),1));
    batch.bill_batch_version:=1;
    batch.provider_billing_account_id:=p_account.provider_billing_account_id;
    batch.provider_account_version:=p_account.provider_account_version;
    batch.provider_account_digest:=p_account.provider_account_digest;
    batch.route_digest:=p_account.route_digest;
    batch.authenticated_export_receipt_sha256:=export_sha;
    batch.period_start:=epoch+make_interval(days=>div(start_us,86400000000)::integer)
                            +mod(start_us,86400000000)::double precision*interval '1 microsecond';
    batch.period_end:=epoch+make_interval(days=>div(end_us,86400000000)::integer)
                          +mod(end_us,86400000000)::double precision*interval '1 microsecond';
    batch.currency:=document->>'currency';
    batch.state:='IMPORTED';
    batch.created_at:=p_stamp;
    batch.batch_sha256:=encode(sha256(convert_to('DAYU_STAGED_O30_BILL_BATCH_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            batch.tenant_id,batch.bill_batch_id,batch.bill_batch_version,batch.provider_billing_account_id,batch.provider_account_version,
            batch.provider_account_digest,batch.route_digest,export_sha,document->>'period_start_utc_us',
            document->>'period_end_utc_us',batch.currency,batch.state,stamp_json),1)),'hex');

    line:=ROW(batch.tenant_id,batch.bill_batch_id,batch.bill_batch_version,batch.batch_sha256,
        batch.provider_billing_account_id,batch.provider_account_version,batch.provider_account_digest,batch.route_digest,
        source_line->>'provider_bill_line_id',source_line->>'operation_id',source_line->>'logical_model',source_line->>'physical_model',
        batch.currency,gross,tax,discount,credit,net,NULL,p_stamp);
    line.line_sha256:=encode(sha256(convert_to('DAYU_STAGED_O30_BILL_LINE_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            line.tenant_id,line.bill_batch_id,line.bill_batch_version,line.batch_sha256,line.provider_billing_account_id,
            line.provider_account_version,line.provider_account_digest,line.route_digest,line.provider_bill_line_id,line.operation_id,
            line.logical_model,line.physical_model,line.currency,gross::text,tax::text,discount::text,credit::text,net::text,
            stamp_json),1)),'hex');
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._staged_o30_export_approval_sha_v1(review dayu_platform.staged_o30_reviewed_bill_exports_v1)
RETURNS character(64)
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT encode(sha256(convert_to('DAYU_STAGED_O30_EXPORT_APPROVAL_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            review.tenant_id,review.provider_billing_account_id,review.provider_account_version,
            review.provider_account_digest,review.route_digest,review.policy_sha256,
            review.export_ref,review.provider_bill_line_id,review.authenticated_export_receipt_sha256,
            review.reviewed_by::bigint,dayu_platform.knowledge_timestamp_json_v1(review.approved_at)::json),1)),'hex')::character(64)
$body$;

CREATE FUNCTION dayu_platform._guard_staged_o30_export_approval_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actor oid;
    reviewer constant oid:='dayu_staged_bill_export_reviewer'::regrole::oid;
    account dayu_platform.provider_billing_accounts%ROWTYPE;
    planned record;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_APPROVAL_IMMUTABLE'; END IF;
    SELECT s.oid INTO actor FROM pg_roles s JOIN pg_auth_members m ON m.member=s.oid
    WHERE s.rolname=session_user AND s.rolcanlogin AND s.rolinherit
      AND NOT (s.rolsuper OR s.rolbypassrls OR s.rolcreaterole OR s.rolcreatedb OR s.rolreplication)
      AND m.roleid=reviewer AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
      AND NOT EXISTS (SELECT 1 FROM pg_auth_members other WHERE other.member=s.oid AND other.roleid<>reviewer)
      AND NOT EXISTS (SELECT 1 FROM pg_auth_members parent WHERE parent.member=reviewer)
      AND NOT pg_has_role(s.oid,'dayu_platform_app'::regrole,'MEMBER')
      AND NOT pg_has_role(s.oid,'dayu_platform_system_executor'::regrole,'MEMBER')
      AND NOT pg_has_role(s.oid,'dayu_platform_function_owner'::regrole,'MEMBER');
    IF actor IS NULL OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role')<>'origin'
       OR NEW.tenant_id IS NULL OR NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O30_EXPORT_REVIEW_AUTHORIZATION_DENIED';
    END IF;
    SELECT a.* INTO STRICT account FROM dayu_platform.provider_billing_accounts a
    WHERE (a.tenant_id,a.provider_billing_account_id,a.provider_account_version,a.state)
        =(NEW.tenant_id,NEW.provider_billing_account_id,NEW.provider_account_version,'ACTIVE');
    NEW.approved_at:=clock_timestamp();
    SELECT p.* INTO STRICT planned FROM dayu_platform._plan_staged_o30_bill_export_v1(account,NEW.export_bytes,NEW.approved_at) p;
    NEW.provider_account_digest:=account.provider_account_digest;
    NEW.route_digest:=account.route_digest;
    NEW.policy_sha256:='1be4d86fc171d3fc12d99b1a99ea88eb294cb14fc93d4280c0ef8feb3579ca60';
    NEW.export_ref:=planned.export_ref;
    NEW.provider_bill_line_id:=(planned.line).provider_bill_line_id;
    NEW.authenticated_export_receipt_sha256:=(planned.batch).authenticated_export_receipt_sha256;
    NEW.reviewed_by:=actor;
    NEW.approval_sha256:=dayu_platform._staged_o30_export_approval_sha_v1(NEW);
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_SOURCE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._plan_staged_o30_bill_export_v1(dayu_platform.provider_billing_accounts,bytea,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o30_export_approval_sha_v1(dayu_platform.staged_o30_reviewed_bill_exports_v1)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_staged_o30_export_approval_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._plan_staged_o30_bill_export_v1(dayu_platform.provider_billing_accounts,bytea,timestamptz),
    dayu_platform._staged_o30_export_approval_sha_v1(dayu_platform.staged_o30_reviewed_bill_exports_v1),
    dayu_platform._guard_staged_o30_export_approval_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_staged_bill_export_reviewer;
CREATE TRIGGER tr_staged_o30_export_approval_v1 BEFORE INSERT OR UPDATE OR DELETE
    ON dayu_platform.staged_o30_reviewed_bill_exports_v1 FOR EACH ROW
    EXECUTE FUNCTION dayu_platform._guard_staged_o30_export_approval_v1();
ALTER TABLE dayu_platform.staged_o30_reviewed_bill_exports_v1 ENABLE ALWAYS TRIGGER tr_staged_o30_export_approval_v1;

CREATE FUNCTION dayu_platform._assert_staged_o30_bill_guards_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role')<>'origin'
       OR EXISTS (
          SELECT 1 FROM (VALUES
              ('dayu_platform.provider_bill_import_batches'::regclass,'tr_q049_storage_v1','guard_q049_storage_v1()',
               27,false,'647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'),
              ('dayu_platform.provider_bill_lines'::regclass,'tr_q050_storage_v1','guard_q050_storage_v1()',
               27,false,'647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'),
              ('dayu_platform.staged_o30_reviewed_bill_exports_v1'::regclass,'tr_staged_o30_export_approval_v1',
               '_guard_staged_o30_export_approval_v1()',31,true,
               '34980050844f8247691b2b3b40124072abd65f2439e9bf7256d94189d46982f6')
          ) expected(rel,name,signature,timing,staged,body_sha)
          JOIN pg_class c ON c.oid=expected.rel
          LEFT JOIN pg_trigger t ON (t.tgrelid,t.tgname)=(expected.rel,expected.name)
          LEFT JOIN pg_proc p ON p.oid=t.tgfoid
          WHERE (c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(expected.rel)
                 AND t.tgfoid=to_regprocedure('dayu_platform.'||expected.signature)
                 AND t.tgenabled='A' AND t.tgtype=expected.timing AND t.tgparentid=0 AND t.tgconstraint=0
                 AND t.tgnargs=0 AND t.tgqual IS NULL AND t.tgattr::text=''
                 AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
                 AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
                 AND p.proowner=current_user::regrole::oid AND p.prorettype='trigger'::regtype
                 AND p.prokind='f' AND p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
                 AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
                 AND NOT (p.proisstrict OR p.proretset OR p.proleakproof)
                 AND p.proconfig=CASE WHEN expected.staged
                      THEN ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
                      ELSE ARRAY['search_path=pg_catalog, dayu_platform','row_security=on'] END
                 AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=expected.body_sha
                 AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                                  WHERE a.grantee<>p.proowner)) IS NOT TRUE
       ) OR EXISTS (
          SELECT 1 FROM (VALUES ('dayu_platform.provider_bill_import_batches'::regclass),
                                ('dayu_platform.provider_bill_lines'::regclass),
                                ('dayu_platform.staged_o30_reviewed_bill_exports_v1'::regclass)) rel(id)
          CROSS JOIN (VALUES ('dayu_platform_app'::regrole),('dayu_platform_audit'::regrole),
                             ('dayu_platform_system_executor'::regrole)) actor(role)
          WHERE has_any_column_privilege(actor.role,rel.id,'INSERT,UPDATE')
             OR has_table_privilege(actor.role,rel.id,'DELETE,TRUNCATE')
       ) OR NOT row_security_active('dayu_platform.provider_billing_accounts'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O30_BILL_IMPORT_GUARDS_INVALID';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o30_export_plan_v1(
    p_tenant uuid,p_account uuid,p_account_version bigint,p_export_sha character,p_stamp timestamptz
) RETURNS TABLE(batch dayu_platform.provider_bill_import_batches,line dayu_platform.provider_bill_lines)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    review dayu_platform.staged_o30_reviewed_bill_exports_v1%ROWTYPE;
    account dayu_platform.provider_billing_accounts%ROWTYPE;
    planned record;
    stamp timestamptz;
BEGIN
    SELECT r.* INTO review FROM dayu_platform.staged_o30_reviewed_bill_exports_v1 r
    WHERE (r.tenant_id,r.provider_billing_account_id,r.provider_account_version,r.authenticated_export_receipt_sha256)
        =(p_tenant,p_account,p_account_version,p_export_sha);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_NOT_APPROVED'; END IF;
    SELECT a.* INTO STRICT account FROM dayu_platform.provider_billing_accounts a
    WHERE (a.tenant_id,a.provider_billing_account_id,a.provider_account_version,a.provider_account_digest,a.route_digest)
        =(review.tenant_id,review.provider_billing_account_id,review.provider_account_version,
          review.provider_account_digest,review.route_digest);
    stamp:=coalesce(p_stamp,review.approved_at);
    IF (isfinite(review.approved_at) AND isfinite(stamp) AND review.approved_at<=stamp AND review.reviewed_by::bigint>0
        AND review.approval_sha256=dayu_platform._staged_o30_export_approval_sha_v1(review)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_SOURCE_INVALID';
    END IF;
    SELECT p.* INTO STRICT planned FROM dayu_platform._plan_staged_o30_bill_export_v1(account,review.export_bytes,stamp) p;
    IF (planned.export_ref,(planned.batch).authenticated_export_receipt_sha256,(planned.line).provider_bill_line_id)
        IS DISTINCT FROM (review.export_ref,p_export_sha,review.provider_bill_line_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_SOURCE_INVALID';
    END IF;
    batch:=planned.batch;
    line:=planned.line;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_SOURCE_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_o30_bill_line_v1(p_line dayu_platform.provider_bill_lines)
RETURNS dayu_platform.provider_bill_import_batches
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    batch dayu_platform.provider_bill_import_batches%ROWTYPE;
    line dayu_platform.provider_bill_lines%ROWTYPE;
    planned record;
    invalid constant text:='STAGED_O30_BILL_IMPORT_CONFLICT';
BEGIN
    PERFORM dayu_platform._assert_staged_o30_bill_guards_v1();
    SELECT b.* INTO STRICT batch FROM dayu_platform.provider_bill_import_batches b
    WHERE (b.tenant_id,b.bill_batch_id,b.bill_batch_version,b.batch_sha256)
        =(p_line.tenant_id,p_line.bill_batch_id,p_line.bill_batch_version,p_line.batch_sha256);
    -- Reading by the batch key alone rejects a missing or excess member before accepting the caller's exact line.
    SELECT l.* INTO STRICT line FROM dayu_platform.provider_bill_lines l
    WHERE (l.tenant_id,l.bill_batch_id,l.bill_batch_version)=(batch.tenant_id,batch.bill_batch_id,batch.bill_batch_version);
    SELECT p.* INTO STRICT planned FROM dayu_platform._read_staged_o30_export_plan_v1(
        batch.tenant_id,batch.provider_billing_account_id,batch.provider_account_version,
        batch.authenticated_export_receipt_sha256,batch.created_at) p;
    IF line IS DISTINCT FROM p_line OR batch IS DISTINCT FROM planned.batch OR line IS DISTINCT FROM planned.line
       OR EXISTS (SELECT 1 FROM dayu_platform.provider_bill_lines l
                  WHERE (l.tenant_id,l.provider_billing_account_id,l.provider_bill_line_id)
                        =(line.tenant_id,line.provider_billing_account_id,line.provider_bill_line_id)
                    AND (l.bill_batch_id,l.bill_batch_version)<>(line.bill_batch_id,line.bill_batch_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN batch;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.import_staged_provider_bill_batch_v1(
    p_tenant uuid,p_account uuid,p_account_version bigint,p_export_sha character
) RETURNS TABLE(batch dayu_platform.provider_bill_import_batches,line dayu_platform.provider_bill_lines)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    planned record;
    stamp timestamptz;
    stored_batch dayu_platform.provider_bill_import_batches%ROWTYPE;
    stored_line dayu_platform.provider_bill_lines%ROWTYPE;
    invalid constant text:='STAGED_O30_BILL_IMPORT_CONFLICT';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O30_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_account IS NOT NULL AND p_account_version>0 AND p_export_sha::text COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_EXPORT_SOURCE_INVALID';
    END IF;
    PERFORM dayu_platform._assert_staged_o30_bill_guards_v1();
    -- Serialize the stable provider line identity across all versions of one billing account, without Q24 write grants.
    PERFORM pg_advisory_xact_lock(hashtextextended('DAYU_STAGED_O30_BILL_IMPORT_V1:'||p_tenant::text||':'||p_account::text,0));
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT p.* INTO STRICT planned
    FROM dayu_platform._read_staged_o30_export_plan_v1(p_tenant,p_account,p_account_version,p_export_sha,NULL) p;
    SELECT b.* INTO stored_batch FROM dayu_platform.provider_bill_import_batches b
    WHERE (b.tenant_id,b.bill_batch_id,b.bill_batch_version)
        =((planned.batch).tenant_id,(planned.batch).bill_batch_id,(planned.batch).bill_batch_version);
    IF FOUND THEN
        SELECT l.* INTO STRICT stored_line FROM dayu_platform.provider_bill_lines l
        WHERE (l.tenant_id,l.bill_batch_id,l.bill_batch_version)
            =(stored_batch.tenant_id,stored_batch.bill_batch_id,stored_batch.bill_batch_version);
        batch:=dayu_platform._read_staged_o30_bill_line_v1(stored_line);
        IF batch IS DISTINCT FROM stored_batch OR batch.authenticated_export_receipt_sha256 IS DISTINCT FROM p_export_sha
           OR batch.provider_account_version IS DISTINCT FROM p_account_version THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        line:=stored_line;
        RETURN NEXT;
        RETURN;
    END IF;
    IF EXISTS (
           SELECT 1 FROM dayu_platform.provider_bill_lines l
           WHERE (l.tenant_id,l.provider_billing_account_id,l.provider_bill_line_id)
                 =(p_tenant,p_account,(planned.line).provider_bill_line_id)
       ) OR EXISTS (
           SELECT 1 FROM dayu_platform.provider_bill_import_batches b
           WHERE (b.tenant_id,b.provider_billing_account_id,b.provider_account_version,b.authenticated_export_receipt_sha256)
                 =(p_tenant,p_account,p_account_version,p_export_sha)
       ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    stamp:=clock_timestamp();
    SELECT p.* INTO STRICT planned
    FROM dayu_platform._read_staged_o30_export_plan_v1(p_tenant,p_account,p_account_version,p_export_sha,stamp) p;
    batch:=planned.batch;
    line:=planned.line;
    INSERT INTO dayu_platform.provider_bill_import_batches SELECT (batch).* RETURNING * INTO STRICT stored_batch;
    INSERT INTO dayu_platform.provider_bill_lines SELECT (line).* RETURNING * INTO STRICT stored_line;
    IF batch IS DISTINCT FROM stored_batch OR line IS DISTINCT FROM stored_line THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o30_bill_guards_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o30_export_plan_v1(uuid,uuid,bigint,character,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o30_bill_line_v1(dayu_platform.provider_bill_lines)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.import_staged_provider_bill_batch_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o30_bill_guards_v1(),
    dayu_platform._read_staged_o30_export_plan_v1(uuid,uuid,bigint,character,timestamptz),
    dayu_platform._read_staged_o30_bill_line_v1(dayu_platform.provider_bill_lines),
    dayu_platform.import_staged_provider_bill_batch_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_staged_bill_export_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.import_staged_provider_bill_batch_v1(uuid,uuid,bigint,character)
TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.provider_billing_accounts TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.provider_bill_import_batches,dayu_platform.provider_bill_lines
    TO dayu_platform_function_owner;
