-- 隔离 O18 候选。外层管理员事务持有安装、校验和目录回滚的所有权。
DO $installation$
DECLARE
    original_guard_owner oid := pg_catalog.to_regrole('dayu_platform_function_owner');
    app_role oid := pg_catalog.to_regrole('dayu_platform_app');
    audit_role oid := pg_catalog.to_regrole('dayu_platform_audit');
    q24 oid := 'dayu_platform.provider_billing_accounts'::pg_catalog.regclass;
    q25 oid := 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass;
    original_name constant text := 'ex_model_pricing_effective_window';
    hx154_name constant text := 'ex_model_pricing_snapshots_effective';
    exclusion_sha constant text := 'f30f4ce7abd094bcf4b167fa29c8775b1b684fba896ea1cf75547ff993cc81db';
    active_index_sha constant text := '7d88fe78b0274367ae19575b57b0bc404accb8763a29358502186898df810ec0';
    tenant_policy_expr constant text :=
        '((NULLIF(current_setting(''app.tenant_id''::text, true), ''''::text))::uuid = tenant_id)';
    invalid constant text := 'STAGED_O18_INSTALL_PREDECESSOR_INVALID';
    earlier_path text := pg_catalog.current_setting('search_path');
    relation record;
    prior_constraint record;
    renamed_constraint record;
BEGIN
    IF (pg_catalog.current_setting('server_version_num') = '160014'
        AND pg_catalog.current_setting('server_encoding') = 'UTF8'
        AND pg_catalog.current_setting('session_replication_role') = 'origin'
        AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
        AND pg_catalog.current_setting('transaction_read_only') = 'off'
        AND pg_catalog.pg_my_temp_schema() = 0 AND current_user = session_user
        AND EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = current_user AND rolsuper)
        AND EXISTS (
            SELECT FROM pg_catalog.pg_roles r WHERE r.oid = original_guard_owner
            AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls
                     OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication))
        AND NOT EXISTS (
            SELECT FROM pg_catalog.pg_roles
            WHERE rolname IN ('dayu_staged_o18_owner', 'dayu_staged_o18_executor'))
        AND NOT EXISTS (
            SELECT FROM pg_catalog.pg_proc p
            WHERE p.pronamespace = 'dayu_platform'::pg_catalog.regnamespace
              AND p.proname IN ('seal_model_pricing_snapshot_v1', '_encode_staged_o18_configured_pricing_v1'))
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    LOCK TABLE dayu_platform.provider_billing_accounts, dayu_platform.model_pricing_snapshots
        IN ACCESS EXCLUSIVE MODE;
    -- 所有原目录前像都在两表的安装锁下核对，禁止 ambient ACL 或 policy 改写锁专用权限。
    PERFORM pg_catalog.set_config('search_path', 'pg_catalog, pg_temp', true);
    FOR relation IN
        SELECT c.oid, c.relowner, c.relacl FROM pg_catalog.pg_class c WHERE c.oid IN (q24, q25)
    LOOP
        IF relation.relowner <> current_user::pg_catalog.regrole::oid
           OR (SELECT pg_catalog.count(*) FROM pg_catalog.pg_policy p WHERE p.polrelid = relation.oid) <> 1
           OR NOT EXISTS (
               SELECT FROM pg_catalog.pg_policy p
               WHERE p.polrelid = relation.oid AND p.polname = 'tenant_isolation'
                 AND p.polcmd = '*' AND p.polpermissive
                 AND pg_catalog.cardinality(p.polroles) = 2 AND p.polroles @> ARRAY[app_role, original_guard_owner]
                 AND pg_catalog.pg_get_expr(p.polqual, p.polrelid, false) COLLATE pg_catalog."C" = tenant_policy_expr
                 AND pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid, false) COLLATE pg_catalog."C" = tenant_policy_expr
           )
           OR EXISTS (
               SELECT FROM pg_catalog.pg_attribute a
               WHERE a.attrelid = relation.oid AND a.attacl IS NOT NULL
           )
           OR EXISTS (
               WITH expected AS (
                   SELECT * FROM pg_catalog.aclexplode(pg_catalog.acldefault('r', relation.relowner))
                   UNION ALL
                   SELECT relation.relowner, allowed.grantee, 'SELECT'::text, false
                   FROM (VALUES (app_role), (audit_role)) allowed(grantee)
               ), actual AS (
                   SELECT * FROM pg_catalog.aclexplode(relation.relacl)
               )
               (SELECT * FROM actual EXCEPT SELECT * FROM expected)
               UNION ALL
               (SELECT * FROM expected EXCEPT SELECT * FROM actual)
           )
        THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT FROM pg_catalog.pg_trigger t
        WHERE t.tgrelid IN (q24, q25) AND NOT t.tgisinternal
          AND (t.tgrelid, t.tgname) NOT IN ((q24, 'tr_q024_storage_v1'), (q25, 'tr_q025_storage_v1'))
    ) OR EXISTS (
        SELECT FROM pg_catalog.pg_rewrite r WHERE r.ev_class IN (q24, q25)
    ) OR NOT EXISTS (
        SELECT FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class x ON x.oid = i.indexrelid
        JOIN pg_catalog.pg_am a ON a.oid = x.relam
        WHERE i.indrelid = q24 AND x.relname = 'uq_q24_active_provider_route'
          AND x.relnamespace = 'dayu_platform'::pg_catalog.regnamespace
          AND x.relkind = 'i' AND a.amname = 'btree' AND i.indpred IS NOT NULL
          AND i.indisunique AND i.indimmediate AND i.indisvalid AND i.indisready AND i.indislive
          AND pg_catalog.encode(pg_catalog.sha256(
              pg_catalog.convert_to(pg_catalog.pg_get_indexdef(i.indexrelid, 0, false), 'UTF8')), 'hex')
              = active_index_sha
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    IF (SELECT pg_catalog.array_agg(
                    a.attname::text || ':' || pg_catalog.format_type(a.atttypid, a.atttypmod) ||
                    CASE WHEN a.attnotnull THEN ':required' ELSE ':nullable' END ORDER BY a.attnum)
          FROM pg_catalog.pg_attribute a
         WHERE a.attrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass AND a.attnum > 0
    ) IS DISTINCT FROM ARRAY[
        'tenant_id:uuid:required', 'pricing_snapshot_id:uuid:required',
        'pricing_snapshot_version:bigint:required', 'pricing_snapshot_sha256:character(64):required',
        'provider_billing_account_id:uuid:required', 'provider_account_version:bigint:required',
        'provider_account_digest:character(64):required', 'route_digest:character(64):required',
        'logical_model:character varying(96):required', 'physical_model:character varying(96):required',
        'currency:character(3):required', 'currency_minor_exponent:smallint:required',
        'uncached_input_rate_per_million:numeric(38,18):required',
        'cached_read_input_rate_per_million:numeric(38,18):required',
        'cache_creation_input_rate_per_million:numeric(38,18):required',
        'cache_creation_rate_mode:character varying(24):required',
        'ordinary_output_rate_per_million:numeric(38,18):required',
        'reasoning_rate_per_million:numeric(38,18):required', 'formula_version:integer:required',
        'effective_from:timestamp with time zone:required', 'effective_until:timestamp with time zone:required',
        'config_source_sha256:character(64):required', 'state:character varying(8):required',
        'row_version:bigint:required', 'created_at:timestamp with time zone:required',
        'sealed_at:timestamp with time zone:nullable'
    ] OR EXISTS (
        SELECT FROM (VALUES
            ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass, 'tr_q024_storage_v1',
             'guard_q024_storage_v1()', 'O',
             'd5edc0728c41cbe9cb173b3b5aecd1e34a39f16098701f431df7ae23e24a4347'),
            ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass, 'tr_q025_storage_v1',
             'guard_q025_storage_v1()', 'A',
             'fd57655ebc6807c2b8fc240de1eee396f05dbdb5310b7ce0eb0acb1dde4675e7')
        ) expected(rel, trigger_name, signature, enabled, body_sha)
        JOIN pg_catalog.pg_class c ON c.oid = expected.rel
        LEFT JOIN pg_catalog.pg_trigger t ON (t.tgrelid, t.tgname) = (expected.rel, expected.trigger_name)
        LEFT JOIN pg_catalog.pg_proc p ON p.oid = t.tgfoid
        WHERE (c.relkind = 'r' AND c.relrowsecurity AND c.relforcerowsecurity
               AND t.tgenabled::text = expected.enabled AND t.tgtype = 27
               AND t.tgparentid = 0 AND t.tgconstraint = 0 AND t.tgnargs = 0
               AND t.tgqual IS NULL AND t.tgattr::text = ''
               AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
               AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
               AND p.oid = pg_catalog.to_regprocedure('dayu_platform.' || expected.signature)
               AND p.proowner = original_guard_owner AND p.prorettype = 'trigger'::pg_catalog.regtype
               AND p.prokind = 'f' AND p.prosecdef AND p.provolatile = 'v' AND p.proparallel = 'u'
               AND p.prolang = (SELECT oid FROM pg_catalog.pg_language WHERE lanname = 'plpgsql')
               AND NOT (p.proisstrict OR p.proretset OR p.proleakproof)
               AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform', 'row_security=on']
               AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex')
                   = expected.body_sha
               AND NOT EXISTS (
                   SELECT FROM pg_catalog.aclexplode(
                       COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) a
                   WHERE a.grantee <> p.proowner)
        ) IS NOT TRUE
    ) OR NOT EXISTS (
        SELECT FROM pg_catalog.pg_constraint fk
        WHERE fk.conrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass
          AND fk.confrelid = 'dayu_platform.provider_billing_accounts'::pg_catalog.regclass
          AND fk.conname = 'fk_model_pricing_snapshot_billing_account_exact'
          AND fk.contype = 'f' AND fk.convalidated AND NOT (fk.condeferrable OR fk.condeferred)
          AND fk.confmatchtype = 'f' AND fk.confupdtype = 'a' AND fk.confdeltype = 'r'
          -- 两表的原 column order 由 bootstrap 冻结。Q25 的五字段映射到 Q24 原 PA 键。
          AND fk.conkey = ARRAY[1,5,6,7,8]::smallint[]
          AND fk.confkey = ARRAY[1,2,3,4,5]::smallint[]
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    -- 只在原约束各锚点完全相符时改名。
    IF (SELECT pg_catalog.count(*) FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass
          AND c.contype = 'x') <> 1
       OR pg_catalog.to_regclass('dayu_platform.ex_model_pricing_snapshots_effective') IS NOT NULL
       OR EXISTS (
           SELECT FROM pg_catalog.pg_constraint c
           WHERE c.conrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass
             AND c.conname = hx154_name
       )
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;
    SELECT c.conname::text AS constraint_name, x.relname::text AS index_name,
           pg_catalog.pg_relation_filenode(x.oid) AS filenode,
           pg_catalog.pg_get_constraintdef(c.oid, false) AS definition,
           pg_catalog.pg_get_indexdef(x.oid, 0, false) AS index_ddl,
           pg_catalog.to_jsonb(c) - 'conname' AS constraint_catalog,
           pg_catalog.to_jsonb(x) - 'relname' AS index_relation,
           pg_catalog.to_jsonb(i) AS index_catalog
      INTO prior_constraint
      FROM pg_catalog.pg_constraint c
      JOIN pg_catalog.pg_class x ON x.oid = c.conindid
      JOIN pg_catalog.pg_index i ON i.indexrelid = x.oid AND i.indrelid = c.conrelid
      JOIN pg_catalog.pg_am a ON a.oid = x.relam
     WHERE c.conrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass
       AND c.contype = 'x' AND c.convalidated AND c.conparentid = 0
       AND NOT (c.condeferrable OR c.condeferred)
       AND x.relkind = 'i' AND a.amname = 'gist'
       AND i.indisexclusion AND i.indimmediate AND i.indisvalid AND i.indisready AND i.indislive;

    IF NOT FOUND OR (prior_constraint.constraint_name = original_name
        AND prior_constraint.index_name = original_name AND prior_constraint.filenode <> 0
        AND pg_catalog.starts_with(prior_constraint.index_ddl, 'CREATE INDEX ' || original_name || ' ON ')
        AND pg_catalog.encode(
            pg_catalog.sha256(pg_catalog.convert_to(prior_constraint.definition, 'UTF8')), 'hex') = exclusion_sha
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    ALTER TABLE dayu_platform.model_pricing_snapshots
        RENAME CONSTRAINT ex_model_pricing_effective_window TO ex_model_pricing_snapshots_effective;

    SELECT c.conname::text AS constraint_name, x.relname::text AS index_name,
           pg_catalog.pg_relation_filenode(x.oid) AS filenode,
           pg_catalog.pg_get_constraintdef(c.oid, false) AS definition,
           pg_catalog.pg_get_indexdef(x.oid, 0, false) AS index_ddl,
           pg_catalog.to_jsonb(c) - 'conname' AS constraint_catalog,
           pg_catalog.to_jsonb(x) - 'relname' AS index_relation,
           pg_catalog.to_jsonb(i) AS index_catalog
      INTO renamed_constraint
      FROM pg_catalog.pg_constraint c
      JOIN pg_catalog.pg_class x ON x.oid = c.conindid
      JOIN pg_catalog.pg_index i ON i.indexrelid = x.oid AND i.indrelid = c.conrelid
     WHERE c.conrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass
       AND c.contype = 'x' AND c.conname = hx154_name;

    IF NOT FOUND OR (renamed_constraint.constraint_name = hx154_name
        AND renamed_constraint.index_name = hx154_name
        AND renamed_constraint.filenode = prior_constraint.filenode
        AND renamed_constraint.definition COLLATE pg_catalog."C" = prior_constraint.definition
        AND renamed_constraint.index_ddl COLLATE pg_catalog."C" = pg_catalog.replace(
            prior_constraint.index_ddl, 'CREATE INDEX ' || original_name || ' ON ',
            'CREATE INDEX ' || hx154_name || ' ON ')
        AND renamed_constraint.constraint_catalog = prior_constraint.constraint_catalog
        AND renamed_constraint.index_relation = prior_constraint.index_relation
        AND renamed_constraint.index_catalog = prior_constraint.index_catalog
        AND pg_catalog.to_regclass('dayu_platform.ex_model_pricing_effective_window') IS NULL
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;
    PERFORM pg_catalog.set_config('search_path', earlier_path, true);
END;
$installation$;

CREATE ROLE dayu_staged_o18_owner
    NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
CREATE ROLE dayu_staged_o18_executor
    NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;

GRANT USAGE ON SCHEMA dayu_platform TO dayu_staged_o18_owner, dayu_staged_o18_executor;

GRANT SELECT (tenant_id, provider_billing_account_id, provider_account_version, provider_account_digest,
              route_digest, provider_code, state, row_version), UPDATE (row_version)
    ON dayu_platform.provider_billing_accounts TO dayu_staged_o18_owner;
CREATE POLICY staged_o18_q24_select ON dayu_platform.provider_billing_accounts
    FOR SELECT TO dayu_staged_o18_owner
    USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid = tenant_id);
CREATE POLICY staged_o18_q24_lock ON dayu_platform.provider_billing_accounts
    FOR UPDATE TO dayu_staged_o18_owner
    USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid = tenant_id)
    WITH CHECK (false);

GRANT SELECT, UPDATE (state, row_version, sealed_at, pricing_snapshot_sha256)
    ON dayu_platform.model_pricing_snapshots TO dayu_staged_o18_owner;
CREATE POLICY staged_o18_q25_select ON dayu_platform.model_pricing_snapshots
    FOR SELECT TO dayu_staged_o18_owner
    USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid = tenant_id);
CREATE POLICY staged_o18_q25_seal ON dayu_platform.model_pricing_snapshots
    FOR UPDATE TO dayu_staged_o18_owner
    USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid = tenant_id)
    WITH CHECK (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid = tenant_id);

-- 由已锁的 typed 行构造唯一价格文档。此编码器既不接受原请求 JSON，也不授予封存权。
CREATE FUNCTION dayu_platform._encode_staged_o18_configured_pricing_v1(
    p_price dayu_platform.model_pricing_snapshots,
    p_provider_code text
) RETURNS bytea
LANGUAGE plpgsql STABLE SECURITY INVOKER PARALLEL SAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $encoder$
DECLARE
    zero_uuid constant uuid := '00000000-0000-0000-0000-000000000000';
    lower_hex constant text := '^[0-9a-f]{64}$';
    fixed_rate constant text := '^(0|[1-9][0-9]{0,19})[.][0-9]{18}$';
    epoch_start constant timestamptz := '1970-01-01 00:00:00+00';
    max_time constant timestamptz := '9999-12-31 23:59:59.999999+00';
    invalid constant text := 'O18_PRICING_PREDECESSOR_INVALID';
    document bytea;
BEGIN
    IF (p_price.tenant_id <> zero_uuid
        AND p_price.pricing_snapshot_id <> zero_uuid AND p_price.pricing_snapshot_version > 0
        AND p_price.provider_billing_account_id <> zero_uuid AND p_price.provider_account_version > 0
        AND p_price.provider_account_digest::text COLLATE pg_catalog."C" ~ lower_hex
        AND p_price.route_digest::text COLLATE pg_catalog."C" ~ lower_hex
        AND p_price.config_source_sha256::text COLLATE pg_catalog."C" ~ lower_hex
        AND pg_catalog.char_length(p_provider_code) BETWEEN 1 AND 32
        AND pg_catalog.char_length(p_price.logical_model) BETWEEN 1 AND 96
        AND pg_catalog.char_length(p_price.physical_model) BETWEEN 1 AND 96
        AND p_provider_code IS NFC NORMALIZED
        AND p_price.logical_model IS NFC NORMALIZED
        AND p_price.physical_model IS NFC NORMALIZED
        AND p_price.currency::text COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND p_price.currency_minor_exponent BETWEEN 0 AND 6
        AND p_price.uncached_input_rate_per_million::text COLLATE pg_catalog."C" ~ fixed_rate
        AND p_price.cached_read_input_rate_per_million::text COLLATE pg_catalog."C" ~ fixed_rate
        AND p_price.cache_creation_input_rate_per_million::text COLLATE pg_catalog."C" ~ fixed_rate
        AND p_price.ordinary_output_rate_per_million::text COLLATE pg_catalog."C" ~ fixed_rate
        AND p_price.reasoning_rate_per_million::text COLLATE pg_catalog."C" ~ fixed_rate
        AND (p_price.cache_creation_rate_mode = 'INDEPENDENT'
             OR (p_price.cache_creation_rate_mode = 'SAME_AS_UNCACHED'
                 AND p_price.cache_creation_input_rate_per_million = p_price.uncached_input_rate_per_million))
        AND p_price.formula_version = 2
        AND p_price.effective_from BETWEEN epoch_start AND max_time
        AND p_price.effective_until BETWEEN epoch_start AND max_time
        AND p_price.effective_from < p_price.effective_until
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = invalid;
    END IF;

    -- PG UTF-8 text 排除 NUL。逐值转义可以保留原 UTF-8 字符和精确 JSON 字符串词元。
    document := pg_catalog.convert_to(
        '{"cache_creation_input_rate_per_million":'
            || pg_catalog.to_json(p_price.cache_creation_input_rate_per_million::text)::text
        || ',"cache_creation_rate_mode":' || pg_catalog.to_json(p_price.cache_creation_rate_mode::text)::text
        || ',"cached_read_input_rate_per_million":'
            || pg_catalog.to_json(p_price.cached_read_input_rate_per_million::text)::text
        || ',"config_source_sha256":' || pg_catalog.to_json(p_price.config_source_sha256::text)::text
        || ',"currency":' || pg_catalog.to_json(p_price.currency::text)::text
        || ',"currency_minor_exponent":' || p_price.currency_minor_exponent::text
        || ',"effective_from_utc_us":' || (extract(epoch FROM p_price.effective_from) * 1000000)::bigint::text
        || ',"effective_until_utc_us":' || (extract(epoch FROM p_price.effective_until) * 1000000)::bigint::text
        || ',"formula_version":' || p_price.formula_version::text
        || ',"logical_model":' || pg_catalog.to_json(p_price.logical_model::text)::text
        || ',"ordinary_output_rate_per_million":'
            || pg_catalog.to_json(p_price.ordinary_output_rate_per_million::text)::text
        || ',"physical_model":' || pg_catalog.to_json(p_price.physical_model::text)::text
        || ',"pricing_snapshot_id":' || pg_catalog.to_json(pg_catalog.replace(p_price.pricing_snapshot_id::text, '-', ''))::text
        || ',"pricing_snapshot_version":' || p_price.pricing_snapshot_version::text
        || ',"provider_account_digest":' || pg_catalog.to_json(p_price.provider_account_digest::text)::text
        || ',"provider_account_version":' || p_price.provider_account_version::text
        || ',"provider_billing_account_id":'
            || pg_catalog.to_json(pg_catalog.replace(p_price.provider_billing_account_id::text, '-', ''))::text
        || ',"provider_code":' || pg_catalog.to_json(p_provider_code)::text
        || ',"reasoning_rate_per_million":' || pg_catalog.to_json(p_price.reasoning_rate_per_million::text)::text
        || ',"route_digest":' || pg_catalog.to_json(p_price.route_digest::text)::text
        || ',"schema_name":"investment.configured-pricing-snapshot","schema_version":1'
        || ',"tenant_id":' || pg_catalog.to_json(pg_catalog.replace(p_price.tenant_id::text, '-', ''))::text
        || ',"uncached_input_rate_per_million":'
            || pg_catalog.to_json(p_price.uncached_input_rate_per_million::text)::text || '}', 'UTF8');
    IF (pg_catalog.octet_length(document) BETWEEN 1 AND 4096) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = invalid;
    END IF;
    RETURN document;
END;
$encoder$;

CREATE FUNCTION dayu_platform.seal_model_pricing_snapshot_v1(
    p_tenant_id uuid,
    p_pricing_snapshot_id uuid,
    p_pricing_snapshot_version bigint,
    p_pricing_bytes bytea,
    p_config_source_bytes bytea
) RETURNS TABLE (
    pricing_snapshot dayu_platform.model_pricing_snapshots,
    provider_code text,
    result_kind text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $seal$
DECLARE
    zero_uuid constant uuid := '00000000-0000-0000-0000-000000000000';
    min_time constant timestamptz := '0001-01-01 00:00:00+00';
    max_time constant timestamptz := '9999-12-31 23:59:59.999999+00';
    input_invalid constant text := 'O18_PRICING_INVALID';
    not_authorized constant text := 'O18_PRICING_NOT_AUTHORIZED';
    identity_conflict constant text := 'O18_PRICING_IDENTITY_CONFLICT';
    predecessor_invalid constant text := 'O18_PRICING_PREDECESSOR_INVALID';
    exclusion_name constant text := 'ex_model_pricing_snapshots_effective';
    locator record;
    parent record;
    predecessor dayu_platform.model_pricing_snapshots;
    expected dayu_platform.model_pricing_snapshots;
    written dayu_platform.model_pricing_snapshots;
    canonical_bytes bytea;
    canonical_sha text;
    failure_state text;
    failure_message text;
    failure_constraint text;
    failure_schema text;
    failure_table text;
BEGIN
    IF (p_tenant_id <> zero_uuid AND p_pricing_snapshot_id <> zero_uuid AND p_pricing_snapshot_version > 0
        AND pg_catalog.octet_length(p_pricing_bytes) BETWEEN 1 AND 4096
        AND pg_catalog.octet_length(p_config_source_bytes) BETWEEN 1 AND 16384
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = input_invalid;
    END IF;
    BEGIN
        PERFORM pg_catalog.convert_from(p_pricing_bytes, 'UTF8');
    EXCEPTION WHEN character_not_in_repertoire OR untranslatable_character THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = input_invalid;
    END;

    -- tenant GUC 只能收窄已经由 PostgreSQL LOGIN 认证的身份。
    IF (current_user = 'dayu_staged_o18_owner'
        AND pg_catalog.current_setting('role', true) = 'dayu_staged_o18_executor'
        AND pg_catalog.current_setting('session_replication_role') = 'origin'
        AND pg_catalog.pg_my_temp_schema() = 0
        AND pg_catalog.current_setting('app.tenant_id', true) COLLATE pg_catalog."C" = p_tenant_id::text
        AND session_user::text COLLATE pg_catalog."C"
            = 'dayu_staged_o18_exec_' || pg_catalog.replace(p_tenant_id::text, '-', '')
        AND EXISTS (
            SELECT FROM pg_catalog.pg_roles login_role
            JOIN pg_catalog.pg_auth_members m ON m.member = login_role.oid
            JOIN pg_catalog.pg_roles executor_role ON executor_role.oid = m.roleid
            WHERE login_role.rolname = session_user AND login_role.rolcanlogin
              AND NOT (login_role.rolinherit OR login_role.rolsuper OR login_role.rolbypassrls
                       OR login_role.rolcreaterole OR login_role.rolcreatedb OR login_role.rolreplication)
              AND executor_role.rolname = 'dayu_staged_o18_executor'
              AND NOT (executor_role.rolcanlogin OR executor_role.rolinherit OR executor_role.rolsuper
                       OR executor_role.rolbypassrls OR executor_role.rolcreaterole
                       OR executor_role.rolcreatedb OR executor_role.rolreplication)
              AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option
              AND (SELECT pg_catalog.count(*) FROM pg_catalog.pg_auth_members m2
                   WHERE m2.member = login_role.oid) = 1
              AND NOT EXISTS (
                  SELECT FROM pg_catalog.pg_auth_members m3
                  WHERE m3.roleid = login_role.oid OR m3.member = executor_role.oid
              )
        )
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = not_authorized;
    END IF;

    -- 定位只服务于 Q24→Q25 锁序。实际锁后重验精确原父键，不查其它键。
    SELECT q.provider_billing_account_id, q.provider_account_version, q.provider_account_digest, q.route_digest
      INTO locator
      FROM dayu_platform.model_pricing_snapshots q
     WHERE (q.tenant_id, q.pricing_snapshot_id, q.pricing_snapshot_version)
         = (p_tenant_id, p_pricing_snapshot_id, p_pricing_snapshot_version);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
    END IF;
    SELECT a.provider_code::text AS code, a.state
      INTO parent
      FROM dayu_platform.provider_billing_accounts a
     WHERE (a.tenant_id, a.provider_billing_account_id, a.provider_account_version,
            a.provider_account_digest COLLATE pg_catalog."C", a.route_digest COLLATE pg_catalog."C")
         = (p_tenant_id, locator.provider_billing_account_id, locator.provider_account_version,
            locator.provider_account_digest, locator.route_digest)
       FOR SHARE OF a;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
    END IF;
    SELECT q.* INTO predecessor
      FROM dayu_platform.model_pricing_snapshots q
     WHERE (q.tenant_id, q.pricing_snapshot_id, q.pricing_snapshot_version)
         = (p_tenant_id, p_pricing_snapshot_id, p_pricing_snapshot_version)
       FOR UPDATE OF q;
    IF NOT FOUND OR (
        ROW(predecessor.provider_billing_account_id, predecessor.provider_account_version,
            predecessor.provider_account_digest COLLATE pg_catalog."C", predecessor.route_digest COLLATE pg_catalog."C")
        = ROW(locator.provider_billing_account_id, locator.provider_account_version,
              locator.provider_account_digest, locator.route_digest)
        AND predecessor.created_at BETWEEN min_time AND max_time
        AND predecessor.pricing_snapshot_sha256::text COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
    END IF;

    canonical_bytes := dayu_platform._encode_staged_o18_configured_pricing_v1(predecessor, parent.code);
    canonical_sha := pg_catalog.encode(pg_catalog.sha256(canonical_bytes), 'hex');
    IF predecessor.state = 'SEALED' THEN
        IF (predecessor.row_version = 1
            AND predecessor.sealed_at BETWEEN min_time AND max_time
            AND predecessor.created_at <= predecessor.sealed_at
            AND predecessor.sealed_at < predecessor.effective_until
            AND parent.state IN ('ACTIVE', 'FROZEN', 'RETIRED')
            AND predecessor.pricing_snapshot_sha256::text COLLATE pg_catalog."C" = canonical_sha
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
        END IF;
    ELSIF (predecessor.state = 'DRAFT' AND predecessor.row_version = 0
           AND predecessor.sealed_at IS NULL AND parent.state = 'ACTIVE') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
    END IF;
    IF (canonical_bytes = p_pricing_bytes
        AND predecessor.config_source_sha256::text COLLATE pg_catalog."C"
            = pg_catalog.encode(pg_catalog.sha256(p_config_source_bytes), 'hex')
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = identity_conflict;
    END IF;

    IF predecessor.state = 'SEALED' THEN
        pricing_snapshot := predecessor;
        provider_code := parent.code;
        result_kind := 'EXACT_REPLAY';
        RETURN NEXT;
        RETURN;
    END IF;

    expected := predecessor;
    expected.state := 'SEALED';
    expected.row_version := 1;
    expected.sealed_at := pg_catalog.clock_timestamp();
    expected.pricing_snapshot_sha256 := canonical_sha;
    IF (expected.sealed_at BETWEEN min_time AND max_time
        AND predecessor.created_at <= expected.sealed_at AND expected.sealed_at < predecessor.effective_until
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
    END IF;

    UPDATE dayu_platform.model_pricing_snapshots q
       SET state = expected.state, row_version = expected.row_version,
           sealed_at = expected.sealed_at, pricing_snapshot_sha256 = expected.pricing_snapshot_sha256
     WHERE (q.tenant_id, q.pricing_snapshot_id, q.pricing_snapshot_version)
         = (p_tenant_id, p_pricing_snapshot_id, p_pricing_snapshot_version)
       AND q.state = 'DRAFT' AND q.row_version = 0 AND q.sealed_at IS NULL
       AND q IS NOT DISTINCT FROM predecessor
    RETURNING q.* INTO written;
    IF NOT FOUND OR written IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = predecessor_invalid;
    END IF;

    pricing_snapshot := written;
    provider_code := parent.code;
    result_kind := 'SEALED';
    RETURN NEXT;
    RETURN;
EXCEPTION WHEN OTHERS THEN
    GET STACKED DIAGNOSTICS
        failure_state = RETURNED_SQLSTATE, failure_message = MESSAGE_TEXT,
        failure_constraint = CONSTRAINT_NAME, failure_schema = SCHEMA_NAME, failure_table = TABLE_NAME;
    IF failure_state = 'P0001'
        AND failure_message COLLATE pg_catalog."C" IN (input_invalid, identity_conflict, predecessor_invalid)
    THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = failure_message, DETAIL = '', HINT = '';
    ELSIF failure_state = '42501' AND failure_message COLLATE pg_catalog."C" = not_authorized THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = not_authorized, DETAIL = '', HINT = '';
    ELSIF failure_state = '23P01' AND failure_constraint COLLATE pg_catalog."C" = exclusion_name
          AND failure_schema = 'dayu_platform' AND failure_table = 'model_pricing_snapshots' THEN
        RAISE EXCEPTION USING ERRCODE = '23P01', MESSAGE = 'O18_PRICING_WINDOW_CONFLICT',
            CONSTRAINT = exclusion_name, SCHEMA = 'dayu_platform', TABLE = 'model_pricing_snapshots',
            DETAIL = '', HINT = '';
    ELSE
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'O18_PRICING_REPOSITORY_FAILURE', DETAIL = '', HINT = '';
    END IF;
END;
$seal$;

ALTER FUNCTION dayu_platform._encode_staged_o18_configured_pricing_v1(dayu_platform.model_pricing_snapshots, text)
    OWNER TO dayu_staged_o18_owner;
ALTER FUNCTION dayu_platform.seal_model_pricing_snapshot_v1(uuid, uuid, bigint, bytea, bytea)
    OWNER TO dayu_staged_o18_owner;
REVOKE ALL ON FUNCTION dayu_platform._encode_staged_o18_configured_pricing_v1(dayu_platform.model_pricing_snapshots, text),
    dayu_platform.seal_model_pricing_snapshot_v1(uuid, uuid, bigint, bytea, bytea)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit;
GRANT EXECUTE ON FUNCTION dayu_platform.seal_model_pricing_snapshot_v1(uuid, uuid, bigint, bytea, bytea)
    TO dayu_staged_o18_executor;

-- 任何外部默认函数授权、成员关系或原 ACL 泄漏都令外层安装事务整体回滚。
DO $installed$
DECLARE
    owner_role oid := 'dayu_staged_o18_owner'::pg_catalog.regrole;
    executor_role oid := 'dayu_staged_o18_executor'::pg_catalog.regrole;
    q24 oid := 'dayu_platform.provider_billing_accounts'::pg_catalog.regclass;
    q25 oid := 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass;
    installed_o18 oid := 'dayu_platform.seal_model_pricing_snapshot_v1(uuid,uuid,bigint,bytea,bytea)'::pg_catalog.regprocedure;
    encoder oid := 'dayu_platform._encode_staged_o18_configured_pricing_v1(dayu_platform.model_pricing_snapshots,text)'::pg_catalog.regprocedure;
BEGIN
    IF EXISTS (
        SELECT FROM pg_catalog.pg_auth_members
        WHERE roleid IN (owner_role, executor_role) OR member IN (owner_role, executor_role)
    ) OR EXISTS (
        SELECT FROM pg_catalog.pg_proc p
        CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) a
        WHERE p.oid IN (installed_o18, encoder)
          AND a.grantee <> owner_role
          AND (p.oid = installed_o18 AND a.grantee = executor_role AND a.privilege_type = 'EXECUTE'
               AND NOT a.is_grantable) IS NOT TRUE
    ) OR NOT pg_catalog.has_function_privilege(executor_role, installed_o18, 'EXECUTE')
      OR pg_catalog.has_schema_privilege(executor_role, 'dayu_platform', 'CREATE')
      OR pg_catalog.has_schema_privilege(owner_role, 'dayu_platform', 'CREATE')
      OR EXISTS (
          SELECT FROM (VALUES (q24), (q25)) target(rel)
          WHERE pg_catalog.has_any_column_privilege(executor_role, target.rel, 'SELECT,INSERT,UPDATE,REFERENCES')
             OR pg_catalog.has_table_privilege(executor_role, target.rel, 'DELETE,TRUNCATE,TRIGGER')
      )
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'STAGED_O18_INSTALL_PRIVILEGES_INVALID';
    END IF;
END;
$installed$;
