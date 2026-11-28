"""用同一领取事务的原生前像验证首笔 BUY Q66/Q16 投影载体。"""

from json import dumps, loads

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import admission_projection_recipe as recipe
from tests.integration.investment import test_b0_buy_admission_pre_e as pre_e
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_admission_intent as intent
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as funding
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.admission_projection_recipe_coinstall import (
    install_admission_projection_recipe_after_fill_config,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PATH = funding._PLAN / "buy-admission-effect-carrier.sql"
_SHA = "b4ba8fee26fd2597aa955b897c7bcc359918a1108c2aaede9af130a39330dd2d"
_BRIDGE = "dayu_shadow_execution._fixture_buy_admission_effect_carrier"
_BRIDGE_ARGS = "(uuid,uuid,uuid,uuid,bigint,text,json,boolean)"
_READ = text(f"SELECT {_BRIDGE}({preflight._ARGS},CAST(:rule AS json),:wrong_anchor)")
_FAMILIES = {
    "order_events": 2,
    "fills": 0,
    "fees": 0,
    "admission_members": 1,
    "reservation_deltas": 1,
    "ledger_transactions": 1,
    "ledger_postings": 2,
    "settlement_obligations": 0,
    "checkpoints": 0,
    "reversal_manifests": 0,
    "cash_created": 0,
    "cash_updated": 1,
    "lots_created": 0,
    "lots_updated": 0,
}
_CASH_IDENTITY = (
    "tenant_id",
    "experiment_id",
    "experiment_version",
    "experiment_config_sha256",
    "arm_id",
    "arm_code",
    "portfolio_id",
    "portfolio_version",
    "portfolio_sha256",
    "cash_account_id",
)
_EFFECT_IDENTITY = (
    *_CASH_IDENTITY[:-1],
    "decision_batch_id",
    "decision_batch_version",
    "decision_batch_sha256",
    "unit_id",
    "unit_version",
    "unit_sha256",
    "candidate_id",
    "security_id",
    "execution_window_id",
    "effect_kind",
    "effect_ordinal",
    "execution_effect_bundle_id",
    "effect_bundle_version",
)


def _install(admin: Engine) -> None:
    """安装冻结配方、载体及调用真实领取和捕获的测试桥。"""
    pre_e._install(admin)
    with admin.begin() as conn:
        install_admission_projection_recipe_after_fill_config(conn)
        conn.exec_driver_sql(codec._pinned(_PATH, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(
            codec._pinned(intent._LEDGER_SOURCE, intent._LEDGER_SHA).decode(), execution_options=archive._NO_PARAMETERS
        )
        family_values = ",".join(f"('{name}',{count})" for name, count in _FAMILIES.items())
        effect_keys = ",".join(f"'{key}'" for key in _EFFECT_IDENTITY)
        cash_keys = ",".join(f"'{key}'" for key in _CASH_IDENTITY)
        conn.exec_driver_sql(
            f"""
            CREATE FUNCTION {_BRIDGE}{_BRIDGE_ARGS} RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
            SET row_security=on SET TimeZone='UTC'
            AS $$
            DECLARE source record; prepared record; final record; planned record;
                    owner_time timestamptz;
                    effect_head dayu_platform.execution_effect_bundles;
                    ledger_head dayu_platform.execution_effect_bundles;
                    cash_old dayu_platform.shadow_cash_accounts;
                    cash_new dayu_platform.shadow_cash_accounts;
                    anchor dayu_platform.shadow_projection_receipts;
                    operation_identity jsonb; cash_identity jsonb; manifest bytea;
            BEGIN
                PERFORM {locked._BRIDGE}($1,$2,$3,$4,$5,$6);
                SELECT * INTO STRICT source FROM {pre_e._PLAN}($1,$2,$3,$4,$5);
                owner_time:=clock_timestamp();
                SELECT * INTO STRICT prepared FROM dayu_shadow_execution._prepare_buy_admission_effect_carrier_v1(
                    source.line,source.risk,source.checkpoint_before,source.portfolio_before,source.cash_before,
                    source.lots_before,source.operation_key,source.effect_id,source.reserve_amount_minor,owner_time);
                effect_head:=prepared.effect_before_roots;
                cash_old:=(prepared.cash_before)[1];
                cash_new:=(prepared.cash_after_markers)[1];
                anchor:=dayu_platform._economic_plan_authority_v1_internal(
                    source.portfolio_before,source.operation_key,'ADMISSION',source.pre_e_bytes,owner_time);
                ledger_head:=effect_head;
                ledger_head.economic_manifest_root_sha256:=anchor.economic_manifest_root_sha256;
                ledger_head.economic_commit_sha256:=anchor.economic_commit_sha256;
                SELECT * INTO STRICT planned FROM dayu_shadow_execution._plan_buy_admission_ledger_v1(
                    ledger_head,source.line,cash_old,source.admission_id,source.reservation_id,
                    source.resource_identity_sha256,source.ledger_transaction_id,source.reserve_amount_minor);
                SELECT jsonb_object_agg(key,value) INTO operation_identity
                FROM jsonb_each(to_jsonb(effect_head)) WHERE key IN ({effect_keys});
                SELECT jsonb_object_agg(key,value) INTO cash_identity
                FROM jsonb_each(to_jsonb(cash_old)) WHERE key IN ({cash_keys});
                SELECT dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
                    'schema',json_build_object('schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1),
                    'operation',operation_identity,'families',json_object_agg(f.name,
                        COALESCE((
                            SELECT json_agg(json_build_object('child_ordinal',n,'identity',CASE
                                    WHEN f.name='cash_updated' THEN cash_identity
                                    WHEN f.name IN ('ledger_transactions','ledger_postings') THEN cash_identity-'cash_account_id'||
                                        jsonb_build_object('ledger_transaction_id',source.ledger_transaction_id,
                                            'transaction_version',1,'security_id',(source.line).security_id)||
                                        CASE WHEN f.name='ledger_postings' THEN jsonb_build_object('posting_ordinal',n)
                                             ELSE '{{}}'::jsonb END
                                    ELSE '{{}}'::jsonb END,'detail',
                                CASE WHEN f.name='cash_updated' THEN jsonb_build_object(
                                    'before_version',cash_old.row_version,'after_version',cash_new.row_version,
                                    'before_balance_minor',trunc(cash_old.balance_minor)::text,
                                    'after_balance_minor',trunc(cash_new.balance_minor)::text,
                                    'before_reserved_minor',trunc(cash_old.reserved_minor)::text,
                                    'after_reserved_minor',trunc(cash_new.reserved_minor)::text)
                                    WHEN f.name='ledger_transactions' THEN jsonb_build_object(
                                        'plan',planned.transaction_plan,
                                        'transaction_fingerprint',(planned.transaction_row).transaction_fingerprint)
                                    WHEN f.name='ledger_postings' THEN jsonb_build_object(
                                        'posting_ordinal',n,'posting_sha256',((planned.posting_rows)[n+1]).posting_sha256)
                                    ELSE '{{}}'::jsonb END) ORDER BY n) FROM generate_series(0,f.count-1) n
                        ),'[]'::json)), 'transaction_plan',json_build_array(planned.transaction_plan)),1)
                INTO manifest FROM (VALUES {family_values}) f(name,count);
                IF $8 THEN anchor.prior_commit_sha256:=repeat('f',64); END IF;
                SELECT * INTO STRICT final FROM dayu_shadow_execution._seal_buy_admission_effect_carrier_v1(
                    json_populate_record(NULL::dayu_fill_control.admission_recipe_rule_v1,$7),
                    effect_head,source.portfolio_before,prepared.cash_before,prepared.cash_after_markers,
                    source.lots_before,source.pre_e_bytes,manifest,anchor);
                RETURN jsonb_build_object('carrier',to_jsonb(prepared),'sealed',to_jsonb(final),
                                          'anchor',to_jsonb(anchor),'manifest',encode(manifest,'hex'),
                                          'pre_e_bytes',encode(source.pre_e_bytes,'hex'),'ledger',to_jsonb(planned));
            END;
            $$;
            ALTER FUNCTION {_BRIDGE}{_BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{_BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{_BRIDGE_ARGS} TO dayu_platform_app;
        """,
            execution_options=archive._NO_PARAMETERS,
        )


def test_first_buy_carrier_expands_original_recipe_without_writing_effect(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """原生锁后前像核对冻结配方。合成子项只用于载体结构，正式 G04 关系另验。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    claim, _, _ = locked._issued_locked_capture(admin, app)
    before = v6._snapshot(admin)
    test_args = {**claim, "rule": dumps(recipe._RULE), "wrong_anchor": False}
    with app.begin() as conn:
        v6._tenant(conn, claim)
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(_READ, {**test_args, "wrong_anchor": True}).scalar_one()
        runtime._assert_rejection(rejected.value, "23514", "SHADOW_BUY_ADMISSION_EFFECT_ANCHOR_INVALID")
        result = conn.execute(_READ, test_args).scalar_one()

    assert isinstance(result, dict)
    carrier, sealed, anchor = result["carrier"], result["sealed"], result["anchor"]
    shell, effect, cash = carrier["effect_before_roots"], sealed["effect"], sealed["cash_after"]
    roots = sealed["projection_roots"]
    assert shell["effect_bundle_sha256"] is None and shell["child_manifest_bytes"] is None
    assert carrier["lot_before"] == carrier["lot_after"] and carrier["mutated_lots"] == []
    marker = carrier["cash_after_markers"][0]
    assert marker["last_effect_bundle_sha256"] is None and marker["projection_sha256"] is None
    assert (cash["balance_minor"], cash["reserved_minor"], cash["ledger_cursor"], cash["row_version"]) == (
        1000,
        274,
        1,
        1,
    )
    assert cash["last_effect_bundle_id"] == effect["execution_effect_bundle_id"]
    assert cash["last_effect_bundle_sha256"] == effect["effect_bundle_sha256"] == roots["effect_sha256"]
    intent_bytes = bytes.fromhex(result["pre_e_bytes"])
    intent_root = codec._domain_hash("DAYU_ADMISSION_PRE_E_INTENT_V5", intent_bytes)
    assert effect["effect_key_sha256"] == codec._domain_hash(
        "DAYU_ADMISSION_OPERATION_KEY_V5", intent_root.encode("ascii")
    )
    assert anchor["economic_business_manifest_sha256"] == codec._domain_hash(
        "DAYU_ECONOMIC_BUSINESS_MANIFEST_V1", intent_bytes
    )
    assert effect["economic_manifest_root_sha256"] == anchor["economic_manifest_root_sha256"]
    assert effect["economic_commit_sha256"] == anchor["economic_commit_sha256"]
    assert effect["child_manifest_root_sha256"] == codec._domain_hash(
        "DAYU_EFFECT_CHILD_MANIFEST_V2",
        bytes.fromhex(result["manifest"]),
    )
    ledger = result["ledger"]
    ledger_tx = ledger["transaction_row"]
    assert ledger_tx["transaction_kind"] == "RESERVE" and ledger_tx["transaction_amount_minor"] == 274
    assert ledger_tx["economic_commit_sha256"] == effect["economic_commit_sha256"]
    posts = ledger["posting_rows"]
    assert [(row["account_kind"], row["debit"], row["credit"]) for row in posts] == [
        ("CASH_RESERVED", 274, 0),
        ("CASH_AVAILABLE", 0, 274),
    ]
    manifest = loads(bytes.fromhex(result["manifest"]))
    assert manifest["transaction_plan"] == [ledger["transaction_plan"]]
    assert (
        manifest["families"]["ledger_transactions"][0]["detail"]["transaction_fingerprint"]
        == (ledger_tx["transaction_fingerprint"])
    )
    assert [entry["detail"]["posting_sha256"] for entry in manifest["families"]["ledger_postings"]] == [
        row["posting_sha256"] for row in posts
    ]
    assert v6._snapshot(admin) == before
