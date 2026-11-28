-- PRIMARY HOLD and BOUND staged owners. Execute before the bridge in one admin transaction.
DO $predecessors$
DECLARE
    admin_oid oid := current_user::pg_catalog.regrole::oid;
    guard_owner oid := pg_catalog.to_regrole('dayu_platform_function_owner');
    original_path text := pg_catalog.current_setting('search_path');
    invalid constant text := 'PRIMARY_HOLD_BIND_INSTALL_PREDECESSOR_INVALID';
    expected record;
BEGIN
    IF (current_user = session_user
        AND EXISTS (SELECT FROM pg_catalog.pg_roles r WHERE r.oid = admin_oid AND r.rolsuper)
        AND EXISTS (
            SELECT FROM pg_catalog.pg_roles r WHERE r.oid = guard_owner AND NOT
                (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls
                 OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication))
        AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE guard_owner IN (m.roleid, m.member))
        AND pg_catalog.current_setting('server_version_num') = '160014'
        AND pg_catalog.current_setting('server_encoding') = 'UTF8'
        AND pg_catalog.current_setting('session_replication_role') = 'origin'
        AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
        AND pg_catalog.current_setting('transaction_read_only') = 'off'
        AND pg_catalog.pg_my_temp_schema() = 0
        AND NOT EXISTS (
            SELECT FROM pg_catalog.pg_roles
            WHERE rolname IN (
                'dayu_staged_primary_bind_executor', 'dayu_staged_primary_parent_reader',
                'dayu_staged_primary_budget_owner', 'dayu_staged_primary_invocation_owner'))
        AND NOT EXISTS (
            SELECT FROM pg_catalog.pg_proc p
            WHERE p.pronamespace = 'dayu_platform'::pg_catalog.regnamespace AND p.proname IN (
                '_lock_staged_primary_bind_parents_v1', '_lock_staged_primary_budget_v1',
                '_lock_staged_primary_invocation_v1', 'admit_model_budget_v1', 'bind_agent_invocation_v1'))
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    LOCK TABLE
        dayu_platform.quant_experiment_units, dayu_platform.provider_billing_accounts,
        dayu_platform.model_pricing_snapshots, dayu_platform.model_budget_accounts,
        dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects,
        dayu_platform.agent_research_invocations, dayu_platform.agent_research_invocation_events
        IN ACCESS EXCLUSIVE MODE;
    PERFORM pg_catalog.set_config('search_path', 'pg_catalog, pg_temp', true);

    -- Original roles are part of the same security boundary as the new stage grants.
    -- Normalize names and deparsed expressions under the fixed path and byte-order sort.
    IF EXISTS (
        WITH guarded AS (
            SELECT c.*
            FROM pg_catalog.pg_class c
            WHERE c.relnamespace = 'dayu_platform'::pg_catalog.regnamespace
              AND c.relname IN (
                  'quant_experiment_units', 'provider_billing_accounts', 'model_pricing_snapshots',
                  'model_budget_accounts', 'model_budget_reservations', 'model_budget_effects',
                  'agent_research_invocations', 'agent_research_invocation_events')
        ), facts AS (
            SELECT 'relation_acl' AS kind, pg_catalog.jsonb_build_array(
                c.relname::text, pg_catalog.pg_get_userbyid(c.relowner)::text, c.relrowsecurity, c.relforcerowsecurity,
                CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(acl.grantee)::text END,
                pg_catalog.pg_get_userbyid(acl.grantor)::text, acl.privilege_type, acl.is_grantable) AS item
            FROM guarded c
            CROSS JOIN LATERAL pg_catalog.aclexplode(
                COALESCE(c.relacl, pg_catalog.acldefault('r', c.relowner))) acl
            UNION ALL
            SELECT 'column_acl', pg_catalog.jsonb_build_array(
                c.relname::text, a.attname::text,
                CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_catalog.pg_get_userbyid(acl.grantee)::text END,
                pg_catalog.pg_get_userbyid(acl.grantor)::text, acl.privilege_type, acl.is_grantable)
            FROM guarded c
            JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
            CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) acl
            WHERE a.attnum > 0 AND NOT a.attisdropped
            UNION ALL
            SELECT 'policy', pg_catalog.jsonb_build_array(
                c.relname::text, p.polname::text, p.polcmd::text, p.polpermissive,
                ARRAY(
                    SELECT role_names.role_name
                    FROM pg_catalog.unnest(p.polroles) member(role_id)
                    CROSS JOIN LATERAL (VALUES (
                        CASE WHEN member.role_id = 0 THEN 'PUBLIC'
                        ELSE pg_catalog.pg_get_userbyid(member.role_id)::text END
                    )) role_names(role_name)
                    ORDER BY role_names.role_name COLLATE pg_catalog."C"),
                pg_catalog.pg_get_expr(p.polqual, p.polrelid, false),
                pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid, false))
            FROM guarded c
            JOIN pg_catalog.pg_policy p ON p.polrelid = c.oid
            UNION ALL
            SELECT 'ri_triggers', pg_catalog.jsonb_build_array(
                child.relname::text,f.conname::text,parent_ns.nspname::text,parent.relname::text,
                target_ns.nspname::text,target.relname::text,proc_ns.nspname::text,p.proname::text,
                t.tgtype,t.tgenabled::text,t.tgisinternal,t.tgdeferrable,t.tginitdeferred,
                t.tgparentid=0,t.tgconstrindid=f.conindid,t.tgnargs,t.tgattr::text,
                t.tgqual IS NULL,t.tgoldtable IS NULL,t.tgnewtable IS NULL,
                CASE WHEN t.tgconstrrelid=f.conrelid THEN 'child' WHEN t.tgconstrrelid=f.confrelid THEN 'parent' ELSE 'other' END)
            FROM guarded child JOIN pg_catalog.pg_constraint f ON f.conrelid=child.oid AND f.contype='f'
            JOIN pg_catalog.pg_class parent ON parent.oid=f.confrelid
            JOIN pg_catalog.pg_namespace parent_ns ON parent_ns.oid=parent.relnamespace
            JOIN pg_catalog.pg_trigger t ON t.tgconstraint=f.oid
            JOIN pg_catalog.pg_class target ON target.oid=t.tgrelid
            JOIN pg_catalog.pg_namespace target_ns ON target_ns.oid=target.relnamespace
            JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
            JOIN pg_catalog.pg_namespace proc_ns ON proc_ns.oid=p.pronamespace
        ), pinned(kind, row_count, digest) AS (VALUES
            -- Exact original composition before any staged grant or policy.
            ('relation_acl', 78, '3f55824de9dd194c20218d32a37269a06d4b4c951638ef08ddcd8b054d23cb02'),
            ('column_acl', 203, 'ec1612d2949f0986576ee0b03b8371684e77eb67e763f78b631be922c7366f23'),
            ('policy', 12, '807df3b6262cde0ab7a1f9b5b6387200ddba439708d9ed5518b57b2873e20a83'),
            ('ri_triggers', 112, '2fdfbcf84d00dd9466fd39f284a6c9816621166aa7db9e17846e758cb9d0a8f8')
        ), actual AS (
            SELECT kind, pg_catalog.count(*) AS row_count, pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
                pg_catalog.jsonb_agg(item ORDER BY item::text COLLATE pg_catalog."C")::text, 'UTF8')), 'hex') AS digest
            FROM facts
            GROUP BY kind
        )
        SELECT FROM pinned p LEFT JOIN actual a USING (kind)
        WHERE (p.row_count, p.digest COLLATE pg_catalog."C")
              IS DISTINCT FROM (a.row_count, a.digest COLLATE pg_catalog."C")
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    FOR expected IN SELECT * FROM (VALUES

        ('dayu_platform.quant_experiment_units'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'experiment_id:uuid:required', 'experiment_version:bigint:required',
            'experiment_config_sha256:character(64):required', 'decision_batch_id:uuid:required',
            'decision_batch_version:bigint:required', 'decision_batch_sha256:character(64):required',
            'unit_id:uuid:required', 'unit_version:bigint:required', 'unit_sha256:character(64):required',
            'candidate_id:uuid:required', 'security_id:uuid:required', 'input_snapshot_id:uuid:required',
            'input_snapshot_version:bigint:required', 'input_snapshot_sha256:character(64):required',
            'valuation_snapshot_id:uuid:required', 'valuation_snapshot_version:bigint:required',
            'valuation_snapshot_sha256:character(64):required', 'market_event_snapshot_id:uuid:required',
            'market_event_snapshot_version:bigint:required',
            'market_event_snapshot_sha256:character(64):required', 'evidence_bundle_id:uuid:required',
            'evidence_bundle_version:bigint:required', 'evidence_bundle_sha256:character(64):required',
            'policy_snapshot_id:uuid:required', 'policy_snapshot_version:bigint:required',
            'policy_snapshot_sha256:character(64):required', 'unit_ordinal:integer:required',
            'horizon_id:character varying(48):required', 'unit_state:character varying(16):required',
            'eligibility_result:character varying(12):nullable', 'ineligible_reason:character varying(48):nullable', 'eligibility_policy_version:bigint:nullable',
            'eligibility_policy_sha256:character(64):nullable',
            'eligibility_input_sha256:character(64):nullable', 'eligibility_receipt_id:uuid:nullable',
            'eligibility_receipt_version:bigint:nullable',
            'eligibility_receipt_sha256:character(64):nullable', 'last_transition_source_kind:character varying(32):required', 'transition_source_manifest_sha256:character(64):required',
            'row_version:bigint:required', 'created_at:timestamp with time zone:required',
            'evaluated_at:timestamp with time zone:nullable'
        ]),
        ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'provider_billing_account_id:uuid:required',
            'provider_account_version:bigint:required', 'provider_account_digest:character(64):required',
            'route_digest:character(64):required', 'provider_code:character varying(32):required',
            'credential_owner_digest:character(64):required', 'state:character varying(12):required',
            'row_version:bigint:required', 'created_at:timestamp with time zone:required'
        ]),
        ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass, ARRAY[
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
            'effective_from:timestamp with time zone:required', 'effective_until:timestamp with time zone:required', 'config_source_sha256:character(64):required', 'state:character varying(8):required', 'row_version:bigint:required', 'created_at:timestamp with time zone:required', 'sealed_at:timestamp with time zone:nullable'
        ]),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'budget_account_id:uuid:required',
            'budget_account_version:bigint:required', 'period_start:timestamp with time zone:required',
            'period_end:timestamp with time zone:required', 'currency:character(3):required',
            'budget_policy_sha256:character(64):required', 'provider_billing_account_id:uuid:required',
            'provider_account_version:bigint:required', 'provider_account_digest:character(64):required',
            'route_digest:character(64):required', 'currency_minor_exponent:smallint:required',
            'limit_minor:numeric(38,0):required', 'terminal_charged_minor:numeric(38,0):required',
            'applied_adjustment_minor:numeric(38,0):required',
            'effective_committed_minor:numeric(38,0):required', 'open_hold_minor:numeric(38,0):required',
            'state:character varying(12):required', 'freeze_reason:character varying(64):nullable',
            'row_version:bigint:required', 'created_at:timestamp with time zone:required'
        ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'budget_account_id:uuid:required',
            'budget_account_version:bigint:required', 'period_start:timestamp with time zone:required',
            'period_end:timestamp with time zone:required', 'currency:character(3):required',
            'budget_policy_sha256:character(64):required', 'reservation_id:uuid:required',
            'reservation_fingerprint:character(64):required', 'budget_subject_id:uuid:required',
            'budget_subject_version:bigint:required', 'budget_subject_sha256:character(64):required',
            'max_hold_minor:numeric(38,0):required', 'charged_minor:numeric(38,0):required',
            'released_minor:numeric(38,0):required', 'state:character varying(24):required',
            'row_version:bigint:required', 'created_at:timestamp with time zone:required',
            'settled_at:timestamp with time zone:nullable'
        ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'budget_account_id:uuid:required',
            'budget_account_version:bigint:required', 'period_start:timestamp with time zone:required',
            'period_end:timestamp with time zone:required', 'currency:character(3):required',
            'budget_policy_sha256:character(64):required', 'reservation_id:uuid:required',
            'reservation_fingerprint:character(64):required', 'budget_subject_id:uuid:required',
            'budget_subject_version:bigint:required', 'budget_subject_sha256:character(64):required',
            'effect_ordinal:integer:required', 'effect_kind:character varying(32):required',
            'amount_minor:numeric(38,0):required', 'effect_fingerprint:character(64):required',
            'resolution_experiment_id:uuid:nullable', 'resolution_experiment_version:bigint:nullable',
            'resolution_experiment_config_sha256:character(64):nullable',
            'resolution_invocation_id:uuid:nullable', 'resolution_invocation_version:bigint:nullable',
            'resolution_intent_sha256:character(64):nullable', 'cost_resolution_id:uuid:nullable',
            'cost_resolution_version:bigint:nullable', 'cost_resolution_sha256:character(64):nullable',
            'created_at:timestamp with time zone:required'
        ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'experiment_id:uuid:required', 'experiment_version:bigint:required',
            'experiment_config_sha256:character(64):required', 'decision_batch_id:uuid:required',
            'decision_batch_version:bigint:required', 'decision_batch_sha256:character(64):required',
            'unit_id:uuid:required', 'unit_version:bigint:required', 'unit_sha256:character(64):required',
            'candidate_id:uuid:required', 'security_id:uuid:required', 'evidence_bundle_id:uuid:required',
            'evidence_bundle_version:bigint:required', 'evidence_bundle_sha256:character(64):required',
            'invocation_id:uuid:required', 'invocation_version:bigint:required',
            'intent_sha256:character(64):required', 'role:character varying(16):required',
            'job_run_id:uuid:required', 'correlation_id:uuid:required',
            'reserved_host_run_id:text:required', 'original_invocation_attempt_id:uuid:required',
            'original_invocation_attempt_fence:bigint:required',
            'original_invocation_attempt_token_sha256:character(64):required',
            'send_authority_id:uuid:nullable', 'send_authority_fence:bigint:nullable',
            'send_authority_issued_at:timestamp with time zone:nullable',
            'send_authority_expires_at:timestamp with time zone:nullable',
            'send_authority_request_fingerprint:character(64):nullable',
            'send_authority_fingerprint:character(64):nullable',
            'authority_sink_key_sha256:character(64):nullable', 'start_dispatch_version:bigint:nullable',
            'model_policy_version:bigint:required', 'pricing_snapshot_id:uuid:required',
            'pricing_snapshot_version:bigint:required', 'pricing_snapshot_sha256:character(64):required',
            'provider_billing_account_id:uuid:required', 'provider_account_version:bigint:required',
            'provider_account_digest:character(64):required', 'route_digest:character(64):required',
            'logical_model:character varying(96):required', 'physical_model:character varying(96):required',
            'budget_account_id:uuid:required', 'budget_account_version:bigint:required',
            'period_start:timestamp with time zone:required', 'period_end:timestamp with time zone:required', 'currency:character(3):required', 'budget_policy_sha256:character(64):required',
            'reservation_id:uuid:required', 'reservation_fingerprint:character(64):required',
            'budget_subject_id:uuid:required', 'budget_subject_version:bigint:required',
            'budget_subject_sha256:character(64):required', 'sink_key_sha256:character(64):required',
            'binding_fingerprint:character(64):required', 'state:character varying(32):required',
            'row_version:bigint:required', 'created_at:timestamp with time zone:required'
        ]),
        ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass, ARRAY[
            'tenant_id:uuid:required', 'invocation_id:uuid:required', 'invocation_version:bigint:required',
            'intent_sha256:character(64):required', 'event_ordinal:bigint:required', 'event_kind:character varying(32):required', 'event_bytes:bytea:required', 'event_sha256:character(64):required',
            'occurred_at:timestamp with time zone:required'
        ])

    ) wanted(rel, columns)
    LOOP
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_class c
            WHERE c.oid = expected.rel AND c.relowner = admin_oid AND c.relkind = 'r'
              AND c.relrowsecurity AND c.relforcerowsecurity AND NOT c.relispartition
              AND NOT EXISTS (SELECT FROM pg_catalog.pg_inherits i WHERE c.oid IN (i.inhparent, i.inhrelid))
              AND NOT EXISTS (SELECT FROM pg_catalog.pg_rewrite w WHERE w.ev_class = c.oid)
              AND NOT EXISTS (SELECT FROM pg_catalog.pg_policy p WHERE p.polrelid = c.oid AND 0 = ANY(p.polroles))
              AND NOT EXISTS (
                  SELECT FROM pg_catalog.aclexplode(
                      COALESCE(c.relacl, pg_catalog.acldefault('r', c.relowner))) acl WHERE acl.grantee = 0)
              AND NOT EXISTS (
                  SELECT FROM pg_catalog.pg_attribute a
                  CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) acl
                  WHERE a.attrelid = c.oid AND a.attnum > 0 AND acl.grantee = 0)
        ) OR (
            SELECT pg_catalog.array_agg(
                a.attname::text || ':' || pg_catalog.format_type(a.atttypid, a.atttypmod)
                || CASE WHEN a.attnotnull THEN ':required' ELSE ':nullable' END ORDER BY a.attnum)
            FROM pg_catalog.pg_attribute a
            WHERE a.attrelid = expected.rel AND a.attnum > 0
        ) IS DISTINCT FROM expected.columns OR EXISTS (
            SELECT FROM pg_catalog.pg_attribute a
            WHERE a.attrelid = expected.rel AND a.attnum > 0
              AND (a.attisdropped OR a.attgenerated <> '' OR a.attidentity <> ''
                   OR (a.atthasdef AND expected.rel IN (
                         'dayu_platform.model_budget_reservations'::pg_catalog.regclass,
                         'dayu_platform.model_budget_effects'::pg_catalog.regclass,
                         'dayu_platform.agent_research_invocations'::pg_catalog.regclass,
                         'dayu_platform.agent_research_invocation_events'::pg_catalog.regclass)))
        ) THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;

    FOR expected IN SELECT * FROM (VALUES

        ('dayu_platform.quant_experiment_units'::pg_catalog.regclass, 'tr_q012_parent_phase_v1',
         'guard_q012_parent_phase_v1()', 7, 'O', '69f6fe8b1931d05e64bb908fb3ca19088bd681211f05817e0a78aa25b4786e58'),
        ('dayu_platform.quant_experiment_units'::pg_catalog.regclass, 'tr_q012_storage_v1',
         'guard_q012_storage_v1()', 27, 'O', '921cd44c7069ed2f640f45bd752eb849ea67b687b12c4a8148bc63df5150eed8'),
        ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass, 'tr_q024_storage_v1',
         'guard_q024_storage_v1()', 27, 'O', 'd5edc0728c41cbe9cb173b3b5aecd1e34a39f16098701f431df7ae23e24a4347'),
        ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass, 'tr_q025_storage_v1',
         'guard_q025_storage_v1()', 27, 'A', 'fd57655ebc6807c2b8fc240de1eee396f05dbdb5310b7ce0eb0acb1dde4675e7'),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass, 'tr_q026_storage_v1',
         'guard_q026_storage_v1()', 27, 'A', 'dae79f2605d7527633b7737d66f28116fe71fec167cedda12de1a20d352c7b6f'),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass, 'ct_q026_transition_evidence_exact',
         'guard_q026_transition_evidence_v1()', 17, 'A', '2afc0db51fd3027c0c429f5e7188caca7b579a15acf391d959ae41b4bbca431b'),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass, 'tr_q027_storage_v1',
         'guard_q027_storage_v1()', 27, 'A', '001f8db533d9b8796e544ba70e1e66e8a233f892b1cff4aab68614414c87194e'),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass, 'tr_q028_storage_v1',
         'guard_q028_storage_v1()', 27, 'A', '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152'),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'tr_q029_storage_v1',
         'guard_q029_storage_v1()', 27, 'A', 'c1d3a3529c9341a53de788058eadd1eb709c12ed4a348080c95206d88e46508c'),
        ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass, 'tr_q030_storage_v1',
         'guard_q030_storage_v1()', 27, 'A', '647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152')

    ) wanted(rel, trigger_name, signature, trigger_type, enabled, body_sha)
    LOOP
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid = t.tgfoid
            WHERE (t.tgrelid, t.tgname) = (expected.rel, expected.trigger_name)
              AND t.tgenabled::text = expected.enabled AND t.tgtype = expected.trigger_type
              AND t.tgparentid = 0 AND t.tgconstraint = 0 AND t.tgnargs = 0
              AND t.tgqual IS NULL AND t.tgattr::text = '' AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL
              AND NOT (t.tgisinternal OR t.tgdeferrable OR t.tginitdeferred)
              AND t.tgfoid = pg_catalog.to_regprocedure('dayu_platform.' || expected.signature)
              AND p.proowner = guard_owner AND p.prorettype = 'pg_catalog.trigger'::pg_catalog.regtype
              AND p.prokind = 'f' AND p.prosecdef AND p.provolatile = 'v' AND p.proparallel = 'u'
              AND p.prolang = (SELECT oid FROM pg_catalog.pg_language WHERE lanname = 'plpgsql')
              AND NOT (p.proisstrict OR p.proretset OR p.proleakproof)
              AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform', 'row_security=on']
              AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex')
                  = expected.body_sha
              AND NOT EXISTS (
                  SELECT FROM pg_catalog.aclexplode(
                      COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) a WHERE a.grantee <> p.proowner)
        ) OR (
            SELECT pg_catalog.count(*) FROM pg_catalog.pg_trigger t
            WHERE t.tgrelid = expected.rel AND NOT t.tgisinternal
        ) <> (CASE WHEN expected.rel IN ('dayu_platform.quant_experiment_units'::pg_catalog.regclass,
                                         'dayu_platform.model_budget_accounts'::pg_catalog.regclass) THEN 2 ELSE 1 END)
        THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;

    -- Source-ordered FK projections. DEFERRABLE and NOT VALID do not satisfy the producer contract.
    FOR expected IN SELECT * FROM (VALUES

        ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass, 'fk_model_pricing_snapshot_billing_account_exact',
         'dayu_platform.provider_billing_accounts'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'provider_billing_account_id', 'provider_account_version',
             'provider_account_digest', 'route_digest'
         ], ARRAY[
             'tenant_id', 'provider_billing_account_id', 'provider_account_version',
             'provider_account_digest', 'route_digest'
         ]),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass, 'fk_budget_account_billing',
         'dayu_platform.provider_billing_accounts'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'provider_billing_account_id', 'provider_account_version',
             'provider_account_digest', 'route_digest'
         ], ARRAY[
             'tenant_id', 'provider_billing_account_id', 'provider_account_version',
             'provider_account_digest', 'route_digest'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass, 'fk_budget_reservation_account',
         'dayu_platform.model_budget_accounts'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256'
         ], ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256'
         ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass, 'fk_budget_effect_reservation_subject',
         'dayu_platform.model_budget_reservations'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256'
         ], ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'fk_invocation_original_correlation',
         'dayu_platform.agent_run_correlations'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'job_run_id', 'correlation_id', 'reserved_host_run_id',
             'original_invocation_attempt_id', 'original_invocation_attempt_fence',
             'original_invocation_attempt_token_sha256'
         ], ARRAY[
             'tenant_id', 'job_run_id', 'id', 'reserved_host_run_id', 'original_invocation_attempt_id',
             'original_invocation_attempt_fence', 'original_invocation_attempt_token_sha256'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'fk_invocation_unit_evidence',
         'dayu_platform.quant_experiment_units'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'experiment_id', 'experiment_version', 'experiment_config_sha256',
             'decision_batch_id', 'decision_batch_version', 'decision_batch_sha256', 'unit_id',
             'unit_version', 'unit_sha256', 'candidate_id', 'security_id', 'evidence_bundle_id',
             'evidence_bundle_version', 'evidence_bundle_sha256'
         ], ARRAY[
             'tenant_id', 'experiment_id', 'experiment_version', 'experiment_config_sha256',
             'decision_batch_id', 'decision_batch_version', 'decision_batch_sha256', 'unit_id',
             'unit_version', 'unit_sha256', 'candidate_id', 'security_id', 'evidence_bundle_id',
             'evidence_bundle_version', 'evidence_bundle_sha256'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'fk_invocation_pricing_billing_scope',
         'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'pricing_snapshot_id', 'pricing_snapshot_version', 'pricing_snapshot_sha256',
             'provider_billing_account_id', 'provider_account_version', 'provider_account_digest',
             'route_digest', 'logical_model', 'physical_model'
         ], ARRAY[
             'tenant_id', 'pricing_snapshot_id', 'pricing_snapshot_version', 'pricing_snapshot_sha256',
             'provider_billing_account_id', 'provider_account_version', 'provider_account_digest',
             'route_digest', 'logical_model', 'physical_model'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'fk_invocation_budget_subject',
         'dayu_platform.model_budget_reservations'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256'
         ], ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256'
         ]),
        ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass, 'fk_invocation_event_parent',
         'dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'f', ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version', 'intent_sha256'
         ], ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version', 'intent_sha256'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'fk_invocation_issued_correlation',
         'dayu_platform.agent_run_correlations'::pg_catalog.regclass, 's', ARRAY[
             'tenant_id', 'job_run_id', 'correlation_id', 'reserved_host_run_id',
             'original_invocation_attempt_id', 'original_invocation_attempt_fence',
             'original_invocation_attempt_token_sha256', 'send_authority_id', 'send_authority_fence',
             'send_authority_issued_at', 'send_authority_expires_at', 'send_authority_request_fingerprint',
             'send_authority_fingerprint', 'authority_sink_key_sha256', 'start_dispatch_version'
         ], ARRAY[
             'tenant_id', 'job_run_id', 'id', 'reserved_host_run_id', 'original_invocation_attempt_id',
             'original_invocation_attempt_fence', 'original_invocation_attempt_token_sha256',
             'send_authority_id', 'send_authority_fence', 'send_authority_issued_at',
             'send_authority_expires_at', 'send_authority_request_fingerprint',
             'send_authority_fingerprint', 'sink_key_sha256', 'start_dispatch_version'
         ])

    ) wanted(rel, name, parent, match_mode, child_columns, parent_columns)
    LOOP
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_constraint c
            WHERE c.conrelid = expected.rel AND c.conname = expected.name AND c.confrelid = expected.parent
              AND c.contype = 'f' AND c.convalidated AND NOT (c.condeferrable OR c.condeferred)
              AND c.confmatchtype::text = expected.match_mode AND c.confupdtype = 'a' AND c.confdeltype = 'r'
              AND (
                  SELECT pg_catalog.array_agg(a.attname::text ORDER BY k.position)
                  FROM pg_catalog.unnest(c.conkey) WITH ORDINALITY k(attnum, position)
                  JOIN pg_catalog.pg_attribute a ON (a.attrelid, a.attnum) = (c.conrelid, k.attnum)
              ) = expected.child_columns
              AND (
                  SELECT pg_catalog.array_agg(a.attname::text ORDER BY k.position)
                  FROM pg_catalog.unnest(c.confkey) WITH ORDINALITY k(attnum, position)
                  JOIN pg_catalog.pg_attribute a ON (a.attrelid, a.attnum) = (c.confrelid, k.attnum)
              ) = expected.parent_columns
        ) THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;


    FOR expected IN SELECT * FROM (VALUES
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass,
         'pk_model_budget_accounts', 'p', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version'
         ]),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass,
         'uq_budget_account_exact', 'u', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'pk_model_budget_reservations', 'p', ARRAY[
             'tenant_id', 'reservation_id'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'uq_mbr_exact', 'u', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'uq_mbr_subject_exact', 'u', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'uq_q27_budget_subject', 'u', ARRAY[
             'tenant_id', 'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256'
         ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
         'pk_model_budget_effects', 'p', ARRAY[
             'tenant_id', 'reservation_id', 'effect_ordinal'
         ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
         'uq_q28_effect_subject', 'u', ARRAY[
             'tenant_id', 'budget_subject_id', 'budget_subject_version', 'effect_ordinal',
             'effect_fingerprint'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
         'pk_agent_research_invocations', 'p', ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
         'uq_invocation_exact', 'u', ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version', 'intent_sha256'
         ]),
        ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass,
         'pk_agent_research_invocation_events', 'p', ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version', 'event_ordinal'
         ])
    ) wanted(rel, name, kind, columns)
    LOOP
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_constraint c
            JOIN pg_catalog.pg_index i ON (i.indexrelid, i.indrelid) = (c.conindid, c.conrelid)
            JOIN pg_catalog.pg_class x ON x.oid = i.indexrelid
            JOIN pg_catalog.pg_am a ON a.oid = x.relam
            WHERE c.conrelid = expected.rel AND c.conname = expected.name AND c.contype::text = expected.kind
              AND c.convalidated AND NOT (c.condeferrable OR c.condeferred)
              AND x.relname = c.conname AND a.amname = 'btree' AND i.indisunique
              AND i.indimmediate AND i.indisvalid AND i.indisready AND i.indislive
              AND i.indpred IS NULL AND i.indexprs IS NULL AND NOT i.indnullsnotdistinct
              AND i.indnkeyatts = pg_catalog.cardinality(expected.columns) AND i.indnatts = i.indnkeyatts
              AND (
                  SELECT pg_catalog.array_agg(att.attname::text ORDER BY k.position)
                  FROM pg_catalog.unnest(i.indkey) WITH ORDINALITY k(attnum, position)
                  JOIN pg_catalog.pg_attribute att ON (att.attrelid, att.attnum) = (c.conrelid, k.attnum)
              ) = expected.columns
              AND (
                  SELECT pg_catalog.array_agg(att.attname::text ORDER BY k.position)
                  FROM pg_catalog.unnest(c.conkey) WITH ORDINALITY k(attnum, position)
                  JOIN pg_catalog.pg_attribute att ON (att.attrelid, att.attnum) = (c.conrelid, k.attnum)
              ) = expected.columns
        ) THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;

    FOR expected IN SELECT * FROM (VALUES
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass, 'uq_primary_invocation_per_unit',
         ARRAY['tenant_id', 'experiment_id', 'experiment_version', 'experiment_config_sha256',
               'decision_batch_id', 'decision_batch_version', 'decision_batch_sha256',
               'unit_id', 'unit_version', 'unit_sha256', 'candidate_id', 'security_id'],
         $predicate$role='PRIMARY'$predicate$),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass, 'uq_mbe_one_terminal',
         ARRAY['tenant_id', 'reservation_id'],
         $predicate$effect_kind=ANYARRAY['NO_SEND_RELEASED','ESTIMATE_CHARGED','MAX_CHARGED']$predicate$)
    ) wanted(rel, name, columns, predicate)
    LOOP
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_index i
            JOIN pg_catalog.pg_class x ON x.oid = i.indexrelid
            JOIN pg_catalog.pg_am a ON a.oid = x.relam
            WHERE i.indrelid = expected.rel AND x.relname = expected.name AND a.amname = 'btree'
              AND i.indisunique AND i.indimmediate AND i.indisvalid AND i.indisready AND i.indislive
              AND i.indexprs IS NULL AND i.indpred IS NOT NULL AND NOT i.indnullsnotdistinct
              AND i.indnkeyatts = pg_catalog.cardinality(expected.columns) AND i.indnatts = i.indnkeyatts
              AND (
                  SELECT pg_catalog.array_agg(att.attname::text ORDER BY k.position)
                  FROM pg_catalog.unnest(i.indkey) WITH ORDINALITY k(attnum, position)
                  JOIN pg_catalog.pg_attribute att ON (att.attrelid, att.attnum) = (i.indrelid, k.attnum)
              ) = expected.columns
              AND pg_catalog.regexp_replace(pg_catalog.regexp_replace(
                  pg_catalog.pg_get_expr(i.indpred, i.indrelid, false),
                  '::(character varying|text)(\[\])?', '', 'g'), '[[:space:]()]', '', 'g') = expected.predicate
        ) THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT FROM pg_catalog.pg_constraint c
        JOIN pg_catalog.pg_index i ON (i.indexrelid, i.indrelid) = (c.conindid, c.conrelid)
        JOIN pg_catalog.pg_class x ON x.oid = i.indexrelid
        JOIN pg_catalog.pg_am a ON a.oid = x.relam
        WHERE c.conrelid = 'dayu_platform.model_budget_accounts'::pg_catalog.regclass
          AND c.conname = 'ex_model_budget_accounts_period' AND x.relname = c.conname
          AND c.contype = 'x' AND c.convalidated AND NOT (c.condeferrable OR c.condeferred)
          AND a.amname = 'gist' AND i.indisexclusion AND i.indimmediate AND i.indisvalid
          AND i.indisready AND i.indislive AND i.indnatts = 3 AND i.indnkeyatts = 3
          AND (SELECT pg_catalog.array_agg(att.attname::text ORDER BY k.position)
               FROM pg_catalog.unnest(i.indkey) WITH ORDINALITY k(attnum, position)
               LEFT JOIN pg_catalog.pg_attribute att ON (att.attrelid, att.attnum) = (i.indrelid, k.attnum))
              = ARRAY['tenant_id', 'budget_account_id', NULL::text]
          AND (SELECT pg_catalog.array_agg(o.oprname::text ORDER BY k.position)
               FROM pg_catalog.unnest(c.conexclop) WITH ORDINALITY k(opid, position)
               JOIN pg_catalog.pg_operator o ON o.oid = k.opid
               WHERE o.oprnamespace = 'pg_catalog'::pg_catalog.regnamespace) = ARRAY['=', '=', '&&']
          AND pg_catalog.regexp_replace(
              pg_catalog.pg_get_indexdef(i.indexrelid, 3, false), '[[:space:]]', '', 'g')
              = 'tstzrange(period_start,period_end,''[)''::text)'
          AND pg_catalog.regexp_replace(pg_catalog.regexp_replace(
              pg_catalog.pg_get_expr(i.indpred, i.indrelid, false),
              '::(character varying|text)(\[\])?', '', 'g'), '[[:space:]()]', '', 'g')
              = $predicate$state=ANYARRAY['ACTIVE','FROZEN','CLOSED']$predicate$
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    -- Verify native exclusion and partial uniqueness instead of reasoning from their names.
    IF NOT EXISTS (
        SELECT FROM pg_catalog.pg_constraint c
        JOIN pg_catalog.pg_index i ON i.indexrelid = c.conindid AND i.indrelid = c.conrelid
        JOIN pg_catalog.pg_class x ON x.oid = i.indexrelid
        JOIN pg_catalog.pg_am a ON a.oid = x.relam
        WHERE c.conrelid = 'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass
          AND c.conname = 'ex_model_pricing_snapshots_effective' AND x.relname = c.conname
          AND c.contype = 'x' AND c.convalidated AND NOT c.condeferrable AND NOT c.condeferred
          AND a.amname = 'gist' AND i.indisexclusion AND i.indimmediate AND i.indisvalid AND i.indisready AND i.indislive
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
              pg_catalog.pg_get_constraintdef(c.oid, false), 'UTF8')), 'hex')
              = 'f30f4ce7abd094bcf4b167fa29c8775b1b684fba896ea1cf75547ff993cc81db'
    ) OR NOT EXISTS (
        SELECT FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class x ON x.oid = i.indexrelid
        JOIN pg_catalog.pg_am a ON a.oid = x.relam
        WHERE i.indrelid = 'dayu_platform.provider_billing_accounts'::pg_catalog.regclass
          AND x.relname = 'uq_q24_active_provider_route' AND a.amname = 'btree' AND i.indpred IS NOT NULL
          AND i.indisunique AND i.indimmediate AND i.indisvalid AND i.indisready AND i.indislive
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
              pg_catalog.pg_get_indexdef(i.indexrelid, 0, false), 'UTF8')), 'hex')
              = '7d88fe78b0274367ae19575b57b0bc404accb8763a29358502186898df810ec0'
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;

    PERFORM pg_catalog.set_config('search_path', original_path, true);
