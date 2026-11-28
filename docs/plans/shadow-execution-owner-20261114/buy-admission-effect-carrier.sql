-- 首笔正向 BUY 的 Q66/Q16 写入前载体。依赖冻结 009 投影配方和原 O44 经济锚点规划。
-- 调用方先取得原 Job、slot、Q48、Q15、Q16、Q17 锁，验证 PRE_E 来源和实际子项计划。
CREATE FUNCTION dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(
    p_line dayu_platform.trade_proposal_lines,p_risk dayu_platform.risk_verdicts,
    p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,p_portfolio dayu_platform.shadow_portfolios,
    p_cash dayu_platform.shadow_cash_accounts,p_lots dayu_platform.shadow_position_lots[],
    p_operation_key char(64),p_effect_id uuid,p_reserve_amount numeric,p_created_at timestamptz
) RETURNS TABLE (
    effect_before_roots dayu_platform.execution_effect_bundles,
    cash_before dayu_platform.shadow_cash_accounts[],cash_after_markers dayu_platform.shadow_cash_accounts[],
    lot_before dayu_platform.shadow_position_lots[],lot_after dayu_platform.shadow_position_lots[],
    mutated_cash uuid[],mutated_lots uuid[]
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual_line dayu_platform.trade_proposal_lines%ROWTYPE;
    actual_risk dayu_platform.risk_verdicts%ROWTYPE;
    actual_checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    actual_portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    actual_cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    actual_lots dayu_platform.shadow_position_lots[];
    changed_cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    invalid constant text:='SHADOW_BUY_ADMISSION_EFFECT_CARRIER_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_line.tenant_id);
    IF (p_line.line_ordinal=0 AND p_line.line_disposition='ACTIONABLE'
        AND p_line.proposed_target_quantity>p_line.current_quantity AND p_risk.verdict='ACCEPT'
        AND p_risk.accepted_delta_quantity=p_line.proposed_target_quantity-p_line.current_quantity
        AND p_risk.current_quantity=p_line.current_quantity
        AND p_risk.accepted_target_quantity=p_line.proposed_target_quantity
        AND p_risk.proposal_line_ordinal=p_line.line_ordinal AND p_risk.proposal_line_sha256=p_line.line_sha256
        AND p_checkpoint.state='PROPOSAL_INCLUDED' AND p_checkpoint.row_version>=2 AND p_checkpoint.closed_at IS NULL
        AND p_checkpoint.failure_code IS NULL AND p_checkpoint.supersession_version=0
        AND p_checkpoint.proposal_id IS NULL AND p_checkpoint.created_effect_bundle_id IS NULL
        AND p_checkpoint.last_effect_bundle_id IS NULL
        AND p_checkpoint.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(p_checkpoint)
        AND p_portfolio.state='OPEN' AND p_portfolio.head_economic_commit_ordinal=1
        AND p_cash.creation_origin='OPENING' AND p_cash.currency=p_portfolio.base_currency
        AND p_cash.ledger_cursor=0 AND p_cash.row_version=0 AND p_cash.reserved_minor=0
        AND p_reserve_amount>0 AND p_reserve_amount<1e26::numeric
        AND p_reserve_amount=pg_catalog.trunc(p_reserve_amount) AND p_cash.balance_minor>=p_reserve_amount
        AND p_operation_key COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect_id IS NOT NULL AND pg_catalog.isfinite(p_created_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT l.* INTO STRICT actual_line FROM dayu_platform.trade_proposal_lines l
    WHERE (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256,l.line_ordinal,l.line_sha256)
        = (p_line.tenant_id,p_line.proposal_id,p_line.proposal_version,p_line.proposal_sha256,p_line.line_ordinal,p_line.line_sha256);
    SELECT r.* INTO STRICT actual_risk FROM dayu_platform.risk_verdicts r
    WHERE (r.tenant_id,r.risk_verdict_id,r.verdict_sha256)=(p_line.tenant_id,p_risk.risk_verdict_id,p_risk.verdict_sha256);
    SELECT q.* INTO STRICT actual_checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(p_line.tenant_id,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version);
    SELECT p.* INTO STRICT actual_portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version)=(p_line.tenant_id,p_portfolio.portfolio_id,p_portfolio.portfolio_version);
    SELECT c.* INTO STRICT actual_cash FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.currency)
        = (p_line.tenant_id,p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256,p_portfolio.base_currency);
    SELECT COALESCE(pg_catalog.array_agg(l ORDER BY l.lot_id),ARRAY[]::dayu_platform.shadow_position_lots[])
    INTO actual_lots FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
        = (p_line.tenant_id,p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256);
    IF ROW(actual_line,actual_risk,actual_checkpoint,actual_portfolio,actual_cash,actual_lots)
        IS DISTINCT FROM ROW(p_line,p_risk,p_checkpoint,p_portfolio,p_cash,p_lots) THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_BUY_ADMISSION_EFFECT_SOURCE_CHANGED';
    END IF;
    IF (ROW(p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
            p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256)
        = ROW(p_portfolio.experiment_id,p_portfolio.experiment_version,p_portfolio.experiment_config_sha256,
              p_portfolio.arm_id,p_portfolio.arm_code,p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256)
        AND ROW(p_risk.experiment_id,p_risk.experiment_version,p_risk.experiment_config_sha256,
                p_risk.arm_id,p_risk.arm_code,p_risk.portfolio_id,p_risk.portfolio_version,p_risk.portfolio_sha256,
                p_risk.decision_batch_id,p_risk.decision_batch_version,p_risk.decision_batch_sha256,
                p_risk.unit_id,p_risk.unit_version,p_risk.unit_sha256,p_risk.candidate_id,p_risk.security_id,
                p_risk.proposal_id,p_risk.proposal_version,p_risk.proposal_sha256)
            = ROW(p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
                  p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256,
                  p_line.decision_batch_id,p_line.decision_batch_version,p_line.decision_batch_sha256,
                  p_line.unit_id,p_line.unit_version,p_line.unit_sha256,p_line.candidate_id,p_line.security_id,
                  p_line.proposal_id,p_line.proposal_version,p_line.proposal_sha256)
        AND ROW(p_checkpoint.experiment_id,p_checkpoint.experiment_version,p_checkpoint.experiment_config_sha256,
                p_checkpoint.arm_id,p_checkpoint.arm_code,p_checkpoint.portfolio_id,p_checkpoint.portfolio_version,p_checkpoint.portfolio_sha256,
                p_checkpoint.decision_batch_id,p_checkpoint.decision_batch_version,p_checkpoint.decision_batch_sha256,
                p_checkpoint.unit_id,p_checkpoint.unit_version,p_checkpoint.unit_sha256,p_checkpoint.candidate_id,p_checkpoint.security_id)
            = ROW(p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
                  p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256,
                  p_line.decision_batch_id,p_line.decision_batch_version,p_line.decision_batch_sha256,
                  p_line.unit_id,p_line.unit_version,p_line.unit_sha256,p_line.candidate_id,p_line.security_id)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    effect_before_roots.tenant_id:=p_line.tenant_id;
    effect_before_roots.experiment_id:=p_line.experiment_id;
    effect_before_roots.experiment_version:=p_line.experiment_version;
    effect_before_roots.experiment_config_sha256:=p_line.experiment_config_sha256;
    effect_before_roots.decision_batch_id:=p_line.decision_batch_id;
    effect_before_roots.decision_batch_version:=p_line.decision_batch_version;
    effect_before_roots.decision_batch_sha256:=p_line.decision_batch_sha256;
    effect_before_roots.arm_id:=p_line.arm_id;
    effect_before_roots.arm_code:=p_line.arm_code;
    effect_before_roots.portfolio_id:=p_line.portfolio_id;
    effect_before_roots.portfolio_version:=p_line.portfolio_version;
    effect_before_roots.portfolio_sha256:=p_line.portfolio_sha256;
    effect_before_roots.unit_id:=p_line.unit_id;
    effect_before_roots.unit_version:=p_line.unit_version;
    effect_before_roots.unit_sha256:=p_line.unit_sha256;
    effect_before_roots.candidate_id:=p_line.candidate_id;
    effect_before_roots.security_id:=p_line.security_id;
    effect_before_roots.execution_window_id:=p_checkpoint.execution_window_id;
    effect_before_roots.effect_kind:='ADMISSION';
    effect_before_roots.effect_ordinal:=0;
    effect_before_roots.execution_effect_bundle_id:=p_effect_id;
    effect_before_roots.effect_bundle_version:=1;
    effect_before_roots.proposal_id:=p_line.proposal_id;
    effect_before_roots.proposal_version:=p_line.proposal_version;
    effect_before_roots.proposal_sha256:=p_line.proposal_sha256;
    effect_before_roots.risk_verdict_id:=p_risk.risk_verdict_id;
    effect_before_roots.verdict_sha256:=p_risk.verdict_sha256;
    effect_before_roots.effect_key_sha256:=p_operation_key;
    effect_before_roots.economic_commit_ordinal:=2;
    effect_before_roots.expected_order_event_count:=2;
    effect_before_roots.expected_fill_count:=0;
    effect_before_roots.expected_fee_accrual_count:=0;
    effect_before_roots.expected_admission_reservation_membership_count:=1;
    effect_before_roots.expected_reservation_delta_count:=1;
    effect_before_roots.expected_ledger_transaction_count:=1;
    effect_before_roots.expected_ledger_posting_count:=2;
    effect_before_roots.expected_settlement_obligation_count:=0;
    effect_before_roots.expected_checkpoint_count:=0;
    effect_before_roots.expected_reversal_manifest_count:=0;
    effect_before_roots.expected_cash_created_count:=0;
    effect_before_roots.expected_cash_updated_count:=1;
    effect_before_roots.expected_lot_created_count:=0;
    effect_before_roots.expected_lot_updated_count:=0;
    effect_before_roots.expected_child_count:=8;
    effect_before_roots.created_at:=p_created_at;

    changed_cash:=p_cash;
    changed_cash.reserved_minor:=p_reserve_amount;
    changed_cash.ledger_cursor:=p_cash.ledger_cursor+1;
    changed_cash.row_version:=p_cash.row_version+1;
    changed_cash.last_decision_batch_id:=p_line.decision_batch_id;
    changed_cash.last_decision_batch_version:=p_line.decision_batch_version;
    changed_cash.last_decision_batch_sha256:=p_line.decision_batch_sha256;
    changed_cash.last_unit_id:=p_line.unit_id;
    changed_cash.last_unit_version:=p_line.unit_version;
    changed_cash.last_unit_sha256:=p_line.unit_sha256;
    changed_cash.last_candidate_id:=p_line.candidate_id;
    changed_cash.last_security_id:=p_line.security_id;
    changed_cash.last_execution_window_id:=p_checkpoint.execution_window_id;
    changed_cash.last_effect_kind:='ADMISSION';
    changed_cash.last_effect_ordinal:=0;
    changed_cash.last_effect_bundle_id:=p_effect_id;
    changed_cash.last_effect_bundle_version:=1;
    -- 仅这两个空值由冻结 009 配方替换为当前效果及投影摘要。
    changed_cash.last_effect_bundle_sha256:=NULL;
    changed_cash.projection_sha256:=NULL;
    cash_before:=ARRAY[p_cash];
    cash_after_markers:=ARRAY[changed_cash];
    lot_before:=p_lots;
    lot_after:=p_lots;
    mutated_cash:=ARRAY[p_cash.cash_account_id];
    mutated_lots:=ARRAY[]::uuid[];
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_buy_admission_child_carrier_v1(
    p_effect dayu_platform.execution_effect_bundles,p_cash_before dayu_platform.shadow_cash_accounts,
    p_cash_after dayu_platform.shadow_cash_accounts,p_manifest bytea
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    doc jsonb;
    fx jsonb;
    family record;
    item record;
    cash_entry jsonb;
    invalid constant text:='SHADOW_BUY_ADMISSION_CHILD_CARRIER_INVALID';
BEGIN
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(p_manifest)::jsonb;
    fx:=pg_catalog.jsonb_build_object(
        'tenant_id',p_effect.tenant_id,'experiment_id',p_effect.experiment_id,'experiment_version',p_effect.experiment_version,
        'experiment_config_sha256',p_effect.experiment_config_sha256,'arm_id',p_effect.arm_id,'arm_code',p_effect.arm_code,
        'portfolio_id',p_effect.portfolio_id,'portfolio_version',p_effect.portfolio_version,'portfolio_sha256',p_effect.portfolio_sha256,
        'decision_batch_id',p_effect.decision_batch_id,'decision_batch_version',p_effect.decision_batch_version,
        'decision_batch_sha256',p_effect.decision_batch_sha256,'unit_id',p_effect.unit_id,'unit_version',p_effect.unit_version,
        'unit_sha256',p_effect.unit_sha256,'candidate_id',p_effect.candidate_id,'security_id',p_effect.security_id,
        'execution_window_id',p_effect.execution_window_id,'effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,
        'execution_effect_bundle_id',p_effect.execution_effect_bundle_id,'effect_bundle_version',p_effect.effect_bundle_version);
    IF pg_catalog.jsonb_typeof(doc) IS DISTINCT FROM 'object'
       OR doc-ARRAY['schema','operation','families','transaction_plan'] IS DISTINCT FROM '{}'::jsonb
       OR doc->'schema' IS DISTINCT FROM '{"schema_name":"investment.effect-child-manifest-ledger-v2","schema_version":1}'::jsonb
       OR doc->'operation' IS DISTINCT FROM fx
       OR pg_catalog.jsonb_typeof(doc->'families') IS DISTINCT FROM 'object'
       OR pg_catalog.jsonb_typeof(doc->'transaction_plan') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF pg_catalog.jsonb_array_length(doc->'transaction_plan')<>1 OR
        (SELECT pg_catalog.count(*) FROM pg_catalog.jsonb_object_keys(doc->'families'))<>14 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR family IN SELECT * FROM (VALUES
        ('order_events',2),('fills',0),('fees',0),('admission_members',1),('reservation_deltas',1),
        ('ledger_transactions',1),('ledger_postings',2),('settlement_obligations',0),('checkpoints',0),
        ('reversal_manifests',0),('cash_created',0),('cash_updated',1),('lots_created',0),('lots_updated',0)
    ) AS f(name,expected_count) LOOP
        IF pg_catalog.jsonb_typeof(doc->'families'->family.name) IS DISTINCT FROM 'array' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF pg_catalog.jsonb_array_length(doc->'families'->family.name)<>family.expected_count THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        FOR item IN SELECT value,ordinality FROM pg_catalog.jsonb_array_elements(doc->'families'->family.name)
            WITH ORDINALITY LOOP
            IF pg_catalog.jsonb_typeof(item.value) IS DISTINCT FROM 'object'
               OR item.value-ARRAY['child_ordinal','identity','detail'] IS DISTINCT FROM '{}'::jsonb
               OR item.value->'child_ordinal' IS DISTINCT FROM pg_catalog.to_jsonb(item.ordinality-1)
               OR pg_catalog.jsonb_typeof(item.value->'identity') IS DISTINCT FROM 'object'
               OR pg_catalog.jsonb_typeof(item.value->'detail') IS DISTINCT FROM 'object' THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END LOOP;
    END LOOP;
    cash_entry:=doc->'families'->'cash_updated'->0;
    IF cash_entry->'identity' IS DISTINCT FROM pg_catalog.jsonb_build_object(
        'tenant_id',p_cash_before.tenant_id,'experiment_id',p_cash_before.experiment_id,
        'experiment_version',p_cash_before.experiment_version,'experiment_config_sha256',p_cash_before.experiment_config_sha256,
        'arm_id',p_cash_before.arm_id,'arm_code',p_cash_before.arm_code,'portfolio_id',p_cash_before.portfolio_id,
        'portfolio_version',p_cash_before.portfolio_version,'portfolio_sha256',p_cash_before.portfolio_sha256,
        'cash_account_id',p_cash_before.cash_account_id)
       OR cash_entry->'detail' IS DISTINCT FROM pg_catalog.jsonb_build_object(
        'before_version',p_cash_before.row_version,'after_version',p_cash_after.row_version,
        'before_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_cash_before.balance_minor)::json,
        'after_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_cash_after.balance_minor)::json,
        'before_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_cash_before.reserved_minor)::json,
        'after_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_cash_after.reserved_minor)::json) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(
    p_rule dayu_fill_control.admission_recipe_rule_v1,p_effect dayu_platform.execution_effect_bundles,
    p_portfolio dayu_platform.shadow_portfolios,p_cash_before dayu_platform.shadow_cash_accounts[],
    p_cash_after_markers dayu_platform.shadow_cash_accounts[],p_lots dayu_platform.shadow_position_lots[],
    p_pre_e_bytes bytea,p_child_manifest bytea,p_anchor dayu_platform.shadow_projection_receipts
) RETURNS TABLE (
    effect dayu_platform.execution_effect_bundles,cash_after dayu_platform.shadow_cash_accounts,
    projection_roots dayu_fill_control.admission_recipe_roots_v1
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    pre_e json;
    intent_root char(64);
    expected_operation char(64);
    expected_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    before_cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    marked_cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    changed_ids uuid[];
    expanded dayu_fill_control.admission_recipe_expansion_v1;
    invalid constant text:='SHADOW_BUY_ADMISSION_EFFECT_CARRIER_INVALID';
BEGIN
    PERFORM dayu_fill_control._assert_fill_config_tenant_v1(p_effect.tenant_id);
    pre_e:=dayu_platform.parse_pg_retained_canonical_document_v1(p_pre_e_bytes);
    IF pg_catalog.cardinality(p_cash_before) IS DISTINCT FROM 1
       OR pg_catalog.cardinality(p_cash_after_markers) IS DISTINCT FROM 1
       OR pg_catalog.array_lower(p_cash_before,1) IS DISTINCT FROM 1
       OR pg_catalog.array_lower(p_cash_after_markers,1) IS DISTINCT FROM 1
       OR p_lots IS NULL OR p_effect.child_manifest_bytes IS NOT NULL OR p_effect.child_manifest_root_sha256 IS NOT NULL
       OR p_portfolio.head_economic_commit_ordinal IS DISTINCT FROM 1 OR p_effect.economic_commit_ordinal IS DISTINCT FROM 2
       OR ROW(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
              p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256)
          IS DISTINCT FROM
          ROW(p_portfolio.tenant_id,p_portfolio.experiment_id,p_portfolio.experiment_version,p_portfolio.experiment_config_sha256,
              p_portfolio.arm_id,p_portfolio.arm_code,p_portfolio.portfolio_id,p_portfolio.portfolio_version,p_portfolio.portfolio_sha256)
       OR ROW(p_effect.effect_kind,p_effect.effect_ordinal,p_effect.effect_bundle_version,
              p_effect.expected_order_event_count,p_effect.expected_fill_count,p_effect.expected_fee_accrual_count,
              p_effect.expected_admission_reservation_membership_count,p_effect.expected_reservation_delta_count,
              p_effect.expected_ledger_transaction_count,p_effect.expected_ledger_posting_count,p_effect.expected_settlement_obligation_count,
              p_effect.expected_checkpoint_count,p_effect.expected_reversal_manifest_count,p_effect.expected_cash_created_count,
              p_effect.expected_cash_updated_count,p_effect.expected_lot_created_count,p_effect.expected_lot_updated_count,
              p_effect.expected_child_count)
          IS DISTINCT FROM ROW('ADMISSION'::varchar,0,1::bigint,2,0,0,1,1,1,2,0,0,0,0,1,0,0,8)
       OR pg_catalog.json_typeof(pre_e) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF pg_catalog.json_array_length(pre_e)<>18 OR (pre_e->0)::jsonb IS DISTINCT FROM
       '[{"name":"schema_version","sql_type":"integer","value":5}]'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    intent_root:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_PRE_E_INTENT_V5',p_pre_e_bytes);
    expected_operation:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_OPERATION_KEY_V5',pg_catalog.convert_to(intent_root::text,'UTF8'));
    IF p_effect.effect_key_sha256 IS DISTINCT FROM expected_operation
       OR p_effect.execution_effect_bundle_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to('ADMISSION_EFFECT_V5:'||intent_root::text,'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected_anchor:=dayu_platform._economic_plan_authority_v1_internal(
        p_portfolio,expected_operation,'ADMISSION',p_pre_e_bytes,p_effect.created_at);
    IF p_anchor IS DISTINCT FROM expected_anchor THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_EFFECT_ANCHOR_INVALID';
    END IF;

    before_cash:=p_cash_before[1];
    marked_cash:=p_cash_after_markers[1];
    IF (before_cash.creation_origin='OPENING' AND before_cash.row_version=0 AND before_cash.ledger_cursor=0
        AND before_cash.reserved_minor=0 AND marked_cash.reserved_minor>0 AND marked_cash.reserved_minor<1e26::numeric
        AND marked_cash.reserved_minor<=before_cash.balance_minor) IS NOT TRUE
       OR (pg_catalog.to_jsonb(before_cash)-ARRAY[
            'last_decision_batch_id','last_decision_batch_version','last_decision_batch_sha256',
            'last_unit_id','last_unit_version','last_unit_sha256','last_candidate_id','last_security_id',
            'last_execution_window_id','last_effect_kind','last_effect_ordinal','last_effect_bundle_id',
            'last_effect_bundle_version','last_effect_bundle_sha256','projection_sha256','row_version','ledger_cursor','reserved_minor'])
          IS DISTINCT FROM (pg_catalog.to_jsonb(marked_cash)-ARRAY[
            'last_decision_batch_id','last_decision_batch_version','last_decision_batch_sha256',
            'last_unit_id','last_unit_version','last_unit_sha256','last_candidate_id','last_security_id',
            'last_execution_window_id','last_effect_kind','last_effect_ordinal','last_effect_bundle_id',
            'last_effect_bundle_version','last_effect_bundle_sha256','projection_sha256','row_version','ledger_cursor','reserved_minor']) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._assert_buy_admission_child_carrier_v1(p_effect,before_cash,marked_cash,p_child_manifest);

    effect:=p_effect;
    effect.child_manifest_bytes:=p_child_manifest;
    effect.child_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_CHILD_MANIFEST_V2',p_child_manifest);
    changed_ids:=ARRAY[before_cash.cash_account_id];
    projection_roots:=dayu_fill_control._admission_recipe_roots_v1(
        p_rule,effect,p_cash_before,p_cash_after_markers,p_lots,p_lots,changed_ids,ARRAY[]::uuid[]);
    effect.cash_projection_before_root_sha256:=projection_roots.cash_before_root;
    effect.cash_projection_after_root_sha256:=projection_roots.cash_after_root;
    effect.lot_projection_before_root_sha256:=projection_roots.lot_before_root;
    effect.lot_projection_after_root_sha256:=projection_roots.lot_after_root;
    effect.effect_bundle_sha256:=projection_roots.effect_sha256;
    effect.economic_manifest_root_sha256:=p_anchor.economic_manifest_root_sha256;
    effect.economic_commit_sha256:=p_anchor.economic_commit_sha256;
    expanded:=dayu_fill_control._admission_recipe_expand_v1(
        p_rule,effect,p_cash_before,p_cash_after_markers,p_lots,p_lots,changed_ids,ARRAY[]::uuid[]);
    IF pg_catalog.cardinality(expanded.cash_after) IS DISTINCT FROM 1 OR expanded.lot_after IS DISTINCT FROM p_lots THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    cash_after:=(expanded.cash_after)[1];
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots[],
    char(64),uuid,numeric,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_buy_admission_child_carrier_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,bytea)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(
    dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_portfolios,
    dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],
    bytea,bytea,dayu_platform.shadow_projection_receipts)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots[],
    char(64),uuid,numeric,timestamptz),
    dayu_shadow_execution._assert_buy_admission_child_carrier_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_cash_accounts,bytea),
    dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(
        dayu_fill_control.admission_recipe_rule_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_portfolios,
        dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],
        bytea,bytea,dayu_platform.shadow_projection_receipts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
