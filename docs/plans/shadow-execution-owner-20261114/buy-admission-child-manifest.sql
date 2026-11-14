-- 首笔正额 BUY 的原 G04 子项投影。唯一新规则来自冻结 v5/v8 预约计划。
CREATE FUNCTION dayu_shadow_execution._build_buy_admission_child_manifest_v1(
    p_effect dayu_platform.execution_effect_bundles,p_cash dayu_platform.shadow_cash_accounts,
    p_member dayu_platform.shadow_admission_reservation_memberships,p_reservation_delta json,
    p_order uuid,p_tx dayu_platform.shadow_ledger_transactions,p_posts dayu_platform.shadow_ledger_postings[],p_plan json
) RETURNS bytea LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    WITH scope AS (
        SELECT pg_catalog.jsonb_build_object('tenant_id',p_effect.tenant_id,'experiment_id',p_effect.experiment_id,
            'experiment_version',p_effect.experiment_version,'experiment_config_sha256',p_effect.experiment_config_sha256,
            'arm_id',p_effect.arm_id,'arm_code',p_effect.arm_code,'portfolio_id',p_effect.portfolio_id,
            'portfolio_version',p_effect.portfolio_version,'portfolio_sha256',p_effect.portfolio_sha256) AS portfolio,
            pg_catalog.jsonb_build_object('decision_batch_id',p_effect.decision_batch_id,
                'decision_batch_version',p_effect.decision_batch_version,'decision_batch_sha256',p_effect.decision_batch_sha256,
                'unit_id',p_effect.unit_id,'unit_version',p_effect.unit_version,'unit_sha256',p_effect.unit_sha256,
                'candidate_id',p_effect.candidate_id,'security_id',p_effect.security_id,
                'execution_window_id',p_effect.execution_window_id) AS unit
    ), keys AS (
        SELECT portfolio,portfolio||unit AS scope,
            portfolio||pg_catalog.jsonb_build_object('ledger_transaction_id',p_tx.ledger_transaction_id,
                'transaction_version',p_tx.transaction_version,'security_id',p_tx.security_id) AS ledger,
            dayu_platform.knowledge_numeric_json_v1(p_member.required_amount)::jsonb AS amount
        FROM scope
    )
    SELECT dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object('schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1),
        'operation',k.scope||pg_catalog.jsonb_build_object('effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,
            'execution_effect_bundle_id',p_effect.execution_effect_bundle_id,'effect_bundle_version',p_effect.effect_bundle_version),
        'families',pg_catalog.json_build_object(
            'order_events',(SELECT pg_catalog.json_agg(pg_catalog.json_build_object('child_ordinal',e.ordinal,
                'identity',k.scope||pg_catalog.jsonb_build_object('order_id',p_order,'order_version',1,'event_ordinal',e.ordinal),
                'detail',pg_catalog.json_build_object('event_ordinal',e.ordinal,'event_kind',e.kind)) ORDER BY e.ordinal)
                FROM (VALUES (0,'CREATED'),(1,'ACCEPTED')) e(ordinal,kind)),
            'fills','[]'::json,'fees','[]'::json,
            'admission_members',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',k.scope||pg_catalog.jsonb_build_object('admission_id',p_member.admission_id,'membership_ordinal',0),
                'detail',pg_catalog.json_build_object('membership_ordinal',0,'reservation_purpose',p_member.reservation_purpose,
                    'resource_kind',p_member.resource_kind,'required_amount',k.amount))),
            'reservation_deltas',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',k.scope||pg_catalog.jsonb_build_object('reservation_id',p_member.reservation_id),
                'detail',pg_catalog.json_build_object('delta',p_reservation_delta))),
            'ledger_transactions',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,'identity',k.ledger,
                'detail',pg_catalog.json_build_object('plan',p_plan,'transaction_fingerprint',p_tx.transaction_fingerprint))),
            'ledger_postings',(SELECT pg_catalog.json_agg(pg_catalog.json_build_object('child_ordinal',p.posting_ordinal,
                'identity',k.ledger||pg_catalog.jsonb_build_object('posting_ordinal',p.posting_ordinal),
                'detail',pg_catalog.json_build_object('posting_ordinal',p.posting_ordinal,'posting_sha256',p.posting_sha256))
                ORDER BY p.posting_ordinal) FROM pg_catalog.unnest(p_posts) p),
            'settlement_obligations','[]'::json,'checkpoints','[]'::json,'reversal_manifests','[]'::json,'cash_created','[]'::json,
            'cash_updated',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',k.portfolio||pg_catalog.jsonb_build_object('cash_account_id',p_cash.cash_account_id),
                'detail',pg_catalog.json_build_object('before_version',p_cash.row_version,'after_version',p_cash.row_version+1,
                    'before_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.balance_minor)::json,
                    'after_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.balance_minor)::json,
                    'before_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.reserved_minor)::json,
                    'after_reserved_minor',k.amount))),
            'lots_created','[]'::json,'lots_updated','[]'::json),
        'transaction_plan',pg_catalog.json_build_array(p_plan)),1)
    FROM keys k;
$body$;

ALTER FUNCTION dayu_shadow_execution._build_buy_admission_child_manifest_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,
    dayu_platform.shadow_admission_reservation_memberships,json,uuid,
    dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],json
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._build_buy_admission_child_manifest_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,
    dayu_platform.shadow_admission_reservation_memberships,json,uuid,
    dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],json
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
