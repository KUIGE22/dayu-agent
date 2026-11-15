-- Staged native Q48/G04 SELL T0 transition. Run as the direct installer in a
-- quiescent migration transaction after Q48, O14, and the SELL T0 witness module.
-- This does not release a public producer or rewrite any frozen source artifact.
-- Prepare BUY, O15, and SELL admission before installing. Their original public
-- profiles keep the original routine pins and reject the live successors here.
CREATE FUNCTION dayu_shadow_execution._sell_fill_t0_native_routines_v1()
RETURNS TABLE(signature text,predecessor_sha256 text,successor_sha256 text,return_type text,settings text[])
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    VALUES
    ('dayu_platform.guard_q048_storage_v1()',
        '0fe1b749cd09a801cdbe7153b3f054c9e8bada65cc8c35f26ba37a5cdebf56db',
        'cfd7cf4020d36df0c710d7c662333082fee4dbcff9f98cb1797dd4960710f568','pg_catalog.trigger',
        ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
    ('dayu_platform._ledger_effect_operation_v2(uuid,uuid,bigint)',
        '34ed77142e6c84480366e2ede4e9be6b4aa986e59d8ff1f93fb6b9baf5a11f87',
        '58a4e5bbf7352765a970f1a191c8a7b2c7b28ede17163385061dc988c66ce775','pg_catalog.json',
        ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']),
    ('dayu_platform._ledger_native_effect_operation_v1_internal(uuid,uuid,bigint,dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])',
        '7cc6c8c37878878cbe1baea25a5aa8134c0bec2ad8c4b5121ca0c7f27b9bd5a8',
        'eb382a048f749e27bbf642eb039835ebd46a2f29c7fc7f27afee1b6fb6a932aa','pg_catalog.json',
        ARRAY['search_path=pg_catalog, dayu_platform','row_security=on','TimeZone=UTC']),
    ('dayu_platform._post_ledger_transaction_v1_internal(dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[])',
        'd5a02b72279c4a8fc13bf2cb89b2d9f8143d14246f118253b55d285920e635ee',
        'd5a02b72279c4a8fc13bf2cb89b2d9f8143d14246f118253b55d285920e635ee','dayu_platform.shadow_ledger_transactions[]',
        ARRAY['search_path=pg_catalog, dayu_platform','row_security=on','TimeZone=UTC'])
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_t0_native_v1(p_successor boolean DEFAULT true)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    invalid constant text:='SHADOW_SELL_T0_NATIVE_DEPLOYMENT_INVALID';
BEGIN
    IF p_successor IS NULL OR pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR pg_catalog.current_setting('session_replication_role',true) IS DISTINCT FROM 'origin'
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure('dayu_shadow_execution._sell_fill_t0_native_routines_v1()')
          AND p.prokind='f' AND p.proretset AND p.prorettype='pg_catalog.record'::pg_catalog.regtype
          AND NOT p.prosecdef AND NOT p.proisstrict AND p.provolatile='i' AND p.proparallel='u' AND p.proowner=owner_oid
          AND p.prolang=(SELECT oid FROM pg_catalog.pg_language WHERE lanname='sql')
          AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp']
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
                          WHERE a.grantee<>owner_oid)
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
              ='b820bc1fd413857798a775ab6d008c436046fd6a7b024d141884feefc4b8e03b'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_class c
        WHERE c.oid=pg_catalog.to_regclass('dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1')
          AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity AND c.relowner<>owner_oid
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='native pin and witness storage';
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_shadow_execution._sell_fill_t0_native_routines_v1() e
        LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(e.signature)
        WHERE p.oid IS NULL OR p.prokind<>'f' OR p.proretset OR p.proisstrict OR NOT p.prosecdef
           OR p.provolatile<>'v' OR p.proparallel<>'u' OR p.pronargdefaults<>0 OR p.proowner<>owner_oid
           OR p.prorettype IS DISTINCT FROM pg_catalog.to_regtype(e.return_type)
           OR p.prolang IS DISTINCT FROM (SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
           OR p.proconfig IS DISTINCT FROM e.settings
           OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
                     WHERE a.grantee<>owner_oid)
           OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
              IS DISTINCT FROM (CASE WHEN p_successor THEN e.successor_sha256 ELSE e.predecessor_sha256 END)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='native routine roster';
    END IF;

    IF EXISTS (
        SELECT 1 FROM (VALUES
           ('dayu_platform.unit_arm_continuation_checkpoints','tr_q048_storage_v1','dayu_platform.guard_q048_storage_v1()',27,false),
           ('dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1','tr_sell_t0_witness_immutable',
            'dayu_shadow_execution._immutable_request_v1()',27,false),
           ('dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1','tr_sell_t0_witness_no_truncate',
            'dayu_shadow_execution._immutable_request_v1()',34,false),
           ('dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1','ct_sell_t0_witness_commit',
            'dayu_shadow_execution._require_sell_fill_t0_witness_commit_v1()',5,true)
        ) e(relation,trigger_name,signature,event_mask,deferred)
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_trigger t
            WHERE (t.tgrelid,t.tgname::text,t.tgfoid)
                 =(pg_catalog.to_regclass(e.relation),e.trigger_name,pg_catalog.to_regprocedure(e.signature))
              AND NOT t.tgisinternal AND t.tgenabled='A' AND t.tgtype=e.event_mask AND t.tgqual IS NULL
              AND t.tgattr::text='' AND t.tgnargs=0
              AND (t.tgconstraint<>0,t.tgdeferrable,t.tginitdeferred)=(e.deferred,e.deferred,e.deferred)
        )
    ) OR EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_fills)',
             '57277247483dc2a13e903fa122351a138776799f8db0ab06c6057d970c5ef4a4','i',false,true,'plpgsql','pg_catalog.record'),
            ('dayu_shadow_execution._read_sell_fill_t0_native_evidence_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders)',
             'ee3f039c155ce49db7664f6c7be35cc000c2652a2de81f1ce41c665119a0c120','s',false,true,'plpgsql','pg_catalog.record'),
            ('dayu_shadow_execution._sell_fill_t0_witness_hash_v1(dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1,json)',
             '6cb67aff7366cc116eeaf451154122cbfe74ed086a65a2e1c94b42c160f843c4','i',false,false,'sql','pg_catalog.bpchar'),
            ('dayu_shadow_execution._read_sell_fill_t0_anchor_v1(dayu_platform.execution_effect_bundles)',
             'c371b6a0573d16dde53c7f728741f669c7e71351c19f3a2e4ae3b78bb2f7a02e','s',false,false,'plpgsql','dayu_platform.shadow_projection_receipts'),
            ('dayu_shadow_execution._assert_sell_fill_t0_no_q21_v1(dayu_platform.execution_effect_bundles)',
             'c29a6a6cefea45116a4e6be642d165269cf7e547ea0fb47d756a68c1b5c62a8e','s',false,false,'plpgsql','pg_catalog.void'),
            ('dayu_shadow_execution._record_sell_fill_t0_checkpoint_witness_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,dayu_platform.shadow_fills,bytea)',
             '75516b35e6abb892e786642838c74585b9e43abd4b8d89f622be5a1db1d1b006','v',false,false,'plpgsql','dayu_platform.unit_arm_continuation_checkpoints'),
            ('dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(dayu_platform.execution_effect_bundles,json)',
             'f2ac6194a4cf4b63ebb224ee8f0d86c846d57b8315366a1bccd2a533b90c739e','s',false,false,'plpgsql','pg_catalog.void'),
            ('dayu_shadow_execution._assert_sell_fill_t0_checkpoint_cas_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.unit_arm_continuation_checkpoints)',
             '11859bf1ec2e7afe373bf8702b57a9f2ac6dd45d6a30f57bc531e4d2a468bf02','s',false,false,'plpgsql','pg_catalog.void'),
            ('dayu_shadow_execution._require_sell_fill_t0_witness_commit_v1()',
             '243f6864c177599b6ba67641a2c37a0a7a50f0253be25d6d80d068e0832ff887','v',true,false,'plpgsql','pg_catalog.trigger')
        ) e(signature,source_sha256,volatility,definer,retset,routine_language,return_type)
        LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(e.signature)
        WHERE p.oid IS NULL OR p.prokind<>'f' OR p.proretset IS DISTINCT FROM e.retset
           OR p.proisstrict OR p.prosecdef IS DISTINCT FROM e.definer
           OR p.proowner<>owner_oid OR p.provolatile::text IS DISTINCT FROM e.volatility OR p.proparallel<>'u'
           OR p.pronargdefaults<>0 OR p.prorettype IS DISTINCT FROM pg_catalog.to_regtype(e.return_type)
           OR p.prolang IS DISTINCT FROM (SELECT oid FROM pg_catalog.pg_language WHERE lanname=e.routine_language)
           OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
           OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
                      WHERE a.grantee<>owner_oid)
           OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM e.source_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='native transition binding';
    END IF;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._sell_fill_t0_native_routines_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_t0_native_v1(boolean) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._sell_fill_t0_native_routines_v1(),
    dayu_shadow_execution._assert_sell_fill_t0_native_v1(boolean)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

