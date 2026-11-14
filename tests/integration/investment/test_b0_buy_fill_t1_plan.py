"""验证真实绑定来源与原生 FILL 父行的零费 T+1 候选规划。"""

from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import UUID, uuid5

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.jobs import (
    JsonValue,
    JobEnqueueRequest,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from dayu.investment.storage._settlement_job_enqueue import SHADOW_SETTLEMENT_JOB_DESCRIPTOR
from tests.integration.investment import admission_projection_recipe as recipe
from tests.integration.investment import o15_admission_history as history
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_shadow_buy_admission_intent as ids
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_staged_o14_t1_parent as staged_o14
from tests.integration.investment import test_b0_staged_o15_t1_obligation as staged_o15
from tests.integration.investment.buy_fill_key_native import install_buy_fill_key_native
from tests.integration.investment.o15_admission_history import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration

_PLAN = locked.funding._PLAN / "buy-fill-t1-plan.sql"
_PIN = "a83800229893086a2941f59d9424f9f09effa59492241d5cc6abdd886fe317f2"
_LEAVES = locked.funding._PLAN / "buy-fill-native-leaves.sql"
_LEAVES_PIN = "1fe482a8d00f32428749dbab0d197b86917418dc0cf514c02ff2d62e66c99146"
_ID = "dayu_shadow_execution._plan_buy_fill_t1_ids_v1"
_FN = "dayu_shadow_execution._plan_buy_fill_t1_v1"
_T1 = text(f"""
    SELECT to_jsonb(r.obligation) AS obligation,to_jsonb(r.t1_transaction) AS tx,to_jsonb(r.t1_postings) AS posts
    FROM dayu_platform.shadow_fills f,dayu_platform.shadow_position_lots l,dayu_platform.shadow_projection_receipts p,
         dayu_platform.execution_effect_bundles e,
         LATERAL {_FN}(:request,f,l,p,e) r
    WHERE (e.tenant_id,e.execution_effect_bundle_id) = (:tenant,:effect_id)
      AND (f.tenant_id,f.execution_effect_bundle_id) = (e.tenant_id,e.execution_effect_bundle_id)
      AND (l.tenant_id,l.creating_fill_id)=(f.tenant_id,f.fill_id)
      AND (p.tenant_id,p.subject_kind,p.lot_id)=(l.tenant_id,'LOT',l.lot_id)
""")
_STAGE = text(f"""
    SELECT (stage).ledger_transaction_id, (stored).continuation_sha256
    FROM {_FN}(:request,
        (SELECT f FROM dayu_platform.shadow_fills f WHERE f.tenant_id=:tenant),
        (SELECT l FROM dayu_platform.shadow_position_lots l WHERE l.tenant_id=:tenant AND l.creation_origin='EXECUTION'),
        (SELECT p FROM dayu_platform.shadow_projection_receipts p WHERE p.tenant_id=:tenant AND p.subject_kind='LOT'),
        (SELECT e FROM dayu_platform.execution_effect_bundles e WHERE e.tenant_id=:tenant AND e.execution_effect_bundle_id=:effect_id)
    ) p
    CROSS JOIN LATERAL (SELECT {staged_o14._STAGE}(:request,p.t1_transaction,p.t1_postings) AS stage OFFSET 0) s
    CROSS JOIN LATERAL (SELECT {staged_o15._CREATE}(p.obligation,p.t1_postings) AS stored
                       WHERE (s.stage).ledger_transaction_id IS NOT NULL OFFSET 0) o
""")


def _fill_parents(conn: Connection, claim: Row) -> Row:
    """在真实 ADMISSION 后物化本测试所需的 FILL 父行。返回效果键，错误向上传递。"""
    portfolio = dict(
        conn.execute(
            text("""
        SELECT * FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
    """),
            claim,
        )
        .mappings()
        .one()
    )
    owner_time = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(owner_time, datetime)
    scope = {**claim, "owner_time": owner_time}
    plan = conn.execute(
        text("""
        SELECT to_jsonb(v.fill_row) AS fill,to_jsonb(v.fee_row) AS fee,to_jsonb(v.lot_row) AS lot
        FROM dayu_platform.shadow_orders o,dayu_platform.quant_policy_snapshots p,
        LATERAL dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(:tenant,:request) q,
        LATERAL dayu_shadow_execution._plan_buy_fill_native_leaves_v1(
            o,p,CAST(:op AS char(64)),o.ordered_quantity,(q.quote->>'price_minor')::numeric,
            o.ordered_quantity*(q.quote->>'price_minor')::numeric,0,
            q.market_event_snapshot_sha256,q.config_sha256,q.market_date,:owner_time) v
        WHERE (o.tenant_id,p.tenant_id)=(:tenant,:tenant)
    """),
        {**scope, "op": codec._domain_hash("SYNTHETIC_T1_PLAN", b"FILL")},
    ).one()
    op = codec._domain_hash("SYNTHETIC_T1_PLAN", b"FILL")
    overrides: Row = {"operation_key": op, "operation_time": owner_time}
    authority = runtime._append(conn, portfolio, runtime._Operation("FILL", 3), overrides=overrides)
    # Q66 在此仅为可验证原始格式父项。完整 FILL 清单与经济写入由独立 F2 执行器覆盖。
    prior_effect: Row = dict(
        conn.execute(
            text("""
        SELECT * FROM dayu_platform.execution_effect_bundles WHERE tenant_id=:tenant AND effect_kind='ADMISSION'
    """),
            claim,
        )
        .mappings()
        .one()
    )
    manifest = b'{"fixture":"native T1 planner parents"}'
    effect: Row = {
        **prior_effect,
        **history.fields(authority, physical._ECONOMIC_TRIPLE),
        "effect_kind": "FILL",
        "execution_effect_bundle_id": UUID(plan.fill["execution_effect_bundle_id"]),
        "effect_key_sha256": op,
        "created_at": owner_time,
        "expected_order_event_count": 0,
        "expected_fill_count": 1,
        "expected_fee_accrual_count": 0,
        "expected_admission_reservation_membership_count": 0,
        "expected_reservation_delta_count": 0,
        "expected_ledger_transaction_count": 0,
        "expected_ledger_posting_count": 0,
        "expected_settlement_obligation_count": 1,
        "expected_cash_updated_count": 0,
        "expected_child_count": 2,
        "child_manifest_bytes": manifest,
        "child_manifest_root_sha256": codec._domain_hash("DAYU_EFFECT_CHILD_MANIFEST_V2", manifest),
    }
    effect["effect_bundle_sha256"] = conn.execute(
        recipe._HASH_EFFECT, {"effect": recipe._row_json(effect)}
    ).scalar_one()
    physical._insert(conn, physical._EFFECTS, effect)
    conn.execute(
        text("""
        WITH leaves AS (
            SELECT x.fill_row,x.lot_row
            FROM dayu_platform.execution_effect_bundles e,
            LATERAL dayu_shadow_execution._bind_buy_fill_native_leaves_v1(
                e,jsonb_populate_record(NULL::dayu_platform.shadow_fills,CAST(:fill AS jsonb)),
                jsonb_populate_record(NULL::dayu_platform.shadow_fee_accruals,CAST(:fee AS jsonb)),
                jsonb_populate_record(NULL::dayu_platform.shadow_position_lots,CAST(:lot AS jsonb))) x
            WHERE (e.tenant_id,e.execution_effect_bundle_id)=(:tenant,:effect_id)
        ) INSERT INTO dayu_platform.shadow_fills SELECT (fill_row).* FROM leaves
    """),
        {
            "tenant": claim["tenant"],
            "effect_id": effect["execution_effect_bundle_id"],
            "fill": codec._canonical(plan.fill).decode(),
            "fee": codec._canonical(plan.fee).decode(),
            "lot": codec._canonical(plan.lot).decode(),
        },
    )
    conn.execute(
        text("""
        WITH leaves AS (
            SELECT x.lot_row FROM dayu_platform.execution_effect_bundles e,
            LATERAL dayu_shadow_execution._bind_buy_fill_native_leaves_v1(
                e,jsonb_populate_record(NULL::dayu_platform.shadow_fills,CAST(:fill AS jsonb)),
                jsonb_populate_record(NULL::dayu_platform.shadow_fee_accruals,CAST(:fee AS jsonb)),
                jsonb_populate_record(NULL::dayu_platform.shadow_position_lots,CAST(:lot AS jsonb))) x
            WHERE (e.tenant_id,e.execution_effect_bundle_id)=(:tenant,:effect_id)
        ) INSERT INTO dayu_platform.shadow_position_lots SELECT (lot_row).* FROM leaves
    """),
        {
            "tenant": claim["tenant"],
            "effect_id": effect["execution_effect_bundle_id"],
            "fill": codec._canonical(plan.fill).decode(),
            "fee": codec._canonical(plan.fee).decode(),
            "lot": codec._canonical(plan.lot).decode(),
        },
    )
    runtime._append(
        conn,
        portfolio,
        runtime._Operation("FILL", 3),
        subject_kind="LOT",
        subject_id=UUID(plan.lot["lot_id"]),
        overrides=overrides,
    )
    return {**claim, "effect_id": effect["execution_effect_bundle_id"], "op": op}


def test_buy_fill_t1_plan_replays_real_sources_and_job_fingerprint(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证真实选择器、Q74 证明、独立 Job 指纹和候选原生计划。错误向上传递。"""
    admin, app = shadow_v6_candidate_pg
    admission._install(admin)
    staged_o14.install_staged_o14_fixture(admin)
    staged_o15._install(admin)
    with admin.begin() as conn:
        install_buy_fill_key_native(conn)
        for source, digest in ((_PLAN, _PIN), (_LEAVES, _LEAVES_PIN)):
            conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            GRANT UPDATE (head_knowledge_commit_ordinal,head_knowledge_manifest_root_sha256,
                          head_knowledge_commit_sha256,row_version,updated_at)
                ON dayu_platform.settlement_knowledge_heads TO {v6._OWNER};
            GRANT UPDATE (row_version) ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT INSERT ON dayu_platform.settlement_knowledge_commits,dayu_platform.shadow_settlement_obligation_events
                TO {v6._OWNER};
            GRANT UPDATE (event_sha256) ON dayu_platform.shadow_settlement_obligation_events TO {v6._OWNER};
        """)
    now = datetime.now(tz=sources._NEXT_OPEN.tzinfo)
    next_open = max(
        sources._NEXT_OPEN, now.replace(hour=9, minute=30, second=0, microsecond=123456) + timedelta(days=1)
    )
    claim, _, _ = locked._issued_locked_capture(admin, app, next_open=next_open)
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(admission._CALL, claim).scalar_one()["replayed"] is False
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        v6._tenant(conn, claim)
        conn.execute(text(f"SELECT * FROM {_ID}(NULL,NULL,NULL)"))
    runtime._assert_rejection(denied.value, "42501", "permission denied for function _plan_buy_fill_t1_ids_v1")
    with admin.connect() as conn, conn.begin() as synthetic:
        v6._tenant(conn, claim)
        o15._seed_pending_job_definition(
            conn, claim["tenant"], UUID(int=1), next_open, next_open + timedelta(seconds=30)
        )
        effect_scope = dict(
            conn.execute(
                text("""
            SELECT tenant_id,experiment_id,experiment_version,experiment_config_sha256
            FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
        """),
                claim,
            )
            .mappings()
            .one()
        )
        head, _ = o15.seed_settlement_knowledge_genesis(conn, effect_scope)
        o15._insert(conn, "settlement_knowledge_heads", head)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(staged_o15._CALL_LOCK, effect_scope).scalar_one() == 0
        conn.exec_driver_sql("RESET ROLE")
        params = _fill_parents(conn, claim)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        first = conn.execute(_T1, params).one()
        assert conn.execute(_T1, params).one() == first
        ob, tx, posts = first
        assert ob["obligation_id"] == str(uuid5(UUID(str(params["effect_id"])), f"BUY_OBLIGATION_V1:{ob['fill_id']}:0"))
        assert tx["ledger_transaction_id"] == ids._uuid8(f"{params['op']}:LEDGER:2:T1_CREATE")
        assert tx["transaction_fingerprint"] == ob["transaction_fingerprint"]
        assert [(row["account_kind"], row["posting_ordinal"]) for row in posts] == [
            ("SETTLEMENT_OBLIGATION", 0),
            ("POSITION_AVAILABLE", 1),
        ]
        for raw_key, hash_key in (
            ("continuation_template_bytes", "continuation_template_sha256"),
            ("continuation_payload_bytes", "continuation_payload_sha256"),
        ):
            assert sha256(bytes.fromhex(ob[raw_key][2:])).hexdigest() == ob[hash_key]
        document: JsonValue = loads(bytes.fromhex(ob["continuation_payload_bytes"][2:]))
        descriptor = SHADOW_SETTLEMENT_JOB_DESCRIPTOR
        payload = build_canonical_document(
            document, schema_name=descriptor.payload_schema_name, schema_version=descriptor.payload_schema_version
        )
        request = JobEnqueueRequest(
            descriptor,
            ob["continuation_job_idempotency_key"],
            payload,
            datetime.fromisoformat(ob["original_available_at"]),
            datetime.fromisoformat(ob["deadline_at"]),
        )
        assert request.available_at == next_open
        assert payload.sha256 == ob["continuation_payload_sha256"]
        assert job_enqueue_request_fingerprint(request) == ob["continuation_request_fingerprint"]
        # 同一 savepoint 内验收 O14 首段及 O15 CREATE。完整 FILL 子项尚未装配，整体回滚。
        with conn.begin_nested() as boundary:
            assert conn.execute(staged_o15._CALL_LOCK, effect_scope).scalar_one() == 0
            stored_id, stored_hash = conn.execute(_STAGE, params).one()
            assert str(stored_id) == tx["ledger_transaction_id"] and len(stored_hash) == 64
            staged_o15._assert_pending_commit(
                conn, {"tenant_id": claim["tenant"], "obligation_id": ob["obligation_id"]}
            )
            boundary.rollback()
        conn.exec_driver_sql("RESET ROLE")
        assert (
            conn.execute(
                text("""
            SELECT count(*) FROM dayu_platform.shadow_settlement_obligations WHERE tenant_id=:tenant
        """),
                claim,
            ).scalar_one()
            == 0
        )
        synthetic.rollback()
