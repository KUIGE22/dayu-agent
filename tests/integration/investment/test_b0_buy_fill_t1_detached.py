"""比较 Q66 落库前的 T1 计划和物化原生父行后的完整计划。"""

from datetime import datetime, timedelta
from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_fill_t1_plan as t1
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_staged_o15_t1_obligation as staged_o15
from tests.integration.investment.buy_fill_key_native import install_buy_fill_key_native
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PATH = locked.funding._PLAN / "buy-fill-t1-detached.sql"
_PIN = "4f240f251ba43a3ae1bcfc7a52030d3ecc8d8f8e86bd9fc24a7a609303bde2f3"
_G04_PATH = locked.funding._PLAN / "buy-fill-ledger-plan.sql"
_G04_PIN = "1bd89cbe54649684ef63ca333bd8fd56edbb6bc5c4a8f2e75edce330a677201e"
_DETACHED = "dayu_shadow_execution._plan_buy_fill_t1_detached_v1"
_BIND = "dayu_shadow_execution._bind_buy_fill_t1_detached_v1"
_TRIGGER = f"""
    CREATE FUNCTION dayu_shadow_execution._fixture_capture_t1_before_effect() RETURNS trigger
    LANGUAGE plpgsql SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET TimeZone='UTC'
    AS $$
    DECLARE planned record;
            source record;
            result record;
            shell dayu_platform.execution_effect_bundles;
            request_id uuid;
    BEGIN
        request_id:=current_setting('dayu.test_t1_request')::uuid;
        IF EXISTS (SELECT 1 FROM dayu_platform.execution_effect_bundles e
                   WHERE e.tenant_id=NEW.tenant_id AND e.execution_effect_bundle_id=NEW.execution_effect_bundle_id)
           OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fills f WHERE f.tenant_id=NEW.tenant_id)
           OR EXISTS (SELECT 1 FROM dayu_platform.shadow_projection_receipts p
                      WHERE p.tenant_id=NEW.tenant_id AND p.subject_kind='LOT') THEN
            RAISE EXCEPTION 'T1 fixture requires detached parents';
        END IF;
        SELECT * INTO STRICT source FROM dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(NEW.tenant_id,request_id);
        SELECT v.* INTO STRICT planned
        FROM dayu_platform.shadow_orders o,dayu_platform.quant_policy_snapshots p,
             LATERAL dayu_shadow_execution._plan_buy_fill_native_leaves_v1(
                o,p,NEW.effect_key_sha256,o.ordered_quantity,(source.quote->>'price_minor')::numeric,
                o.ordered_quantity*(source.quote->>'price_minor')::numeric,0,
                source.market_event_snapshot_sha256,source.config_sha256,source.market_date,NEW.created_at) v
        WHERE (o.tenant_id,p.tenant_id)=(NEW.tenant_id,NEW.tenant_id);
        shell:=NEW;
        shell.effect_bundle_sha256:=NULL;
        shell.child_manifest_root_sha256:=NULL;
        shell.child_manifest_bytes:=NULL;
        SELECT x.* INTO STRICT result FROM {_DETACHED}(shell,planned.fill_row,planned.lot_row) x;
        PERFORM set_config('dayu.test_detached_t1',jsonb_build_object(
            'shell',to_jsonb(shell),'fill',to_jsonb(planned.fill_row),'lot',to_jsonb(planned.lot_row),
            'plan',to_jsonb(result))::text,true);
        RETURN NEW;
    END;
    $$;
    REVOKE ALL ON FUNCTION dayu_shadow_execution._fixture_capture_t1_before_effect() FROM PUBLIC;
    CREATE TRIGGER fixture_capture_t1_before_effect BEFORE INSERT ON dayu_platform.execution_effect_bundles
        FOR EACH ROW WHEN (NEW.effect_kind='FILL')
        EXECUTE FUNCTION dayu_shadow_execution._fixture_capture_t1_before_effect();
"""
_BIND_PLAN = text(f"""
    SELECT to_jsonb(r.obligation) AS obligation,to_jsonb(r.t1_transaction) AS tx,to_jsonb(r.t1_postings) AS posts
    FROM dayu_platform.shadow_fills f,dayu_platform.shadow_position_lots l,dayu_platform.shadow_projection_receipts p,
         dayu_platform.execution_effect_bundles e,
         LATERAL {_BIND}(:request,
             jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,CAST(:shell AS jsonb)),
             jsonb_populate_record(NULL::dayu_platform.shadow_fills,CAST(:fill AS jsonb)),
             jsonb_populate_record(NULL::dayu_platform.shadow_position_lots,CAST(:lot AS jsonb)),e,f,l,p) r
    WHERE (e.tenant_id,e.execution_effect_bundle_id) = (:tenant,:effect_id)
      AND (f.tenant_id,f.execution_effect_bundle_id) = (e.tenant_id,e.execution_effect_bundle_id)
      AND (l.tenant_id,l.creating_fill_id)=(f.tenant_id,f.fill_id)
      AND (p.tenant_id,p.subject_kind,p.lot_id)=(l.tenant_id,'LOT',l.lot_id)
""")