DO $install$
DECLARE
    patch record;
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    successor text;
    q48_marker constant text:='    -- C_FIRST_TREATMENT';
    q48_branch constant text:=$q48$    -- Exact staged same-day SELL close with a transaction-bound native witness.
    IF (OLD.state = 'PROPOSAL_INCLUDED' AND NEW.state = 'SETTLED' AND NEW.last_effect_kind = 'FILL') IS TRUE THEN
        PERFORM dayu_shadow_execution._assert_sell_fill_t0_checkpoint_cas_v1(OLD,NEW);
        RETURN NEW;
    END IF;
$q48$;
    child_edge constant text:=$edge$'C_REVOKE_EARLY')) IS NOT TRUE OR$edge$;
    child_edge_successor constant text:=$edge$'C_REVOKE_EARLY','C_SELL_FILL_T0_SETTLED')) IS NOT TRUE OR$edge$;
    child_marker constant text:='-- 这14个字面code仍PROPOSED_NOT_ADOPTED；具体edge证明、历史capture与本次0/1 population尚无实际body，安装硬阻塞。';
    child_branch constant text:=$child$IF detail->>'edge'='C_SELL_FILL_T0_SETTLED' THEN
 PERFORM dayu_shadow_execution._assert_sell_fill_t0_checkpoint_child_v1(e,entry);