END;
$predecessors$;

CREATE ROLE dayu_staged_primary_bind_executor
    NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION CONNECTION LIMIT -1;

CREATE ROLE dayu_staged_primary_parent_reader
    NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION CONNECTION LIMIT -1;

CREATE ROLE dayu_staged_primary_budget_owner
    NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION CONNECTION LIMIT -1;

CREATE ROLE dayu_staged_primary_invocation_owner
    NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION CONNECTION LIMIT -1;

GRANT USAGE ON SCHEMA dayu_platform TO
    dayu_staged_primary_bind_executor, dayu_staged_primary_parent_reader, dayu_staged_primary_budget_owner,
    dayu_staged_primary_invocation_owner;

GRANT SELECT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256, decision_batch_id,
    decision_batch_version, decision_batch_sha256, unit_id, unit_version, unit_sha256, candidate_id,
    security_id, input_snapshot_id, input_snapshot_version, input_snapshot_sha256, evidence_bundle_id,
    evidence_bundle_version, evidence_bundle_sha256, unit_state, eligibility_result, ineligible_reason,
    eligibility_policy_version, eligibility_policy_sha256, eligibility_input_sha256, eligibility_receipt_id,
    eligibility_receipt_version, eligibility_receipt_sha256, row_version
) ON TABLE dayu_platform.quant_experiment_units TO dayu_staged_primary_parent_reader;