def test_detached_t1_agrees_with_actual_original_hashes(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """在真实 FILL 叶插入前记录计划，后按原生全行绑定并拒绝不匹配。数据库异常向上传递。"""
    admin, app = shadow_v6_candidate_pg
    admission._install(admin)
    staged_o15._install(admin)
    with admin.begin() as conn:
        install_buy_fill_key_native(conn)
        for source, digest in ((t1._PLAN, t1._PIN), (t1._LEAVES, t1._LEAVES_PIN), (_G04_PATH, _G04_PIN), (_PATH, _PIN)):
            conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(_TRIGGER, execution_options=archive._NO_PARAMETERS)
    now = datetime.now(tz=sources._NEXT_OPEN.tzinfo)
    next_open = max(sources._NEXT_OPEN, now.replace(hour=9, minute=30, second=0, microsecond=0) + timedelta(days=1))
    claim, _, _ = locked._issued_locked_capture(admin, app, next_open=next_open)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(admission._CALL, claim).scalar_one()["replayed"] is False

    with admin.connect() as conn, conn.begin() as synthetic:
        v6._tenant(conn, claim)
        conn.execute(text("SELECT set_config('dayu.test_t1_request',CAST(:request AS text),true)"), claim)
        o15._seed_pending_job_definition(
            conn, claim["tenant"], UUID(int=1), next_open, next_open + timedelta(seconds=30)
        )
        parents = t1._fill_parents(conn, claim)
        retained = loads(conn.exec_driver_sql("SELECT current_setting('dayu.test_detached_t1')").scalar_one())
        detached = retained["plan"]
        tx, debit, credit = detached["t1_transaction"], *detached["t1_postings"]
        assert all(
            tx[key] is None
            for key in (
                "effect_effect_bundle_sha256",
                "economic_manifest_root_sha256",
                "economic_commit_sha256",
            )
        )
        for key in ("obligation_lot_observed_projection_sha256", "obligation_lot_projection_receipt_sha256"):
            assert debit[key] is None and credit[key] is None
        assert detached["t1_plan"]["role"] == "T1_CREATE"
        assert detached["t1_plan"]["economic_transaction_ordinal"] == 2
        bind_args = {
            **parents,
            **{key: codec._canonical(retained[key]).decode() for key in ("shell", "fill", "lot")},
        }
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        bound = conn.execute(_BIND_PLAN, bind_args).one()
        assert bound == conn.execute(t1._T1, parents).one()
        ob, actual_tx, actual_posts = bound
        assert ob["obligation_id"] == detached["obligation_id"]
        assert ob["lot_projection_receipt_id"] == detached["lot_receipt_id"]
        assert ob["lot_projection_receipt_version"] == detached["lot_receipt_version"]
        assert tx["transaction_fingerprint"] == actual_tx["transaction_fingerprint"]
        assert [post["posting_sha256"] for post in detached["t1_postings"]] == [
            post["posting_sha256"] for post in actual_posts
        ]
        with pytest.raises(DBAPIError) as drift, conn.begin_nested():
            wrong_shell = {**retained["shell"], "economic_commit_ordinal": tx["economic_commit_ordinal"] + 1}
            conn.execute(_BIND_PLAN, {**bind_args, "shell": codec._canonical(wrong_shell).decode()})
        runtime._assert_rejection(drift.value, "23514", "SHADOW_BUY_FILL_T1_DETACHED_INVALID")
        with pytest.raises(DBAPIError) as drift, conn.begin_nested():
            wrong_shell = {**retained["shell"], "expected_fee_accrual_count": 1}
            conn.execute(_BIND_PLAN, {**bind_args, "shell": codec._canonical(wrong_shell).decode()})
        runtime._assert_rejection(drift.value, "23514", "SHADOW_BUY_FILL_T1_DETACHED_INVALID")
        assert conn.execute(_BIND_PLAN, bind_args).one() == bound
        synthetic.rollback()