END IF;
$child$;
    invalid constant text:='SHADOW_SELL_T0_NATIVE_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    LOCK TABLE dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,
        dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings,
        dayu_shadow_execution.sell_fill_t0_checkpoint_witnesses_v1 IN ACCESS EXCLUSIVE MODE;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_native_v1(false);
    FOR patch IN SELECT r.* FROM dayu_shadow_execution._sell_fill_t0_native_routines_v1() r
                 WHERE r.predecessor_sha256<>r.successor_sha256 LOOP
        SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(patch.signature);
        IF patch.signature='dayu_platform.guard_q048_storage_v1()' THEN
            successor:=pg_catalog.replace(original.prosrc,q48_marker,q48_branch||q48_marker);
        ELSE
            successor:=pg_catalog.replace(pg_catalog.replace(original.prosrc,child_edge,child_edge_successor),
                child_marker,child_branch||child_marker);
        END IF;
        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(successor,'UTF8')),'hex')
           IS DISTINCT FROM patch.successor_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature;
        END IF;
        EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),original.prosrc,successor);
        EXECUTE 'SELECT p.* FROM pg_catalog.pg_proc p WHERE p.oid=$1' INTO STRICT installed USING original.oid;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (pg_catalog.to_jsonb(installed)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=patch.signature;
        END IF;
    END LOOP;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_native_v1(true);
END;
$install$;