CREATE POLICY staged_primary_parent_select_v1 ON dayu_platform.quant_experiment_units
    FOR SELECT TO dayu_staged_primary_parent_reader USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT UPDATE (row_version) ON TABLE dayu_platform.quant_experiment_units TO dayu_staged_primary_parent_reader;

CREATE POLICY staged_primary_parent_lock_v1 ON dayu_platform.quant_experiment_units
    FOR UPDATE TO dayu_staged_primary_parent_reader USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id)
    WITH CHECK (false);

GRANT SELECT (
    tenant_id, provider_billing_account_id, provider_account_version, provider_account_digest, route_digest,
    provider_code, state, row_version
) ON TABLE dayu_platform.provider_billing_accounts TO dayu_staged_primary_parent_reader;

CREATE POLICY staged_primary_parent_select_v1 ON dayu_platform.provider_billing_accounts
    FOR SELECT TO dayu_staged_primary_parent_reader USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT UPDATE (row_version) ON TABLE dayu_platform.provider_billing_accounts TO dayu_staged_primary_parent_reader;

CREATE POLICY staged_primary_parent_lock_v1 ON dayu_platform.provider_billing_accounts
    FOR UPDATE TO dayu_staged_primary_parent_reader USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id)
    WITH CHECK (false);

GRANT SELECT (
    tenant_id, pricing_snapshot_id, pricing_snapshot_version, pricing_snapshot_sha256,
    provider_billing_account_id, provider_account_version, provider_account_digest, route_digest,
    logical_model, physical_model, currency, currency_minor_exponent, uncached_input_rate_per_million,
    cached_read_input_rate_per_million, cache_creation_input_rate_per_million, cache_creation_rate_mode,
    ordinary_output_rate_per_million, reasoning_rate_per_million, formula_version, effective_from,
    effective_until, config_source_sha256, state, row_version, created_at, sealed_at
) ON TABLE dayu_platform.model_pricing_snapshots TO dayu_staged_primary_parent_reader;

CREATE POLICY staged_primary_parent_select_v1 ON dayu_platform.model_pricing_snapshots
    FOR SELECT TO dayu_staged_primary_parent_reader USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT UPDATE (row_version) ON TABLE dayu_platform.model_pricing_snapshots TO dayu_staged_primary_parent_reader;

CREATE POLICY staged_primary_parent_lock_v1 ON dayu_platform.model_pricing_snapshots
    FOR UPDATE TO dayu_staged_primary_parent_reader USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id)
    WITH CHECK (false);

GRANT SELECT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, provider_billing_account_id, provider_account_version, provider_account_digest,
    route_digest, currency_minor_exponent, limit_minor, terminal_charged_minor, applied_adjustment_minor,
    effective_committed_minor, open_hold_minor, state, freeze_reason, row_version, created_at
) ON TABLE dayu_platform.model_budget_accounts TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_select_v1 ON dayu_platform.model_budget_accounts
    FOR SELECT TO dayu_staged_primary_budget_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT UPDATE (open_hold_minor, row_version) ON TABLE dayu_platform.model_budget_accounts TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_update_v1 ON dayu_platform.model_budget_accounts
    FOR UPDATE TO dayu_staged_primary_budget_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id)
    WITH CHECK (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT SELECT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
    budget_subject_version, budget_subject_sha256, max_hold_minor, charged_minor, released_minor, state,
    row_version, created_at, settled_at
) ON TABLE dayu_platform.model_budget_reservations TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_select_v1 ON dayu_platform.model_budget_reservations
    FOR SELECT TO dayu_staged_primary_budget_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT UPDATE (row_version) ON TABLE dayu_platform.model_budget_reservations TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_lock_v1 ON dayu_platform.model_budget_reservations
    FOR UPDATE TO dayu_staged_primary_budget_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id)
    WITH CHECK (false);

GRANT INSERT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
    budget_subject_version, budget_subject_sha256, max_hold_minor, charged_minor, released_minor, state,
    row_version, created_at
) ON TABLE dayu_platform.model_budget_reservations TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_insert_v1 ON dayu_platform.model_budget_reservations
    FOR INSERT TO dayu_staged_primary_budget_owner WITH CHECK (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT SELECT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
    budget_subject_version, budget_subject_sha256, effect_ordinal, effect_kind, amount_minor,
    effect_fingerprint, resolution_experiment_id, resolution_experiment_version,
    resolution_experiment_config_sha256, resolution_invocation_id, resolution_invocation_version,
    resolution_intent_sha256, cost_resolution_id, cost_resolution_version, cost_resolution_sha256,
    created_at
) ON TABLE dayu_platform.model_budget_effects TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_select_v1 ON dayu_platform.model_budget_effects
    FOR SELECT TO dayu_staged_primary_budget_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT INSERT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
    budget_subject_version, budget_subject_sha256, effect_ordinal, effect_kind, amount_minor,
    effect_fingerprint, created_at
) ON TABLE dayu_platform.model_budget_effects TO dayu_staged_primary_budget_owner;

CREATE POLICY staged_primary_budget_insert_v1 ON dayu_platform.model_budget_effects
    FOR INSERT TO dayu_staged_primary_budget_owner WITH CHECK (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT SELECT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
    budget_subject_version, budget_subject_sha256, max_hold_minor, charged_minor, released_minor, state,
    row_version, created_at, settled_at
) ON TABLE dayu_platform.model_budget_reservations TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_select_v1 ON dayu_platform.model_budget_reservations
    FOR SELECT TO dayu_staged_primary_invocation_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT SELECT (
    tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
    budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
    budget_subject_version, budget_subject_sha256, effect_ordinal, effect_kind, amount_minor,
    effect_fingerprint, resolution_experiment_id, resolution_experiment_version,
    resolution_experiment_config_sha256, resolution_invocation_id, resolution_invocation_version,
    resolution_intent_sha256, cost_resolution_id, cost_resolution_version, cost_resolution_sha256,
    created_at
) ON TABLE dayu_platform.model_budget_effects TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_select_v1 ON dayu_platform.model_budget_effects
    FOR SELECT TO dayu_staged_primary_invocation_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT SELECT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256, decision_batch_id,
    decision_batch_version, decision_batch_sha256, unit_id, unit_version, unit_sha256, candidate_id,
    security_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256, invocation_id,
    invocation_version, intent_sha256, role, job_run_id, correlation_id, reserved_host_run_id,
    original_invocation_attempt_id, original_invocation_attempt_fence,
    original_invocation_attempt_token_sha256, send_authority_id, send_authority_fence,
    send_authority_issued_at, send_authority_expires_at, send_authority_request_fingerprint,
    send_authority_fingerprint, authority_sink_key_sha256, start_dispatch_version, model_policy_version,
    pricing_snapshot_id, pricing_snapshot_version, pricing_snapshot_sha256, provider_billing_account_id,
    provider_account_version, provider_account_digest, route_digest, logical_model, physical_model,
    budget_account_id, budget_account_version, period_start, period_end, currency, budget_policy_sha256,
    reservation_id, reservation_fingerprint, budget_subject_id, budget_subject_version,
    budget_subject_sha256, sink_key_sha256, binding_fingerprint, state, row_version, created_at
) ON TABLE dayu_platform.agent_research_invocations TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_select_v1 ON dayu_platform.agent_research_invocations
    FOR SELECT TO dayu_staged_primary_invocation_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT UPDATE (row_version) ON TABLE dayu_platform.agent_research_invocations TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_lock_v1 ON dayu_platform.agent_research_invocations
    FOR UPDATE TO dayu_staged_primary_invocation_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id)
    WITH CHECK (false);

GRANT INSERT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256, decision_batch_id,
    decision_batch_version, decision_batch_sha256, unit_id, unit_version, unit_sha256, candidate_id,
    security_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256, invocation_id,
    invocation_version, intent_sha256, role, job_run_id, correlation_id, reserved_host_run_id,
    original_invocation_attempt_id, original_invocation_attempt_fence,
    original_invocation_attempt_token_sha256, model_policy_version, pricing_snapshot_id,
    pricing_snapshot_version, pricing_snapshot_sha256, provider_billing_account_id,
    provider_account_version, provider_account_digest, route_digest, logical_model, physical_model,
    budget_account_id, budget_account_version, period_start, period_end, currency, budget_policy_sha256,
    reservation_id, reservation_fingerprint, budget_subject_id, budget_subject_version,
    budget_subject_sha256, sink_key_sha256, binding_fingerprint, state, row_version, created_at
) ON TABLE dayu_platform.agent_research_invocations TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_insert_v1 ON dayu_platform.agent_research_invocations
    FOR INSERT TO dayu_staged_primary_invocation_owner WITH CHECK (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT SELECT (
    tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_kind, event_bytes,
    event_sha256, occurred_at
) ON TABLE dayu_platform.agent_research_invocation_events TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_select_v1 ON dayu_platform.agent_research_invocation_events
    FOR SELECT TO dayu_staged_primary_invocation_owner USING (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

GRANT INSERT (
    tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_kind, event_bytes,
    event_sha256, occurred_at
) ON TABLE dayu_platform.agent_research_invocation_events TO dayu_staged_primary_invocation_owner;

CREATE POLICY staged_primary_bind_insert_v1 ON dayu_platform.agent_research_invocation_events
    FOR INSERT TO dayu_staged_primary_invocation_owner WITH CHECK (NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = tenant_id);

CREATE FUNCTION dayu_platform._lock_staged_primary_bind_parents_v1(p_grant bytea)
RETURNS TABLE (
    q12_tenant_id uuid,
    q12_experiment_id uuid,
    q12_experiment_version bigint,
    q12_experiment_config_sha256 pg_catalog.bpchar,
    q12_decision_batch_id uuid,
    q12_decision_batch_version bigint,
    q12_decision_batch_sha256 pg_catalog.bpchar,
    q12_unit_id uuid,
    q12_unit_version bigint,
    q12_unit_sha256 pg_catalog.bpchar,
    q12_candidate_id uuid,
    q12_security_id uuid,
    q12_input_snapshot_id uuid,
    q12_input_snapshot_version bigint,
    q12_input_snapshot_sha256 pg_catalog.bpchar,
    q12_evidence_bundle_id uuid,
    q12_evidence_bundle_version bigint,
    q12_evidence_bundle_sha256 pg_catalog.bpchar,
    q12_unit_state varchar,
    q12_eligibility_result varchar,
    q12_ineligible_reason varchar,
    q12_eligibility_policy_version bigint,
    q12_eligibility_policy_sha256 pg_catalog.bpchar,
    q12_eligibility_input_sha256 pg_catalog.bpchar,
    q12_eligibility_receipt_id uuid,
    q12_eligibility_receipt_version bigint,
    q12_eligibility_receipt_sha256 pg_catalog.bpchar,
    q12_row_version bigint,
    q24_tenant_id uuid,
    q24_provider_billing_account_id uuid,
    q24_provider_account_version bigint,
    q24_provider_account_digest pg_catalog.bpchar,
    q24_route_digest pg_catalog.bpchar,
    q24_provider_code varchar,
    q24_state varchar,
    q24_row_version bigint,
    q25_tenant_id uuid,
    q25_pricing_snapshot_id uuid,
    q25_pricing_snapshot_version bigint,
    q25_pricing_snapshot_sha256 pg_catalog.bpchar,
    q25_provider_billing_account_id uuid,
    q25_provider_account_version bigint,
    q25_provider_account_digest pg_catalog.bpchar,
    q25_route_digest pg_catalog.bpchar,
    q25_logical_model varchar,
    q25_physical_model varchar,
    q25_currency pg_catalog.bpchar,
    q25_currency_minor_exponent smallint,
    q25_uncached_input_rate_per_million numeric,
    q25_cached_read_input_rate_per_million numeric,
    q25_cache_creation_input_rate_per_million numeric,
    q25_cache_creation_rate_mode varchar,
    q25_ordinary_output_rate_per_million numeric,
    q25_reasoning_rate_per_million numeric,
    q25_formula_version integer,
    q25_effective_from timestamptz,
    q25_effective_until timestamptz,
    q25_config_source_sha256 pg_catalog.bpchar,
    q25_state varchar,
    q25_row_version bigint,
    q25_created_at timestamptz,
    q25_sealed_at timestamptz
)

LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $function$
DECLARE
    key_doc jsonb := pg_catalog.convert_from(p_grant, 'UTF8')::jsonb;
    tenant uuid := (key_doc ->> 'tenant_id')::uuid;
    u record;
    a record;
    p record;
BEGIN
    IF (pg_catalog.current_setting('app.tenant_id', true) = tenant::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'PRIMARY_HOLD_BIND_NOT_AUTHORIZED';
    END IF;
    SELECT
        unit_row.tenant_id, unit_row.experiment_id, unit_row.experiment_version,
        unit_row.experiment_config_sha256, unit_row.decision_batch_id, unit_row.decision_batch_version,
        unit_row.decision_batch_sha256, unit_row.unit_id, unit_row.unit_version, unit_row.unit_sha256,
        unit_row.candidate_id, unit_row.security_id, unit_row.input_snapshot_id,
        unit_row.input_snapshot_version, unit_row.input_snapshot_sha256, unit_row.evidence_bundle_id,
        unit_row.evidence_bundle_version, unit_row.evidence_bundle_sha256, unit_row.unit_state,
        unit_row.eligibility_result, unit_row.ineligible_reason, unit_row.eligibility_policy_version,
        unit_row.eligibility_policy_sha256, unit_row.eligibility_input_sha256,
        unit_row.eligibility_receipt_id, unit_row.eligibility_receipt_version,
        unit_row.eligibility_receipt_sha256, unit_row.row_version
    INTO u
    FROM dayu_platform.quant_experiment_units unit_row
    WHERE unit_row.tenant_id = tenant AND
        (unit_row.experiment_id, unit_row.experiment_version, unit_row.experiment_config_sha256, unit_row.decision_batch_id, unit_row.decision_batch_version, unit_row.decision_batch_sha256, unit_row.unit_id, unit_row.unit_version, unit_row.unit_sha256, unit_row.candidate_id, unit_row.security_id, unit_row.input_snapshot_id, unit_row.input_snapshot_version, unit_row.input_snapshot_sha256, unit_row.evidence_bundle_id, unit_row.evidence_bundle_version) = (
            (key_doc #>> '{experiment,experiment_id}')::uuid, (key_doc #>>
            '{experiment,experiment_version}')::bigint, (key_doc #>>
            '{experiment,experiment_config_sha256}')::pg_catalog.bpchar, (key_doc #>>
            '{decision_batch,decision_batch_id}')::uuid, (key_doc #>>
            '{decision_batch,decision_batch_version}')::bigint, (key_doc #>>
            '{decision_batch,decision_batch_sha256}')::pg_catalog.bpchar, (key_doc #>>
            '{unit,unit_id}')::uuid, (key_doc #>> '{unit,unit_version}')::bigint, (key_doc #>>
            '{unit,unit_sha256}')::pg_catalog.bpchar, (key_doc #>> '{unit,candidate_id}')::uuid, (key_doc
            #>> '{unit,security_id}')::uuid, (key_doc #>> '{input_snapshot,input_snapshot_id}')::uuid,
            (key_doc #>> '{input_snapshot,input_snapshot_version}')::bigint, (key_doc #>>
            '{input_snapshot,input_snapshot_sha256}')::pg_catalog.bpchar, (key_doc #>>
            '{evidence_bundle,evidence_bundle_id}')::uuid, (key_doc #>>
            '{evidence_bundle,evidence_bundle_version}')::bigint
        )
    FOR UPDATE OF unit_row;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    SELECT
        account_row.tenant_id, account_row.provider_billing_account_id,
        account_row.provider_account_version, account_row.provider_account_digest, account_row.route_digest,
        account_row.provider_code, account_row.state, account_row.row_version
    INTO a
    FROM dayu_platform.provider_billing_accounts account_row
    WHERE account_row.tenant_id = tenant AND
        (account_row.provider_billing_account_id, account_row.provider_account_version, account_row.provider_account_digest, account_row.route_digest, account_row.provider_code) = (
            (key_doc ->> 'provider_billing_account_id')::uuid, (key_doc ->>
            'provider_account_version')::bigint, (key_doc ->> 'provider_account_digest')::pg_catalog.bpchar,
            (key_doc ->> 'route_digest')::pg_catalog.bpchar, (key_doc ->> 'provider_code')
        )
    FOR SHARE OF account_row;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    SELECT
        price_row.tenant_id, price_row.pricing_snapshot_id, price_row.pricing_snapshot_version,
        price_row.pricing_snapshot_sha256, price_row.provider_billing_account_id,
        price_row.provider_account_version, price_row.provider_account_digest, price_row.route_digest,
        price_row.logical_model, price_row.physical_model, price_row.currency,
        price_row.currency_minor_exponent, price_row.uncached_input_rate_per_million,
        price_row.cached_read_input_rate_per_million, price_row.cache_creation_input_rate_per_million,
        price_row.cache_creation_rate_mode, price_row.ordinary_output_rate_per_million,
        price_row.reasoning_rate_per_million, price_row.formula_version, price_row.effective_from,
        price_row.effective_until, price_row.config_source_sha256, price_row.state, price_row.row_version,
        price_row.created_at, price_row.sealed_at
    INTO p
    FROM dayu_platform.model_pricing_snapshots price_row
    WHERE price_row.tenant_id = tenant AND
        (price_row.pricing_snapshot_id, price_row.pricing_snapshot_version, price_row.pricing_snapshot_sha256, price_row.provider_billing_account_id, price_row.provider_account_version, price_row.provider_account_digest, price_row.route_digest, price_row.logical_model, price_row.physical_model) = (
            (key_doc #>> '{pricing_snapshot,pricing_snapshot_id}')::uuid, (key_doc #>>
            '{pricing_snapshot,pricing_snapshot_version}')::bigint, (key_doc #>>
            '{pricing_snapshot,pricing_snapshot_sha256}')::pg_catalog.bpchar, (key_doc ->>
            'provider_billing_account_id')::uuid, (key_doc ->> 'provider_account_version')::bigint, (key_doc
            ->> 'provider_account_digest')::pg_catalog.bpchar, (key_doc ->>
            'route_digest')::pg_catalog.bpchar, (key_doc ->> 'logical_model'), (key_doc ->>
            'physical_model')
        )
    FOR SHARE OF price_row;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    RETURN QUERY SELECT
        u.tenant_id::uuid, u.experiment_id::uuid, u.experiment_version::bigint,
        u.experiment_config_sha256::pg_catalog.bpchar, u.decision_batch_id::uuid,
        u.decision_batch_version::bigint, u.decision_batch_sha256::pg_catalog.bpchar, u.unit_id::uuid,
        u.unit_version::bigint, u.unit_sha256::pg_catalog.bpchar, u.candidate_id::uuid, u.security_id::uuid,
        u.input_snapshot_id::uuid, u.input_snapshot_version::bigint,
        u.input_snapshot_sha256::pg_catalog.bpchar, u.evidence_bundle_id::uuid,
        u.evidence_bundle_version::bigint, u.evidence_bundle_sha256::pg_catalog.bpchar,
        u.unit_state::varchar, u.eligibility_result::varchar, u.ineligible_reason::varchar,
        u.eligibility_policy_version::bigint, u.eligibility_policy_sha256::pg_catalog.bpchar,
        u.eligibility_input_sha256::pg_catalog.bpchar, u.eligibility_receipt_id::uuid,
        u.eligibility_receipt_version::bigint, u.eligibility_receipt_sha256::pg_catalog.bpchar,
        u.row_version::bigint, a.tenant_id::uuid, a.provider_billing_account_id::uuid,
        a.provider_account_version::bigint, a.provider_account_digest::pg_catalog.bpchar,
        a.route_digest::pg_catalog.bpchar, a.provider_code::varchar, a.state::varchar,
        a.row_version::bigint, p.tenant_id::uuid, p.pricing_snapshot_id::uuid,
        p.pricing_snapshot_version::bigint, p.pricing_snapshot_sha256::pg_catalog.bpchar,
        p.provider_billing_account_id::uuid, p.provider_account_version::bigint,
        p.provider_account_digest::pg_catalog.bpchar, p.route_digest::pg_catalog.bpchar,
        p.logical_model::varchar, p.physical_model::varchar, p.currency::pg_catalog.bpchar,
        p.currency_minor_exponent::smallint, p.uncached_input_rate_per_million::numeric,
        p.cached_read_input_rate_per_million::numeric, p.cache_creation_input_rate_per_million::numeric,
        p.cache_creation_rate_mode::varchar, p.ordinary_output_rate_per_million::numeric,
        p.reasoning_rate_per_million::numeric, p.formula_version::integer, p.effective_from::timestamptz,
        p.effective_until::timestamptz, p.config_source_sha256::pg_catalog.bpchar, p.state::varchar,
        p.row_version::bigint, p.created_at::timestamptz, p.sealed_at::timestamptz;
END;
$function$;

CREATE FUNCTION dayu_platform._lock_staged_primary_budget_v1(
    p_account_key bytea, p_subject_id uuid, p_subject_version bigint, p_subject_sha256 text
)
RETURNS TABLE (
    budget_account dayu_platform.model_budget_accounts,
    reservation dayu_platform.model_budget_reservations,
    hold_effect dayu_platform.model_budget_effects
)

LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $function$
DECLARE
    key_doc jsonb := pg_catalog.convert_from(p_account_key, 'UTF8')::jsonb;
    tenant uuid := (key_doc ->> 'tenant_id')::uuid;
    candidate dayu_platform.model_budget_reservations;
    observed dayu_platform.model_budget_reservations;
BEGIN
    IF (pg_catalog.current_setting('app.tenant_id', true) = tenant::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'PRIMARY_HOLD_BIND_NOT_AUTHORIZED';
    END IF;
    SELECT a.* INTO budget_account
    FROM dayu_platform.model_budget_accounts a
    WHERE a.tenant_id = tenant
      AND a.budget_account_id = (key_doc ->> 'budget_account_id')::uuid
      AND a.budget_account_version = (key_doc ->> 'budget_account_version')::bigint
      AND a.currency = (key_doc ->> 'currency')::pg_catalog.bpchar
      AND a.budget_policy_sha256 = (key_doc ->> 'budget_policy_sha256')::pg_catalog.bpchar
      AND EXTRACT(EPOCH FROM a.period_start) * 1000000 = (key_doc ->> 'period_start_utc_us')::numeric
      AND EXTRACT(EPOCH FROM a.period_end) * 1000000 = (key_doc ->> 'period_end_utc_us')::numeric
    FOR UPDATE OF a;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    -- The existing tenant/subject index bounds this check. Inspect occupancy before
    -- locking Q27, including rows carrying a different digest or pointing elsewhere.
    FOR candidate IN
        SELECT r.* FROM dayu_platform.model_budget_reservations r
        WHERE (r.tenant_id, r.budget_subject_id, r.budget_subject_version) =
              (tenant, p_subject_id, p_subject_version)
        LIMIT 2
    LOOP
        IF observed.reservation_id IS NOT NULL
           OR candidate.budget_subject_sha256::text COLLATE pg_catalog."C" IS DISTINCT FROM p_subject_sha256
           OR ROW(candidate.tenant_id, candidate.budget_account_id, candidate.budget_account_version,
                  candidate.period_start, candidate.period_end, candidate.currency, candidate.budget_policy_sha256)
              IS DISTINCT FROM ROW(budget_account.tenant_id, budget_account.budget_account_id,
                  budget_account.budget_account_version, budget_account.period_start, budget_account.period_end,
                  budget_account.currency, budget_account.budget_policy_sha256) THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_IDENTITY_CONFLICT';
        END IF;
        observed := candidate;
    END LOOP;

    IF observed.reservation_id IS NULL THEN
        RETURN NEXT;
        RETURN;
    END IF;
    SELECT r.* INTO reservation
    FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id, r.reservation_id, r.reservation_fingerprint,
           r.budget_subject_id, r.budget_subject_version, r.budget_subject_sha256,
           r.budget_account_id, r.budget_account_version, r.period_start, r.period_end, r.currency, r.budget_policy_sha256)
        = (tenant, observed.reservation_id, observed.reservation_fingerprint,
           p_subject_id, p_subject_version, p_subject_sha256::pg_catalog.bpchar,
           budget_account.budget_account_id, budget_account.budget_account_version, budget_account.period_start,
           budget_account.period_end, budget_account.currency, budget_account.budget_policy_sha256)
    FOR SHARE OF r;
    IF NOT FOUND OR ROW(
        reservation.tenant_id, reservation.reservation_id, reservation.reservation_fingerprint,
        reservation.budget_subject_id, reservation.budget_subject_version, reservation.budget_subject_sha256,
        reservation.budget_account_id, reservation.budget_account_version, reservation.period_start,
        reservation.period_end, reservation.currency, reservation.budget_policy_sha256
    ) IS DISTINCT FROM ROW(
        observed.tenant_id, observed.reservation_id, observed.reservation_fingerprint,
        observed.budget_subject_id, observed.budget_subject_version, observed.budget_subject_sha256,
        observed.budget_account_id, observed.budget_account_version, observed.period_start,
        observed.period_end, observed.currency, observed.budget_policy_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_IDENTITY_CONFLICT';
    END IF;

    SELECT e.* INTO hold_effect
    FROM dayu_platform.model_budget_effects e
    WHERE (e.tenant_id, e.reservation_id, e.effect_ordinal) = (tenant, reservation.reservation_id, 0);
    IF NOT FOUND THEN
        hold_effect := NULL;
    ELSIF ROW(
        hold_effect.tenant_id, hold_effect.budget_account_id, hold_effect.budget_account_version,
        hold_effect.period_start, hold_effect.period_end, hold_effect.currency,
        hold_effect.budget_policy_sha256, hold_effect.reservation_id,
        hold_effect.reservation_fingerprint, hold_effect.budget_subject_id,
        hold_effect.budget_subject_version, hold_effect.budget_subject_sha256
    )
    IS DISTINCT FROM ROW(
        reservation.tenant_id, reservation.budget_account_id, reservation.budget_account_version,
        reservation.period_start, reservation.period_end, reservation.currency,
        reservation.budget_policy_sha256, reservation.reservation_id,
        reservation.reservation_fingerprint, reservation.budget_subject_id,
        reservation.budget_subject_version, reservation.budget_subject_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_HISTORY_UNAVAILABLE';
    END IF;

    RETURN NEXT;
END;
$function$;

CREATE FUNCTION dayu_platform._lock_staged_primary_invocation_v1(p_grant bytea)
RETURNS TABLE (
    invocation dayu_platform.agent_research_invocations,
    bound_event dayu_platform.agent_research_invocation_events,
    issued_event dayu_platform.agent_research_invocation_events
)

LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $function$
DECLARE
    key_doc jsonb := pg_catalog.convert_from(p_grant, 'UTF8')::jsonb;
    tenant uuid := (key_doc ->> 'tenant_id')::uuid;
BEGIN
    IF (pg_catalog.current_setting('app.tenant_id', true) = tenant::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'PRIMARY_HOLD_BIND_NOT_AUTHORIZED';
    END IF;
    SELECT i.* INTO invocation
    FROM dayu_platform.agent_research_invocations i
    WHERE i.tenant_id = tenant AND i.role = 'PRIMARY' AND
        (i.experiment_id, i.experiment_version, i.experiment_config_sha256, i.decision_batch_id, i.decision_batch_version, i.decision_batch_sha256, i.unit_id, i.unit_version, i.unit_sha256, i.candidate_id, i.security_id) = (
            (key_doc #>> '{experiment,experiment_id}')::uuid, (key_doc #>>
            '{experiment,experiment_version}')::bigint, (key_doc #>>
            '{experiment,experiment_config_sha256}')::pg_catalog.bpchar, (key_doc #>>
            '{decision_batch,decision_batch_id}')::uuid, (key_doc #>>
            '{decision_batch,decision_batch_version}')::bigint, (key_doc #>>
            '{decision_batch,decision_batch_sha256}')::pg_catalog.bpchar, (key_doc #>>
            '{unit,unit_id}')::uuid, (key_doc #>> '{unit,unit_version}')::bigint, (key_doc #>>
            '{unit,unit_sha256}')::pg_catalog.bpchar, (key_doc #>> '{unit,candidate_id}')::uuid, (key_doc
            #>> '{unit,security_id}')::uuid
        )
    FOR UPDATE OF i;
    IF FOUND THEN
        SELECT e.* INTO bound_event
        FROM dayu_platform.agent_research_invocation_events e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.event_ordinal) =
              (tenant, invocation.invocation_id, invocation.invocation_version, 0);
        IF NOT FOUND THEN
            bound_event := NULL;
        END IF;
        SELECT e.* INTO issued_event
        FROM dayu_platform.agent_research_invocation_events e
        WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.event_ordinal) =
              (tenant, invocation.invocation_id, invocation.invocation_version, 1);
        IF NOT FOUND THEN
            issued_event := NULL;
        END IF;
    ELSE
        invocation := NULL;
    END IF;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION dayu_platform.admit_model_budget_v1(
    p_account dayu_platform.model_budget_accounts,
    p_hold dayu_platform.model_budget_reservations,
    p_effect dayu_platform.model_budget_effects,
    p_invocation_id uuid,
    p_invocation_version bigint
)
RETURNS TABLE (
    budget_account dayu_platform.model_budget_accounts,
    reservation dayu_platform.model_budget_reservations,
    hold_effect dayu_platform.model_budget_effects
)

LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $function$
DECLARE
    locked_account dayu_platform.model_budget_accounts;
    expected_account record;
    budget_key bytea;
    fingerprints record;
    amount numeric := p_hold.max_hold_minor;
BEGIN
    IF (pg_catalog.current_setting('app.tenant_id', true) = p_account.tenant_id::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'PRIMARY_HOLD_BIND_NOT_AUTHORIZED';
    END IF;
    SELECT a.* INTO locked_account
    FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id, a.budget_account_id, a.budget_account_version) =
          (p_account.tenant_id, p_account.budget_account_id, p_account.budget_account_version)
    FOR UPDATE OF a;

    IF (FOUND AND locked_account IS NOT DISTINCT FROM p_account
        AND p_account.state = 'ACTIVE' AND p_account.freeze_reason IS NULL
        AND p_account.row_version >= 0
        AND pg_catalog.isfinite(p_account.period_start) AND pg_catalog.isfinite(p_account.period_end)
        AND EXTRACT(EPOCH FROM p_account.period_start) * 1000000 BETWEEN 0 AND 253402300799999999
        AND EXTRACT(EPOCH FROM p_account.period_end) * 1000000 BETWEEN 0 AND 253402300799999999
        AND p_account.period_start < p_account.period_end
        AND p_account.currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND p_account.budget_policy_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_account.limit_minor BETWEEN 0 AND 99999999999999999999999999999999999999
        AND p_account.terminal_charged_minor BETWEEN 0 AND 99999999999999999999999999999999999999
        AND p_account.effective_committed_minor BETWEEN 0 AND 99999999999999999999999999999999999999
        AND p_account.open_hold_minor BETWEEN 0 AND 99999999999999999999999999999999999999
        AND p_account.effective_committed_minor = p_account.terminal_charged_minor + p_account.applied_adjustment_minor
        AND p_account.effective_committed_minor + p_account.open_hold_minor <= p_account.limit_minor
        AND ROW(
            p_hold.tenant_id, p_hold.budget_account_id, p_hold.budget_account_version, p_hold.period_start,
            p_hold.period_end, p_hold.currency, p_hold.budget_policy_sha256
        )
            = ROW(
            p_account.tenant_id, p_account.budget_account_id, p_account.budget_account_version,
            p_account.period_start, p_account.period_end, p_account.currency, p_account.budget_policy_sha256
        )
        AND p_hold.budget_subject_id IS NOT NULL AND p_hold.budget_subject_version = 1
        AND p_hold.budget_subject_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_hold.state = 'HOLD_COMMITTED' AND p_hold.row_version = 0
        AND p_hold.charged_minor = 0 AND p_hold.released_minor = 0 AND p_hold.settled_at IS NULL
        AND pg_catalog.isfinite(p_hold.created_at)
        AND p_hold.created_at >= p_account.period_start AND p_hold.created_at < p_account.period_end
        AND ROW(
            p_effect.tenant_id, p_effect.budget_account_id, p_effect.budget_account_version,
            p_effect.period_start, p_effect.period_end, p_effect.currency, p_effect.budget_policy_sha256,
            p_effect.reservation_id, p_effect.reservation_fingerprint, p_effect.budget_subject_id,
            p_effect.budget_subject_version, p_effect.budget_subject_sha256
        )
            = ROW(
            p_hold.tenant_id, p_hold.budget_account_id, p_hold.budget_account_version, p_hold.period_start,
            p_hold.period_end, p_hold.currency, p_hold.budget_policy_sha256, p_hold.reservation_id,
            p_hold.reservation_fingerprint, p_hold.budget_subject_id, p_hold.budget_subject_version,
            p_hold.budget_subject_sha256
        )
        AND p_effect.effect_ordinal = 0 AND p_effect.effect_kind = 'HOLD_COMMITTED'
        AND p_effect.amount_minor = amount AND p_effect.created_at = p_hold.created_at
        AND ROW(
            p_effect.resolution_experiment_id, p_effect.resolution_experiment_version,
            p_effect.resolution_experiment_config_sha256, p_effect.resolution_invocation_id,
            p_effect.resolution_invocation_version, p_effect.resolution_intent_sha256,
            p_effect.cost_resolution_id, p_effect.cost_resolution_version, p_effect.cost_resolution_sha256
        ) IS NULL
        AND p_invocation_id IS NOT NULL AND p_invocation_version = 1
        AND amount BETWEEN 0 AND 99999999999999999999999999999999999999
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;
    IF amount > p_account.limit_minor - p_account.effective_committed_minor - p_account.open_hold_minor
       OR (amount > 0 AND p_account.row_version = 9223372036854775807) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_BUDGET_EXCEEDED';
    END IF;

    -- Existing BudgetKeyV1 C2. The bounded epoch values are exact decimal microseconds.
    budget_key := pg_catalog.convert_to(
        '{"budget_account_id":"' || pg_catalog.replace(p_account.budget_account_id::text, '-', '') ||
        '","budget_account_version":' || p_account.budget_account_version::text ||
        ',"budget_policy_sha256":"' || p_account.budget_policy_sha256::text ||
        '","currency":"' || p_account.currency::text ||
        '","period_end_utc_us":' || (EXTRACT(EPOCH FROM p_account.period_end) * 1000000)::bigint::text ||
        ',"period_start_utc_us":' || (EXTRACT(EPOCH FROM p_account.period_start) * 1000000)::bigint::text ||
        '}', 'UTF8');
    SELECT f.reservation_id, f.reservation_fingerprint, f.effect_fingerprint
    INTO STRICT fingerprints
    FROM dayu_platform._staged_primary_hold_fingerprints_v1(
        p_account.tenant_id, budget_key, p_hold.budget_subject_id, p_hold.budget_subject_version,
        p_hold.budget_subject_sha256::text, p_invocation_id, p_invocation_version, amount
    ) f;
    IF (fingerprints.reservation_id, fingerprints.reservation_fingerprint, fingerprints.effect_fingerprint)
       IS DISTINCT FROM (p_hold.reservation_id, p_hold.reservation_fingerprint::text, p_effect.effect_fingerprint::text)
    THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_IDENTITY_CONFLICT';
    END IF;

    INSERT INTO dayu_platform.model_budget_reservations (
        tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
        budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
        budget_subject_version, budget_subject_sha256, max_hold_minor, charged_minor, released_minor, state,
        row_version, created_at
    ) VALUES (
        p_hold.tenant_id, p_hold.budget_account_id, p_hold.budget_account_version, p_hold.period_start,
        p_hold.period_end, p_hold.currency, p_hold.budget_policy_sha256, p_hold.reservation_id,
        p_hold.reservation_fingerprint, p_hold.budget_subject_id, p_hold.budget_subject_version,
        p_hold.budget_subject_sha256, p_hold.max_hold_minor, p_hold.charged_minor, p_hold.released_minor,
        p_hold.state, p_hold.row_version, p_hold.created_at
    ) RETURNING * INTO reservation;
    IF reservation IS DISTINCT FROM p_hold THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    INSERT INTO dayu_platform.model_budget_effects (
        tenant_id, budget_account_id, budget_account_version, period_start, period_end, currency,
        budget_policy_sha256, reservation_id, reservation_fingerprint, budget_subject_id,
        budget_subject_version, budget_subject_sha256, effect_ordinal, effect_kind, amount_minor,
        effect_fingerprint, created_at
    ) VALUES (
        p_effect.tenant_id, p_effect.budget_account_id, p_effect.budget_account_version,
        p_effect.period_start, p_effect.period_end, p_effect.currency, p_effect.budget_policy_sha256,
        p_effect.reservation_id, p_effect.reservation_fingerprint, p_effect.budget_subject_id,
        p_effect.budget_subject_version, p_effect.budget_subject_sha256, p_effect.effect_ordinal,
        p_effect.effect_kind, p_effect.amount_minor, p_effect.effect_fingerprint, p_effect.created_at
    ) RETURNING * INTO hold_effect;
    IF hold_effect IS DISTINCT FROM p_effect THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    budget_account := locked_account;
    IF amount > 0 THEN
        expected_account := locked_account;
        expected_account.open_hold_minor := locked_account.open_hold_minor + amount;
        expected_account.row_version := locked_account.row_version + 1;
        UPDATE dayu_platform.model_budget_accounts a
        SET open_hold_minor = expected_account.open_hold_minor, row_version = expected_account.row_version
        WHERE (a.tenant_id, a.budget_account_id, a.budget_account_version) =
              (p_account.tenant_id, p_account.budget_account_id, p_account.budget_account_version)
          AND a IS NOT DISTINCT FROM locked_account
        RETURNING a.* INTO budget_account;
        IF NOT FOUND OR budget_account IS DISTINCT FROM expected_account THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
        END IF;
    END IF;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION dayu_platform.bind_agent_invocation_v1(
    p_hold dayu_platform.model_budget_reservations,
    p_effect dayu_platform.model_budget_effects,
    p_invocation dayu_platform.agent_research_invocations,
    p_event dayu_platform.agent_research_invocation_events
)
RETURNS TABLE (
    invocation dayu_platform.agent_research_invocations,
    bound_event dayu_platform.agent_research_invocation_events
)

LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $function$
DECLARE
    stored_hold dayu_platform.model_budget_reservations;
    stored_effect dayu_platform.model_budget_effects;
    event_prefix constant bytea :=
        pg_catalog.convert_to('dayu.agent.invocation-binding/v1', 'UTF8') || pg_catalog.decode('00', 'hex');
BEGIN
    IF (pg_catalog.current_setting('app.tenant_id', true) = p_invocation.tenant_id::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'PRIMARY_HOLD_BIND_NOT_AUTHORIZED';
    END IF;
    SELECT r.* INTO stored_hold
    FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id, r.reservation_id) = (p_invocation.tenant_id, p_invocation.reservation_id);
    IF NOT FOUND OR stored_hold IS DISTINCT FROM p_hold THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;
    SELECT e.* INTO stored_effect
    FROM dayu_platform.model_budget_effects e
    WHERE (e.tenant_id, e.reservation_id, e.effect_ordinal) = (p_invocation.tenant_id, p_invocation.reservation_id, 0);

    IF (FOUND AND stored_effect IS NOT DISTINCT FROM p_effect
        AND ROW(
            stored_hold.tenant_id, stored_hold.budget_account_id, stored_hold.budget_account_version,
            stored_hold.period_start, stored_hold.period_end, stored_hold.currency,
            stored_hold.budget_policy_sha256, stored_hold.reservation_id,
            stored_hold.reservation_fingerprint, stored_hold.budget_subject_id,
            stored_hold.budget_subject_version, stored_hold.budget_subject_sha256
        )
            = ROW(
            stored_effect.tenant_id, stored_effect.budget_account_id, stored_effect.budget_account_version,
            stored_effect.period_start, stored_effect.period_end, stored_effect.currency,
            stored_effect.budget_policy_sha256, stored_effect.reservation_id,
            stored_effect.reservation_fingerprint, stored_effect.budget_subject_id,
            stored_effect.budget_subject_version, stored_effect.budget_subject_sha256
        )
        AND ROW(
            stored_hold.tenant_id, stored_hold.budget_account_id, stored_hold.budget_account_version,
            stored_hold.period_start, stored_hold.period_end, stored_hold.currency,
            stored_hold.budget_policy_sha256, stored_hold.reservation_id,
            stored_hold.reservation_fingerprint, stored_hold.budget_subject_id,
            stored_hold.budget_subject_version, stored_hold.budget_subject_sha256
        )
            = ROW(
            p_invocation.tenant_id, p_invocation.budget_account_id, p_invocation.budget_account_version,
            p_invocation.period_start, p_invocation.period_end, p_invocation.currency,
            p_invocation.budget_policy_sha256, p_invocation.reservation_id,
            p_invocation.reservation_fingerprint, p_invocation.budget_subject_id,
            p_invocation.budget_subject_version, p_invocation.budget_subject_sha256
        )
        AND stored_hold.state = 'HOLD_COMMITTED' AND stored_hold.row_version = 0
        AND stored_hold.charged_minor = 0 AND stored_hold.released_minor = 0 AND stored_hold.settled_at IS NULL
        AND stored_hold.max_hold_minor BETWEEN 1 AND 99999999999999999999999999999999999999
        AND stored_effect.effect_ordinal = 0 AND stored_effect.effect_kind = 'HOLD_COMMITTED'
        AND stored_effect.amount_minor = stored_hold.max_hold_minor
        AND ROW(
            stored_effect.resolution_experiment_id, stored_effect.resolution_experiment_version,
            stored_effect.resolution_experiment_config_sha256, stored_effect.resolution_invocation_id,
            stored_effect.resolution_invocation_version, stored_effect.resolution_intent_sha256,
            stored_effect.cost_resolution_id, stored_effect.cost_resolution_version,
            stored_effect.cost_resolution_sha256
        ) IS NULL
        AND pg_catalog.isfinite(stored_hold.created_at)
        AND stored_hold.created_at = stored_effect.created_at
        AND stored_hold.created_at = p_invocation.created_at AND p_invocation.created_at = p_event.occurred_at
        AND p_invocation.role = 'PRIMARY' AND p_invocation.state = 'BOUND_HOLD_COMMITTED'
        AND p_invocation.row_version = 0 AND p_invocation.invocation_version = 1
        AND ROW(
            p_invocation.send_authority_id, p_invocation.send_authority_fence,
            p_invocation.send_authority_issued_at, p_invocation.send_authority_expires_at,
            p_invocation.send_authority_request_fingerprint, p_invocation.send_authority_fingerprint,
            p_invocation.authority_sink_key_sha256, p_invocation.start_dispatch_version
        ) IS NULL
        AND ROW(
            p_invocation.tenant_id, p_invocation.invocation_id, p_invocation.invocation_version,
            p_invocation.intent_sha256
        )
            = ROW(
            p_event.tenant_id, p_event.invocation_id, p_event.invocation_version, p_event.intent_sha256
        )
        AND p_event.event_ordinal = 0 AND p_event.event_kind = 'BOUND'
        AND pg_catalog.octet_length(p_event.event_bytes) > pg_catalog.octet_length(event_prefix)
        AND pg_catalog.octet_length(p_event.event_bytes) <= pg_catalog.octet_length(event_prefix) + 1048576
        AND pg_catalog.substr(p_event.event_bytes, 1, pg_catalog.octet_length(event_prefix)) = event_prefix
        AND p_event.event_sha256 = p_invocation.binding_fingerprint
        AND pg_catalog.encode(pg_catalog.sha256(p_event.event_bytes), 'hex') = p_event.event_sha256::text
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    INSERT INTO dayu_platform.agent_research_invocations (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256, decision_batch_id,
        decision_batch_version, decision_batch_sha256, unit_id, unit_version, unit_sha256, candidate_id,
        security_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256, invocation_id,
        invocation_version, intent_sha256, role, job_run_id, correlation_id, reserved_host_run_id,
        original_invocation_attempt_id, original_invocation_attempt_fence,
        original_invocation_attempt_token_sha256, model_policy_version, pricing_snapshot_id,
        pricing_snapshot_version, pricing_snapshot_sha256, provider_billing_account_id,
        provider_account_version, provider_account_digest, route_digest, logical_model, physical_model,
        budget_account_id, budget_account_version, period_start, period_end, currency, budget_policy_sha256,
        reservation_id, reservation_fingerprint, budget_subject_id, budget_subject_version,
        budget_subject_sha256, sink_key_sha256, binding_fingerprint, state, row_version, created_at
    ) VALUES (
        p_invocation.tenant_id, p_invocation.experiment_id, p_invocation.experiment_version,
        p_invocation.experiment_config_sha256, p_invocation.decision_batch_id,
        p_invocation.decision_batch_version, p_invocation.decision_batch_sha256, p_invocation.unit_id,
        p_invocation.unit_version, p_invocation.unit_sha256, p_invocation.candidate_id,
        p_invocation.security_id, p_invocation.evidence_bundle_id, p_invocation.evidence_bundle_version,
        p_invocation.evidence_bundle_sha256, p_invocation.invocation_id, p_invocation.invocation_version,
        p_invocation.intent_sha256, p_invocation.role, p_invocation.job_run_id, p_invocation.correlation_id,
        p_invocation.reserved_host_run_id, p_invocation.original_invocation_attempt_id,
        p_invocation.original_invocation_attempt_fence,
        p_invocation.original_invocation_attempt_token_sha256, p_invocation.model_policy_version,
        p_invocation.pricing_snapshot_id, p_invocation.pricing_snapshot_version,
        p_invocation.pricing_snapshot_sha256, p_invocation.provider_billing_account_id,
        p_invocation.provider_account_version, p_invocation.provider_account_digest,
        p_invocation.route_digest, p_invocation.logical_model, p_invocation.physical_model,
        p_invocation.budget_account_id, p_invocation.budget_account_version, p_invocation.period_start,
        p_invocation.period_end, p_invocation.currency, p_invocation.budget_policy_sha256,
        p_invocation.reservation_id, p_invocation.reservation_fingerprint, p_invocation.budget_subject_id,
        p_invocation.budget_subject_version, p_invocation.budget_subject_sha256,
        p_invocation.sink_key_sha256, p_invocation.binding_fingerprint, p_invocation.state,
        p_invocation.row_version, p_invocation.created_at
    ) RETURNING * INTO invocation;
    IF invocation IS DISTINCT FROM p_invocation THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;

    INSERT INTO dayu_platform.agent_research_invocation_events (
        tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_kind, event_bytes,
        event_sha256, occurred_at
    ) VALUES (
        p_event.tenant_id, p_event.invocation_id, p_event.invocation_version, p_event.intent_sha256,
        p_event.event_ordinal, p_event.event_kind, p_event.event_bytes, p_event.event_sha256,
        p_event.occurred_at
    ) RETURNING * INTO bound_event;
    IF bound_event IS DISTINCT FROM p_event THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    END IF;
    RETURN NEXT;
END;
$function$;

ALTER FUNCTION dayu_platform._lock_staged_primary_bind_parents_v1(bytea)
    OWNER TO dayu_staged_primary_parent_reader;

REVOKE ALL ON FUNCTION dayu_platform._lock_staged_primary_bind_parents_v1(bytea)
    FROM
        PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
        dayu_staged_primary_bind_executor, dayu_staged_primary_budget_owner,
        dayu_staged_primary_invocation_owner;

GRANT EXECUTE ON FUNCTION dayu_platform._lock_staged_primary_bind_parents_v1(bytea)
    TO dayu_platform_function_owner;

ALTER FUNCTION dayu_platform._lock_staged_primary_budget_v1(bytea, uuid, bigint, text)
    OWNER TO dayu_staged_primary_budget_owner;

REVOKE ALL ON FUNCTION dayu_platform._lock_staged_primary_budget_v1(bytea, uuid, bigint, text)
    FROM
        PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
        dayu_staged_primary_bind_executor, dayu_staged_primary_parent_reader,
        dayu_staged_primary_invocation_owner;

GRANT EXECUTE ON FUNCTION dayu_platform._lock_staged_primary_budget_v1(bytea, uuid, bigint, text)
    TO dayu_platform_function_owner;

ALTER FUNCTION dayu_platform._lock_staged_primary_invocation_v1(bytea)
    OWNER TO dayu_staged_primary_invocation_owner;

REVOKE ALL ON FUNCTION dayu_platform._lock_staged_primary_invocation_v1(bytea)
    FROM
        PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
        dayu_staged_primary_bind_executor, dayu_staged_primary_parent_reader,
        dayu_staged_primary_budget_owner;

GRANT EXECUTE ON FUNCTION dayu_platform._lock_staged_primary_invocation_v1(bytea)
    TO dayu_platform_function_owner;

ALTER FUNCTION dayu_platform.admit_model_budget_v1(dayu_platform.model_budget_accounts, dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, uuid, bigint)
    OWNER TO dayu_staged_primary_budget_owner;

REVOKE ALL ON FUNCTION dayu_platform.admit_model_budget_v1(dayu_platform.model_budget_accounts, dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, uuid, bigint)
    FROM
        PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
        dayu_staged_primary_bind_executor, dayu_staged_primary_parent_reader,
        dayu_staged_primary_invocation_owner;

GRANT EXECUTE ON FUNCTION dayu_platform.admit_model_budget_v1(dayu_platform.model_budget_accounts, dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, uuid, bigint)
    TO dayu_platform_function_owner;

ALTER FUNCTION dayu_platform.bind_agent_invocation_v1(dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, dayu_platform.agent_research_invocations, dayu_platform.agent_research_invocation_events)
    OWNER TO dayu_staged_primary_invocation_owner;

REVOKE ALL ON FUNCTION dayu_platform.bind_agent_invocation_v1(dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, dayu_platform.agent_research_invocations, dayu_platform.agent_research_invocation_events)
    FROM
        PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
        dayu_staged_primary_bind_executor, dayu_staged_primary_parent_reader,
        dayu_staged_primary_budget_owner;

GRANT EXECUTE ON FUNCTION dayu_platform.bind_agent_invocation_v1(dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, dayu_platform.agent_research_invocations, dayu_platform.agent_research_invocation_events)
    TO dayu_platform_function_owner;

-- Check effective grants as well as the actual grantor and installed column matrix.
DO $roles$
DECLARE
    admin_oid oid := current_user::pg_catalog.regrole::oid;
    stage_roles oid[] := ARRAY[
        'dayu_staged_primary_bind_executor'::pg_catalog.regrole,
        'dayu_staged_primary_budget_owner'::pg_catalog.regrole,
        'dayu_staged_primary_invocation_owner'::pg_catalog.regrole,
        'dayu_staged_primary_parent_reader'::pg_catalog.regrole
    ];
    guarded_relations oid[] := ARRAY[
        'dayu_platform.agent_research_invocation_events'::pg_catalog.regclass,
        'dayu_platform.agent_research_invocations'::pg_catalog.regclass,
        'dayu_platform.model_budget_accounts'::pg_catalog.regclass,
        'dayu_platform.model_budget_effects'::pg_catalog.regclass,
        'dayu_platform.model_budget_reservations'::pg_catalog.regclass,
        'dayu_platform.model_pricing_snapshots'::pg_catalog.regclass,
        'dayu_platform.provider_billing_accounts'::pg_catalog.regclass,
        'dayu_platform.quant_experiment_units'::pg_catalog.regclass
    ];
    prior_path text := pg_catalog.current_setting('search_path');
    tenant_expr constant text :=
        '((NULLIF(current_setting(''app.tenant_id''::text, true), ''''::text))::uuid = tenant_id)';
    invalid constant text := 'PRIMARY_HOLD_BIND_INSTALL_ACL_INVALID';
BEGIN
    PERFORM pg_catalog.set_config('search_path', 'pg_catalog, pg_temp', true);
    IF EXISTS (
        SELECT FROM pg_catalog.pg_roles r
        WHERE r.oid = ANY(stage_roles)
          AND (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolbypassrls OR r.rolcreaterole
               OR r.rolcreatedb OR r.rolreplication OR r.rolconnlimit <> -1 OR r.rolvaliduntil IS NOT NULL
               OR r.rolconfig IS NOT NULL
               OR EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.roleid, m.member))
               OR NOT pg_catalog.has_schema_privilege(r.oid, 'dayu_platform', 'USAGE')
               OR pg_catalog.has_schema_privilege(r.oid, 'dayu_platform', 'USAGE WITH GRANT OPTION,CREATE')
               OR EXISTS (SELECT FROM pg_catalog.unnest(guarded_relations) rel
                          WHERE pg_catalog.has_table_privilege(
                              r.oid, rel, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')))
    ) OR EXISTS (
        WITH grant_groups AS (
            SELECT * FROM (VALUES
        ('dayu_platform.quant_experiment_units'::pg_catalog.regclass,
         'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'experiment_id', 'experiment_version', 'experiment_config_sha256',
             'decision_batch_id', 'decision_batch_version', 'decision_batch_sha256', 'unit_id',
             'unit_version', 'unit_sha256', 'candidate_id', 'security_id', 'input_snapshot_id',
             'input_snapshot_version', 'input_snapshot_sha256', 'evidence_bundle_id',
             'evidence_bundle_version', 'evidence_bundle_sha256', 'unit_state', 'eligibility_result',
             'ineligible_reason', 'eligibility_policy_version', 'eligibility_policy_sha256',
             'eligibility_input_sha256', 'eligibility_receipt_id', 'eligibility_receipt_version',
             'eligibility_receipt_sha256', 'row_version'
         ]),
        ('dayu_platform.quant_experiment_units'::pg_catalog.regclass,
         'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'UPDATE', ARRAY[
             'row_version'
         ]),
        ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass,
         'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'provider_billing_account_id', 'provider_account_version',
             'provider_account_digest', 'route_digest', 'provider_code', 'state', 'row_version'
         ]),
        ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass,
         'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'UPDATE', ARRAY[
             'row_version'
         ]),
        ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass,
         'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'pricing_snapshot_id', 'pricing_snapshot_version', 'pricing_snapshot_sha256',
             'provider_billing_account_id', 'provider_account_version', 'provider_account_digest',
             'route_digest', 'logical_model', 'physical_model', 'currency', 'currency_minor_exponent',
             'uncached_input_rate_per_million', 'cached_read_input_rate_per_million',
             'cache_creation_input_rate_per_million', 'cache_creation_rate_mode',
             'ordinary_output_rate_per_million', 'reasoning_rate_per_million', 'formula_version',
             'effective_from', 'effective_until', 'config_source_sha256', 'state', 'row_version',
             'created_at', 'sealed_at'
         ]),
        ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass,
         'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'UPDATE', ARRAY[
             'row_version'
         ]),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'provider_billing_account_id',
             'provider_account_version', 'provider_account_digest', 'route_digest',
             'currency_minor_exponent', 'limit_minor', 'terminal_charged_minor',
             'applied_adjustment_minor', 'effective_committed_minor', 'open_hold_minor', 'state',
             'freeze_reason', 'row_version', 'created_at'
         ]),
        ('dayu_platform.model_budget_accounts'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'UPDATE', ARRAY[
             'open_hold_minor', 'row_version'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256', 'max_hold_minor',
             'charged_minor', 'released_minor', 'state', 'row_version', 'created_at', 'settled_at'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'UPDATE', ARRAY[
             'row_version'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'INSERT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256', 'max_hold_minor',
             'charged_minor', 'released_minor', 'state', 'row_version', 'created_at'
         ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256', 'effect_ordinal',
             'effect_kind', 'amount_minor', 'effect_fingerprint', 'resolution_experiment_id',
             'resolution_experiment_version', 'resolution_experiment_config_sha256',
             'resolution_invocation_id', 'resolution_invocation_version', 'resolution_intent_sha256',
             'cost_resolution_id', 'cost_resolution_version', 'cost_resolution_sha256', 'created_at'
         ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
         'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'INSERT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256', 'effect_ordinal',
             'effect_kind', 'amount_minor', 'effect_fingerprint', 'created_at'
         ]),
        ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256', 'max_hold_minor',
             'charged_minor', 'released_minor', 'state', 'row_version', 'created_at', 'settled_at'
         ]),
        ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'budget_account_id', 'budget_account_version', 'period_start', 'period_end',
             'currency', 'budget_policy_sha256', 'reservation_id', 'reservation_fingerprint',
             'budget_subject_id', 'budget_subject_version', 'budget_subject_sha256', 'effect_ordinal',
             'effect_kind', 'amount_minor', 'effect_fingerprint', 'resolution_experiment_id',
             'resolution_experiment_version', 'resolution_experiment_config_sha256',
             'resolution_invocation_id', 'resolution_invocation_version', 'resolution_intent_sha256',
             'cost_resolution_id', 'cost_resolution_version', 'cost_resolution_sha256', 'created_at'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'experiment_id', 'experiment_version', 'experiment_config_sha256',
             'decision_batch_id', 'decision_batch_version', 'decision_batch_sha256', 'unit_id',
             'unit_version', 'unit_sha256', 'candidate_id', 'security_id', 'evidence_bundle_id',
             'evidence_bundle_version', 'evidence_bundle_sha256', 'invocation_id', 'invocation_version',
             'intent_sha256', 'role', 'job_run_id', 'correlation_id', 'reserved_host_run_id',
             'original_invocation_attempt_id', 'original_invocation_attempt_fence',
             'original_invocation_attempt_token_sha256', 'send_authority_id', 'send_authority_fence',
             'send_authority_issued_at', 'send_authority_expires_at',
             'send_authority_request_fingerprint', 'send_authority_fingerprint',
             'authority_sink_key_sha256', 'start_dispatch_version', 'model_policy_version',
             'pricing_snapshot_id', 'pricing_snapshot_version', 'pricing_snapshot_sha256',
             'provider_billing_account_id', 'provider_account_version', 'provider_account_digest',
             'route_digest', 'logical_model', 'physical_model', 'budget_account_id',
             'budget_account_version', 'period_start', 'period_end', 'currency', 'budget_policy_sha256',
             'reservation_id', 'reservation_fingerprint', 'budget_subject_id', 'budget_subject_version',
             'budget_subject_sha256', 'sink_key_sha256', 'binding_fingerprint', 'state', 'row_version',
             'created_at'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'UPDATE', ARRAY[
             'row_version'
         ]),
        ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'INSERT', ARRAY[
             'tenant_id', 'experiment_id', 'experiment_version', 'experiment_config_sha256',
             'decision_batch_id', 'decision_batch_version', 'decision_batch_sha256', 'unit_id',
             'unit_version', 'unit_sha256', 'candidate_id', 'security_id', 'evidence_bundle_id',
             'evidence_bundle_version', 'evidence_bundle_sha256', 'invocation_id', 'invocation_version',
             'intent_sha256', 'role', 'job_run_id', 'correlation_id', 'reserved_host_run_id',
             'original_invocation_attempt_id', 'original_invocation_attempt_fence',
             'original_invocation_attempt_token_sha256', 'model_policy_version', 'pricing_snapshot_id',
             'pricing_snapshot_version', 'pricing_snapshot_sha256', 'provider_billing_account_id',
             'provider_account_version', 'provider_account_digest', 'route_digest', 'logical_model',
             'physical_model', 'budget_account_id', 'budget_account_version', 'period_start',
             'period_end', 'currency', 'budget_policy_sha256', 'reservation_id',
             'reservation_fingerprint', 'budget_subject_id', 'budget_subject_version',
             'budget_subject_sha256', 'sink_key_sha256', 'binding_fingerprint', 'state', 'row_version',
             'created_at'
         ]),
        ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'SELECT', ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version', 'intent_sha256', 'event_ordinal',
             'event_kind', 'event_bytes', 'event_sha256', 'occurred_at'
         ]),
        ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass,
         'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'INSERT', ARRAY[
             'tenant_id', 'invocation_id', 'invocation_version', 'intent_sha256', 'event_ordinal',
             'event_kind', 'event_bytes', 'event_sha256', 'occurred_at'
         ])
            ) expected(rel, grantee, privilege_type, columns)
        ), wanted AS (
            SELECT g.rel::oid, g.grantee::oid, g.privilege_type, col AS attname, admin_oid AS grantor, false AS grantable
            FROM grant_groups g CROSS JOIN LATERAL pg_catalog.unnest(g.columns) col
        ), actual AS (
            SELECT a.attrelid, acl.grantee, acl.privilege_type, a.attname::text, acl.grantor, acl.is_grantable
            FROM pg_catalog.pg_attribute a
            CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) acl
            WHERE a.attrelid = ANY(guarded_relations) AND a.attnum > 0 AND acl.grantee = ANY(stage_roles)
        )
        (SELECT * FROM wanted EXCEPT SELECT * FROM actual)
        UNION ALL
        (SELECT * FROM actual EXCEPT SELECT * FROM wanted)
    ) OR EXISTS (
        WITH wanted AS (
            SELECT rel::oid, name, ARRAY[role_id::oid] AS roles, command,
                   true AS permissive, qual, checks
            FROM (VALUES
                ('dayu_platform.quant_experiment_units'::pg_catalog.regclass,
                 'staged_primary_parent_select_v1', 'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.quant_experiment_units'::pg_catalog.regclass,
                 'staged_primary_parent_lock_v1', 'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'w', tenant_expr, 'false'),
                ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass,
                 'staged_primary_parent_select_v1', 'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.provider_billing_accounts'::pg_catalog.regclass,
                 'staged_primary_parent_lock_v1', 'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'w', tenant_expr, 'false'),
                ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass,
                 'staged_primary_parent_select_v1', 'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.model_pricing_snapshots'::pg_catalog.regclass,
                 'staged_primary_parent_lock_v1', 'dayu_staged_primary_parent_reader'::pg_catalog.regrole, 'w', tenant_expr, 'false'),
                ('dayu_platform.model_budget_accounts'::pg_catalog.regclass,
                 'staged_primary_budget_select_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.model_budget_accounts'::pg_catalog.regclass,
                 'staged_primary_budget_update_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'w', tenant_expr, tenant_expr),
                ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
                 'staged_primary_budget_select_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
                 'staged_primary_budget_lock_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'w', tenant_expr, 'false'),
                ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
                 'staged_primary_budget_insert_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'a', NULL::text, tenant_expr),
                ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
                 'staged_primary_budget_select_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
                 'staged_primary_budget_insert_v1', 'dayu_staged_primary_budget_owner'::pg_catalog.regrole, 'a', NULL::text, tenant_expr),
                ('dayu_platform.model_budget_reservations'::pg_catalog.regclass,
                 'staged_primary_bind_select_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.model_budget_effects'::pg_catalog.regclass,
                 'staged_primary_bind_select_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
                 'staged_primary_bind_select_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
                 'staged_primary_bind_lock_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'w', tenant_expr, 'false'),
                ('dayu_platform.agent_research_invocations'::pg_catalog.regclass,
                 'staged_primary_bind_insert_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'a', NULL::text, tenant_expr),
                ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass,
                 'staged_primary_bind_select_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'r', tenant_expr, NULL::text),
                ('dayu_platform.agent_research_invocation_events'::pg_catalog.regclass,
                 'staged_primary_bind_insert_v1', 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole, 'a', NULL::text, tenant_expr)
            ) expected(rel, name, role_id, command, qual, checks)
        ), actual AS (
            SELECT p.polrelid, p.polname::text, p.polroles, p.polcmd::text, p.polpermissive,
                   pg_catalog.pg_get_expr(p.polqual, p.polrelid, false),
                   pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid, false)
            FROM pg_catalog.pg_policy p
            WHERE p.polrelid = ANY(guarded_relations) AND p.polroles && stage_roles
        )
        (SELECT * FROM wanted EXCEPT SELECT * FROM actual)
        UNION ALL
        (SELECT * FROM actual EXCEPT SELECT * FROM wanted)
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
    END IF;
    PERFORM pg_catalog.set_config('search_path', prior_path, true);
END;
$roles$;

-- Only the original bridge owner and the dedicated owner may execute a lower.
DO $acl$
DECLARE
    root_owner oid := 'dayu_platform_function_owner'::pg_catalog.regrole;
    allowed record;
    invalid constant text := 'PRIMARY_HOLD_BIND_INSTALL_ACL_INVALID';
BEGIN
    FOR allowed IN SELECT * FROM (VALUES

        ('dayu_platform._lock_staged_primary_bind_parents_v1(bytea)'::pg_catalog.regprocedure, 'dayu_staged_primary_parent_reader'::pg_catalog.regrole),
        ('dayu_platform._lock_staged_primary_budget_v1(bytea, uuid, bigint, text)'::pg_catalog.regprocedure, 'dayu_staged_primary_budget_owner'::pg_catalog.regrole),
        ('dayu_platform._lock_staged_primary_invocation_v1(bytea)'::pg_catalog.regprocedure, 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole),
        ('dayu_platform.admit_model_budget_v1(dayu_platform.model_budget_accounts, dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, uuid, bigint)'::pg_catalog.regprocedure, 'dayu_staged_primary_budget_owner'::pg_catalog.regrole),
        ('dayu_platform.bind_agent_invocation_v1(dayu_platform.model_budget_reservations, dayu_platform.model_budget_effects, dayu_platform.agent_research_invocations, dayu_platform.agent_research_invocation_events)'::pg_catalog.regprocedure, 'dayu_staged_primary_invocation_owner'::pg_catalog.regrole)

    ) expected(routine, owner)
    LOOP
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_proc p
            WHERE p.oid = allowed.routine AND p.proowner = allowed.owner
              AND p.prosecdef AND p.provolatile = 'v' AND p.proparallel = 'u'
              AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform', 'row_security=on']
              AND pg_catalog.has_function_privilege(root_owner, p.oid, 'EXECUTE')
              AND NOT pg_catalog.has_function_privilege(root_owner, p.oid, 'EXECUTE WITH GRANT OPTION')
              AND NOT EXISTS (
                  SELECT FROM pg_catalog.pg_roles r
                  WHERE r.oid IN (
                      'dayu_platform_app'::pg_catalog.regrole, 'dayu_platform_audit'::pg_catalog.regrole,
                      'dayu_platform_system_executor'::pg_catalog.regrole, 'dayu_staged_primary_bind_executor'::pg_catalog.regrole,
                      'dayu_staged_primary_parent_reader'::pg_catalog.regrole,
                      'dayu_staged_primary_budget_owner'::pg_catalog.regrole,
                      'dayu_staged_primary_invocation_owner'::pg_catalog.regrole)
                    AND r.oid <> allowed.owner AND pg_catalog.has_function_privilege(r.oid, p.oid, 'EXECUTE')
              )
              AND NOT EXISTS (
                  WITH actual AS (
                      SELECT * FROM pg_catalog.aclexplode(
                          COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner)))
                  ), expected AS (
                      SELECT * FROM pg_catalog.aclexplode(pg_catalog.acldefault('f', p.proowner))
                      UNION ALL SELECT p.proowner, root_owner, 'EXECUTE'::text, false
                  )
                  (SELECT * FROM actual EXCEPT SELECT * FROM expected WHERE grantee <> 0)
                  UNION ALL
                  (SELECT * FROM expected WHERE grantee <> 0 EXCEPT SELECT * FROM actual)
              )
        ) THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = invalid;
        END IF;
    END LOOP;
END;
$acl$;
